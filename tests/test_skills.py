"""The skills carry the points their agents must follow. Run from the repository root."""
import unittest
from pathlib import Path


class SkillsTest(unittest.TestCase):
    def test_skills_have_frontmatter(self):
        for name in ["audit", "encode"]:
            text = Path(f"skills/{name}/SKILL.md").read_text()
            self.assertTrue(text.startswith("---\n"))
            self.assertIn(f"name: {name}", text.split("---")[1])
            self.assertIn("description:", text.split("---")[1])

    def test_encode_skill_covers_required_points(self):
        text = Path("skills/encode/SKILL.md").read_text()
        for needle in ["root cause", "scaffold.md", "check.py baseline", "ledger add", "bad", "good", "suppression"]:
            self.assertIn(needle, text)

    def test_audit_skill_covers_required_points(self):
        text = Path("skills/audit/SKILL.md").read_text()
        for needle in ["slopdr audit", "sensitive", "Judgement findings", "/slop-dr:encode"]:
            self.assertIn(needle, text)

    def test_scaffolds_exist_for_every_stack(self):
        for stack in ["generic", "typescript", "python", "go", "rust"]:
            self.assertIn("root cause", Path(f"adapters/stacks/{stack}/scaffold.md").read_text())


    def test_new_skills_have_frontmatter(self):
        for name in ["verify-init", "prove"]:
            text = Path(f"skills/{name}/SKILL.md").read_text()
            self.assertTrue(text.startswith("---\n"))
            self.assertIn(f"name: {name}", text.split("---")[1])
            self.assertIn("description:", text.split("---")[1])

    def test_verify_init_covers_required_points(self):
        text = Path("skills/verify-init/SKILL.md").read_text()
        for needle in ["sensitive", "scaffold.md", "verify.py doctor", "verify.py ci", "slopdr vendor", "slopdr audit",
                       "one component"]:
            self.assertIn(needle, text)

    def test_prove_covers_required_points(self):
        text = Path("skills/prove/SKILL.md").read_text()
        for needle in ["prove plan", "prove summary", "exercised.json", "prove.md", "gh pr comment", "unreachable"]:
            self.assertIn(needle, text)

    def test_audit_skill_uses_judgement_file_and_reviewed_flag(self):
        text = Path("skills/audit/SKILL.md").read_text()
        for needle in [".slop-dr/judgement.md", '"reviewed": true', "Config not reviewed"]:
            self.assertIn(needle, text)
        self.assertNotIn("config_drafted", text)

    def test_encode_skill_passes_component_and_config(self):
        text = Path("skills/encode/SKILL.md").read_text()
        for needle in ["--component", "--subject", "--config"]:
            self.assertIn(needle, text)

    def test_prove_skill_records_doctor_readiness(self):
        text = Path("skills/prove/SKILL.md").read_text()
        self.assertIn("verify-doctor.json", text)
        self.assertRegex(text, r"verify\.py doctor [^\n]*--evidence")
        self.assertIn("Readiness", text)
        self.assertIn("Slop Doctor files changed", text)

    def test_verify_init_vendors_pr_template(self):
        self.assertIn("slopdr vendor --repo . --pr-template", Path("skills/verify-init/SKILL.md").read_text())

    def test_audit_skill_offers_verify_init(self):
        text = Path("skills/audit/SKILL.md").read_text()
        self.assertIn("/slop-dr:verify-init", text)
        self.assertNotIn("later release", text)

    def test_no_skill_names_a_missing_command(self):
        import re
        exists = {p.parent.name for p in Path("skills").glob("*/SKILL.md")}
        self.assertIn("garden", exists)
        for skill in sorted(Path("skills").glob("*/SKILL.md")):
            named = set(re.findall(r"/slop-dr:([a-z-]+)", skill.read_text()))
            self.assertEqual(named - exists, set(), str(skill))

    def test_encode_excludes_slop_dr_from_repo_linters(self):
        text = Path("skills/encode/SKILL.md").read_text()
        self.assertIn("exclude `.slop-dr`", text)
        self.assertNotIn("so committed fixtures never count as violations", text)
        expected = {"python": ["extend-exclude", "mypy", "pyright", "explicit path"],
                    "typescript": ["ignores", "tsconfig.json", "exclude", "explicit path"],
                    "generic": ["needs nothing"]}
        for stack, needles in expected.items():
            scaffold = Path(f"adapters/stacks/{stack}/scaffold.md").read_text()
            for needle in needles:
                self.assertIn(needle, scaffold, stack)

    def test_path_scoped_ast_grep_rules_are_proven_in_scope(self):
        encode = Path("skills/encode/SKILL.md").read_text()
        generic = Path("adapters/stacks/generic/scaffold.md").read_text()
        for text in (encode, generic):
            self.assertIn("`files:`", text)
            self.assertIn("`ignores:`", text)
        self.assertIn("crosses `/`", generic)
        self.assertIn("empty file", generic)

    def test_generic_scaffold_checks_rule_completeness(self):
        generic = Path("adapters/stacks/generic/scaffold.md").read_text()
        for needle in ["git grep", "--debug-query", "receiver", "Kotlin", "Swift"]:
            self.assertIn(needle, generic)

    def test_encode_never_rewrites_correct_code(self):
        text = Path("skills/encode/SKILL.md").read_text()
        self.assertIn("Never rewrite correct code", text)
        self.assertIn("change behaviour", text)

    def test_encode_narrows_partly_covered_prose(self):
        self.assertIn("narrow the prose", Path("skills/encode/SKILL.md").read_text())

    def test_encode_versions_and_push_trigger(self):
        text = Path("skills/encode/SKILL.md").read_text()
        for needle in ['uv pip install "ruff==', "uvx ruff@", "separate", "action versions", "push"]:
            self.assertIn(needle, text)
        # ${{ }} inside run: is a script-injection risk; the base ref goes through env:.
        self.assertNotIn('--base-ref "origin/${{', text)
        self.assertIn("BASE_REF: ${{", text)

    def test_scaffold_options_are_not_numbered_like_rungs(self):
        import re
        for stack in ["generic", "typescript", "python"]:
            for line in Path(f"adapters/stacks/{stack}/scaffold.md").read_text().splitlines():
                # A numbered heading or bold numbered option reads as one of encode's five rungs.
                self.assertNotRegex(line, r"^(#+ \d+\. |\d+\. \*\*)", f"{stack}: {line}")

    def test_audit_skill_config_review_and_new_sections(self):
        text = Path("skills/audit/SKILL.md").read_text()
        for needle in ['"tools"', "clippy", "detekt", "Code outside its component's stack", "## Warnings",
                       "## Next steps", "native mobile", "no verification adapter"]:
            self.assertIn(needle, text)

    def test_encode_records_source_ref(self):
        self.assertIn("--source-ref", Path("skills/encode/SKILL.md").read_text())

    def test_field_report_template_sections(self):
        text = Path(".github/ISSUE_TEMPLATE/field-report.md").read_text()
        self.assertIn("Do not paste source code", text.split("## The repo")[0])
        for needle in ["Setup", "followed literally", "Config decisions", "after the config was reviewed",
                       "deliberate violation", "## Rules you could not encode, and why",
                       "## Numbers that look wrong", "## Defects", "Suggested fix"]:
            self.assertIn(needle, text)

    def test_version(self):
        import json
        import slopdr
        self.assertEqual(slopdr.VERSION, "0.39.0")
        self.assertEqual(json.loads(Path(".claude-plugin/plugin.json").read_text())["version"], "0.39.0")


    def test_ui_freshness_is_not_claimed(self):
        ui = Path("adapters/components/ui")
        template = (ui / "templates/SKILL.md").read_text()
        self.assertIn("freshness: not checked", template)
        self.assertIn("{{rebuild}}", template)
        self.assertNotIn("live and current", template)
        scaffold = (ui / "scaffold.md").read_text()
        for needle in ["rebuilds when a source file changes", "CI=1", "must be restarted", "{{rebuild}}"]:
            self.assertIn(needle, scaffold)
        for path in [ui / "prove.md", Path("skills/prove/SKILL.md")]:
            with self.subTest(path=path):
                text = path.read_text()
                for needle in ["freshness: not checked", "confirm it rebuilt",
                               "suspect a stale build"]:
                    self.assertIn(needle, text)
        self.assertNotIn("fresh and reachable", Path("skills/verify-init/SKILL.md").read_text())

    def test_ui_scaffold_checks_browser_build_and_dependencies(self):
        text = Path("adapters/components/ui/scaffold.md").read_text()
        for needle in ["npx playwright install --dry-run chromium", "npx playwright install chromium", "offline",
                       "Expo web", "needs_hardware", "testID", "data-testid", "Ask the person before you add any dependency",
                       "every dependency you added"]:
            self.assertIn(needle, text)

    def test_ui_e2e_flag_only_for_a_real_suite(self):
        for path in ["adapters/components/ui/scaffold.md", "skills/verify-init/SKILL.md"]:
            with self.subTest(path=path):
                text = Path(path).read_text()
                for needle in ['"e2e": true', "stand-in", "layer 3", "level 2", "Never set"]:
                    self.assertIn(needle, text)

    def test_prove_skill_shows_reason_breakdown(self):
        self.assertIn("2 planned entries not exercised (1 needs_backend, 1 out_of_scope)",
                      Path("skills/prove/SKILL.md").read_text())


if __name__ == "__main__":
    unittest.main()
