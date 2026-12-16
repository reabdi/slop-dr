"""The vendored ratchet, run with nothing from this plugin on the path."""
import json
import os
import subprocess
import sys
import unittest

from slopdr import audit, vendor
from tests.helpers import commit_all, fixture

ENV = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}


def violations(n):
    return json.dumps([{"rule": "R1", "path": "app/main.py", "line": i + 1, "message": "bad"} for i in range(n)])


class EndToEndTest(unittest.TestCase):
    def run_check(self, repo, *args):
        return subprocess.run([sys.executable, ".slop-dr/bin/check.py", *args],
                              cwd=repo, env=ENV, capture_output=True, text=True)

    def test_vendored_ratchet_end_to_end(self):
        repo = fixture("py_repo")
        audit.run_audit(repo)
        vendor.vendor(repo)
        commit_all(repo, "vendor slop-dr")

        cfg_path = repo / ".slop-dr/config.json"
        cfg = json.loads(cfg_path.read_text())
        cfg["checks"].append({"tool": "fake", "format": "generic", "command": "cat violations.json", "cwd": "."})
        cfg_path.write_text(json.dumps(cfg, sort_keys=True, indent=2) + "\n")
        (repo / "violations.json").write_text(violations(2))

        for tool in ("fake", "suppressions"):
            out = self.run_check(repo, "baseline", "--tool", tool)
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        commit_all(repo, "baselines")

        out = self.run_check(repo, "check", "--base-ref", "HEAD")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)

        (repo / "violations.json").write_text(violations(3))
        out = self.run_check(repo, "check", "--base-ref", "HEAD")
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("R1", out.stdout)

        (repo / "violations.json").write_text(violations(2))
        main = repo / "app/main.py"
        lines = main.read_text().splitlines()
        lines[0] += "  # noqa"  # line 2 already carries one; this is the second
        main.write_text("\n".join(lines) + "\n")
        out = self.run_check(repo, "check", "--base-ref", "HEAD")
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("noqa", out.stdout)
        self.assertNotIn(lines[0].strip(), out.stdout)  # the source line is never printed


    def test_vendored_verify_end_to_end(self):
        repo = fixture("agent_repo")
        vendor.vendor(repo)
        cmd = [sys.executable, ".slop-dr/bin/verify.py", "ci"]
        out = subprocess.run(cmd, cwd=repo, env=ENV, capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        out = subprocess.run(cmd, cwd=repo, env=ENV | {"TOOL_WRONG": "case-001"}, capture_output=True, text=True)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("case-001: mismatch:C1", out.stdout)

if __name__ == "__main__":
    unittest.main()
