"""Computed passes that are wrong in workspaces: cases on invented files."""
import json
import unittest

from tests.test_closed_world import job
from tests.test_runners_tools import checks_of, run


def pkg(name="x", **scripts):
    return json.dumps({"name": name, "scripts": scripts})


def comp(name, path=None):
    return {"name": name, "stack": "typescript", "paths": [f"{path or 'packages/' + name}/**"]}


CRUISER = "module.exports = {forbidden: [{name: 'no-ui-in-core', severity: 'error', from: {}, to: {}}]}\n"


class CruiserRunScopeTest(unittest.TestCase):
    """A default-named dependency-cruiser config counts where a depcruise run's path targets reach;
    the boundary check in CI is a run of the tool that declares the boundary."""

    def repo(self, script, ci="npm run lint:deps", lint="eslint ."):
        return {"package.json": json.dumps({"name": "r", "workspaces": ["packages/*"],
                                            "scripts": {"lint:deps": script, "lint": lint}}),
                ".dependency-cruiser.cjs": CRUISER, "eslint.config.js": "export default [{rules: {eqeqeq: 'error'}}]\n",
                "tools/check.js": "require('child_process').spawnSync('depcruise', ['packages/core'])\n",
                "packages/core/src/a.ts": "export const a = 1\n", "packages/ui/src/b.ts": "export const b = 1\n",
                ".github/workflows/ci.yml": job("npm ci", "npm run lint", ci)}

    def both(self, *args, **kw):
        got = run(self.repo(*args, **kw), [comp("core"), comp("ui")])
        return checks_of(got, "core"), checks_of(got, "ui")

    def test_run_targets_decide_who_is_credited(self):
        core, ui = self.both("depcruise packages/core")
        self.assertEqual(core["l1.boundaries_declared"]["result"], "pass")
        self.assertEqual(core["l1.boundaries_in_ci"]["result"], "pass")
        self.assertNotEqual(ui["l1.boundaries_declared"]["result"], "pass")
        self.assertNotEqual(ui["l1.boundaries_in_ci"]["result"], "pass")

    def test_a_script_that_starts_depcruise_itself_is_unknown(self):
        core, ui = self.both("node tools/check.js")
        for got in (core, ui):
            self.assertEqual(got["l1.boundaries_declared"]["result"], "unknown")
            self.assertIn("dependency-cruiser", got["l1.boundaries_declared"]["detail"])
            self.assertNotEqual(got["l1.boundaries_in_ci"]["result"], "pass")

    def test_unreadable_targets_are_unknown(self):
        core, _ = self.both("depcruise $PACKAGES")
        self.assertEqual(core["l1.boundaries_declared"]["result"], "unknown")

    def test_a_lint_run_is_no_boundary_check(self):
        core, _ = self.both("depcruise packages/core", ci="npm test")
        self.assertEqual(core["l1.boundaries_declared"]["result"], "pass")
        self.assertEqual(core["l1.boundaries_in_ci"]["result"], "fail")  # CI runs eslint only

    def test_an_eslint_boundary_rule_still_passes_on_the_eslint_run(self):
        files = self.repo("echo none", ci="npm test")
        del files[".dependency-cruiser.cjs"]
        files["eslint.config.js"] = ("export default [{files: ['packages/core/**'], rules: {'no-restricted-imports': "
                                     "['error', {patterns: ['**/ui/**']}]}}]\n")
        got = checks_of(run(files, [comp("core"), comp("ui")]), "core")
        self.assertEqual(got["l1.boundaries_declared"]["result"], "pass")
        self.assertEqual(got["l1.boundaries_in_ci"]["result"], "pass")


