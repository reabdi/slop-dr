"""CI reading. A lint run that cannot fail is no gate, an unquoted `**` in a
CI step reaches one level, tox factor filters, nested tox replacements, `cargo hack test`, and the
reason text naming the test step first."""
import unittest

from slopdr import adapters
from slopdr.check import list_files
from tests.helpers import make_repo
from tests.test_closed_world import checks as py_checks
from tests.test_heldout8_ci import TESTS, wf
from tests.test_runners_tools import checks_of, run

GO = {"go.mod": "module example.com/x\n", "x.go": "package x\n", ".golangci.yml": "version: \"2\"\n"}


def go_lint(step):
    wf = ("on: [pull_request]\njobs:\n  lint:\n    runs-on: x\n    steps:\n      - uses: actions/checkout@v4\n"
          + step)
    return checks_of(run({**GO, ".github/workflows/ci.yml": wf}, [{"name": "root", "paths": ["**"], "stack": "go"}]),
                     "root")["l2.linter_in_ci"]["result"]


class LintThatCannotFailTest(unittest.TestCase):
    def test_golangci_action_with_issues_exit_code_zero_is_no_gate(self):
        step = ("      - uses: golangci/golangci-lint-action@v9\n        with:\n"
                "          # the issues never fail\n          args: --issues-exit-code=0\n"
                "          only-new-issues: true\n")
        self.assertNotEqual(go_lint(step), "pass")
        self.assertNotEqual(go_lint(step.replace("=0", " 0")), "pass")
        self.assertEqual(go_lint(step.replace("=0", "=1")), "pass")
        self.assertEqual(go_lint("      - uses: golangci/golangci-lint-action@v9\n"), "pass")

    def test_run_steps_that_cannot_fail(self):
        self.assertNotEqual(go_lint("      - run: golangci-lint run --issues-exit-code=0 ./...\n"), "pass")
        self.assertNotEqual(go_lint("      - run: golangci-lint run ./... || true\n"), "pass")
        self.assertNotEqual(go_lint("      - run: golangci-lint run ./...; exit 0\n        shell: bash {0}\n"), "pass")
        self.assertEqual(go_lint("      - run: golangci-lint run ./...\n"), "pass")


class WarnOnlyFactTest(unittest.TestCase):
    """The stack's `linter_never_fails` (ESLint with every rule at warn, no --max-warnings) un-credits the run."""
    def test_the_stack_fact_holds_the_linter_in_ci(self):
        wf = ("on: [pull_request]\njobs:\n  lint:\n    runs-on: x\n    steps:\n      - uses: actions/checkout@v4\n"
              "      - run: golangci-lint run ./...\n")
        repo = make_repo({**GO, ".github/workflows/ci.yml": wf})
        listed, comp = list_files(repo), {"name": "root", "paths": ["**"], "stack": "go"}
        owned = adapters.owned_files(listed, comp)
        facts = adapters.load_adapters()["go"].module.facts(repo, listed, comp, owned)
        args = (adapters.ci_text(repo, listed, comp, owned), owned, listed, adapters.ci_runs(repo, listed, comp, owned))
        got = {c.id: c for c in adapters.standard_checks(comp, {**facts, "linter_never_fails": "it never fails"}, *args)}
        self.assertEqual(got["l2.linter_in_ci"].result, "fail")
        self.assertEqual(got["l2.linter_in_ci"].detail, "it never fails")
        got = {c.id: c for c in adapters.standard_checks(comp, facts, *args)}
        self.assertEqual(got["l2.linter_in_ci"].result, "pass")


TOX = ("[tox]\nenv_list = lint-ruff, 3.1{0,1}-tests, 3.1{0,1}-mypy\n[testenv]\ncommands =\n    tests: pytest {posargs}\n"
       "    mypy: mypy src\n[testenv:lint-ruff]\ncommands = ruff check .\n"
       "[testenv:3.10-tests]\ncommands = coverage run --parallel -m pytest {posargs}\n")


