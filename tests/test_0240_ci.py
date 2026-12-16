"""CI reading."""
import json
import re
import unittest

from slopdr.adapters import TOOL_CONFIGS
from tests.test_closed_world import checks


def ts_pkg(name):
    return {f"packages/{name}/package.json": json.dumps({"name": name, "scripts": {"test": "vitest run"}}),
            f"packages/{name}/src/index.ts": "export const x = 1;\n",
            f"packages/{name}/src/index.test.ts": "import { x } from './index';\n"}


WORKSPACE = {"package.json": json.dumps({"name": "repo", "private": True}),
             "pnpm-workspace.yaml": "packages:\n  - packages/*\n", **ts_pkg("alpha"), **ts_pkg("beta")}
TS_COMPS = [{"name": n, "paths": [f"packages/{n}/**"], "stack": "typescript"} for n in ("alpha", "beta")]


def shard_matrix(values):
    return ("on: [push, pull_request]\njobs:\n  test:\n    runs-on: x\n    strategy:\n      matrix:\n"
            f"        shard: {values}\n    steps:\n      - run: pnpm install\n"
            "      - run: pnpm test --filter ${{ matrix.shard }}\n")


class MatrixFilterTest(unittest.TestCase):
    """A filter reaches only the packages it selects; one the audit cannot read is unknown."""

    def test_a_literal_shard_list_reaches_only_the_named_packages(self):
        files = {**WORKSPACE, ".github/workflows/ci.yml": shard_matrix("[alpha, other]")}
        self.assertEqual(checks(files, "alpha", TS_COMPS)["l3.verify_in_ci"]["result"], "pass")
        self.assertNotEqual(checks(files, "beta", TS_COMPS)["l3.verify_in_ci"]["result"], "pass")

    def test_a_matrix_from_a_job_output_is_unknown_reach(self):
        files = {**WORKSPACE, ".github/workflows/ci.yml": shard_matrix("${{ fromJSON(needs.plan.outputs.shards) }}")}
        for name in ("alpha", "beta"):
            self.assertEqual(checks(files, name, TS_COMPS)["l3.verify_in_ci"]["result"], "unknown")


def dir_matrix():
    return shard_matrix("${{ fromJSON(needs.plan.outputs.p) }}").replace(
        "pnpm test --filter ${{ matrix.shard }}", "cd packages/${{ matrix.shard }} && npm test")


class NoTestsTest(unittest.TestCase):
    """A test script that only echoes runs no test; a crate with no test has no suite."""

    def test_an_echo_test_script_runs_no_test(self):
        files = {**WORKSPACE, "packages/beta/package.json": json.dumps(
                     {"name": "beta", "scripts": {"test": "echo 'No tests to run'"}}),
                 ".github/workflows/ci.yml": dir_matrix()}
        self.assertNotEqual(checks(files, "beta", TS_COMPS)["l3.verify_in_ci"]["result"], "pass")
        self.assertEqual(checks(files, "alpha", TS_COMPS)["l3.verify_in_ci"]["result"], "pass")

    def test_a_run_below_a_known_folder_reaches_only_that_folder(self):
        comps = TS_COMPS + [{"name": "app", "paths": ["app/**"], "stack": "typescript"}]
        files = {**WORKSPACE, "app/package.json": json.dumps({"name": "app", "scripts": {"test": "jest"}}),
                 "app/src/a.ts": "export const a = 1;\n", "app/src/a.test.ts": "import { a } from './a';\n",
                 ".github/workflows/ci.yml": dir_matrix()}
        self.assertNotEqual(checks(files, "app", comps)["l3.verify_in_ci"]["result"], "pass")
        self.assertEqual(checks(files, "alpha", comps)["l3.verify_in_ci"]["result"], "pass")

    def test_a_crate_with_no_test_has_no_suite(self):
        comps = [{"name": n, "paths": [f"crates/{n}/**"], "stack": "generic"} for n in ("tested", "bare")]
        files = {"Cargo.toml": '[workspace]\nmembers = ["crates/*"]\n',
                 "crates/tested/Cargo.toml": '[package]\nname = "tested"\n',
                 "crates/tested/src/lib.rs": "pub fn f() {}\n#[cfg(test)]\nmod t {\n    #[tokio::test]\n"
                                             "    async fn x() {}\n}\n",
                 "crates/bare/Cargo.toml": '[package]\nname = "bare"\n',
                 "crates/bare/src/lib.rs": "/// ```ignore\n/// f();\n/// ```\npub fn f() {}\n",
                 ".github/workflows/ci.yml": "on: [push, pull_request]\njobs:\n  t:\n    runs-on: x\n    steps:\n"
                                             "      - run: cargo test --workspace\n"}
        self.assertEqual(checks(files, "tested", comps)["l3.verify_in_ci"]["result"], "pass")
        self.assertNotEqual(checks(files, "bare", comps)["l3.verify_in_ci"]["result"], "pass")
        doctest = {**files, "crates/bare/src/lib.rs": "/// ```\n/// bare::f();\n/// ```\npub fn f() {}\n"}
        self.assertEqual(checks(doctest, "bare", comps)["l3.verify_in_ci"]["result"], "pass")


