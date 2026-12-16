"""Ranking, defaults, credit. The report's order (a gate that cannot fail or never runs, then dead
suppressions and checker reach, then missing tools on code, then strictness and harness, then the rest), one fact
per line, no pull request checks for a team without pull requests, source-parsing tests credited, prose rules held
to what a check could enforce, shell-only `cli` components, the no-pull-request after-merge finding, and test
folders' non-test files. Invented repos only."""
import json
import unittest
from typing import ClassVar

from slopdr import audit, findings
from tests.helpers import vocab
from tests.test_runners_tools import checks_of, run

PY = {"pyproject.toml": "[project]\nname = \"app\"\nversion = \"1\"\n", "app/__init__.py": "x = 1\n",
      "tests/test_a.py": "def test_a():\n    assert True\n"}
APP = {"name": "app", "stack": "python", "paths": ["**"]}


def wf(on: str, *commands: str) -> str:
    steps = "".join(f"      - run: {c}\n" for c in commands)
    return (f"on: {on}\njobs:\n  j:\n    runs-on: ubuntu-latest\n    steps:\n"
            "      - uses: actions/checkout@v4\n" + steps)


def finding(kind, comp=None, headline="h", text="t", **extra):
    return {"kind": kind, "component": comp, "components": [comp] if comp else [], "headline": headline,
            "text": text, "evidence": "e", **extra}


def kinds(result, kind):
    return [f for f in result["findings"] if f["kind"] == kind]


class RankTest(unittest.TestCase):
    """The groups in order; within one, the most code first, then the larger count."""

    def test_groups_in_order(self):
        out = [finding("prose_rule"), finding("agent_harness"), finding("no_tests", "a"),
               finding("dead_suppression", "a", "a: 3 `noqa` comments silence rules nothing runs"),
               finding("gate_after_merge"), finding("doc_drift")]
        got = [f["kind"] for f in findings.rank(out, {"a": 10})]
        self.assertEqual(got, ["gate_after_merge", "dead_suppression", "no_tests", "agent_harness", "doc_drift",
                               "prose_rule"])

    def test_more_code_then_a_larger_count_first_and_unsure_ones_last(self):
        out = [finding("dead_suppression", "small", "small: 40 `noqa` comments"),
               finding("dead_suppression", "big", "big: 2 `noqa` comments"),
               finding("checker_reach", "big", "big: pyright checks 3 of 7 Python folders"),
               finding("not_in_ci", "big", uncertain=True)]
        got = [(f["kind"], f["component"]) for f in findings.rank(out, {"small": 5, "big": 50})]
        self.assertEqual(got, [("checker_reach", "big"), ("dead_suppression", "big"), ("dead_suppression", "small"),
                               ("not_in_ci", "big")])

    def test_a_small_component_beside_real_code_never_leads(self):
        out = [finding("tests_unreached", "ci", "ci: 0 of 2 test files run in CI"),
               finding("dead_suppression", "app", "app: 45 `noqa` comments silence rules nothing runs")]
        got = [f["component"] for f in findings.rank(out, {"ci": 5, "app": 300})]
        self.assertEqual(got, ["app", "ci"])
        self.assertEqual([f["component"] for f in findings.rank(out, {"ci": 5, "app": 5})], ["ci", "app"])

    def test_left_out_counts_for_n_of_m(self):
        self.assertEqual(findings.count(finding("partial_scope", headline="root: ty in CI covers 0 of 14 files")), 14)
        self.assertEqual(findings.count(finding("partial_scope", headline="r: no CI tsc run type-checks 5 of its 23")), 5)

    def test_a_commented_out_check_is_group_one_a_warning_rule_group_four(self):
        self.assertEqual(findings.group(finding("weakened_gate", group=1)), 1)
        self.assertEqual(findings.group(finding("weakened_gate", group=4)), 4)
        self.assertEqual(findings.group(finding("weakened_gate")), 5)


