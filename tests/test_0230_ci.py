"""CI reading."""
import unittest

from slopdr import adapters
from tests.test_closed_world import checks

MATRIX = """on: [push, pull_request]
jobs:
  types:
    runs-on: x
    strategy:
      matrix:
        package:
          [
            "./pkgs/alpha",
            "./pkgs/beta",
          ]
    steps:
      - run: poe --directory ${{ matrix.package }} mypy
        working-directory: ./py
"""

POE = ("[tool.poe]\ninclude = \"../../shared.toml\"\n[tool.poe.tasks]\nsteps.default_item_type = \"cmd\"\n"
       "steps.sequence = [\"mypy src\"]\n")
SHARED = "[tool.poe.tasks]\nmypy = \"mypy src\"\n"


def pkg(name):
    return {f"py/pkgs/{name}/pyproject.toml": "[project]\nname = \"" + name + "\"\n[tool.poe.tasks]\nmypy = \"mypy src\"\n",
            f"py/pkgs/{name}/src/{name}/m.py": "x = 1\n"}


COMPS = [{"name": n, "paths": [f"py/pkgs/{n}/**"], "stack": "python"} for n in ("alpha", "beta", "gamma")]


class MatrixRunTest(unittest.TestCase):
    def test_run_expands_per_matrix_value(self):
        runs = adapters.parse_workflow(MATRIX)["runs"]
        self.assertEqual(runs, [("poe --directory ./pkgs/alpha mypy", "./py"),
                                ("poe --directory ./pkgs/beta mypy", "./py")])
        self.assertEqual(adapters.shown(runs[0][0]),
                         "`poe --directory ${{ matrix.package }} mypy` (with matrix.package = ./pkgs/alpha)")

    def test_exclude_removes_rows_and_include_adds(self):
        wf = ("on: push\njobs:\n  j:\n    strategy:\n      matrix:\n        p: [a, b]\n        os: [l, w]\n"
              "        exclude:\n          - p: b\n            os: w\n        include:\n          - p: c\n            os: l\n"
              "    steps:\n      - run: make -C ${{ matrix.p }}-${{ matrix.os }}\n")
        cmds = [c for c, _ in adapters.parse_workflow(wf)["runs"]]
        self.assertEqual(cmds, ["make -C a-l", "make -C a-w", "make -C b-l", "make -C c-l"])
        # a row that lacks a key the command uses: left as written
        lacking = wf.replace("            os: l\n", "")
        self.assertEqual([c for c, _ in adapters.parse_workflow(lacking)["runs"]],
                         ["make -C ${{ matrix.p }}-${{ matrix.os }}"])

    def test_unresolved_stays_as_written(self):
        wf = MATRIX.replace('"./pkgs/beta",', '"./pkgs/beta",\n          ]\n        x: [${{ fromJSON(y) }}')
        self.assertIn(("poe --directory ${{ matrix.package }} mypy", "./py"), adapters.parse_workflow(wf)["runs"])

    def test_only_the_matrix_packages_are_type_checked(self):
        files = {**pkg("alpha"), **pkg("beta"), **pkg("gamma"), ".github/workflows/ci.yml": MATRIX,
                 "py/pyproject.toml": "[tool.mypy]\nstrict = true\n"}
        for name, want in (("alpha", "pass"), ("beta", "pass"), ("gamma", "fail")):
            got = checks(files, name, COMPS)["l2.typechecker_in_ci"]
            self.assertEqual(got["result"], want, (name, got["detail"]))

    def test_poe_include_and_cmd_sequence(self):
        files = {"py/pkgs/alpha/pyproject.toml": POE, "py/shared.toml": SHARED}
        repo_files = set(files)
        from tests.helpers import make_repo
        repo = make_repo(files, git=False)
        self.assertEqual(adapters._poe(repo, repo_files, ["poe", "-C", "py/pkgs/alpha", "mypy"], None),
                         [("mypy src", "py/pkgs/alpha")])
        self.assertEqual(adapters._poe(repo, repo_files, ["poe", "-C", "py/pkgs/alpha", "steps"], None),
                         [("mypy src", "py/pkgs/alpha")])


