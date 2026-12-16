"""Report, drafting and the audit skill."""
import json
import unittest

from slopdr import audit, garden
from tests.helpers import commit_all, make_repo

PUSH_PYTEST = "on: [push]\njobs:\n  t:\n    runs-on: x\n    steps:\n      - run: pytest\n"


def cfg(kind: str) -> str:
    return json.dumps({"version": 1, "components": [{"name": "app", "stack": "python", "kind": kind,
                                                     "paths": ["src/**", "tests/**"], "sensitive": False}]})


def repo_with(kind: str, ci: bool = True):
    return make_repo({".slop-dr/config.json": cfg(kind), "src/a.py": "", "tests/test_a.py": "def test_a(): pass\n",
                      **({".github/workflows/t.yml": PUSH_PYTEST} if ci else {})})


class HonestKindSetTest(unittest.TestCase):
    def test_kind_set_passes_for_an_honest_kind(self):
        comp = audit.run_audit(repo_with("native-app", ci=False))["components"][0]
        ids = {k["id"]: k for k in comp["checks"]}
        self.assertEqual(ids["l3.kind_set"]["result"], "pass")
        self.assertIn("'native-app'", ids["l3.kind_set"]["detail"])
        self.assertEqual(ids["l3.doctor_command"]["result"], "na")
        self.assertEqual(comp["progress"]["3"], [1, 2])

    def test_the_table_and_next_steps_still_show_tests(self):
        repo = repo_with("library", ci=False)
        audit.run_audit(repo, full=True)
        md = (repo / ".slop-dr/audit.md").read_text()
        self.assertTrue(next(ln for ln in md.splitlines() if ln.startswith("| app ")).endswith("| tests not run in CI |"))
        self.assertIn("- app layer 3: l3.verify_in_ci (tests not run in CI)", md)


class GardenHonestLayer3Test(unittest.TestCase):
    def test_garden_level_line_shows_tests_not_a_level(self):
        repo = repo_with("unclassified")
        audit.run_audit(repo)
        commit_all(repo, "levels")
        (repo / ".slop-dr/config.json").write_text(cfg("library"))
        text = garden.render(garden.run(repo))
        line = next(ln for ln in text.splitlines() if ln.startswith("- app layer 3"))
        self.assertTrue(line.endswith("-> tests run in CI"), line)


class AuditSkillTest(unittest.TestCase):
    def test_wording(self):
        from pathlib import Path
        text = " ".join(Path("skills/audit/SKILL.md").read_text().split())
        for needle in ["`l3.kind_set` passes (the kind is set)", "`llama-dev test`", "`nx affected`",
                       "Unrendered template text in a reason", "is a package and drafted like any other"]:
            self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
