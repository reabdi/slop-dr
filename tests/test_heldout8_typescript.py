"""xo is a linter; a tsconfig `extends` package the audit cannot read leaves strict
unknown, not off."""
import json
import unittest

from tests.test_heldout4_typescript import tc
from tests.test_runners_tools import checks_of, ci, facts_of, pkg, run

ALL = {"name": "a", "paths": ["**"]}


def lint(files):
    got = checks_of(run(files, [dict(ALL, stack="typescript")]), "a")
    return {k: got[k]["result"] for k in ("l2.linter_configured", "l2.linter_in_ci")}


class XoTest(unittest.TestCase):
    def test_xo_configs_are_a_linter(self):
        for name in ("xo.config.js", "xo.config.cjs", "xo.config.mjs", "xo.config.ts", ".xo-config",
                     ".xo-config.json", ".xo-config.js", ".xo-config.cjs"):
            got = facts_of("typescript", {name: "{}\n", "package.json": "{}", "src/a.ts": "x\n"}, ALL)
            self.assertEqual(got["linter"], "xo", name)

    def test_the_package_json_xo_key_is_a_linter_config(self):
        files = {"package.json": json.dumps({"name": "x", "xo": {"rules": {"no-console": "off"}}}), "src/a.ts": "x\n"}
        self.assertEqual(facts_of("typescript", files, ALL)["linter"], "xo")
        files["package.json"] = json.dumps({"name": "x", "xoo": {}, "description": "xo"})
        self.assertIsNone(facts_of("typescript", files, ALL)["linter"])

    def test_xo_through_a_package_script_runs_in_ci(self):
        # got's shape: CI runs `npm run test`, whose script runs xo, then tsc, then node --test
        files = {"package.json": json.dumps({"name": "x", "xo": {"rules": {}},
                                             "scripts": {"test": "xo && tsc --noEmit && node --test 'test/*.ts'"}}),
                 "src/a.ts": "x\n", ".github/workflows/ci.yml": ci("npm install", "npm run test")}
        self.assertEqual(lint(files), {"l2.linter_configured": "pass", "l2.linter_in_ci": "pass"})

    def test_xo_run_directly_in_ci(self):
        files = {"xo.config.js": "export default [{rules: {eqeqeq: 2}}]\n", "package.json": "{}", "src/a.ts": "x\n",
                 ".github/workflows/ci.yml": ci("npx xo")}
        self.assertEqual(lint(files), {"l2.linter_configured": "pass", "l2.linter_in_ci": "pass"})

    def test_no_ci_run_of_xo_fails_in_ci(self):
        files = {"xo.config.js": "export default [{rules: {eqeqeq: 2}}]\n", "package.json": pkg(test="vitest run"), "src/a.ts": "x\n",
                 ".github/workflows/ci.yml": ci("npm test")}
        self.assertEqual(lint(files), {"l2.linter_configured": "pass", "l2.linter_in_ci": "fail"})


class UnreadExtendsTest(unittest.TestCase):
    def files(self, tsconfig, deps=None):
        data = {"name": "x", "scripts": {"check": "tsc --noEmit"}, "devDependencies": deps or {}}
        return {"tsconfig.json": json.dumps(tsconfig), "src/a.ts": "x\n", "package.json": json.dumps(data),
                ".github/workflows/ci.yml": ci("npm run check")}

    def test_a_package_base_outside_the_repo_leaves_strict_unknown(self):
        files = self.files({"extends": "@sindresorhus/tsconfig", "include": ["src"]})
        self.assertEqual(tc(files, ALL)["l2.typechecker_strict"], "unknown")
        got = checks_of(run(files, [dict(ALL, stack="typescript")]), "a")["l2.typechecker_strict"]
        self.assertIn("@sindresorhus/tsconfig", got["detail"])

    def test_typescript_6_default_with_an_unread_base_is_unknown(self):
        files = self.files({"extends": ["./base.json", "some-shared-config/tsconfig.json"]}, {"typescript": "^6.0.0"})
        files["base.json"] = json.dumps({"compilerOptions": {"target": "es2022"}})
        self.assertEqual(tc(files, ALL)["l2.typechecker_strict"], "unknown")

    def test_the_components_own_strict_decides(self):
        files = self.files({"extends": "@sindresorhus/tsconfig", "compilerOptions": {"strict": True}})
        self.assertEqual(tc(files, ALL)["l2.typechecker_strict"], "pass")
        files = self.files({"extends": "@sindresorhus/tsconfig", "compilerOptions": {"strict": False}})
        self.assertEqual(tc(files, ALL)["l2.typechecker_strict"], "fail")

    def test_a_read_base_that_sets_strict_decides(self):
        files = self.files({"extends": ["@sindresorhus/tsconfig", "./base.json"]})
        files["base.json"] = json.dumps({"compilerOptions": {"strict": False}})
        self.assertEqual(tc(files, ALL)["l2.typechecker_strict"], "fail")

    def test_an_in_repo_package_base_is_still_read(self):
        files = self.files({"extends": "@me/tsconfig"})
        files["tsconfig-pkg/package.json"] = json.dumps({"name": "@me/tsconfig"})
        files["tsconfig-pkg/tsconfig.json"] = json.dumps({"compilerOptions": {"target": "es2022"}})
        self.assertEqual(tc(files, ALL)["l2.typechecker_strict"], "fail")

    def test_no_extends_still_fails(self):
        self.assertEqual(tc(self.files({"include": ["src"]}), ALL)["l2.typechecker_strict"], "fail")


if __name__ == "__main__":
    unittest.main()