DOCKER = """on: [push, pull_request]
jobs:
  t:
    runs-on: x
    steps:
      - uses: docker://example.test/runner:v1
        with:
          args: npm run test -- --coverage
      - uses: docker://example.test/runner:v1
        with:
          args: sh -c "HOME=/root npm run e2e" # a comment
      - uses: docker://example.test/tool:v2
        with:
          entrypoint: pytest
          args: -q tests
"""


class DockerStepTest(unittest.TestCase):
    def test_args_are_the_command(self):
        runs = adapters.parse_workflow(DOCKER)["runs"]
        for want in ("npm run test -- --coverage", 'sh -c "HOME=/root npm run e2e"', "pytest -q tests"):
            self.assertIn((want, None), runs)

    def test_verify_in_ci_passes(self):
        files = {"package.json": '{"scripts": {"test": "vitest run"}}', "src/a.test.ts": "x\n",
                 "tsconfig.json": "{}", ".github/workflows/ci.yml": DOCKER}
        got = checks(files)["l3.verify_in_ci"]
        self.assertEqual(got["result"], "pass", got["detail"])


BOT = """#!/usr/bin/env python3
import json, os, re, subprocess, sys
import yaml

PAT = re.compile(r"x")


def gh(*args):
    return subprocess.run(["gh", *args], capture_output=True, text=True, check=True).stdout


try:
    print(json.loads(gh("api", "repos/o/r")), yaml.safe_load(os.environ.get("X", "")))
except subprocess.SubprocessError:
    sys.exit(1)
"""


class InertPythonScriptTest(unittest.TestCase):
    def test_harmless(self):
        self.assertTrue(adapters._py_harmless(BOT))
        for change in (('["gh", *args]', "list(args)"), ('["gh", *args]', '["python", "-m", "pytest"]'),
                       ("import yaml", "import pytest"), ("import yaml", "from . import helpers"),
                       ("import yaml", "import helpers"), ("import yaml", "from os import system"),
                       ("import yaml", "import subprocess as sp"), ("PAT = re.compile", "PAT = eval"),
                       ("PAT = re.compile(r\"x\")", "PAT = os.popen('make')"),
                       ("PAT = re.compile(r\"x\")", "PAT = subprocess.run")):
            self.assertFalse(adapters._py_harmless(BOT.replace(*change), frozenset({"helpers"})), change)

    def test_a_heredoc_without_its_indentation_reads_by_text(self):
        self.assertTrue(adapters._py_harmless("import os\nif os.environ:\nprint(1)\n"))
        self.assertFalse(adapters._py_harmless("import subprocess\nif x:\nsubprocess.run(['gh'])\n"))

    def test_ci_running_it_runs_no_tests(self):
        wf = "on: [push, pull_request]\njobs:\n  j:\n    runs-on: x\n    steps:\n      - run: python bin/bot.py\n"
        files = {"bin/bot.py": BOT, "tests/test_a.py": "def test_a():\n    pass\n", ".github/workflows/ci.yml": wf}
        got = checks(files)["l3.verify_in_ci"]
        self.assertEqual(got["result"], "fail", got["detail"])
        got = checks({**files, "bin/bot.py": BOT.replace('["gh", *args]', "list(args)")})["l3.verify_in_ci"]
        self.assertEqual(got["result"], "unknown", got["detail"])


def crate(name, deps=""):
    return {f"ws/crates/{name}/Cargo.toml": f'[package]\nname = "{name}"\n[dependencies]\n{deps}',
            f"ws/crates/{name}/src/lib.rs": "pub fn f() {}\n#[test]\nfn t() {}\n"}  # a crate needs a test


