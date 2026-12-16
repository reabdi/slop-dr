"""CI reading: turbo runs a task per package, cargo --exclude, make pattern rules, `-v`, a
checkout path as the root, more test runners and type checkers, a vitest run's own config."""
import json
import unittest

from slopdr import adapters
from tests.test_runners_tools import checks_of, ci, run


class VerboseFlagTest(unittest.TestCase):
    """`-v` is a version print only for tools where it means version."""

    def test_pytest_v_runs_the_tests(self):
        self.assertIsNotNone(adapters.tool_at("coverage run -m pytest -v", "pytest"))
        self.assertIsNotNone(adapters.tool_at("cargo test -v", "cargo test"))

    def test_node_v_prints_the_version(self):
        self.assertIsNone(adapters.tool_at("node -v", "node"))
        self.assertIsNone(adapters.tool_at("pytest --version", "pytest"))


CHECKOUT = """on: [push]
jobs:
  test:
    defaults:
      run:
        working-directory: ${{ env.GOPATH }}/src/example/x
    runs-on: ubuntu-latest
    steps:
      - name: Checkout code
        uses: actions/checkout@v4
        with:
          path: ${{ env.GOPATH }}/src/example/x
      - run: go test ./...
      - run: go vet ./...
        working-directory: ${{ env.GOPATH }}/src/example/x/sub
"""


class CheckoutPathTest(unittest.TestCase):
    """A working directory equal to the actions/checkout `path` is the repo root."""

    def test_checkout_path_is_the_root(self):
        got = adapters.parse_workflow(CHECKOUT)["runs"]
        self.assertIn(("go test ./...", None), got)
        self.assertIn(("go vet ./...", "sub"), got)

    def test_other_repository_is_not_home(self):
        text = CHECKOUT.replace("        with:\n", "        with:\n          repository: other/tools\n")
        self.assertNotIn(("go test ./...", None), adapters.parse_workflow(text)["runs"])


class RunnersTest(unittest.TestCase):
    """richgo test is go test, borp and tstyche run tests, tsgo is tsc."""

    def test_richgo_test_runs_the_go_tests(self):
        files = {"go.mod": "module example.com/x\n", "a.go": "package x\n", "a_test.go": "package x\n",
                 ".github/workflows/ci.yml": ci("go install github.com/kyoh86/richgo@v0.3.12", "richgo test ./...")}
        got = checks_of(run(files, [{"name": "root", "paths": ["**"], "stack": "go"}]), "root")
        self.assertEqual(got["l3.verify_in_ci"]["result"], "pass")
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass")

    def test_borp_runs_the_node_tests(self):
        files = {"package.json": json.dumps({"name": "x"}), "lib/a.js": "x\n", "test/a.test.js": "x\n",
                 ".github/workflows/ci.yml": ci("npx borp")}
        got = checks_of(run(files, [{"name": "root", "paths": ["**"], "stack": "typescript"}]), "root")
        self.assertEqual(got["l3.verify_in_ci"]["result"], "pass")

    def test_tsgo_is_a_type_checker(self):
        files = {"package.json": json.dumps({"name": "x"}), "tsconfig.json": '{"compilerOptions": {"strict": true}}',
                 "src/a.ts": "x\n", ".github/workflows/ci.yml": ci("npx tsgo --noEmit")}
        got = checks_of(run(files, [{"name": "root", "paths": ["**"], "stack": "typescript"}]), "root")
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass")
        self.assertFalse(adapters.command_reaches("tsgo -p other/tsconfig.json", None, "tsgo", ["src/a.ts"],
                                                  ["src/a.ts", "other/tsconfig.json", "other/b.ts"]))


MAKEFILE = """ARGS?=--workspace
_FEATURES_full = --features "a b"
_FEATURES_next = ${_FEATURES_full} --features c

check-wasm:
\tcargo check ${_FEATURES_${@:check-%=%}} ${ARGS}

clippy-%:
\t$(info running clippy)
\tcargo clippy ${_FEATURES_${@:clippy-%=%}} ${ARGS} --all-targets -- -D warnings

test-%: fetch-%
\tcargo test $* ${ARGS}

fetch-%:
\tcargo fetch
"""

