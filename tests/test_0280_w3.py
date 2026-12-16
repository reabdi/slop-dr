"""W3: Rust and drafting. A root crate is drafted as a generic component named for the crate, with its examples/ and
without its tests/ fixture trees; a fixture .rs earns no clippy credit; a crate with no tests fails verify_in_ci."""
import json
import unittest

from slopdr import adapters, audit, check
from tests.helpers import make_repo

CRATE = {"Cargo.toml": '[package]\nname = "kitty"\nbuild = "build/main.rs"\n',
         **{f"src/m{i}.rs": "fn a() {}\n" for i in range(4)}, "build/main.rs": "fn main() {}\n",
         "build/util.rs": "fn u() {}\n", "tests/integration.rs": "#[test]\nfn t() {}\n",
         "tests/utils/mod.rs": "pub fn h() {}\n", "examples/simple.rs": "fn main() {}\n",
         "assets/preview.rs": "fn x() {}\n", "assets/create.sh": "#!/bin/sh\n",
         **{f"tests/syntax-tests/source/{lang}/a{i}.{ext}": "x\n"
            for lang, ext in (("JavaScript", "js"), ("Ruby", "rb"), ("Bash", "sh"), ("Rust", "rs")) for i in range(6)}}


def draft(files):
    repo = make_repo(files)
    return audit.draft(repo, check.list_files(repo), audit.load_adapters())


class RootCrateDraftTest(unittest.TestCase):
    def test_a_root_crate_is_one_generic_component_named_for_the_crate(self):
        got = draft(CRATE)
        self.assertEqual([(c["name"], c["stack"]) for c in got["components"]], [("kitty", "generic")])
        self.assertTrue(got["components"][0]["sensitive"])

    def test_fixture_trees_under_tests_are_excluded_with_a_reason(self):
        got = draft(CRATE)
        self.assertIn("tests/syntax-tests/**", got["exclude"])
        self.assertIn("kitty", got["exclude_reasons"]["tests/syntax-tests/**"])
        self.assertNotIn("tests/utils/**", got["exclude"])

    def test_the_root_crates_examples_belong_to_it(self):
        got = draft(CRATE)
        self.assertFalse(any(g.startswith("examples") for g in got["exclude"]))

    def test_examples_holding_crates_of_their_own_stay_excluded(self):
        got = draft({**CRATE, "examples/demo/Cargo.toml": '[package]\nname = "demo"\n',
                     "examples/demo/src/main.rs": "fn main() {}\n"})
        self.assertIn("examples/**", got["exclude"])

    def test_a_root_crate_beside_workspace_members_takes_the_crate_name(self):
        files = {"Cargo.toml": '[package]\nname = "kitty"\n[workspace]\nmembers = ["kitty_core"]\n',
                 **{f"src/m{i}.rs": "fn a() {}\n" for i in range(5)},
                 "kitty_core/Cargo.toml": '[package]\nname = "kitty_core"\n',
                 **{f"kitty_core/src/m{i}.rs": "fn a() {}\n" for i in range(5)}}
        self.assertEqual(sorted(c["name"] for c in draft(files)["components"]), ["kitty", "kitty_core"])

    def test_rust_only_compile_tests_and_test_apps_under_tests_are_kept(self):
        got = draft({**CRATE, "tests/ui/pass/a.rs": "fn main() {}\n", "tests/ui/fail/b.rs": "fn main() {}\n",
                     "tests/app/web/a.js": "x\n", "tests/app/src-x/Cargo.toml": '[package]\nname = "app"\n',
                     "tests/app/src-x/src/main.rs": "fn main() {}\n"})
        self.assertFalse({"tests/ui/**", "tests/app/**"} & set(got["exclude"]))

    def test_beside_other_stacks_the_drafted_rust_component_takes_the_crate_name(self):
        got = draft({**CRATE, **{f"web/a{i}.ts": "export const a = 1\n" for i in range(6)}})
        self.assertIn("kitty", [c["name"] for c in got["components"]])
        self.assertNotIn("rust", [c["name"] for c in got["components"]])

    def test_a_virtual_workspace_root_is_no_crate(self):
        files = {"Cargo.toml": '[workspace]\nmembers = ["a"]\n', "a/Cargo.toml": '[package]\nname = "a"\n',
                 **{f"a/src/m{i}.rs": "fn a() {}\n" for i in range(5)}}
        self.assertEqual([c["name"] for c in draft(files)["components"]], ["a"])


class FixtureCreditTest(unittest.TestCase):
    def facts(self, files, paths):
        repo = make_repo(files)
        generic = adapters.load_adapters()["generic"]
        return generic.module.facts(repo, check.list_files(repo), {"name": "c", "paths": paths})

    def test_a_fixture_rs_file_earns_no_clippy_or_cargo_check_credit(self):
        ci = {".github/workflows/ci.yml": "on: [pull_request]\njobs:\n  l:\n    runs-on: x\n    steps:\n"
                                          "      - run: cargo clippy --all-targets -- -D warnings\n"}
        got = self.facts({**CRATE, **ci}, ["assets/**"])
        self.assertEqual((got["linter"], got["typechecker"]), (None, None))

    def test_crate_targets_are_built(self):
        got = self.facts(CRATE, ["build/**", "tests/utils/**"])
        self.assertEqual(got["typechecker"], "cargo check")


JUST_CI = {".github/workflows/ci.yml": "on: [pull_request]\njobs:\n  t:\n    runs-on: x\n    steps:\n"
                                  "      - run: just test-all\n"}
