"""The `declared` key: an agent or person settles a check the audit could not tell, with evidence it re-checks."""
import json
import unittest

from slopdr import audit, config
from tests.helpers import make_repo

CIRCLE = "version: 2\njobs:\n  lint:\n    steps:\n      - checkout\n      - run: ruff check .\n"
BASE = {"pyproject.toml": "[tool.ruff]\n[tool.mypy]\nstrict = true\n", "a.py": "x = 1\n",
        ".gitlab-ci.yml": CIRCLE}
EVIDENCE = ".gitlab-ci.yml:6 runs `ruff check .`"


def decl(result="pass", evidence=EVIDENCE, by="agent", date="2026-11-23"):
    return {"result": result, "evidence": evidence, "by": by, "date": date}


def repo_with(declared: dict, files: dict | None = None):
    cfg = {"version": 1, "reviewed": True,
           "components": [{"name": "root", "stack": "python", "paths": ["**"], "declared": declared}]}
    return make_repo({**BASE, **(files or {}), ".slop-dr/config.json": json.dumps(cfg)})


def checks_of(result):
    return {k["id"]: k for k in result["components"][0]["checks"]}


class ApplyTest(unittest.TestCase):
    def test_a_declaration_turns_an_unknown_into_a_declared_pass(self):
        before = checks_of(audit.run_audit(repo_with({}), write=False))
        self.assertEqual(before["l2.linter_in_ci"]["result"], "unknown")
        repo = repo_with({"l2.linter_in_ci": decl()})
        result = audit.run_audit(repo)
        k = checks_of(result)["l2.linter_in_ci"]
        self.assertEqual(k["result"], "pass")
        self.assertTrue(k["declared"])
        self.assertTrue(k["detail"].startswith("pass (declared)"), k["detail"])
        self.assertNotIn("declared", checks_of(result)["l2.typechecker_in_ci"])
        progress = result["components"][0]["progress"]["2"]
        self.assertEqual(progress[0], sum(k["layer"] == 2 and k["result"] == "pass" and not k["observed"]
                                          for k in result["components"][0]["checks"]))
        md = (repo / ".slop-dr/audit.md").read_text()
        declared = md.split("\n## Declared\n\n", 1)[1].split("\n## ", 1)[0]
        self.assertIn("`l2.linter_in_ci`", declared)
        self.assertIn(EVIDENCE, declared)
        self.assertIn("agent", declared)
        self.assertIn("2026-11-23", declared)
        self.assertLess(md.index("## Could not tell"), md.index("## Declared"))

    def test_a_declared_fail_is_a_gap(self):
        result = audit.run_audit(repo_with({"l2.typechecker_in_ci": decl("fail", ".gitlab-ci.yml:3 the `lint:` job runs only `ruff`")}),
                                 write=False)
        k = checks_of(result)["l2.typechecker_in_ci"]
        self.assertEqual((k["result"], k["declared"]), ("fail", True))
        self.assertTrue(k["detail"].startswith("fail (declared)"))
        self.assertIn(("root", "l2.typechecker_in_ci"), {(g["component"], g["id"]) for g in result["gaps"]})

    def test_a_computed_result_wins_and_the_declaration_is_no_longer_needed(self):
        repo = repo_with({"l2.linter_configured": decl("fail", "pyproject.toml:1 `[tool.ruff]`")})
        result = audit.run_audit(repo)
        k = checks_of(result)["l2.linter_configured"]
        self.assertEqual(k["result"], "pass")
        self.assertNotIn("declared", k)
        md = (repo / ".slop-dr/audit.md").read_text()
        # it contradicts the computed pass: said as a disagreement, not as a question now settled
        self.assertIn("declared fail, but the audit computes pass", md.split("\n## Declared\n\n", 1)[1].split("\n## ", 1)[0])


