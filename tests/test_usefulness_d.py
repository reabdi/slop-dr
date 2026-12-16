"""Usefulness design D: adoption and review process fold into one line until the config is committed; two review
results stay visible as findings; the testing prompt accepts checklist items and synonyms."""
import io
import json
import re
import unittest
from contextlib import redirect_stdout

from slopdr import audit
from slopdr.__main__ import main
from tests.helpers import commit_all, make_repo

CFG = {"version": 1, "components": [{"name": "app", "stack": "python", "paths": ["src/**"], "sensitive": False}]}
# a count of zero is left out of the line
NOT_SHOWN = re.compile(r"Not shown: the Guardrails table and its next steps(?:, (\d+) adoption steps?)?(?:, (\d+) "
                       r"review-process checks?)? and the metrics \(see (?:audit\.json, or )?--full\)\.")


def repo_with(extra: dict[str, str]):
    """A repo whose config is present and not committed (as in a first dry run)."""
    repo = make_repo({"src/a.py": "", **extra})
    (repo / ".slop-dr").mkdir()
    (repo / ".slop-dr/config.json").write_text(json.dumps(CFG))
    return repo


def pr_template(repo):
    return next(r for r in audit.run_audit(repo, write=False)["review_process"] if r["id"] == "review.pr_template")


def kinds(repo):
    return [f["kind"] for f in audit.run_audit(repo, write=False)["findings"]]


class TestingPromptTest(unittest.TestCase):
    # wordings reviewers reported as false fails, in invented templates
    ASKS = ("## Summary\n\n## Checklist\n\n- [ ] Tested locally with `pnpm test`\n",
            "## Checklist\n- [x] I've added a test for each change\n",
            "## Summary\n\n## Verification\n\nWhat you ran.\n",
            "## Validation\n\nThe commands you ran and the CI status.\n",
            "<!-- Describe the change and how you tested it. -->\n",
            "- [ ] update tests\n- [ ] update docs\n",
            "## Test plan\n",
            "## Description\n\nHow tested:\n",
            "### Verify\n")

    def test_checklist_items_and_synonyms_count(self):
        for text in self.ASKS:
            got = pr_template(repo_with({".github/pull_request_template.md": text}))
            self.assertNotIn("testing", got["detail"], text)

    def test_risk_and_revert_still_need_headings(self):
        got = pr_template(repo_with({".github/pull_request_template.md": "- [ ] tests pass\nrisk: low\n"}))
        self.assertEqual(got["result"], "fail")
        self.assertIn("risk, how to revert", got["detail"])

    def test_no_prompt_is_a_finding(self):
        text = ("## Summary\n\n## Checklist\n- [ ] Rebased on the latest main\n- [ ] Changelog entry\n"
                "- [ ] Read the [guide](https://example.invalid/docs/validation/contributing/)\n")
        repo = repo_with({".github/pull_request_template.md": text})
        got = pr_template(repo)
        self.assertEqual(got["result"], "fail")
        self.assertIn("testing", got["detail"])
        found = [f for f in audit.run_audit(repo, write=False)["findings"] if f["kind"] == "no_test_prompt"]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["evidence"], ".github/pull_request_template.md")

    def test_no_finding_when_it_asks_or_there_is_no_template(self):
        self.assertNotIn("no_test_prompt", kinds(repo_with({})))
        self.assertNotIn("no_test_prompt", kinds(repo_with({"pull_request_template.md": self.ASKS[0]})))

    def test_never_picked_first(self):
        repo = repo_with({"pull_request_template.md": "## Summary\n"})
        result = audit.run_audit(repo, write=False)
        first = audit._first(result)
        self.assertTrue(first is None or first["kind"] != "no_test_prompt")
        self.assertIn("no_test_prompt", audit.OBSERVED_FINDINGS)


class FoldTest(unittest.TestCase):
    def test_uncommitted_folds_into_one_line(self):
        repo = repo_with({"CODEOWNERS": "/docs/ @a\n", "pull_request_template.md": "## Summary\n"})
        md = audit.dry_run(repo)
        self.assertNotIn("## Review process (observed)", md)
        self.assertNotIn(f"## {audit.ADOPTING}", md)
        last = md.rstrip("\n").splitlines()[-1]
        m = NOT_SHOWN.fullmatch(last)
        self.assertTrue(m, last)
        result = audit.run_audit(repo, write=False)
        _, adopting = audit._split(result)
        tier = [r for r in result["review_process"] if r["id"] in audit.ADOPTION and r["result"] == "fail"]
        steps = len({(g["id"], g["remedy"]) for g in adopting}) + len(tier)
        review = len([r for r in result["review_process"] if r["id"] not in audit.ADOPTION])
        self.assertEqual((int(m[1] or 0), int(m[2] or 0)), (steps, review))
        # the two review results kept as findings
        findings = md.split("## Findings", 1)[1].split("\n## ", 1)[0]
        self.assertIn("no owner in CODEOWNERS", findings)
        self.assertIn("pull_request_template.md", findings)
        self.assertNotIn("## Metrics", md)  # behind --full

    def test_audit_json_keeps_everything(self):
        repo = repo_with({})
        audit.run_audit(repo)
        data = json.loads((repo / ".slop-dr/audit.json").read_text())
        self.assertEqual(len(data["review_process"]), 4)
        self.assertTrue(any(g["adoption"] for g in data["gaps"]))
        self.assertIn("verified_commits", data["metrics"])
        self.assertTrue(NOT_SHOWN.search((repo / ".slop-dr/audit.md").read_text()))

    def test_full_shows_them(self):
        repo = repo_with({})
        md = audit.dry_run(repo, full=True)
        self.assertIn("## Review process (observed)", md)
        self.assertIn(f"## {audit.ADOPTING}", md)
        self.assertIn("- Verified commits", md)
        self.assertNotIn("Not shown:", md)
        audit.run_audit(repo, full=True)
        self.assertIn("## Review process (observed)", (repo / ".slop-dr/audit.md").read_text())

    def test_cli_full_flag(self):
        repo = repo_with({})
        for flags, shown in (([], False), (["--full"], True)):
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertFalse(main(["audit", "--dry-run", "--repo", str(repo), *flags]))
            self.assertEqual("## Review process (observed)" in out.getvalue(), shown, flags)

    def test_committed_config_shows_everything(self):
        # A committed config folds too, with no adoption step left out (they are gaps then)
        repo = repo_with({})
        audit.run_audit(repo)
        commit_all(repo, "adopt")
        audit.run_audit(repo)
        md = (repo / ".slop-dr/audit.md").read_text()
        self.assertIsNone(NOT_SHOWN.search(md)[1])
        audit.run_audit(repo, full=True)
        md = (repo / ".slop-dr/audit.md").read_text()
        self.assertIn("## Review process (observed)", md)
        self.assertIn("- Revert rate", md)
        self.assertNotIn("Not shown:", md)

    def test_no_config_folds(self):
        self.assertTrue(NOT_SHOWN.search(audit.dry_run(make_repo({"src/a.py": ""}))))


if __name__ == "__main__":
    unittest.main()
