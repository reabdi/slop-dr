import json
import subprocess
import sys
import unittest
from pathlib import Path

import slopdr


class CliTest(unittest.TestCase):
    def test_version_command(self):
        out = subprocess.run([sys.executable, "bin/slopdr", "version"], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0)
        self.assertEqual(out.stdout.strip(), "0.42.0")

    def test_manifest_version_matches(self):
        manifest = json.loads(Path(".claude-plugin/plugin.json").read_text())
        self.assertEqual(manifest["name"], "slop-dr")
        self.assertEqual(manifest["version"], slopdr.VERSION)

    def test_marketplace_lists_plugin(self):
        market = json.loads(Path(".claude-plugin/marketplace.json").read_text())
        self.assertEqual([p["name"] for p in market["plugins"]], ["slop-dr"])

    def test_codex_manifest_matches_claude_manifest(self):
        claude = json.loads(Path(".claude-plugin/plugin.json").read_text())
        codex = json.loads(Path(".codex-plugin/plugin.json").read_text())
        for key in ("name", "version", "description"):
            self.assertEqual(codex[key], claude[key])
        self.assertEqual(codex["skills"], "./skills/")
        self.assertNotIn("hooks", codex)  # a plugin with hooks cannot be listed in the Codex directory
        market = json.loads(Path(".agents/plugins/marketplace.json").read_text())
        self.assertEqual([p["name"] for p in market["plugins"]], ["slop-dr"])

    def test_unknown_command_exits_2(self):
        out = subprocess.run([sys.executable, "bin/slopdr", "nope"], capture_output=True, text=True)
        self.assertEqual(out.returncode, 2)
        self.assertIn("invalid choice", out.stderr)

    def test_harvest_command_runs(self):
        from tests.helpers import make_repo
        repo = make_repo({"a.py": "1\n"})
        out = subprocess.run([sys.executable, "bin/slopdr", "harvest", "--repo", str(repo)],
                             capture_output=True, text=True, check=False)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertNotIn("invalid choice", out.stderr)

    def test_scorecard_command_is_wired(self):
        out = subprocess.run([sys.executable, "bin/slopdr", "scorecard", "--help"],
                             capture_output=True, text=True, check=False)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("slopdr scorecard", out.stdout)

    def test_remove_command_is_wired_and_dry_by_default(self):
        from tests.helpers import make_repo
        repo = make_repo({".slop-dr/config.json": '{"version": 1, "components": []}'})
        out = subprocess.run([sys.executable, "bin/slopdr", "remove", "--repo", str(repo)],
                             capture_output=True, text=True, check=False)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("would remove: .slop-dr/", out.stdout)
        self.assertTrue((repo / ".slop-dr" / "config.json").exists())


if __name__ == "__main__":
    unittest.main()
