"""Static false passes: cases on invented files."""
import json
import unittest

from tests.test_closed_world import job
from tests.test_runners_tools import checks_of, run


def pkg(name="x", **scripts):
    return json.dumps({"name": name, "scripts": scripts})


def comp(name, path=None):
    return {"name": name, "stack": "typescript", "paths": [f"{path or 'packages/' + name}/**"]}


class BiomeLinterOffTest(unittest.TestCase):
    """Biome with `linter.enabled: false`, reached through `extends`, only formats."""

    def repo(self, root_biome, own_biome='{"extends": ["../../biome.jsonc"]}'):
        return {"package.json": json.dumps({"name": "r", "workspaces": ["packages/*"],
                                            "scripts": {"format:check": "npm run format:check --workspaces"}}),
                "biome.jsonc": json.dumps(root_biome),
                "packages/a/package.json": pkg("a", **{"format:check": "biome ci ."}),
                "packages/a/biome.jsonc": own_biome, "packages/a/src/a.ts": "export const a = 1\n",
                ".github/workflows/ci.yml": job("npm ci", "npm run format:check")}

    def test_linter_disabled_through_extends_is_no_linter(self):
        got = checks_of(run(self.repo({"linter": {"enabled": False}}), [comp("a")]), "a")
        self.assertEqual(got["l2.linter_configured"]["result"], "fail")
        self.assertNotEqual(got["l2.linter_in_ci"]["result"], "pass")

    def test_linter_enabled_still_counts(self):
        got = checks_of(run(self.repo({"formatter": {"enabled": True}}), [comp("a")]), "a")
        self.assertEqual(got["l2.linter_configured"]["result"], "pass")
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass")

    def test_own_config_turns_it_back_on(self):
        own = '{"extends": ["../../biome.jsonc"], "linter": {"enabled": true}}'
        got = checks_of(run(self.repo({"linter": {"enabled": False}}, own), [comp("a")]), "a")
        self.assertEqual(got["l2.linter_configured"]["result"], "pass")

    def test_override_turning_it_on_keeps_it(self):
        root = {"linter": {"enabled": False}, "overrides": [{"include": ["**/*.ts"], "linter": {"enabled": True}}]}
        got = checks_of(run(self.repo(root), [comp("a")]), "a")
        self.assertEqual(got["l2.linter_configured"]["result"], "pass")


def two_packages(script, step="bash scripts/check.sh"):
    files = {"scripts/check.sh": "#!/usr/bin/env bash\nset -euo pipefail\n" + script,
             ".github/workflows/ci.yml": job("npm ci", step)}
    for d in ("server", "web"):
        files[f"{d}/package.json"] = json.dumps({"name": d, "scripts": {"lint": "eslint .", "test": "jest"},
                                                 "devDependencies": {"eslint": "^9", "jest": "^29"}})
        files[f"{d}/eslint.config.mjs"] = "export default [{ rules: { 'no-var': 'error' } }];\n"
        files[f"{d}/tsconfig.json"] = '{"compilerOptions": {"strict": true}, "include": ["src"]}'
        files[f"{d}/src/a.ts"] = "export const a = 1\n"
        files[f"{d}/src/a.test.ts"] = "import { a } from './a'\ntest('a', () => { expect(a + 1).toBe(2) })\n"
    return files


RUNS = "npm run lint\nnpx tsc --noEmit -p tsconfig.json\nnpm run test\n"
IN_CI = ("l2.linter_in_ci", "l2.typechecker_in_ci", "l3.verify_in_ci")


