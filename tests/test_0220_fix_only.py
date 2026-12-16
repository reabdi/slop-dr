"""`ruff check --fix-only` reports and fails only on fixable violations, so it lints nothing."""
import unittest

from tests.test_heldout_h3 import CI, checks, comp

PY = {"pyproject.toml": "[tool.ruff]\n", "pkg/a.py": "x = 1\n"}


def lint(cmd):
    return checks({**PY, ".github/workflows/ci.yml": CI + f"      - run: {cmd}\n"}, comp("pkg/**"))["l2.linter_in_ci"]


class FixOnlyTest(unittest.TestCase):
    def test_fix_only_credits_nothing(self):
        self.assertNotEqual(lint("ruff check --fix-only --exit-non-zero-on-fix")[0], "pass")

    def test_fix_still_lints(self):
        self.assertEqual(lint("ruff check --fix --exit-non-zero-on-fix")[0], "pass")

    def test_plain_check_lints(self):
        self.assertEqual(lint("ruff check .")[0], "pass")


if __name__ == "__main__":
    unittest.main()
