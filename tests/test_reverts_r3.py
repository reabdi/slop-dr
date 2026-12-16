import subprocess
import unittest

from slopdr import gitstats, tier
from tests.helpers import commit_all, make_repo

COMPONENTS = [{"name": "web", "paths": ["web/**"]}]
BOGUS = "deadbeefdeadbeefdeadbeefdeadbeefdeadbeef"


def git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


def change(repo, n, message):
    (repo / "web/a.ts").write_text(f"{n}\n")
    commit_all(repo, message)


class RevertAncestryTest(unittest.TestCase):
    def test_normal_revert_counts(self):
        repo = make_repo({"web/a.ts": "1\n"})
        change(repo, 2, "change 2")
        git(repo, "revert", "--no-edit", "HEAD")
        self.assertEqual(gitstats.revert_stats(repo, 200, COMPONENTS)["repo_rate"], round(1 / 3, 4))
        self.assertEqual(len(gitstats.reverts(repo, 200)), 1)

    def test_squash_naming_missing_sha_does_not_count(self):
        repo = make_repo({"web/a.ts": "1\n"})
        change(repo, 2, f"Add feature (#4)\n\n* wip\n\n* Revert \"wip\"\n\nThis reverts commit {BOGUS}.")
        self.assertEqual(gitstats.revert_stats(repo, 200, COMPONENTS)["repo_rate"], 0)
        self.assertEqual(gitstats.reverts(repo, 200), [])

    def _side_branch(self):
        # A commit on a side branch, named by a main-line commit before the side branch is merged.
        repo = make_repo({"web/a.ts": "1\n"})
        main = git(repo, "rev-parse", "--abbrev-ref", "HEAD")
        git(repo, "checkout", "-q", "-b", "side")
        change(repo, 2, "side change")
        side = git(repo, "rev-parse", "HEAD")
        git(repo, "checkout", "-q", main)
        (repo / "web/b.ts").write_text("x\n")
        commit_all(repo, f"Squash (#5)\n\nThis reverts commit {side}.")
        git(repo, "merge", "-q", "--no-edit", "side")
        return repo, main

    def test_non_ancestor_sha_does_not_count(self):
        repo, _ = self._side_branch()
        self.assertEqual(gitstats.revert_stats(repo, 200, COMPONENTS)["repo_rate"], 0)
        self.assertEqual(gitstats.reverts(repo, 200), [])

    def test_tier_breaker_follows_same_rule(self):
        repo, main = self._side_branch()
        self.assertEqual(tier.revert_rates(repo, main, 200, COMPONENTS), {"web": 0})
        repo = make_repo({"web/a.ts": "1\n"})
        main = git(repo, "rev-parse", "--abbrev-ref", "HEAD")
        change(repo, 2, "change 2")
        git(repo, "revert", "--no-edit", "HEAD")
        self.assertEqual(tier.revert_rates(repo, main, 200, COMPONENTS), {"web": 1 / 3})

    def test_subject_only_revert_still_counts_in_stats(self):
        repo = make_repo({"web/a.ts": "1\n"})
        change(repo, 2, 'Revert "something"')
        self.assertEqual(gitstats.revert_stats(repo, 200, COMPONENTS)["repo_rate"], 0.5)
        self.assertEqual(gitstats.reverts(repo, 200), [])


if __name__ == "__main__":
    unittest.main()
