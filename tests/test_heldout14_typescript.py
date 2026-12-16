"""TypeScript: shared ESLint bases, vite-plus configs re-exported from a package, Biome
noRestrictedImports, and konsistent rules run in CI."""
import json
import unittest

from tests.test_runners_tools import ci, facts_of

ROOT = {"name": "root", "paths": ["src/**"]}
CORE = {"name": "core", "paths": ["core/**"]}
BASE = json.dumps({"rules": {"eqeqeq": "warn"}})


class SharedEslintBaseTest(unittest.TestCase):
    def test_shared_base_alone_is_no_linter(self):
        got = facts_of("typescript", {".eslintrc.shared.json": BASE, "src/a.ts": "x\n"}, ROOT)
        self.assertIsNone(got["linter"])

    def test_a_config_extending_it_is_eslint(self):
        files = {".eslintrc.shared.json": BASE, "core/a.ts": "x\n",
                 "core/.eslintrc.json": json.dumps({"extends": ["../.eslintrc.shared.json"]})}
        self.assertEqual(facts_of("typescript", files, CORE)["linter"], "eslint")

    def test_eslint_own_names_still_count(self):
        for name in (".eslintrc", ".eslintrc.json", ".eslintrc.cjs", ".eslintrc.yml"):
            got = facts_of("typescript", {name: BASE, "src/a.ts": "x\n"}, ROOT)
            self.assertEqual(got["linter"], "eslint", name)


LINT = ("export const lintConfig = {\n  jsPlugins: [{ name: 'acme', specifier: './plugins/index.ts' }],\n"
        "  rules: { 'acme/no-raw-fetch': 'error', 'no-restricted-globals': ['error', 'fetch'] },\n}\n")
REPO = ("import { defineConfig } from 'vite-plus'\nimport { lintConfig } from './lint.config.ts'\n"
        "export default defineConfig({ staged: { [lintFiles]: 'vp check' }, lint: lintConfig })\n")


class VitePlusReExportTest(unittest.TestCase):
    def facts(self, files):
        return facts_of("typescript", {"src/a.ts": "x\n", **files}, ROOT)

    def assert_oxlint(self, got):
        self.assertEqual(got["linter"], "oxlint")
        self.assertTrue(got["custom_rules"])
        self.assertTrue(got["banned_api"])

    def test_default_reexported_from_a_workspace_package(self):
        self.assert_oxlint(self.facts({
            "vite.config.ts": "export { default } from '@acme/tooling/repository'\n",
            "tooling/package.json": json.dumps({"name": "@acme/tooling", "exports": {
                "./repository": "./repository.config.ts"}}),
            "tooling/repository.config.ts": REPO, "tooling/lint.config.ts": LINT}))

    def test_default_reexported_by_relative_path(self):
        self.assert_oxlint(self.facts({"vite.config.ts": "export { default } from './tooling/repository.config'\n",
                                       "tooling/repository.config.ts": REPO, "tooling/lint.config.ts": LINT}))

    def test_lint_bound_to_a_local_name(self):
        text = LINT + "import { defineConfig } from 'vite-plus'\nexport default defineConfig({ lint: lintConfig })\n"
        self.assert_oxlint(self.facts({"vite.config.ts": text}))

    def test_reexport_of_a_plain_vite_config_is_no_linter(self):
        got = self.facts({"vite.config.ts": "export { default } from './tooling/vite.ts'\n",
                          "tooling/vite.ts": "import { defineConfig } from 'vite'\nexport default defineConfig({})\n"})
        self.assertIsNone(got["linter"])

    def test_unresolved_lint_name_is_no_linter(self):
        text = "import { defineConfig } from 'vite-plus'\nimport { c } from 'some-pkg'\nexport default defineConfig({ lint: c })\n"
        self.assertIsNone(self.facts({"vite.config.ts": text})["linter"])


def biome(*overrides, rules=None):
    return json.dumps({"linter": {"enabled": True, "rules": rules or {"recommended": True}},
                       "overrides": list(overrides)})


def restrict(includes, *groups, paths=None, level="error"):
    options = {"patterns": [{"group": list(g), "message": "no"} for g in groups]}
    if paths:
        options["paths"] = paths
    return {"includes": includes, "linter": {"rules": {"style": {"noRestrictedImports": {
        "level": level, "options": options}}}}}


LIB = {"name": "lib", "paths": ["packages/lib/**"]}
WORKSPACE = {"packages/lib/package.json": json.dumps({"name": "@acme/lib"}), "packages/lib/src/a.ts": "x\n",
             "apps/web/package.json": json.dumps({"name": "@acme/web"}), "apps/web/b.ts": "x\n"}


