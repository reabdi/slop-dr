"""Judged-round fixes: a lint config that does not reach a nested Go module, tests of sibling folders, type checks
and linters run without a config file of their own (a declaration build, a pre-commit hook, a script, Gradle), and
mypy strict set per module."""
import json
import unittest

from slopdr import audit
from tests.helpers import make_repo
from tests.test_0360_e1 import GOLANGCI


def run(files, comps, name):
    files = {**files, ".slop-dr/config.json": json.dumps({"version": 1, "components": comps})}
    result = audit.run_audit(make_repo(files), write=False)
    comp = next(c for c in result["components"] if c["name"] == name)
    return {c["id"]: c for c in comp["checks"]}


def workflow(steps, job_extra=""):
    return ("on: [push, pull_request]\njobs:\n  a:\n    runs-on: x\n" + job_extra + "    steps:\n"
            + "".join(f"      - run: {s}\n" for s in steps))


GO_COMPS = [{"name": "root", "stack": "go", "paths": ["**"]}, {"name": "tool", "stack": "go", "paths": ["tool/**"]}]


def go_files(ci):
    return {"go.mod": "module example.com/x\n\ngo 1.22\n", "main.go": "package main\n\nfunc main() {}\n",
            "tool/go.mod": "module example.com/x/tool\n\ngo 1.22\n", "tool/main.go": "package main\n\nfunc main() {}\n",
            ".golangci.yml": GOLANGCI, "Makefile": "lint:\n\tgolangci-lint run\n", ".github/workflows/ci.yml": ci}


class NestedGoModuleTest(unittest.TestCase):
    """The root golangci-lint config's rules do not count for a nested Go module no lint run reaches."""

    def test_no_gating_golangci_run_leaves_the_nested_module_unknown(self):
        got = run(go_files(workflow(["go test ./..."])), GO_COMPS, "tool")
        for cid in ("l1.banned_api_list", "l2.custom_rules_present"):
            self.assertEqual(got[cid]["result"], "unknown", cid)
            self.assertIn("nested go.mod", got[cid]["detail"])

    def test_an_advisory_run_at_the_root_does_not_reach_it(self):
        ci = ("on: [push, pull_request]\njobs:\n  t:\n    runs-on: x\n    steps:\n      - run: go test ./...\n"
              "  lint:\n    runs-on: x\n    continue-on-error: true\n    steps:\n"
              "      - uses: golangci/golangci-lint-action@v8\n")
        self.assertNotEqual(run(go_files(ci), GO_COMPS, "tool")["l1.banned_api_list"]["result"], "pass")

    def test_the_root_module_and_a_run_in_the_nested_one_keep_the_credit(self):
        self.assertEqual(run(go_files(workflow(["go test ./..."])), GO_COMPS, "root")["l1.banned_api_list"]["result"],
                         "pass")
        ci = workflow(["cd tool && golangci-lint run ./..."])
        self.assertEqual(run(go_files(ci), GO_COMPS, "tool")["l1.banned_api_list"]["result"], "pass")


if __name__ == "__main__":
    unittest.main()


PY_COMPS = [{"name": "core", "stack": "python", "kind": "library", "paths": ["lib/core/**"]},
            {"name": "app", "stack": "python", "kind": "library", "paths": ["apps/one/**"]}]
PY_TREE = {"lib/core/pyproject.toml": "[project]\nname = \"core\"\n", "lib/core/src/core/__init__.py": "",
           "lib/core/tests/test_core.py": "def test_core():\n    assert True\n",
           "apps/one/pyproject.toml": "[project]\nname = \"one\"\n", "apps/one/one.py": "x = 1\n",
           "apps/one/tests/test_one.py": "def test_one():\n    assert True\n"}


def matrix_ci(workdir):
    return ("on: [push, pull_request]\njobs:\n  dirs:\n    runs-on: x\n    outputs:\n      dirs: ${{ steps.s.outputs.dirs }}\n"
            "    steps:\n      - id: s\n        run: echo \"dirs=$(ls -d apps/*/ | jq -R -s -c 'split(\\\"\\\\n\\\")')\" >> \"$GITHUB_OUTPUT\"\n"
            "  test:\n    needs: dirs\n    runs-on: x\n    strategy:\n      matrix:\n"
            "        dir: ${{ fromJson(needs.dirs.outputs.dirs) }}\n    steps:\n"
            f"      - working-directory: {workdir}\n        run: pytest -v tests/\n")


