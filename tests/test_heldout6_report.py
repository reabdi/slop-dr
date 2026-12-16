"""Report wording and ranking, and the audit skill."""
import json
import subprocess
import unittest
from pathlib import Path

from slopdr import audit
from tests.helpers import _tempdir, commit_all, make_repo

AUDIT_SKILL = Path("skills/audit/SKILL.md")
PUSH_PYTEST = "on: [push]\njobs:\n  t:\n    runs-on: x\n    steps:\n      - run: pytest\n"
GENERATED = {".slop-dr/levels.json": "{}\n", ".slop-dr/bin/check.py": "", ".slop-dr/rules/r.yml": "x: 1\n"}


def cfg(kind: str = "library", sensitive: bool = False) -> str:
    return json.dumps({"version": 1, "components": [{"name": "app", "stack": "python", "kind": kind,
                                                     "paths": ["src/**", "tests/**"], "sensitive": sensitive}]})


def run(files: dict[str, str]) -> tuple[dict, str]:
    repo = make_repo({".slop-dr/config.json": cfg(), "src/a.py": "", "tests/test_a.py": "def test_a(): pass\n",
                      **files})
    result = audit.run_audit(repo, full=True)
    return result, (repo / ".slop-dr/audit.md").read_text()


def row(md: str) -> str:
    return next(line for line in md.splitlines() if line.startswith("| app "))


class HonestLayer3Test(unittest.TestCase):
    def test_tests_in_ci_shown_instead_of_a_level(self):
        result, md = run({".github/workflows/t.yml": PUSH_PYTEST})
        self.assertTrue(row(md).endswith("| tests run in CI |"), row(md))
        self.assertEqual(result["components"][0]["levels"]["3"], 3)  # the level math is unchanged

    def test_tests_not_in_ci(self):
        _, md = run({})
        self.assertTrue(row(md).endswith("| tests not run in CI |"), row(md))
        self.assertIn("- app layer 3: l3.verify_in_ci (tests not run in CI)", md)
        self.assertNotIn("app layer 3 -> level", md)

    def test_since_the_last_audit_shows_tests_not_a_level(self):
        # unclassified first (layer 3 scored at a level), then the honest kind: the change line must not read
        # "-> 1 of 1 (level 3)"
        repo = make_repo({".slop-dr/config.json": cfg("unclassified"), "src/a.py": "",
                          "tests/test_a.py": "def test_a(): pass\n", ".github/workflows/t.yml": PUSH_PYTEST})
        audit.run_audit(repo, full=True)
        (repo / ".slop-dr/config.json").write_text(cfg())
        audit.run_audit(repo, full=True)
        since = (repo / ".slop-dr/audit.md").read_text().split("## Since the last audit", 1)[1].split("\n## ", 1)[0]
        line = next(ln for ln in since.splitlines() if ln.startswith("- app layer 3"))
        self.assertTrue(line.endswith("-> tests run in CI"), line)

    def test_unclassified_keeps_its_level(self):
        repo = make_repo({".slop-dr/config.json": cfg("unclassified"), "src/a.py": "",
                          ".github/workflows/t.yml": PUSH_PYTEST})
        audit.run_audit(repo, full=True)
        self.assertIn("(level", row((repo / ".slop-dr/audit.md").read_text()).rsplit("|", 2)[1])


class ObservedRankTest(unittest.TestCase):
    def test_codeowners_finding_ranks_after_scored_gaps(self):
        result, md = run({"CODEOWNERS": "/.github/ @a\n"})
        self.assertIn("unowned_package", [f["kind"] for f in result["findings"]])
        steps = [s for s in md.split("Next steps:\n", 1)[1].split("\n\n", 1)[0].splitlines() if s[0].isdigit()]
        # three scored gaps fill the three steps: the observed finding comes after them, so it is not shown
        self.assertEqual([s[:8] for s in steps], ["1. app: ", "2. app: ", "3. app: "], steps)

    def test_order_strong_gaps_observed_weak(self):
        def f(kind):
            return {"kind": kind, "headline": kind, "evidence": "x"}
        result = {"components": [], "config_reviewed": True, "findings": [f("unowned_package"), f("prose_rule")],
                  "gaps": [{"component": "app", "id": "l2.x", "detail": "gap", "remedy": ""}]}
        self.assertEqual(audit._headline(result, None)[-3:],
                         ["1. app: gap", "2. unowned_package (x)", "3. prose_rule (x)"])


