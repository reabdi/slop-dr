"""Tools and configs: a dead ESLint config, tool aliases, whole-package import bans, Biome's
files.includes."""
import json
import unittest

from tests.test_runners_tools import checks_of, ci, facts_of, run

FLAT = ("import antfu from '@acme/eslint-config'\nexport default antfu({ rules: {\n"
        "  'no-restricted-imports': ['error', { paths: ['path'] }] } })\n")


class DeadEslintTest(unittest.TestCase):
    """An ESLint config whose tool no package.json lists and no CI step runs lints nothing."""

    def facts(self, dev=None, ci="pnpm typecheck", scripts=None):
        files = {"package.json": json.dumps({"name": "root", "devDependencies": dev or {"typescript": "5.0.0"},
                                             "scripts": scripts or {"typecheck": "tsc --noEmit"}}),
                 "eslint.config.mjs": FLAT, "src/a.ts": "x\n",
                 ".github/workflows/ci.yml": ("on: push\njobs:\n  lint:\n    runs-on: ubuntu-latest\n    steps:\n"
                                              f"      - run: {ci}\n")}
        return facts_of("typescript", files, {"name": "root", "paths": ["**"]})

    def test_dead_config_is_no_linter(self):
        got = self.facts()
        self.assertIsNone(got["linter"])
        self.assertFalse(got["banned_api"])
        self.assertIn("ESLint", got["linter_miss"])

    def test_listed_eslint_counts(self):
        got = self.facts(dev={"eslint": "9.0.0"})
        self.assertEqual(got["linter"], "eslint")
        self.assertTrue(got["banned_api"])

    def test_listed_config_package_counts(self):
        self.assertEqual(self.facts(dev={"@acme/eslint-config": "1.0.0"})["linter"], "eslint")

    def test_npx_in_ci_counts(self):
        self.assertEqual(self.facts(ci="npx eslint .")["linter"], "eslint")

    def test_script_runs_it(self):
        self.assertEqual(self.facts(scripts={"lint": "eslint ."})["linter"], "eslint")

    def test_no_dependencies_at_all_is_not_judged(self):
        files = {"package.json": '{"name": "root"}', "eslint.config.mjs": FLAT, "src/a.ts": "x\n"}
        self.assertEqual(facts_of("typescript", files, {"name": "root", "paths": ["**"]})["linter"], "eslint")


GO = {"go.mod": "module example.test/shop\n\ngo 1.23\n", "cart/cart.go": "package cart\n"}


class StaticcheckActionTest(unittest.TestCase):
    """`dominikh/staticcheck-action` runs staticcheck, which needs no config file."""

    def test_action_is_the_linter(self):
        wf = ("on: [pull_request]\njobs:\n  staticcheck:\n    steps:\n      - uses: 'dominikh/staticcheck-action@v1'\n"
              "      - run: go test ./...\n")
        got = checks_of(run({**GO, ".github/workflows/ci.yml": wf}, [{"name": "shop", "stack": "go", "paths": ["**"]}]),
                        "shop")
        self.assertEqual(got["l2.linter_configured"]["result"], "pass")
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass")

    def test_working_directory_elsewhere_misses(self):
        wf = ("on: [pull_request]\njobs:\n  lint:\n    steps:\n      - uses: dominikh/staticcheck-action@v1\n"
              "        with:\n          working-directory: api\n")
        files = {"api/go.mod": "module example.test/api\n", "api/a.go": "package api\n",
                 "cli/go.mod": "module example.test/cli\n", "cli/a.go": "package cli\n", ".github/workflows/ci.yml": wf}
        res = run(files, [{"name": "api", "stack": "go", "paths": ["api/**"]},
                          {"name": "cli", "stack": "go", "paths": ["cli/**"]}])
        self.assertEqual(checks_of(res, "api")["l2.linter_in_ci"]["result"], "pass")
        self.assertNotEqual(checks_of(res, "cli")["l2.linter_configured"]["result"], "pass")


PY = {"pyproject.toml": '[project]\nname = "tools"\n', "tools/gen.py": "x = 1\n"}
PY_ALL = [{"name": "tools", "stack": "python", "paths": ["**"]}]


class RyeTest(unittest.TestCase):
    """`rye lint` is ruff with its defaults; `rye fmt` formats only."""

    def test_rye_lint_is_ruff(self):
        got = checks_of(run({**PY, ".github/workflows/ci.yml": ci("rye lint")}, PY_ALL), "tools")
        self.assertEqual(got["l2.linter_configured"]["result"], "pass")
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass")

    def test_rye_fmt_lints_nothing(self):
        got = checks_of(run({**PY, ".github/workflows/ci.yml": ci("rye fmt --check")}, PY_ALL), "tools")
        self.assertEqual(got["l2.linter_configured"]["result"], "fail")

    def test_one_package_is_not_resolved(self):
        got = checks_of(run({**PY, ".github/workflows/ci.yml": ci("rye lint -p other")}, PY_ALL), "tools")
        self.assertNotEqual(got["l2.linter_configured"]["result"], "pass")