class UnplacedTestRunTest(unittest.TestCase):
    """A test run in a working directory the audit cannot place (a matrix built at run time) is no evidence that a
    given component's tests run: unknown, not pass."""

    def test_a_run_time_matrix_directory_is_unknown(self):
        got = run({**PY_TREE, ".github/workflows/ci.yml": matrix_ci("${{ matrix.dir }}")}, PY_COMPS, "core")
        self.assertEqual(got["l3.verify_in_ci"]["result"], "unknown", got["l3.verify_in_ci"]["detail"])

    def test_a_known_directory_and_the_workspace_still_count(self):
        got = run({**PY_TREE, ".github/workflows/ci.yml": matrix_ci("lib/core")}, PY_COMPS, "core")
        self.assertEqual(got["l3.verify_in_ci"]["result"], "pass")
        ci = workflow(["cd lib/core && pytest tests"]).replace("    steps:\n", "    steps:\n      - working-directory: "
                                                               "${{ github.workspace }}\n        run: pytest lib/core\n")
        self.assertEqual(run({**PY_TREE, ".github/workflows/ci.yml": ci}, PY_COMPS, "core")["l3.verify_in_ci"]["result"],
                         "pass")

    def test_a_pytest_path_outside_the_file_list_runs_none_of_its_tests(self):
        files = {**PY_TREE, "docs/t/test_docs.py": "def test_d():\n    assert True\n",
                 ".github/workflows/ci.yml": workflow(["python -m pytest docs/t/test_docs.py"])}
        comps = PY_COMPS + [{"name": "docs", "stack": "python", "paths": ["docs/**"]}]
        config = {"version": 1, "components": comps, "exclude": ["docs/**"]}
        result = audit.run_audit(make_repo({**files, ".slop-dr/config.json": json.dumps(config)}), write=False)
        core = next(c for c in result["components"] if c["name"] == "core")
        got = next(c for c in core["checks"] if c["id"] == "l3.verify_in_ci")
        self.assertNotEqual(got["result"], "pass", got["detail"])


def ts_monorepo(build, ci="pnpm run build"):
    pkg = {"name": "@x/plugin", "scripts": {"build": build}, "devDependencies": {"typescript": "^5.6.0"}}
    return {"package.json": json.dumps({"name": "root", "private": True,
                                        "scripts": {"build": "turbo build --filter=!./playgrounds/*"}}),
            "pnpm-workspace.yaml": "packages:\n  - 'packages/*'\n", "turbo.json": '{"tasks": {"build": {}}}',
            "packages/plugin/package.json": json.dumps(pkg),
            "packages/plugin/tsconfig.json": json.dumps({"compilerOptions": {"strict": True}}),
            "packages/plugin/tsup.config.ts": "import { defineConfig } from 'tsup'\n\nexport default defineConfig({\n"
                                              "  format: ['esm'],\n  dts: true,\n  entry: ['src/index.ts'],\n})\n",
            "packages/plugin/src/index.ts": "export const a: number = 1\n",
            ".github/workflows/ci.yml": workflow([ci])}


TS_COMPS = [{"name": "plugin", "stack": "typescript", "kind": "library", "paths": ["packages/plugin/**"]}]


class DeclarationBuildTest(unittest.TestCase):
    """A package build through a monorepo runner that emits declarations type-checks the package."""

    def test_tsup_node_with_dts_through_turbo(self):
        got = run(ts_monorepo("tsup-node"), TS_COMPS, "plugin")["l2.typechecker_in_ci"]
        self.assertEqual(got["result"], "pass", got["detail"])

    def test_tsc_in_the_build_script_through_a_pnpm_filter(self):
        got = run(ts_monorepo("tsc -p tsconfig.json", "pnpm --filter @x/plugin run build"), TS_COMPS,
                  "plugin")["l2.typechecker_in_ci"]
        self.assertEqual(got["result"], "pass", got["detail"])

    def test_without_dts_it_checks_nothing(self):
        files = ts_monorepo("tsup-node")
        files["packages/plugin/tsup.config.ts"] = files["packages/plugin/tsup.config.ts"].replace("  dts: true,\n", "")
        self.assertNotEqual(run(files, TS_COMPS, "plugin")["l2.typechecker_in_ci"]["result"], "pass")


def mypy_project(module):
    return {"pyproject.toml": "[project]\nname = \"Acme-Lib\"\n\n[tool.mypy]\nmypy_path = \"src\"\n\n"
                              f"[[tool.mypy.overrides]]\nmodule = [\"{module}\"]\nstrict = true\n",
            "src/acme_lib/__init__.py": "", "src/acme_lib/core.py": "def f(x: int) -> int:\n    return x\n",
            "tests/test_core.py": "def test_f():\n    assert True\n", "examples/demo.py": "print(1)\n",
            ".github/workflows/ci.yml": workflow(["mypy src/acme_lib"])}


