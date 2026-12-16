"""Tool configs: cases on invented files."""
import json
import unittest

from tests.test_closed_world import checks, job
from tests.test_runners_tools import facts_of

TS = {"tsconfig.json": '{"compilerOptions": {"strict": true}}', "app/page.tsx": "export default 1\n"}
COMP = [{"name": "root", "stack": "typescript", "paths": ["**"]}]


def next_app(version="15.5.0", cfg="export default {}\n", eslint=True):
    pkg = {"name": "w", "private": True, "scripts": {"build": "next build"}, "dependencies": {"next": version}, "devDependencies": {"eslint": "^8"}}
    return checks({**TS, "package.json": json.dumps(pkg), "next.config.mjs": cfg,
                   **({".eslintrc.json": '{"extends": "next"}'} if eslint else {}),
                   ".github/workflows/ci.yml": job("npm run build")}, comps=COMP)


class NextBuildTest(unittest.TestCase):
    """`next build` type-checks its app, and lints it with next 15 or older and an ESLint config."""

    def test_next_15_lints_and_type_checks(self):
        got = next_app()
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass", got["l2.linter_in_ci"]["detail"])
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass", got["l2.typechecker_in_ci"]["detail"])

    def test_next_16_does_not_lint(self):
        got = next_app("16.0.1")
        self.assertNotEqual(got["l2.linter_in_ci"]["result"], "pass")
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass")

    def test_unpinned_next_does_not_lint(self):
        self.assertNotEqual(next_app("latest")["l2.linter_in_ci"]["result"], "pass")

    def test_ignore_during_builds_does_not_lint(self):
        got = next_app(cfg="export default { eslint: { ignoreDuringBuilds: true } }\n")
        self.assertNotEqual(got["l2.linter_in_ci"]["result"], "pass")

    def test_no_eslint_config_does_not_lint(self):
        self.assertNotEqual(next_app(eslint=False)["l2.linter_in_ci"]["result"], "pass")

    def monorepo(self, root_build, cmds=("cd apps/w && npm run build",)):
        scripts = {"build": root_build} if root_build else {}
        files = {"package.json": json.dumps({"name": "r", "private": True, "workspaces": ["apps/*", "libs/*"],
                                             "scripts": scripts}),
                 "apps/w/package.json": json.dumps({"name": "w", "scripts": {"build": "next build"},
                                                    "dependencies": {"next": "15.1.0"}}),
                 "apps/w/tsconfig.json": '{"compilerOptions": {"strict": true}, "include": ["app"]}',
                 "apps/w/app/page.tsx": "x\n", "apps/w/next.config.mjs": "export default {}\n",
                 "libs/l/tsconfig.json": '{"compilerOptions": {"strict": true}}', "libs/l/a.ts": "x\n",
                 ".github/workflows/ci.yml": job(*cmds)}
        comps = [{"name": "w", "stack": "typescript", "paths": ["apps/w/**"]},
                 {"name": "l", "stack": "typescript", "paths": ["libs/l/**"]}]
        return {n: checks(files, name=n, comps=comps)["l2.typechecker_in_ci"]["result"] for n in ("w", "l")}

    def test_next_build_checks_only_what_its_app_tsconfig_reaches(self):
        got = self.monorepo(None)
        self.assertEqual(got["w"], "pass")
        self.assertNotEqual(got["l"], "pass")


