"""slopdr install-agent opencode writes one skills symlink and five command files, and --remove deletes only those."""
import contextlib
import io
import os
import unittest
from unittest import mock

from slopdr import install_agent
from tests.helpers import make_repo

NAMES = ["slop-dr-audit.md", "slop-dr-encode.md", "slop-dr-garden.md", "slop-dr-prove.md", "slop-dr-verify-init.md"]


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = install_agent.cli(["opencode", *argv])
    return code, out.getvalue(), err.getvalue()


class InstallAgentTest(unittest.TestCase):
    def test_repo_install_then_remove_leaves_only_what_was_there(self):
        repo = make_repo({"app.py": "", ".opencode/commands/mine.md": "mine\n"})
        before = sorted(p.relative_to(repo).as_posix() for p in repo.rglob("*") if ".git" not in p.parts)
        code, out, _ = run("--repo", str(repo))
        self.assertEqual(code, 0)
        base = repo.resolve() / ".opencode"
        link = base / "skills" / "slop-dr"
        self.assertEqual(out.splitlines(), [str(link), *(str(base / "commands" / n) for n in NAMES)])
        self.assertEqual(os.readlink(link), str(install_agent.ROOT / "skills"))
        self.assertTrue((link / "audit" / "SKILL.md").is_file())
        audit = (base / "commands" / "slop-dr-audit.md").read_text()
        self.assertTrue(audit.startswith("---\ndescription: \"Slop Doctor audit: "))
        self.assertIn(str(install_agent.ROOT / "skills" / "audit" / "SKILL.md"), audit)
        self.assertIn(str(install_agent.ROOT / "bin" / "slopdr"), audit)
        self.assertIn("$ARGUMENTS", audit)
        self.assertEqual(run("--repo", str(repo))[0], 0)  # a second install replaces its own files
        code, out, _ = run("--repo", str(repo), "--remove")
        self.assertEqual(code, 0)
        self.assertEqual(len(out.splitlines()), 6)
        after = sorted(p.relative_to(repo).as_posix() for p in repo.rglob("*") if ".git" not in p.parts)
        self.assertEqual(after, before)

    def test_refuses_to_replace_what_it_did_not_write(self):
        repo = make_repo({".opencode/commands/slop-dr-prove.md": "someone else's\n"})
        code, out, err = run("--repo", str(repo))
        self.assertEqual((code, out), (2, ""))
        self.assertIn("was not written by slopdr", err)
        self.assertFalse((repo / ".opencode" / "skills").exists())  # nothing written before the refusal
        run("--repo", str(repo), "--remove")
        self.assertEqual((repo / ".opencode/commands/slop-dr-prove.md").read_text(), "someone else's\n")
        repo = make_repo({".opencode/skills/slop-dr/SKILL.md": "x\n"})
        code, _, err = run("--repo", str(repo))
        self.assertEqual(code, 2)
        self.assertIn("not a symlink", err)

    def test_global_install_uses_xdg_config_home(self):
        home = make_repo({}, git=False)
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(home)}):
            self.assertEqual(run()[0], 0)
            self.assertTrue((home / "opencode" / "skills" / "slop-dr").is_symlink())
            self.assertEqual(run("--remove")[0], 0)
        self.assertEqual(list(home.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