RUST = {"Cargo.toml": '[package]\nname = "app"\nversion = "0.1.0"\n', "src/lib.rs": "pub fn a() {}\n",
        "tests/a.rs": "#[test]\nfn t() {}\n"}
RUST_ALL = [{"name": "app", "stack": "generic", "paths": ["**"]}]


class CargoInstaTest(unittest.TestCase):
    """`cargo insta test` (also through make) is a test run."""

    def verify(self, files):
        return checks_of(run({**RUST, **files}, RUST_ALL), "app")["l3.verify_in_ci"]["result"]

    def test_through_make(self):
        self.assertEqual(self.verify({"Makefile": "test:\n\t@cargo insta test --workspace\n",
                                      ".github/workflows/ci.yml": ci("make test")}), "pass")

    def test_direct(self):
        self.assertEqual(self.verify({".github/workflows/ci.yml": ci("cargo insta test")}), "pass")

    def test_review_only_is_not(self):
        self.assertNotEqual(self.verify({".github/workflows/ci.yml": ci("cargo insta review")}), "pass")


class OxlintTypeCheckTest(unittest.TestCase):
    """`oxlint --type-aware --type-check` is a type check."""

    def result(self, lint, ci_cmd="bun run lint"):
        files = {"package.json": json.dumps({"name": "root", "scripts": {"lint": lint}}),
                 "tsconfig.json": '{"compilerOptions": {"strict": true}}', ".oxlintrc.json": "{}", "src/a.ts": "x\n",
                 ".github/workflows/ci.yml": ci(ci_cmd)}
        got = checks_of(run(files, [{"name": "root", "stack": "typescript", "paths": ["**"]}]), "root")
        return got["l2.typechecker_in_ci"]["result"]

    def test_type_check_flag(self):
        self.assertEqual(self.result("oxlint --type-aware --type-check --deny-warnings"), "pass")

    def test_direct_in_ci(self):
        self.assertEqual(self.result("x", ci_cmd="npx oxlint --type-aware --type-check"), "pass")

    def test_type_aware_alone_is_not(self):
        self.assertNotEqual(self.result("oxlint --type-aware"), "pass")


WS = {"package.json": json.dumps({"name": "root", "workspaces": ["libs/*"]}),
      "libs/app/package.json": '{"name": "@acme/app"}', "libs/app/src/a.ts": "x\n",
      "libs/shared/package.json": '{"name": "@acme/shared"}', "libs/shared/src/b.ts": "x\n"}


def restricted(paths):
    return json.dumps({"overrides": [{"includes": ["libs/app/**/*.ts"], "linter": {"rules": {"style": {
        "noRestrictedImports": {"level": "error", "options": {"paths": paths}}}}}}]})


class BiomeNamedImportsTest(unittest.TestCase):
    """A ban of some names from a module (`importNames`) is a banned-API entry,
    not a boundary; a ban of the whole in-repo package is one."""

    def facts(self, paths):
        return facts_of("typescript", {**WS, "biome.json": restricted(paths)}, {"name": "app", "paths": ["libs/app/**"]})

    def test_named_imports_only(self):
        got = self.facts({"@acme/shared": {"importNames": ["validate"], "message": "no"}})
        self.assertFalse(got["boundaries"])
        self.assertTrue(got["banned_api"])

    def test_a_component_biome_leaves_out_has_no_ban(self):
        config = json.dumps({"files": {"includes": ["**", "!libs/app"]}, "linter": {"rules": {"style": {
            "noRestrictedImports": {"level": "error", "options": {"paths": {"@acme/shared": {"importNames": ["v"]}}}}}}}})
        got = facts_of("typescript", {**WS, "biome.json": config}, {"name": "app", "paths": ["libs/app/**"]})
        self.assertFalse(got["banned_api"])

    def test_whole_package_is_a_boundary(self):
        self.assertEqual(self.facts({"@acme/shared": "no"})["boundaries"], "biome")


class BiomeLeftOutTest(unittest.TestCase):
    """`biome ci` lints nothing of a component Biome's files.includes leaves out."""

    def linter_in_ci(self, includes):
        files = {**WS, "biome.json": json.dumps({"files": {"includes": includes}}),
                 "libs/app/eslint.config.mjs": "export default [{rules: {eqeqeq: 2}}]\n",
                 "libs/app/package.json": json.dumps({"name": "@acme/app", "devDependencies": {"eslint": "9.0.0"}}),
                 ".github/workflows/ci.yml": ci("npx biome ci .")}
        got = checks_of(run(files, [{"name": "app", "stack": "typescript", "paths": ["libs/app/**"]}]), "app")
        return got["l2.linter_in_ci"]["result"]

    def test_left_out(self):
        self.assertEqual(self.linter_in_ci(["**", "!libs/app"]), "fail")

    def test_kept(self):
        self.assertEqual(self.linter_in_ci(["**"]), "pass")


if __name__ == "__main__":
    unittest.main()
