"""TypeScript: oxlint jsPlugins, vite-plus lint blocks, the ESLint config chain, scoped
restricted imports as boundaries, and the scope of the tsc a script runs."""
import json
import unittest

from tests.test_runners_tools import checks_of, ci, facts_of, pkg, run

PKG = {"name": "p", "paths": ["packages/p/**"]}
ROOT = {"name": "root", "paths": ["src/**"]}


class OxlintJsPluginsTest(unittest.TestCase):
    def rules(self, config):
        return facts_of("typescript", {".oxlintrc.json": config, "src/a.ts": "x\n"}, ROOT)["custom_rules"]

    def test_local_js_plugin_is_custom_rules(self):
        self.assertTrue(self.rules('{"jsPlugins": ["./tooling/oxlint-plugin/index.ts"], "rules": {"own/no-x": "error"}}'))

    def test_local_js_plugin_object_form(self):
        self.assertTrue(self.rules('{"jsPlugins": [{"name": "x", "specifier": "../plugin.js"}], "rules": {"x/no-y": "error"}}'))

    def test_registry_js_plugin_is_not(self):
        self.assertFalse(self.rules('{"jsPlugins": ["eslint-plugin-react"], "rules": {}}'))


VITE = ("import { defineConfig } from 'vite-plus'\nexport default defineConfig({\n"
        "  fmt: { ignorePatterns: ['src/**'] },\n"
        "  lint: { %s rules: { 'no-console': 'error', 'own/no-x': 'error' } },\n})\n")


class VitePlusTest(unittest.TestCase):
    def test_lint_block_is_oxlint_and_fmt_ignores_do_not_count(self):
        got = facts_of("typescript", {"vite.config.ts": VITE % "", "src/a.ts": "x\n"}, ROOT)
        self.assertEqual(got["linter"], "oxlint")

    def test_lint_ignores_leave_the_component_out(self):
        got = facts_of("typescript", {"vite.config.ts": VITE % "ignorePatterns: ['src/**'],", "src/a.ts": "x\n"},
                       ROOT)
        self.assertIsNone(got["linter"])

    def test_plain_vite_config_is_not_a_linter(self):
        text = "import { defineConfig } from 'vite'\nexport default defineConfig({ lint: { x: 1 } })\n"
        self.assertIsNone(facts_of("typescript", {"vite.config.ts": text, "src/a.ts": "x\n"}, ROOT)["linter"])

    def test_js_plugins_in_lint_block(self):
        got = facts_of("typescript", {"vite.config.ts": VITE % "jsPlugins: ['./rules/index.js'],", "src/a.ts": "x\n"},
                       ROOT)
        self.assertTrue(got["custom_rules"])

    def test_vp_lint_runs_oxlint_in_ci(self):
        files = {"vite.config.ts": VITE % "", "src/a.ts": "x\n", "package.json": pkg(lint="vp lint src"),
                 ".github/workflows/ci.yml": ci("pnpm run lint")}
        got = checks_of(run(files, [dict(ROOT, stack="typescript")]), "root")
        self.assertEqual(got["l2.linter_configured"]["result"], "pass")
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass")


BASE = json.dumps({"overrides": [{"files": ["src/**/*.ts"], "rules": {"@typescript-eslint/no-restricted-imports": [
    "error", {"patterns": [{"group": ["@acme/editor", "../../editor"], "message": "must be independent"}]}]}}]})