class NestTest(unittest.TestCase):
    """Scope before credit left a Nest app's install-time `nest start` as the only type check: tsc's builder
    type-checks; swc's does not."""

    def files(self, cli="{}"):
        pkg = {"name": "api", "scripts": {"postinstall": "cross-env GEN=true nest start", "test": "jest"}}
        return {"package.json": json.dumps({"name": "repo", "private": True}),
                "pnpm-workspace.yaml": "packages:\n  - api\n", "api/package.json": json.dumps(pkg),
                "api/nest-cli.json": cli, "api/tsconfig.json": '{"compilerOptions": {"strict": true}}',
                "api/src/main.ts": "export const x = 1;\n",
                ".github/workflows/ci.yml": "on: [push, pull_request]\njobs:\n  t:\n    runs-on: x\n    steps:\n"
                                            "      - run: pnpm install\n"}

    def test_nest_start_type_checks(self):
        comps = [{"name": "api", "paths": ["api/**"], "stack": "typescript"}]
        self.assertEqual(checks(self.files(), "api", comps)["l2.typechecker_in_ci"]["result"], "pass")
        swc = self.files('{"compilerOptions": {"builder": "swc"}}')
        self.assertNotEqual(checks(swc, "api", comps)["l2.typechecker_in_ci"]["result"], "pass")


class TurboTagTest(unittest.TestCase):
    """Vercel CI runs the turbo tasks tagged ci; root tasks are the root package's scripts."""

    def files(self, said=True):
        pkg = {"name": "alpha", "scripts": {"type-check": "tsc --noEmit", "test": "vitest run"}}
        return {**WORKSPACE, "packages/alpha/package.json": json.dumps(pkg),
                "packages/alpha/tsconfig.json": '{"compilerOptions": {"strict": true}}',
                "package.json": json.dumps({"name": "repo", "private": True, "scripts": {"lint": "eslint ."}}),
                "eslint.config.js": "export default [{rules: {eqeqeq: 2}}];\n",
                "turbo.json": '{\n  // comment\n  "tasks": {"type-check": {"tags": ["ci"]}, "test": {},\n'
                              '  "//#lint": {"tags": ["ci"]}}\n}\n',
                "CONTRIBUTING.md": "Vercel CI runs every task tagged `ci`.\n" if said else "Run the tests.\n"}

    def test_tagged_tasks_run_in_ci(self):
        got = checks(self.files(), "alpha", TS_COMPS)
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass")
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass")
        # test is not tagged: no credit from Vercel CI
        self.assertNotEqual(got["l3.verify_in_ci"]["result"], "pass")

    def test_node_test_runs_only_the_files_named(self):
        files = {**WORKSPACE, ".github/workflows/ci.yml": "on: [push, pull_request]\njobs:\n  t:\n    runs-on: x\n"
                 "    steps:\n      - run: node --test --test-reporter spec tools/*.test.mjs\n",
                 "tools/a.test.mjs": "x\n"}
        self.assertNotEqual(checks(files, "alpha", TS_COMPS)["l3.verify_in_ci"]["result"], "pass")
        files[".github/workflows/ci.yml"] = files[".github/workflows/ci.yml"].replace(
            "tools/*.test.mjs", "packages/alpha/src/*.test.ts")
        self.assertEqual(checks(files, "alpha", TS_COMPS)["l3.verify_in_ci"]["result"], "pass")

    def test_tags_alone_are_not_ci(self):
        got = checks(self.files(said=False), "alpha", TS_COMPS)
        self.assertNotEqual(got["l2.typechecker_in_ci"]["result"], "pass")



