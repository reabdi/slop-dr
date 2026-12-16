"""CI reading (invented repos only)."""
import json
import unittest

from tests.test_runners_tools import checks_of, ci, run

PNPM = "packages:\n  - packages/*\n  - docs/site\n"


class PnpmWorkspaceUnionTest(unittest.TestCase):
    """package.json `workspaces` does not shadow pnpm-workspace.yaml; both declare members."""

    def test_pnpm_only_member_is_reached(self):
        files = {"package.json": json.dumps({"name": "root", "workspaces": ["packages/*"],
                                             "scripts": {"typecheck": "pnpm --recursive run typecheck"}}),
                 "pnpm-workspace.yaml": PNPM,
                 "packages/a/package.json": json.dumps({"name": "a", "scripts": {"test": "node --test"}}),
                 "packages/a/a.test.js": "x\n",
                 "docs/site/package.json": json.dumps({"name": "site", "scripts": {"typecheck": "tsc --noEmit"}}),
                 "docs/site/tsconfig.json": json.dumps({"compilerOptions": {"strict": True}}),
                 "docs/site/site.ts": "export const x = 1;\n",
                 ".github/workflows/ci.yml": ci("pnpm typecheck")}
        got = checks_of(run(files, [{"name": "site", "stack": "typescript", "paths": ["docs/site/**"]}]), "site")
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass", got["l2.typechecker_in_ci"])


class ShellGlobstarTest(unittest.TestCase):
    """An unquoted `**` in a package script runs under sh with no globstar, so it is one `*`."""

    def lint(self, script, tree=("src/a.ts", "src/b.ts", "src/menu/m.ts")):
        files = {"package.json": json.dumps({"name": "api", "devDependencies": {"eslint": "9.0.0"},
                                             "scripts": {"lint": script}}),
                 "eslint.config.js": "export default [{rules: {eqeqeq: 2}}];\n", **{f: "export const x = 1;\n" for f in tree},
                 ".github/workflows/ci.yml": ci("pnpm lint")}
        return checks_of(run(files, [{"name": "api", "stack": "typescript", "paths": ["**"]}]), "api")["l2.linter_in_ci"]

    def test_unquoted_globstar_reaches_one_level(self):
        got = self.lint("eslint src/**/*.ts")
        self.assertEqual(got["result"], "fail", got)
        self.assertIn("src/*/*.ts", got["detail"])

    def test_quoted_glob_is_the_tools_own(self):
        self.assertEqual(self.lint('eslint "src/**/*.ts"')["result"], "pass")
        self.assertEqual(self.lint("eslint 'src/**/*.ts'")["result"], "pass")

    def test_no_shell_match_passes_the_word_through(self):
        # sh leaves a pattern that matches nothing as written: eslint then expands `**` itself
        self.assertEqual(self.lint("eslint src/**/*.ts", tree=("src/a.ts", "src/b.ts"))["result"], "pass")

    def test_every_file_one_level_down_is_reached(self):
        self.assertEqual(self.lint("eslint src/**/*.ts", tree=("src/menu/a.ts", "src/menu/b.ts"))["result"], "pass")

    def test_directory_match_is_linted_whole(self):
        self.assertEqual(self.lint("eslint src/**", tree=("src/menu/deep/a.ts", "src/b.ts"))["result"], "pass")


class TscPartialScopeTest(unittest.TestCase):
    """A CI tsc project that leaves out most of a component (its test/ and scripts/) is
    partial scope, never a pass: one that checks only a declaration shim is a fail."""

    def tc(self, include, extra_ci=()):
        files = {"package.json": json.dumps({"name": "root", "devDependencies": {"typescript": "5.0.0"}}),
                 "tsconfig.json": json.dumps({"compilerOptions": {"strict": True}, "include": include}),
                 "test/tsconfig.json": json.dumps({"compilerOptions": {"strict": True}}),
                 "shims.d.ts": "declare const x: number;\n",
                 **{f"test/t{i}.test.ts": "export {};\n" for i in range(3)}, "scripts/build.mts": "export {};\n",
                 ".github/workflows/ci.yml": ci("npx tsc -b ./", *extra_ci)}
        return checks_of(run(files, [{"name": "root", "stack": "typescript", "paths": ["**"]}]),
                         "root")["l2.typechecker_in_ci"]

    def test_project_leaving_out_tests_and_scripts_fails(self):
        got = self.tc(["src", "./shims.d.ts"])
        self.assertEqual(got["result"], "fail", got)
        self.assertIn("check none of this component's 4 TypeScript files", got["detail"])
        self.assertIn("test/", got["detail"])

    def test_a_second_run_over_the_tests_adds_up(self):
        self.assertEqual(self.tc(["src", "./shims.d.ts"], ("npx tsc -p test",))["result"], "pass")

    def test_some_code_checked_is_a_pass(self):
        # under half is a pass here (tests a test runner type-checks are often left out of the project)
        self.assertEqual(self.tc(["scripts"])["result"], "pass")

    def test_whole_project_passes(self):
        self.assertEqual(self.tc(["**/*"])["result"], "pass")


class PublishStepLastTest(unittest.TestCase):
    """The reason text never leads with a publish or release step."""

    def test_opaque_reason(self):
        from slopdr.adapters import opaque_reason
        got = opaque_reason([("release.yml", "nx-release-publish --ci", 0), ("pr.yml", "./run-ci-checks", 0)], "linter")
        self.assertLess(got.index("pr.yml"), got.index("release.yml"), got)

    def test_unfollowed_nx_target(self):
        files = {"package.json": json.dumps({"name": "root", "devDependencies": {"typescript": "5.0.0"}}),
                 "nx.json": "{}\n", "tsconfig.json": json.dumps({"compilerOptions": {"strict": True}}),
                 "src/a.ts": "export const a = 1;\n",
                 ".github/workflows/a-release.yml": ci("pnpm nx run-many -t nx-release-publish -- --tag=latest"),
                 ".github/workflows/pr.yml": ci("pnpm nx affected -t typecheck")}
        got = checks_of(run(files, [{"name": "root", "stack": "typescript", "paths": ["**"]}]),
                        "root")["l2.typechecker_in_ci"]
        self.assertEqual(got["result"], "unknown", got)
        self.assertNotRegex(got["detail"].split(";")[0], "publish|release", got["detail"])


if __name__ == "__main__":
    unittest.main()
