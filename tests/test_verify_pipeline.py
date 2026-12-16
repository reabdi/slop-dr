import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.helpers import fixture

SCRIPT = Path(__file__).resolve().parent.parent / "slopdr" / "verify.py"
INDEX = Path(".slop-dr/verify/pipeline/cases.json")
TOOL_VARS = ("TOOL_WRONG", "TOOL_UNCITED", "TOOL_GHOST", "TOOL_CRASH", "TOOL_FLAKY", "TOOL_STATE",
             "TOOL_LOCAL_DIR", "TOOL_EXTRA_KEY", "SLOP_DR_SET")


def run(repo: Path, *args: str, env: dict | None = None) -> tuple[int, str, str]:
    full = {k: v for k, v in os.environ.items() if k not in TOOL_VARS}
    full.update(env or {})
    proc = subprocess.run([sys.executable, str(SCRIPT), *args, "--repo", str(repo)],
                          capture_output=True, text=True, env=full)
    return proc.returncode, proc.stdout, proc.stderr


def lines(out: str) -> list[str]:
    return [line.strip() for line in out.splitlines()]


def tempdir(test: unittest.TestCase) -> Path:
    d = Path(tempfile.mkdtemp(prefix="slopdr-test-"))
    test.addCleanup(shutil.rmtree, d, ignore_errors=True)
    return d


