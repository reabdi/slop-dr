"""Milestone 1: observed checks, review-process checks, the verification stamp metric, observed patterns."""
import json
import subprocess
import unittest
from unittest import mock

from slopdr import audit, gitstats
from slopdr.adapters import Check, load_adapters
from tests.helpers import commit_all, make_repo

CFG = {"version": 1, "components": [{"name": "app", "stack": "python", "paths": ["src/**"], "sensitive": False}]}
TEMPLATE = "## Summary\n\n## How it was tested\n\n## Risk\n\n## How to roll back\n"


def repo_with(extra: dict[str, str], cfg: dict = CFG):
    return make_repo({".slop-dr/config.json": json.dumps(cfg), "src/a.py": "", **extra})


def review(result) -> dict:
    return {r["id"]: r for r in result["review_process"]}


class ObservedCheckTest(unittest.TestCase):
    def test_level_ignores_observed_checks(self):
        ok = Check("a", 1, 1, "c", "pass", "", "")
        bad = Check("b", 1, 1, "c", "fail", "fix", "", observed=True)
        self.assertEqual(audit._level([ok, bad], 1), 3)
        self.assertIsNone(audit._level([bad], 1))

    def test_observed_check_is_reported_but_not_counted(self):
        bad = Check("l1.zz_observed", 1, 1, "app", "fail", "fix it", "broken", observed=True)
        repo = repo_with({})
        with mock.patch.object(audit, "standard_checks", side_effect=lambda *a, **k: [bad]):
            result = audit.run_audit(repo, full=True)
        comp = result["components"][0]
        entry = next(k for k in comp["checks"] if k["id"] == "l1.zz_observed")
        self.assertTrue(entry["observed"])
        self.assertNotIn("l1.zz_observed", [g["id"] for g in result["gaps"]])
        counted = [k for k in comp["checks"] if k["layer"] == 1 and not k["observed"]]
        self.assertEqual(comp["progress"]["1"][1], len(counted))
        md = (repo / ".slop-dr/audit.md").read_text()
        observed = md.split("## Review process (observed)")[1].split("\n## ")[0]
        self.assertIn("**app** `l1.zz_observed` (observed): fail", observed)
        self.assertNotIn("l1.zz_observed", md.split("## Review process (observed)")[0])

    def test_changes_list_observed_checks_separately(self):
        previous = {"commit": None, "review": {"review.x": "fail"}, "components": {"a": {
            "cells": {"1": (1, 1, 3), "2": (0, 0, None), "3": (0, 0, None)},
            "checks": {"l1.x": "pass", "l1.obs": "fail"}}}}
        current = [{"name": "a", "progress": {"1": [1, 1], "2": [0, 0], "3": [0, 0]},
                    "levels": {"1": 3, "2": None, "3": None},
                    "checks": [{"id": "l1.x", "result": "pass", "observed": False},
                               {"id": "l1.obs", "result": "pass", "observed": True}]}]
        got = audit._changes(previous, current, [{"id": "review.x", "result": "pass", "observed": True}])
        self.assertEqual(got["now_passing"], [])
        self.assertEqual(got["observed"], [{"component": "a", "id": "l1.obs", "before": "fail", "after": "pass"},
                                           {"component": None, "id": "review.x", "before": "fail", "after": "pass"}])

    def test_old_audit_json_without_observed_keys_is_readable(self):
        repo = repo_with({})
        audit.run_audit(repo)
        path = repo / ".slop-dr/audit.json"
        data = json.loads(path.read_text())
        data.pop("review_process")
        for c in data["components"]:
            for k in c["checks"]:
                k.pop("observed")
                k["result"] = "pass"
        path.write_text(json.dumps(data))
        result = audit.run_audit(repo)
        self.assertTrue(result["changes"]["now_failing"])
        self.assertEqual(result["changes"]["observed"], [])


