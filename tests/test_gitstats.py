import subprocess
import unittest

from slopdr import gitstats
from tests.helpers import commit_all, make_repo

COMPONENTS = [{"name": "svc", "paths": ["svc/**"]}, {"name": "web", "paths": ["web/**"]}]


class GitstatsTest(unittest.TestCase):
    def test_no_git_gives_none(self):
        repo = make_repo({"web/a.ts": "x\n"}, git=False)
        stats = gitstats.revert_stats(repo, 200, COMPONENTS)
        self.assertIsNone(stats["repo_rate"])
        self.assertEqual(stats["by_component"], {"svc": None, "web": None})

    def test_revert_counted_and_attributed(self):
        repo = make_repo({"web/a.ts": "1\n"})
        for n in (2, 3):
            (repo / "web/a.ts").write_text(f"{n}\n")
            commit_all(repo, f"change {n}")
        subprocess.run(["git", "revert", "--no-edit", "HEAD"], cwd=repo, check=True, capture_output=True)
        stats = gitstats.revert_stats(repo, 200, COMPONENTS)
        self.assertEqual(stats["repo_rate"], 0.25)
        self.assertEqual(stats["by_component"]["web"], 0.25)
        self.assertIsNone(stats["by_component"]["svc"])

    def test_window_limits_commits(self):
        repo = make_repo({"web/a.ts": "1\n"})
        for n in (2, 3, 4):
            (repo / "web/a.ts").write_text(f"{n}\n")
            commit_all(repo, f"change {n}")
        self.assertEqual(gitstats.revert_stats(repo, 1, COMPONENTS)["window"], 1)


if __name__ == "__main__":
    unittest.main()