class TriggerWordingTest(unittest.TestCase):
    def test_other_events_named(self):
        result, _ = run({
            ".github/workflows/close.yml": "on:\n  issues:\n    types: [labeled]\njobs:\n  c:\n    steps:\n"
                                           "      - run: echo hi\n",
            ".github/workflows/rel.yml": "on:\n  release:\n  workflow_dispatch:\njobs:\n  c:\n    steps:\n"
                                         "      - run: echo hi\n",
            ".github/workflows/nightly.yml": "on:\n  schedule:\n    - cron: '0 0 * * *'\njobs:\n  c:\n"
                                             "    steps:\n      - run: echo hi\n"})
        warnings = result["warnings"]
        self.assertIn("1 workflow runs on issues, not on push or pull request, and is not counted: close.yml",
                      warnings)
        self.assertIn("1 workflow runs on release, not on push or pull request, and is not counted: rel.yml",
                      warnings)
        self.assertIn("1 workflow runs only on manual or scheduled triggers and is not counted: nightly.yml",
                      warnings)


class CodeownersRemedyTest(unittest.TestCase):
    def test_existing_file_is_extended_and_generated_slop_dr_files_not_counted(self):
        result, _ = run({"CODEOWNERS": "/.github/ @a\n/.slop-dr/config.json @a\n",
                         ".github/workflows/t.yml": PUSH_PYTEST, **GENERATED})
        got = next(r for r in result["review_process"] if r["id"] == "review.codeowners")
        self.assertEqual(got["result"], "pass", got["detail"])  # generated .slop-dr/ files need no owner
        result, _ = run({"CODEOWNERS": "/nothing/ @a\n", ".github/workflows/t.yml": PUSH_PYTEST, **GENERATED})
        got = next(r for r in result["review_process"] if r["id"] == "review.codeowners")
        self.assertEqual(got["result"], "fail")
        self.assertIn("2 paths have no owner in CODEOWNERS: .github/workflows/t.yml, .slop-dr/config.json",
                      got["detail"])
        self.assertTrue(got["remedy"].startswith("Extend CODEOWNERS so that it assigns an owner"), got["remedy"])
        self.assertIn(".slop-dr/config.json", got["remedy"])
        self.assertNotIn("Add a CODEOWNERS file", got["remedy"])

    def test_owned_nothing_fails_on_the_unowned_config(self):
        result, _ = run({"CODEOWNERS": "/nothing/ @a\n", **GENERATED})
        got = next(r for r in result["review_process"] if r["id"] == "review.codeowners")
        self.assertEqual((got["result"], got["detail"]),
                         ("fail", "1 paths have no owner in CODEOWNERS: .slop-dr/config.json"))

    def test_missing_file_is_added(self):
        result, _ = run({})
        got = next(r for r in result["review_process"] if r["id"] == "review.codeowners")
        self.assertTrue(got["remedy"].startswith("Add a CODEOWNERS file"), got["remedy"])


class ShallowHistoryTest(unittest.TestCase):
    def test_shallow_clone_says_so(self):
        origin = make_repo({".slop-dr/config.json": cfg(), "src/a.py": ""})
        for i in range(3):
            (origin / "src/a.py").write_text(str(i))
            commit_all(origin, f"c{i}")
        clone = _tempdir() / "c"
        subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{origin}", str(clone)], check=True)
        result = audit.run_audit(clone, full=True)
        self.assertEqual(result["metrics"]["shallow_commits"], 1)
        md = (clone / ".slop-dr/audit.md").read_text()
        self.assertIn("- Revert rate (shallow clone: 1 commit read): ", md)
        self.assertIn("- Verified commits (shallow clone: 1 commit read): ", md)
        self.assertIn("- Reverts answered by a ledger entry (shallow clone: 1 commit read): ", md)

    def test_full_history_unchanged(self):
        result, md = run({})
        self.assertIsNone(result["metrics"]["shallow_commits"])
        self.assertIn("- Revert rate (last 200 commits): ", md)


class AuditSkillTest(unittest.TestCase):
    def test_wording(self):
        text = " ".join(AUDIT_SKILL.read_text().split())
        for needle in ["`nyc`, `c8`, or `coverage run`", "type-checks every file its `dts` entries import", "Never name a build command under `typechecker`",
                       "never blocks a declared fail", "read every push and pull-request workflow", "`does not reach` this component",
                       "find which tool really enforces the rule", "`ng build` type-checks", "`typing_checkers`",
                       "remove the entry and declare instead", "name that script for each tool it runs",
                       "A `tools` entry also counts for the matching `*_configured` check", "tests run in CI",
                       "not on push or pull request"]:
            self.assertIn(needle, text)