def result(found=(), gaps=(), comps=None):
    comps = comps or [{"name": "app", "stack": "python", "kind": "library", "code_files": 40, "reachable": None,
                       "checks": [{"id": "l2.linter_in_ci", "result": "pass", "observed": False}]}]
    return {"components": comps, "config_reviewed": True, "config_committed": True, "findings": list(found),
            "gaps": list(gaps), "review_process": []}


def gap(comp, cid, detail="d", remedy="r"):
    return {"component": comp, "id": cid, "detail": detail, "remedy": remedy, "adoption": False, "priority": 9}


class HeadlineTest(unittest.TestCase):
    """In the headline: the top of the order is the first line; a gap a finding stands for is said once."""

    def test_a_missing_linter_for_shell_scripts_never_leads(self):
        comps = [{"name": "app", "stack": "python", "kind": "library", "code_files": 40,
                  "checks": [{"id": "l3.verify_in_ci", "result": "fail", "observed": False}]},
                 {"name": "bin", "stack": "generic", "kind": "library", "code_files": 0, "checks": []}]
        found = [finding("dead_suppression", "app", "app: 4 `noqa` comments silence rules nothing runs", sources=40)]
        r = result(found, [gap("bin", "l2.linter_configured")], comps)
        self.assertEqual(audit._ranked(r)[0], ("finding", found[0]))
        lines = audit._headline(r, None)
        self.assertTrue(any(ln.startswith("Worth doing first: app: 4 `noqa` comments") for ln in lines), lines)

    def test_a_well_guarded_repo_keeps_its_line_and_shows_the_edge(self):
        found = [finding("dead_suppression", "app", "app: 1 `noqa` comment silences rules nothing runs", sources=40)]
        lines = audit._headline(result(found), None)
        edge = "Sharpest edge: app: 1 `noqa` comment silences rules nothing runs (e)"
        self.assertEqual(lines[2:4], [audit.WELL_GUARDED, edge])

    def test_a_missing_linter_on_code_comes_before_strictness(self):
        found = [finding("runner_strictness", "app", "app: pytest in CI lets 2 non-strict xfail marks pass",
                         sources=40)]
        ranked = audit._ranked(result(found, [gap("app", "l2.linter_configured")]))
        self.assertEqual([k for k, _ in ranked], ["gap", "finding"])

    def test_a_gap_a_finding_stands_for_is_shown_once(self):
        found = [finding("not_in_ci", "app", "app: ruff configured but not run in CI", sources=40,
                         covers=[["app", "l2.linter_in_ci"]])]
        r = result(found, [gap("app", "l2.linter_in_ci", "no CI workflow runs ruff")])
        self.assertEqual(audit._ranked(r), [("finding", found[0])])
        files = {**PY, "ruff.toml": "line-length = 100\n",
                 ".github/workflows/ci.yml": wf("[pull_request]", "pytest")}
        real = run(files, [APP])
        f = next(f for f in kinds(real, "not_in_ci") if "ruff" in f["text"])
        self.assertEqual(f["covers"], [["app", "l2.linter_in_ci"]])
        top = audit._markdown(real, "").split("## Top gaps")[1]
        self.assertNotIn("`l2.linter_in_ci`", top)

    def test_gaps_of_one_check_and_detail_merge_into_one_item(self):
        comps = [{"name": n, "stack": "python", "kind": "library", "code_files": 9, "checks": []} for n in "ab"]
        ranked = audit._ranked(result([], [gap("a", "l2.linter_configured"), gap("b", "l2.linter_configured")], comps))
        self.assertEqual(len(ranked), 1)
        self.assertEqual(ranked[0][1]["component"], "a, b")


