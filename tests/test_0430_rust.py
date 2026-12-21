"""Rust strict and tests, from a re-judged sample: cargo's own warnings switch counts as warnings-as-errors, a CI
cargo xtask or a CI command the audit cannot read leaves strict unknown, and a crate with no tests never passes
l3.verify_in_ci because a workspace-wide test run reaches it. Invented crates only."""
import unittest

from tests.test_0400_rust import APP, LIB, wf
from tests.test_runners_tools import checks_of, run


def strict(files, comps=APP, name="app"):
    c = checks_of(run(files, comps), name)["l2.typechecker_strict"]
    return c["result"], c["detail"]


class BuildWarningsTest(unittest.TestCase):
    def test_cargo_build_warnings_deny_in_ci_is_strict(self):
        got = strict({**LIB, ".github/workflows/ci.yml": wf("cargo clippy --workspace", env="\nenv:\n  CARGO_BUILD_WARNINGS: deny")})
        self.assertEqual(got[0], "pass", got)
        got = strict({**LIB, ".github/workflows/ci.yml": wf("CARGO_BUILD_WARNINGS=deny cargo check")})
        self.assertEqual(got[0], "pass", got)

    def test_build_warnings_deny_in_cargo_config_is_strict(self):
        files = {**LIB, ".cargo/config.toml": '[build]\nwarnings = "deny"\n', ".github/workflows/ci.yml": wf("cargo check")}
        got = strict(files)
        self.assertEqual(got[0], "pass", got)
        files[".cargo/config.toml"] = '[build]\nwarnings = "warn"\n'
        self.assertEqual(strict(files)[0], "fail")


XTASK = {"xtask/Cargo.toml": '[package]\nname = "xtask"\nversion = "0.1.0"\n',
         "xtask/src/main.rs": 'fn main() {\n    let opts = ["--", "-D", "warnings"];\n}\n',
         ".cargo/config.toml": '[alias]\nxtask = "run --package xtask --"\n'}


class XtaskTest(unittest.TestCase):

    def test_a_ci_xtask_leaves_strict_unknown(self):
        got = strict({**LIB, **XTASK, ".github/workflows/ci.yml": wf("cargo xtask clippy")})
        self.assertEqual(got[0], "unknown", got)
        self.assertIn("cargo xtask", got[1])

    def test_without_ci_xtask_strict_still_fails(self):
        self.assertEqual(strict({**LIB, **XTASK, ".github/workflows/ci.yml": wf("cargo check")})[0], "fail")


class UnreadCommandTest(unittest.TestCase):
    def test_a_wrapped_cargo_command_leaves_strict_unknown(self):
        # a shell function the pipeline defines wraps every command: whether CI type-checks, and with which flags,
        # is unknown, so strict is too
        got = checks_of(run({**LIB, ".github/workflows/ci.yml": wf('section "lint" cargo clippy -- -D warnings')}, APP),
                        "app")
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "unknown")
        self.assertEqual(got["l2.typechecker_strict"]["result"], "unknown")
        self.assertIn("cannot read", got["l2.typechecker_strict"]["detail"])


class UntestedCrateTest(unittest.TestCase):
    def test_a_crate_with_no_tests_fails_though_a_workspace_test_run_reaches_it(self):
        files = {"Cargo.toml": '[workspace]\nmembers = ["core", "worker"]\n',
                 "core/Cargo.toml": '[package]\nname = "core"\nversion = "0.1.0"\n',
                 "core/src/lib.rs": "pub fn a() {}\n#[test]\nfn t() {}\n",
                 "worker/Cargo.toml": '[package]\nname = "worker"\nversion = "0.1.0"\n',
                 "worker/src/lib.rs": "pub fn w() {}\n",
                 ".github/workflows/ci.yml": wf("cargo test --workspace")}
        comps = [{"name": n, "stack": "rust", "paths": [f"{n}/**"]} for n in ("core", "worker")]
        got = run(files, comps)
        self.assertEqual(checks_of(got, "core")["l3.verify_in_ci"]["result"], "pass")
        w = checks_of(got, "worker")["l3.verify_in_ci"]
        self.assertEqual(w["result"], "fail")
        self.assertIn("no tests", w["detail"])


if __name__ == "__main__":
    unittest.main()