class VariableCdTest(unittest.TestCase):
    """`cd "$VAR"` goes where the script set VAR; unresolved, what follows is credited to no
    component by path and the in-CI checks are unknown."""

    def results(self, script, **kw):
        got = run(two_packages(script, **kw), [comp("server", "server"), comp("web", "web")])
        return {n: {cid: checks_of(got, n)[cid]["result"] for cid in IN_CI} for n in ("server", "web")}

    def test_variable_set_from_the_repo_top(self):
        got = self.results('ROOT=$(git rev-parse --show-toplevel)\nSERVER_DIR="$ROOT/server"\ncd "$SERVER_DIR"\n' + RUNS)
        self.assertEqual(set(got["server"].values()), {"pass"})
        self.assertNotIn("pass", got["web"].values())

    def test_literal_variable_and_pushd(self):
        got = self.results('DIR=web\npushd "$DIR"\n' + RUNS + "popd\n")
        self.assertEqual(set(got["web"].values()), {"pass"})
        self.assertNotIn("pass", got["server"].values())

    def test_unresolved_variable_is_unknown_for_every_component(self):
        got = self.results('cd "$TARGET_DIR"\n' + RUNS)
        for name in ("server", "web"):
            self.assertEqual(set(got[name].values()), {"unknown"}, name)

    def test_variable_set_twice_is_unresolved(self):
        got = self.results('if [ -n "${X:-}" ]; then DIR=server; else DIR=web; fi\ncd $DIR\n' + RUNS)
        for name in ("server", "web"):
            self.assertEqual(set(got[name].values()), {"unknown"}, name)

    def test_run_block(self):
        got = self.results("", step="|\n          APP=server\n          cd \"$APP\"\n          npm run lint\n"
                                    "          npx tsc --noEmit -p tsconfig.json\n          npm run test")
        self.assertEqual(set(got["server"].values()), {"pass"})
        self.assertNotIn("pass", got["web"].values())

    def test_tracked(self):
        from slopdr.adapters import split_commands, tracked
        text = 'HERE=$(cd "$(dirname "$0")" && pwd)\ncd "$HERE/.."\nls\ncd "$NOPE"\nls\ncd sub\nls\n'
        self.assertEqual([d for c, d in tracked(split_commands(text, pipes=False), ".", "tools/ci") if c == "ls"],
                         ["tools", "$", "$"])
        runs = tracked(["cd $APP", "ls", "cd $GITHUB_WORKSPACE", "ls"], None, env={"APP": "apps/web"})
        self.assertEqual(runs, [("ls", "apps/web"), ("ls", None)])


def workspace(names, config, ci_steps, root_scripts=None, extra=None):
    """A workspace of JavaScript packages, each with a real jest test, under one root flat ESLint config."""
    files = {"package.json": json.dumps({"name": "r", "private": True, "workspaces": ["packages/*"],
                                         "scripts": {"lint": "eslint .", **(root_scripts or {})},
                                         "devDependencies": {"eslint": "^9", "jest": "^29"}}),
             "eslint.config.js": config, ".github/workflows/ci.yml": job("npm ci", *ci_steps), **(extra or {})}
    for n in names:
        files[f"packages/{n}/package.json"] = pkg(f"@acme/{n}", test="jest")
        files[f"packages/{n}/src/index.js"] = "exports.a = 1\n"
        files[f"packages/{n}/src/index.test.js"] = ("const { a } = require('./index')\n"
                                                    "test('a', () => { expect(a + 1).toBe(2) })\n")
    return files


LISTED = """const { defineConfig } = require('eslint/config');
const lintFiles = ['./eslint.config.js', 'packages/a/**/*.{js,ts}'];
module.exports = defineConfig([
  { ignores: ['**/dist/**'] },
  { files: lintFiles, rules: { 'no-var': 'error' } },
  { files: ['packages/a/src/**/*.js'], rules: { 'no-undef': 'error' } },
]);
"""


class FlatFilesTest(unittest.TestCase):
    """A flat ESLint config whose rule blocks all carry `files` lints only what they match."""

    def linter(self, config):
        got = run(workspace(["a", "b"], config, ["npm run lint"]), [comp("a"), comp("b")])
        return {n: (checks_of(got, n)["l2.linter_configured"]["result"], checks_of(got, n)["l2.linter_in_ci"]["result"])
                for n in ("a", "b")}

    def test_package_no_files_list_names_is_not_linted(self):
        got = self.linter(LISTED)
        self.assertEqual(got["a"], ("pass", "pass"))
        self.assertEqual(got["b"][0], "fail")
        self.assertNotEqual(got["b"][1], "pass")

    def test_a_block_with_no_files_covers_everything(self):
        got = self.linter(LISTED.replace("{ ignores: ['**/dist/**'] },", "{ rules: { eqeqeq: 'error' } },"))
        self.assertEqual(got["b"], ("pass", "pass"))

    def test_a_spread_or_shared_config_is_not_decided(self):
        for element in ("...shared,", "js.configs.recommended,", "files.length ? { files, rules: {} } : {},"):
            got = self.linter(LISTED.replace("{ ignores: ['**/dist/**'] },", element))
            self.assertEqual(got["b"], ("pass", "pass"), element)

    def test_files_the_audit_cannot_resolve_are_not_decided(self):
        got = self.linter(LISTED.replace("const lintFiles = [", "const lintFiles = more.concat(["
                                         ).replace("'];", "']);"))
        self.assertEqual(got["b"], ("pass", "pass"))


