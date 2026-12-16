"""The scope of a run."""
import json
import unittest

from slopdr.check import list_files
from tests.helpers import make_repo
from tests.test_closed_world import checks, job

TS_PKG = {"package.json": json.dumps({"name": "root", "private": True, "workspaces": ["packages/*"],
                                      "scripts": {"e2e": "cd e2e && npm run test"}}),
          "e2e/package.json": json.dumps({"name": "e2e", "scripts": {"test": "vitest run"}}),
          "e2e/a.test.ts": "test('x', () => {});\n",
          "packages/a/package.json": json.dumps({"name": "a"}),
          "packages/a/tsconfig.json": '{"compilerOptions": {"strict": true}}',
          "packages/a/src/a.ts": "export const a = 1;\n",
          "packages/a/src/a.test.ts": "test('x', () => {});\n"}
TS_COMPS = [{"name": n, "stack": "typescript", "paths": [p], "kind": "unclassified"}
            for n, p in (("a", "packages/a/**"), ("e2e", "e2e/**"))]


class CdScopesTheRunTest(unittest.TestCase):
    """A package script `cd e2e && npm run test` runs the e2e suite only."""

    def verify(self, name, files=TS_PKG):
        return checks({**files, ".github/workflows/ci.yml": job("bun run e2e")}, name=name,
                      comps=TS_COMPS)["l3.verify_in_ci"]

    def test_another_package_is_not_tested(self):
        self.assertNotEqual(self.verify("a")["result"], "pass")

    def test_the_folder_cd_enters_is(self):
        self.assertEqual(self.verify("e2e")["result"], "pass")


GO_MODS = {"go.mod": "module example.test/tea\n", "tea.go": "package tea\n", "tea_test.go": "package tea\n",
           "tutorials/go.mod": "module example.test/tut\n", "tutorials/a/main.go": "package main\n",
           "tutorials/a/main_test.go": "package main\n"}
GO_COMPS = [{"name": "root", "stack": "go", "paths": ["**"], "kind": "unclassified"},
            {"name": "tut", "stack": "go", "paths": ["tutorials/**"], "kind": "unclassified"}]


class NestedGoModuleTest(unittest.TestCase):
    """`go test ./...` at the root stops at a folder with its own go.mod."""

    def got(self, name, step):
        wf = "on: [push, pull_request]\njobs:\n  j:\n    runs-on: x\n    steps:\n" + step
        found = checks({**GO_MODS, ".github/workflows/ci.yml": wf}, name=name, comps=GO_COMPS)
        return found["l2.typechecker_in_ci"]["result"], found["l3.verify_in_ci"]["result"]

    def test_a_root_run_misses_the_nested_module(self):
        step = "      - run: go build ./...\n      - run: go test ./...\n"
        self.assertEqual(self.got("root", step), ("pass", "pass"))
        self.assertNotIn("pass", self.got("tut", step))

    def test_a_path_into_the_nested_module_from_the_root_builds_nothing_there(self):
        self.assertNotIn("pass", self.got("tut", "      - run: go test ./tutorials/...\n"))

    def test_a_run_inside_the_nested_module_counts(self):
        self.assertEqual(self.got("tut", "      - run: go test ./...\n        working-directory: tutorials\n"),
                         ("pass", "pass"))
        self.assertEqual(self.got("tut", "      - run: go test -C tutorials ./...\n"), ("pass", "pass"))


class EnvRefTest(unittest.TestCase):
    """`${{ env.X }}` reads the workflow's, job's and step's `env:` like a literal."""

    def test_env_refs_resolve(self):
        from slopdr import adapters
        wf = adapters.parse_workflow(
            "on: [push]\nenv:\n  CARGO: cargo\n  FLAGS:\njobs:\n  a:\n    runs-on: x\n    env:\n      MODE: --workspace\n"
            "    steps:\n      - run: ${{ env.CARGO }} test ${{ env.MODE }} ${{ env.FLAGS }}\n"
            "      - run: ${{ env.TOOL }} check\n        env:\n          TOOL: mypy\n"
            "      - run: ${{ env.UNSET }} x\n")
        cmds = [c.strip() for c, _ in wf["runs"]]
        self.assertIn("cargo test --workspace", cmds)
        self.assertIn("mypy check", cmds)
        self.assertIn("${{ env.UNSET }} x", cmds)


