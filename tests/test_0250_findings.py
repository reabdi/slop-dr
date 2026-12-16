"""Findings and suppressions (invented repos only)."""
import json
import unittest

from slopdr import audit
from tests.helpers import make_repo
from tests.test_findings import kinds

ALLOW = "#[" + "allow("  # built, so the repo's own suppression scan does not count them
EXPECT_ERROR = "// @ts-" + "expect-error"


def not_in_ci(files, word):
    return [f for f in kinds(audit.run_audit(make_repo(files), write=False)).get("not_in_ci", []) if word in f["text"]]


def suppressions(files):
    found = [f for f in audit.run_audit(make_repo(files), write=False)["findings"] if f["kind"] == "suppressions"]
    return found[0]["text"] if found else None


HOOKS = """repos:
- repo: https://github.com/gitleaks/gitleaks
  rev: v8
  hooks:
  - id: gitleaks
- repo: https://github.com/golangci/golangci-lint
  rev: v1
  hooks:
  - id: golangci-lint
  - id: golangci-lint-fmt
- repo: local
  hooks:
  - id: lint
    entry: make lint
"""
GO = {"go.mod": "module x\n", "main.go": "package main\n", ".pre-commit-config.yaml": HOOKS,
      ".github/workflows/ci.yml": "on: [pull_request]\njobs:\n  lint:\n    runs-on: x\n    steps:\n"
                                  "      - uses: golangci/golangci-lint-action@v9\n      - run: make lint\n"}


class PreCommitHooksTest(unittest.TestCase):
    def test_names_only_the_hooks_whose_tool_no_ci_step_runs(self):
        found = not_in_ci(GO, "pre-commit hooks")
        self.assertEqual(len(found), 1, found)
        self.assertIn("pre-commit hooks (gitleaks)", found[0]["text"])

    def test_no_finding_when_ci_runs_every_hook_tool(self):
        files = {**GO, ".github/workflows/ci.yml": GO[".github/workflows/ci.yml"] + "      - run: gitleaks detect\n"}
        self.assertEqual(not_in_ci(files, "pre-commit hooks"), [])


MACROS = 'use quote::quote;\nfn gen() {\n    quote_spanned! {span=>\n' + "".join(
    f"        {ALLOW}warnings)]\n        fn f{i}() {{}}\n" for i in range(4)) + "    };\n    quote!(\n" + "".join(
    f"        {ALLOW}dead_code)]\n" for i in range(3)) + "    )\n}\n"
RUST = {".slop-dr/config.json": json.dumps({"version": 1, "components": [
    {"name": "m", "stack": "generic", "paths": ["**"]}]}), "Cargo.toml": '[package]\nname = "m"\n', "src/lib.rs": MACROS + "".join(
    f"{ALLOW}dead_code)]\nfn own{i}() {{}}\n" for i in range(3))}


class ProcMacroTest(unittest.TestCase):
    def test_allows_inside_quote_macros_are_generated(self):
        self.assertIn("3 suppression comments", suppressions(RUST))

    def test_quote_output_alone_is_no_hot_spot(self):
        self.assertIsNone(suppressions({**RUST, "src/lib.rs": MACROS}))


TS = {"package.json": json.dumps({"name": "x", "scripts": {"type": "tsc --noEmit"}}),
      "tsconfig.json": json.dumps({"compilerOptions": {"strict": True}, "include": ["src"],
                                   "exclude": ["src/__tests__"]}),
      "src/a.ts": "export const a = 1;\n",
      "src/__tests__/a.test.ts": "".join(f"{EXPECT_ERROR}\nconst b{i}: number = 'x';\n" for i in range(3)),
      ".github/workflows/ci.yml": "on: [pull_request]\njobs:\n  t:\n    runs-on: x\n    steps:\n"
                                  "      - run: npx tsc --noEmit\n"}


class TsExpectErrorScopeTest(unittest.TestCase):
    def test_no_claim_for_files_no_ci_tsc_run_checks(self):
        text = suppressions(TS)
        self.assertNotIn("already fail CI (tsc)", text)
        self.assertIn("src/__tests__/a.test.ts", text)
        self.assertIn("no CI tsc run checks", text)

    def test_no_unchecked_claim_when_ci_runs_a_task_runner(self):
        # `turbo run build-types` runs tsc in each package, which this scan cannot follow
        # (a target no package has runs nothing, so the runner needs a script that runs tsc)
        files = {**TS, ".github/workflows/ci.yml": TS[".github/workflows/ci.yml"] + "      - run: pnpm turbo run build-types\n",
                 "package.json": json.dumps({"name": "x", "scripts": {"type": "tsc --noEmit", "build-types": "tsc -b"}})}
        self.assertNotIn("no CI tsc run checks", suppressions(files) or "")
        self.assertIn("no CI tsc run checks", suppressions(TS))  # without the runner the claim stands

    def test_claim_kept_for_checked_files(self):
        files = {**TS, "tsconfig.json": json.dumps({"compilerOptions": {"strict": True}, "include": ["src"]})}
        self.assertIn("stale ts-expect-error comments already fail CI (tsc)", suppressions(files))


DENY = """on: [pull_request]
jobs:
  test:
    runs-on: x
    steps:
      - run: cargo test
  deny-check:
    runs-on: x
    continue-on-error: ${{ matrix.checks == 'advisories' }}
    strategy:
      matrix:
        checks: [advisories, bans]
    steps:
      - uses: EmbarkStudios/cargo-deny-action@v2
"""


class SecurityGateTest(unittest.TestCase):
    def test_a_security_gate_on_continue_on_error_cannot_fail(self):
        files = {"Cargo.toml": '[package]\nname = "m"\n', "src/lib.rs": "pub fn a() {}\n", "deny.toml": "",
                 ".github/workflows/ci.yml": DENY}
        found = not_in_ci(files, "cargo-deny")
        self.assertEqual(len(found), 1, found)
        self.assertIn("cargo-deny runs in CI but cannot fail", found[0]["text"])
        self.assertIn("continue-on-error", found[0]["text"])
        self.assertIn("ci.yml:9", found[0]["evidence"])

    def test_a_blocking_security_gate_is_no_finding(self):
        files = {"Cargo.toml": '[package]\nname = "m"\n', "src/lib.rs": "pub fn a() {}\n",
                 ".github/workflows/ci.yml": DENY.replace("    continue-on-error: ${{ matrix.checks == 'advisories' }}\n",
                                                          "")}
        self.assertEqual(not_in_ci(files, "cargo-deny"), [])

    def test_a_comment_naming_a_scanner_is_no_scan(self):
        files = {"Cargo.toml": '[package]\nname = "m"\n', "src/lib.rs": "pub fn a() {}\n",
                 ".github/workflows/ci.yml": DENY.replace("cargo-deny-action@v2", "cache@v4  # zizmor: ignore[x]")}
        self.assertEqual(not_in_ci(files, "zizmor"), [])


if __name__ == "__main__":
    unittest.main()