CARGO = {"ws/Cargo.toml": '[workspace]\nmembers = ["crates/*"]\n[workspace.dependencies]\nbase = { path = "crates/base" }\n',
         **crate("app", "base = { workspace = true }\n"), **crate("base"), **crate("other"),
         "ws/tests/it.rs": "#[test]\nfn t() {}\n", "solo/Cargo.toml": '[package]\nname = "solo"\n',
         "solo/src/main.rs": "fn main() {}\n#[test]\nfn t() {}\n"}
RUST = [{"name": n, "paths": [f"ws/crates/{n}/**"], "stack": "generic"} for n in ("app", "base", "other")] + [
    {"name": "wstests", "paths": ["ws/tests/**"], "stack": "generic"},
    {"name": "solo", "paths": ["solo/**"], "stack": "generic"},
    {"name": "root", "paths": ["a.py", "pyproject.toml"], "stack": "python"}]


def rust_job(*commands):
    return "on: [push, pull_request]\njobs:\n  j:\n    runs-on: x\n    steps:\n" + "".join(
        f"      - run: {c}\n" for c in commands)


class CargoScopeTest(unittest.TestCase):
    def results(self, check, *commands):
        files = {**CARGO, ".github/workflows/ci.yml": rust_job(*commands)}
        return {n: checks(files, n, RUST)[check]["result"] for n in ("app", "base", "other", "solo")}

    def test_package_flag_tests_only_that_crate(self):
        self.assertEqual(self.results("l3.verify_in_ci", "cd ws && cargo test -p app"),
                         {"app": "pass", "base": "fail", "other": "fail", "solo": "fail"})

    def test_check_builds_path_dependencies(self):
        got = self.results("l2.typechecker_in_ci", "cargo check --manifest-path ws/crates/app/Cargo.toml")
        self.assertEqual(got, {"app": "pass", "base": "pass", "other": "fail", "solo": "fail"})

    def test_workspace_and_virtual_manifest_build_every_member(self):
        for cmd in ("cargo clippy --manifest-path ws/Cargo.toml", "cargo check --manifest-path ws/Cargo.toml --workspace"):
            got = self.results("l2.typechecker_in_ci", cmd)
            self.assertEqual(got, {"app": "pass", "base": "pass", "other": "pass", "solo": "fail"}, cmd)

    def test_nextest_is_a_test_runner(self):
        got = self.results("l3.verify_in_ci", "cargo nextest run --manifest-path solo/Cargo.toml")
        self.assertEqual(got, {"app": "fail", "base": "fail", "other": "fail", "solo": "pass"})

    def test_files_outside_every_crate_have_no_type_checker(self):
        files = {**CARGO, ".github/workflows/ci.yml": rust_job("cargo check --manifest-path ws/Cargo.toml")}
        got = checks(files, "wstests", RUST)
        self.assertEqual(got["l2.typechecker_configured"]["result"], "fail", got["l2.typechecker_configured"]["detail"])
        self.assertEqual(checks(files, "app", RUST)["l2.typechecker_configured"]["result"], "pass")


SHELL = [{"name": "shell", "paths": ["scripts/**"], "stack": "generic"},
         {"name": "gosrv", "paths": ["srv/**"], "stack": "generic"},
         {"name": "root", "paths": ["a.py", "pyproject.toml"], "stack": "python"}]
SH_FILES = {"scripts/a.sh": "#!/bin/sh\necho hi\n", "srv/go.mod": "module x\n", "srv/main.go": "package main\n",
            "srv/run.sh": "#!/bin/sh\n"}
MAKEFILE = ("IMAGE ?= example.test/shellcheck:v1 # renovate: datasource=docker\n"
            "lint-shell:\n\t@IMAGE=$(IMAGE) RT=$(shell hash docker && echo docker || echo podman) ./tools/lint.sh x\n")
LINT_SH = "#!/bin/bash\nset -e\nexec shellcheck \"$@\"\n"


