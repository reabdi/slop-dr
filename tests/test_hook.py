import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "hooks" / "prose_nudge.py"


def run(payload):
    out = subprocess.run([sys.executable, str(SCRIPT)], input=payload, capture_output=True, text=True)
    return out.returncode, out.stdout


def edit(path):
    return json.dumps({"tool_name": "Edit", "tool_input": {"file_path": path}})


class ProseNudgeTest(unittest.TestCase):
    def test_claude_md_triggers(self):
        code, out = run(edit("/r/CLAUDE.md"))
        self.assertEqual(code, 0)
        self.assertIn("/slop-dr:encode", json.loads(out)["hookSpecificOutput"]["additionalContext"])

    def test_rules_dir_triggers(self):
        code, out = run(edit("/r/.claude/rules/style.md"))
        self.assertEqual(code, 0)
        self.assertNotEqual(out, "")

    def test_windows_paths_trigger(self):
        self.assertNotEqual(run(edit("C:\\repo\\.claude\\rules\\style.md"))[1], "")
        self.assertNotEqual(run(edit("C:\\repo\\CLAUDE.md"))[1], "")

    def test_agents_md_triggers(self):
        code, out = run(edit("/r/pkg/AGENTS.md"))
        self.assertEqual(code, 0)
        self.assertNotEqual(out, "")

    def test_other_file_is_silent(self):
        self.assertEqual(run(edit("/r/src/a.py")), (0, ""))

    def test_lookalike_name_is_silent(self):
        self.assertEqual(run(edit("/r/docs/MY_CLAUDE.md.bak"))[1], "")

    def test_malformed_stdin_is_silent(self):
        self.assertEqual(run("not json"), (0, ""))
        self.assertEqual(run(""), (0, ""))

    def test_missing_file_path_is_silent(self):
        self.assertEqual(run(json.dumps({"tool_input": {}})), (0, ""))

    def test_hooks_json_registers_script(self):
        text = (ROOT / "hooks" / "hooks.json").read_text()
        self.assertIn("PostToolUse", text)
        self.assertIn("prose_nudge.py", text)


if __name__ == "__main__":
    unittest.main()
