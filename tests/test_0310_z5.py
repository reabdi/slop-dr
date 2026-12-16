"""Audit skill rules from public-repo reviews."""
import unittest
from pathlib import Path

TEXT = Path(__file__).resolve().parent.parent.joinpath("skills/audit/SKILL.md").read_text()
FLAT = " ".join(TEXT.split())


class AuditSkill0310(unittest.TestCase):
    def test_docker_build_runs_its_dockerfile(self):
        self.assertIn("**Docker builds.**", FLAT)
        self.assertIn("`docker/*` other than a build", FLAT)
        self.assertNotIn("`docker buildx`, `python -m build`", FLAT)

    def test_continue_on_error_gated_by_later_step(self):
        self.assertIn("unless a later step without it fails the job on that step's outcome", FLAT)

    def test_next_build_lints_and_astro_build_does_not_typecheck(self):
        self.assertIn("`eslint.ignoreDuringBuilds`", FLAT)
        self.assertIn("`astro build`; only `astro check` type-checks", FLAT)

    def test_vercel_one_rule(self):
        self.assertIn("A deploy preview", FLAT)
        self.assertNotIn("Vercel builds every pull request", FLAT)

    def test_ts_jest_isolated_modules(self):
        self.assertIn("ts-jest type-checks the files its tests import", FLAT)
        self.assertIn("`isolatedModules: true`", FLAT)

    def test_tools_fallback_covers_plain_scripts(self):
        self.assertIn("or a plain package script such as `npm run lint`", FLAT)


if __name__ == "__main__":
    unittest.main()