def tox_ci(cmd):
    step = f"run: {cmd}\nenv:\n  PYTHON: ${{{{ matrix.python }}}}"
    return py_checks({**TESTS, "tox.ini": TOX, ".github/workflows/ci.yml": wf(step)})


class ToxFactorFilterTest(unittest.TestCase):
    def test_a_factor_with_a_run_time_part_runs_what_every_candidate_runs(self):
        # `tox run -f ${PYTHON}-tests`; every env with the tests factor runs pytest
        got = tox_ci("tox run --installpkg dist/x.whl -f ${PYTHON}-tests")
        self.assertEqual(got["l3.verify_in_ci"]["result"], "pass", got["l3.verify_in_ci"]["detail"])
        for cid in ("l2.linter_in_ci", "l2.typechecker_in_ci"):
            self.assertNotEqual(got[cid]["result"], "pass", cid)

    def test_a_dashed_factor_names_each_factor(self):
        got = tox_ci("tox run -f 3.11-mypy")
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass", got["l2.typechecker_in_ci"]["detail"])
        self.assertNotEqual(got["l3.verify_in_ci"]["result"], "pass")

    def test_candidates_that_run_different_tools_stay_opaque(self):
        # read as `tox -e ${PYTHON}` is (the python stack's tox token still credits what tox.ini names)
        got = tox_ci("tox run -f ${PYTHON}")
        self.assertEqual(got["l3.verify_in_ci"]["result"], "unknown", got["l3.verify_in_ci"]["detail"])


class CiStepGlobstarTest(unittest.TestCase):
    """An unquoted `**` in a CI `run:` step (bash, no globstar) reaches one level, for any tool."""

    def lint(self, cmd):
        wf = ("on: [pull_request]\njobs:\n  lint:\n    runs-on: x\n    steps:\n      - uses: actions/checkout@v4\n"
              f"      - run: {cmd}\n")
        files = {"install/install.sh": "#!/bin/sh\necho hi\n", "install/win/x.sh": "#!/bin/sh\necho hi\n",
                 ".shellcheckrc": "severity=warning\n", ".github/workflows/ci.yml": wf}
        return checks_of(run(files, [{"name": "shell", "stack": "generic", "paths": ["install/**"]}]),
                         "shell")["l2.linter_in_ci"]

    def test_unquoted_globstar_misses_the_top_level(self):
        got = self.lint("shellcheck --severity=warning install/**/*.sh")
        self.assertNotEqual(got["result"], "pass", got)
        self.assertIn("install/*/*.sh", got["detail"])

    def test_quoted_or_plain_reaches(self):
        self.assertEqual(self.lint("shellcheck install/*.sh install/*/*.sh")["result"], "pass")
        self.assertEqual(self.lint("shopt -s globstar; shellcheck install/**/*.sh")["result"], "pass")


NATIVE = ('[env_run_base]\ncommands = [["pytest", { replace = "posargs", default = ["-n", '
          '{ replace = "env", name = "WORKERS", default = "auto" }, "tests"], extend = true }],\n'
          '  ["diff-cover", { replace = "env", name = "AGAINST", default = "origin/main" }, "cov.xml"]]\n'
          '[env.type]\ncommands = [["mypy", { replace = "env", name = "MYPY_ARGS" }, "src"]]\n'
          '[env.lint]\ncommands = [["ruff", "check", { replace = "ref", of = ["env", "x"] }]]\n')