class EslintConfigNameTest(unittest.TestCase):
    def test_a_shared_base_config_is_not_eslints_own(self):
        for name in (".eslintrc", ".eslintrc.json", ".eslintrc.cjs", "eslint.config.mjs"):
            self.assertTrue(re.fullmatch(TOOL_CONFIGS["eslint"], name), name)
        self.assertFalse(re.fullmatch(TOOL_CONFIGS["eslint"], ".eslintrc.shared.json"))


class MergeGroupTest(unittest.TestCase):
    """A merge queue run gates the change."""

    def test_merge_group_gates(self):
        wf = "on: merge_group\njobs:\n  j:\n    runs-on: x\n    steps:\n      - run: ruff check .\n"
        self.assertEqual(checks({".github/workflows/q.yml": wf})["l2.linter_in_ci"]["result"], "pass")


SUPER = """on: [push, pull_request]
jobs:
  j:
    runs-on: x
    steps:
      - uses: super-linter/super-linter/slim@v7
        env:
          VALIDATE_ALL_CODEBASE: false
          VALIDATE_{}: true
          VALIDATE_YAML: true
"""


class SuperLinterTest(unittest.TestCase):
    """Super-linter runs only the VALIDATE_* it is told to."""

    def test_selected_linters_run(self):
        comps = [{"name": "sh", "paths": ["scripts/**"], "stack": "generic"}]
        files = {"scripts/a.sh": "#!/bin/sh\necho hi\n", ".github/workflows/l.yml": SUPER.format("BASH")}
        self.assertEqual(checks(files, "sh", comps)["l2.linter_in_ci"]["result"], "pass")
        files[".github/workflows/l.yml"] = SUPER.format("XML")
        self.assertNotEqual(checks(files, "sh", comps)["l2.linter_in_ci"]["result"], "pass")
        files[".github/workflows/l.yml"] = SUPER.format("SOMETHING_NEW")  # not read: as before
        self.assertNotEqual(checks(files, "sh", comps)["l2.linter_in_ci"]["result"], "pass")


class LintDriverTest(unittest.TestCase):
    """A lint driver CI runs that the audit cannot read makes rule checks unknown."""

    def test_unread_lint_driver(self):
        wf = "on: [push, pull_request]\njobs:\n  j:\n    runs-on: x\n    steps:\n      - run: ./tools/lint --groups=backend\n"
        files = {".github/workflows/ci.yml": wf, "tools/lint": "#!/usr/bin/env python3\nprint('rules')\n"}
        got = checks(files)
        for cid in ("l1.banned_api_list", "l2.custom_rules_present"):
            self.assertEqual(got[cid]["result"], "unknown", cid)
        # a shell lint script the audit reads is judged by what it runs
        files["tools/lint"] = "#!/bin/sh\nruff check .\n"
        self.assertEqual(checks(files)["l2.custom_rules_present"]["result"], "fail")


if __name__ == "__main__":
    unittest.main()
