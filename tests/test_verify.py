import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.helpers import make_repo, needs_posix_shell

SCRIPT = Path(__file__).resolve().parent.parent / "slopdr" / "verify.py"


def comp(name: str, sensitive: bool = False, **commands: str) -> dict:
    return {"name": name, "stack": "generic", "paths": [f"{name}/**"], "sensitive": sensitive,
            "commands": commands}


def repo_with(components: list[dict]) -> Path:
    return make_repo({".slop-dr/config.json": json.dumps({"version": 1, "components": components})},
                     git=False)


def run(repo: Path, *args: str) -> tuple[int, str, str]:
    proc = subprocess.run([sys.executable, str(SCRIPT), *args, "--repo", str(repo)],
                          capture_output=True, text=True)
    return proc.returncode, proc.stdout, proc.stderr


@needs_posix_shell
class VerifyTest(unittest.TestCase):
    def test_ci_runs_verify_command(self):
        code, out, err = run(repo_with([comp("web", verify="true")]), "ci")
        self.assertEqual(code, 0, out + err)
        self.assertIn("pass web verify", out)

    def test_ci_fails_on_nonzero(self):
        code, out, err = run(repo_with([comp("web", verify="exit 3")]), "ci")
        self.assertEqual(code, 1, out + err)
        self.assertIn("fail web verify", out)

    def test_missing_tool_is_error(self):
        code, out, err = run(repo_with([comp("web", verify="no-such-tool-xyz")]), "ci")
        self.assertEqual(code, 2, out + err)
        self.assertIn("error web verify", out)

    def test_unconfigured_is_skipped(self):
        code, out, err = run(repo_with([comp("web")]), "ci")
        self.assertEqual(code, 0, out + err)
        self.assertIn("nothing to verify", out)

    def test_component_filter(self):
        repo = repo_with([comp("a", verify="true"), comp("b", verify="true")])
        code, out, err = run(repo, "ci", "--component", "a")
        self.assertEqual(code, 0, out + err)
        self.assertIn("pass a verify", out)
        self.assertNotIn(" b ", out)

    def test_commands_run_from_repo_root(self):
        repo = repo_with([comp("web", verify="test -f marker.txt")])
        (repo / "marker.txt").write_text("x\n")
        code, out, err = run(repo, "ci")
        self.assertEqual(code, 0, out + err)
        self.assertIn("pass web verify", out)

    def test_sensitive_output_withheld(self):
        repo = repo_with([comp("svc", sensitive=True, verify="printf 'SECRET-%s\\n' RECORD-7; exit 1")])
        code, out, err = run(repo, "ci")
        self.assertEqual(code, 1)
        self.assertNotIn("SECRET-RECORD-7", out + err)
        self.assertIn("output withheld", out)

    def test_nonsensitive_output_shown(self):
        repo = repo_with([comp("svc", sensitive=False, verify="printf 'SECRET-%s\\n' RECORD-7; exit 1")])
        code, out, err = run(repo, "ci")
        self.assertEqual(code, 1)
        self.assertIn("SECRET-RECORD-7", out)

    def test_doctor_runs_doctor_command(self):
        code, out, err = run(repo_with([comp("web", doctor="true")]), "doctor")
        self.assertEqual(code, 0, out + err)
        self.assertIn("pass web doctor", out)

    def test_evidence_written(self):
        repo = repo_with([comp("a", verify="true"),
                          comp("b", sensitive=True, verify="printf 'SECRET-%s\\n' RECORD-7; exit 1")])
        code, out, err = run(repo, "ci", "--evidence", "d")
        self.assertEqual(code, 1, out + err)
        text = (repo / "d" / "verify.json").read_text()
        data = json.loads(text)
        self.assertEqual(data["results"][0]["status"], "pass")
        self.assertIn("output withheld", data["results"][1]["detail"])
        self.assertNotIn("SECRET-RECORD-7", text)

    def test_doctor_evidence_written_to_own_file(self):
        repo = repo_with([comp("web", doctor="true")])
        (repo / "d").mkdir()
        (repo / "d" / "verify.json").write_bytes(b'{"version": 1, "results": []}')
        code, out, err = run(repo, "doctor", "--evidence", "d")
        self.assertEqual(code, 0, out + err)
        data = json.loads((repo / "d" / "verify-doctor.json").read_text())
        self.assertEqual([(r["component"], r["step"], r["status"]) for r in data["results"]],
                         [("web", "doctor", "pass")])
        self.assertEqual((repo / "d" / "verify.json").read_bytes(), b'{"version": 1, "results": []}')

    def test_bad_config_is_exit_2(self):
        repo = make_repo({".slop-dr/config.json": "{"}, git=False)
        code, out, err = run(repo, "ci")
        self.assertEqual(code, 2, out + err)

    def test_standalone(self):
        d = Path(tempfile.mkdtemp(prefix="slopdr-test-"))
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        shutil.copy(SCRIPT, d / "verify.py")
        proc = subprocess.run([sys.executable, "-I", str(d / "verify.py"), "--help"],
                              capture_output=True, text=True, cwd=d)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_verify_defaults_match_config(self):
        import slopdr.config
        spec = importlib.util.spec_from_file_location("verify_script", SCRIPT)
        verify = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(verify)
        self.assertEqual(verify.VERIFY_DEFAULTS, slopdr.config.VERIFY_DEFAULTS)


if __name__ == "__main__":
    unittest.main()
