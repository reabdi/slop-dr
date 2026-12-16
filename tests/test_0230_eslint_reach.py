"""ESLint that never reaches a package lints nothing there (an e2e folder, an extension); an ignore of
one generated file under one path root is no "no linter" (a public/ folder)."""
import unittest

from tests.test_heldout_h3 import checks, comp

TS = "export const x: number = 1;\n"


def ci(run, cwd=None):
    wd = f"        working-directory: {cwd}\n" if cwd else ""
    return ("on: [pull_request]\njobs:\n  lint:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/checkout@v4\n"
            f"      - run: {run}\n{wd}")


def lint(files, *paths):
    got = checks(files, comp(*paths, stack="typescript"), stack="typescript")
    return got["l2.linter_configured"], got["l2.linter_in_ci"]


class EslintReachTest(unittest.TestCase):
    def repo(self, run, cwd=None, root_config=None):
        files = {"dash/package.json": '{"name": "dash"}', "dash/eslint.config.js": "export default [{rules: {eqeqeq: 2}}];\n",
                 "dash/src/a.ts": TS, "e2e/package.json": '{"name": "e2e"}', "e2e/tsconfig.json": "{}",
                 "e2e/t.ts": TS, ".github/workflows/lint.yml": ci(run, cwd)}
        if root_config:
            files["eslint.config.js"] = root_config
        return files

    def test_no_eslint_config_at_or_above_lints_nothing(self):
        configured, in_ci = lint(self.repo("npx eslint ."), "e2e/**")
        self.assertEqual(configured[0], "fail")
        self.assertIn("no ESLint config", configured[1])
        self.assertNotEqual(in_ci[0], "pass")

    def test_config_named_on_the_command_line_still_counts(self):
        configured, _ = lint(self.repo("npx eslint -c dash/eslint.config.js ."), "e2e/**")
        self.assertEqual(configured[0], "pass")

    def test_global_ignores_of_the_package(self):
        cfg = 'export default [{ignores: ["e2e/**"]}, {rules: {}}];\n'
        configured, in_ci = lint(self.repo("npx eslint .", root_config=cfg), "e2e/**")
        self.assertEqual(configured[0], "fail")
        self.assertIn("ignores", configured[1])
        self.assertNotEqual(in_ci[0], "pass")

    def test_other_package_unchanged(self):
        configured, _ = lint(self.repo("npx eslint .", cwd="dash"), "dash/**")
        self.assertEqual(configured[0], "pass")

    def test_one_ignored_generated_root_does_not_veto(self):
        files = {"package.json": '{"name": "app"}', "tsconfig.json": "{}", "src/a.ts": TS,
                 "public/mockServiceWorker.js": "self.x = 1;\n",
                 "eslint.config.js": 'export default [{ignores: ["public/mockServiceWorker.js"]}, {rules: {}}];\n'}
        configured, _ = lint(files, "src/**", "public/**")
        self.assertEqual(configured, ("pass", "a linter is configured: eslint"))

    def test_every_root_ignored_says_so(self):
        files = {"package.json": '{"name": "app"}', "tsconfig.json": "{}", "public/mockServiceWorker.js": "x;\n",
                 "eslint.config.js": 'export default [{ignores: ["public/**"]}, {rules: {}}];\n'}
        configured, _ = lint(files, "public/**")
        self.assertEqual(configured[0], "fail")
        self.assertIn("ignores", configured[1])


if __name__ == "__main__":
    unittest.main()