class StaleTest(unittest.TestCase):
    def assert_stale(self, declared, files=None, why=""):
        k = checks_of(audit.run_audit(repo_with(declared, files), write=False))["l2.linter_in_ci"]
        self.assertEqual(k["result"], "unknown")
        self.assertNotIn("declared", k)
        self.assertTrue(k["detail"].startswith("declaration stale: "), k["detail"])
        self.assertIn(why, k["detail"])

    def test_file_gone(self):
        self.assert_stale({"l2.linter_in_ci": decl(evidence=".circleci/gone.yml:6 runs `ruff check .`")},
                          why=".circleci/gone.yml")

    def test_line_gone(self):
        self.assert_stale({"l2.linter_in_ci": decl(evidence=".gitlab-ci.yml:60 runs `ruff check .`")},
                          why="line 60")

    def test_quoted_command_moved_away(self):
        moved = "version: 2\njobs:\n  lint:\n    steps:\n      - checkout\n" + "      - run: echo\n" * 6 \
                + "      - run: ruff check .\n"
        self.assert_stale({"l2.linter_in_ci": decl()}, {".gitlab-ci.yml": moved}, why="`ruff check .`")

    def test_evidence_naming_a_directory_is_stale_not_a_crash(self):
        # a git symlink to a folder is listed like a file but cannot be read as one
        import os
        repo = repo_with({"l2.linter_in_ci": decl(evidence="ci:1 runs `ruff check .`")}, {"ci-real/x.yml": "x\n"})
        os.symlink("ci-real", repo / "ci")
        import subprocess
        subprocess.run(["git", "add", "ci"], cwd=repo, check=True, capture_output=True)
        k = checks_of(audit.run_audit(repo, write=False))["l2.linter_in_ci"]
        self.assertEqual(k["result"], "unknown")
        self.assertTrue(k["detail"].startswith("declaration stale: "), k["detail"])

    def test_quoted_command_within_three_lines_holds(self):
        near = "version: 2\njobs:\n  lint:\n    steps:\n      - checkout\n" + "      - run: echo\n" * 2 \
               + "      - run: ruff check .\n"
        k = checks_of(audit.run_audit(repo_with({"l2.linter_in_ci": decl()}, {".gitlab-ci.yml": near}),
                                      write=False))["l2.linter_in_ci"]
        self.assertEqual(k["result"], "pass")


TASKS = "[tasks.lint]\nrun = \"ruff check src\"\n"
CHAIN = ".gitlab-ci.yml:6 `ruff check .` → tasks.toml:2 `ruff check src`"


class ChainTest(unittest.TestCase):
    def result_for(self, evidence, cid="l2.linter_in_ci", files=None):
        repo = repo_with({cid: decl(evidence=evidence)}, {"tasks.toml": TASKS, **(files or {})})
        return checks_of(audit.run_audit(repo, write=False))[cid]

    def test_each_hop_holds(self):
        self.assertEqual(self.result_for(CHAIN)["result"], "pass")
        self.assertEqual(self.result_for(CHAIN.replace("→", "->"))["result"], "pass")

    def test_each_hop_is_checked_against_its_own_file(self):
        k = self.result_for(CHAIN.replace("tasks.toml:2", "tasks.toml:9"))
        self.assertEqual(k["result"], "unknown")
        self.assertIn("tasks.toml has no line 9", k["detail"])
        # a snippet true of the first file but not of the second hop's
        k = self.result_for(".gitlab-ci.yml:6 `ruff check .` → tasks.toml:2 `ruff check .`")
        self.assertIn("`ruff check .` is not within 3 lines of tasks.toml:2", k["detail"])
        k = self.result_for(CHAIN.replace("tasks.toml", "gone.toml"))
        self.assertIn("gone.toml is not in the repository", k["detail"])

    def test_an_arrow_in_backquotes_or_before_free_text_is_no_hop(self):
        files = {".gitlab-ci.yml": CIRCLE.replace("ruff check .", "ruff check . -> out.txt")}
        self.assertEqual(self.result_for(".gitlab-ci.yml:6 `ruff check . -> out.txt` -> then lint", files=files)
                         ["result"], "pass")

    def test_in_ci_evidence_starts_in_a_ci_config(self):
        k = self.result_for("tasks.toml:2 `ruff check src`")
        self.assertEqual(k["result"], "unknown")
        self.assertIn("must start in a CI config", k["detail"])
        listed = {"tasks.toml", "pyproject.toml"}
        repo = make_repo({"tasks.toml": TASKS, "pyproject.toml": "[tool.mypy]\nstrict = true\n"}, git=False)
        # a config check cites the config line itself
        self.assertIsNone(audit._stale(repo, listed, "pyproject.toml:2 `strict = true`", "l2.typechecker_strict"))

    def test_hops_split(self):
        self.assertEqual(config.hops(CHAIN), [".gitlab-ci.yml:6 `ruff check .`", "tasks.toml:2 `ruff check src`"])
        self.assertEqual(config.hops("a.yml:1 `x -> b.yml:2`"), ["a.yml:1 `x -> b.yml:2`"])


class ToolsFirstTest(unittest.TestCase):
    def test_the_skills_tools_example_settles_an_unfollowed_command(self):
        # skills/audit/SKILL.md: CI runs a task runner the audit does not follow (moon here; `just` is followed
        # too, as is go-task's `task`), the task runs ruff; `tools` names the command
        wf = "on: [push, pull_request]\njobs:\n  l:\n    runs-on: x\n    steps:\n      - run: moon run lint\n"
        results = []
        for tools in ({}, {"linter": "moon run lint"}):
            cfg = {"version": 1, "components": [{"name": "api", "stack": "python", "paths": ["**"], "tools": tools}]}
            repo = make_repo({"a.py": "x = 1\n", "pyproject.toml": "[tool.ruff]\n", "moon.yml": "tasks:\n  lint:\n    command: ruff check .\n",
                              ".github/workflows/ci.yml": wf, ".slop-dr/config.json": json.dumps(cfg)})
            results.append(checks_of(audit.run_audit(repo, write=False))["l2.linter_in_ci"]["result"])
        self.assertEqual(results, ["unknown", "pass"])