MATRIX = """on: [push]
jobs:
  test:
    strategy:
      matrix:
        build: [linux, next]
        include:
        - build: linux
          features: full
        - build: next
          features: next
    runs-on: ubuntu-latest
    steps:
    - run: make test-${{matrix.features}}
"""


class MakePatternTest(unittest.TestCase):
    """GNU make pattern rules are followed, `$*`, `$@` and `$(@:a%=%)` substituted; a command-line
    variable overrides the Makefile's; a matrix `include:` list at its key's indent is read."""

    def commands(self, targets, assigned=None):
        from tests.helpers import make_repo
        repo = make_repo({"Makefile": MAKEFILE}, git=False)
        return adapters._make_commands(repo, "Makefile", targets, assigned)

    def test_pattern_rule_with_stem(self):
        self.assertEqual(self.commands(["clippy-next"]),
                         ['cargo clippy --features "a b" --features c --workspace --all-targets -- -D warnings'])

    def test_explicit_rule_wins_and_expands_its_target(self):
        self.assertEqual(self.commands(["check-wasm"]), ["cargo check ${_FEATURES_wasm} --workspace"])

    def test_prerequisite_pattern_and_command_line_value(self):
        self.assertEqual(self.commands(["test-full"], {"ARGS": "--manifest-path Cargo.toml"}),
                         ["cargo test full --manifest-path Cargo.toml", "cargo fetch"])

    def test_make_file_takes_pattern_targets(self):
        from tests.helpers import make_repo
        repo = make_repo({"Makefile": MAKEFILE}, git=False)
        got = adapters._make_file(repo, {"Makefile"}, "clippy-full ARGS='-p x'", None)
        self.assertEqual(got, ("Makefile", ["clippy-full"], {"ARGS": "-p x"}))
        self.assertIsNone(adapters._make_file(repo, {"Makefile"}, "lint", None))

    def test_compact_matrix_include(self):
        runs = adapters.parse_workflow(MATRIX)["runs"]
        self.assertEqual([c for c, _ in runs], ["make test-full", "make test-next"])

    def test_public_rules_leave_patterns_out(self):
        self.assertEqual(sorted(adapters.make_rules(MAKEFILE)), ["check-wasm"])


WORKSPACE = {
    "Cargo.toml": '[workspace]\nmembers = ["app", "bench"]\n',
    "app/Cargo.toml": '[package]\nname = "app"\n[dependencies]\nbench = { path = "../bench" }\n',
    "app/src/lib.rs": "#[test]\nfn t() {}\n",
    "bench/Cargo.toml": '[package]\nname = "bench"\n',
    "bench/src/lib.rs": "#[test]\nfn t() {}\n",
}


class CargoExcludeTest(unittest.TestCase):
    """`cargo <cmd> --workspace --exclude <crate>` does not reach the excluded crate, even through a
    path dependency or a `+toolchain`."""

    def result(self, cmd, comp="bench"):
        files = {**WORKSPACE, ".github/workflows/ci.yml": ci(cmd)}
        comps = [{"name": "app", "paths": ["app/**"], "stack": "generic"},
                 {"name": "bench", "paths": ["bench/**"], "stack": "generic"}]
        return checks_of(run(files, comps), comp)["l2.typechecker_in_ci"]["result"]

    def test_excluded_crate_is_not_reached(self):
        for cmd in ("cargo check --workspace --exclude bench", "cargo +stable check --workspace --exclude bench",
                    "cargo check --workspace --exclude 'ben*'"):
            self.assertNotEqual(self.result(cmd), "pass", cmd)
            self.assertEqual(self.result(cmd, "app"), "pass", cmd)

    def test_workspace_reaches_it(self):
        self.assertEqual(self.result("cargo +stable check --workspace"), "pass")


