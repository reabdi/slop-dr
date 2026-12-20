"""0.41.0 audit accuracy: a clippy ban list gated by a local task runner (`cargo xtask ci`) counts as configured,
`cargo run -p xtask -- <task>` is followed like the alias, `--features` picks the optional dependencies a cargo
build compiles, `cargo doc` is a read command that credits nothing, and yarn and bun pass the words after a
script's name on to it. Invented repos only."""
import unittest

from slopdr import adapters
from slopdr.check import list_files
from tests.helpers import make_repo
from tests.test_0400_rust import (
    APP,
    BANS,
    LIB,
    WS,
    WS_COMPS,
    checks_of,
    results,
    run,
    wf,
)

XTASK_CI = '''fn cmd_ci() -> Result<(), String> {
    let steps = vec![
        ("fmt", Box::new(|| cargo_step(&["fmt", "--all", "--", "--check"]))),
        ("clippy", Box::new(|| cargo_step(&["clippy", "--workspace", "--all-targets", "--", "-D", "warnings"]))),
    ];
    Ok(())
}

fn main() {
    let task = std::env::args().nth(1).unwrap_or_default();
    match task.as_str() {
        "ci" => cmd_ci().unwrap(),
        _ => {}
    }
}
'''
# a workspace with a ban list, an xtask crate that runs clippy -D warnings, and a CI that never runs it
XTASK_WS = {"Cargo.toml": '[workspace]\nmembers = ["app", "xtask"]\n',
            ".cargo/config.toml": '[alias]\nxtask = "run -p xtask --"\n',
            "clippy.toml": BANS, "app/Cargo.toml": '[package]\nname = "app"\nversion = "0.1.0"\n',
            "app/src/lib.rs": "pub fn a() {}\n", "xtask/Cargo.toml": '[package]\nname = "xtask"\nversion = "0.1.0"\n',
            "xtask/src/main.rs": XTASK_CI}
XTASK_COMPS = [{"name": "app", "stack": "rust", "paths": ["app/**"]}]


class LocalRunnerBanListTest(unittest.TestCase):
    def checks(self, files):
        return checks_of(run(files, XTASK_COMPS), "app")

    def test_a_ban_list_gated_by_an_xtask_counts_as_configured_not_in_ci(self):
        got = self.checks({**XTASK_WS, ".github/workflows/ci.yml": wf("cargo fmt --check")})
        self.assertEqual((got["l1.banned_api_list"]["result"], got["l2.custom_rules_present"]["result"]),
                         ("pass", "fail"))  # a banned-API list, but not a custom rule set: only a local run enforces it
        # configured is not in CI: no CI run reaches clippy
        self.assertNotEqual(got["l2.linter_in_ci"]["result"], "pass")

    def test_an_xtask_without_the_deny_does_not_gate(self):
        files = {**XTASK_WS, "xtask/src/main.rs": XTASK_CI.replace(', "--", "-D", "warnings"', ""),
                 ".github/workflows/ci.yml": wf("cargo fmt --check")}
        self.assertEqual(self.checks(files)["l1.banned_api_list"]["result"], "fail")

    def test_ci_running_the_xtask_written_out_runs_clippy(self):
        for cmd in ("cargo xtask ci", "cargo run -p xtask -- ci", "cargo run --package xtask -- ci"):
            got = self.checks({**XTASK_WS, ".github/workflows/ci.yml": wf(cmd)})
            self.assertEqual(got["l2.linter_in_ci"]["result"], "pass", cmd)

    def test_cargo_run_of_a_task_the_source_lacks_is_not_read(self):
        repo = make_repo(XTASK_WS)
        listed = frozenset(list_files(repo))
        self.assertIsNone(adapters.task_runs(repo, listed, "cargo run -p xtask -- release", None))
        self.assertIsNone(adapters.task_runs(repo, listed, "cargo run --bin app", None))