class PrTemplateTest(unittest.TestCase):
    def test_all_sections_pass(self):
        got = review(audit.run_audit(repo_with({".github/pull_request_template.md": TEMPLATE})))
        self.assertEqual(got["review.pr_template"]["result"], "pass")
        self.assertTrue(got["review.pr_template"]["observed"])

    def test_missing_sections_are_named(self):
        repo = repo_with({"docs/pull_request_template.md": "# Testing notes\nrisk: none\n### Undo\n"})
        got = review(audit.run_audit(repo))["review.pr_template"]
        self.assertEqual(got["result"], "fail")
        self.assertIn("risk", got["detail"])
        self.assertNotIn("revert", got["detail"])
        self.assertTrue(got["remedy"])

    def test_no_template(self):
        got = review(audit.run_audit(repo_with({})))["review.pr_template"]
        self.assertEqual(got["result"], "fail")
        self.assertIn("no pull request template", got["detail"])

    def test_rollback_spellings(self):
        for word in ("Revert", "Rollback", "Roll back", "UNDO"):
            text = f"## Tests\n## Risks\n## {word}\n"
            got = review(audit.run_audit(repo_with({"pull_request_template.md": text})))["review.pr_template"]
            self.assertEqual(got["result"], "pass", word)


class CodeownersMatchTest(unittest.TestCase):
    def owners(self, text, path):
        return audit._owners(audit._codeowners_rules(text), path)

    def test_patterns(self):
        cases = [
            ("* @a", "x/y/z.py", True),
            ("*.yml @a", ".github/workflows/ci.yml", True),
            ("*.yml @a", "src/a.py", False),
            ("/src/ @a", "src/deep/a.py", True),
            ("/src/ @a", "lib/src/a.py", False),
            ("src/ @a", "lib/src/a.py", True),
            ("docs/* @a", "docs/a.md", True),
            ("docs/* @a", "docs/sub/a.md", False),
            ("src/** @a", "src/deep/a.py", True),
            ("src/** @a", "srcx/a.py", False),
            ("**/logs @a", "a/b/logs/x.txt", True),
            ("/.slop-dr/config.json @a", ".slop-dr/config.json", True),
            ("/.github/ @a", ".github/workflows/ci.yml", True),
            ("/src @a", "src/a.py", True),
        ]
        for text, path, owned in cases:
            self.assertEqual(bool(self.owners(text, path)), owned, (text, path))

    def test_last_match_wins_and_no_owner_unassigns(self):
        text = "# comment\n* @a\n/src/gen/\n"
        self.assertFalse(self.owners(text, "src/gen/x.py"))
        self.assertEqual(self.owners(text, "src/x.py"), ["@a"])
        self.assertEqual(self.owners("* @a\n*.py @b @c # trailing\n", "x.py"), ["@b", "@c"])


class CodeownersCheckTest(unittest.TestCase):
    def test_pass_when_everything_is_owned(self):
        repo = repo_with({".github/CODEOWNERS": "/.github/ @a\n/.slop-dr/ @a\n",
                          ".github/workflows/ci.yml": "on: push\n"})
        self.assertEqual(review(audit.run_audit(repo))["review.codeowners"]["result"], "pass")

    def test_unowned_paths_named(self):
        cfg = {"version": 1, "components": [{"name": "app", "stack": "python", "paths": ["src/**"],
                                             "sensitive": True}]}
        files = {f"src/m{i}.py": "" for i in range(7)}
        repo = repo_with({"CODEOWNERS": "/.github/ @a\n", ".github/workflows/ci.yml": "on: push\n", **files}, cfg)
        got = review(audit.run_audit(repo))["review.codeowners"]
        self.assertEqual(got["result"], "fail")
        self.assertIn("9 paths have no owner", got["detail"])
        self.assertIn(".slop-dr/config.json, src/a.py, src/m0.py, src/m1.py, src/m2.py", got["detail"])
        self.assertNotIn("src/m3.py", got["detail"])

    def test_first_location_wins(self):
        repo = repo_with({".github/CODEOWNERS": "/nothing/ @a\n", "CODEOWNERS": "* @a\n"})
        self.assertEqual(review(audit.run_audit(repo))["review.codeowners"]["result"], "fail")

    def test_missing_file(self):
        got = review(audit.run_audit(repo_with({})))["review.codeowners"]
        self.assertEqual((got["result"], got["detail"]), ("fail", "no CODEOWNERS file"))


class ReviewMdTest(unittest.TestCase):
    def test_present(self):
        got = review(audit.run_audit(repo_with({"REVIEW.md": "Check the migrations.\n"})))["review.review_md"]
        self.assertEqual(got["result"], "pass")

    def test_missing_or_ignored(self):
        for extra in ({}, {"REVIEW.md": "x\n", ".gitignore": "REVIEW.md\n"}):
            got = review(audit.run_audit(repo_with(extra)))["review.review_md"]
            self.assertEqual(got["result"], "fail")
            self.assertIn("short", got["remedy"])


