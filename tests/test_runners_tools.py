"""Workspace task runners (Nx, turbo, npm-run-all) and the tools the study repos used that the stacks missed:
Oxlint, ty, pre-commit hook scopes, mypy overrides, clippy and cargo, checkstyle, lintr."""
import json
import unittest

from slopdr import adapters, audit
from slopdr.check import list_files
from tests.helpers import make_repo


def checks_of(result, name):
    comp = next(c for c in result["components"] if c["name"] == name)
    return {c["id"]: c for c in comp["checks"]}


def run(files, components):
    cfg = {"version": 1, "components": [dict(c, kind=c.get("kind", "library")) for c in components]}
    return audit.run_audit(make_repo({".slop-dr/config.json": json.dumps(cfg), **files}))


def ci(*commands, extra=""):
    steps = "".join(f"      - run: {c}\n" for c in commands)
    return "on: [push]\njobs:\n  check:\n" + extra + "    steps:\n" + steps


def facts_of(stack, files, component):
    repo = make_repo(files, git=False)
    mod = adapters.load_adapters()[stack].module
    every = list_files(repo)
    owned = adapters.owned_files(every, component)
    return mod.facts(repo, every, component, owned)


def pkg(**scripts):
    return json.dumps({"name": scripts.pop("name", "x"), "scripts": scripts})


# ---------------------------------------------------------------- TypeScript

class OxlintTest(unittest.TestCase):
    def test_oxlint_configs_are_a_linter(self):
        for name in (".oxlintrc.json", ".oxlintrc.jsonc", "oxlint.config.ts", "oxlint.config.mts", "oxlintrc.json"):
            got = facts_of("typescript", {name: "{}\n", "src/a.ts": "x\n"}, {"name": "a", "paths": ["**"]})
            self.assertEqual(got["linter"], "oxlint", name)

    def test_oxlint_in_a_script_is_a_linter_without_a_config(self):
        got = facts_of("typescript", {"package.json": pkg(lint="oxlint src"), "src/a.ts": "x\n"},
                       {"name": "a", "paths": ["**"]})
        self.assertEqual(got["linter"], "oxlint")

    def test_oxlint_ignore_patterns_leave_a_component_out(self):
        files = {"oxlint.config.ts": "export default {ignorePatterns: ['examples/**', 'integrations/**']}\n",
                 "integrations/react/a.tsx": "x\n", "packages/q/a.ts": "x\n",
                 "package.json": pkg(**{"test:oxlint": "nx affected --target=test:oxlint"})}
        self.assertIsNone(facts_of("typescript", files, {"name": "i", "paths": ["integrations/**"]})["linter"])
        self.assertEqual(facts_of("typescript", files, {"name": "p", "paths": ["packages/**"]})["linter"], "oxlint")

    def test_framework_type_checkers_count_in_ci(self):
        for tool in ("vue-tsc --noEmit", "ngc -p tsconfig.json", "svelte-check"):
            files = {"tsconfig.json": "{}\n", "src/a.ts": "x\n", ".github/workflows/ci.yml": ci(f"npx {tool}")}
            got = checks_of(run(files, [{"name": "a", "stack": "typescript", "paths": ["**"]}]), "a")
            self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass", tool)

    def test_oxlint_banned_list_and_ci(self):
        files = {"oxlint.config.ts": "export default {rules: {'no-restricted-imports': ['error', 'lodash']}}\n",
                 "src/a.ts": "x\n", ".github/workflows/ci.yml": ci("npx oxlint src")}
        got = checks_of(run(files, [{"name": "a", "stack": "typescript", "paths": ["**"]}]), "a")
        self.assertEqual(got["l2.linter_configured"]["result"], "pass")
        self.assertEqual(got["l1.banned_api_list"]["result"], "pass")
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass")


# A pnpm workspace driven by Nx: CI runs a root script that runs `nx affected` over targets
# each package defines as its own scripts.
NX = {
    "package.json": pkg(**{"test:pr": "nx affected --targets=test:eslint,test:types,test:lib",
                           "test:style": "nx affected --target=test:style"}),
    "packages/a/package.json": pkg(name="a", **{"test:eslint": "eslint ./src", "test:style": "eslint .",
                                                "test:types": "npm-run-all --serial test:types:*",
                                                "test:types:ts5": "tsc --noEmit", "test:lib": "vitest"}),
    "tsconfig.json": "{}\n", "eslint.config.js": "export default [{rules: {eqeqeq: 2}}]\n",
    "packages/a/src/a.ts": "x\n",
    "scripts/b.ts": "x\n",
}
NX_COMPONENTS = [{"name": "packages", "stack": "typescript", "paths": ["packages/**"]},
                 {"name": "scripts", "stack": "typescript", "paths": ["scripts/**"]}]