class EslintChainTest(unittest.TestCase):
    def facts(self, files, component=PKG):
        base = {"packages/p/src/a.ts": "x\n", "packages/p/package.json": json.dumps({"name": "@acme/p"}),
                "packages/editor/package.json": json.dumps({"name": "@acme/editor"}),
                "packages/editor/src/b.ts": "x\n"}
        return facts_of("typescript", {**base, **files}, component)

    def test_extends_a_relative_base(self):
        got = self.facts({"packages/eslintrc.base.json": BASE,
                          "packages/p/.eslintrc.json": '{"extends": ["../eslintrc.base.json"]}'})
        self.assertFalse(got["banned_api"])  # a ban of the repo's own packages only is a boundary
        self.assertEqual(got["boundaries"], "eslint")

    def test_legacy_cascade_to_the_root(self):
        got = self.facts({".eslintrc.json": '{"rules": {"no-restricted-imports": ["error", "jotai"]}}',
                          "packages/p/.eslintrc.json": '{"rules": {}}'})
        self.assertTrue(got["banned_api"])
        self.assertFalse(got["boundaries"])  # a global ban of a third-party module is no boundary

    def test_root_true_stops_the_cascade(self):
        got = self.facts({".eslintrc.json": '{"rules": {"no-restricted-imports": ["error", "jotai"]}}',
                          "packages/p/.eslintrc.json": '{"root": true, "rules": {}}'})
        self.assertFalse(got["banned_api"])

    def test_flat_config_imports_the_root(self):
        got = self.facts({"eslint.config.js": "export default [{rules: {'no-restricted-syntax': ['error', 'Identifier[name=\"x\"]']}}]\n",
                          "packages/p/eslint.config.js": "import root from '../../eslint.config.js'\n"
                                                         "export default [...root]\n"})
        self.assertTrue(got["banned_api"])

    def test_flat_config_does_not_cascade(self):
        got = self.facts({"eslint.config.js": "export default [{rules: {'no-restricted-syntax': ['error', 'Identifier[name=\"x\"]']}}]\n",
                          "packages/p/eslint.config.js": "export default [{rules: {eqeqeq: 2}}]\n"})
        self.assertFalse(got["banned_api"])