class DemotedTest(unittest.TestCase):
    """What looks like a lead and is not: a stale path in a paths filter, a prose comment above a step, one stale
    noqa comment, and noqa comments where no linter runs at all."""

    def test_a_stale_path_in_a_filter(self):
        ci = ("on:\n  pull_request:\n    paths: ['app/**', 'gone/**']\njobs:\n  j:\n    runs-on: x\n    steps:\n"
              "      - run: pytest\n")
        got = kinds(run({**PY, ".github/workflows/ci.yml": ci}, [APP]), "ci_triggers")
        self.assertEqual([findings.group(f) for f in got], [5])

    def test_a_prose_comment_naming_a_tool_is_no_commented_check(self):
        ci = wf("[pull_request]", "pytest").replace("      - run: pytest", "      # eslint 8's config trips over x;\n"
                                                    "      - run: pytest")
        self.assertFalse([f for f in run({**PY, ".github/workflows/ci.yml": ci}, [APP])["findings"]
                          if "commented out" in f["text"]])

    def test_dead_noqa_with_no_linter_or_only_one_is_no_lead(self):
        files = {**PY, "app/a.py": "import os  # no" "qa: BLE001\n", ".github/workflows/ci.yml": wf("[pull_request]",
                                                                                                    "pytest")}
        got = kinds(run(files, [APP]), "dead_suppression")
        self.assertEqual([findings.group(f) for f in got], [5])


class MergeTest(unittest.TestCase):
    """One fact said of several components is one line with counts."""

    def test_dead_noqa_across_components(self):
        out = findings.merge_repeats([
            finding(k, n, f"{n}: {c} `noqa` comment{'s' * (c != 1)} silence{'s' * (c == 1)} rules nothing runs",
                    f"{n}: {c} `noqa` comments name 1 rule family nothing runs (BLE {c}): select them plus RUF100 in "
                    "the ruff config, or delete the comments")
            for k, n, c in (("dead_suppression", "a", 3), ("dead_suppression", "b", 10), ("dead_suppression", "c", 1))])
        self.assertEqual(len(out), 1, out)
        self.assertEqual(out[0]["headline"], "b, a, c: 14 `noqa` comments silence rules nothing runs")
        self.assertIn("(b 10, a 3, c 1): select them plus RUF100", out[0]["text"])
        self.assertEqual(len(out[0]["parts"]), 3)

    def test_different_facts_stay_apart(self):
        out = findings.merge_repeats([finding("dead_suppression", "a", "a: 3 `noqa` comments silence rules"),
                                      finding("dead_suppression", "b", "b: 2 `type: ignore[...]` comments silence")])
        self.assertEqual(len(out), 2)


class TeamShapeTest(unittest.TestCase):
    """No pull requests, so no template, CODEOWNERS or review step to check, --full included."""

    FILES: ClassVar[dict] = {**PY, ".github/workflows/ci.yml": wf("[push]", "pytest"),
             "CLAUDE.md": "# Work\n\nThis is a solo project: there are no pull requests.\n"}

    def test_review_checks_are_not_applicable_and_said_once(self):
        r = run(self.FILES, [APP])
        self.assertTrue(all(k["result"] == "na" for k in r["review_process"]), r["review_process"])
        self.assertIn("CLAUDE.md:3", r["review_process"][0]["detail"])
        self.assertEqual(kinds(r, "no_test_prompt") + kinds(r, "unowned_package"), [])
        for full in (False, True):
            md = audit._markdown(r, "", full=full)
            self.assertIn("Pull request checks (template, CODEOWNERS, review process) are left out", md)
            self.assertNotIn("review.pr_template", md)

    def test_a_team_with_pull_requests_keeps_them(self):
        r = run({**PY, "CLAUDE.md": "Open a pull request for each change.\n"}, [APP])
        self.assertIn("fail", {k["result"] for k in r["review_process"]})


IMPORT_TEST = ("import ast\nfrom pathlib import Path\n\n\ndef test_core_never_imports_web():\n"
               "    for path in Path('app').rglob('*.py'):\n        tree = ast.parse(path.read_text())\n"
               "        for node in ast.walk(tree):\n            if isinstance(node, ast.ImportFrom):\n"
               "                assert not (node.module or '').startswith('web')\n")


