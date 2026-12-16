import json
import unittest
from pathlib import Path

from slopdr.adapters import ADAPTERS_ROOT, load_component_adapters
from slopdr.check import list_files
from slopdr.config import load_config
from slopdr.maps import parse_map
from tests.helpers import fixture

AP = ADAPTERS_ROOT / "components" / "agent-pipeline"
INDEX = ".slop-dr/verify/pipeline/cases.json"
MEASURED = ".slop-dr/verify/pipeline/measured.json"
INDEX_BASED = ["l3.ap_structural_gate", "l3.ap_criteria_covered", "l3.ap_bad_input_cases",
               "l3.ap_models_pinned", "l3.ap_cases_versioned", "l3.ap_levels", "l3.ap_data_separated",
               "l3.ap_stable", "l3.ap_replay_agrees", "l3.ap_sabotage_caught"]


def agent_repo() -> Path:
    return fixture("agent_repo")


def component_of(repo: Path, **overrides) -> dict:
    component = load_config(repo)["components"][0]
    for key, value in overrides.items():
        if key == "verify":
            component["verify"].update(value)
        else:
            component[key] = value
    return component


def run_checks(repo: Path, component: dict | None = None) -> dict:
    adapter = load_component_adapters()["agent-pipeline"]
    component = component or component_of(repo)
    return {c.id: c for c in adapter.module.checks(repo, list_files(repo), component, "")}


def checks(repo: Path, component: dict | None = None) -> dict[str, str]:
    return {cid: c.result for cid, c in run_checks(repo, component).items()}


def edit_index(repo: Path, change) -> None:
    path = repo / INDEX
    data = json.loads(path.read_text())
    change(data)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def write_measured(repo: Path, caught: bool = True) -> None:
    data = {"version": 1, "commit": None,
            "stability": {"runs": 5, "unstable": []},
            "replay_agreement": {"cases": 4, "disagree": []},
            "sabotage": [{"mutation": "removed criterion C2 from the pack", "caught": caught}]}
    (repo / MEASURED).write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def case(data: dict, case_id: str) -> dict:
    return next(c for c in data["cases"] if c["id"] == case_id)