class TurboDependsOnTest(unittest.TestCase):
    """CI's `turbo build`, where build dependsOn typecheck, runs each package's typecheck."""

    def run_(self, depends, dependent=True):
        files = {"package.json": json.dumps({"name": "r", "private": True, "workspaces": ["packages/*", "apps/*"],
                                             "scripts": {"build": "turbo build"}}),
                 "turbo.json": json.dumps({"tasks": {"build": {"dependsOn": depends}, "typecheck": {}}}),
                 "packages/h/package.json": json.dumps({"name": "h", "scripts": {"build": "esbuild src/a.ts",
                                                                                  "typecheck": "tsc --noEmit"}}),
                 "packages/h/tsconfig.json": '{"compilerOptions": {"strict": true}}',
                 "packages/h/src/a.ts": "export const a = 1\n",
                 "apps/w/package.json": json.dumps({"name": "w", "dependencies": {"h": "*"} if dependent else {}}),
                 ".github/workflows/ci.yml": job("npm run build")}
        comps = [{"name": "h", "stack": "typescript", "paths": ["packages/h/**"]},
                 {"name": "w", "stack": "typescript", "paths": ["apps/w/**"]}]
        return checks(files, name="h", comps=comps)["l2.typechecker_in_ci"]["result"]

    def test_same_package_dependency(self):
        self.assertEqual(self.run_(["^build", "typecheck"]), "pass")

    def test_caret_dependency_of_a_depended_package(self):
        self.assertEqual(self.run_(["^typecheck"]), "pass")

    def test_caret_dependency_of_a_leaf_package(self):
        self.assertNotEqual(self.run_(["^typecheck"], dependent=False), "pass")

    def test_no_dependency(self):
        self.assertNotEqual(self.run_(["^build"]), "pass")


class AlwaysStrictTest(unittest.TestCase):
    """`alwaysStrict: false` only changes "use strict" emit."""

    def strict(self, opts):
        return checks({"package.json": '{"name": "x"}', "tsconfig.json": json.dumps({"compilerOptions": opts}),
                       "src/a.ts": "x\n"}, comps=COMP)["l2.typechecker_strict"]["result"]

    def test_always_strict_off_stays_strict(self):
        self.assertEqual(self.strict({"strict": True, "alwaysStrict": False}), "pass")

    def test_no_implicit_any_off_is_not(self):
        self.assertEqual(self.strict({"strict": True, "noImplicitAny": False}), "fail")


FLAT = """import local from "./eslint-rules/plugin.mjs";
export default [
  { rules: { "no-restricted-imports": "off" } },
  { files: ["./packages/fe/**"], plugins: { local }, rules: { "local/x": "error" } },
  { files: ["./packages/sdk/**"], rules: { "no-restricted-imports": ["error", { patterns: [
      { group: ["*fe*", "**/shared*"], message: "no internal packages" }] }] } },
  { files: ["./packages/be/**"], rules: { "no-restricted-imports": ["error", { paths: ["node-fetch"] }],
      "import/no-restricted-paths": ["error", { zones: [{ target: "./packages/be/a", from: "./packages/be/b" }] }] } },
];
"""


class EslintScopeTest(unittest.TestCase):
    """An in-repo plugin and no-restricted-paths count where their block's `files` reach; a ban
    of the repo's own packages only is a boundary, not a banned-API list."""

    def facts(self, name):
        files = {"eslint.config.mjs": FLAT, "eslint-rules/plugin.mjs": "export default { rules: {} }\n",
                 "package.json": '{"name": "r", "workspaces": ["packages/*"]}', "tools/t.js": "x\n"}
        for p in ("fe", "sdk", "be", "shared"):
            files[f"packages/{p}/package.json"] = json.dumps({"name": p})
            files[f"packages/{p}/src/a.ts"] = "x\n"
        comp = {"name": name, "paths": ["tools/**"] if name == "root" else [f"packages/{name}/**"]}
        return facts_of("typescript", files, comp)

    def test_local_plugin_only_where_its_block_reaches(self):
        self.assertTrue(self.facts("fe")["custom_rules"])
        self.assertFalse(self.facts("sdk")["custom_rules"])

    def test_package_only_ban_is_a_boundary_not_a_banned_api(self):
        got = self.facts("sdk")
        self.assertEqual(got["boundaries"], "eslint")
        self.assertFalse(got["banned_api"])

    def test_third_party_ban_is_a_banned_api(self):
        self.assertTrue(self.facts("be")["banned_api"])

    def test_restricted_paths_only_where_its_block_reaches(self):
        self.assertEqual(self.facts("be")["boundaries"], "eslint")
        self.assertFalse(self.facts("root")["boundaries"])

    def banned(self, options):
        files = {"eslint.config.mjs": "export default [{ files: ['./packages/fe/**'], rules: { 'no-restricted-imports': "
                                      f"['error', {options}] }} }}];\n",
                 "packages/fe/package.json": '{"name": "fe"}', "packages/fe/a.ts": "x\n",
                 "packages/ui/package.json": '{"name": "@acme/ui"}', "packages/ui/a.ts": "x\n"}
        return facts_of("typescript", files, {"name": "fe", "paths": ["packages/fe/**"]})["banned_api"]

    def test_entry_point_or_subpath_ban_of_a_package_is_a_banned_api(self):
        self.assertTrue(self.banned("{ paths: [{ name: '@acme/ui' }] }"))  # import a subpath instead
        self.assertTrue(self.banned("{ patterns: [{ group: ['@acme/*/src'] }] }"))  # import the entry instead
        self.assertFalse(self.banned("{ patterns: [{ group: ['@acme/ui', '@acme/ui/*'] }] }"))

    def test_template_literal_files_reach_everything(self):
        files = {"eslint.config.mjs": "import local from './eslint-rules/x.mjs';\nconst ext = ['ts'];\n"
                                      "export default [{ files: [`**/*.{${ext.join(',')}}`], plugins: { local },"
                                      " rules: { 'local/x': 'error' } }];\n",
                 "src/a.ts": "x\n"}
        self.assertTrue(facts_of("typescript", files, {"name": "root", "paths": ["src/**"]})["custom_rules"])