class ValidationTest(unittest.TestCase):
    def assert_invalid(self, declared, words):
        repo = make_repo({".slop-dr/config.json": json.dumps({"version": 1, "components": [
            {"name": "root", "stack": "python", "paths": ["**"], "declared": declared}]})}, git=False)
        with self.assertRaises(config.ConfigError) as e:
            config.load_config(repo)
        self.assertIn(words, str(e.exception))

    def test_errors(self):
        self.assert_invalid([], "\"declared\" must be an object")
        self.assert_invalid({"l2.ratchet_in_ci": decl()}, "l2.ratchet_in_ci")
        self.assert_invalid({"l2.linter_in_ci": "pass"}, "must be an object")
        self.assert_invalid({"l2.linter_in_ci": decl(result="unknown")}, "\"result\"")
        self.assert_invalid({"l2.linter_in_ci": decl(evidence="runs ruff in CircleCI")}, "<file>:<line>")
        self.assert_invalid({"l2.linter_in_ci": decl(evidence=".gitlab-ci.yml:6 runs ruff")}, "backquotes")
        self.assert_invalid({"l2.linter_in_ci": decl(evidence=".gitlab-ci.yml:6 `x` → tasks.toml:2 runs ruff")},
                            "each cited line")
        self.assert_invalid({"l2.linter_in_ci": decl(by="bot")}, "\"by\"")
        self.assert_invalid({"l2.linter_in_ci": decl(date="23/11/2026")}, "\"date\"")
        self.assert_invalid({"l2.linter_in_ci": {**decl(), "note": "x"}}, "note")

    def test_valid_ids(self):
        for cid in ("l1.boundaries_in_ci", "l2.linter_in_ci", "l2.typechecker_in_ci", "l3.verify_in_ci",
                    "l2.linter_configured", "l2.typechecker_configured", "l2.typechecker_strict"):
            repo = make_repo({".slop-dr/config.json": json.dumps({"version": 1, "components": [
                {"name": "root", "stack": "python", "paths": ["**"], "declared": {cid: decl(by="person")}}]})},
                git=False)
            self.assertEqual(config.load_config(repo)["components"][0]["declared"][cid]["by"], "person")


class HeadlineTest(unittest.TestCase):
    def test_findings_have_a_short_headline_form(self):
        workflow = ("on: [push, pull_request]\njobs:\n  t:\n    runs-on: x\n    steps:\n      - run: pytest\n"
                    "      # - name: lint\n      #   run: ruff check .\n")
        result = audit.run_audit(make_repo({"pyproject.toml": "[tool.ruff]\n", "a.py": "x = 1\n",
                                            ".github/workflows/ci.yml": workflow}), write=False)
        f = next(f for f in result["findings"] if f["kind"] == "not_in_ci")
        self.assertEqual(f["headline"], "root: ruff configured but not run in CI (step commented out)")
        # design C: the top not_in_ci finding is the headline's first line, with its cost class
        self.assertIn(f"Worth doing first (enable a CI step): {f['headline']} ({f['evidence']})",
                      " ".join(ln.strip() for ln in audit._headline(result, None)))
        for f in result["findings"]:
            self.assertLess(len(f["headline"]), 80, f)


class Layer3UnknownTest(unittest.TestCase):
    """An unknown layer 3 row from a component adapter is settled by `declared`, as the in-CI unknowns are."""
    IDS = ("l3.api_contract_present", "l3.api_contract_tests", "l3.api_contract_complete", "l3.cli_runs_present",
           "l3.cli_error_cases", "l3.dm_schema_found", "l3.dm_migrations_apply", "l3.dm_property_tests")

    def test_the_new_unknowns_are_declarable(self):
        self.assertLessEqual(set(self.IDS), set(config.DECLARABLE))

    def test_a_declaration_settles_an_unknown_layer3_row(self):
        from slopdr.adapters import layer3_checks
        repo = make_repo({"tests/contract_test.go": "package x\n\nfunc TestContract() {}\n"})
        comp = {"name": "api", "declared": {"l3.api_contract_tests": decl(
            evidence="tests/contract_test.go:3 defines `TestContract`")}}
        rows = [("l3.api_contract_tests", 2, False, False, "none found", "Add one.", "Go tests were not read")]
        checks, records = audit._declare(repo, {"tests/contract_test.go"}, comp, layer3_checks(comp, rows))
        self.assertEqual((checks[0].result, records[0]["status"]), ("pass", "applied"))


if __name__ == "__main__":
    unittest.main()
