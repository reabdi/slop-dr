"""CI reading. Make targets named by variables, go-task Taskfiles, a make goal
with no rule, matrix rows through Python wrapper scripts, system admin and shebang scripts,
golangci-lint on uncommitted changes only, pre-commit/prek hooks and SKIP,
lage and `pnpm run --parallel`, `cargo run`, and jobs that never run
before a merge."""
import json
import unittest
from typing import ClassVar

from slopdr import adapters
from slopdr.check import list_files
from tests.helpers import make_repo
from tests.test_closed_world import checks


def wf(steps: str, on: str = "pull_request") -> str:
    return f"on: {on}\njobs:\n  j:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/checkout@v4\n{steps}"


def runs(*commands: str) -> str:
    return "".join(f"      - run: {c}\n" for c in commands)


def typing(files: dict) -> str:
    """l2.typechecker_in_ci of a Python repo with mypy configured."""
    return checks(files)["l2.typechecker_in_ci"]["result"]


def linting(files: dict) -> str:
    return checks(files)["l2.linter_in_ci"]["result"]


class MakeTest(unittest.TestCase):
    def test_a_target_named_by_a_variable_is_followed(self):
        make = "BIN := app\n\nbuild: $(BIN)\n\n$(BIN): FORCE $(SRC)\n\tmypy .\n\ndist: build\n\techo packed\n"
        self.assertEqual(typing({"Makefile": make, ".github/workflows/ci.yml": wf(runs("make dist"))}), "pass")

    def test_a_variable_value_goes_on_after_a_backslash(self):
        _, values = adapters._make_parse("FILES := a \\\n\tb\n\nx:\n\tcat $(FILES)\n")
        self.assertEqual(values["FILES"].split(), ["a", "b"])

    def test_a_goal_with_no_rule_runs_no_recipe(self):
        make = "up:\n\tdocker compose up -d $(SERVICE)\n"
        self.assertEqual(typing({"Makefile": make, ".github/workflows/ci.yml": wf(runs("make up cache"))}), "fail")
        make = "lint:\n\tmypy .\n"
        self.assertEqual(typing({"Makefile": make, ".github/workflows/ci.yml": wf(runs("make lint cache"))}), "pass")


class TaskfileTest(unittest.TestCase):
    TASKS = ("version: '3'\ntasks:\n  check:types:\n    dir: src\n    cmds:\n      - mypy .\n"
             "  build:\n    deps: [gen]\n    cmds:\n      - task: check:types\n      - echo done\n"
             "  gen:\n    cmds:\n      - |\n        echo gen\n")

    def test_task_follows_cmds_deps_and_dir(self):
        repo = make_repo({"Taskfile.yml": self.TASKS, "src/a.py": ""}, git=False)
        got = adapters._task(repo, set(list_files(repo)), ["task", "build"], None)
        self.assertEqual(got, [("echo gen", None), ("mypy .", "src"), ("echo done", None)])

    def test_task_build_credits_the_type_checker(self):
        files = {"Taskfile.yml": self.TASKS.replace("dir: src", "dir: ."),
                 ".github/workflows/ci.yml": wf(runs("task build"))}
        self.assertEqual(typing(files), "pass")

    def test_an_unknown_task_or_item_is_not_read(self):
        repo = make_repo({"Taskfile.yml": self.TASKS}, git=False)
        self.assertIsNone(adapters._task(repo, set(list_files(repo)), ["task", "nope"], None))
        # A `for:` loop is read now; a `defer:` still is not
        defer = "version: '3'\ntasks:\n  t:\n    cmds:\n      - defer: rm -rf x\n      - mypy .\n"
        repo = make_repo({"Taskfile.yml": defer}, git=False)
        self.assertIsNone(adapters._task(repo, set(list_files(repo)), ["task", "t"], None))


WRAPPER = ("import subprocess\nimport sys\n\n\ndef main():\n    cmd = [\"mypy\", \"pkg\"] + sys.argv[1:]\n"
           "    return subprocess.run(cmd).returncode\n\n\nif __name__ == \"__main__\":\n    sys.exit(main())\n")


class MatrixWrapperTest(unittest.TestCase):
    def test_a_matrix_command_runs_the_wrapper_it_names(self):
        job = ("on: pull_request\njobs:\n  j:\n    runs-on: x\n    strategy:\n      matrix:\n        include:\n"
               "          - name: types\n            command: uv run --no-project scripts/types.py --strict\n"
               "    steps:\n      - uses: actions/checkout@v4\n      - run: ${{ matrix.command }}\n")
        self.assertEqual(typing({"scripts/types.py": WRAPPER, ".github/workflows/ci.yml": job}), "pass")
        repo = make_repo({"scripts/types.py": WRAPPER}, git=False)
        got = adapters._py_wrapper(repo, set(list_files(repo)), ["python3", "scripts/types.py", "-v"], None)
        self.assertEqual(got, [("mypy pkg -v", None)])

    def test_a_wrapper_that_does_more_is_not_read(self):
        text = WRAPPER.replace("import sys\n", "import sys\nimport os\n") + "os.system('x')\n"
        self.assertIsNone(adapters._py_wrapped(text, frozenset()))
        self.assertIsNone(adapters._py_wrapped("import subprocess\nsubprocess.run(sys.argv[1:])\n", frozenset()))