class TaskRunnerTest(unittest.TestCase):
    def check(self, files, comps=NX_COMPONENTS, name="packages"):
        return checks_of(run(files, comps), name)

    def test_nx_affected_through_a_root_script_reaches_package_scripts(self):
        got = self.check({**NX, ".github/workflows/ci.yml": ci("pnpm run test:pr")})
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass")
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass")

    def test_a_root_target_that_runs_nx_on_itself_credits_nothing(self):
        files = {**NX, ".github/workflows/ci.yml": ci("pnpm run test:style")}
        self.assertEqual(self.check(files, name="scripts")["l2.linter_in_ci"]["result"], "fail")
        self.assertEqual(self.check(files)["l2.linter_in_ci"]["result"], "pass")

    def test_nx_forms_in_ci(self):
        for cmd in ("npx nx run-many -t test:types", "pnpm nx affected -t test:lib test:types --parallel=3",
                    "nx affected --targets test:eslint,test:types", "npx nx run a:test:types"):
            got = self.check({**NX, ".github/workflows/ci.yml": ci(cmd)})
            self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass", cmd)

    def test_nx_run_of_another_project_does_not_credit(self):
        got = self.check({**NX, "other/package.json": pkg(name="other", **{"test:types": "tsc"}),
                          ".github/workflows/ci.yml": ci("npx nx run other:test:types")})
        # nx was followed (to another project's script), so the audit can tell: it does not run here
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "fail")

    def test_turbo_forms(self):
        for cmd in ("npx turbo run test:lib test:types --filter=./packages/*", "pnpm turbo test:types",
                    "turbo run a#test:types"):
            got = self.check({**NX, ".github/workflows/ci.yml": ci(cmd)})
            self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass", cmd)

    def test_unresolved_target_is_reported(self):
        files = {**NX, ".github/workflows/ci.yml": ci("pnpm nx affected -t e2e,test:types")}
        got = facts_of("typescript", files, NX_COMPONENTS[0])
        self.assertEqual(len(got["unknown_ci"]), 1)
        self.assertIn("e2e", got["unknown_ci"][0])
        self.assertIn("nx affected", got["unknown_ci"][0])

    def test_unresolved_target_behind_a_script_is_reported(self):
        files = {**NX, "package.json": pkg(ci="turbo run check"), ".github/workflows/ci.yml": ci("npm run ci")}
        got = facts_of("typescript", files, NX_COMPONENTS[0])
        self.assertTrue(any("check" in r for r in got["unknown_ci"]), got["unknown_ci"])

    def test_a_script_whose_tool_names_another_package_credits_only_that_one(self):
        # CI runs a docs script whose tsc builds one package only
        files = {**NX, "package.json": pkg(docs="tsc -b packages/b/tsconfig.json && node gen.ts"),
                 "packages/b/tsconfig.json": "{}\n", "packages/b/src/b.ts": "x\n",
                 ".github/workflows/ci.yml": ci("pnpm run docs")}
        comps = [{"name": "a", "stack": "typescript", "paths": ["packages/a/**"]},
                 {"name": "b", "stack": "typescript", "paths": ["packages/b/**"]}]
        result = run(files, comps)
        # closed world: `node gen.ts` runs at the root and the audit cannot read it, so for a it may run tsc
        self.assertEqual(checks_of(result, "a")["l2.typechecker_in_ci"]["result"], "unknown")
        self.assertIn("`node gen.ts`", checks_of(result, "a")["l2.typechecker_in_ci"]["detail"])
        self.assertEqual(checks_of(result, "b")["l2.typechecker_in_ci"]["result"], "pass")

    def test_followed_runners_are_listed(self):
        files = {**NX, ".github/workflows/ci.yml": ci("pnpm run test:pr", "npx turbo run test:lib",
                                                      "npx nx run a:test:types")}
        got = facts_of("typescript", files, NX_COMPONENTS[0])
        self.assertEqual(got["followed_runners"], ["nx affected", "nx run", "turbo run"])
        got = facts_of("typescript", {**NX, ".github/workflows/ci.yml": ci("npm test")}, NX_COMPONENTS[0])
        self.assertEqual(got["followed_runners"], [])

    def test_resolved_targets_report_nothing(self):
        got = facts_of("typescript", {**NX, ".github/workflows/ci.yml": ci("pnpm run test:pr")}, NX_COMPONENTS[0])
        self.assertEqual(got["unknown_ci"], [])


# ---------------------------------------------------------------- Python

