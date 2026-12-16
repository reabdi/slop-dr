"""TypeScript: a tsconfig covers what its files/include/exclude (after extends) and allowJs say,
configured and in CI; ESLint ignores; banned-API rules need a live entry; inline plugin rules; n/ restricted
imports."""
import json
import unittest

from tests.test_runners_tools import checks_of, ci, facts_of, pkg, run

SRC = {"name": "src", "paths": ["src/**"]}
SCRIPTS = {"name": "scripts", "paths": ["scripts/**"]}


def tc(files, component):
    got = checks_of(run(files, [dict(component, stack="typescript")]), component["name"])
    return {k: got[k]["result"] for k in ("l2.typechecker_configured", "l2.typechecker_in_ci", "l2.typechecker_strict")}


class TsconfigCoverTest(unittest.TestCase):
    def files(self, tsconfig, script="tsc --noEmit", **more):
        return {"tsconfig.json": json.dumps(tsconfig), "src/a.ts": "x\n", "scripts/b.ts": "x\n",
                "package.json": pkg(check=script), ".github/workflows/ci.yml": ci("npm run check"), **more}

    def test_exclude_leaves_the_component_out(self):
        files = self.files({"compilerOptions": {"strict": True}, "exclude": ["scripts/"]})
        self.assertEqual(tc(files, SCRIPTS)["l2.typechecker_configured"], "fail")
        self.assertEqual(tc(files, SRC), {"l2.typechecker_configured": "pass", "l2.typechecker_in_ci": "pass",
                                          "l2.typechecker_strict": "pass"})

    def test_exclude_after_extends(self):
        files = self.files({"extends": "./tsconfig.base.json", "compilerOptions": {"strict": True}},
                           **{"tsconfig.base.json": json.dumps({"exclude": ["scripts"]})})
        self.assertEqual(tc(files, SCRIPTS)["l2.typechecker_configured"], "fail")

    def test_a_glob_in_the_first_segment_is_no_directory(self):
        # `rollup.*.js` once read as ".", which reached every file
        files = self.files({"compilerOptions": {"strict": True}, "include": ["src", "rollup.*.js"]})
        self.assertEqual(tc(files, SCRIPTS)["l2.typechecker_configured"], "fail")
        self.assertEqual(tc(files, SRC)["l2.typechecker_in_ci"], "pass")

    def test_js_needs_allow_js_or_check_js(self):
        files = {"tsconfig.json": json.dumps({"compilerOptions": {"strict": True}}), "src/a.js": "x\n",
                 "package.json": pkg(check="tsc"), ".github/workflows/ci.yml": ci("npm run check")}
        self.assertEqual(tc(files, SRC)["l2.typechecker_configured"], "fail")
        # a CI run type-checks JavaScript only with checkJs; allowJs alone parses it
        for flag, in_ci in (("allowJs", "fail"), ("checkJs", "pass")):
            files["tsconfig.json"] = json.dumps({"compilerOptions": {"strict": True, flag: True}})
            self.assertEqual(tc(files, SRC)["l2.typechecker_configured"], "pass", flag)
            self.assertEqual(tc(files, SRC)["l2.typechecker_in_ci"], in_ci, flag)

    def test_ci_tsc_run_of_another_project_does_not_reach(self):
        # the component has its own tsconfig; CI runs the root one, whose include leaves it out
        files = self.files({"compilerOptions": {"strict": True}, "include": ["src"]},
                           **{"scripts/tsconfig.json": json.dumps({"compilerOptions": {"strict": True}})})
        self.assertEqual(tc(files, SCRIPTS), {"l2.typechecker_configured": "pass", "l2.typechecker_in_ci": "fail",
                                              "l2.typechecker_strict": "pass"})

    def test_vue_tsc_reads_the_project_too(self):
        files = self.files({"compilerOptions": {"strict": True}, "include": ["src"]}, script="vue-tsc --noEmit",
                           **{"scripts/tsconfig.json": json.dumps({"compilerOptions": {"strict": True}})})
        self.assertEqual(tc(files, SCRIPTS)["l2.typechecker_in_ci"], "fail")
        self.assertEqual(tc(files, SRC)["l2.typechecker_in_ci"], "pass")

    def test_no_check_type_checks_nothing(self):
        files = self.files({"compilerOptions": {"strict": True}}, script="tsc --noCheck --emitDeclarationOnly")
        self.assertNotEqual(tc(files, SRC)["l2.typechecker_in_ci"], "pass")

    def test_one_checked_root_is_enough(self):
        files = self.files({"compilerOptions": {"strict": True}, "exclude": ["scripts"]})
        both = {"name": "both", "paths": ["src/**", "scripts/**"]}
        self.assertEqual(tc(files, both)["l2.typechecker_configured"], "pass")

    def test_uncovered_with_nested_tsconfig_is_unknown(self):
        files = {"tsconfig.json": json.dumps({"include": ["*.config.ts"]}), "pkgs/a/tsconfig.json": "{}",
                 "pkgs/a/x.ts": "x\n"}
        got = tc(files, {"name": "p", "paths": ["pkgs/**"]})
        self.assertEqual(got["l2.typechecker_configured"], "unknown")

    def test_solution_config_covers_what_its_references_do(self):
        files = {"tsconfig.json": json.dumps({"files": [], "references": [{"path": "./src"}]}),
                 "src/tsconfig.json": json.dumps({"compilerOptions": {"strict": True}}), "src/a.ts": "x\n",
                 "proto/c.js": "x\n"}
        self.assertEqual(facts_of("typescript", files, SRC)["typechecker_miss"], None)
        self.assertIn("proto", facts_of("typescript", files, {"name": "p", "paths": ["proto/**"]})["typechecker_miss"])

    def test_files_list_covers_its_files_only(self):
        files = self.files({"compilerOptions": {"strict": True}, "files": ["src/a.ts"]})
        self.assertEqual(tc(files, SRC)["l2.typechecker_configured"], "pass")
        self.assertEqual(tc(files, SCRIPTS)["l2.typechecker_configured"], "fail")

    def test_config_dir_template(self):
        files = self.files({"extends": "./base/tsconfig.json", "compilerOptions": {"strict": True}},
                           **{"base/tsconfig.json": json.dumps({"include": ["${configDir}/src"]})})
        self.assertEqual(tc(files, SRC)["l2.typechecker_configured"], "pass")
        self.assertEqual(tc(files, SCRIPTS)["l2.typechecker_configured"], "fail")


