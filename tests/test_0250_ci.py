"""CI reading."""
import unittest

from slopdr import adapters
from tests.helpers import make_repo
from tests.test_closed_world import checks, job

CIRCLE = """version: 2.1
jobs:
  backend:
    docker:
      - image: cimg/python:3.14
    steps:
      - checkout
      - run: pip install uv
      - run: ruff check .
      - run:
          name: Types
          command: |
            export X=1
            mypy .
      - run:
          command: python -m http.server
          background: true
  nightly:
    steps:
      - run: pytest
workflows:
  version: 2
  test:
    jobs:
      - backend
  nightly:
    jobs:
      - nightly
    triggers:
      - schedule:
          cron: '0 0 * * *'
"""


class CircleCITest(unittest.TestCase):
    """CircleCI jobs' `run:` steps read like workflow steps."""

    def test_run_steps_of_a_push_workflow_are_read(self):
        wf = adapters.parse_circleci(CIRCLE)
        cmds = [c for c, _ in wf["runs"]]
        self.assertIn("ruff check .", cmds)
        self.assertIn("mypy .", cmds)
        self.assertNotIn("python -m http.server", cmds)  # a background step cannot fail the job
        self.assertNotIn("pytest", cmds)  # a scheduled workflow gates no change

    def test_a_filtered_job_is_not_read(self):
        text = CIRCLE.replace("      - backend\n", "      - backend:\n          filters:\n            branches:\n"
                                                   "              only: main\n")
        self.assertEqual(adapters.parse_circleci(text)["runs"], [])

    def test_the_audit_credits_circleci(self):
        files = {".circleci/config.yml": CIRCLE}
        got = checks(files)
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass")
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass")
        self.assertIn(".circleci/config.yml", got["l2.linter_in_ci"]["detail"])
        self.assertNotEqual(got["l3.verify_in_ci"]["result"], "pass")


NOXFILE = """import nox


@nox.session
def lint(session):
    session.install("ruff")
    with session.cd("."):
        session.run("ruff", "check")


@nox.session
@nox.session(name="rust-noclippy")
def rust(session):
    session.run("cargo", "fmt", "--check", external=True)
    if session.name != "rust-noclippy":
        session.run("cargo", "clippy", "--", "-D", "warnings", external=True)
    session.run("cargo", "test", *session.posargs, external=True)


@nox.session(default=False)
def extra(session):
    session.run("cargo", "clippy", external=True)
"""
RUST = [{"name": "rust", "paths": ["src/**", "Cargo.toml"], "stack": "generic"}]
CRATE = {"Cargo.toml": "[package]\nname = \"x\"\nversion = \"0.1.0\"\n", "src/lib.rs": "pub fn a() {}\n",
         "noxfile.py": NOXFILE}


def rust_ci(cmd):
    return {**CRATE, ".github/workflows/ci.yml": "on: [push]\njobs:\n  j:\n    runs-on: x\n    steps:\n"
                                                  f"      - run: {cmd}\n"}


class NoxEveryStackTest(unittest.TestCase):
    """The nox sessions CI runs feed every stack's run reading."""

    def test_a_session_ci_runs_credits_clippy(self):
        got = checks(rust_ci("nox -s rust"), "rust", RUST)
        self.assertEqual(got["l2.linter_configured"]["result"], "pass", got["l2.linter_configured"]["detail"])
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass")

    def test_a_session_whose_name_skips_clippy_runs_none(self):
        got = checks(rust_ci("nox -s rust-noclippy"), "rust", RUST)
        self.assertNotEqual(got["l2.linter_in_ci"]["result"], "pass")

    def test_another_session_or_an_install_runs_no_clippy(self):
        for cmd in ("nox -s lint", "nox --install-only -s rust", "nox -l"):
            got = checks(rust_ci(cmd), "rust", RUST)
            self.assertNotEqual(got["l2.linter_in_ci"]["result"], "pass", cmd)

    def test_the_session_from_the_environment_is_read(self):
        files = rust_ci("nox --no-install -- --color=yes")
        files[".github/workflows/ci.yml"] += "        env:\n          NOXSESSION: rust\n"
        self.assertEqual(checks(files, "rust", RUST)["l2.linter_in_ci"]["result"], "pass")

    def test_session_runs(self):
        runs = adapters.nox_runs(NOXFILE, ["rust-noclippy"], ["--color"])
        self.assertEqual(runs, ["cargo fmt --check", "cargo test --color", "cd /"])
        self.assertEqual(adapters.nox_runs(NOXFILE, None, [])[:6], [
            "pushd .", "ruff check", "popd", "cd /", "cargo fmt --check", "cargo clippy -- -D warnings"])

    def test_a_session_that_changes_directory_runs_there(self):
        files = rust_ci("nox -s lint")
        files["noxfile.py"] = NOXFILE.replace('session.cd(".")', 'session.chdir("src")')
        self.assertEqual(adapters._nox(make_repo(files), set(files), ["nox", "-s", "lint"], None),
                         [("ruff check", "src")])


    def test_a_matrix_of_mappings_selects_per_row(self):
        files = rust_ci("nox --no-install -- ${{ matrix.PY.ARGS }}")
        files[".github/workflows/ci.yml"] = files[".github/workflows/ci.yml"].replace(
            "    steps:\n", "    strategy:\n      matrix:\n        PY:\n          - {V: '3.14', NOXSESSION: 'lint'}\n"
            "          - {V: '3.14', NOXSESSION: 'rust,lint', OPENSSL: {TYPE: x}}\n    steps:\n")
        files[".github/workflows/ci.yml"] += "        env:\n          NOXSESSION: ${{ matrix.PY.NOXSESSION }}\n"
        runs = [c for c, _ in adapters.parse_workflow(files[".github/workflows/ci.yml"])["runs"]]
        self.assertEqual(runs, ["nox --no-install -s lint -- ", "nox --no-install -s rust,lint -- "])
        self.assertEqual(checks(files, "rust", RUST)["l2.linter_in_ci"]["result"], "pass")
        files[".github/workflows/ci.yml"] = files[".github/workflows/ci.yml"].replace("rust,lint", "lint")
        self.assertNotEqual(checks(files, "rust", RUST)["l2.linter_in_ci"]["result"], "pass")


