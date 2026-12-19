"""The Rust stack: crates drafted as `rust`, clippy as the linter, the compiler as the type checker, cargo's package
and target selection deciding whether a CI run reaches a crate, banned-API lists only when their lint fails a build,
dylint as project rules, and "warnings are errors" as strict. Invented crates only."""
import unittest

from slopdr import audit, check
from slopdr.adapters.reach import _selects
from tests.helpers import make_repo
from tests.test_runners_tools import checks_of, ci, run

LIB = {"Cargo.toml": '[package]\nname = "app"\nversion = "0.1.0"\n',
       "src/lib.rs": "pub fn a() {}\n#[test]\nfn t() {}\n"}
APP = [{"name": "app", "stack": "rust", "paths": ["**"]}]
# a workspace: a library, a crate whose only target is a bench, and a binary
WS = {"Cargo.toml": '[workspace]\nmembers = ["core", "bench", "cli"]\n',
      "core/Cargo.toml": '[package]\nname = "core"\nversion = "0.1.0"\n', "core/src/lib.rs": "pub fn a() {}\n",
      "bench/Cargo.toml": ('[package]\nname = "bench"\nversion = "0.1.0"\n\n[dev-dependencies]\ncore = { path = "../core" }'
                           '\n\n[[bench]]\nname = "speed"\nharness = false\n'),
      "bench/benches/speed.rs": "fn main() {}\n",
      "cli/Cargo.toml": '[package]\nname = "cli"\nversion = "0.1.0"\n', "cli/src/main.rs": "fn main() {}\n"}
WS_COMPS = [{"name": n, "stack": "rust", "paths": [f"{n}/**"]} for n in ("core", "bench", "cli")]


def wf(*commands, on="[pull_request]", env=""):
    return ci(*commands).replace("on: [push]", f"on: {on}{env}")


def results(files, comps, name, *ids):
    got = checks_of(run(files, comps), name)
    return tuple(got[i]["result"] for i in ids)


def draft(files):
    repo = make_repo(files)
    return audit.draft(repo, check.list_files(repo), audit.load_adapters())


class DraftTest(unittest.TestCase):
    def test_crates_are_drafted_with_the_rust_stack(self):
        got = draft({**WS, **{f"core/src/m{i}.rs": "pub fn a() {}\n" for i in range(4)}})
        self.assertEqual({c["stack"] for c in got["components"]}, {"rust"})

    def test_rust_beside_a_few_js_assets_in_a_root_crate_is_one_rust_component(self):
        # the root crate's web assets (two .js files among its modules) no longer make it a JavaScript component
        files = {"Cargo.toml": '[package]\nname = "cards"\nversion = "0.1.0"\n',
                 **{f"src/m{i}.rs": "pub fn a() {}\n" for i in range(4)}, "src/main.rs": "fn main() {}\n",
                 "src/web/page.rs": "pub fn p() {}\n", "src/web/page.js": "let a = 1\n",
                 "src/web/more.js": "let b = 1\n"}
        got = draft(files)
        self.assertEqual([(c["name"], c["stack"], c["paths"]) for c in got["components"]], [("cards", "rust", ["**"])])
        self.assertEqual(results(files, [{"name": "cards", "stack": "rust", "paths": ["**"]}], "cards",
                                 "l2.typechecker_configured"), ("pass",))

    def test_a_config_naming_generic_for_a_crate_reads_it_as_rust(self):
        gen = [{"name": "app", "stack": "generic", "paths": ["**"]}]
        files = {**LIB, ".github/workflows/ci.yml": wf("cargo clippy -- -D warnings")}
        self.assertEqual(results(files, gen, "app", "l2.linter_configured", "l2.typechecker_strict"), ("pass", "pass"))


