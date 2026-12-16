"""Skill wording, REVIEW.md, and PR template. Run from the repository root."""
import re
import unittest
from pathlib import Path

ENCODE = Path("skills/encode/SKILL.md")
VERIFY_INIT = Path("skills/verify-init/SKILL.md")
AUDIT = Path("skills/audit/SKILL.md")
SCAFFOLDS = [Path("adapters/components/ui/scaffold.md"), Path("adapters/components/agent-pipeline/scaffold.md")]
ROUNDS = "three fix rounds"
HAND_OFF = "stop and hand the decision to the person, with what you tried"
FLAKY = "Never skip, sleep on, or retry a failing or flaky test to get a pass"
FLAKY_CAUSE = "find the cause, or delete the test and record why"


def read(path: Path) -> str:
    """The file with every run of whitespace as one space, so line wrapping does not matter."""
    return " ".join(path.read_text().split())


class SkillsM1Test(unittest.TestCase):
    def test_e1_fix_rounds_are_capped(self):
        for path in [ENCODE, VERIFY_INIT, *SCAFFOLDS]:
            with self.subTest(path=path):
                text = read(path)
                self.assertIn(ROUNDS, text)
                self.assertIn(HAND_OFF, text)

    def test_e1_generated_skills_forbid_hiding_flaky_tests(self):
        for path in SCAFFOLDS:
            with self.subTest(path=path):
                text = read(path)
                self.assertIn(FLAKY, text)
                self.assertIn(FLAKY_CAUSE, text)

    def test_e1_encode_sends_reviewer_prose_to_review_md(self):
        text = read(ENCODE)
        for needle in ["aimed at reviewers", "`REVIEW.md`", "create it if it is missing", "keep it short",
                       "aimed at the agent"]:
            self.assertIn(needle, text)

    def test_e1_audit_describes_observed_review_process(self):
        text = read(AUDIT)
        for needle in ["## Review process (observed)", "`review.pr_template`", "`review.codeowners`",
                       "`review.review_md`", "observed checks never change a level"]:
            self.assertIn(needle, text)

    def test_e2_review_md(self):
        path = Path("REVIEW.md")
        lines = path.read_text().splitlines()
        self.assertLess(len(lines), 40)
        text = read(path)
        for needle in ["false pass", "sensitive", "standard library", "docs", "`tests/fixtures/`",
                       "file and line", "nits", "count of findings"]:
            self.assertIn(needle, text)

    def test_e3_pr_template_sections_in_order(self):
        headings = re.findall(r"^## (.+)$", Path(".github/pull_request_template.md").read_text(), re.M)
        self.assertEqual(headings, ["What was wrong, or what is new", "What changed", "How it was checked and tested",
                                    "Risk", "How to revert", "Effect on audit output", "Checklist"])
        # Package C's review.pr_template matches headings containing "test", "risk", and "revert".
        lowered = [h.lower() for h in headings]
        for word in ["test", "risk", "revert"]:
            self.assertTrue(any(word in h for h in lowered), word)


if __name__ == "__main__":
    unittest.main()
