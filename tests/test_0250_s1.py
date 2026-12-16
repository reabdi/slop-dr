"""Tools still unread. dependency-cruiser run with --config, Biome GritQL plugins, ESLint 9 dropping
.eslintrc, and a hatch env script running mypy."""
import json
import unittest

from tests.test_heldout_h3 import checks, comp
from tests.test_runners_tools import ci, facts_of

CI = ".github/workflows/ci.yml"
CORE = {"name": "core", "stack": "typescript", "paths": ["packages/core/**"]}
DEMO = {"name": "demo", "stack": "typescript", "paths": ["examples/demo/**"]}
TOOLS = {"name": "tools", "stack": "typescript", "paths": ["packages/tools/**"]}
CRUISER = "module.exports = { forbidden: [{ name: 'no-up', severity: 'error', from: {}, to: {} }] }\n"


def root_pkg(**scripts):
    return json.dumps({"name": "acme", "private": True, "scripts": scripts})


class CruiserConfigFlagTest(unittest.TestCase):
    def facts(self, script, extra=None, component=CORE):
        files = {"package.json": root_pkg(**{"lint:deps": script}), "cruise.config.mjs": CRUISER,
                 "packages/core/src/a.ts": "x\n", "examples/demo/a.ts": "x\n", "packages/tools/a.ts": "x\n",
                 CI: ci("pnpm lint:deps"), **(extra or {})}
        return facts_of("typescript", files, component)

    def test_config_flag_names_the_boundary_config(self):
        for flag in ("--config cruise.config.mjs", "-c cruise.config.mjs", "--config=cruise.config.mjs"):
            self.assertEqual(self.facts(f"depcruise {flag} packages")["boundaries"], "dependency-cruiser", flag)

    def test_targets_scope_the_run(self):
        self.assertFalse(self.facts("depcruise --config cruise.config.mjs packages", component=DEMO)["boundaries"])

    def test_warn_only_config_gates_nothing(self):
        got = self.facts("depcruise --config cruise.config.mjs packages",
                         {"cruise.config.mjs": CRUISER.replace("'error'", "'warn'")})
        self.assertFalse(got["boundaries"])

    def test_globs_from_an_imported_json_scope_the_rules(self):
        config = ("import arch from './arch.json' with { type: 'json' };\n"
                  "export default { forbidden: arch.groups.map(g => ({ severity: 'error', from: { path: g } })) }\n")
        extra = {"cruise.config.mjs": config, "arch.json": json.dumps({"groups": ["packages/core/**"]})}
        self.assertTrue(self.facts("depcruise --config cruise.config.mjs packages", extra)["boundaries"])
        self.assertFalse(self.facts("depcruise --config cruise.config.mjs packages", extra, TOOLS)["boundaries"])

    def test_missing_config_file_is_nothing(self):
        self.assertFalse(self.facts("depcruise --config nope.mjs packages")["boundaries"])


GRIT_BAN = 'language js\n`import $_ from "lodash"` where { register_diagnostic(span=$_, message="no lodash") }\n'
GRIT_CAST = 'language js\nTsAsExpression() as $c where { register_diagnostic(span=$c, message="no cast") }\n'


class BiomeGritPluginTest(unittest.TestCase):
    def facts(self, files, component=CORE):
        return facts_of("typescript", {"packages/core/src/a.ts": "x\n", **files}, component)

    def test_relative_grit_plugin_is_a_custom_rule(self):
        got = self.facts({"biome.json": json.dumps({"plugins": ["./lint/no-cast.grit"]}),
                          "lint/no-cast.grit": GRIT_CAST})
        self.assertTrue(got["custom_rules"])
        self.assertFalse(got["banned_api"])

    def test_plugin_banning_an_import_is_banned_api(self):
        got = self.facts({"biome.json": json.dumps({"plugins": ["./lint/no-lodash.grit"]}),
                          "lint/no-lodash.grit": GRIT_BAN})
        self.assertTrue(got["custom_rules"])
        self.assertTrue(got["banned_api"])

    def test_nested_config_extending_root_inherits_plugins(self):
        got = self.facts({"biome.json": json.dumps({"plugins": ["./lint/no-cast.grit"]}),
                          "lint/no-cast.grit": GRIT_CAST,
                          "packages/core/biome.json": json.dumps({"root": False, "extends": "//"})})
        self.assertTrue(got["custom_rules"])

    def test_missing_grit_file_or_files_excluded_count_nothing(self):
        self.assertFalse(self.facts({"biome.json": json.dumps({"plugins": ["./lint/gone.grit"]})})["custom_rules"])
        got = self.facts({"biome.json": json.dumps({"plugins": ["./lint/no-cast.grit"],
                                                    "files": {"includes": ["**", "!packages/core"]}}),
                          "lint/no-cast.grit": GRIT_CAST})
        self.assertFalse(got["custom_rules"])


