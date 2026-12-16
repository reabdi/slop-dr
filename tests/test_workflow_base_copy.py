"""The vendored workflow runs the base branch's copy of the ratchet, so a change cannot loosen its own judge."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.helpers import commit_all, make_repo, needs_posix_shell

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "templates" / "slop-dr.yml"
CHECK = ROOT / "slopdr" / "check.py"


def ratchet_step() -> str:
    """The shell script of the template's ratchet step (the `run: |` block that runs check.py)."""
    lines = TEMPLATE.read_text().splitlines()
    for i, line in enumerate(lines):
        if line.strip() == "- run: |":
            body = []
            for nxt in lines[i + 1:]:
                # the block ends at the step's next key (`env:`, at the step's indent) or the next step
                if nxt.strip() and not nxt.startswith(" " * 10):
                    break
                body.append(nxt[10:])
            script = "\n".join(body)
            if "check.py check" in script:
                return script
    raise AssertionError("no `run: |` step running check.py check in the template")


def run_step(repo: Path, base_ref: str) -> subprocess.CompletedProcess:
    temp = Path(tempfile.mkdtemp(prefix="slopdr-runner-"))
    try:
        env = {**os.environ, "BASE_REF": base_ref, "RUNNER_TEMP": str(temp), "GITHUB_WORKSPACE": str(repo)}
        return subprocess.run(["bash", "-e", "-c", ratchet_step()], cwd=repo, env=env,
                              capture_output=True, text=True)
    finally:
        shutil.rmtree(temp, ignore_errors=True)


def vendored_repo() -> Path:
    repo = make_repo({".slop-dr/config.json": json.dumps({"version": 1, "checks": []}),
                      ".slop-dr/bin/suppressions.json": "[]"})
    shutil.copy(CHECK, repo / ".slop-dr" / "bin" / "check.py")
    commit_all(repo, "adopt")
    return repo


@needs_posix_shell
class WorkflowBaseCopyTest(unittest.TestCase):
    def test_template_still_names_the_ratchet(self):
        # The audit finds the ratchet in CI by this literal; it must survive the base-copy step.
        self.assertIn('python3 .slop-dr/bin/check.py check --base-ref "$BASE_REF"', ratchet_step())

    def test_base_copy_judges_a_loosened_checker(self):
        repo = vendored_repo()
        base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
        # The change replaces the checker with one that always passes.
        (repo / ".slop-dr" / "bin" / "check.py").write_text("print('slop-dr: no new violations (0 known)')\n")
        out = run_step(repo, base)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("GUARDRAIL CHANGED bin file changed: .slop-dr/bin/check.py", out.stdout)

    def test_base_checker_catches_violation_added_with_loosened_checker(self):
        # A custom checker flags lines saying BAD; the change loosens it and adds a BAD line.
        checker = ("import json, pathlib\n"
                   "print(json.dumps([{'rule': 'no-bad', 'path': str(p), 'line': 1, 'message': 'bad'}\n"
                   "    for p in sorted(pathlib.Path('src').glob('*.txt')) if 'BAD' in p.read_text()]))\n")
        repo = make_repo({".slop-dr/config.json": json.dumps({"version": 1, "checks": [
                              {"tool": "nobad", "format": "generic", "cwd": ".",
                               "command": "python3 .slop-dr/checkers/no_bad.py"}]}),
                          ".slop-dr/bin/suppressions.json": "[]",
                          ".slop-dr/checkers/no_bad.py": checker,
                          "src/a.txt": "fine\n"})
        shutil.copy(CHECK, repo / ".slop-dr" / "bin" / "check.py")
        commit_all(repo, "adopt")
        base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True,
                              check=True).stdout.strip()
        (repo / ".slop-dr" / "checkers" / "no_bad.py").write_text("print('[]')\n")
        (repo / ".slop-dr" / "checkers" / "extra.py").write_text("print('[]')\n")
        (repo / "src" / "b.txt").write_text("BAD\n")
        out = run_step(repo, base)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("NEW VIOLATIONS nobad no-bad", out.stdout)
        self.assertEqual((repo / ".slop-dr" / "checkers" / "extra.py").read_text(), "print('[]')\n")

    def test_first_adoption_runs_the_working_copy(self):
        repo = vendored_repo()
        out = run_step(repo, "0" * 40)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("slop-dr: no new violations", out.stdout)

    def test_base_without_ratchet_runs_the_working_copy(self):
        repo = make_repo({"README.md": "x\n"})
        base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
        (repo / ".slop-dr" / "bin").mkdir(parents=True)
        (repo / ".slop-dr" / "config.json").write_text(json.dumps({"version": 1, "checks": []}))
        (repo / ".slop-dr" / "bin" / "suppressions.json").write_text("[]")
        shutil.copy(CHECK, repo / ".slop-dr" / "bin" / "check.py")
        out = run_step(repo, base)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("slop-dr: no new violations", out.stdout)


if __name__ == "__main__":
    unittest.main()