class TyTest(unittest.TestCase):
    def test_ty_configs(self):
        for files in ({"pyproject.toml": "[tool.ty.rules]\nx = 'error'\n"}, {"ty.toml": "[rules]\n"}):
            got = facts_of("python", {**files, "app/a.py": "x = 1\n"}, {"name": "a", "paths": ["**"]})
            self.assertEqual((got["typechecker"], got["strict"]), ("ty", False))

    def test_ty_in_ci(self):
        files = {"pyproject.toml": "[tool.ty]\n", "app/a.py": "x = 1\n", ".github/workflows/ci.yml": ci("uv run ty check")}
        got = checks_of(run(files, [{"name": "a", "stack": "python", "paths": ["**"]}]), "a")
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass")


MYPY_HOOK = ("repos:\n  - repo: local\n    hooks:\n      - id: mypy\n        name: mypy\n        language: system\n"
             "        entry: uv run mypy\n{scope}")
SCOPED = {"pyproject.toml": "[tool.mypy]\nstrict = true\n", "dev/tool.py": "x = 1\n", "app/a.py": "x = 1\n",
          ".github/workflows/lint.yml": ci("pre-commit run --all-files")}
SCOPED_COMPONENTS = [{"name": "dev", "stack": "python", "paths": ["dev/**"]},
                     {"name": "app", "stack": "python", "paths": ["app/**"]}]


class PreCommitScopeTest(unittest.TestCase):
    def results(self, scope):
        files = {**SCOPED, ".pre-commit-config.yaml": MYPY_HOOK.format(scope=scope)}
        result = run(files, SCOPED_COMPONENTS)
        return {n: checks_of(result, n)["l2.typechecker_in_ci"]["result"] for n in ("dev", "app")}

    def test_files_regex_limits_the_hook(self):
        self.assertEqual(self.results("        files: ^dev/.*\\.py$\n"), {"dev": "pass", "app": "fail"})

    def test_block_scalar_verbose_regex(self):
        scope = "        files: |\n          (?x)^(\n            dev/.*\\.py|\n            tools/.*\\.py\n          )$\n"
        self.assertEqual(self.results(scope), {"dev": "pass", "app": "fail"})

    def test_exclude_of_every_file(self):
        self.assertEqual(self.results("        exclude: '^dev/'\n"), {"dev": "fail", "app": "pass"})

    def test_top_level_files(self):
        files = {**SCOPED, ".pre-commit-config.yaml": "files: ^app/\n" + MYPY_HOOK.format(scope="")}
        result = run(files, SCOPED_COMPONENTS)
        self.assertEqual(checks_of(result, "dev")["l2.typechecker_in_ci"]["result"], "fail")
        self.assertEqual(checks_of(result, "app")["l2.typechecker_in_ci"]["result"], "pass")

    def test_unscoped_hook_credits_everyone(self):
        self.assertEqual(self.results(""), {"dev": "pass", "app": "pass"})

    def test_only_a_hook_for_the_configured_checker_counts(self):
        # an unscoped ty import check does not stand in for the scoped mypy run the repo configures
        hook = MYPY_HOOK.format(scope="        files: ^dev/\n") + (
            "      - id: unresolved-import\n        entry: uv run ty check --ignore all\n        language: system\n")
        result = run({**SCOPED, ".pre-commit-config.yaml": hook}, SCOPED_COMPONENTS)
        self.assertEqual(checks_of(result, "app")["l2.typechecker_in_ci"]["result"], "fail")


class MypyOverrideTest(unittest.TestCase):
    def facts(self, config, name="pyproject.toml"):
        files = {name: config, "app/__init__.py": "", "app/core.py": "x = 1\n", "app/sub/b.py": "x = 1\n"}
        return facts_of("python", files, {"name": "app", "paths": ["app/**"]})

    def test_relaxing_override_turns_strict_off(self):
        for flag in ("strict = false", "disallow_untyped_defs = false", "disallow_incomplete_defs = false",
                     "check_untyped_defs = false", "ignore_errors = true"):
            got = self.facts(f"[tool.mypy]\nstrict = true\n\n[[tool.mypy.overrides]]\nmodule = 'app.*'\n{flag}\n")
            self.assertFalse(got["strict"], flag)
            self.assertIn("app.*", got["strict_detail"])

    def test_override_elsewhere_keeps_strict(self):
        got = self.facts("[tool.mypy]\nstrict = true\n\n[[tool.mypy.overrides]]\nmodule = 'other.*'\n"
                         "disallow_untyped_defs = false\n")
        self.assertTrue(got["strict"])
        self.assertIsNone(got.get("strict_detail"))

    def test_more_specific_override_restores_strict(self):
        got = self.facts("[tool.mypy]\nstrict = true\n\n[[tool.mypy.overrides]]\nmodule = 'app.*'\n"
                         "disallow_untyped_defs = false\n\n[[tool.mypy.overrides]]\n"
                         "module = ['app', 'app.core', 'app.sub.*']\ndisallow_untyped_defs = true\n")
        self.assertTrue(got["strict"])

    def test_mypy_ini_sections(self):
        got = self.facts("[mypy]\nstrict = True\n\n[mypy-app.sub.*]\ndisallow_untyped_defs = False\n", "mypy.ini")
        self.assertFalse(got["strict"])
        self.assertIn("app.sub.*", got["strict_detail"])

    def test_strict_off_shows_in_the_audit(self):
        files = {"pyproject.toml": "[tool.mypy]\nstrict = true\n\n[[tool.mypy.overrides]]\nmodule = 'app.*'\n"
                                   "disallow_untyped_defs = false\n",
                 "app/a.py": "x = 1\n", ".github/workflows/ci.yml": ci("mypy app")}
        got = checks_of(run(files, [{"name": "app", "stack": "python", "paths": ["app/**"]}]), "app")
        self.assertEqual(got["l2.typechecker_strict"]["result"], "fail")