class InertTest(unittest.TestCase):
    def test_system_admin_and_tool_installs_check_nothing(self):
        steps = runs("sudo update-ca-certificates", "gzip -9 out.tar", "docker save img", "cargo sqlx migrate run")
        steps += "      - uses: dtolnay/rust-toolchain@stable\n      - uses: taiki-e/install-action@v2\n"
        self.assertEqual(typing({".github/workflows/ci.yml": wf(steps)}), "fail")

    def test_a_node_shebang_script_that_starts_nothing_is_inert(self):
        node = "#!/usr/bin/env node\nconst fs = require('fs');\nfs.unlinkSync('x.json');\n"
        files = {"bin/clean": node, ".github/workflows/ci.yml": wf(runs("bin/clean"))}
        self.assertEqual(typing(files), "fail")
        spawn = "#!/usr/bin/env node\nrequire('child_process').execSync('mypy .');\n"
        self.assertEqual(typing({**files, "bin/clean": spawn}), "unknown")


class GolangciNewTest(unittest.TestCase):
    def test_only_uncommitted_changes_can_never_fail(self):
        self.assertTrue(adapters._never_fails("golangci-lint run --new-from-rev HEAD ./..."))
        self.assertTrue(adapters._never_fails("golangci-lint run --new"))
        # a pull request's changed lines can fail: still a gate
        for flags in ("--new-from-rev origin/main", "--new-from-merge-base origin/main", "--new-from-patch x.diff"):
            self.assertFalse(adapters._never_fails(f"golangci-lint run {flags}"), flags)
        self.assertFalse(adapters._never_fails("other --new"))


PRE_COMMIT = """repos:
  - repo: local
    hooks:
      - id: types
        entry: eslint
        language: system
        files: ^pkg/
      - id: manual-only
        entry: shellcheck
        language: system
        stages: [manual]
      - id: py
        entry: uv run mypy
        language: system
      - id: sub
        entry: bash -c 'cd web && npx tsc --noEmit'
        language: system
        pass_filenames: false
"""


class PreCommitTest(unittest.TestCase):
    def setUp(self):
        self.repo = make_repo({".pre-commit-config.yaml": PRE_COMMIT, "pkg/a.js": "", "web/a.ts": ""}, git=False)
        self.listed = frozenset(list_files(self.repo))

    def hooks(self, seg: str):
        return adapters._pre_commit(self.repo, self.listed, seg, adapters.words_of(adapters._unassigned(seg)), None)

    def test_hooks_run_with_their_paths_and_stage(self):
        self.assertEqual(self.hooks("pre-commit run --all-files"),
                         [("eslint pkg", None), ("npx tsc --noEmit", "web")])
        # the Python stack reads its own checkers' hooks (mypy here), with their scope
        self.assertEqual(self.hooks("prek run --hook-stage manual"),
                         [("eslint pkg", None), ("shellcheck .", None), ("npx tsc --noEmit", "web")])

    def test_skip_and_named_hooks(self):
        self.assertEqual(self.hooks("SKIP=types,sub prek run --all-files"), [])
        self.assertEqual(self.hooks("pre-commit run sub --all-files"), [("npx tsc --noEmit", "web")])
        self.assertIsNone(self.hooks("pre-commit run ${{ matrix.hook }}"))

    def test_the_action_passes_its_env_skip(self):
        step = ("      - uses: j178/prek-action@v1\n        env:\n          SKIP: types\n")
        got = adapters._steps(step.splitlines())
        self.assertIn(("SKIP=types prek run --all-files", None), got)

    def test_paths_leave_out_an_excluded_directory(self):
        listed = {"a/x.py", "a/gen/y.py", "a/z/w.py", "b.py"}
        self.assertEqual(sorted(adapters._hook_paths(listed, None, ["^a/gen/"])), ["a/x.py", "a/z", "b.py"])
        self.assertIsNone(adapters._hook_paths(listed, "^a/(?!gen/)", []))


class RecursiveRunnerTest(unittest.TestCase):
    WS: ClassVar[dict] = {"package.json": json.dumps({"name": "r", "private": True, "workspaces": ["packages/*"],
                                      "scripts": {"typecheck": "lage typecheck"}}),
          "packages/a/package.json": json.dumps({"name": "a", "scripts": {"typecheck": "tsc -b"}})}

    def test_lage_runs_each_package_script(self):
        repo = make_repo(self.WS, git=False)
        got = adapters.task_runs(repo, set(list_files(repo)), "lage typecheck", None)
        self.assertEqual(got, [("tsc -b", "packages/a")])

    def test_pnpm_parallel_is_recursive(self):
        files = {**self.WS, "pnpm-workspace.yaml": "packages:\n  - packages/*\n"}
        repo = make_repo(files, git=False)
        got = adapters.task_runs(repo, set(list_files(repo)), "pnpm run --parallel typecheck", None)
        self.assertEqual(got, [("tsc -b", "packages/a")])

    def test_bun_test_is_buns_runner_not_the_test_script(self):
        repo = make_repo({"package.json": json.dumps({"name": "a", "scripts": {"test": "node --test"}})}, git=False)
        self.assertIsNone(adapters.task_runs(repo, set(list_files(repo)), "bun test", None))

    def test_cargo_run_is_read_as_its_build(self):
        self.assertEqual(adapters.tool_at("cargo run -p xtask -- ci", "cargo build"), ["cargo", "build", "-p", "xtask"])
        self.assertTrue(adapters.runs_any("cargo run --release\n", ["cargo build"]))


class TagPushTest(unittest.TestCase):
    def test_a_tag_push_does_not_widen_a_pull_request_path_filter(self):
        on = "\n  pull_request:\n    paths: ['other/**']\n  push:\n    tags: ['v*']\n"
        self.assertEqual(typing({".github/workflows/ci.yml": wf(runs("mypy ."), on=on)}), "fail")
        on = "\n  pull_request:\n    paths: ['other/**']\n  push:\n    branches: [main]\n"
        self.assertEqual(typing({".github/workflows/ci.yml": wf(runs("mypy ."), on=on)}), "pass")


if __name__ == "__main__":
    unittest.main()