class TargetSelectionTest(unittest.TestCase):
    """cargo builds a package only through the targets a command selects."""

    def lint(self, cmd, name="bench"):
        return results({**WS, ".github/workflows/ci.yml": wf(cmd)}, WS_COMPS, name,
                       "l2.linter_configured", "l2.linter_in_ci")

    def test_tests_flag_does_not_lint_a_bench_only_crate(self):
        self.assertEqual(self.lint("cargo clippy --workspace --tests"), ("fail", "na"))
        self.assertEqual(self.lint("cargo clippy --workspace --tests", "core"), ("pass", "pass"))

    def test_plain_clippy_builds_no_bench(self):
        self.assertEqual(self.lint("cargo clippy --workspace"), ("fail", "na"))

    def test_all_targets_and_benches_reach_it(self):
        self.assertEqual(self.lint("cargo clippy --workspace --all-targets"), ("pass", "pass"))
        self.assertEqual(self.lint("cargo clippy --workspace --benches"), ("pass", "pass"))

    def test_exclude_and_package_are_respected(self):
        self.assertEqual(self.lint("cargo clippy --workspace --all-targets --exclude bench"), ("fail", "na"))
        self.assertEqual(self.lint("cargo clippy -p core --all-targets", "cli"), ("fail", "na"))

    def test_cargo_hack_runs_the_cargo_command(self):
        self.assertEqual(self.lint("cargo hack clippy --workspace --feature-powerset", "core"), ("pass", "pass"))
        self.assertEqual(self.lint("cargo hack clippy --workspace --each-feature"), ("fail", "na"))
        got = results({**WS, ".github/workflows/ci.yml": wf("cargo hack clippy --workspace -- -D warnings")}, WS_COMPS,
                      "core", "l2.typechecker_strict")
        self.assertEqual(got, ("pass",))

    def test_a_toml_1_1_manifest_is_read(self):
        # cargo reads an inline table over several lines; a member whose manifest has one is still a package
        files = {**WS, "core/Cargo.toml": ('[package]\nname = "core"\nversion = "0.1.0"\n\n[dependencies]\n'
                                           'serde = {\n  version = "1", # pinned\n  features = [\n    "derive",\n  ],\n}\n'),
                 ".github/workflows/ci.yml": wf("cargo check --workspace")}
        self.assertEqual(results(files, WS_COMPS, "core", "l2.typechecker_in_ci"), ("pass",))

    def test_an_optional_path_dependency_is_built_only_with_all_features(self):
        files = {**WS, "cli/Cargo.toml": ('[package]\nname = "cli"\nversion = "0.1.0"\n\n[dependencies]\n'
                                          'core = { path = "../core", optional = true }\n')}
        for cmd, want in (("cargo check -p cli", "fail"), ("cargo check -p cli --all-features", "pass")):
            got = results({**files, ".github/workflows/ci.yml": wf(cmd)}, WS_COMPS, "core", "l2.typechecker_in_ci")
            self.assertEqual(got, (want,), cmd)

    def test_lib_and_bins(self):
        self.assertEqual(self.lint("cargo clippy --workspace --lib", "cli"), ("fail", "na"))
        self.assertEqual(self.lint("cargo clippy --workspace --bins", "cli"), ("pass", "pass"))
        self.assertEqual(self.lint("cargo clippy --workspace --bins", "core"), ("fail", "na"))

    def test_a_type_check_needs_a_selected_target_too(self):
        files = {**WS, ".github/workflows/ci.yml": wf("cargo check --workspace")}
        self.assertNotEqual(results(files, WS_COMPS, "bench", "l2.typechecker_in_ci"), ("pass",))
        files = {**WS, ".github/workflows/ci.yml": wf("cargo check --workspace --all-targets")}
        self.assertEqual(results(files, WS_COMPS, "bench", "l2.typechecker_in_ci"), ("pass",))

    def test_selects(self):
        lib, bench = [("lib", True, True)], [("bench", False, True)]
        self.assertTrue(_selects(lib, set(), "cargo clippy"))
        self.assertFalse(_selects(bench, {"tests"}, "cargo clippy"))
        self.assertTrue(_selects(bench, {"benches"}, "cargo clippy"))
        self.assertFalse(_selects(bench, set(), "cargo test"))
        self.assertTrue(_selects([("test", True, False)], set(), "cargo test"))
        self.assertFalse(_selects([("test", True, False)], set(), "cargo build"))


