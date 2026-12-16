import ast
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = [ROOT / "bin" / "slopdr", *(ROOT / "slopdr" / f"{n}.py" for n in ("check", "verify", "tier"))]


def old_python() -> str | None:
    """A Python 3.9 that uv already has; None when there is none (no download)."""
    if not shutil.which("uv"):
        return None
    p = subprocess.run(["uv", "python", "find", "--no-python-downloads", "3.9"], capture_output=True, text=True,
                       check=False)
    return p.stdout.strip() if p.returncode == 0 and p.stdout.strip() else None


class ParsesAsOldPythonTest(unittest.TestCase):
    def test_no_newer_syntax(self):
        # Best effort without an old interpreter: the 3.8 grammar, as this Python's parser knows it.
        for script in SCRIPTS:
            ast.parse(script.read_text(), str(script), feature_version=(3, 8))


class PythonFloorTest(unittest.TestCase):
    def setUp(self):
        self.python = old_python()
        if not self.python:
            self.skipTest("no Python 3.9 found (uv python install 3.9)")

    def test_old_python_gets_a_clear_message_and_exit_2(self):
        for script in SCRIPTS:
            p = subprocess.run([self.python, str(script), "--help"], capture_output=True, text=True, check=False)
            self.assertEqual((p.returncode, p.stdout), (2, ""), (script.name, p.stderr))
            self.assertEqual(p.stderr, "Slop Doctor needs Python 3.11 or newer (found 3.9)\n", script.name)

    def test_scripts_compile_under_old_python(self):
        for script in SCRIPTS:
            p = subprocess.run([self.python, "-c", "import sys; compile(open(sys.argv[1]).read(), sys.argv[1], 'exec')",
                                str(script)], capture_output=True, text=True, check=False)
            self.assertEqual(p.returncode, 0, (script.name, p.stderr))