class PluginRuleScopeTest(unittest.TestCase):
    """A plugin from the repo is a custom rule only where one of its rules is on; a
    folder no lint run reaches earns no rule credit; a script that only fails in a catch block is no checker."""

    def oxlint(self, overrides):
        config = {"categories": {"correctness": "error"},
                  "jsPlugins": [{"name": "own", "specifier": "./tools/lint/plugin.js"}, "eslint-plugin-perfectionist"],
                  "overrides": overrides}
        files = {"package.json": json.dumps({"name": "r", "workspaces": ["packages/*"], "scripts": {"lint": "oxlint"}}),
                 ".oxlintrc.json": json.dumps(config), "tools/lint/plugin.js": "export default {rules: {}}\n",
                 "packages/a/src/a.ts": "export const a = 1\n", "packages/b/src/b.ts": "export const b = 1\n",
                 ".github/workflows/ci.yml": job("npm ci", "npm run lint")}
        got = run(files, [comp("a"), comp("b")])
        return [checks_of(got, n)["l2.custom_rules_present"]["result"] for n in ("a", "b")]

    def test_oxlint_plugin_counts_where_a_rule_of_it_is_on(self):
        on = {"files": ["packages/a/**"], "rules": {"own/no-raw-sql": "error", "perfectionist/sort-imports": "error"}}
        self.assertEqual(self.oxlint([on]), ["pass", "unknown"])

    def test_a_published_plugins_rule_is_no_rule_of_the_repo(self):
        self.assertEqual(self.oxlint([{"files": ["packages/**"], "rules": {"perfectionist/sort-imports": "error"}}]),
                         ["unknown", "unknown"])

    def test_a_later_block_switching_it_off_wins(self):
        blocks = [{"files": ["packages/**"], "rules": {"own/no-raw-sql": "error"}},
                  {"files": ["packages/b/**"], "rules": {"own/no-raw-sql": "off"}}]
        self.assertEqual(self.oxlint(blocks), ["pass", "unknown"])

    def test_eslint_plugin_registered_with_no_rule_on(self):
        config = ("import local from './eslint-rules/index.js'\n"
                  "export default [{plugins: {local}, rules: {eqeqeq: 'error'}},\n"
                  "  {files: ['packages/a/**'], rules: {'local/no-raw-sql': 'error'}}]\n")
        files = {"package.json": json.dumps({"name": "r", "scripts": {"lint": "eslint ."}}),
                 "eslint.config.js": config, "eslint-rules/index.js": "export default {rules: {}}\n",
                 "packages/a/src/a.ts": "export const a = 1\n", "packages/b/src/b.ts": "export const b = 1\n",
                 ".github/workflows/ci.yml": job("npm ci", "npm run lint")}
        got = run(files, [comp("a"), comp("b")])
        self.assertEqual(checks_of(got, "a")["l2.custom_rules_present"]["result"], "pass")
        self.assertEqual(checks_of(got, "b")["l2.custom_rules_present"]["result"], "unknown")

    def nested(self):
        config = {"rules": {"no-restricted-globals": ["error", "event"],
                            "no-restricted-imports": ["error", {"paths": ["lodash"]}]}}
        return {"package.json": json.dumps({"name": "r", "workspaces": ["packages/*"],
                                            "scripts": {"lint": "turbo run lint"}}),
                "turbo.json": json.dumps({"tasks": {"lint": {}}}),
                "packages/app/package.json": pkg("app", lint="pnpm run linter ./src",
                                                 linter="oxlint -c .oxlintrc.json --ignore-path ../../.gitignore"),
                "packages/app/.oxlintrc.json": json.dumps(config),
                "packages/app/src/a.ts": "export const a = 1\n", "packages/app/sdk/index.ts": "export const s = 1\n",
                ".github/workflows/ci.yml": job("pnpm install", "pnpm lint")}

    def test_a_folder_the_lint_run_leaves_out_gets_no_rule_credit(self):
        got = run(self.nested(), [comp("app"), comp("sdk", "packages/app/sdk")])
        app, sdk = checks_of(got, "app"), checks_of(got, "sdk")
        self.assertEqual(app["l1.banned_api_list"]["result"], "pass")
        self.assertEqual(app["l2.linter_in_ci"]["result"], "pass")
        self.assertNotEqual(sdk["l1.banned_api_list"]["result"], "pass")
        self.assertNotEqual(sdk["l2.linter_in_ci"]["result"], "pass")

    def test_a_script_failing_only_in_a_catch_block_is_no_checker(self):
        report = ("import ts from 'typescript'\nimport {readFileSync} from 'node:fs'\n"
                  "try {\n  ts.createSourceFile('a.ts', readFileSync('packages/a/src/a.ts', 'utf8'), 99)\n"
                  "  console.log('ok')\n} catch (error) {\n  console.error(error)\n  process.exitCode = 1\n}\n")
        files = {"package.json": pkg("r", lint="biome lint ."), "biome.json": "{}\n", "tools/report.mjs": report,
                 "packages/a/src/a.ts": "export const a = 1\n",
                 ".github/workflows/ci.yml": job("npm ci", "npm run lint", "node tools/report.mjs")}
        self.assertEqual(checks_of(run(files, [comp("a")]), "a")["l2.custom_rules_present"]["result"], "fail")
        files["tools/report.mjs"] = report.replace("console.log('ok')", "if (bad) process.exit(1)")
        self.assertEqual(checks_of(run(files, [comp("a")]), "a")["l2.custom_rules_present"]["result"], "pass")


