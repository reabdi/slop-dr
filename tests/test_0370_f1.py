"""No-tests decisions, go-task Taskfiles followed, turbo
task commands and `pnpm --filter <pkg> exec`, commands that name only other components'
paths, a cdylib that is no binding, and one FAILS pattern. Invented repos only."""
import json
import unittest
from typing import ClassVar

from slopdr import adapters, audit
from slopdr.check import list_files
from tests.helpers import make_repo
from tests.test_runners_tools import checks_of, run

GO = {"go.mod": "module example.com/app\n\ngo 1.22\n", "app/main.go": "package main\n\nfunc main() {}\n",
      "app/main_test.go": "package main\n\nimport \"testing\"\n\nfunc TestA(t *testing.T) {}\n"}
APP = {"name": "app", "stack": "go", "paths": ["go.mod", "app/**"], "kind": "unclassified"}
SHELL = {"name": "shell", "stack": "generic", "paths": ["scripts/**"], "kind": "unclassified"}
SCRIPTS = {f"scripts/s{i}.sh": "#!/bin/sh\necho hi\n" for i in range(10)}


def wf(*commands: str) -> str:
    steps = "".join(f"      - run: {c}\n" for c in commands)
    return ("on: [pull_request]\njobs:\n  j:\n    runs-on: ubuntu-latest\n    steps:\n"
            "      - uses: actions/checkout@v4\n" + steps)


def verify(result, name):
    return checks_of(result, name)["l3.verify_in_ci"]


class ScriptComponentWithoutTestsTest(unittest.TestCase):
    """No file a test runner reads and no test of its own is a fail, not unknown."""

    def test_a_shell_component_with_no_tests_fails_and_is_a_finding(self):
        files = {**GO, **SCRIPTS, ".github/workflows/ci.yml": wf("go test ./...", "./tools/deploy-thing --now")}
        r = run(files, [APP, SHELL])
        got = verify(r, "shell")
        self.assertEqual((got["result"], got["detail"]), ("fail", audit.NO_SCRIPT_TESTS))
        self.assertIn("shell", [f["component"] for f in r["findings"] if f["kind"] == "no_tests"])

    def test_a_config_only_component_with_no_tests_fails(self):
        chart = {"chart/Chart.yaml": "name: c\n", "chart/values.yaml": "a: 1\n", "chart/templates/d.yaml": "kind: D\n"}
        files = {**GO, **chart, ".github/workflows/ci.yml": wf("go test ./...", "./tools/deploy-thing --now")}
        r = run(files, [APP, {**SHELL, "name": "chart", "paths": ["chart/**"]}])
        self.assertEqual(verify(r, "chart")["detail"], audit.NO_SCRIPT_TESTS)

    def test_a_test_of_its_own_or_a_test_elsewhere_naming_it_keeps_the_old_answer(self):
        ci = {".github/workflows/ci.yml": wf("go test ./...", "./tools/deploy-thing --now")}
        own = run({**GO, **SCRIPTS, "scripts/s1_test.sh": "#!/bin/sh\n./s1.sh\n", **ci}, [APP, SHELL])
        self.assertNotEqual(verify(own, "shell")["detail"], audit.NO_SCRIPT_TESTS)
        named = {**GO, **SCRIPTS, **ci, "app/hook_test.go": 'package main\n\n// runs ../scripts/s3.sh\nvar _ = "s3.sh"\n'}
        self.assertNotEqual(verify(run(named, [APP, SHELL]), "shell")["result"], "fail")

    def test_a_ci_step_running_one_of_its_scripts_keeps_the_old_answer(self):
        # CI running the script may be its test
        files = {**GO, **SCRIPTS, ".github/workflows/ci.yml": wf("go test ./...", "bash scripts/s2.sh --to /tmp",
                                                                 "./tools/deploy-thing --now")}
        self.assertNotEqual(verify(run(files, [APP, SHELL]), "shell")["detail"], audit.NO_SCRIPT_TESTS)

    def test_a_python_component_is_not_judged_so(self):
        files = {**GO, "tools/a.py": "x = 1\n", ".github/workflows/ci.yml": wf("go test ./...", "./tools/x --now")}
        r = run(files, [APP, {"name": "py", "stack": "python", "paths": ["tools/**"], "kind": "unclassified"}])
        self.assertNotEqual(verify(r, "py")["detail"], audit.NO_SCRIPT_TESTS)


class GoTestsCountTest(unittest.TestCase):
    """A Go component with a stray .js file still has its _test.go tests."""

    def test_go_tests_beside_a_js_file_are_tests(self):
        files = {**GO, "app/assets/x.js": "export const a = 1;\n", ".github/workflows/ci.yml": wf("echo hi")}
        got = verify(run(files, [APP]), "app")
        self.assertEqual(got["result"], "fail", got["detail"])
        self.assertNotEqual(got["detail"], audit.NO_TEST_FILES)
        files[".github/workflows/ci.yml"] = wf("go test ./...")
        self.assertEqual(verify(run(files, [APP]), "app")["result"], "pass")

    def test_a_js_component_with_no_tests_is_still_na(self):
        files = {"web/package.json": '{"name": "web"}', "web/a.ts": "export const a = 1;\n",
                 ".github/workflows/ci.yml": wf("echo hi")}
        got = verify(run(files, [{"name": "web", "stack": "typescript", "paths": ["web/**"],
                                  "kind": "unclassified"}]), "web")
        self.assertEqual((got["result"], got["detail"]), ("na", audit.NO_TEST_FILES))