def load_script():
    spec = importlib.util.spec_from_file_location("verify_script", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def agent_repo() -> Path:
    return fixture("agent_repo", git=False)


def edit_component(repo: Path, **changes) -> None:
    path = repo / ".slop-dr/config.json"
    config = json.loads(path.read_text())
    comp = config["components"][0]
    for key, value in changes.items():
        if key == "verify":
            comp.setdefault("verify", {}).update(value)
        else:
            comp[key] = value
    path.write_text(json.dumps(config))


def edit_cases(repo: Path, change) -> None:
    """Apply change(case) to every case file, then regenerate the committed index."""
    for path in sorted((repo / "pipeline/cases").glob("*.json")):
        case = json.loads(path.read_text())
        change(case)
        path.write_text(json.dumps(case))
    proc = subprocess.run(["python3", "pipeline/tool.py", "index"], cwd=repo, capture_output=True, text=True,
                          env={**os.environ, "SLOP_DR_SET": "committed"}, check=True)
    (repo / INDEX).write_text(proc.stdout)


def input_values(obj) -> list[str]:
    if isinstance(obj, dict):
        return [v for x in obj.values() for v in input_values(x)]
    if isinstance(obj, list):
        return [v for x in obj for v in input_values(x)]
    return [str(obj)]


class PipelineVerifyTest(unittest.TestCase):
    def test_ci_replay_passes(self):
        code, out, err = run(agent_repo(), "ci")
        self.assertEqual(code, 0, out + err)
        self.assertIn("pass pipeline index", out)
        self.assertIn("pass pipeline replay", out)
        self.assertIn("4/4 structural cases passed", out)

    def test_wrong_outcome_fails(self):
        code, out, err = run(agent_repo(), "ci", env={"TOOL_WRONG": "case-001"})
        self.assertEqual(code, 1, out + err)
        self.assertIn("fail pipeline replay", out)
        self.assertIn("case-001: mismatch:C1", lines(out))

    def test_uncited_evidence_fails(self):
        code, out, err = run(agent_repo(), "ci", env={"TOOL_UNCITED": "case-002"})
        self.assertEqual(code, 1, out + err)
        self.assertIn("evidence_cited:C1", out)

    def test_ghost_field_fails(self):
        code, out, err = run(agent_repo(), "ci", env={"TOOL_GHOST": "case-001"})
        self.assertEqual(code, 1, out + err)
        self.assertIn("evidence_exists:", out)

    def test_invariant_can_be_disabled(self):
        repo = agent_repo()
        edit_component(repo, verify={"invariants": []})
        code, out, err = run(repo, "ci", env={"TOOL_UNCITED": "case-002"})
        self.assertEqual(code, 0, out + err)

    def test_crash_is_error_not_fail(self):
        code, out, err = run(agent_repo(), "ci", env={"TOOL_CRASH": "case-003"})
        self.assertEqual(code, 2, out + err)
        self.assertIn("error pipeline replay", out)
        self.assertIn("case-003", out)

    def test_threshold_below_one_tolerates_a_failure(self):
        repo = agent_repo()
        edit_component(repo, verify={"threshold": 0.7})
        code, out, err = run(repo, "ci", env={"TOOL_WRONG": "case-001"})
        self.assertEqual(code, 0, out + err)
        self.assertIn("3/4 structural cases passed", out)

    def test_stale_index_fails_before_replay(self):
        repo = agent_repo()
        index = json.loads((repo / INDEX).read_text())
        index["cases"][0]["expected"]["C1"] = "not_met"
        (repo / INDEX).write_text(json.dumps(index))
        code, out, err = run(repo, "ci")
        self.assertEqual(code, 1, out + err)
        self.assertIn("fail pipeline index", out)
        self.assertFalse([line for line in lines(out) if "replay" in line and "pass" in line], out)

    def test_missing_index_is_error(self):
        repo = agent_repo()
        (repo / INDEX).unlink()
        code, out, err = run(repo, "ci")
        self.assertEqual(code, 2, out + err)
        self.assertIn("error pipeline index", out)

    def test_real_origin_in_sensitive_component_is_error(self):
        repo = agent_repo()
        edit_cases(repo, lambda c: c.update(origin="real") if c["id"] == "case-003" else None)
        code, out, err = run(repo, "ci")
        self.assertEqual(code, 2, out + err)
        self.assertIn("error pipeline index", out)
        self.assertIn("case-003", out)
        self.assertNotIn("pass pipeline replay", out)
        self.assertIn("skipped pipeline replay", out)

    def test_real_origin_allowed_when_not_sensitive(self):
        repo = agent_repo()
        edit_cases(repo, lambda c: c.update(origin="real") if c["id"] == "case-003" else None)
        edit_component(repo, sensitive=False)
        code, out, err = run(repo, "ci")
        self.assertEqual(code, 0, out + err)

    def test_no_structural_cases_fails(self):
        repo = agent_repo()
        edit_cases(repo, lambda c: c.update(judge="model"))
        code, out, err = run(repo, "ci")
        self.assertEqual(code, 1, out + err)
        self.assertIn("0/0 structural cases passed", out)

    def test_model_judged_cases_do_not_count(self):
        repo = agent_repo()
        edit_cases(repo, lambda c: c.update(judge="model") if c["id"] == "case-001" else None)
        code, out, err = run(repo, "ci", env={"TOOL_WRONG": "case-001"})
        self.assertEqual(code, 0, out + err)
        self.assertIn("3/3 structural cases passed", out)

    def test_live_uses_run_and_pass_rate(self):
        repo = agent_repo()
        # replay would pass; only `run` is flaky, so a failure proves live uses `run`.
        code, out, err = run(repo, "live", "--runs", "2")
        self.assertEqual(code, 0, out + err)
        self.assertIn("pass pipeline live", out)
        edit_component(repo, verify={"live_threshold": 1.0})
        env = {"TOOL_FLAKY": "case-002", "TOOL_STATE": str(tempdir(self))}
        code, out, err = run(repo, "live", "--runs", "2", env=env)
        self.assertEqual(code, 1, out + err)
        self.assertIn("fail pipeline live", out)
        self.assertIn("case-002: mismatch:C1", lines(out))

    def test_live_local_set_is_not_written(self):
        repo = agent_repo()
        local = tempdir(self)
        case = json.loads((repo / "pipeline/cases/case-001.json").read_text())
        case.update(id="local-001", origin="real")
        (local / "local-001.json").write_text(json.dumps(case))
        before = (repo / INDEX).read_text()
        code, out, err = run(repo, "live", "--set", "local", "--runs", "1", env={"TOOL_LOCAL_DIR": str(local)})
        self.assertEqual(code, 0, out + err)
        self.assertIn("1/1 structural cases passed", out)
        self.assertEqual((repo / INDEX).read_text(), before)
        self.assertNotIn("local-001", before)

    def test_live_without_run_command_is_skipped(self):
        repo = agent_repo()
        edit_component(repo, commands={"index": "python3 pipeline/tool.py index"})
        code, out, err = run(repo, "live")
        self.assertEqual(code, 0, out + err)
        self.assertIn("skipped pipeline live", out)

    def test_output_has_no_case_content(self):
        repo = agent_repo()
        values = [v for p in (repo / "pipeline/cases").glob("*.json")
                  for v in input_values(json.loads(p.read_text())["input"])]
        self.assertIn("ZZ-INPUT-MARKER-41", values)
        runs = [
            ("ci", {"TOOL_WRONG": "case-001", "TOOL_GHOST": "case-003"}),
            ("ci", {"TOOL_CRASH": "case-001"}),
            ("live", {"TOOL_CRASH": "case-001"}),
            ("live", {"TOOL_WRONG": "case-001"}),
        ]
        for args, env in runs:
            code, out, err = run(repo, args, env=env)
            self.assertNotEqual(code, 0, out + err)
            for value in values:
                self.assertNotIn(value, out + err, (args, env))

    def test_validate_index_reports_problems(self):
        verify = load_script()
        index = json.loads((agent_repo() / INDEX).read_text())
        self.assertEqual(verify.validate_index(index), [])
        index["cases"][1]["id"] = "case-001"
        index["cases"][2]["level"] = "team"
        index["cases"][3]["expected"]["C2"] = "met"  # case-004 covers only C1
        problems = verify.validate_index(index)
        self.assertEqual(len(problems), 3, problems)

    def test_evidence_includes_cases(self):
        repo = agent_repo()
        code, out, err = run(repo, "ci", "--evidence", "d", env={"TOOL_WRONG": "case-001"})
        self.assertEqual(code, 1, out + err)
        data = json.loads((repo / "d/verify.json").read_text())
        replay = next(r for r in data["results"] if r["step"] == "replay")
        self.assertEqual([c["id"] for c in replay["cases"]], ["case-001", "case-002", "case-003", "case-004"])
        self.assertEqual(replay["cases"][0]["failures"], ["mismatch:C1"])
        self.assertEqual(replay["cases"][1]["failures"], [])

    def test_unknown_outcome_key_is_never_printed(self):
        repo = agent_repo()
        code, out, err = run(repo, "ci", "--evidence", "d", env={"TOOL_EXTRA_KEY": "case-002"})
        self.assertEqual(code, 1, out + err)
        case_line = next(line for line in lines(out) if line.startswith("case-002:"))
        self.assertIn("unknown_criterion", case_line)
        for text in (out, err, (repo / "d/verify.json").read_text()):
            self.assertNotIn("ZZ-LEAKED-KEY-77", text)

    def test_live_evidence_is_kept_apart(self):
        repo = agent_repo()
        code, out, err = run(repo, "ci", "--evidence", "d")
        self.assertEqual(code, 0, out + err)
        before = (repo / "d/verify.json").read_bytes()
        code, out, err = run(repo, "live", "--runs", "1", "--evidence", "d", env={"TOOL_WRONG": "case-001"})
        self.assertEqual(code, 1, out + err)
        self.assertEqual((repo / "d/verify.json").read_bytes(), before)
        live = json.loads((repo / "d/verify-live.json").read_text())
        self.assertEqual(live["version"], 1)
        self.assertEqual([r["step"] for r in live["results"]], ["live"])

    def test_stale_index_blocks_live(self):
        repo = agent_repo()
        marker = tempdir(self) / "run-called"
        edit_component(repo, commands={"index": "python3 pipeline/tool.py index",
                                       "replay": "python3 pipeline/tool.py replay {case}",
                                       "run": f"touch {marker} && python3 pipeline/tool.py run {{case}}"})
        index = json.loads((repo / INDEX).read_text())
        index["cases"][0]["expected"]["C1"] = "not_met"
        (repo / INDEX).write_text(json.dumps(index))
        code, out, err = run(repo, "live", "--runs", "1")
        self.assertEqual(code, 1, out + err)
        self.assertIn("fail pipeline live", out)
        self.assertIn("is stale", out)
        self.assertFalse(marker.exists())

    def test_real_origin_blocks_live(self):
        repo = agent_repo()
        edit_cases(repo, lambda c: c.update(origin="real") if c["id"] == "case-003" else None)
        code, out, err = run(repo, "live", "--runs", "1")
        self.assertEqual(code, 2, out + err)
        self.assertIn("error pipeline live", out)
        self.assertIn("case-003", out)


if __name__ == "__main__":
    unittest.main()
