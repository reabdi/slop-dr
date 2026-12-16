"""slopdr remove lists what Slop Doctor added and deletes it only with --yes."""
import contextlib
import io
import json
import unittest

from slopdr import remove
from tests.helpers import make_repo

SKILL = "---\nname: x\n---\n"
FILES = {
    ".slop-dr/config.json": json.dumps({"version": 1, "components": [
        {"name": "web", "stack": "typescript", "paths": ["web/**"]},
        {"name": "../evil", "stack": "generic", "paths": ["x/**"]}]}),
    ".slop-dr/bin/check.py": "",
    ".github/workflows/slop-dr.yml": "name: slop-dr\n",
    ".github/workflows/slop-dr-tier.yml": "name: slop-dr-tier\n",
    ".github/workflows/ci.yml": "name: ci\n",
    ".github/pull_request_template.md": "## Summary\n\n## Verification evidence\n\nx\n",
    ".claude/skills/verify-web/SKILL.md": SKILL,
    ".claude/skills/verify-api/SKILL.md": SKILL,
    ".claude/skills/other/SKILL.md": SKILL,
    "evil/SKILL.md": SKILL,
    "app.py": "",
}


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = remove.cli(list(argv))
    return code, out.getvalue(), err.getvalue()


class RemoveTest(unittest.TestCase):
    def test_lists_without_deleting(self):
        repo = make_repo(FILES)
        code, out, _ = run("--repo", str(repo))
        self.assertEqual(code, 0)
        self.assertEqual(out, "would remove: .slop-dr/\n"
                              "would remove: .github/workflows/slop-dr.yml\n"
                              "would remove: .github/workflows/slop-dr-tier.yml\n"
                              "would remove: .claude/skills/verify-web/\n"
                              "edit by hand: .github/pull_request_template.md: delete its "
                              "## Verification evidence section\n")
        for rel in FILES:
            self.assertTrue((repo / rel).exists(), rel)

    def test_yes_deletes_only_what_it_added(self):
        repo = make_repo(FILES)
        code, out, _ = run("--repo", str(repo), "--yes")
        self.assertEqual(code, 0)
        self.assertIn("removed: .slop-dr/\n", out)
        self.assertIn("removed: .claude/skills/verify-web/\n", out)
        self.assertNotIn("would remove", out)
        gone = {".slop-dr/config.json", ".slop-dr/bin/check.py", ".github/workflows/slop-dr.yml",
                ".github/workflows/slop-dr-tier.yml", ".claude/skills/verify-web/SKILL.md"}
        for rel in FILES:
            self.assertEqual((repo / rel).exists(), rel not in gone, rel)
        self.assertFalse((repo / ".claude/skills/verify-web").exists())
        self.assertEqual((repo / ".github/pull_request_template.md").read_text(),
                         FILES[".github/pull_request_template.md"])

    def test_nothing_to_remove(self):
        repo = make_repo({"app.py": ""})
        self.assertEqual(run("--repo", str(repo)), (0, "nothing to remove\n", ""))

    def test_refuses_outside_a_git_work_tree(self):
        repo = make_repo(FILES, git=False)
        code, _, err = run("--repo", str(repo), "--yes")
        self.assertEqual(code, 2)
        self.assertIn("not in a git work tree", err)
        self.assertTrue((repo / ".slop-dr/config.json").exists())


if __name__ == "__main__":
    unittest.main()