class AgentPipelineChecksTest(unittest.TestCase):
    def test_fixture_static_checks_pass(self):
        got = checks(agent_repo())
        for cid in ["l3.ap_run_command", "l3.ap_index_present", "l3.ap_structural_gate", "l3.ap_replay_command",
                    "l3.ap_criteria_covered", "l3.ap_bad_input_cases", "l3.ap_models_pinned",
                    "l3.ap_cases_versioned", "l3.ap_levels", "l3.ap_data_separated"]:
            self.assertEqual(got[cid], "pass", cid)
        self.assertEqual(got["l3.ap_stable"], "fail")

    def test_all_thirteen_checks_are_layer_3(self):
        got = run_checks(agent_repo())
        self.assertEqual(len(got), 13)
        self.assertEqual({c.layer for c in got.values()}, {3})

    def test_no_index_gives_one_gap(self):
        repo = agent_repo()
        (repo / INDEX).unlink()
        got = checks(repo)
        self.assertEqual(got["l3.ap_index_present"], "fail")
        for cid in INDEX_BASED:
            self.assertEqual(got[cid], "na", cid)
        self.assertEqual(got["l3.ap_run_command"], "pass")
        self.assertEqual(got["l3.ap_replay_command"], "pass")

    def test_invalid_index_fails_index_present(self):
        repo = agent_repo()
        edit_index(repo, lambda d: case(d, "case-002").update(level="whole"))
        got = run_checks(repo)
        self.assertEqual(got["l3.ap_index_present"].result, "fail")
        self.assertIn("case-002", got["l3.ap_index_present"].detail)
        self.assertEqual(got["l3.ap_levels"].result, "na")

    def test_missing_commands_fail(self):
        repo = agent_repo()
        got = checks(repo, component_of(repo, commands={"index": "python3 pipeline/tool.py index"}))
        self.assertEqual(got["l3.ap_run_command"], "fail")
        self.assertEqual(got["l3.ap_replay_command"], "fail")

    def test_no_structural_case_fails_gate(self):
        repo = agent_repo()
        edit_index(repo, lambda d: [c.update(judge="model") for c in d["cases"]])
        self.assertEqual(checks(repo)["l3.ap_structural_gate"], "fail")

    def test_criterion_without_not_met_case_fails(self):
        repo = agent_repo()
        edit_index(repo, lambda d: [c["expected"].update(C2="met") for c in d["cases"] if "C2" in c["expected"]])
        got = run_checks(repo)["l3.ap_criteria_covered"]
        self.assertEqual(got.result, "fail")
        self.assertIn("C2", got.detail)
        self.assertNotIn("C1", got.detail)
        self.assertTrue(got.remedy)

    def test_missing_tag_fails(self):
        repo = agent_repo()
        edit_index(repo, lambda d: case(d, "case-004").update(tags=[]))
        got = run_checks(repo)["l3.ap_bad_input_cases"]
        self.assertEqual(got.result, "fail")
        self.assertIn("degraded_input", got.detail)

    def test_floating_model_alias_fails(self):
        repo = agent_repo()
        edit_index(repo, lambda d: d["settings"].update(models=["example-model-latest"]))
        self.assertEqual(checks(repo)["l3.ap_models_pinned"], "fail")

    def test_no_models_fails(self):
        repo = agent_repo()
        edit_index(repo, lambda d: d["settings"].pop("models"))
        self.assertEqual(checks(repo)["l3.ap_models_pinned"], "fail")

    def test_stale_case_version_fails(self):
        repo = agent_repo()
        edit_index(repo, lambda d: case(d, "case-003").update(pack_version="2025.1"))
        got = run_checks(repo)["l3.ap_cases_versioned"]
        self.assertEqual(got.result, "fail")
        self.assertIn("case-003", got.detail)
        self.assertNotIn("case-001", got.detail)

    def test_only_pipeline_level_fails(self):
        repo = agent_repo()
        edit_index(repo, lambda d: case(d, "case-004").update(level="pipeline", agent=None))
        self.assertEqual(checks(repo)["l3.ap_levels"], "fail")

    def test_real_case_fails_separation(self):
        repo = agent_repo()
        edit_index(repo, lambda d: case(d, "case-002").update(origin="real"))
        got = run_checks(repo)["l3.ap_data_separated"]
        self.assertEqual(got.result, "fail")
        self.assertIn("case-002", got.detail)
        self.assertEqual(checks(repo, component_of(repo, sensitive=False))["l3.ap_data_separated"], "na")

    def test_local_dir_inside_repo_and_tracked_fails(self):
        repo = agent_repo()
        component = component_of(repo, verify={"local_cases_dir": "pipeline/cases"})
        self.assertEqual(checks(repo, component)["l3.ap_data_separated"], "fail")

    def test_local_dir_placements_that_pass(self):
        repo = agent_repo()
        for where in ["../real-cases", "/srv/inspection-records", "local-cases"]:
            component = component_of(repo, verify={"local_cases_dir": where})
            self.assertEqual(checks(repo, component)["l3.ap_data_separated"], "pass", where)
        component = component_of(repo, verify={"local_cases_dir": str(repo / "pipeline" / "cases")})
        self.assertEqual(checks(repo, component)["l3.ap_data_separated"], "fail")

    def test_measured_checks(self):
        repo = agent_repo()
        write_measured(repo)
        got = checks(repo)
        for cid in ["l3.ap_stable", "l3.ap_replay_agrees", "l3.ap_sabotage_caught"]:
            self.assertEqual(got[cid], "pass", cid)

    def test_missing_measured_says_run_measure(self):
        got = run_checks(agent_repo())
        for cid in ["l3.ap_stable", "l3.ap_replay_agrees", "l3.ap_sabotage_caught"]:
            self.assertEqual(got[cid].result, "fail", cid)
            self.assertIn("measure", got[cid].detail, cid)

    def test_malformed_measured_fails(self):
        repo = agent_repo()
        (repo / MEASURED).write_text("{not json")
        got = checks(repo)
        for cid in ["l3.ap_stable", "l3.ap_replay_agrees", "l3.ap_sabotage_caught"]:
            self.assertEqual(got[cid], "fail", cid)

    def test_unstable_and_disagreeing_cases_named(self):
        repo = agent_repo()
        write_measured(repo)
        data = json.loads((repo / MEASURED).read_text())
        data["stability"]["unstable"] = ["case-002"]
        data["replay_agreement"]["disagree"] = ["case-003"]
        (repo / MEASURED).write_text(json.dumps(data))
        got = run_checks(repo)
        self.assertEqual(got["l3.ap_stable"].result, "fail")
        self.assertIn("case-002", got["l3.ap_stable"].detail)
        self.assertEqual(got["l3.ap_replay_agrees"].result, "fail")
        self.assertIn("case-003", got["l3.ap_replay_agrees"].detail)

    def test_too_few_runs_fails_stable(self):
        repo = agent_repo()
        write_measured(repo)
        data = json.loads((repo / MEASURED).read_text())
        data["stability"]["runs"] = 2
        (repo / MEASURED).write_text(json.dumps(data))
        self.assertEqual(checks(repo)["l3.ap_stable"], "fail")

    def test_missed_sabotage_fails(self):
        repo = agent_repo()
        write_measured(repo, caught=False)
        self.assertEqual(checks(repo)["l3.ap_sabotage_caught"], "fail")

    def test_long_id_lists_are_capped(self):
        repo = agent_repo()

        def many_stale(d):
            template = case(d, "case-001")
            d["cases"] += [{**template, "id": f"case-1{n:02d}", "pack_version": "2025.1"} for n in range(12)]
        edit_index(repo, many_stale)
        detail = run_checks(repo)["l3.ap_cases_versioned"].detail
        self.assertIn("case-109", detail)
        self.assertNotIn("case-110", detail)
        self.assertIn("and 2 more", detail)

    def test_details_have_no_case_content(self):
        repo = agent_repo()
        values = set()

        def leaves(x):
            if isinstance(x, dict):
                for v in x.values():
                    leaves(v)
            elif isinstance(x, list):
                for v in x:
                    leaves(v)
            else:
                values.add(str(x))
        for path in sorted((repo / "pipeline" / "cases").glob("*.json")):
            leaves(json.loads(path.read_text())["input"])
        self.assertIn("ZZ-INPUT-MARKER-41", values)

        def break_everything(d):
            for c in d["cases"]:
                c.update(origin="real", pack_version="2025.1", tags=[], level="pipeline", judge="model")
            d["settings"]["models"] = ["example-model-latest"]
        scenarios = [lambda r: None, lambda r: edit_index(r, break_everything),
                     lambda r: edit_index(r, lambda d: case(d, "case-002").update(level="whole"))]
        for scenario in scenarios:
            scenario(repo)
            component = component_of(repo, verify={"local_cases_dir": "pipeline/cases"})
            for c in run_checks(repo, component).values():
                for value in values:
                    self.assertNotIn(value, c.detail, c.id)
                    self.assertNotIn(value, c.remedy, c.id)


