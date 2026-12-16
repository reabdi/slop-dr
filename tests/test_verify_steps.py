"""verify.py steps keyed by config for every kind: drift, migrate, snapshots; measure and sabotage."""
import json
import unittest
from pathlib import Path

from tests.helpers import make_repo, needs_posix_shell
from tests.test_verify import run

FLAKY = "if [ -e flip ]; then rm flip; else touch flip; exit 1; fi"


def repo_with(component: dict, files: dict | None = None) -> Path:
    base = {"name": "tool", "kind": "cli", "sensitive": False, "paths": ["tool/**"], "commands": {}}
    config = {"version": 1, "components": [{**base, **component}]}
    return make_repo({".slop-dr/config.json": json.dumps(config), **(files or {})}, git=False)


def snap(command: str, sensitive: bool = False, name: str = "help") -> dict:
    return {"sensitive": sensitive,
            "verify": {"snapshots": [{"name": name, "command": command, "file": "tool/help.txt"}]}}


@needs_posix_shell
class StepsTest(unittest.TestCase):
    def test_drift_and_migrate_run_when_set(self):
        repo = repo_with({"commands": {"drift": "true", "migrate": "exit 4"}})
        code, out, err = run(repo, "ci")
        self.assertEqual(code, 1, out + err)
        self.assertIn("pass tool drift", out)
        self.assertIn("fail tool migrate", out)

    def test_unset_steps_leave_no_row(self):
        repo = repo_with({"commands": {"verify": "true"}})
        code, out, err = run(repo, "ci")
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("drift", out)
        self.assertNotIn("migrate", out)
        self.assertNotIn("snapshot", out)

    def test_snapshot_matches_with_normalised_line_endings(self):
        repo = repo_with(snap("printf 'usage: tool\\r\\n  -h\\r\\n'"), {"tool/help.txt": "usage: tool\n  -h\n"})
        code, out, err = run(repo, "ci")
        self.assertEqual(code, 0, out + err)
        self.assertIn("pass tool snapshot:help", out)

    def test_snapshot_mismatch_writes_diff(self):
        repo = repo_with(snap("printf 'usage: tool\\n  -v\\n'"), {"tool/help.txt": "usage: tool\n  -h\n"})
        code, out, err = run(repo, "ci", "--evidence", "d")
        self.assertEqual(code, 1, out + err)
        self.assertIn("fail tool snapshot:help", out)
        self.assertIn("1 added, 1 removed", out)
        diff = (repo / "d/snapshots/help.diff").read_text()
        self.assertIn("-  -h", diff)
        self.assertIn("+  -v", diff)
        self.assertEqual((repo / "tool/help.txt").read_text(), "usage: tool\n  -h\n")  # never written

    def test_snapshot_mismatch_sensitive_prints_only_counts(self):
        repo = repo_with(snap("printf 'SECRET-%s\\n' RECORD-7", sensitive=True), {"tool/help.txt": "old line\n"})
        code, out, err = run(repo, "ci", "--evidence", "d")
        self.assertEqual(code, 1, out + err)
        self.assertIn("1 added, 1 removed", out)
        self.assertNotIn("SECRET-RECORD-7", out + err)
        self.assertNotIn("old line", out + err)
        self.assertFalse((repo / "d/snapshots").exists())
        self.assertNotIn("SECRET-RECORD-7", (repo / "d/verify.json").read_text())

    def test_snapshot_command_failure_is_error(self):
        repo = repo_with(snap("exit 3"), {"tool/help.txt": "x\n"})
        code, out, err = run(repo, "ci")
        self.assertEqual(code, 2, out + err)
        self.assertIn("error tool snapshot:help", out)

    def test_snapshot_missing_file_is_error(self):
        repo = repo_with(snap("echo hi"))
        code, out, err = run(repo, "ci")
        self.assertEqual(code, 2, out + err)
        self.assertIn("tool/help.txt", out)

    def test_snapshot_bad_entry_is_config_error(self):
        for bad in ({"name": "../x", "command": "true", "file": "a"},
                    {"name": "x", "command": "true", "file": "../outside"},
                    {"name": "x", "command": "true"}):
            repo = repo_with({"verify": {"snapshots": [bad]}})
            code, out, err = run(repo, "ci")
            self.assertEqual(code, 2, (bad, out + err))
            self.assertIn("snapshots", err)


@needs_posix_shell
class MeasureAnyKindTest(unittest.TestCase):
    def measured(self, repo: Path) -> dict:
        return json.loads((repo / ".slop-dr/verify/tool/measured.json").read_text())

    def test_measure_stable(self):
        repo = repo_with({"commands": {"verify": "true", "drift": "true"}})
        code, out, err = run(repo, "measure", "--component", "tool")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.measured(repo)["stability"], {"runs": 3, "unstable": []})
        self.assertIn("stability: 0 unstable of 2", out)

    def test_measure_finds_flaky_step(self):
        repo = repo_with({"commands": {"verify": "true", "drift": FLAKY}})
        code, out, err = run(repo, "measure", "--component", "tool", "--runs", "2")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.measured(repo)["stability"], {"runs": 2, "unstable": ["drift"]})

    def test_measure_with_nothing_to_run_is_error(self):
        repo = repo_with({})
        code, out, err = run(repo, "measure", "--component", "tool")
        self.assertEqual(code, 2, out + err)
        self.assertFalse((repo / ".slop-dr/verify/tool/measured.json").exists())

    def test_record_sabotage_any_kind(self):
        repo = repo_with({"kind": "data-model"})
        code, out, err = run(repo, "record-sabotage", "--component", "tool", "--mutation", "dropped a column",
                             "--missed")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.measured(repo)["sabotage"], [{"mutation": "dropped a column", "caught": False}])


if __name__ == "__main__":
    unittest.main()