def eslint_pkg(version, **scripts):
    return json.dumps({"name": "acme", "private": True, "devDependencies": {"eslint": version}, "scripts": scripts})


class Eslint9LegacyConfigTest(unittest.TestCase):
    def run_checks(self, files):
        return checks({"packages/core/src/a.ts": "x\n", ".eslintrc.json": json.dumps({"root": True}), **files},
                      CORE, "typescript")

    def test_eslint_9_does_not_load_eslintrc(self):
        got = self.run_checks({"package.json": eslint_pkg("^9.26.0")})
        self.assertEqual(got["l2.linter_configured"][0], "fail")
        self.assertIn("ESLint 9", got["l2.linter_configured"][1])

    def test_eslint_8_still_loads_it(self):
        self.assertEqual(self.run_checks({"package.json": eslint_pkg("^8.57.0")})["l2.linter_configured"][0], "pass")

    def test_flat_config_off_keeps_it(self):
        got = self.run_checks({"package.json": eslint_pkg("^9.0.0", lint="ESLINT_USE_FLAT_CONFIG=false eslint .")})
        self.assertEqual(got["l2.linter_configured"][0], "pass")

    def test_package_json_eslintconfig_is_legacy_too(self):
        files = {"package.json": json.dumps({"name": "acme", "devDependencies": {"eslint": "9.1.0"},
                                             "eslintConfig": {"root": True}})}
        got = checks({"packages/core/src/a.ts": "x\n", **files}, CORE, "typescript")
        self.assertEqual(got["l2.linter_configured"][0], "fail")

    def test_flat_config_beside_it_still_counts(self):
        got = self.run_checks({"package.json": eslint_pkg("^9.26.0"), "eslint.config.mjs": "export default [{rules: {eqeqeq: 2}}]\n"})
        self.assertEqual(got["l2.linter_configured"][0], "pass")

    def test_flat_config_named_by_c_counts_where_it_lints(self):
        flat = "export default [{ ignores: ['packages/gen/**'] }, { rules: { eqeqeq: 'error' } }]\n"
        files = {"package.json": eslint_pkg("^9.26.0", lint="eslint -c .config/eslint.config.js packages"),
                 ".config/eslint.config.js": flat, "packages/gen/a.ts": "x\n"}
        self.assertEqual(self.run_checks(files)["l2.linter_configured"][0], "pass")
        gen = {"name": "gen", "stack": "typescript", "paths": ["packages/gen/**"]}
        got = checks({".eslintrc.json": "{}", "packages/core/src/a.ts": "x\n", **files}, gen, "typescript")
        self.assertEqual(got["l2.linter_configured"][0], "fail")

    def test_unknown_version_keeps_it(self):
        self.assertEqual(self.run_checks({"package.json": eslint_pkg("latest")})["l2.linter_configured"][0], "pass")


HATCH = ('[project]\nname = "pkg"\nversion = "1"\n[tool.hatch.envs.types]\nextra-dependencies = ["mypy"]\n'
         '[tool.hatch.envs.types.scripts]\ncheck = "mypy --install-types {args:src/pkg tests}"\n')


class HatchMypyTest(unittest.TestCase):
    def test_hatch_env_script_running_mypy_is_a_type_checker(self):
        got = checks({"pyproject.toml": HATCH, "src/pkg/a.py": "x = 1\n"}, comp("src/**"))
        self.assertEqual(got["l2.typechecker_configured"][0], "pass")
        self.assertIn("mypy", got["l2.typechecker_configured"][1])
        self.assertEqual(got["l2.typechecker_in_ci"][0], "fail")
        self.assertEqual(got["l2.typechecker_strict"][0], "fail")

    def test_strict_flag_in_the_script_is_strict(self):
        files = {"pyproject.toml": HATCH.replace("--install-types", "--strict"), "src/pkg/a.py": "x = 1\n"}
        self.assertEqual(checks(files, comp("src/**"))["l2.typechecker_strict"][0], "pass")

    def test_hatch_toml_and_other_tools(self):
        files = {"pyproject.toml": '[project]\nname = "pkg"\n', "src/pkg/a.py": "x = 1\n",
                 "hatch.toml": '[envs.lint.scripts]\ncheck = ["ruff check .", "mypy src"]\n'}
        self.assertEqual(checks(files, comp("src/**"))["l2.typechecker_configured"][0], "pass")
        files["hatch.toml"] = '[envs.lint.scripts]\ncheck = "ruff check ."\n'
        self.assertEqual(checks(files, comp("src/**"))["l2.typechecker_configured"][0], "fail")


if __name__ == "__main__":
    unittest.main()
