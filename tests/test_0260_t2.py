"""Lint configs: a repo's own oxlint plugin, scoped restricted imports, ignore lists per
component, pygrep formatting hooks, mypy exclude."""
import unittest

from tests.test_runners_tools import facts_of

SHARED = ("const require = createRequire(import.meta.url)\nexport default {\n  jsPlugins: [\n"
          "    { name: 'acme', specifier: require.resolve('@acme/lint-plugin') },\n"
          "    { name: 'regexp', specifier: require.resolve('eslint-plugin-regexp') },\n  ],\n"
          "  rules: { 'acme/no-raw-sql': 'error', 'regexp/no-dupe': 'error' },\n}\n")


class WorkspacePluginTest(unittest.TestCase):
    """A shared config package found by its `main`, loading a workspace plugin by require.resolve."""

    def facts(self, plugin_name="@acme/lint-plugin"):
        files = {"package.json": '{"workspaces": ["packages/*"], "scripts": {"lint": "oxlint packages"}}',
                 "packages/cfg/package.json": '{"name": "@acme/oxlint-config", "main": "index.mjs"}',
                 "packages/cfg/index.mjs": SHARED,
                 "packages/plug/package.json": f'{{"name": "{plugin_name}", "main": "index.mjs"}}',
                 "packages/plug/index.mjs": "export default { rules: {} }\n",
                 "packages/app/package.json": '{"name": "app"}', "packages/app/src/a.ts": "x\n",
                 "oxlint.config.ts": "import base from '@acme/oxlint-config'\nexport default { ...base }\n"}
        return facts_of("typescript", files, {"name": "app", "paths": ["packages/app/**"]})

    def test_workspace_plugin_is_custom_rules(self):
        self.assertTrue(self.facts()["custom_rules"])

    def test_third_party_plugin_is_not(self):
        self.assertFalse(self.facts(plugin_name="@acme/other")["custom_rules"])


UNDECLARED = ('{"jsPlugins": ["./tools/acme-plugin.mjs"], "rules": {},\n "overrides": [{"files": ["packages/**/*"],'
              ' "rules": {"acme/no-undeclared-dependencies": "%s"}}]}\n')


class UndeclaredDependenciesTest(unittest.TestCase):
    """The repo's own rule allowlisting each package's imports is a boundary check, for files in a
    workspace package the rule's override reaches."""

    def boundaries(self, level="error", paths=("packages/a/**",)):
        files = {"package.json": '{"workspaces": ["packages/*"]}', ".oxlintrc.json": UNDECLARED % level,
                 "tools/acme-plugin.mjs": "export default { rules: {} }\n",
                 "packages/a/package.json": '{"name": "a"}', "packages/a/src/a.ts": "x\n",
                 "packages/loose.ts": "x\n", "other/b/package.json": '{"name": "b"}', "other/b/b.ts": "x\n"}
        return facts_of("typescript", files, {"name": "c", "paths": list(paths)})["boundaries"]

    def test_own_rule_is_a_boundary(self):
        self.assertEqual(self.boundaries(), "oxlint")

    def test_warn_only_is_not(self):
        self.assertFalse(self.boundaries(level="warn"))

    def test_outside_the_override_is_not(self):
        self.assertFalse(self.boundaries(paths=("other/b/**",)))

    def test_a_file_the_root_package_owns_is_not(self):
        self.assertFalse(self.boundaries(paths=("packages/loose.ts",)))


HELPER_CONFIG = """import { defineConfig } from 'oxlint';
const serverPatterns = [
  { message: 'Server code does not run in the browser.', regex: '^(@acme/db|@acme/server)/(models|core)(/|$)' },
];
const browserRule = () => ['error', { patterns: [...serverPatterns] }];
const restrictImports = (
  files: string[],
  rule: unknown,
  excludeFiles?: string[],
): object => ({
  files,
  ...(excludeFiles && { excludeFiles }),
  rules: { 'eslint-core/no-restricted-imports': rule as never },
});
export default defineConfig({
  overrides: [
    restrictImports(['**/*'], ['error', { paths: [{ name: 'lodash', message: 'no' }] }]),
    restrictImports(['%s/**/*.{ts,tsx}'], browserRule()),
  ],
});
"""


class HelperRestrictedImportsTest(unittest.TestCase):
    """Restricted-imports blocks built by a local helper `(files, rule) => ({files, rules})`, with
    the rule's patterns in named consts and given as `regex`, are read like literal blocks."""

    def boundaries(self, area="web"):
        files = {"package.json": '{"workspaces": ["packages/*", "web"], "scripts": {"lint": "oxlint ."}}',
                 "oxlint.config.mts": HELPER_CONFIG % area, "web/package.json": '{"name": "web"}',
                 "web/src/a.ts": "x\n", "packages/db/package.json": '{"name": "@acme/db"}',
                 "packages/db/models/m.ts": "x\n", "other/b.ts": "x\n"}
        return {c: facts_of("typescript", files, {"name": c, "paths": [c + "/**"]})["boundaries"]
                for c in ("web", "other")}

    def test_helper_block_is_a_boundary(self):
        self.assertEqual(self.boundaries(), {"web": "oxlint", "other": False})

    def test_whole_repo_block_is_not(self):
        self.assertFalse(self.boundaries(area="**")["web"])


