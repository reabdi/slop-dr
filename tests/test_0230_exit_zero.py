"""`ruff check --exit-zero` can never fail CI, so it credits no linter in CI, like `|| true`."""
import unittest

from tests.test_heldout_h3 import checks, comp


def in_ci(run):
    wf = ("on: [pull_request]\njobs:\n  lint:\n    runs-on: ubuntu-latest\n    steps:\n"
          f"      - uses: actions/checkout@v4\n      - run: {run}\n")
    files = {"pyproject.toml": "[tool.ruff]\nline-length = 100\n[tool.ruff.lint]\nselect = [\"E\"]\n",
             "pkg/a.py": "x = 1\n", ".github/workflows/ci.yml": wf}
    return checks(files, comp("pkg/**"))["l2.linter_in_ci"][0]


class ExitZeroTest(unittest.TestCase):
    def test_exit_zero_credits_nothing(self):
        self.assertNotEqual(in_ci("ruff check --exit-zero ."), "pass")
        self.assertNotEqual(in_ci("ruff check . --exit-zero && echo done"), "pass")
        self.assertNotEqual(in_ci("flake8 --exit-zero pkg"), "pass")

    def test_a_check_that_can_fail_still_counts(self):
        self.assertEqual(in_ci("ruff check ."), "pass")
        self.assertEqual(in_ci("ruff check --exit-zero --statistics . ; ruff check ."), "pass")
        self.assertEqual(in_ci("bash -c 'echo --exit-zero; ruff check .'"), "pass")


if __name__ == "__main__":
    unittest.main()