class NoRuleConfigTest(unittest.TestCase):
    """An empty ESLint config, one extending a file that does not exist,
    and an Oxlint config with every category off and no rule on are no linter."""

    def linter(self, files, name="a"):
        base = {"package.json": pkg("r", lint="eslint ."), "packages/a/src/a.ts": "export const a = 1\n",
                "packages/b/src/b.ts": "export const b = 1\n", ".github/workflows/ci.yml": job("npm ci", "npm run lint")}
        got = checks_of(run({**base, **files}, [comp("a"), comp("b")]), name)
        return got["l2.linter_configured"], got["l2.linter_in_ci"]["result"]

    def test_an_empty_flat_config_is_no_linter(self):
        configured, in_ci = self.linter({"eslint.config.mjs": "// each workspace has its own\nexport default [];\n"})
        self.assertEqual(configured["result"], "fail")
        self.assertIn("empty ESLint config", configured["detail"])
        self.assertNotEqual(in_ci, "pass")

    def test_a_config_with_a_rule_still_counts(self):
        configured, in_ci = self.linter({"eslint.config.mjs": "export default [{rules: {eqeqeq: 'error'}}];\n"})
        self.assertEqual((configured["result"], in_ci), ("pass", "pass"))

    def test_extending_a_missing_file_is_no_linter(self):
        rc = "module.exports = {extends: ['./../../.eslintrc.base.js', 'eslint:recommended'], rules: {}}\n"
        files = {"packages/a/.eslintrc.cjs": rc, "packages/a/package.json": pkg("a", lint="eslint src/"),
                 "package.json": json.dumps({"name": "r", "devDependencies": {"eslint": "^8.0.0"},
                                             "scripts": {"lint": "npm run lint --workspaces"}})}
        configured, in_ci = self.linter(files)
        self.assertEqual(configured["result"], "fail")
        self.assertIn("not in the repository", configured["detail"])
        self.assertNotEqual(in_ci, "pass")
        for extra in ({".eslintrc.base.js": "module.exports = {rules: {eqeqeq: 'error'}}\n"},
                      {".gitignore": ".eslintrc.base.js\n"}):  # there, or generated by a build
            self.assertEqual(self.linter({**files, **extra})[0]["result"], "pass", extra)

    def test_oxlint_with_every_category_off(self):
        off = {"categories": {"correctness": "off", "suspicious": "off"}, "plugins": ["vitest"],
               "overrides": [{"files": ["packages/a/**/*.ts"], "rules": {"no-console": "error"}},
                             {"files": ["packages/b/**"], "rules": {"no-console": "off"}}]}
        files = {".oxlintrc.json": json.dumps(off), "package.json": pkg("r", lint="oxlint")}
        self.assertEqual(self.linter(files, "a")[0]["result"], "pass")
        configured, in_ci = self.linter(files, "b")
        self.assertEqual(configured["result"], "fail")
        self.assertIn("every Oxlint category off", configured["detail"])
        self.assertNotEqual(in_ci, "pass")
        files[".oxlintrc.json"] = json.dumps({**off, "categories": {"correctness": "error"}})
        self.assertEqual(self.linter(files, "b")[0]["result"], "pass")