LOCAL_HOOK = ("repos:\n  - repo: local\n    hooks:\n      - id: %s\n        name: x\n        language: pygrep\n"
              "        entry: '%s'\n        types: [python]\n")


class PygrepFormattingTest(unittest.TestCase):
    """A local pygrep hook whose pattern names no identifier (double backticks) bans no API; it is
    still the project's own rule."""

    def facts(self, entry):
        files = {".pre-commit-config.yaml": LOCAL_HOOK % ("h", entry), "pyproject.toml": "[project]\nname = 'p'\n",
                 "p/a.py": "x = 1\n"}
        return facts_of("python", files, {"name": "p", "paths": ["**"]})

    def test_formatting_pattern_is_no_banned_api(self):
        got = self.facts("(?<!`)``(?!`)")
        self.assertFalse(got["banned_api"])
        self.assertTrue(got["custom_rules"])

    def test_identifier_pattern_is(self):
        self.assertTrue(self.facts(r"\bprint\(")["banned_api"])


class WarnOnlyTest(unittest.TestCase):
    """A restricted-syntax rule at warn bans nothing unless the run fails on warnings; it is
    still a project rule."""

    def facts(self, lint="eslint ."):
        files = {"eslint.config.js": "export default [{ rules: { 'no-restricted-syntax': ['warn', "
                                     "{ selector: 'CallExpression[callee.name=\"eval\"]', message: 'no' }] } }]\n",
                 "package.json": f'{{"scripts": {{"lint": "{lint}"}}}}', "src/a.ts": "x\n"}
        return facts_of("typescript", files, {"name": "s", "paths": ["**"]})

    def test_warn_is_no_banned_api(self):
        got = self.facts()
        self.assertFalse(got["banned_api"])
        self.assertTrue(got["custom_rules"])

    def test_max_warnings_zero_makes_it_count(self):
        self.assertTrue(self.facts("eslint . --max-warnings 0")["banned_api"])


class CdScriptTest(unittest.TestCase):
    """A root script `cd e2e && npm run test` runs e2e's test script, not every package's."""

    def test_cd_scopes_the_script_call(self):
        from tests.test_runners_tools import checks_of, ci, run
        files = {"package.json": '{"workspaces": ["e2e", "cli"], "scripts": {"e2e": "cd e2e && npm run test"}}',
                 "e2e/package.json": '{"name": "e2e", "scripts": {"test": "vitest run"}}', "e2e/a.test.ts": "x\n",
                 "cli/package.json": '{"name": "cli", "scripts": {"test": "vitest run"}}', "cli/a.test.ts": "x\n",
                 "cli/a.ts": "x\n", ".github/workflows/ci.yml": ci("npm run e2e")}
        comps = [{"name": n, "paths": [n + "/**"], "stack": "typescript"} for n in ("e2e", "cli")]
        got = run(files, comps)
        self.assertEqual(checks_of(got, "e2e")["l3.verify_in_ci"]["result"], "pass")
        self.assertNotEqual(checks_of(got, "cli")["l3.verify_in_ci"]["result"], "pass")


class OxlintIgnoreListTest(unittest.TestCase):
    """A `!` pattern earlier in ignorePatterns does not hide the patterns after it."""

    def test_patterns_after_a_negation_still_ignore(self):
        files = {".oxlintrc.json": '{"ignorePatterns": ["**/api/*", "!**/pages/api/*", "**/*.json", "gen/*"]}',
                 "package.json": '{"scripts": {"lint": "oxlint ."}}', "gen/a.js": "x\n", "gen/b.ts": "x\n",
                 "src/a.ts": "x\n"}
        self.assertIsNone(facts_of("typescript", files, {"name": "gen", "paths": ["gen/**"]})["linter"])
        self.assertEqual(facts_of("typescript", files, {"name": "src", "paths": ["src/**"]})["linter"], "oxlint")

    def test_declarations_and_generated_files_left_over_do_not_count(self):
        """The ignore list covers every hand-written file; a .d.ts and a generated route
        tree are left."""
        files = {"oxlint.config.ts": "export default { ignorePatterns: ['**/app', '**/web/router.tsx'] }\n",
                 "package.json": '{"scripts": {"lint": "oxlint ."}}', "web/app/a.tsx": "x\n",
                 "web/router.tsx": "x\n", "web/types.d.ts": "x\n",
                 "web/routeTree.gen.ts": "/* eslint-disable */\n// This file was automatically generated by X.\n"}
        web = {"name": "web", "paths": ["web/**"]}
        self.assertIsNone(facts_of("typescript", files, web)["linter"])
        files["web/extra.ts"] = "x\n"
        self.assertEqual(facts_of("typescript", files, web)["linter"], "oxlint")


if __name__ == "__main__":
    unittest.main()