class FeaturesTest(unittest.TestCase):
    """An optional path dependency is compiled when a feature turns it on: given, or a default one."""

    def type_checked(self, cli_toml, cmd):
        files = {**WS, "cli/Cargo.toml": '[package]\nname = "cli"\nversion = "0.1.0"\n\n[dependencies]\n'
                 'core = { path = "../core", optional = true }\n' + cli_toml,
                 ".github/workflows/ci.yml": wf(cmd)}
        return results(files, WS_COMPS, "core", "l2.typechecker_in_ci")[0]

    def test_a_feature_naming_the_dependency_builds_it(self):
        self.assertEqual(self.type_checked("", "cargo check -p cli --features core"), "pass")
        self.assertEqual(self.type_checked("", "cargo check -p cli -F core"), "pass")
        self.assertEqual(self.type_checked('\n[features]\nfull = ["dep:core"]\n', "cargo check -p cli --features=full"),
                         "pass")
        self.assertEqual(self.type_checked('\n[features]\nfull = ["dep:core"]\n', 'cargo check -p cli --features "x full"'),
                         "pass")

    def test_a_default_feature_builds_it_unless_turned_off(self):
        default = '\n[features]\ndefault = ["full"]\nfull = ["core"]\n'
        self.assertEqual(self.type_checked(default, "cargo check -p cli"), "pass")
        self.assertNotEqual(self.type_checked(default, "cargo check -p cli --no-default-features"), "pass")

    def test_another_feature_does_not(self):
        self.assertNotEqual(self.type_checked('\n[features]\nfull = ["dep:core"]\nlite = []\n',
                                              "cargo check -p cli --features lite"), "pass")


class CargoDocTest(unittest.TestCase):
    def test_cargo_doc_is_read_and_credits_nothing(self):
        for cmd in ("cargo doc --no-deps", "cargo +nightly doc --all-features", "cargo hack doc --each-feature"):
            got = checks_of(run({**LIB, ".github/workflows/ci.yml": wf(cmd)}, APP), "app")
            self.assertEqual((got["l2.typechecker_in_ci"]["result"], got["l3.verify_in_ci"]["result"]),
                             ("fail", "fail"), cmd)


class ScriptArgsTest(unittest.TestCase):
    def setUp(self):
        self.repo = make_repo({"package.json": '{"scripts": {"test": "vitest run", "lint": "eslint ."}}',
                               "a.ts": "export const a = 1\n"})
        self.files = list_files(self.repo)

    def follow(self, cmd):
        return adapters.follow_scripts(self.repo, [(cmd, None)], files=self.files)[1:]

    def test_the_words_after_the_script_name_reach_the_script(self):
        self.assertEqual(self.follow("npm run test -- --coverage"), [("vitest run --coverage", None)])
        self.assertEqual(self.follow("yarn test --coverage"), [("vitest run --coverage", None)])
        self.assertEqual(self.follow("yarn run lint --max-warnings 0"), [("eslint . --max-warnings 0", None)])
        self.assertEqual(self.follow("pnpm run lint -- --max-warnings 0"), [("eslint . --max-warnings 0", None)])
        self.assertEqual(self.follow("bun run test -- --bail"), [("vitest run --bail", None)])
        # npm keeps the flags before `--` for itself
        self.assertEqual(self.follow("npm run test --silent"), [("vitest run", None)])


class VariableManifestPathTest(unittest.TestCase):
    """0.42: `--manifest-path "$BASE_DIR/Cargo.toml"` is an unknown place, but a `-p` still limits the build to
    the crate it names; without one the variable may be this repo, so every crate is reached. A Windows step's
    backslashed manifest path names its crate."""

    def test_a_package_limits_a_manifest_under_a_variable(self):
        for cmd, want in (('cargo build --manifest-path "$BASE_DIR/Cargo.toml" -p cli', ("fail", "pass")),
                          ("cargo check -C $DIR -p cli", ("fail", "pass")),
                          ("cargo build --manifest-path .\\cli\\Cargo.toml", ("fail", "pass")),
                          ('cargo build --manifest-path "$BASE_DIR/Cargo.toml"', ("pass", "pass"))):
            got = run({**WS, ".github/workflows/ci.yml": wf(cmd)}, WS_COMPS)
            self.assertEqual(tuple(checks_of(got, n)["l2.typechecker_in_ci"]["result"] for n in ("core", "cli")),
                             want, cmd)


if __name__ == "__main__":
    unittest.main()
