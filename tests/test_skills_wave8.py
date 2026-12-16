"""Skill and scaffold wording. Run from the repository root."""
import re
import unittest
from pathlib import Path

PROVE = Path("skills/prove/SKILL.md")
AUDIT = Path("skills/audit/SKILL.md")
ENCODE = Path("skills/encode/SKILL.md")
UI_PROVE = Path("adapters/components/ui/prove.md")
UI_SCAFFOLD = Path("adapters/components/ui/scaffold.md")
PIPELINE_PROVE = Path("adapters/components/agent-pipeline/prove.md")
PYTHON = Path("adapters/stacks/python/scaffold.md")


def read(path: Path) -> str:
    """The file with every run of whitespace as one space, so line wrapping does not matter."""
    return " ".join(path.read_text().split())


class SkillsWave8Test(unittest.TestCase):
    def test_m1_partly_proven_is_described(self):
        for path in [PROVE, UI_PROVE, PIPELINE_PROVE]:
            with self.subTest(path=path):
                self.assertIn("**Result: partly proven.**", read(path))
        text = read(PROVE)
        for needle in ["`unreachable`", "(declared unreachable)", "1 declared unreachable was not"]:
            self.assertIn(needle, text)

    def test_m2_unready_evidence_is_redone(self):
        text = read(PROVE)
        for needle in ["exercise the entries again", "before the doctor passed",
                       "(readiness did not pass; this evidence may be about a stale or unready build)"]:
            self.assertIn(needle, text)

    def test_m3_native_only_code(self):
        for path in [PROVE, UI_PROVE, PIPELINE_PROVE, UI_SCAFFOLD]:
            with self.subTest(path=path):
                self.assertIn("`native_only`", read(path))
        note = re.search(r"\*\*React Native through Expo web\.\*\*(.*?)\*\*", read(UI_SCAFFOLD)).group(1)
        self.assertIn("`native_only`", note)
        self.assertIn("`needs_hardware`", note)
        self.assertIn("paired device", note)

    def test_m4_react_native_kind(self):
        text = read(AUDIT)
        self.assertIn("React Native app that has a working Expo web target", text)
        self.assertIn("no web target is `native-app`", text)

    def test_m5_import_linter_baseline_and_vacuous_contracts(self):
        text = read(PYTHON)
        for needle in ["ignore_imports", "debt to burn down", "No matches for ignored import", "lint-imports",
                       "__init__.py", "root_package", "does not exist", "import-linter 2.17"]:
            self.assertIn(needle, text)
        self.assertIn("ignore_imports", read(ENCODE))


if __name__ == "__main__":
    unittest.main()
