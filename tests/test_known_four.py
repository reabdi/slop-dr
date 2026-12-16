"""The four known misses after the large-repo fixes, plus ty's strict mode: test suites behind task runners,
components made only of symlinks, local ESLint plugins, mypy strict relaxed in its own section."""
import json
import os
import unittest

from tests.test_runners_tools import checks_of, ci, facts_of, pkg, run

TS = {"name": "packages", "stack": "typescript", "paths": ["packages/**"], "kind": "unclassified"}
NX = {"package.json": pkg(**{"test:pr": "nx affected --targets=test:eslint,test:lib"}),
      "packages/a/package.json": pkg(name="a", **{"test:lib": "vitest", "test:eslint": "eslint ./src"}),
      "packages/a/src/a.ts": "x\n", "packages/a/src/a.test.ts": "x\n", "packages/a/tsconfig.json": "{}\n"}
JS = {"name": "js", "stack": "typescript", "paths": ["**"]}
ROOT = {"name": "root", "paths": ["**"]}


class TestsBehindTaskRunnersTest(unittest.TestCase):
    def test_nx_target_running_vitest_is_a_test_gate(self):
        got = checks_of(run({**NX, ".github/workflows/pr.yml": ci("pnpm run test:pr")}, [TS]), "packages")
        self.assertEqual(got["l3.verify_in_ci"]["result"], "pass")
        self.assertIn("pr.yml", got["l3.verify_in_ci"]["detail"])

    def test_nested_script_running_jest_is_a_test_gate(self):
        files = {"package.json": pkg(ci="npm run unit", unit="jest"), "src/a.ts": "x\n", "src/a.test.ts": "x\n",
                 ".github/workflows/ci.yml": ci("npm run ci")}
        got = checks_of(run(files, [{"name": "a", "stack": "typescript", "paths": ["**"], "kind": "unclassified"}]), "a")
        self.assertEqual(got["l3.verify_in_ci"]["result"], "pass")

    def test_target_with_no_test_runner_is_no_gate(self):
        files = {**NX, "package.json": pkg(**{"test:pr": "nx affected --targets=test:eslint"}),
                 ".github/workflows/pr.yml": ci("pnpm run test:pr")}
        self.assertEqual(checks_of(run(files, [TS]), "packages")["l3.verify_in_ci"]["result"], "fail")

    def test_script_ci_never_runs_is_no_gate(self):
        files = {**NX, ".github/workflows/pr.yml": ci("pnpm run other")}
        self.assertEqual(checks_of(run(files, [TS]), "packages")["l3.verify_in_ci"]["result"], "fail")

    def test_ci_scripts_fact_names_workflow_body_and_cwd(self):
        got = facts_of("typescript", {**NX, ".github/workflows/pr.yml": ci("pnpm run test:pr")}, TS)
        self.assertIn(("pr.yml", "vitest", "packages/a"), got["ci_scripts"])


class SymlinkOnlyComponentTest(unittest.TestCase):
    def files(self):
        return {"pyproject.toml": "[tool.ruff]\n[tool.mypy]\nstrict = true\n", "pkg/a.py": "x = 1\n",
                "libs/skinny/pyproject.toml": "[project]\nname = 'skinny'\n", "libs/skinny/setup.py": "setup()\n",
                "libs/skinny/README.md": "x\n"}

    def components(self):
        return [{"name": "root", "stack": "python", "paths": ["pyproject.toml", "pkg/**"]},
                {"name": "skinny", "stack": "python", "paths": ["libs/skinny/**"]}]

    def audit_with_link(self, link=True):
        from slopdr import audit
        from tests.helpers import commit_all, make_repo
        cfg = {"version": 1, "components": [dict(c, kind="library") for c in self.components()]}
        repo = make_repo({".slop-dr/config.json": json.dumps(cfg), **self.files()})
        if link:
            os.symlink("../../pkg", repo / "libs/skinny/pkg")
            os.symlink("../../pyproject.toml", repo / "libs/skinny/LICENSE.txt")
            commit_all(repo, "links")
        return audit.run_audit(repo)

    def test_symlink_only_component_gets_na_code_checks(self):
        got = checks_of(self.audit_with_link(), "skinny")
        for cid in ("l2.typechecker_strict", "l2.linter_configured", "l2.typechecker_configured"):
            self.assertEqual(got[cid]["result"], "na", cid)
            self.assertIn("holds no files of its own (only symlinks)", got[cid]["detail"])

    def test_component_with_own_code_is_unaffected(self):
        got = checks_of(self.audit_with_link(), "root")
        self.assertEqual(got["l2.typechecker_strict"]["result"], "pass")

    def test_without_symlinks_nothing_changes(self):
        got = checks_of(self.audit_with_link(link=False), "skinny")
        self.assertEqual(got["l2.typechecker_configured"]["result"], "pass")