MACROS = {"m/Cargo.toml": '[package]\nname = "m"\n', "m/src/lib.rs": "/// Adds.\npub fn f() {}\n",
          "m/examples/e.rs": "fn main() {}\n"}
CLI_BASE = {"Cargo.toml": '[package]\nname = "kitty"\n', "src/main.rs": "fn main() {}\n",
        "build/gen.rs": "fn g() {}\n", "examples/e.rs": "fn main() {}\n"}


class RustNoTestsTest(unittest.TestCase):
    CI = JUST_CI

    def verify(self, files):
        cfg = {"version": 1, "components": [{"name": "m", "paths": ["m/**"], "stack": "generic"}]}
        result = audit.run_audit(make_repo({**files, **self.CI, ".slop-dr/config.json": json.dumps(cfg)}),
                                 write=False)
        comp = next(c for c in result["components"] if c["name"] == "m")
        return next(c for c in comp["checks"] if c["id"] == "l3.verify_in_ci")

    MACROS = MACROS

    def test_a_crate_with_no_test_fails_even_when_ci_is_unreadable(self):
        got = self.verify(self.MACROS)
        self.assertEqual(got["result"], "fail", got["detail"])
        self.assertIn("no tests", got["detail"])

    def test_a_test_attribute_a_tests_file_or_a_doctest_is_a_suite(self):
        for extra in ({"m/src/lib.rs": "#[cfg(test)]\nmod t {\n    #[tokio::test]\n    async fn a() {}\n}\n"},
                      {"m/tests/it.rs": "fn helper() {}\n"}, {"m/benches/b.rs": "fn main() {}\n"},
                      {"m/src/lib.rs": "/// ```\n/// m::f();\n/// ```\npub fn f() {}\n"},
                      {"m/src/lib.rs": '#![doc = include_str!("../README.md")]\n'}):
            got = self.verify({**self.MACROS, **extra})
            self.assertNotEqual(got["detail"], audit.NO_RUST_TESTS, extra)

    def test_a_text_fence_is_no_doctest(self):
        got = self.verify({**self.MACROS, "m/src/lib.rs": "/// ```text\n/// out\n/// ```\npub fn f() {}\n"})
        self.assertEqual(got["detail"], audit.NO_RUST_TESTS)

    def test_a_binding_crate_whose_host_package_has_tests_is_unknown_not_fail(self):
        napi = {"m/Cargo.toml": '[package]\nname = "m"\n[lib]\ncrate-type = ["cdylib"]\n[dependencies]\nnapi = "3"\n',
                "m/src/lib.rs": "pub fn f() {}\n", "package.json": '{"name": "host"}\n'}
        got = self.verify({**napi, "__tests__/f.test.js": "test('f', () => {})\n"})
        self.assertEqual(got["result"], "unknown", got["detail"])
        self.assertIn("binding", got["detail"])
        self.assertEqual(self.verify(napi)["detail"], audit.NO_RUST_TESTS)  # a host with no tests: still fail


class RustCliTestsTest(unittest.TestCase):
    """assert_cmd stdout and failure asserts and expect_test help snapshots in Rust tests feed the cli checks."""
    BASE = CLI_BASE
    CLI = ("use assert_cmd::Command;\nfn kitty() -> Command { Command::cargo_bin(\"kitty\").unwrap() }\n"
           "#[test]\nfn prints() {\n    kitty().arg(\"a.txt\").assert().success().stdout(\"hi\\n\");\n}\n"
           "#[test]\nfn missing() {\n    kitty().arg(\"nope\").assert().failure();\n}\n"
           "#[test]\nfn long_help() {\n    let a = kitty().arg(\"--help\").assert();\n"
           "    expect_test::expect_file![\"../doc/help.txt\"].assert_eq(&String::from_utf8_lossy(&a.get_output().stdout));\n}\n")

    def checks(self, files):
        repo = make_repo(files)
        comp = {"name": "kitty", "paths": ["**"], "stack": "generic", "kind": "cli", "commands": {}, "verify": {}}
        cli = adapters.load_component_adapters()["cli"]
        return {c.id: c for c in cli.module.checks(repo, check.list_files(repo), comp, "")}

    def test_assert_cmd_and_expect_test_pass_the_cli_checks(self):
        got = self.checks({**self.BASE, "tests/integration.rs": self.CLI})
        for cid in ("l3.cli_runs_present", "l3.cli_error_cases", "l3.cli_interface_snapshot"):
            self.assertEqual(got[cid].result, "pass", (cid, got[cid].detail))

    def test_rust_tests_that_run_nothing_are_read_not_unknown(self):
        got = self.checks({**self.BASE, "tests/unit.rs": "#[test]\nfn adds() { assert_eq!(1 + 1, 2); }\n"})
        self.assertEqual(got["l3.cli_runs_present"].result, "fail", got["l3.cli_runs_present"].detail)

    def test_a_test_running_the_binary_some_other_way_stays_unknown_and_names_only_tests(self):
        rs = ("#[test]\nfn runs() {\n    let out = std::process::Command::new(env!(\"CARGO_BIN_EXE_kitty\"))"
              ".output().unwrap();\n    check(out);\n}\n")
        got = self.checks({**self.BASE, "tests/run.rs": rs})["l3.cli_error_cases"]
        self.assertEqual(got.result, "unknown")
        self.assertIn("tests/run.rs", got.detail)
        self.assertNotIn("build/gen.rs", got.detail)


if __name__ == "__main__":
    unittest.main()