class TurboFilterTest(unittest.TestCase):
    """`turbo run <task> --filter=...` credits the packages the filter selects (and, for tasks
    `dependsOn` adds, their workspace dependencies); a test script no CI job runs credits nothing."""

    def repo(self, lint, ci=("pnpm lint",), turbo=None):
        def package(name, deps=()):
            return json.dumps({"name": name, "dependencies": {d: "workspace:*" for d in deps},
                               "scripts": {"lint": "eslint .", "build": "tsc -p .", "test": "vitest run"}})
        files = {"package.json": json.dumps({"name": "r", "workspaces": ["packages/*"],
                                             "scripts": {"lint": lint, "build": "turbo run build --filter=b"}}),
                 "turbo.json": json.dumps({"tasks": turbo or {"lint": {}, "build": {"dependsOn": ["^build"]}, "test": {}}}),
                 "eslint.config.js": "export default [{rules: {eqeqeq: 'error'}}]\n",
                 "tsconfig.json": '{"compilerOptions": {"strict": true}}',
                 "packages/a/package.json": package("a"), "packages/b/package.json": package("b", ["a"]),
                 "packages/c/package.json": package("c"),
                 ".github/workflows/ci.yml": job("pnpm install", *ci)}
        for n in "abc":
            files[f"packages/{n}/src/{n}.ts"] = "export const x = 1\n"
            files[f"packages/{n}/src/{n}.test.ts"] = "import {test} from 'vitest'\ntest('x', () => {})\n"
            files[f"packages/{n}/tsconfig.json"] = '{"extends": "../../tsconfig.json", "include": ["src"]}'
        return files

    def results(self, check, *args, **kw):
        got = run(self.repo(*args, **kw), [comp(n) for n in "abc"])
        return [checks_of(got, n)[check]["result"] == "pass" for n in "abc"]

    def test_named_packages_only(self):
        self.assertEqual(self.results("l2.linter_in_ci", "turbo run lint --filter=a --filter=b"), [True, True, False])

    def test_no_filter_runs_every_package(self):
        self.assertEqual(self.results("l2.linter_in_ci", "turbo run lint"), [True, True, True])

    def test_negated_filter(self):
        self.assertEqual(self.results("l2.linter_in_ci", "turbo run lint --filter=!c"), [True, True, False])

    def test_dependents_and_dependencies(self):
        self.assertEqual(self.results("l2.linter_in_ci", "turbo run lint --filter=...a"), [True, True, False])
        self.assertEqual(self.results("l2.linter_in_ci", "turbo run lint -F b..."), [True, True, False])
        self.assertEqual(self.results("l2.linter_in_ci", "turbo run lint --filter=b^..."), [True, False, False])

    def test_depends_on_reaches_the_dependencies_of_the_selected(self):
        # `turbo run build --filter=b` builds b and, through `^build`, its dependency a; never c
        self.assertEqual(self.results("l2.typechecker_in_ci", "turbo run lint", ci=("pnpm build",)),
                         [True, True, False])

    def test_a_test_script_no_job_runs_credits_nothing(self):
        ci = ("pnpm turbo run test --filter=a", "pnpm exec vitest list --filesOnly")
        self.assertEqual(self.results("l3.verify_in_ci", "turbo run lint", ci=ci), [True, False, False])

    def test_workflow_expression_words_are_no_task(self):
        from slopdr import adapters
        turbo = adapters.load_adapters()["typescript"].module._turbo
        words = ["run", "test", "--filter=a", "${{", "(matrix.x", "&&", "'--changed')", "||", "''", "}}"]
        self.assertEqual(turbo(words), (["test"], ["a"]))

    def test_an_expression_left_in_a_turbo_run_keeps_the_check_unknown(self):
        # `${{ matrix.filter }}` may name any package or task, so a missing lint run is no fail
        ci = ("pnpm lint", "pnpm turbo run test ${{ matrix.filter }}")
        got = run(self.repo("turbo run lint --filter=a", ci=ci), [comp(n) for n in "abc"])
        self.assertEqual(checks_of(got, "a")["l2.linter_in_ci"]["result"], "pass")
        self.assertEqual(checks_of(got, "c")["l2.linter_in_ci"]["result"], "unknown")