class LocalEslintPluginTest(unittest.TestCase):
    def rules(self, files):
        return facts_of("typescript", {"src/a.ts": "x\n", **files}, JS)["custom_rules"]

    def test_relative_plugin_import(self):
        self.assertTrue(self.rules({"eslint.config.js": "import local from './eslint-rules/index.js'\n"
                                                        "export default [{plugins: {local}, rules: {'local/x': 'error'}}]\n"}))

    def test_relative_plugin_require(self):
        self.assertTrue(self.rules({".eslintrc.js": "module.exports = {plugins: {x: require('./tools/eslint-plugin')}}\n"}))

    def test_workspace_plugin_package(self):
        files = {".eslintrc.js": "module.exports = {extends: ['plugin:@acme/recommended']}\n",
                 "package.json": json.dumps({"name": "js", "devDependencies": {"@acme/eslint-plugin": "workspace:*"}})}
        self.assertTrue(self.rules(files))

    def test_eslint_plugin_local(self):
        files = {".eslintrc.json": '{"plugins": ["local"]}\n',
                 "package.json": json.dumps({"devDependencies": {"eslint-plugin-local": "^6.0.0"}})}
        self.assertTrue(self.rules(files))

    def test_shared_config_import_is_not_rules(self):
        self.assertFalse(self.rules({"eslint.config.js": "import root from '../../eslint.config.js'\n"
                                                         "import base from './config/base.js'\nexport default [...root]\n"}))

    def test_registry_plugin_is_not_rules(self):
        files = {".eslintrc.js": "module.exports = {extends: ['plugin:react/recommended']}\n",
                 "package.json": json.dumps({"devDependencies": {"eslint-plugin-react": "^7.0.0"}})}
        self.assertFalse(self.rules(files))

    def test_unused_workspace_plugin_is_not_rules(self):
        files = {".eslintrc.js": "module.exports = {extends: ['eslint:recommended']}\n",
                 "package.json": json.dumps({"devDependencies": {"@acme/eslint-plugin": "workspace:*"}})}
        self.assertFalse(self.rules(files))


class MypyTopLevelRelaxTest(unittest.TestCase):
    def facts(self, files):
        return facts_of("python", {"a.py": "x = 1\n", **files}, ROOT)

    def test_pyproject_flag_off_in_same_section(self):
        got = self.facts({"pyproject.toml": "[tool.mypy]\nstrict = true\ndisallow_any_generics = false\n"
                                            "warn_return_any = false\n"})
        self.assertFalse(got["strict"])
        self.assertIn("disallow_any_generics", got["strict_detail"])
        self.assertIn("warn_return_any", got["strict_detail"])

    def test_mypy_ini_flag_off(self):
        got = self.facts({"mypy.ini": "[mypy]\nstrict = True\ncheck_untyped_defs = False\n"})
        self.assertFalse(got["strict"])
        self.assertIn("check_untyped_defs", got["strict_detail"])

    def test_setup_cfg_implicit_reexport_on(self):
        got = self.facts({"setup.cfg": "[mypy]\nstrict = true\nimplicit_reexport = true\n"})
        self.assertFalse(got["strict"])
        self.assertIn("implicit_reexport", got["strict_detail"])

    def test_flags_left_on_or_unrelated_keep_strict(self):
        got = self.facts({"pyproject.toml": "[tool.mypy]\nstrict = true\ndisallow_any_generics = true\n"
                                            "ignore_missing_imports = true\nwarn_unreachable = false\n"})
        self.assertTrue(got["strict"])

    def test_fails_the_check_with_the_detail(self):
        files = {"a.py": "x = 1\n", "pyproject.toml": "[tool.mypy]\nstrict = true\nwarn_return_any = false\n"}
        got = checks_of(run(files, [{"name": "a", "stack": "python", "paths": ["**"]}]), "a")
        self.assertEqual(got["l2.typechecker_strict"]["result"], "fail")
        self.assertIn("warn_return_any", got["l2.typechecker_strict"]["detail"])


class TyStrictTest(unittest.TestCase):
    def test_ty_strict_is_not_applicable(self):
        files = {"a.py": "x = 1\n", "pyproject.toml": "[tool.ty]\n"}
        got = checks_of(run(files, [{"name": "a", "stack": "python", "paths": ["**"]}]), "a")
        self.assertEqual(got["l2.typechecker_configured"]["result"], "pass")
        self.assertEqual(got["l2.typechecker_strict"]["result"], "na")
        self.assertIn("ty has no strict mode", got["l2.typechecker_strict"]["detail"])


if __name__ == "__main__":
    unittest.main()