class ReviewSectionTest(unittest.TestCase):
    def test_section_sorted_and_after_next_steps(self):
        repo = repo_with({})
        result = audit.run_audit(repo, full=True)
        self.assertEqual([r["id"] for r in result["review_process"]],
                         ["review.codeowners", "review.pr_template", "review.review_md", "review.tier_in_ci"])
        md = (repo / ".slop-dr/audit.md").read_text()
        self.assertLess(md.index("## Next steps"), md.index("## Review process (observed)"))
        self.assertLess(md.index("## Review process (observed)"), md.index("## Top gaps"))
        self.assertIn("- `review.review_md` (observed): fail", md)
        self.assertNotIn("review.", "".join(g["id"] for g in result["gaps"]))


def git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


def tree(repo):
    return subprocess.run(["git", "rev-parse", "HEAD^{tree}"], cwd=repo, capture_output=True, text=True).stdout.strip()


class StampStatsTest(unittest.TestCase):
    def test_counts(self):
        repo = make_repo({"a.txt": "1"})
        (repo / "a.txt").write_text("2")
        git(repo, "add", "-A")
        t = subprocess.run(["git", "write-tree"], cwd=repo, capture_output=True, text=True).stdout.strip()
        commit_all(repo, f"two\n\nSlop-Dr-Verified: proven tree={t}")
        (repo / "a.txt").write_text("3")
        commit_all(repo, f"three\n\nSlop-Dr-Verified: partly-proven tree={t}")
        commit_all(repo, "four\n\nSlop-Dr-Verified: none")
        git(repo, "checkout", "-q", "-b", "side")
        commit_all(repo, "side")
        git(repo, "checkout", "-q", "-")
        commit_all(repo, "five")
        git(repo, "merge", "-q", "--no-ff", "-m", f"merge\n\nSlop-Dr-Verified: proven tree={tree(repo)}", "side")
        self.assertEqual(gitstats.stamp_stats(repo, 200), {"commits": 6, "stamped": 3, "matching": 1, "proven": 1,
                                                              "none": 1})
        self.assertEqual(gitstats.stamp_stats(repo, 2)["commits"], 1)  # the merge fills one slot of the window

    def test_no_git(self):
        repo = make_repo({"a.txt": ""}, git=False)
        self.assertEqual(gitstats.stamp_stats(repo, 200),
                         {"commits": 0, "stamped": 0, "matching": 0, "proven": 0, "none": 0})

    def test_metric_in_audit(self):
        repo = repo_with({})
        result = audit.run_audit(repo, full=True)
        self.assertEqual(result["metrics"]["verified_commits"],
                         {"commits": 1, "stamped": 0, "matching": 0, "proven": 0, "none": 0})
        md = (repo / ".slop-dr/audit.md").read_text()
        self.assertIn("- Verified commits (last 200): 0 of 1 carry proven evidence for their own tree (0 stamped; "
                      "merge commits skipped)", md)


class ObservedPatternTest(unittest.TestCase):
    def test_observed_patterns_do_not_need_a_baseline(self):
        real = load_adapters()
        meta = dict(real["python"].meta)
        meta["suppressions"] = [{"name": "test-skip-py", "regex": r"@pytest\.mark\.skip\b", "globs": ["*.py"],
                                 "observed": True}]
        patched = {**real, "python": type(real["python"])(**{**vars(real["python"]), "meta": meta})}
        repo = repo_with({"src/a.py": "@pytest.mark.skip\ndef test_x(): pass\n",
                          ".github/workflows/ci.yml": "on: push\njobs:\n  t:\n    runs-on: x\n    steps:\n"
                                                      "      - run: python3 .slop-dr/bin/check.py check\n"})
        with mock.patch.object(audit, "load_adapters", return_value=patched):
            result = audit.run_audit(repo)
        got = next(k for k in result["components"][0]["checks"] if k["id"] == "l1.suppressions_ratcheted")
        self.assertEqual(got["result"], "pass", got)
        self.assertEqual(result["metrics"]["suppressions"], 0)
        meta["suppressions"][0]["observed"] = False
        with mock.patch.object(audit, "load_adapters", return_value=patched):
            result = audit.run_audit(repo)
        got = next(k for k in result["components"][0]["checks"] if k["id"] == "l1.suppressions_ratcheted")
        self.assertEqual(got["result"], "fail")


if __name__ == "__main__":
    unittest.main()