class TaskfileTest(unittest.TestCase):
    """Includes, for loops, vars and `if` in commands, ignore_error, listings, one unread task."""
    ROOT = ("version: '3'\nincludes:\n  web:\n    taskfile: web/Taskfile.yml\n    dir: web\n"
            "vars:\n  MODULES:\n    - '.'\n    - lib\n  FLAGS: -race\n"
            "tasks:\n  test:\n    cmds:\n      - task: _suite\n        vars: {RACE: '{{.FLAGS}}'}\n"
            "  _suite:\n    deps:\n      - for: {var: MODULES}\n        task: _one\n"
            "        vars: {DIR: '{{.ITEM}}', RACE: '{{.RACE}}'}\n"
            "  _one:\n    vars:\n      RACE: '{{default \"\" .RACE}}'\n    cmds:\n"
            "      - cd {{.DIR | shellQuote}} && {{if .RACE}}CGO=1 {{end}}go test {{.RACE}} ./...\n"
            "  soft:\n    cmds:\n      - cmd: mypy .\n        ignore_error: true\n"
            "  odd:\n    cmds:\n      - '{{.TOOL}} run'\n")
    WEB = "version: '3'\ntasks:\n  lint:\n    deps: [install]\n    cmds:\n      - pnpm exec biome check .\n" \
          "  install:\n    cmds:\n      - pnpm install\n"

    def read(self, cmd):
        repo = make_repo({"Taskfile.yml": self.ROOT, "web/Taskfile.yml": self.WEB}, git=False)
        return adapters._task_read(repo, set(list_files(repo)), cmd.split(), None)

    def test_a_for_loop_over_a_list_var_renders_each_item(self):
        runs, why = self.read("task --concurrency 3 test")
        self.assertIsNone(why)
        self.assertEqual(runs, [("CGO=1 go test -race ./...", None), ("CGO=1 go test -race ./...", "lib")])

    def test_an_included_task_runs_in_its_dir(self):
        runs, _ = self.read("task web:lint")
        self.assertEqual(runs, [("pnpm exec biome check .", "web")])

    def test_ignored_failures_hold_no_check_and_listings_run_nothing(self):
        self.assertEqual(self.read("task soft"), ([], None))
        self.assertEqual(self.read("task --list-all --json"), ([], None))

    def test_a_command_named_by_a_template_is_unread_and_named(self):
        self.assertEqual(self.read("task odd"), (None, "odd"))
        self.assertEqual(self.read("task web:nope"), (None, "web:nope"))

    def test_the_unread_task_is_named_once(self):
        files = {"Taskfile.yml": self.ROOT, "web/Taskfile.yml": self.WEB, "lib/a.py": "x = 1\n",
                 "pyproject.toml": "[tool.mypy]\nstrict = true\n"}
        repo = make_repo(files, git=False)
        runs = [("ci.yml", "task odd", None), ("ci.yml", "task odd", None), ("ci.yml", "task odd 2>&1", None)]
        got = adapters.unfollowed(repo, list_files(repo), runs)
        self.assertEqual(len([g for g in got if "`odd`" in g]), 1, got)

    def test_the_test_task_credits_go_test_in_ci(self):
        files = {**GO, "Taskfile.yml": self.ROOT.replace("- lib", "- app"), "web/Taskfile.yml": self.WEB,
                 ".github/workflows/ci.yml": wf("task test")}
        self.assertEqual(verify(run(files, [APP]), "app")["result"], "pass")


