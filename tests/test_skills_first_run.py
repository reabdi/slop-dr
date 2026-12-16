"""First-run wording in the encode skill, and the shape of the plugin eval suite. Run from the repository root."""
import re
import unittest
from pathlib import Path

ENCODE = Path("skills/encode/SKILL.md")
EVALS = Path("evals")
CASES = ["01-dry-run", "02-first-audit", "03-first-encode"]


def read(path: Path) -> str:
    """The file with every run of whitespace as one space, so line wrapping does not matter."""
    return " ".join(path.read_text().split())


class EncodeFirstCorrectionTest(unittest.TestCase):
    def test_offers_candidates_when_none_in_mind(self):
        step0 = read(ENCODE).split("## 0. Get the correction")[1].split("## 1.")[0]
        for needle in ["When they have no correction in mind", "slopdr garden --repo .", "slopdr harvest --repo .",
                       "`## Instruction files`", "`<file>:<line>: <text>`", "at most three candidates",
                       "rank them by how checkable they are", "where it came from", "pick one or decline",
                       "nothing to encode in this run", "two-pull-request rule"]:
            self.assertIn(needle, step0)
        # Garden reads the config, which "Before you start" creates; step 0 must come after it.
        text = read(ENCODE)
        self.assertLess(text.index("## Before you start"), text.index("## 0. Get the correction"))


class PluginEvalSuiteTest(unittest.TestCase):
    def test_each_case_is_complete(self):
        for name in CASES:
            with self.subTest(case=name):
                case = EVALS / name
                yaml = (case / "case.yaml").read_text()
                self.assertIn('schema_version: "1.0"', yaml)
                script = re.search(r"scaffold_script: (\S+)", yaml).group(1)
                self.assertTrue((case / script).is_file())
                prompt = (case / "prompt.md").read_text()
                self.assertTrue(prompt.startswith("---\n"))
                self.assertIn("allowed_tools:", prompt)
                self.assertTrue(prompt.split("---", 2)[2].strip())
                graders = sorted((case / "graders").glob("*.md"))
                self.assertTrue(graders)
                for grader in graders:
                    self.assertRegex(grader.read_text(), r"\A---\ntype: (file_exists|regex|llm|tool_used)\n")

    def test_graders_check_files_not_just_words(self):
        """Each case has at least one deterministic file grader, the outcome the newcomer path promises."""
        expected = {"01-dry-run": ["path: .slop-dr/**", "exists: false"],
                    "02-first-audit": ["path: .slop-dr/audit.md"],
                    "03-first-encode": ["path: .slop-dr/ledger/*", "path: .slop-dr/config.json"]}
        for name, needles in expected.items():
            text = "\n".join(g.read_text() for g in (EVALS / name / "graders").glob("*.md"))
            for needle in needles:
                self.assertIn(needle, text, name)

    def test_fixture_repo_is_staged_from_the_suite(self):
        fixture = EVALS / "fixtures" / "newcomer-repo"
        for path in ["CLAUDE.md", "app/http_client.py", "app/weather.py", "tests/test_weather.py"]:
            self.assertTrue((fixture / path).is_file(), path)
        self.assertFalse((fixture / ".slop-dr").exists())
        for name in CASES:
            self.assertIn("../fixtures/newcomer-repo/.", (EVALS / name / "setup.sh").read_text())


if __name__ == "__main__":
    unittest.main()


class ProveTrailerOnHeadTest(unittest.TestCase):
    def test_trailer_goes_on_the_pull_requests_head_commit(self):
        step7 = read(Path("skills/prove/SKILL.md")).split("## 7. Write the summary")[1].split("## 8.")[0]
        for needle in ["the pull request's head", "Commit everything else for the pull request first",
                       "slopdr prove status --repo .", "add the trailer to the last commit",
                       "Any commit after it makes the evidence stale for the tier"]:
            self.assertIn(needle, step7)