ROOT = [{"name": "root", "stack": "python", "kind": "library", "paths": ["**"]}]


class OverrideStrictPackageTest(unittest.TestCase):
    """mypy `strict = true` in an override covering the project's own package is strict for the component."""

    def test_an_override_over_the_package_is_strict(self):
        got = run(mypy_project("acme_lib.*"), ROOT, "root")["l2.typechecker_strict"]
        self.assertEqual(got["result"], "pass", got["detail"])
        self.assertIn("acme_lib", got["detail"])

    def test_an_override_over_part_of_the_package_is_not(self):
        got = run(mypy_project("acme_lib.core"), ROOT, "root")["l2.typechecker_strict"]
        self.assertEqual(got["result"], "fail", got["detail"])


MYPY_HOOK = ("repos:\n  - repo: https://github.com/pre-commit/mirrors-mypy\n    rev: v1.8.0\n    hooks:\n"
             "      - id: mypy\n        args: [--ignore-missing-imports]\n        exclude: ^tests/\n")
NO_CONFIG = {"pyproject.toml": "[project]\nname = \"acme\"\n\n[tool.ruff]\nline-length = 100\n",
             "acme/__init__.py": "", "acme/core.py": "x = 1\n", "tests/test_core.py": "def test_a():\n    assert True\n"}


class TypeCheckerWithoutConfigTest(unittest.TestCase):
    """mypy run with no config section of its own (a pre-commit hook, a CI step) is a configured type checker; a CI
    run that cannot fail is still no type check in CI."""

    def test_a_pre_commit_mypy_hook_configures_it(self):
        files = {**NO_CONFIG, ".pre-commit-config.yaml": MYPY_HOOK, ".github/workflows/ci.yml": workflow(["pytest"])}
        got = run(files, ROOT, "root")
        self.assertEqual(got["l2.typechecker_configured"]["result"], "pass", got["l2.typechecker_configured"]["detail"])
        self.assertIn("pre-commit", got["l2.typechecker_configured"]["detail"])
        self.assertNotEqual(got["l2.typechecker_in_ci"]["result"], "pass")

    def test_a_hook_that_leaves_the_component_out_does_not(self):
        hook = MYPY_HOOK.replace("exclude: ^tests/", "files: ^docs/")
        files = {**NO_CONFIG, ".pre-commit-config.yaml": hook, ".github/workflows/ci.yml": workflow(["pytest"])}
        self.assertEqual(run(files, ROOT, "root")["l2.typechecker_configured"]["result"], "fail")

    def test_a_ci_run_that_cannot_fail_configures_it_but_does_not_gate(self):
        files = {**NO_CONFIG, ".github/workflows/ci.yml": workflow(["mypy acme/ --ignore-missing-imports || true"])}
        got = run(files, ROOT, "root")
        self.assertEqual(got["l2.typechecker_configured"]["result"], "pass", got["l2.typechecker_configured"]["detail"])
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "fail", got["l2.typechecker_in_ci"]["detail"])
        self.assertNotEqual(got["l2.typechecker_strict"]["result"], "pass")


RULE_SCRIPT = '''import pathlib
import re
import sys

BAD = re.compile(r"\\bstd::process::exit\\(")


def main() -> int:
    root = pathlib.Path(sys.argv[1])
    found = 0
    for path in sorted(root.rglob("*.rs")):
        for no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if BAD.search(line):
                print(f"{path}:{no}: exit from a library")
                found += 1
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
'''
LOCAL_HOOK = ("repos:\n  - repo: local\n    hooks:\n      - id: no-exit\n        name: no exit\n"
              "        entry: python tools/no_exit.py crates\n        language: system\n        types: [rust]\n"
              "        pass_filenames: false\n")
RUST = {"Cargo.toml": "[workspace]\nmembers = [\"crates/*\"]\n",
        "crates/a/Cargo.toml": "[package]\nname = \"a\"\nversion = \"0.1.0\"\n",
        "crates/a/src/lib.rs": "pub fn f() -> i32 {\n    1\n}\n", "tools/no_exit.py": RULE_SCRIPT,
        ".pre-commit-config.yaml": LOCAL_HOOK}
CRATES = [{"name": "crates", "stack": "generic", "paths": ["crates/**"]}]