class WorkspaceExecTest(unittest.TestCase):
    """`pnpm --filter <pkg> exec <tool>` and turbo.json task commands."""
    WS: ClassVar[dict] = {"package.json": '{"name": "root", "private": true}', "pnpm-workspace.yaml": "packages:\n  - 'apps/*'\n",
          "apps/web/package.json": '{"name": "@x/web"}', "apps/web/src/a.ts": "export const a = 1;\n",
          "apps/web/src/a.test.ts": "import { test } from 'vitest'\ntest('a', () => {})\n",
          "apps/web/tsconfig.json": '{"compilerOptions": {"strict": true}}'}
    WEB: ClassVar[dict] = {"name": "web", "stack": "typescript", "paths": ["apps/web/**"], "kind": "unclassified"}

    def test_filter_exec_vitest_runs_the_tests_of_that_package(self):
        files = {**self.WS, ".github/workflows/ci.yml": wf("pnpm --filter @x/web exec vitest run")}
        self.assertEqual(verify(run(files, [self.WEB]), "web")["result"], "pass")
        files[".github/workflows/ci.yml"] = wf("pnpm --filter @x/other exec vitest run")
        self.assertNotEqual(verify(run(files, [self.WEB]), "web")["result"], "pass")

    def test_a_turbo_task_command_is_what_turbo_runs(self):
        turbo = {"futureFlags": {"experimentalTaskCommand": True},
                 "tasks": {"check-types": {"command": {"javascript": ["pnpm", "exec", "tsc", "--noEmit"]}}}}
        own = {"extends": ["//"], "tasks": {"check-types": {}}}
        files = {**self.WS, "turbo.json": json.dumps(turbo), "apps/web/turbo.json": json.dumps(own),
                 ".github/workflows/ci.yml": wf("turbo run check-types")}
        typing = checks_of(run(files, [self.WEB]), "web")["l2.typechecker_in_ci"]
        self.assertEqual(typing["result"], "pass", typing["detail"])
        # without the future flag turbo reads no command: no credit
        turbo["futureFlags"] = {}
        files["turbo.json"] = json.dumps(turbo)
        self.assertNotEqual(checks_of(run(files, [self.WEB]), "web")["l2.typechecker_in_ci"]["result"], "pass")


class PointsAwayTest(unittest.TestCase):
    """A command whose program and arguments are all other components' paths holds no check here."""
    FILES: ClassVar[dict] = {**GO, "tools/slice/main.go": "package main\n\nfunc main() {}\n",
             "e2e/go.mod": "module example.com/e2e\n", "e2e/main.go": "package main\n\nfunc main() {}\n",
             "e2e/main_test.go": "package main\n\nimport \"testing\"\n\nfunc TestB(t *testing.T) {}\n"}
    ROOT: ClassVar[dict] = {**APP, "paths": ["go.mod", "app/**", "tools/**"]}
    E2E: ClassVar[dict] = {"name": "e2e", "stack": "go", "paths": ["e2e/**"], "kind": "unclassified"}

    def check(self, cmd):
        files = {**self.FILES, ".github/workflows/ci.yml": wf("go test ./...", cmd)}
        return verify(run(files, [self.ROOT, self.E2E]), "e2e")

    def test_it_fails_naming_no_ci_step(self):
        got = self.check('go run ./tools/slice -n "$SHARDS" ./app')
        self.assertEqual(got["result"], "fail", got["detail"])
        self.assertIn("no CI step reaches this component", got["detail"])

    def test_a_path_of_its_own_or_a_bare_variable_keeps_it_unknown(self):
        self.assertEqual(self.check("go run ./tools/slice ./e2e")["result"], "unknown")
        self.assertEqual(self.check("go run ./tools/slice $TARGET ./app")["result"], "unknown")
        self.assertEqual(self.check("go run ./tools/slice")["result"], "unknown")


class CdylibTest(unittest.TestCase):
    """A cdylib with no napi, pyo3 or wasm-bindgen is a host's binding only when a host script
    names it (a build script builds the wasm its tests load)."""
    CRATE: ClassVar[dict] = {"ext/Cargo.toml": '[package]\nname = "my-ext"\n[lib]\ncrate-type = ["cdylib"]\n[dependencies]\nserde = "1"\n',
             "ext/src/lib.rs": "pub fn f() {}\n", "package.json": '{"name": "host"}',
             ".github/workflows/ci.yml": wf("cargo build")}
    EXT: ClassVar[dict] = {"name": "ext", "stack": "generic", "paths": ["ext/**"], "kind": "unclassified"}

    def test_a_plain_cdylib_no_host_file_names_fails(self):
        files = {**self.CRATE, "web/a.test.js": "test('a', () => {})\n"}
        self.assertEqual(verify(run(files, [self.EXT]), "ext")["detail"], audit.NO_RUST_TESTS)

    def test_a_host_script_naming_it_keeps_it_unknown(self):
        files = {**self.CRATE, "web/a.test.js": "test('a', () => {})\n",
                 "scripts/build.mjs": "run('cargo build -p my-ext --target wasm32-unknown-unknown')\n"}
        self.assertEqual(verify(run(files, [self.EXT]), "ext")["result"], "unknown")


class ReraisedTest(unittest.TestCase):
    """One FAILS pattern; a later step's one-line `then exit 1; fi` re-raises the outcome."""

    def test_a_one_line_if_reraises(self):
        text = ("on: pull_request\njobs:\n  j:\n    runs-on: x\n    steps:\n"
                "      - id: lint\n        continue-on-error: true\n        run: ruff check .\n"
                "      - if: always()\n        env:\n          OUT: ${{ steps.lint.outcome }}\n"
                "        run: if [ \"$OUT\" = failure ]; then exit 1; fi\n")
        self.assertEqual(adapters.parse_workflow(text)["continue_on_error"], 0)
        self.assertIs(adapters.FAILS, adapters.github.FAILS)


if __name__ == "__main__":
    unittest.main()