class NamedPackagesTest(unittest.TestCase):
    """A test step that names packages runs the tests of those packages only."""
    CONFIG = "module.exports = [{ rules: { 'no-var': 'error' } }];\n"

    def verify(self, steps, names=("a", "b", "c"), **kw):
        got = run(workspace(names, self.CONFIG, steps, **kw), [comp(n) for n in names])
        return {n: checks_of(got, n)["l3.verify_in_ci"]["result"] for n in names}

    def test_npm_workspace_by_path_and_by_name(self):
        got = self.verify(["npm run test --workspace=packages/a", "npm run test -w @acme/b"])
        self.assertEqual((got["a"], got["b"]), ("pass", "pass"))
        self.assertNotEqual(got["c"], "pass")

    def test_unfiltered_run_still_credits_every_package(self):
        got = self.verify(["npm run test --workspaces"])
        self.assertEqual(set(got.values()), {"pass"})

    def test_lerna_scope_and_ignore_through_the_root_script(self):
        lerna = {"lerna.json": json.dumps({"packages": ["packages/*"]})}
        scripts = {"test": "lerna run --stream test"}
        got = self.verify(["yarn test -- --ignore=@acme/b --ignore=@acme/c"], root_scripts=scripts, extra=lerna)
        self.assertEqual(got["a"], "pass")
        self.assertNotIn("pass", (got["b"], got["c"]))
        got = self.verify(["yarn test -- --ignore=@acme/a --ignore=@acme/c",
                           "yarn test -- --scope=@acme/a --scope @acme/b"],
                          root_scripts=scripts, extra=lerna)
        self.assertEqual((got["a"], got["b"]), ("pass", "pass"))
        self.assertNotEqual(got["c"], "pass")

    def test_lerna_run_named_directly(self):
        lerna = {"lerna.json": json.dumps({"packages": ["packages/*"]})}
        got = self.verify(["npx lerna run test --scope @acme/a"], extra=lerna)
        self.assertEqual(got["a"], "pass")
        self.assertNotIn("pass", (got["b"], got["c"]))

    def test_nx_target_of_one_project(self):
        for step in ("npx nx test @acme/a", "npx nx run-many -t test -p @acme/a",
                     "npx nx run-many -t test --exclude=@acme/b,@acme/c"):
            got = self.verify([step], extra={"nx.json": "{}"})
            self.assertEqual(got["a"], "pass", step)
            self.assertNotIn("pass", (got["b"], got["c"]), step)
        # a project name no package.json has (a project.json's), or a glob, is not read: every project, as before
        for step in ("npx nx run-many -t test -p web-app", "npx nx run-many -t test --projects='@acme/*'"):
            self.assertEqual(set(self.verify([step], extra={"nx.json": "{}"}).values()), {"pass"}, step)

    def test_filter_reading(self):
        from slopdr.adapters import _pm_selection
        self.assertEqual(_pm_selection(["npm", "run", "test", "-w", "a", "--workspace=b"]), (["a", "b"], []))
        self.assertEqual(_pm_selection(["lerna", "run", "test", "--scope", "a", "--ignore=b"]), (["a"], ["b"]))
        self.assertEqual(_pm_selection(["pnpm", "--filter", "!x", "test"]), ([], ["x"]))
        self.assertIsNone(_pm_selection(["yarn", "test", "--", "--ignore=b"]))
        self.assertIsNone(_pm_selection(["pnpm", "-w", "test"]))  # pnpm's -w is the workspace root


SPEC = {"src/a.ts": "export const a = 1\n",
        "src/a.spec.ts": "import { a } from './a'\ntest('a', () => { expect(a + 1).toBe(2) })\n"}


