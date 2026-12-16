"""Audit skill rules from public-repo reviews."""
import unittest
from pathlib import Path

TEXT = Path(__file__).resolve().parent.parent.joinpath("skills/audit/SKILL.md").read_text()
FLAT = " ".join(TEXT.split())


class AuditSkill0320(unittest.TestCase):
    def test_external_extends_base_one_rule(self):
        self.assertIn("A setting (`strict`, `isolatedDeclarations`) that only an `extends` base not in the repository "
                      "could set cannot be read here: a version pinned in a lockfile is not its content", FLAT)
        self.assertIn("leave the check unknown (the base rule below)", FLAT)
        self.assertNotIn("ask the person what that version sets", FLAT)

    def test_build_target_that_type_checks(self):
        self.assertIn("A script, `make` or `task` target whose steps run a type checker or linter is named", FLAT)
        self.assertIn("whose only check is a bundler's or framework's own", FLAT)
        self.assertNotIn("even one that type-checks or lints", FLAT)

    def test_changed_lines_linters_no_gate(self):
        self.assertIn("golangci-lint run limited to uncommitted changes", FLAT)
        self.assertIn("`--new-from-rev HEAD`): on a CI checkout it can never fail", FLAT)
        self.assertIn("`only-new-issues: true`) gates those lines", FLAT)

    def test_contract_complete_on_committed_files(self):
        self.assertIn("`l3.api_contract_complete` is judged on the committed contract files", FLAT)

    def test_pre_commit_and_prek_actions(self):
        self.assertIn("`pre-commit/action` and `j178/prek-action` run the `.pre-commit-config.yaml` hooks", FLAT)
        self.assertIn("credit only hooks the step does not skip (`SKIP=`", FLAT)

    def test_code_analysis_services(self):
        self.assertIn("a code-analysis service such as Codacy, SonarCloud", FLAT)

    def test_runners_cargo_and_matrix(self):
        self.assertIn("`pnpm run --parallel`", FLAT)
        self.assertIn("`lage <task>`", FLAT)
        self.assertIn("`cargo build`, `cargo run`, `cargo clippy`", FLAT)
        self.assertIn("`cargo clippy` without `--workspace` or `--all` lints that package", FLAT)
        self.assertIn("wholly `${{ matrix.command }}` with fixed rows", FLAT)


if __name__ == "__main__":
    unittest.main()