PATHS_FILTERED = """on: [push, pull_request]
jobs:
  changes:
    runs-on: x
    outputs:
      needs_build: ${{ steps.filter.outputs.needs_build }}
      needs_ui: ${{ steps.ui.outputs.needs_ui }}
    steps:
      - uses: dorny/paths-filter@v3
        id: filter
        with:
          filters: |
            needs_build:
              - 'packages/**'
              - 'package.json'
      - uses: dorny/paths-filter@v3
        id: ui
        with:
          filters: .github/filters/ui.yml
  lint:
    runs-on: x
    steps:
      - run: pnpm lint
  build:
    needs: changes
    if: needs.changes.outputs.needs_build == 'true' || needs.changes.outputs.needs_ui == 'true'
    runs-on: x
    steps:
      - run: pnpm typecheck
      - run: pnpm test
"""
MONO = {"package.json": json.dumps({"name": "root", "private": True, "workspaces": ["packages/*", "tools/*"],
                                    "scripts": {"lint": "eslint .", "typecheck": "tsc -b", "test": "vitest run"}}),
        "eslint.config.js": "export default [{rules: {eqeqeq: 2}}];\n", "tsconfig.json": '{"compilerOptions": {"strict": true}}',
        ".github/filters/ui.yml": "needs_ui:\n  - 'apps/{web,docs}/**'\n",
        ".github/workflows/ci.yml": PATHS_FILTERED,
        **{f"{d}/package.json": json.dumps({"name": d.split("/")[1]}) for d in ("packages/a", "tools/r", "apps/web")},
        **{f"{d}/src/x.ts": "export const x = 1;\n" for d in ("packages/a", "tools/r", "apps/web")},
        **{f"{d}/src/x.test.ts": "test('x', () => {});\n" for d in ("packages/a", "tools/r", "apps/web")}}
MONO_COMPS = [{"name": n, "stack": "typescript", "paths": [f"{d}/**"], "kind": "unclassified"}
              for n, d in (("a", "packages/a"), ("r", "tools/r"), ("web", "apps/web"))]


class PathsFilterJobTest(unittest.TestCase):
    """A job gated on a dorny/paths-filter output runs only for the files its filter names."""

    def got(self, name):
        found = checks(MONO, name=name, comps=MONO_COMPS)
        return tuple(found[k]["result"] for k in ("l2.linter_in_ci", "l2.typechecker_in_ci", "l3.verify_in_ci"))

    def test_a_matched_component_is_credited(self):
        self.assertEqual(self.got("a"), ("pass", "pass", "pass"))

    def test_a_filter_file_with_braces_is_read(self):
        self.assertEqual(self.got("web"), ("pass", "pass", "pass"))

    def test_an_unmatched_component_is_not(self):
        lint, types, tests = self.got("r")
        self.assertEqual(lint, "pass")  # the lint job always runs
        self.assertNotEqual(types, "pass")
        self.assertNotEqual(tests, "pass")

    def test_a_condition_another_event_can_meet_is_no_gate(self):
        from slopdr import adapters
        for cond in ("needs.changes.outputs.needs_build == 'true' || github.event_name == 'push'",
                     "${{ !cancelled() && needs.changes.outputs.needs_build == 'true' }}"):
            wf = adapters.parse_workflow(PATHS_FILTERED.replace(
                "needs.changes.outputs.needs_build == 'true' || needs.changes.outputs.needs_ui == 'true'", cond))
            self.assertEqual(wf["gated"], [], cond)
        wf = adapters.parse_workflow(PATHS_FILTERED.replace("|| needs.changes.outputs.needs_ui", "&& needs.changes.outputs.needs_ui"))
        self.assertEqual(len(wf["gated"][0][0][0]), 2)  # both filters must match


MAGEFILE = '''//go:build mage

package main

import (
	"github.com/magefile/mage/mg"
	"github.com/magefile/mage/sh"
)

var goexe = "go"

func run(env map[string]string, cmd string, args ...string) error {
	return sh.RunWith(env, cmd, args...)
}

func isCI() bool {
	return os.Getenv("CI") != ""
}

// Run tests and linters
func Check() {
	if isCI() {
		mg.Deps(Vet)
	}
	mg.Deps(Test)
}

func Vet() error {
	return sh.Run(goexe, "vet", "./...")
}

func Test() error {
	env := map[string]string{"GOFLAGS": flags()}
	return run(env, goexe, "test", "-race", "./...")
}

func flags() string {
	return "-vet=off"
}

func Release() error {
	return sh.Run(tool(), "release")
}

func tool() string {
	return "goreleaser"
}
'''


