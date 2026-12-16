"""Skill and scaffold wording. Run from the repository root."""
import unittest
from pathlib import Path

ENCODE = Path("skills/encode/SKILL.md")
AUDIT = Path("skills/audit/SKILL.md")
VERIFY_INIT = Path("skills/verify-init/SKILL.md")
GENERIC = Path("adapters/stacks/generic/scaffold.md")


def read(path: Path) -> str:
    """The file with every run of whitespace as one space, so line wrapping does not matter."""
    return " ".join(path.read_text().split())


STACKS = [Path(f"adapters/stacks/{s}/scaffold.md") for s in ["generic", "python", "typescript"]]


class SkillsWave7Test(unittest.TestCase):
    def test_k1_correction_is_printed_by_the_ratchet(self):
        text = read(ENCODE)
        for needle in ["rule: <correction>`", "sensitive ones included", "withheld", "secrets"]:
            self.assertIn(needle, text)

    def test_k2_banned_api_rules_are_marked(self):
        for path in [ENCODE, GENERIC]:
            with self.subTest(path=path):
                text = read(path)
                self.assertIn("metadata: slop-dr: banned-api", text)
                self.assertIn("naming, placement, or a required argument", text)

    def test_k3_cwd_rule_agrees_and_paths_key(self):
        for path in [ENCODE, *STACKS]:
            with self.subTest(path=path):
                text = read(path)
                self.assertNotIn("set to the component's root", text)
                self.assertIn("every file the tool", text)
        for path in [ENCODE, GENERIC]:
            self.assertIn('"paths"', read(path), str(path))

    def test_k4_cross_file_rules_get_a_checker_script(self):
        for path in [ENCODE, GENERIC]:
            with self.subTest(path=path):
                text = read(path)
                for needle in ['"format": "generic"', "standard library", '"rule", "path", "line", "message"',
                               "file content"]:
                    self.assertIn(needle, text)

    def test_k5_vendored_workflow_branch_and_runner_are_checked(self):
        text = read(ENCODE)
        for needle in ["note: workflow runs on pushes to", "default branch", "runs-on"]:
            self.assertIn(needle, text)

    def test_k6_jobs_that_never_run_do_not_count(self):
        text = read(AUDIT)
        for needle in ["`if:`", "continue-on-error", "manual", "scheduled"]:
            self.assertIn(needle, text)

    def test_k7_native_app_and_library_kinds(self):
        text = read(AUDIT)
        self.assertIn("`native-app`", text)
        self.assertIn("`library`", text)
        self.assertNotIn("stays `unclassified`", text)

    def test_k8_ledger_component_repeated(self):
        self.assertIn("once per component", read(ENCODE))

    def test_k9_ignored_claude_dir_stops_verify_init(self):
        text = read(VERIFY_INIT)
        for needle in ["git check-ignore -q .claude/skills/verify-", "!.claude/skills/", "!.claude/skills/verify-*/**",
                       "stop"]:
            self.assertIn(needle, text)

    def test_k10_new_and_removed_components_are_not_regressions(self):
        text = read(AUDIT)
        for needle in ["new component:", "removed component:", "Compared with the audit at"]:
            self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