class TscBuildTest(unittest.TestCase):
    """`tsc -b -v packages` builds the packages project, not the root's (read through CircleCI)."""

    def test_build_mode_projects_follow_other_flags(self):
        files = ["tsconfig.json", "a.ts", "packages/tsconfig.json", "packages/p.ts"]
        got = adapters._view_targets(["tsc", "-b", "-v", "packages"], None, "tsc", files)
        self.assertEqual(got[1], ["packages/tsconfig.json"])
        self.assertEqual(adapters._view_targets(["tsc", "-b"], None, "tsc", files)[1], ["tsconfig.json"])


class CalledWorkflowInputsTest(unittest.TestCase):
    """A called workflow's `${{ inputs.x }}` is what its caller passes, per matrix row, so
    `make test` in `working-directory: ${{ inputs.working-directory }}` follows each package's Makefile."""

    def files(self, dirs):
        caller = ("on: [push, pull_request]\njobs:\n  test:\n    strategy:\n      matrix:\n"
                  f"        working-directory: {dirs}\n    uses: ./.github/workflows/_test.yml\n    with:\n"
                  "      working-directory: ${{ matrix.working-directory }}\n")
        callee = ("on:\n  workflow_call:\n    inputs:\n      working-directory:\n        type: string\njobs:\n"
                  "  t:\n    runs-on: x\n    steps:\n      - working-directory: ${{ inputs.working-directory }}\n"
                  "        run: make test\n")
        out = {".github/workflows/ci.yml": caller, ".github/workflows/_test.yml": callee}
        for p in ("a", "b"):
            out.update({f"libs/{p}/pyproject.toml": "[tool.ruff]\n", f"libs/{p}/Makefile": "test:\n\tuv run pytest .\n",
                        f"libs/{p}/pkg/m.py": "x = 1\n", f"libs/{p}/tests/test_m.py": "def test_m():\n    pass\n"})
        return out

    def test_each_passed_directory_runs_its_makefile(self):
        comps = [{"name": p, "paths": [f"libs/{p}/**"], "stack": "python"} for p in ("a", "b")]
        files = self.files("[libs/a]")
        self.assertEqual(checks(files, "a", comps)["l3.verify_in_ci"]["result"], "pass")
        self.assertNotEqual(checks(files, "b", comps)["l3.verify_in_ci"]["result"], "pass")


PLACEHOLDER_TEST = ("import { describe, expect, it } from 'vitest'\n\ndescribe('s', () => {\n"
                    "  it('works', () => {\n    expect(true).toBe(true)\n  })\n})\n")


class PlaceholderTestsTest(unittest.TestCase):
    """A package whose only tests assert `expect(true).toBe(true)` has no suite."""

    def result(self, test_text):
        import json
        files = {"package.json": json.dumps({"name": "r", "scripts": {"test": "vitest run"}}),
                 "src/a.ts": "export const a = 1;\n", "tests/a.test.ts": test_text,
                 ".github/workflows/ci.yml": job("npx vitest run")}
        return checks(files, "web", [{"name": "web", "paths": ["**"], "stack": "typescript"}])["l3.verify_in_ci"]

    def test_a_placeholder_is_no_suite(self):
        self.assertNotEqual(self.result(PLACEHOLDER_TEST)["result"], "pass")

    def test_a_real_assertion_beside_it_is_a_suite(self):
        real = PLACEHOLDER_TEST.replace("expect(true).toBe(true)", "expect(true).toBe(true)\n    expect(a).toBe(1)")
        self.assertEqual(self.result(real)["result"], "pass")
        self.assertEqual(self.result(PLACEHOLDER_TEST.replace("expect(true).toBe(true)", "expect(a()).toBe(true)"))[
            "result"], "pass")


class ScriptRunnersTest(unittest.TestCase):
    """`vp run <script>` runs a package script; pnpm runs every script a /regex/ names."""

    def test_vp_run_and_a_pnpm_regex_are_followed(self):
        import json
        files = {"package.json": json.dumps({"name": "r", "scripts": {
            "test:pr": "pnpm run \"/^types:ts[0-9]+$/\"", "types:ts55": "tsc -p a", "types:x": "eslint ."}})}
        repo = make_repo(files)
        runs = adapters.task_runs(repo, set(files), "vp run test:pr --parallel=3", None)
        self.assertEqual(runs, [('pnpm run "/^types:ts[0-9]+$/"', None)])
        self.assertEqual(adapters.task_runs(repo, set(files), runs[0][0], None), [("tsc -p a", None)])


if __name__ == "__main__":
    unittest.main()