class TaskRunnersTest(unittest.TestCase):
    """Mage targets, `pipenv run`, and a step in a scaffolded app outside the checkout
    (a create-app template)."""

    def test_mage_targets_are_read(self):
        from slopdr import adapters
        repo = make_repo({"magefile.go": MAGEFILE, "go.mod": "module x\n"})
        listed = frozenset(list_files(repo))
        self.assertEqual(adapters.task_runs(repo, listed, "mage -v check", None),
                         [("go vet ./...", None), ("go test -race ./...", None)])
        self.assertIsNone(adapters.task_runs(repo, listed, "mage release", None))  # a command not known
        self.assertIsNone(adapters.task_runs(repo, listed, "mage nothere", None))

    def test_mage_check_type_checks_and_tests_go(self):
        found = checks({**GO_MODS, "magefile.go": MAGEFILE, ".github/workflows/ci.yml": job("mage -v check")},
                       name="root", comps=GO_COMPS[:1])
        self.assertEqual((found["l2.typechecker_in_ci"]["result"], found["l3.verify_in_ci"]["result"]),
                         ("pass", "pass"))

    def test_pipenv_run_launches(self):
        from slopdr import adapters
        self.assertIsNotNone(adapters.tool_at("pipenv run pytest -ra tests", "pytest"))

    def test_a_scaffolded_app_outside_the_checkout_reaches_nothing(self):
        from slopdr import adapters
        self.assertEqual(adapters.tracked(["cd ../app-${{ matrix.x }}", "pnpm lint"], None), [])
        self.assertEqual(adapters.tracked(["cd cli", "cd ../../app", "pnpm lint"], None), [])
        self.assertEqual(adapters.tracked(["cd $X/..", "pnpm lint"], None), [("pnpm lint", "$")])
        self.assertEqual(adapters.tracked(["cd cli/..", "pnpm lint"], None), [("pnpm lint", None)])


TSRS = {"package.json": json.dumps({"name": "root", "private": True}),
        "tsconfig.json": '{"compilerOptions": {"strict": true}, "include": ["src"]}',
        "tsconfig.other.json": '{"compilerOptions": {"strict": true}, "include": ["other"]}',
        "src/a.ts": "export const a = 1;\n"}


class TsrsTest(unittest.TestCase):
    """tsrs is a TypeScript type checker with tsc's command line."""

    def typecheck(self, cmd):
        return checks({**TSRS, ".github/workflows/ci.yml": job(cmd)}, name="root",
                      comps=[{"name": "root", "stack": "typescript", "paths": ["**"], "kind": "unclassified"}]
                      )["l2.typechecker_in_ci"]["result"]

    def test_tsrs_type_checks(self):
        self.assertEqual(self.typecheck("npx tsrs --noEmit -p tsconfig.json --checkers 4"), "pass")

    def test_its_project_scopes_it(self):
        self.assertNotEqual(self.typecheck("npx tsrs --noEmit -p tsconfig.other.json"), "pass")


RAISER = '''import ast
import pathlib


def main():
    found = []
    for p in pathlib.Path("src").rglob("*.py"):
        tree = ast.parse(p.read_text(encoding="utf-8"))
        found += [n.lineno for n in ast.walk(tree) if isinstance(n, ast.Raise) and n.cause is not None]
    if found:
        exc = Exception("Detected raise ... from None.")
        raise exc


if __name__ == "__main__":
    main()
'''


class RaisingCheckerTest(unittest.TestCase):
    """A checker script that ends by raising on its findings exits non-zero."""

    def custom(self, script):
        from tests.test_0250_checker_scripts import APP, TREE
        files = {**TREE, "scripts/find_x.py": script, ".github/workflows/ci.yml": job("uv run python scripts/find_x.py")}
        return checks(files, "app", APP)["l2.custom_rules_present"]["result"]

    def test_a_raise_on_findings_fails_the_run(self):
        self.assertEqual(self.custom(RAISER), "pass")

    def test_a_raise_that_exits_zero_does_not(self):
        self.assertEqual(self.custom(RAISER.replace("raise exc", "raise SystemExit(0)")), "fail")
        self.assertEqual(self.custom(RAISER.replace("raise exc", "print(exc)")), "fail")

    def test_a_raise_over_one_named_file_does_not(self):
        # compares two classes of one file, no rule over the code
        one = RAISER.replace('for p in pathlib.Path("src").rglob("*.py"):', 'for p in [pathlib.Path("src/a.py")]:')
        self.assertEqual(self.custom(one), "fail")


if __name__ == "__main__":
    unittest.main()