class BiomeRestrictedImportsTest(unittest.TestCase):
    def facts(self, config, component=LIB):
        return facts_of("typescript", {"biome.json": config, **WORKSPACE}, component)

    def test_scoped_ban_of_another_package_is_a_boundary(self):
        got = self.facts(biome(restrict(["packages/lib/**/*.{ts,tsx}"], ["@acme/web", "@acme/web/**"])))
        self.assertEqual(got["boundaries"], "biome")
        self.assertFalse(got["banned_api"])  # layering patterns are no banned-API list
        self.assertFalse(got["custom_rules"])

    def test_relative_directory_pattern_is_a_boundary(self):
        got = self.facts(biome(restrict(["packages/lib/**"], ["../../apps/web/**"])))
        self.assertEqual(got["boundaries"], "biome")

    def test_a_fence_round_under_half_the_sources_is_no_boundary(self):
        root = {"name": "root", "paths": ["packages/lib/**", "scripts/**"]}
        files = {"scripts/a.ts": "x\n", "scripts/b.ts": "x\n"}
        config = biome(restrict(["packages/lib/**"], ["@acme/web"]))
        got = facts_of("typescript", {"biome.json": config, **WORKSPACE, **files}, root)
        self.assertFalse(got["boundaries"])

    def test_ban_scoped_to_another_folder_does_not_reach(self):
        got = self.facts(biome(restrict(["apps/web/**"], ["@acme/lib"])))
        self.assertFalse(got["boundaries"])

    def test_off_and_unscoped_bans_are_no_boundary(self):
        self.assertFalse(self.facts(biome(restrict(["packages/lib/**"], ["@acme/web"], level="off")))["boundaries"])
        self.assertFalse(self.facts(biome(rules={"style": {"noRestrictedImports": {
            "level": "error", "options": {"patterns": [{"group": ["@acme/web"]}]}}}}))["boundaries"])

    def test_paths_ban_of_a_third_party_module_is_banned_api(self):
        got = self.facts(biome(rules={"style": {"noRestrictedImports": {
            "level": "error", "options": {"paths": {"lodash": "use lodash-es"}}}}}))
        self.assertTrue(got["banned_api"])
        self.assertFalse(got["boundaries"])

    def test_filename_match_is_a_custom_rule(self):
        rule = {"includes": ["packages/lib/**/*repository*.ts"], "linter": {"rules": {"style": {
            "useFilenamingConvention": {"level": "error", "options": {"match": "NOT-ALLOWED[.](.+)"}}}}}}
        self.assertTrue(self.facts(biome(rule))["custom_rules"])
        self.assertFalse(self.facts(biome(dict(rule, includes=["apps/**"])))["custom_rules"])


CONVENTIONS = ("import { defineConventions } from '@konsistent/convention'\nexport const conventions = defineConventions([\n"
               "  { name: 'has-readme', must: { haveFiles: ['README.md'] } },\n"
               "  { name: 'no-bare-zod', description: 'import zod/v4', mustNot: { importValuesFrom: 'zod' } },\n])\n")


def konsistent(use="acme/no-bare-zod"):
    return json.dumps({"version": "v1", "conventionSources": {"acme": "acme-conventions"}, "conventions": [
        {"name": "c", "paths": ["packages/*/src/**/*.ts", "!packages/legacy"], "must": [{"use": use}]}]})


P = {"name": "p", "paths": ["packages/p/**"]}
LEGACY = {"name": "legacy", "paths": ["packages/legacy/**"]}


class KonsistentTest(unittest.TestCase):
    def facts(self, component=P, run="pnpm konsistent:check", use="acme/no-bare-zod"):
        files = {"package.json": json.dumps({"name": "root", "scripts": {
                     "konsistent:check": "konsistent --config-path .github/konsistent.json"}}),
                 ".github/konsistent.json": konsistent(use),
                 "tools/conventions/package.json": json.dumps({"name": "acme-conventions"}),
                 "tools/conventions/src/index.ts": CONVENTIONS,
                 "packages/p/src/a.ts": "x\n", "packages/legacy/src/b.ts": "x\n"}
        if run:
            files[".github/workflows/ci.yml"] = ci(run)
        return facts_of("typescript", files, component)

    def test_import_ban_run_in_ci_is_banned_api(self):
        self.assertTrue(self.facts()["banned_api"])

    def test_turbo_root_task_reaches_it(self):
        self.assertTrue(self.facts(run="pnpm exec turbo run //#konsistent:check")["banned_api"])

    def test_excluded_component_is_not_credited(self):
        self.assertFalse(self.facts(LEGACY)["banned_api"])

    def test_a_convention_that_bans_no_import_is_none(self):
        self.assertFalse(self.facts(use="acme/has-readme")["banned_api"])

    def test_not_run_in_ci_is_unknown_never_credited(self):
        for run in (None, "pnpm konsistent validate --config-path .github/konsistent.json"):
            got = self.facts(run=run)
            self.assertFalse(got["banned_api"])
            self.assertIn("konsistent", got["config_unknown"]["l1.banned_api_list"])

    def test_no_konsistent_config_sets_no_unknown(self):
        got = facts_of("typescript", {"src/a.ts": "x\n"}, ROOT)
        self.assertEqual(got["config_unknown"], {})


if __name__ == "__main__":
    unittest.main()