class AgentPipelineDocsTest(unittest.TestCase):
    def test_scaffold_and_templates_exist(self):
        scaffold = (AP / "scaffold.md").read_text()
        for needle in ["SLOP_DR_SET", "record-sabotage", "worktree"]:
            self.assertIn(needle, scaffold)
        self.assertTrue((AP / "templates" / "SKILL.md").is_file())
        self.assertTrue((AP / "templates" / "criteria-map.md").is_file())
        self.assertTrue((AP / "prove.md").is_file())

    def test_scaffold_registers_doctor(self):
        scaffold = (AP / "scaffold.md").read_text()
        self.assertIn('"doctor"', scaffold)
        self.assertIn("verify.py doctor --component", scaffold)

    def test_criteria_map_template_parses(self):
        headings = load_component_adapters()["agent-pipeline"].meta["map_headings"]
        self.assertEqual(headings, ["What it checks", "How to trigger it", "Driving it", "What usually goes wrong"])
        text = (AP / "templates" / "criteria-map.md").read_text()
        got = parse_map(text, "criteria-map.md", headings)
        self.assertEqual(got.errors, ())
        self.assertTrue(got.entries)
        self.assertIn("{{component}}", text)
        self.assertTrue(all(p.startswith("{{") for p in got.paths), got.paths)

    def test_templates_use_double_brace_placeholders(self):
        for name in ("SKILL.md", "criteria-map.md"):
            with self.subTest(name=name):
                self.assertIn("{{", (AP / "templates" / name).read_text())


if __name__ == "__main__":
    unittest.main()