class ShellcheckTest(unittest.TestCase):
    def linter(self, files, name="shell"):
        got = checks({**SH_FILES, **files}, name, SHELL)
        return got["l2.linter_configured"]["result"], got["l2.linter_in_ci"]["result"]

    def test_direct_run_is_the_shell_linter(self):
        wf = rust_job("shellcheck scripts/*.sh")
        self.assertEqual(self.linter({".github/workflows/ci.yml": wf}), ("pass", "pass"))

    def test_through_a_make_target_and_script(self):
        files = {".github/workflows/ci.yml": rust_job("make lint-shell"), "Makefile": MAKEFILE, "tools/lint.sh": LINT_SH}
        self.assertEqual(self.linter(files), ("pass", "pass"))
        self.assertEqual(adapters.make_rules(MAKEFILE)["lint-shell"][1][0][:33], "IMAGE=example.test/shellcheck:v1 ")
        self.assertEqual(adapters.script_path("A=$(x && y) B=1 ./tools/lint.sh x"), "./tools/lint.sh")

    def test_not_the_linter_of_a_go_component(self):
        got = checks({**SH_FILES, ".github/workflows/ci.yml": rust_job("shellcheck srv/run.sh")}, "gosrv", SHELL)
        self.assertNotIn("shellcheck", got["l2.linter_configured"]["detail"])


class VacuousCheckTest(unittest.TestCase):
    def found(self, *commands):
        from tests.helpers import make_repo
        files = {"package.json": '{"scripts": {"format": "prettier --write .", "fmt-check": "prettier --check ."}}',
                 ".github/workflows/fmt.yml": rust_job(*commands)}
        repo = make_repo(files)
        return adapters.vacuous_checks(repo, sorted(files))

    def test_a_fix_before_the_check_makes_it_vacuous(self):
        self.assertEqual(self.found("pnpm install", "pnpm run format", "pnpm run fmt-check"),
                         [("fmt.yml", "pnpm run fmt-check", "pnpm run format")])

    def test_a_check_alone_or_first_is_not(self):
        self.assertEqual(self.found("pnpm run fmt-check"), [])
        self.assertEqual(self.found("pnpm run fmt-check", "pnpm run format"), [])
        self.assertEqual(self.found("prettier . > out.txt", "prettier --check ."), [])  # prints, does not write


class UnknownReasonTest(unittest.TestCase):
    def test_deciding_commands_first_then_a_count(self):
        opaque = [("ci.yml", f"./setup-{n}", 0) for n in range(6)] + [("far.yml", "./tools/eslint", 2),
                                                                     ("ci.yml", "bun scripts/x.ts lint", 1)]
        got = adapters.opaque_reason(opaque, "linter")
        self.assertIn("(ci.yml: `bun scripts/x.ts lint`; far.yml: `./tools/eslint`; ci.yml: `./setup-0`; "
                      "and 5 other steps that name no check)", got)


if __name__ == "__main__":
    unittest.main()


class GoPatternTest(unittest.TestCase):
    def test_package_patterns_narrow_reach(self):
        files = ["a/x.go", "a/x_test.go", "b/y.go", "b/y_test.go", "go.mod"]
        reach = adapters.command_reaches
        self.assertTrue(reach("go test ./a/...", None, "go test", ["a/x_test.go"], files))
        self.assertFalse(reach("go test ./a/...", None, "go test", ["b/y_test.go"], files))
        self.assertTrue(reach("go test -run TestX ./...", None, "go test", ["b/y_test.go"], files))
        self.assertTrue(reach("go vet $(go list ./...)", None, "go vet", ["b/y.go"], files))

    def test_make_variable_comment_is_dropped(self):
        # Q2's case: `PKG ?= a/b@v1 # note` is `a/b@v1`
        self.assertEqual(adapters.make_rules("PKG ?= a/b@v1 # note\nlint:\n\tgo run $(PKG) run\n")["lint"][1],
                         ["go run a/b@v1 run"])
