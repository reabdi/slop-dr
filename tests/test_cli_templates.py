"""The CLI adapter's templates: every case passes the runner's own rules, and a repo set up from them passes the
checks they are meant to close."""
import json
import unittest

from slopdr import verify
from slopdr.adapters import ADAPTERS_ROOT, load_component_adapters
from slopdr.check import list_files
from slopdr.config import load_config
from slopdr.maps import parse_map
from tests.helpers import make_repo

CLI = ADAPTERS_ROOT / "components" / "cli"
TEMPLATES = CLI / "templates"
CASES = TEMPLATES / "cases"


def headings():
    return load_component_adapters()["cli"].meta["map_headings"]


class CliTemplatesTest(unittest.TestCase):
    def test_every_case_passes_the_runner_rules(self):
        cases = sorted(CASES.glob("*.json"))
        self.assertGreaterEqual(len(cases), 2)
        for path in cases:
            with self.subTest(case=path.name):
                self.assertEqual(verify._case_problems(json.loads(path.read_text()), CASES), [])

    def test_cases_include_an_error_case(self):
        exits = [json.loads(p.read_text()).get("exit", 0) for p in CASES.glob("*.json")]
        self.assertTrue(any(e != 0 for e in exits))

    def test_component_entry_passes_config_and_runner_validation(self):
        component = json.loads((TEMPLATES / "component.json").read_text())
        self.assertEqual(verify._snapshot_problems(component["verify"]["snapshots"]), [])
        repo = make_repo({".slop-dr/config.json": json.dumps({"version": 1, "components": [component]})}, git=False)
        self.assertEqual(load_config(repo)["components"][0]["kind"], "cli")

    def test_a_repo_set_up_from_the_templates_passes_the_cli_checks(self):
        component = json.loads((TEMPLATES / "component.json").read_text())
        cases_dir = component["verify"]["cases_dir"]
        files = {f"{cases_dir}/{p.relative_to(CASES).as_posix()}": p.read_text()
                 for p in CASES.rglob("*") if p.is_file()}
        files[".slop-dr/config.json"] = json.dumps({"version": 1, "components": [component]})
        repo = make_repo(files)
        comp = load_config(repo)["components"][0]
        checks = {c.id: c.result for c in
                  load_component_adapters()["cli"].module.checks(repo, list_files(repo), comp, "")}
        for cid in ("l3.cli_runs_present", "l3.cli_interface_snapshot", "l3.cli_cases_valid", "l3.cli_error_cases"):
            with self.subTest(check=cid):
                self.assertEqual(checks[cid], "pass")

    def test_map_template_is_wellformed(self):
        m = parse_map((TEMPLATES / "command-map.md").read_text(), "command-map.md", headings())
        self.assertEqual(m.errors, ())
        self.assertTrue(m.entries)

    def test_skill_template_uses_double_brace_placeholders(self):
        self.assertIn("{{component}}", (TEMPLATES / "SKILL.md").read_text())

    def test_scaffold_and_prove_name_every_check_and_template(self):
        text = (CLI / "scaffold.md").read_text() + (CLI / "prove.md").read_text()
        ids = ["l3.cli_runs_present", "l3.cli_interface_snapshot", "l3.cli_cases_valid", "l3.cli_error_cases",
               "l3.cli_stable", "l3.cli_sabotage_caught"]
        for needle in ids + ["component.json", "command-map.md", "SKILL.md", "cases/"]:
            with self.subTest(needle=needle):
                self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
