import subprocess
import sys


def test_greet():
    proc = subprocess.run([sys.executable, "tool/cli.py", "greet", "x"], capture_output=True, text=True)
    assert proc.returncode == 0
    assert "hello" in proc.stdout  # not pinned: the cases pin the output
