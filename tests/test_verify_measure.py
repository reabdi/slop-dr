import json
import unittest
from pathlib import Path

from tests.test_verify_pipeline import agent_repo, edit_component, run, tempdir

MEASURED = Path(".slop-dr/verify/pipeline/measured.json")


def measured(repo: Path) -> dict:
    return json.loads((repo / MEASURED).read_text())


class MeasureTest(unittest.TestCase):
    def test_measure_stable_fixture(self):
        repo = agent_repo()
        code, out, err = run(repo, "measure", "--component", "pipeline", "--runs", "3")
        self.assertEqual(code, 0, out + err)
        data = measured(repo)
        self.assertEqual(data["version"], 1)
        self.assertIsNone(data["commit"])  # fixture copied without git
        self.assertEqual(data["stability"], {"runs": 3, "unstable": []})
        self.assertEqual(data["replay_agreement"], {"cases": 4, "disagree": []})
        self.assertEqual(data["sabotage"], [])
        self.assertIn("stability: 0 unstable of 4", out)
        self.assertIn("replay agreement: 0 disagree of 4", out)
        text = (repo / MEASURED).read_text()
        self.assertEqual(text, json.dumps(data, indent=2, sort_keys=True) + "\n")

    def test_measure_finds_unstable_case(self):
        repo = agent_repo()
        state = tempdir(self)
        code, out, err = run(repo, "measure", "--component", "pipeline", "--runs", "3",
                             env={"TOOL_FLAKY": "case-002", "TOOL_STATE": str(state)})
        self.assertEqual(code, 0, out + err)
        self.assertEqual(measured(repo)["stability"], {"runs": 3, "unstable": ["case-002"]})
        # Two of three runs agree with the replay, so the replay still agrees.
        self.assertEqual(measured(repo)["replay_agreement"]["disagree"], [])
        self.assertIn("stability: 1 unstable of 4", out)
        self.assertIn("case-002", out)
        self.assertNotIn("QX-7730-BOILER", out + err)

    def test_measure_finds_replay_disagreement(self):
        repo = agent_repo()
        code, out, err = run(repo, "measure", "--component", "pipeline", "--runs", "2",
                             env={"TOOL_WRONG_REPLAY": "case-003"})
        self.assertEqual(code, 0, out + err)
        self.assertEqual(measured(repo)["replay_agreement"], {"cases": 4, "disagree": ["case-003"]})
        self.assertEqual(measured(repo)["stability"]["unstable"], [])
        self.assertIn("replay agreement: 1 disagree of 4", out)
        self.assertIn("case-003", out)

    def test_measure_keeps_sabotage(self):
        repo = agent_repo()
        code, out, err = run(repo, "record-sabotage", "--component", "pipeline",
                             "--mutation", "removed criterion C2 from the pack", "--caught")
        self.assertEqual(code, 0, out + err)
        code, out, err = run(repo, "measure", "--component", "pipeline", "--runs", "2")
        self.assertEqual(code, 0, out + err)
        data = measured(repo)
        self.assertEqual(data["sabotage"], [{"mutation": "removed criterion C2 from the pack", "caught": True}])
        self.assertEqual(data["stability"], {"runs": 2, "unstable": []})

    def test_record_sabotage_appends_and_replaces(self):
        repo = agent_repo()

        def record(mutation, flag):
            code, out, err = run(repo, "record-sabotage", "--component", "pipeline", "--mutation", mutation, flag)
            self.assertEqual(code, 0, out + err)

        record("removed criterion C2 from the pack", "--caught")
        data = measured(repo)
        self.assertEqual(data["commit"], None)
        self.assertEqual(data["stability"], {"runs": 0, "unstable": []})
        self.assertEqual(data["replay_agreement"], {"cases": 0, "disagree": []})
        record("evidence check disabled", "--caught")
        self.assertEqual(len(measured(repo)["sabotage"]), 2)
        record("removed criterion C2 from the pack", "--missed")
        self.assertEqual(measured(repo)["sabotage"], [
            {"mutation": "removed criterion C2 from the pack", "caught": False},
            {"mutation": "evidence check disabled", "caught": True},
        ])

    def test_measure_requires_run_and_replay(self):
        repo = agent_repo()
        edit_component(repo, commands={"index": "python3 pipeline/tool.py index",
                                       "run": "python3 pipeline/tool.py run {case}"})
        code, out, err = run(repo, "measure", "--component", "pipeline", "--runs", "2")
        self.assertEqual(code, 2, out + err)
        self.assertIn("no replay command configured", err)
        self.assertFalse((repo / MEASURED).exists())

    def test_measure_refuses_stale_index(self):
        repo = agent_repo()
        index_file = repo / ".slop-dr/verify/pipeline/cases.json"
        index = json.loads(index_file.read_text())
        index["cases"][0]["expected"]["C1"] = "not_met"
        index_file.write_text(json.dumps(index))
        code, out, err = run(repo, "measure", "--component", "pipeline", "--runs", "2")
        self.assertEqual(code, 1, out + err)
        self.assertIn("is stale", out + err)
        self.assertFalse((repo / MEASURED).exists())

    def test_measure_refuses_missing_index(self):
        repo = agent_repo()
        (repo / ".slop-dr/verify/pipeline/cases.json").unlink()
        code, out, err = run(repo, "measure", "--component", "pipeline", "--runs", "2")
        self.assertEqual(code, 2, out + err)
        self.assertFalse((repo / MEASURED).exists())

    def test_measure_minimum_runs(self):
        repo = agent_repo()
        code, out, err = run(repo, "measure", "--component", "pipeline", "--runs", "1")
        self.assertEqual(code, 2, out + err)
        self.assertIn("--runs must be at least 2", err)
        self.assertFalse((repo / MEASURED).exists())


if __name__ == "__main__":
    unittest.main()