class RuleTestCreditTest(unittest.TestCase):
    """A CI-run test that parses the source is a custom rule; one asserting imports is a boundary too."""

    def test_an_import_boundary_test_ci_runs(self):
        r = run({**PY, "tests/test_import_boundaries.py": IMPORT_TEST,
                 ".github/workflows/ci.yml": wf("[pull_request]", "pytest")}, [APP])
        got = checks_of(r, "app")
        self.assertEqual(got["l3.verify_in_ci"]["result"], "pass")
        self.assertEqual(got["l2.custom_rules_present"]["result"], "pass", got["l2.custom_rules_present"])
        self.assertIn("tests/test_import_boundaries.py", got["l2.custom_rules_present"]["detail"])
        self.assertEqual(got["l1.boundaries_declared"]["result"], "pass")
        self.assertEqual(got["l1.boundaries_in_ci"]["result"], "pass")
        self.assertTrue(any("test_import_boundaries.py" in e["text"] for e in r["enforced"]))

    def test_an_ast_walk_not_named_for_imports_is_a_custom_rule_only(self):
        r = run({**PY, "tests/test_conventions.py": IMPORT_TEST,
                 ".github/workflows/ci.yml": wf("[pull_request]", "pytest")}, [APP])
        got = checks_of(r, "app")
        self.assertEqual(got["l2.custom_rules_present"]["result"], "pass")
        self.assertEqual(got["l1.boundaries_declared"]["result"], "fail")

    def test_no_credit_when_ci_runs_no_tests_or_the_test_reads_fixtures(self):
        got = checks_of(run({**PY, "tests/test_import_boundaries.py": IMPORT_TEST}, [APP]), "app")
        self.assertEqual(got["l2.custom_rules_present"]["result"], "fail")
        fixture = IMPORT_TEST.replace("Path('app')", "Path('tests/fixtures')")
        got = checks_of(run({**PY, "tests/test_import_boundaries.py": fixture,
                             ".github/workflows/ci.yml": wf("[pull_request]", "pytest")}, [APP]), "app")
        self.assertEqual(got["l2.custom_rules_present"]["result"], "fail")
        self.assertEqual(got["l1.boundaries_declared"]["result"], "fail")


class ProseRuleTest(unittest.TestCase):
    """Thresholds are no checkable rule, an enforced rule gives none, a checkable ban says if it is broken."""

    def prose(self, files):
        return kinds(run(vocab({**PY, ".github/workflows/ci.yml": wf("[pull_request]", "pytest"), **files}), [APP]),
                     "prose_rule")

    def test_a_threshold_is_no_rule(self):
        self.assertEqual(self.prose({"CLAUDE.md": "- Never let `handle_request` take more than 200 ms.\n"}), [])

    def test_a_rule_a_ci_script_already_checks(self):
        rule = {"CLAUDE.md": "- Never call `legacy_save()` from new code.\n"}
        self.assertEqual(len(self.prose(rule)), 1)
        guard = {**rule, "scripts/check.py": "BANNED = ['legacy_save']\n",
                 ".github/workflows/ci.yml": wf("[pull_request]", "pytest", "python scripts/check.py")}
        self.assertEqual(self.prose(guard), [])

    def test_a_ban_says_whether_the_repo_breaks_it(self):
        rule = {"CLAUDE.md": "- Never import from `requests`; use `httpx`.\n"}
        self.assertIn("nothing in the repo breaks it yet", self.prose(rule)[0]["text"])
        got = self.prose({**rule, "app/net.py": "import os\nimport requests\n"})[0]["text"]
        self.assertIn("the repo breaks it now: 1 file (app/net.py:2)", got)


