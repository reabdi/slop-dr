import atexit
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _tempdir() -> Path:
    path = Path(tempfile.mkdtemp(prefix="slopdr-test-"))
    atexit.register(shutil.rmtree, path, ignore_errors=True)
    return path


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


def _init(repo: Path) -> None:
    _git(repo, "init", "-q")
    _git(repo, "config", "user.name", "Slop Dr Test")
    _git(repo, "config", "user.email", "test@example.invalid")
    _git(repo, "config", "commit.gpgsign", "false")
    commit_all(repo, "initial")


def commit_all(repo: Path, message: str) -> None:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "--no-verify", "--allow-empty", "-m", message)


def make_repo(files: dict[str, str], git: bool = True) -> Path:
    repo = _tempdir()
    for rel, text in files.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    if git:
        _init(repo)
    return repo


def fixture(name: str, git: bool = True) -> Path:
    repo = _tempdir()
    shutil.copytree(FIXTURES / name, repo, dirs_exist_ok=True)
    if git:
        _init(repo)
    return repo


# The ratchet and the verifier run a repo's commands through the shell, and those commands are written for CI, which
# runs a POSIX shell. On Windows they need Git Bash or WSL, so tests that run such commands are skipped there.
needs_posix_shell = unittest.skipIf(os.name == "nt", "runs commands through a POSIX shell (on Windows: Git Bash or WSL)")


def vocab(files: dict[str, str]) -> dict[str, str]:
    """The files plus a config file quoting every instruction file's text, so each construct a prose rule
    names is in the repo's code or config vocabulary (a prose rule is shown only then)."""
    import json
    return {**files, "vocab.json": json.dumps({k: v for k, v in files.items() if k.endswith(".md")})}
