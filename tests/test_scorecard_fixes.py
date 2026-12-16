"""The two errors the first scorecard run found, in the trials' shape (invented files)."""
import unittest

from tests.test_tool_scope import checks_of, ci, run

PYPROJECT = "[tool.ruff]\n\n[tool.mypy]\nstrict = true\npackages = [\"app\", \"training\"]\n"


class StrictNeedsTheRunTest(unittest.TestCase):
    """A strict config covers a component, but CI's type checker run never reaches it."""

    def checks(self, *commands):
        files = {"pyproject.toml": PYPROJECT, "src/app/__init__.py": "", "src/app/a.py": "x = 1\n",
                 "training/__init__.py": "", "training/fit.py": "x = 1\n",
                 ".github/workflows/ci.yml": ci(*commands)}
        return checks_of(run(files, [{"name": "app", "stack": "python", "paths": ["src/**"]},
                                     {"name": "training", "stack": "python", "paths": ["training/**"]}]),
                         "training")

    def test_a_ci_run_that_misses_the_component_fails_only_the_in_ci_check(self):
        # strict judges the config; the missed run is l2.typechecker_in_ci's fail
        got = self.checks("ruff check .", "mypy src")
        self.assertEqual(got["l2.typechecker_configured"]["result"], "pass")
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "fail")
        self.assertEqual(got["l2.typechecker_strict"]["result"], "pass")

    def test_strict_passes_when_the_ci_run_reaches_the_component(self):
        got = self.checks("ruff check .", "mypy src training")
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass")
        self.assertEqual(got["l2.typechecker_strict"]["result"], "pass")

    def test_strict_without_any_ci_run_is_judged_on_the_config(self):
        # No CI run at all is l2.typechecker_in_ci's failure; strict still reports the config.
        self.assertEqual(self.checks("ruff check .")["l2.typechecker_strict"]["result"], "pass")


RUST = {"Cargo.toml": "[workspace]\nmembers = [\"crates/core\"]\n", "crates/core/src/lib.rs": "pub fn f() {}\n#[test]\nfn t() {}\n",
        "crates/core/Cargo.toml": "[package]\nname = \"core\"\n",  # cargo builds only a crate's files
        "py/tool.py": "x = 1\n", "py/test_tool.py": "x = 1\n"}
COMPONENTS = [{"name": "core", "stack": "generic", "paths": ["crates/**", "Cargo.toml"], "kind": "unclassified"},
              {"name": "tool", "stack": "python", "paths": ["py/**"], "kind": "unclassified"}]


class ExistingTestGateTest(unittest.TestCase):
    """CI already runs a component's test suite; layer 3 credited only the verification runner."""

    def checks(self, workflow, name="core"):
        return checks_of(run({**RUST, ".github/workflows/ci.yml": workflow}, COMPONENTS), name)

    def test_cargo_test_in_ci_credits_the_rust_component(self):
        got = self.checks(ci("cargo test --workspace -- --test-threads=1"))["l3.verify_in_ci"]
        self.assertEqual(got["result"], "pass")
        self.assertEqual(got["detail"], "CI runs this component's existing test suite (ci.yml: cargo test)")

    def test_a_test_runner_for_another_language_does_not_count(self):
        self.assertEqual(self.checks(ci("cargo test --workspace"), name="tool")["l3.verify_in_ci"]["result"], "fail")

    def test_a_working_directory_outside_the_component_does_not_count(self):
        wf = ("on: [push]\njobs:\n  check:\n    steps:\n      - run: cargo test\n"
              "        working-directory: elsewhere\n")
        self.assertEqual(self.checks(wf)["l3.verify_in_ci"]["result"], "fail")

    def test_pytest_credits_the_python_component(self):
        self.assertEqual(self.checks(ci("python -m pytest py"), name="tool")["l3.verify_in_ci"]["result"], "pass")

    def test_a_conditional_job_does_not_count(self):
        wf = ("on: [push]\njobs:\n  check:\n    if: github.event_name == 'schedule'\n    steps:\n"
              "      - run: cargo test --workspace\n")
        self.assertEqual(self.checks(wf)["l3.verify_in_ci"]["result"], "fail")

    def test_kinds_with_their_own_verification_need_it(self):
        # A ui or agent-pipeline component is verified by its adapter's contract (end to end, replay); a unit-test
        # run counts for it only when the team registers it as commands.verify.
        for kind in ("ui", "agent-pipeline"):
            comps = [dict(COMPONENTS[1], kind=kind)]
            files = {**RUST, ".github/workflows/ci.yml": ci("python -m pytest py")}
            got = checks_of(run(files, comps), "tool")["l3.verify_in_ci"]
            self.assertEqual(got["result"], "fail", kind)


if __name__ == "__main__":
    unittest.main()