class ShellCliTest(unittest.TestCase):
    """The cli adapter's checks are not applied to a component of shell scripts only."""

    def test_shell_wrappers(self):
        r = run({"bin/backup.sh": "#!/bin/sh\necho hi\n", "bin/cron.sh": "#!/bin/sh\necho hi\n"},
                [{"name": "bin", "stack": "generic", "kind": "cli", "paths": ["bin/**"]}])
        got = checks_of(r, "bin")
        self.assertNotIn("l3.cli_runs_present", got)
        self.assertEqual(got["l3.kind_set"]["result"], "pass")
        self.assertIn(audit.SHELL_CLI_WHY, got["l3.kind_set"]["detail"])

    def test_a_python_cli_keeps_them(self):
        got = checks_of(run(PY, [dict(APP, kind="cli")]), "app")
        self.assertIn("l3.cli_runs_present", got)


class NoPullRequestsTest(unittest.TestCase):
    """The team commits straight to main and no hook runs the checks: nothing checks a change first."""

    FILES: ClassVar[dict] = {**PY, ".github/workflows/ci.yml": wf("[pull_request]", "ruff check .", "pytest")}

    def after(self, files):
        return kinds(run(files, [APP]), "gate_after_merge")

    def test_pull_request_workflows_never_fire_for_this_team(self):
        got = self.after({**self.FILES, "AGENTS.md": "- Commit directly to main.\n"})
        self.assertEqual(len(got), 1, got)
        self.assertEqual(got[0]["evidence"], "AGENTS.md:1")
        self.assertTrue(got[0]["text"].startswith("nothing checks a change before it is on main"))
        self.assertIn("add a pre-push hook running `ruff check .`, `pytest`", got[0]["text"])

    def test_force_pushes_release_branches_or_a_hook_say_nothing(self):
        for prose in ("- Never force-push directly to main.\n", "- Release branches merge straight into main.\n"):
            self.assertEqual(self.after({**self.FILES, "AGENTS.md": prose}), [], prose)
        hook = {**self.FILES, "AGENTS.md": "- Commit directly to main.\n",
                ".pre-commit-config.yaml": "repos:\n  - repo: local\n    hooks:\n      - id: pytest\n"}
        self.assertEqual(self.after(hook), [])

    def test_it_stands_for_the_after_merge_findings(self):
        files = {**PY, ".github/workflows/ci.yml": wf("\n  push:\n    branches: [main]", "pytest"),
                 "AGENTS.md": "Push straight to `main` when tests pass.\n"}
        r = run(files, [APP])
        self.assertEqual(len(kinds(r, "gate_after_merge")), 1)
        self.assertFalse([f for f in kinds(r, "ci_triggers") if "pull requests" in f["text"]])
        self.assertTrue(audit._headline(r, None)[2].startswith("Worth doing first: nothing checks a change"),
                        audit._headline(r, None))


class TestFolderFilesTest(unittest.TestCase):
    """A README in a tests folder is no test file."""

    def test_readme_is_not_counted(self):
        files = {"package.json": json.dumps({"name": "w", "scripts": {"test": "vitest"}}), "src/a.ts": "export const a = 1\n",
                 "tests/a.test.ts": "test('a', () => {})\n", "tests/README.md": "# tests\n",
                 ".github/workflows/ci.yml": wf("[pull_request]", "echo hi")}
        got = [f for f in run(files, [{"name": "w", "stack": "typescript", "paths": ["**"]}])["findings"]
               if "never run in CI" in f["headline"]]
        self.assertTrue(got)
        self.assertIn("1 test file,", got[0]["headline"])


class RemedyToolTest(unittest.TestCase):
    """A missing linter's remedy names the tool."""

    def test_python_linter(self):
        got = checks_of(run(PY, [APP]), "app")["l2.linter_configured"]
        self.assertEqual(got["result"], "fail")
        self.assertIn("Add ruff", got["remedy"])
        self.assertNotIn(findings.ADAPTER_SUPPORTS, got["remedy"])


if __name__ == "__main__":
    unittest.main()