class ToxNestedReplaceTest(unittest.TestCase):
    """A replacement nested in another (`{env:X:{posargs}}`, an env replace in a posargs default) still
    yields its command."""

    def test_native_toml_nested_env_in_posargs(self):
        got = py_checks({**TESTS, "tox.toml": NATIVE, ".github/workflows/ci.yml": wf("run: tox run -e py312")})
        self.assertEqual(got["l3.verify_in_ci"]["result"], "pass", got["l3.verify_in_ci"]["detail"])
        got = py_checks({**TESTS, "tox.toml": NATIVE, ".github/workflows/ci.yml": wf("run: tox run -e type")})
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass", got["l2.typechecker_in_ci"]["detail"])

    def test_a_ref_replace_stays_unread(self):
        got = py_checks({**TESTS, "tox.toml": NATIVE, ".github/workflows/ci.yml": wf("run: tox run -e lint")})
        self.assertNotEqual(got["l3.verify_in_ci"]["result"], "pass")

    def test_ini_env_holding_posargs(self):
        ini = "[tox]\nenv_list = py\n[testenv]\ncommands = pytest {env:PYTEST_ARGS:{posargs:tests}}\n"
        got = py_checks({**TESTS, "tox.ini": ini, ".github/workflows/ci.yml": wf("run: tox")})
        self.assertEqual(got["l3.verify_in_ci"]["result"], "pass", got["l3.verify_in_ci"]["detail"])
        self.assertEqual(adapters._tox_line("pytest {env:PYTEST_ARGS:{posargs:tests}}", "py"), "pytest tests")
        self.assertEqual(adapters._tox_line("pytest {env:A:{posargs}} -q", "py"), "pytest  -q")


RUST = {"Cargo.toml": '[package]\nname = "x"\nversion = "0.1.0"\n[features]\ngit = []\n',
        "src/lib.rs": "pub fn a() {}\n#[cfg(test)]\nmod tests {\n    #[test]\n    fn t() {}\n}\n",
        "tests/t.rs": "#[test]\nfn t() {}\n"}


def rust_verify(cmd):
    wf = ("on: [pull_request]\njobs:\n  t:\n    runs-on: x\n    steps:\n      - uses: actions/checkout@v4\n"
          f"      - run: {cmd}\n")
    return checks_of(run({**RUST, ".github/workflows/ci.yml": wf}, [{"name": "x", "paths": ["**"], "stack": "generic"}]),
                     "x")["l3.verify_in_ci"]


class CargoHackTest(unittest.TestCase):
    def test_cargo_hack_test_runs_the_tests(self):
        for cmd in ("cargo hack test", "cargo hack --each-feature test", "cargo hack --depth 2 --feature-powerset test",
                    "cargo hack test --each-feature --workspace"):
            got = rust_verify(cmd)
            self.assertEqual(got["result"], "pass", (cmd, got))

    def test_other_cargo_hack_runs_stay_opaque(self):
        self.assertEqual(adapters._cargo_hack_test(["cargo", "hack", "check", "--each-feature"]), None)
        self.assertEqual(adapters._cargo_hack_test(["cargo", "hack", "--features", "test", "build"]), None)
        self.assertNotEqual(rust_verify("cargo hack --each-feature check")["result"], "pass")


class ReasonNamesTheTestStepTest(unittest.TestCase):
    """The unknown's reason names the step that runs a test runner first."""

    OPAQUE = ([("ci.yml", "rustup toolchain install stable", 0), ("ci.yml", "dprint/check@x", 0),
               ("ci.yml", "crate-ci/typos@x", 0)] + [("ci.yml", f"tool{i} --check", 0) for i in range(4)]
              + [("ci.yml", "cargo llvm-cov --workspace --lcov", 1)])

    def test_the_test_runner_step_leads_for_the_tests(self):
        got = adapters.opaque_reason(self.OPAQUE, "tests")
        self.assertIn("(ci.yml: `cargo llvm-cov --workspace --lcov`;", got)

    def test_other_checks_keep_their_order(self):
        self.assertNotIn("llvm-cov", adapters.opaque_reason(self.OPAQUE, "linter"))

    def test_a_multi_line_double_quoted_run_is_one_command(self):
        wf = ('on: [pull_request]\njobs:\n  t:\n    runs-on: x\n    steps:\n      - uses: actions/checkout@v4\n'
              '      - run: "cargo test\n          --workspace\n          --locked"\n        env:\n          A: b\n')
        got = checks_of(run({**RUST, ".github/workflows/ci.yml": wf}, [{"name": "x", "paths": ["**"],
                                                                       "stack": "generic"}]), "x")["l3.verify_in_ci"]
        self.assertEqual(got["result"], "pass", got)


if __name__ == "__main__":
    unittest.main()