# ---------------------------------------------------------------- Generic

RUST = {"Cargo.toml": "[package]\nname = 'core'\n", "src/lib.rs": "fn a() {}\n"}


class GenericToolsTest(unittest.TestCase):
    def generic(self, files, paths=("**",)):
        return checks_of(run(files, [{"name": "c", "stack": "generic", "paths": list(paths)}]), "c")

    def test_cargo_clippy_and_check_in_ci(self):
        got = self.generic({**RUST, ".github/workflows/ci.yml": ci("cargo clippy --all-targets -- -D warnings",
                                                                   "cargo check --workspace")})
        for cid in ("l2.linter_configured", "l2.linter_in_ci", "l2.typechecker_configured", "l2.typechecker_in_ci"):
            self.assertEqual(got[cid]["result"], "pass", cid)

    def test_clippy_config_without_ci_is_configured_only(self):
        got = self.generic({**RUST, "clippy.toml": "msrv = '1.70'\n"})
        self.assertEqual(got["l2.linter_configured"]["result"], "pass")
        self.assertEqual(got["l2.linter_in_ci"]["result"], "fail")

    def test_rust_without_clippy_has_no_linter(self):
        got = facts_of("generic", RUST, {"name": "c", "paths": ["**"]})
        self.assertIsNone(got["linter"])
        self.assertEqual(got["typechecker"], "cargo check")

    def test_maven_checkstyle_bound_to_a_phase(self):
        pom = ("<project><build><plugins><plugin><artifactId>maven-checkstyle-plugin</artifactId><executions>"
               "<execution><phase>prepare-package</phase><goals><goal>check</goal></goals></execution>"
               "</executions></plugin></plugins></build></project>\n")
        files = {"java/pom.xml": pom, "java/src/A.java": "class A {}\n"}
        self.assertEqual(facts_of("generic", files, {"name": "c", "paths": ["java/**"]})["linter"], "checkstyle")
        for cmd, want in (("mvn -B clean package -q", "pass"), ("mvn compile", "fail"),
                          ("./mvnw checkstyle:check", "pass"), ("mvn package -Dcheckstyle.skip", "fail")):
            got = self.generic({**files, ".github/workflows/ci.yml": ci(cmd)}, ["java/**"])
            self.assertEqual(got["l2.linter_in_ci"]["result"], want, cmd)

    def test_gradle_checkstyle(self):
        files = {"build.gradle": "plugins {\n  id 'java'\n  id 'checkstyle'\n}\n", "src/A.java": "class A {}\n",
                 ".github/workflows/ci.yml": ci("./gradlew build")}
        got = self.generic(files)
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass")

    def test_lintr_below_the_component_root(self):
        files = {"R/pkg/.lintr": "linters: linters_with_defaults()\n", "R/pkg/R/a.R": "x <- 1\n",
                 ".github/workflows/ci.yml": ci("Rscript -e 'lintr::lint_package(\"R/pkg\")'")}
        got = self.generic(files, ["R/**"])
        self.assertEqual(got["l2.linter_configured"]["result"], "pass")
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass")

    def test_unreadable_linter_config_is_unrecognised(self):
        got = facts_of("generic", {"Package.swift": "", ".swiftlint.yml": "x: 1\n", "a.swift": "let x = 1\n"},
                       {"name": "c", "paths": ["**"]})
        self.assertEqual(got["unrecognised"], {"linter": ".swiftlint.yml"})

    def test_plain_generic_component_has_nothing_unrecognised(self):
        got = facts_of("generic", {"go.mod": "module x\n", "a.go": "package x\n"}, {"name": "c", "paths": ["**"]})
        self.assertEqual(got["unrecognised"], {})
        self.assertEqual(got["unknown_ci"], [])


if __name__ == "__main__":
    unittest.main()