class RestrictedImportBoundaryTest(unittest.TestCase):
    def boundaries(self, config, component=PKG, name=".eslintrc.json"):
        files = {name: config, "packages/p/src/adapters/a.ts": "x\n", "packages/p/src/core/c.ts": "x\n",
                 "packages/p/package.json": json.dumps({"name": "@acme/p"}),
                 "packages/q/package.json": json.dumps({"name": "@acme/q"}), "packages/q/src/b.ts": "x\n"}
        return facts_of("typescript", files, component)["boundaries"]

    @staticmethod
    def override(files, *groups, rule="no-restricted-imports"):
        return json.dumps({"overrides": [{"files": files, "rules": {rule: [
            "error", {"patterns": [{"group": list(groups)}]}]}}]})

    def test_scoped_ban_of_another_package(self):
        self.assertEqual(self.boundaries(self.override(["packages/p/**"], "@acme/q")), "eslint")

    def test_scoped_ban_of_a_sibling_directory(self):
        config = self.override(["packages/p/src/adapters/**"], "**/core/**",
                               rule="@typescript-eslint/no-restricted-imports")
        self.assertEqual(self.boundaries(config), "eslint")

    def test_oxlint_override(self):
        self.assertEqual(self.boundaries(self.override(["packages/p/src/adapters/**"], "**/core/**"),
                                         name=".oxlintrc.json"), "oxlint")

    def test_ban_of_own_package_barrel_is_not(self):
        self.assertFalse(self.boundaries(self.override(["packages/p/**"], "@acme/p", "..", ".")))

    def test_unscoped_ban_is_not(self):
        self.assertFalse(self.boundaries(self.override(["**/*.ts"], "@acme/q")))

    def test_third_party_ban_is_not(self):
        self.assertFalse(self.boundaries(self.override(["packages/p/**"], "lodash")))

    def test_scope_must_reach_the_component(self):
        other = {"name": "q", "paths": ["packages/q/**"]}
        self.assertFalse(self.boundaries(self.override(["packages/p/**"], "@acme/q"), component=other))

    # the last block setting the rule for a file decides it
    @staticmethod
    def oxlint(*blocks):
        return json.dumps({"overrides": [{"files": f, "rules": {"no-restricted-imports": v}} for f, v in blocks]})

    def test_later_oxlint_override_replaces_the_boundary(self):
        config = self.oxlint((["packages/p/**"], ["error", {"paths": ["@acme/q", "path"]}]),
                             (["packages/{p,r}/**"], ["error", {"paths": ["path"]}]))
        self.assertFalse(self.boundaries(config, name=".oxlintrc.json"))

    def test_later_override_turning_it_off(self):
        config = self.oxlint((["packages/p/**"], ["error", {"paths": ["@acme/q"]}]), (["packages/p/**"], "off"))
        self.assertFalse(self.boundaries(config, name=".oxlintrc.json"))

    def test_later_override_of_other_files_keeps_it(self):
        config = self.oxlint((["packages/**"], ["error", {"paths": ["@acme/q"]}]),
                             (["packages/q/**"], ["error", {"paths": ["path"]}]))
        self.assertEqual(self.boundaries(config, name=".oxlintrc.json"), "oxlint")

    def test_excluded_files_keep_the_earlier_block(self):
        config = json.loads(self.oxlint((["packages/p/**"], ["error", {"paths": ["@acme/q"]}]),
                                        (["packages/p/**"], ["error", {"paths": ["ivya"]}])))
        config["overrides"][1]["excludeFiles"] = ["packages/p/src/core/**"]
        self.assertEqual(self.boundaries(json.dumps(config), name=".oxlintrc.json"), "oxlint")

    def test_later_flat_config_block_replaces_the_boundary(self):
        boundary = "{ files: ['packages/p/**'], rules: { 'no-restricted-imports': ['error', { paths: ['@acme/q'] }] } }"
        banned = "{ files: ['packages/**'], rules: { 'no-restricted-imports': ['error', 'node:fs', 'lodash'] } }"
        self.assertFalse(self.boundaries(f"export default [\n  {boundary},\n  {banned},\n]\n",
                                         name="eslint.config.js"))
        self.assertEqual(self.boundaries(f"export default [\n  {banned},\n  {boundary},\n]\n",
                                         name="eslint.config.js"), "eslint")

    def test_shared_scope_ban_of_a_sibling_package(self):
        # packages/** banning @acme/q: a boundary for p, a self-import ban for q
        config = self.oxlint((["packages/**"], ["error", {"paths": ["@acme/q"]}]))
        self.assertEqual(self.boundaries(config, name=".oxlintrc.json"), "oxlint")
        other = {"name": "q", "paths": ["packages/q/**"]}
        self.assertFalse(self.boundaries(config, component=other, name=".oxlintrc.json"))

    def test_non_member_package_json_is_not_a_package(self):
        # a test fixture named like a package is not the workspace package
        files = {".oxlintrc.json": self.oxlint((["packages/**"], ["error", {"paths": ["@acme/q"]}])),
                 "package.json": json.dumps({"workspaces": ["packages/*"]}),
                 "packages/q/package.json": json.dumps({"name": "@acme/q"}), "packages/q/src/b.ts": "x\n",
                 "test/fixtures/fake/package.json": json.dumps({"name": "@acme/q"})}
        self.assertFalse(facts_of("typescript", files, {"name": "q", "paths": ["packages/q/**"]})["boundaries"])


class TscScopeTest(unittest.TestCase):
    def audit(self, script, tsconfig):
        files = {"tsconfig.json": json.dumps(tsconfig), "src/a.ts": "x\n", "docs/b.ts": "x\n",
                 "package.json": pkg(typecheck=script), ".github/workflows/ci.yml": ci("npm run typecheck")}
        comps = [{"name": "src", "paths": ["src/**"], "stack": "typescript"},
                 {"name": "docs", "paths": ["docs/**"], "stack": "typescript"}]
        result = run(files, comps)
        return {n: checks_of(result, n)["l2.typechecker_in_ci"]["result"] for n in ("src", "docs")}

    def test_root_tsc_include_decides(self):
        self.assertEqual(self.audit("tsc", {"include": ["src"]}), {"src": "pass", "docs": "na"})

    def test_include_after_extends(self):
        files = {"tsconfig.base.json": json.dumps({"include": ["src"]}),
                 "tsconfig.json": json.dumps({"extends": "./tsconfig.base.json"}), "src/a.ts": "x\n", "docs/b.ts": "x\n"}
        got = facts_of("typescript", files, {"name": "docs", "paths": ["docs/**"]})
        self.assertIn("checks none of the files under docs", got["typechecker_miss"])


if __name__ == "__main__":
    unittest.main()