class LinterTest(unittest.TestCase):
    def test_clippy_toml_or_lints_table_configures_clippy(self):
        self.assertEqual(results({**LIB, "clippy.toml": "msrv = \"1.80\"\n"}, APP, "app", "l2.linter_configured"),
                         ("pass",))
        ws = {"Cargo.toml": '[workspace]\nmembers = ["app"]\n\n[workspace.lints.clippy]\nunwrap_used = "warn"\n',
              "app/Cargo.toml": '[package]\nname = "app"\nversion = "0.1.0"\n\n[lints]\nworkspace = true\n',
              "app/src/lib.rs": "pub fn a() {}\n"}
        self.assertEqual(results(ws, [{"name": "app", "stack": "rust", "paths": ["app/**"]}], "app",
                                 "l2.linter_configured"), ("pass",))

    def test_rustfmt_is_no_linter(self):
        files = {**LIB, "rustfmt.toml": "edition = \"2021\"\n", ".github/workflows/ci.yml": wf("cargo fmt --check")}
        self.assertEqual(results(files, APP, "app", "l2.linter_configured"), ("fail",))

    def test_clippy_action_reads_its_args(self):
        action = ("on: [pull_request]\njobs:\n  c:\n    runs-on: x\n    steps:\n      - uses: actions/checkout@v4\n"
                  "      - uses: actions-rs/clippy-check@v1\n        with:\n          args: --workspace --tests\n")
        got = results({**WS, ".github/workflows/ci.yml": action}, WS_COMPS, "bench", "l2.linter_configured")
        self.assertEqual(got, ("fail",))
        got = results({**WS, ".github/workflows/ci.yml": action}, WS_COMPS, "core", "l2.linter_in_ci")
        self.assertEqual(got, ("pass",))


class TypeCheckerTest(unittest.TestCase):
    def test_any_compiling_step_type_checks(self):
        for cmd in ("cargo test", "cargo build --locked", "cargo check --all-targets", "cross test"):
            files = {**LIB, ".github/workflows/ci.yml": wf(cmd)}
            self.assertEqual(results(files, APP, "app", "l2.typechecker_configured", "l2.typechecker_in_ci"),
                             ("pass", "pass"), cmd)

    def test_fmt_compiles_nothing(self):
        files = {**LIB, ".github/workflows/ci.yml": wf("cargo fmt --all -- --check")}
        self.assertEqual(results(files, APP, "app", "l2.typechecker_in_ci"), ("fail",))

    def test_tag_only_and_manual_workflows_gate_nothing(self):
        for on in ("\n  push:\n    tags: ['v*']", "\n  workflow_dispatch:"):
            files = {**LIB, ".github/workflows/rel.yml": wf("cargo build --release", on=on)}
            got = checks_of(run(files, APP), "app")["l2.typechecker_in_ci"]
            self.assertEqual(got["result"], "fail", on)
            self.assertIn("rel.yml runs `cargo build --release`, but only", got["detail"])

    def test_tauri_build_compiles_the_app_crate(self):
        files = {"package.json": '{"scripts": {"tauri": "tauri"}}', "src/main.ts": "export const a = 1\n",
                 "src-tauri/Cargo.toml": '[package]\nname = "desk"\nversion = "0.1.0"\n',
                 "src-tauri/tauri.conf.json": "{}\n", "src-tauri/src/main.rs": "fn main() {}\n"}
        comps = [{"name": "src-tauri", "stack": "rust", "paths": ["src-tauri/**"]},
                 {"name": "web", "stack": "typescript", "paths": ["src/**"]}]
        got = results({**files, ".github/workflows/ci.yml": wf("npm run tauri build")}, comps, "src-tauri",
                      "l2.typechecker_in_ci")
        self.assertEqual(got, ("pass",))
        # an echo that names it builds nothing; a manual-only workflow is said to gate nothing
        got = results({**files, ".github/workflows/ci.yml": wf("echo 'run tauri build next'")}, comps, "src-tauri",
                      "l2.typechecker_in_ci")
        self.assertNotEqual(got, ("pass",))
        manual = checks_of(run({**files, ".github/workflows/rel.yml": wf("npm run tauri build", on="\n  workflow_dispatch:")},
                               comps), "src-tauri")["l2.typechecker_in_ci"]
        self.assertEqual(manual["result"], "fail")
        self.assertIn("only by hand", manual["detail"])