class VitestConfigTest(unittest.TestCase):
    """A vitest run credits only the components its config's projects hold: the config its
    `--config` names, and a `projects` set from a helper credits none; `--merge-reports` runs no test."""

    def result(self, cmd, config):
        files = {"package.json": json.dumps({"name": "root"}), "vitest.unit.config.ts": config,
                 "libs/a/src/a.test.ts": "x\n", "apps/b/src/b.test.ts": "x\n",
                 ".github/workflows/ci.yml": ci(cmd)}
        comps = [{"name": "libs", "paths": ["libs/**"], "stack": "typescript"},
                 {"name": "apps", "paths": ["apps/**"], "stack": "typescript"}]
        got = run(files, comps)
        return [checks_of(got, n)["l3.verify_in_ci"]["result"] for n in ("libs", "apps")]

    def test_named_config_limits_the_run(self):
        listed = "export default { test: { projects: ['libs/*'] } }\n"
        self.assertEqual(self.result("npx vitest run --config vitest.unit.config.ts", listed), ["pass", "fail"])

    def test_projects_from_a_helper_credit_nothing(self):
        helper = "const projects = discover(__dirname)\nexport default { test: {\n    projects,\n  } }\n"
        self.assertEqual(self.result("npx vitest run -c vitest.unit.config.ts", helper), ["fail", "fail"])

    def test_merge_reports_runs_no_test(self):
        self.assertEqual(self.result("npx vitest run --merge-reports", "export default {}\n"), ["fail", "fail"])

    def test_no_projects_runs_everything(self):
        self.assertEqual(self.result("npx vitest run --config vitest.unit.config.ts", "export default {}\n"),
                         ["pass", "pass"])


class TurboRootTaskTest(unittest.TestCase):
    """turbo runs the root package's script only as a registered root task `//#<task>`."""

    def skips(self, turbo, members=True):
        from slopdr.check import list_files
        from tests.helpers import make_repo
        files = {"package.json": json.dumps({"name": "root", "scripts": {"lint": "oxlint ."}}), "turbo.json": turbo}
        if members:
            files["packages/a/package.json"] = json.dumps({"name": "a"})
        repo = make_repo(files, git=False)
        return adapters.turbo_skips_root(repo, list_files(repo), "lint")

    def test_unregistered_root_task_is_skipped(self):
        self.assertTrue(self.skips('{"tasks": {"lint": {}, "//#test": {}}}'))
        self.assertTrue(self.skips('{"pipeline": {"lint": {}}}'))

    def test_registered_root_task_runs(self):
        self.assertFalse(self.skips('{"tasks": {"//#lint": {}}}'))

    def test_single_package_repo_runs_its_own_tasks(self):
        self.assertFalse(self.skips('{"tasks": {"lint": {}}}', members=False))

    def test_unreadable_turbo_json_is_not_judged(self):
        self.assertFalse(self.skips('{"tasks": '))


class RunnerSkipTest(unittest.TestCase):
    """A `!./glob` filter alone selects every other package; under turbo the root's script is no
    holder unless it is a `//#` root task."""

    def skip(self, cmd, turbo='{"tasks": {"lint": {}}}', holder="packages/b"):
        from slopdr.check import list_files
        from tests.helpers import make_repo
        files = {"package.json": json.dumps({"name": "root", "scripts": {"lint": "oxlint ."}}), "turbo.json": turbo,
                 "packages/a/package.json": json.dumps({"name": "a"}), "packages/a/src/a.ts": "x\n"}
        if holder:
            files[holder + "/package.json"] = json.dumps({"name": "b", "scripts": {"lint": "oxlint src"}})
        repo = make_repo(files, git=False)
        every = list_files(repo)
        adapters._per_list(adapters._EXPANDED, every, dict)["repo"] = repo
        return adapters.runner_skip(repo, every, {"name": "a", "paths": ["packages/a/**"]}, [cmd], ["oxlint"])

    def test_negated_filter_selects_the_rest(self):
        self.assertIn("packages/a has no lint script", self.skip("pnpm -r --filter='!./examples/**' lint") or "")
        self.assertIsNone(self.skip("pnpm -r --filter='!./packages/**' lint"))

    def test_root_is_no_turbo_holder_without_a_root_task(self):
        self.assertIsNone(self.skip("turbo run lint", holder=None))
        self.assertIn("(.)", self.skip("turbo run lint", turbo='{"tasks": {"//#lint": {}}}', holder=None) or "")


if __name__ == "__main__":
    unittest.main()