class RestrictedImportKindsTest(unittest.TestCase):
    """A ban of deep paths into a package is no boundary; a ban of the repo's own
    path alias is a boundary rule when scoped, and never a banned-API list."""

    def checks(self, blocks, name="api"):
        files = {"package.json": json.dumps({"name": "r", "workspaces": ["packages/*"], "scripts": {"lint": "eslint ."}}),
                 "eslint.config.js": f"export default {blocks}\n",
                 "packages/api/package.json": pkg("@acme/api"), "packages/common/package.json": pkg("@acme/common"),
                 "packages/api/src/a.ts": "export const a = 1\n", "packages/api/src/a.test.ts": "export const t = 1\n",
                 "packages/api/src/features/f.ts": "export const f = 1\n",
                 "packages/api/src/ui/u.ts": "export const u = 1\n", "packages/common/src/c.ts": "export const c = 1\n",
                 ".github/workflows/ci.yml": job("npm ci", "npm run lint")}
        got = checks_of(run(files, [comp("api"), comp("common")]), name)
        return got["l1.boundaries_declared"]["result"], got["l1.banned_api_list"]["result"]

    def rule(self, group, files="", off=""):
        return (f"[{{{files} rules: {{'no-restricted-imports': ['error', {{patterns: [{{group: {group}}}]}}]}}}}"
                + off + "]")

    OFF = ", {files: ['**/*.test.ts'], rules: {'no-restricted-imports': 'off'}}"

    def test_a_deep_path_ban_is_no_boundary(self):
        for group in ("['@acme/common/src', '@acme/common/src/**']", "['**/dist/**']", "['@acme/*/src/**']"):
            boundary, _ = self.checks(self.rule(group, "files: ['packages/api/**'],", self.OFF))
            self.assertEqual(boundary, "unknown", group)

    def test_a_ban_of_the_whole_package_still_is(self):
        group = "['@acme/common', '@acme/common/src/**']"
        self.assertEqual(self.checks(self.rule(group, "files: ['packages/api/**'],"))[0], "pass")

    def test_an_alias_ban_is_never_a_banned_api_list(self):
        boundary, banned = self.checks(self.rule("['@/features', '@/features/*']"))
        self.assertEqual((boundary, banned), ("unknown", "unknown"))  # unscoped: no boundary either

    def test_a_scoped_alias_ban_is_a_boundary(self):
        boundary, banned = self.checks(self.rule("['@/features', '@/features/*']", "files: ['packages/api/src/ui/**'],"))
        self.assertEqual((boundary, banned), ("pass", "unknown"))

    def test_a_third_party_ban_is_still_a_banned_api_list(self):
        self.assertEqual(self.checks(self.rule("['lodash', '@/features']"))[1], "pass")

    def test_an_alias_among_third_party_bans_is_no_boundary(self):
        # a legacy-folder alias in a list of banned packages, re-set for a few files
        got = self.checks(self.rule("['lodash', '@/features']", "files: ['packages/api/src/ui/**'],"))
        self.assertEqual(got, ("unknown", "pass"))

    def test_a_ban_of_every_import_is_no_boundary(self):
        boundary, _ = self.checks(self.rule("['*', '**', './*', '../*']", "files: ['packages/api/src/a.ts'],"))
        self.assertEqual(boundary, "unknown")


class NonGatingTestRunTest(unittest.TestCase):
    """A CI test command whose failure is swallowed gates nothing: not a test run."""

    def verify(self, *commands):
        files = {"package.json": pkg("r", test="vitest run"), "tsconfig.json": "{}\n",
                 "src/a.ts": "export const a = 1\n", "src/a.test.ts": "import {test} from 'vitest'\ntest('a', () => {})\n",
                 ".github/workflows/ci.yml": job("npm ci", *commands)}
        return checks_of(run(files, [{"name": "app", "stack": "typescript", "paths": ["**"]}]), "app")[
            "l3.verify_in_ci"]["result"]

    def test_swallowed_failures_are_no_test_run(self):
        for cmd in ("npx vitest run src/ || true", "npx vitest run || exit 0", "npx vitest run; true",
                    "npx vitest run || :", "npm test || echo failed"):
            self.assertEqual(self.verify(cmd), "fail", cmd)

    def test_a_gating_batch_beside_one_still_passes(self):
        self.assertEqual(self.verify("npx vitest run src/ || true", "npx vitest run"), "pass")
        self.assertEqual(self.verify("npx vitest run"), "pass")
        self.assertEqual(self.verify("npx vitest run || exit 1"), "pass")


if __name__ == "__main__":
    unittest.main()
