"""pre-commit.ci shows itself through its bot's commits when the repo has no `ci:` block and
no badge; the audit then reads it like the badge, and the not_in_ci finding stays silent."""
import subprocess
import unittest

from slopdr import adapters
from slopdr.check import list_files
from tests.helpers import make_repo
from tests.test_heldout4_python import HOOKS
from tests.test_heldout_h3 import comp

FILES = {"pyproject.toml": "[tool.ruff]\n", "app/a.py": "x = 1\n", ".pre-commit-config.yaml": HOOKS}


def commit_as(repo, name):
    subprocess.run(["git", "commit", "-q", "--allow-empty", "-m", "auto fixes", "--author",
                    f"{name} <66853113+{name}@users.noreply.github.com>"], cwd=repo, check=True)


def linter_in_ci(repo):
    listed = list_files(repo)
    component = comp("app/**")
    owned = adapters.owned_files(listed, component)
    f = adapters.load_adapters()["python"].module.facts(repo, listed, component, owned)
    got = {c.id: (c.result, c.detail) for c in adapters.standard_checks(
        component, f, adapters.ci_text(repo, listed, component, owned), owned, listed,
        adapters.ci_runs(repo, listed, component, owned))}
    return got["l2.linter_in_ci"]


class PreCommitCiBotTest(unittest.TestCase):
    def test_bot_commits_mean_pre_commit_ci_runs_the_hooks(self):
        repo = make_repo(FILES)
        commit_as(repo, "pre-commit-ci[bot]")
        got = linter_in_ci(repo)
        self.assertEqual(got[0], "pass")
        self.assertIn("pre-commit-ci[bot]", got[1])

    def test_no_bot_commit_changes_nothing(self):
        repo = make_repo(FILES)
        commit_as(repo, "dependabot[bot]")
        self.assertNotEqual(linter_in_ci(repo)[0], "pass")

    def test_a_workflow_running_pre_commit_is_read_instead(self):
        wf = ("on: [pull_request]\njobs:\n  a:\n    runs-on: x\n    steps:\n      - run: pre-commit run --all-files\n")
        repo = make_repo({**FILES, ".github/workflows/ci.yml": wf})
        commit_as(repo, "pre-commit-ci[bot]")
        self.assertNotIn("pre-commit-ci[bot]", linter_in_ci(repo)[1])


if __name__ == "__main__":
    unittest.main()