class LocalHookRuleTest(unittest.TestCase):
    """The repo's own lint script, run as a `repo: local` pre-commit hook that CI runs, is a project rule."""

    def test_a_local_hook_ci_runs(self):
        files = {**RUST, ".github/workflows/ci.yml": workflow(["pre-commit run --all-files --hook-stage manual"])}
        got = run(files, CRATES, "crates")["l2.custom_rules_present"]
        self.assertEqual(got["result"], "pass", got["detail"])

    def test_not_when_ci_never_runs_pre_commit_or_the_script_fails_on_nothing(self):
        files = {**RUST, ".github/workflows/ci.yml": workflow(["cargo test"])}
        self.assertNotEqual(run(files, CRATES, "crates")["l2.custom_rules_present"]["result"], "pass")
        files = {**RUST, "tools/no_exit.py": RULE_SCRIPT.replace("return 1 if found else 0", "return 0"),
                 ".github/workflows/ci.yml": workflow(["pre-commit run --all-files"])}
        self.assertNotEqual(run(files, CRATES, "crates")["l2.custom_rules_present"]["result"], "pass")


SHELL = {"scripts/lint/run.sh": "#!/bin/bash\nset -eu\nfind ./scripts -type f -print0 | xargs -0 shellcheck -x\n",
         "scripts/lint/other.sh": "#!/bin/bash\necho hi\n"}
SHELL_COMP = [{"name": "shell", "stack": "generic", "paths": ["scripts/lint/*.sh"]}]


class ShellcheckFromScriptTest(unittest.TestCase):
    """shellcheck run over the component's scripts by a script CI calls is its linter."""

    def test_a_script_ci_calls(self):
        got = run({**SHELL, ".github/workflows/ci.yml": workflow(["./scripts/lint/run.sh"])}, SHELL_COMP, "shell")
        self.assertEqual(got["l2.linter_configured"]["result"], "pass", got["l2.linter_configured"]["detail"])
        self.assertIn("shellcheck", got["l2.linter_configured"]["detail"])

    def test_not_over_another_folder(self):
        files = {**SHELL, "scripts/lint/run.sh": SHELL["scripts/lint/run.sh"].replace("./scripts", "./docs"),
                 "docs/x.sh": "echo\n", ".github/workflows/ci.yml": workflow(["./scripts/lint/run.sh"])}
        self.assertNotEqual(run(files, SHELL_COMP, "shell")["l2.linter_configured"]["result"], "pass")

    def test_the_script_step_runs_it_in_ci(self):
        got = run({**SHELL, ".github/workflows/ci.yml": workflow(["./scripts/lint/run.sh"])}, SHELL_COMP, "shell")
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass", got["l2.linter_in_ci"]["detail"])


ANDROID = {"android/settings.gradle.kts": "include(\":app\")\n",
           "android/build.gradle.kts": "plugins {\n    alias(libs.plugins.android.application) apply false\n}\n",
           "android/gradle/libs.versions.toml": "[plugins]\nandroid-application = { id = \"com.android.application\" }\n",
           "android/app/build.gradle.kts": "plugins {\n    id(\"com.android.application\")\n}\n\nandroid {\n}\n",
           "android/app/src/main/java/x/Main.kt": "package x\n\nfun main() {}\n"}
ANDROID_COMP = [{"name": "android", "stack": "generic", "paths": ["android/**"]}]


def gradle_ci(tasks):
    return ("on: [push, pull_request]\njobs:\n  a:\n    runs-on: x\n    steps:\n      - working-directory: android\n"
            f"        run: ./gradlew --no-daemon {tasks}\n")


class AndroidLintTest(unittest.TestCase):
    """CI running a Gradle `lint*` task over an Android module runs Android Lint: a linter with no config file."""

    def test_a_lint_task_ci_runs(self):
        got = run({**ANDROID, ".github/workflows/ci.yml": gradle_ci("testDebugUnitTest lintRelease")}, ANDROID_COMP,
                  "android")
        self.assertEqual(got["l2.linter_configured"]["result"], "pass", got["l2.linter_configured"]["detail"])
        self.assertIn("Android Lint", got["l2.linter_configured"]["detail"])
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass", got["l2.linter_in_ci"]["detail"])

    def test_no_lint_task_or_one_told_not_to_fail(self):
        got = run({**ANDROID, ".github/workflows/ci.yml": gradle_ci("assembleRelease lintFix")}, ANDROID_COMP, "android")
        self.assertNotEqual(got["l2.linter_configured"]["result"], "pass")
        files = {**ANDROID, ".github/workflows/ci.yml": gradle_ci("lint"),
                 "android/app/build.gradle.kts": ANDROID["android/app/build.gradle.kts"].replace(
                     "android {\n", "android {\n    lint {\n        abortOnError = false\n    }\n")}
        self.assertNotEqual(run(files, ANDROID_COMP, "android")["l2.linter_in_ci"]["result"], "pass")