OXLINT = json.dumps({
    "rules": {"no-restricted-imports": ["error", {"paths": [{"name": "@acme/db"}, {"name": "drizzle-orm"}]}]},
    "overrides": [{"files": ["packages/db/**", "scripts/**"], "rules": {"no-restricted-imports": "off"}}]})


class OxlintOverridesTest(unittest.TestCase):
    """An override switching a rule off removes its credit there; an unscoped ban of a workspace
    package with an allowlist override is an import boundary."""

    def facts(self, name):
        files = {".oxlintrc.json": OXLINT, "package.json": '{"name": "r", "workspaces": ["packages/*"]}',
                 "scripts/s.ts": "x\n"}
        for p in ("db", "web"):
            files[f"packages/{p}/package.json"] = json.dumps({"name": f"@acme/{p}"})
            files[f"packages/{p}/src/a.ts"] = "x\n"
        return facts_of("typescript", files, {"name": name, "paths": [
            "scripts/**" if name == "scripts" else f"packages/{name}/**"]})

    def test_rule_off_in_override_removes_the_credit(self):
        for name in ("db", "scripts"):
            got = self.facts(name)
            self.assertFalse(got["banned_api"], name)
            self.assertFalse(got["boundaries"], name)

    def test_elsewhere_ban_and_boundary_count(self):
        got = self.facts("web")
        self.assertTrue(got["banned_api"])  # drizzle-orm is no repo package
        self.assertEqual(got["boundaries"], "oxlint")


class PhpstanTest(unittest.TestCase):
    """phpstan.neon(.dist) plus a CI phpstan run is a linter and a type checker."""

    def test_phpstan_config_and_ci_run(self):
        got = checks({"sdk/phpstan.neon.dist": "parameters:\n    level: 6\n", "sdk/src/A.php": "<?php\n",
                      ".github/workflows/ci.yml": job("cd sdk && vendor/bin/phpstan analyse")},
                     name="php", comps=[{"name": "php", "stack": "generic", "paths": ["sdk/**"]}])
        for cid in ("l2.linter_configured", "l2.linter_in_ci", "l2.typechecker_configured", "l2.typechecker_in_ci"):
            self.assertEqual(got[cid]["result"], "pass", (cid, got[cid]["detail"]))
        self.assertEqual(got["l2.typechecker_strict"]["result"], "fail")


class JavaScriptOnlyTest(unittest.TestCase):
    """A component with no .ts file and no tsconfig is not told to add TypeScript."""

    def test_detail(self):
        got = checks({"package.json": '{"name": "x"}', "src/a.js": "x\n"}, comps=COMP)["l2.typechecker_configured"]
        self.assertEqual(got["result"], "fail")
        self.assertIn("JavaScript-only", got["detail"])


if __name__ == "__main__":
    unittest.main()
