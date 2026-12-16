"""Legacy ESLint ignorePatterns cascade, a package's `!**/*` un-ignores the root's `**/*`."""
import json
import unittest

from tests.test_runners_tools import checks_of, ci, run


def files(package_patterns):
    return {
        ".eslintrc.json": json.dumps({"root": True, "ignorePatterns": ["**/*"], "rules": {}}),
        "packages/a/.eslintrc.json": json.dumps({"extends": ["../../.eslintrc.json"],
                                                 "ignorePatterns": package_patterns,
                                                 "rules": {"no-console": "error"}}),
        "packages/a/package.json": json.dumps({"name": "a", "scripts": {"lint": "eslint ."}}),
        "packages/a/src/index.ts": "export const a = 1;\n",
        "package.json": json.dumps({"name": "root", "private": True, "workspaces": ["packages/*"]}),
        ".github/workflows/ci.yml": ci("npm run lint -w packages/a"),
    }


COMPONENT = [{"name": "a", "stack": "typescript", "paths": ["packages/a/**"]}]


class NxIgnoreCascadeTest(unittest.TestCase):
    def test_package_negation_unignores(self):
        got = checks_of(run(files(["!**/*"]), COMPONENT), "a")["l2.linter_configured"]
        self.assertEqual(got["result"], "pass", got)

    def test_root_ignore_alone_still_ignores(self):
        got = checks_of(run(files([]), COMPONENT), "a")["l2.linter_configured"]
        self.assertNotEqual(got["result"], "pass", got)


class ExtendedRootStopsCascadeTest(unittest.TestCase):
    """A package config that extends a `root: true` base does not get the rules of the directory config above."""

    def _files(self, base_root):
        rule = {"no-restricted-syntax": ["error", {"selector": "CallExpression[callee.name='legacy']",
                                                    "message": "no"}]}
        return {
            ".eslintrc.json": json.dumps({"root": True, "rules": rule}),
            ".eslintrc.base.json": json.dumps({"root": base_root, "rules": {"no-console": "error"}}),
            "packages/a/.eslintrc.json": json.dumps({"extends": ["../../.eslintrc.base.json"], "rules": {}}),
            "packages/a/package.json": json.dumps({"name": "a", "scripts": {"lint": "eslint ."}}),
            "packages/a/src/index.ts": "export const a = 1;\n",
            "package.json": json.dumps({"name": "root", "private": True, "workspaces": ["packages/*"]}),
            ".github/workflows/ci.yml": ci("npm run lint -w packages/a"),
        }

    def test_base_with_root_true_hides_the_directory_config(self):
        got = checks_of(run(self._files(True), COMPONENT), "a")["l2.custom_rules_present"]
        self.assertNotEqual(got["result"], "pass", got)

    def test_base_without_root_cascades(self):
        got = checks_of(run(self._files(False), COMPONENT), "a")["l2.custom_rules_present"]
        self.assertEqual(got["result"], "pass", got)


if __name__ == "__main__":
    unittest.main()