ESLINT = "export default [\n  {rules: {'no-console': 'error'}},\n  %s\n];\n"


class EslintIgnoresTest(unittest.TestCase):
    def linter(self, config, component=SRC, **more):
        files = {"eslint.config.js": config, "src/a.ts": "x\n", "bench/b.js": "x\n", **more}
        return facts_of("typescript", files, component)["linter"]

    def test_global_ignores_leave_the_component_out(self):
        config = ESLINT % "{ ignores: ['bench/**', // stuff\n '*.config.js'] },"
        self.assertIsNone(self.linter(config, {"name": "b", "paths": ["bench/**"]}))
        self.assertEqual(self.linter(config), "eslint")

    def test_directory_pattern_and_name(self):
        for pattern in ("'**/bench'", "'bench'", "'bench/'"):
            config = ESLINT % f"{{ name: 'ignores', ignores: [{pattern}] }},"
            self.assertIsNone(self.linter(config, {"name": "b", "paths": ["bench/**"]}), pattern)

    def test_block_ignores_are_not_global(self):
        config = ESLINT % "{ files: ['**/*.js'], ignores: ['bench/**'], rules: {} },"
        self.assertEqual(self.linter(config, {"name": "b", "paths": ["bench/**"]}), "eslint")

    def test_negated_pattern_keeps_the_file(self):
        config = ESLINT % "{ ignores: ['bench/**', '!bench/b.js'] },"
        self.assertEqual(self.linter(config, {"name": "b", "paths": ["bench/**"]}), "eslint")

    def test_legacy_ignore_patterns_and_eslintignore(self):
        legacy = json.dumps({"root": True, "ignorePatterns": ["bench/"]})
        self.assertIsNone(facts_of("typescript", {".eslintrc.json": legacy, "bench/b.js": "x\n"},
                                   {"name": "b", "paths": ["bench/**"]})["linter"])
        self.assertIsNone(facts_of("typescript", {".eslintrc.json": "{}", ".eslintignore": "# x\nbench\n",
                                                  "bench/b.js": "x\n"}, {"name": "b", "paths": ["bench/**"]})["linter"])

    def test_ignored_component_has_no_linter_check_pass(self):
        files = {"eslint.config.js": ESLINT % "{ ignores: ['bench/**'] },", "bench/b.js": "x\n",
                 "package.json": pkg(lint="eslint ."), ".github/workflows/ci.yml": ci("npm run lint")}
        got = checks_of(run(files, [{"name": "b", "paths": ["bench/**"], "stack": "typescript"}]), "b")
        self.assertNotEqual(got["l2.linter_configured"]["result"], "pass")
        self.assertNotEqual(got["l2.linter_in_ci"]["result"], "pass")

    def test_ignored_component_gets_no_rules_from_the_config(self):
        config = ESLINT % "{ plugins: { c: { rules: {} } }, rules: {'no-restricted-globals': ['error', 'x']} },\n" \
                          "  { ignores: ['bench/**'] },"
        got = facts_of("typescript", {"eslint.config.js": config, "bench/b.js": "x\n"},
                       {"name": "b", "paths": ["bench/**"]})
        self.assertFalse(got["custom_rules"])
        self.assertFalse(got["banned_api"])


