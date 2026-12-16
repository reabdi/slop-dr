"""A linter config the stack found but says
does not count (linter_miss, e.g. a legacy .eslintrc under ESLint 9) is not reopened as an unread CI linter."""
import json
import unittest

from tests.test_heldout_h3 import checks
from tests.test_runners_tools import ci

CORE = {"name": "core", "stack": "typescript", "paths": ["packages/core/**"]}


class LegacyEslintUnderCiLintTest(unittest.TestCase):
    def test_ci_lint_script_leaves_the_dead_eslintrc_a_fail(self):
        files = {"packages/core/src/a.ts": "x\n", ".eslintrc.json": json.dumps({"root": True}),
                 "package.json": json.dumps({"name": "acme", "devDependencies": {"eslint": "^9.26.0"},
                                             "scripts": {"lint": "turbo run lint"}}),
                 ".github/workflows/ci.yml": ci("pnpm lint")}
        got = checks(files, CORE, "typescript")
        self.assertEqual(got["l2.linter_configured"][0], "fail")
        self.assertIn("ESLint 9 does not load", got["l2.linter_configured"][1])


if __name__ == "__main__":
    unittest.main()