class StrictTest(unittest.TestCase):
    def strict(self, files):
        return checks_of(run(files, APP), "app")["l2.typechecker_strict"]

    def test_warnings_denied_in_ci_is_strict(self):
        self.assertEqual(self.strict({**LIB, ".github/workflows/ci.yml": wf("cargo clippy -- -D warnings")})["result"],
                         "pass")
        env = "\nenv:\n  RUSTFLAGS: -Dwarnings"
        self.assertEqual(self.strict({**LIB, ".github/workflows/ci.yml": wf("cargo test", env=env)})["result"], "pass")

    def test_warnings_denied_in_the_crate_is_strict(self):
        files = {**LIB, "src/lib.rs": "#![deny(warnings)]\npub fn a() {}\n", ".github/workflows/ci.yml": wf("cargo test")}
        self.assertEqual(self.strict(files)["result"], "pass")

    def test_plain_builds_are_not_strict(self):
        got = self.strict({**LIB, ".github/workflows/ci.yml": wf("cargo test", "cargo clippy")})
        self.assertEqual(got["result"], "fail")
        self.assertIn("-D warnings", got["detail"])
        # `cargo test -- -D warnings` hands the flag to the test binary, not to rustc
        self.assertEqual(self.strict({**LIB, ".github/workflows/ci.yml": wf("cargo test -- -D warnings")})["result"],
                         "fail")


BANS = 'disallowed-methods = [{ path = "std::env::var", reason = "read settings" }]\n'


class BannedApiTest(unittest.TestCase):
    def banned(self, files):
        got = checks_of(run(files, APP), "app")
        return got["l1.banned_api_list"]["result"], got["l2.custom_rules_present"]["result"]

    def test_a_disallowed_list_counts_when_clippy_denies_warnings_in_ci(self):
        files = {**LIB, "clippy.toml": BANS, ".github/workflows/ci.yml": wf("cargo clippy --all-targets -- -D warnings")}
        self.assertEqual(self.banned(files), ("pass", "pass"))

    def test_a_warn_only_list_bans_nothing(self):
        files = {**LIB, "clippy.toml": BANS, ".github/workflows/ci.yml": wf("cargo clippy --all-targets")}
        self.assertEqual(self.banned(files), ("fail", "fail"))
        got = checks_of(run(files, APP), "app")["l1.banned_api_list"]
        self.assertIn("only warn", got["detail"])

    def test_a_deny_level_makes_it_gate(self):
        files = {**LIB, "Cargo.toml": LIB["Cargo.toml"] + '\n[lints.clippy]\ndisallowed_methods = "deny"\n',
                 "clippy.toml": BANS, ".github/workflows/ci.yml": wf("cargo clippy")}
        self.assertEqual(self.banned(files), ("pass", "pass"))

    def test_a_silenced_crate_bans_nothing(self):
        files = {**LIB, "src/lib.rs": "#![allow(clippy::all)]\npub fn a() {}\n", "clippy.toml": BANS,
                 ".github/workflows/ci.yml": wf("cargo clippy -- -D warnings")}
        self.assertEqual(self.banned(files), ("fail", "fail"))

    def test_cargo_deny_bans_count_when_ci_runs_them(self):
        deny = '[bans]\ndeny = [{ name = "openssl" }]\n'
        files = {**LIB, "deny.toml": deny, ".github/workflows/ci.yml": wf("cargo test", "cargo deny check bans")}
        self.assertEqual(self.banned(files)[0], "pass")
        files = {**LIB, "deny.toml": deny, ".github/workflows/ci.yml": wf("cargo test", "cargo deny check licenses")}
        self.assertEqual(self.banned(files)[0], "fail")

    def test_dylint_run_in_ci_is_a_project_rule(self):
        files = {**LIB, "Cargo.toml": LIB["Cargo.toml"] + '\n[workspace.metadata.dylint]\nlibraries = [{ path = "lints" }]\n',
                 ".github/workflows/ci.yml": wf("cargo test", "cargo dylint --all")}
        self.assertEqual(self.banned(files), ("fail", "pass"))


if __name__ == "__main__":
    unittest.main()