class LiveRulesTest(unittest.TestCase):
    def facts(self, rules):
        return facts_of("typescript", {"eslint.config.js": f"export default [{{rules: {{{rules}}}}}];\n",
                                       "src/a.ts": "x\n"}, SRC)

    def test_commented_out_entries_credit_nothing(self):
        got = self.facts("'no-restricted-syntax': ['error',\n // 'Literal[regex.flags=/u/]',\n /* 'X' */],")
        self.assertFalse(got["banned_api"])
        self.assertFalse(got["custom_rules"])

    def test_off_and_severity_only_credit_nothing(self):
        for value in ("['off', 'WithStatement']", "[0, 'WithStatement']", "'error'", "['error', {paths: []}]"):
            self.assertFalse(self.facts(f"'no-restricted-globals': {value}")["banned_api"], value)

    def test_live_entry_counts(self):
        for rule in ("@typescript-eslint/no-restricted-imports", "no-restricted-properties"):
            self.assertTrue(self.facts(f"'{rule}': ['error', {{name: 'x', message: 'y'}}]")["banned_api"], rule)
        # A restricted-syntax entry counts when its selector names an API; one it cannot read is unknown
        self.assertTrue(self.facts("'no-restricted-syntax': ['error', {selector: \"CallExpression[callee.name='x']\"}]")[
            "banned_api"])
        # eslint-plugin-n's import rule is read as a boundary, not a banned-API list
        self.assertFalse(self.facts("'n/no-restricted-import': ['error', [{name: ['x']}]]")["banned_api"])
        got = self.facts("'no-restricted-syntax': [2, ...banned]")
        self.assertFalse(got["banned_api"])
        self.assertIn("l1.banned_api_list", got["config_unknown"])
        self.assertTrue(self.facts("'no-restricted-syntax': ['error', 'WithStatement']")["custom_rules"])
        self.assertTrue(self.facts("'@acme/no-restricted-imports-regexp': ['error', {patterns: ['^x$']}]")["banned_api"])

    def test_oxlint_json_rule(self):
        files = {".oxlintrc.json": json.dumps({"rules": {"no-restricted-imports": ["error", {"paths": []}]}}),
                 "src/a.ts": "x\n"}
        self.assertFalse(facts_of("typescript", files, SRC)["banned_api"])


class InlineRulesTest(unittest.TestCase):
    def custom(self, config):
        return facts_of("typescript", {"eslint.config.js": config, "src/a.ts": "x\n"}, SRC)["custom_rules"]

    def test_plugin_object_with_rules_in_the_config(self):
        self.assertTrue(self.custom("const r = {create() {}};\nexport default [{plugins: {custom: {rules: {r}}},"
                                    " rules: {'custom/r': 'error'}}];\n"))

    def test_plugin_defined_or_imported_by_name(self):
        self.assertTrue(self.custom("const local = { rules: { a: {} } };\nexport default [{plugins: {local}, rules: {'local/a': 'error'}}];\n"))
        self.assertTrue(self.custom("import mine from './tools/lint/index.js';\n"
                                    "export default [{plugins: {mine: mine}, rules: {'mine/a': 'error'}}];\n"))

    def test_registry_plugin_is_not(self):
        self.assertFalse(self.custom("import react from 'eslint-plugin-react';\n"
                                     "export default [{plugins: {react}, rules: {}}];\n"))

    def test_n_restricted_import_is_a_boundary(self):
        config = ("export default [{files: ['src/cli/**/*.js'], rules: {'n/no-restricted-import': ['error', "
                  "[{name: ['../lib'], message: 'no'}]]}}];\n")
        files = {"eslint.config.js": config, "src/cli/a.js": "x\n", "src/lib/b.js": "x\n"}
        self.assertEqual(facts_of("typescript", files, SRC)["boundaries"], "eslint")


if __name__ == "__main__":
    unittest.main()


class BenchFilesTest(unittest.TestCase):
    def test_bench_files_in_a_tests_folder_are_no_tests(self):
        from slopdr.adapters import test_files
        self.assertFalse(test_files(["b/run.js", "b/tests/kairo.bench.js", "b/parser.bench.ts"]))
        self.assertTrue(test_files(["b/run.js", "b/tests/a.test.js"]))