class NoTestMatchesTest(unittest.TestCase):
    """A jest/vitest run with --passWithNoTests whose patterns match no file of the component runs
    no test of it."""

    def verify(self, script, files):
        got = run({"package.json": json.dumps({"name": "x", "scripts": {"test": script}}), **SPEC, **files,
                   ".github/workflows/ci.yml": job("npm ci", "npm run test")},
                  [{"name": "root", "stack": "typescript", "paths": ["**"]}])
        return checks_of(got, "root")["l3.verify_in_ci"]["result"]

    def jest(self, body, script="jest --runInBand --passWithNoTests"):
        return self.verify(script, {"jest.config.js": "module.exports = {\n  rootDir: 'src',\n" + body + "\n};\n"})

    def test_jest_regex_matching_no_file(self):
        self.assertNotEqual(self.jest("  testRegex: '(Integration|Source)\\\\.spec\\\\.ts$',"), "pass")
        self.assertNotEqual(self.jest("  testRegex: ['\\\\.e2e\\\\.ts$'],\n  passWithNoTests: true,", "jest"), "pass")

    def test_jest_regex_matching_a_file(self):
        self.assertEqual(self.jest("  testRegex: '\\\\.spec\\\\.ts$',"), "pass")

    def test_jest_without_the_flag_or_the_patterns_is_credited(self):
        self.assertEqual(self.jest("  testRegex: '(Integration|Source)\\\\.spec\\\\.ts$',", "jest"), "pass")
        self.assertEqual(self.jest("  testEnvironment: 'node',"), "pass")
        self.assertEqual(self.jest("  testRegex: PATTERN,"), "pass")  # not read: credited as before

    def test_jest_test_match(self):
        self.assertNotEqual(self.jest("  testMatch: ['<rootDir>/**/*.e2e-spec.ts'],"), "pass")
        self.assertEqual(self.jest("  testMatch: ['**/?(*.)+(spec|test).[jt]s?(x)'],"), "pass")
        self.assertEqual(self.jest("  testMatch: ['**/!(*.d).ts'],"), "pass")  # not read: credited as before

    def test_jest_config_in_package_json(self):
        files = {"package.json": json.dumps({"name": "x", "scripts": {"test": "jest --passWithNoTests"},
                                             "jest": {"testRegex": "\\.it\\.ts$"}}),
                 ".github/workflows/ci.yml": job("npm ci", "npm run test"), **SPEC}
        got = run(files, [{"name": "root", "stack": "typescript", "paths": ["**"]}])
        self.assertNotEqual(checks_of(got, "root")["l3.verify_in_ci"]["result"], "pass")

    def test_vitest_include(self):
        config = "export default defineConfig({ test: { %s } })\n"
        script = "vitest run --passWithNoTests"
        self.assertNotEqual(self.verify(script, {"vitest.config.ts": config % "include: ['tests/**/*.test.ts']"}), "pass")
        self.assertEqual(self.verify(script, {"vitest.config.ts": config % "include: ['src/**/*.spec.ts']"}), "pass")
        # another block's include (coverage) is not the tests'
        self.assertEqual(self.verify(script, {"vitest.config.ts": config % "coverage: { include: ['lib/**'] }"}),
                         "pass")

    def test_globs(self):
        from slopdr.adapters import _test_glob
        self.assertTrue(_test_glob("**/?(*.)+(spec|test).[jt]s?(x)", None).search("pkg/src/a.test.tsx"))
        self.assertFalse(_test_glob("**/__tests__/**/*.[jt]s?(x)", None).search("pkg/src/a.test.ts"))
        self.assertTrue(_test_glob("<rootDir>/**/*.spec.{ts,js}", "pkg/src").search("pkg/src/x/a.spec.js"))
        self.assertFalse(_test_glob("test/**/*.ts", "pkg").search("other/test/a.ts"))
        self.assertIsNone(_test_glob("!**/fixtures/**", "pkg"))


SHARED = {"package.json": json.dumps({"name": "x", "scripts": {"lint": "eslint ."},
                                         "devDependencies": {"eslint": "^9"}}),
          "eslint.config.mjs": "import shared from '@acme/eslint-config'\nexport default [...shared]\n",
          "src/a.ts": "export const a = 1\n", ".github/workflows/ci.yml": job("npm ci", "npm run lint")}
ENTRY = {"by": "agent", "date": "2026-11-20", "result": "pass",
          "evidence": "eslint.config.mjs:1 loads `@acme/eslint-config`"}


class DeclaredBoundaryTest(unittest.TestCase):
    """A declared pass for l1.boundaries_declared makes l1.boundaries_in_ci unknown (asking for the CI
    line), not `na`; a declared entry for it then settles it."""
    def boundary(self, declared):
        got = checks_of(run(SHARED, [{"name": "root", "stack": "typescript", "paths": ["**"],
                                          "declared": declared}]), "root")
        return got["l1.boundaries_declared"], got["l1.boundaries_in_ci"]

    def test_nothing_declared_stays_not_applicable(self):
        declared, in_ci = self.boundary({})
        self.assertEqual((declared["result"], in_ci["result"]), ("unknown", "na"))

    def test_declared_pass_makes_in_ci_unknown(self):
        declared, in_ci = self.boundary({"l1.boundaries_declared": ENTRY})
        self.assertEqual((declared["result"], in_ci["result"]), ("pass", "unknown"))
        self.assertIn("declared", in_ci["detail"])
        self.assertIn("l1.boundaries_in_ci", in_ci["remedy"])

    def test_declared_fail_leaves_it_not_applicable(self):
        declared, in_ci = self.boundary({"l1.boundaries_declared": dict(ENTRY, result="fail")})
        self.assertEqual((declared["result"], in_ci["result"]), ("fail", "na"))

    def test_a_declared_ci_line_settles_it(self):
        ci_line = {"by": "agent", "date": "2026-11-20", "result": "pass",
                   "evidence": ".github/workflows/ci.yml:7 runs `npm run lint`"}
        declared, in_ci = self.boundary({"l1.boundaries_declared": ENTRY, "l1.boundaries_in_ci": ci_line})
        self.assertEqual((declared["result"], in_ci["result"]), ("pass", "pass"))
        self.assertTrue(in_ci.get("declared"))


if __name__ == "__main__":
    unittest.main()
