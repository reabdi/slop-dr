"""The `unknown` result ("can't tell"), conditional jobs, and pre-commit/action."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from slopdr import adapters, audit, scorecard
from tests.helpers import make_repo

PY = {"pyproject.toml": "[tool.ruff]\n[tool.mypy]\nstrict = true\n", "a.py": "x = 1\n"}


def checks_of(result, name="root"):
    comp = next(c for c in result["components"] if c["name"] == name)
    return {c["id"]: c for c in comp["checks"]}


def run_py(workflows, extra=None):
    files = {**PY, **(extra or {}), **{f".github/workflows/{n}": t for n, t in workflows.items()}}
    return audit.run_audit(make_repo(files))


def job(*commands, head=""):
    return ("on: [push, pull_request]\njobs:\n  j:\n" + head + "    runs-on: x\n    steps:\n"
            + "".join(f"      - run: {c}\n" for c in commands))


FACTS = {"linter": "ruff", "typechecker": "mypy", "strict": True, "boundaries": False, "banned_api": False,
         "custom_rules": False, "ci_tokens": {"linter": ["ruff"], "typechecker": ["mypy"], "boundary": ["lint-imports"]}}
COMP = {"name": "app", "stack": "python", "paths": ["app/**"]}


def standard(facts, ci="", comp=COMP):
    return {c.id: c for c in adapters.standard_checks(comp, {**FACTS, **facts}, ci)}


class StandardChecksTest(unittest.TestCase):
    def test_unknown_ci_reason_makes_a_failing_in_ci_check_unknown(self):
        got = standard({"unknown_ci": ["CI runs nx affected, which the audit does not follow"]}, "mypy .")
        self.assertEqual(got["l2.linter_in_ci"].result, "unknown")
        self.assertIn("nx affected", got["l2.linter_in_ci"].detail)
        self.assertIn('"tools"', got["l2.linter_in_ci"].remedy)
        self.assertEqual(got["l2.typechecker_in_ci"].result, "pass")  # a pass stays a pass
        self.assertEqual(got["l1.boundaries_in_ci"].result, "na")  # not applicable stays so

    def test_a_declared_tool_ci_does_not_run_is_a_confident_fail(self):
        comp = {**COMP, "tools": {"linter": "make lint"}}
        got = standard({"unknown_ci": ["CI runs nx affected, which the audit does not follow"]}, "", comp)
        self.assertEqual(got["l2.linter_in_ci"].result, "fail")

    def test_unrecognised_config_is_unknown_not_missing(self):
        got = standard({"linter": None, "typechecker": None, "strict": False,
                        "unrecognised": {"linter": "oxlint.config.ts", "typechecker": "ty.toml"}})
        for cid in ("l2.linter_configured", "l2.linter_in_ci", "l2.typechecker_configured", "l2.typechecker_in_ci",
                    "l2.typechecker_strict"):
            self.assertEqual(got[cid].result, "unknown", cid)
        self.assertIn("oxlint.config.ts", got["l2.linter_configured"].detail)
        self.assertIn("ty.toml", got["l2.typechecker_strict"].detail)

    def test_a_found_linter_wins_over_an_unrecognised_one(self):
        got = standard({"unrecognised": {"linter": "oxlint.config.ts"}}, "ruff check .")
        self.assertEqual(got["l2.linter_configured"].result, "pass")


class UnfollowedRunnersTest(unittest.TestCase):
    def reasons(self, cmd, files=None, cwd=None):
        files = files or {}
        repo = make_repo(files, git=False)
        return adapters.unfollowed(repo, list(files), [("ci.yml", cmd, cwd)])

    def test_each_runner_is_named(self):
        for cmd, runner in [("nx affected -t lint test", "nx"), ("npx nx run-many -t lint", "nx"),
                            ("pnpm turbo run lint", "turbo"), ("lerna run lint", "lerna run"),
                            ("bazel test //...", "bazel"), ("just lint", "just"), ("task lint", "task"),
                            ("moon run :lint", "moon"), ("rush lint", "rush"), ("./pants lint ::", "pants"),
                            ("earthly +lint", "earthly"), ("dagger call lint", "dagger"),
                            ("CI=1 uv run nx lint", "nx")]:
            got = self.reasons(cmd)
            self.assertEqual(len(got), 1, cmd)
            self.assertIn(f"CI runs {runner} (ci.yml: {cmd})", got[0])

    def test_other_commands_are_followed(self):
        for cmd in ("ruff check .", "npm run task", "pytest", "echo just", "makes"):
            self.assertEqual(self.reasons(cmd), [], cmd)

    def test_make_with_a_readable_recipe_is_followed(self):
        mk = {"Makefile": "lint:\n\truff check .\n", "sub/Makefile": "all test: x\n\tpytest\n"}
        self.assertEqual(self.reasons("make lint", mk), [])
        self.assertEqual(self.reasons("make", mk), [])
        self.assertEqual(self.reasons("make -C sub -j4 test V=1", mk), [])
        self.assertEqual(self.reasons("make test", mk, cwd="sub"), [])

    def test_make_whose_recipe_cannot_be_read_is_unknown(self):
        mk = {"Makefile": "lint:\n\truff check .\n", "sub/a.py": "", "core/Makefile": "bench:\n\tx\n"}
        for cmd, cwd in [("make typecheck", None), ("make lint", "sub"), ("make -C $DIR lint", None),
                         ("make lint", "${{ inputs.dir }}"), ("make bench", "sub")]:
            got = self.reasons(cmd, mk, cwd)
            self.assertEqual(len(got), 1, cmd)
            self.assertIn("recipe", got[0])

    def test_make_at_the_root_may_follow_a_cd(self):
        mk = {"Makefile": "lint:\n\truff check .\n", "core/Makefile": "bench:\n\tx\n"}
        self.assertEqual(self.reasons("make bench", mk), [])
        self.assertEqual(self.reasons("make lint N=${{ matrix.n == 't'", mk), [])  # cut by the && split

    def test_a_directory_the_repo_lacks_is_another_checkout(self):
        self.assertEqual(self.reasons("make test", {"a.py": ""}, cwd="./libs/core"), [])
        self.assertEqual(self.reasons("nx affected -t lint", {"a.py": ""}, cwd="third/party"), [])


class UnknownInTheReportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = run_py({"ci.yml": job("nx affected -t lint", "mypy .")})
        cls.got = checks_of(cls.result)
        repo = make_repo({**PY, ".github/workflows/ci.yml": job("nx affected -t lint", "mypy .")})
        audit.run_audit(repo, full=True)
        cls.md = (repo / ".slop-dr/audit.md").read_text()

    def test_the_runner_makes_linter_in_ci_unknown(self):
        k = self.got["l2.linter_in_ci"]
        self.assertEqual(k["result"], "unknown")
        self.assertIn("CI runs nx (ci.yml: nx affected -t lint), which the audit does not follow", k["detail"])
        self.assertEqual(self.got["l2.typechecker_in_ci"]["result"], "pass")

    def test_unknown_holds_the_level_and_earns_no_credit(self):
        comp = self.result["components"][0]
        self.assertEqual(comp["levels"]["2"], 1)
        passing = sum(k["result"] == "pass" for k in comp["checks"] if k["layer"] == 2)
        self.assertEqual(comp["progress"]["2"][0], passing)

    def test_unknown_is_never_a_gap_a_next_step_or_in_the_headline(self):
        self.assertNotIn("l2.linter_in_ci", [g["id"] for g in self.result["gaps"]])
        head, _, rest = self.md.partition("\n## ")
        # only the settle line names the unread command (once, both checks wait on it)
        self.assertNotIn("nx", head.replace("all on `nx affected -t lint` in ci.yml", ""))
        steps = rest.split("## Next steps", 1)[1].split("\n## ", 1)[0]
        self.assertNotIn("l2.linter_in_ci", steps)
        self.assertIn("Could not tell", steps)  # the level it names waits on the unknown
        gaps = self.md.split("## Top gaps", 1)[1].split("\n## ", 1)[0]
        self.assertNotIn("l2.linter_in_ci", gaps)

    def test_it_is_listed_under_could_not_tell_with_why_and_how(self):
        section = self.md.split("## Could not tell\n", 1)[1].split("\n## ", 1)[0]
        self.assertIn("**root** `l2.linter_in_ci`: CI runs nx", section)
        self.assertIn('"tools"', section)

    def test_only_unknowns_left_is_not_every_check_passes(self):
        result = {"components": [{"name": "a", "stack": "python", "kind": "library", "checks": [
            {"id": "x", "result": "unknown", "observed": False}]}], "config_reviewed": True, "gaps": []}
        head = "\n".join(audit._headline(result, None))
        self.assertNotIn("every scored check passes", head)
        self.assertIn("Could not tell", head)


class ConditionalJobTest(unittest.TestCase):
    def test_a_tool_only_in_a_conditional_job_passes_marked(self):
        result = run_py({"ci.yml": job("ruff check .", head="    if: needs.build.outputs.x != '[]'\n")})
        k = checks_of(result)["l2.linter_in_ci"]
        self.assertEqual(k["result"], "pass")
        self.assertTrue(k["detail"].endswith("(in a conditional job)"), k["detail"])
        self.assertTrue(any("conditional" in w for w in result["warnings"]))

    def test_an_unconditional_run_is_not_marked(self):
        wf = job("ruff check .", head="    if: false\n") + "  k:\n    steps:\n      - run: ruff check .\n"
        self.assertEqual(checks_of(run_py({"ci.yml": wf}))["l2.linter_in_ci"]["detail"],
                         "the linter runs in CI (ci.yml: ruff)")

    def test_continue_on_error_step_in_a_conditional_job_still_does_not_count(self):
        wf = ("on: push\njobs:\n  j:\n    if: always()\n    steps:\n      - run: ruff check .\n"
              "        continue-on-error: true\n")
        self.assertEqual(checks_of(run_py({"ci.yml": wf}))["l2.linter_in_ci"]["result"], "fail")

    def test_a_reusable_workflow_called_from_a_conditional_job_is_followed(self):
        caller = "on: [pull_request]\njobs:\n  lint:\n    if: github.event_name == 'pull_request'\n" \
                 "    uses: ./.github/workflows/_lint.yml\n"
        callee = "on:\n  workflow_call:\njobs:\n  l:\n    steps:\n      - run: ruff check .\n"
        result = run_py({"ci.yml": caller, "_lint.yml": callee})
        k = checks_of(result)["l2.linter_in_ci"]
        self.assertEqual(k["result"], "pass")
        self.assertTrue(k["detail"].endswith("(in a conditional job)"), k["detail"])
        self.assertFalse(any("manual or scheduled" in w for w in result["warnings"]), result["warnings"])


HOOKS = {".pre-commit-config.yaml": "repos:\n  - repo: https://github.com/astral-sh/ruff-pre-commit\n"
                                    "    hooks:\n      - id: ruff-check\n"}


class PreCommitActionTest(unittest.TestCase):
    def test_the_action_runs_every_hook(self):
        wf = "on: [push]\njobs:\n  l:\n    steps:\n      - uses: actions/checkout@v4\n" \
             "      - uses: pre-commit/action@v3.0.1\n"
        self.assertEqual(adapters.parse_workflow(wf)["commands"][-1], "pre-commit run --all-files")
        self.assertEqual(checks_of(run_py({"ci.yml": wf}, HOOKS))["l2.linter_in_ci"]["result"], "pass")

    def test_extra_args_replace_the_default(self):
        wf = "on: [push]\njobs:\n  l:\n    steps:\n      - name: hooks\n        uses: pre-commit/action@v3\n" \
             "        with:\n          extra_args: ruff-check --all-files  # only ruff\n      - run: pytest\n"
        self.assertEqual(adapters.parse_workflow(wf)["commands"],
                         ["pre-commit/action@v3", "pre-commit run ruff-check --all-files", "pytest"])


class ScorecardUnknownTest(unittest.TestCase):
    def test_unknown_against_a_key_is_counted_apart(self):
        actual = {"root l2.linter_in_ci": "unknown", "root l2.linter_configured": "pass"}
        key = Path(tempfile.mkdtemp(prefix="slopdr-key-")) / "k.json"
        key.write_text(json.dumps({"version": 1, "repo": str(key.parent),
                                   "expected": {"root l2.linter_in_ci": "pass", "root l2.linter_configured": "pass"}}))
        out = io.StringIO()
        with mock.patch.object(scorecard, "_results", return_value=actual), contextlib.redirect_stdout(out):
            code = scorecard.cli(["--key", str(key)])
        self.assertEqual(code, 0)
        lines = out.getvalue().splitlines()
        self.assertTrue(lines[0].endswith("false passes 0, false fails 0, missing 0, unkeyed 0, unknown 1"), lines)
        self.assertEqual(lines[1], "  unknown: root l2.linter_in_ci")


if __name__ == "__main__":
    unittest.main()
