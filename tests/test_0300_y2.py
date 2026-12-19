import json
import unittest

from tests.test_runners_tools import checks_of, ci, facts_of, run

RUST = {"Cargo.toml": '[package]\nname = "app"\nversion = "0.1.0"\n', "src/lib.rs": "pub fn a() {}\n"}
APP = {"name": "app", "paths": ["**"]}


class ClippyCommentFirstTest(unittest.TestCase):
    """A disallowed-methods list whose first entry follows a comment line is read."""

    def banned(self, toml):
        got = facts_of("generic", {**RUST, "clippy.toml": toml, ".cargo/config.toml": '[build]\nrustflags = ["-Dwarnings"]\n'},
                       APP)
        return got["banned_api"], got["custom_rules"]

    def test_comment_before_first_entry(self):
        toml = 'disallowed-methods = [\n  # why\n  { path = "std::env::set_var", reason = "x" },\n]\n'
        self.assertEqual(self.banned(toml), (True, True))

    def test_comments_only_is_empty(self):
        self.assertEqual(self.banned('disallowed-methods = [\n  # { path = "a::b" },\n]\n'), (False, False))


TS = {"package.json": json.dumps({"scripts": {"lint:deno": 'deno lint --config="deno.lint.json" ./src'}}),
      "src/a.ts": "export const a = 1\n", "scripts/b.ts": "export const b = 1\n",
      "tsconfig.json": json.dumps({"compilerOptions": {"strict": True}})}
COMPS = [{"name": "lib", "stack": "typescript", "paths": ["src/**"]},
         {"name": "scripts", "stack": "typescript", "paths": ["scripts/**"]}]


class DenoLintTest(unittest.TestCase):
    """`deno lint` is a linter for the paths it lints; a deno.json `lint` section configures it."""

    def results(self, files, name):
        got = checks_of(run(files, COMPS), name)
        return got["l2.linter_configured"]["result"], got["l2.linter_in_ci"]["result"]

    def test_script_run_in_ci(self):
        files = {**TS, ".github/workflows/ci.yml": ci("pnpm run lint:deno")}
        self.assertEqual(self.results(files, "lib"), ("pass", "pass"))
        self.assertEqual(self.results(files, "scripts")[0], "fail")  # ./src only

    def test_deno_json_lint_section(self):
        files = {**TS, "package.json": "{}", "deno.json": json.dumps({"lint": {"rules": {"tags": ["recommended"]}}})}
        self.assertEqual(facts_of("typescript", files, {"name": "lib", "paths": ["src/**"]})["linter"], "deno lint")

    def test_deno_json_without_lint_is_none(self):
        files = {**TS, "package.json": "{}", "deno.json": json.dumps({"tasks": {}})}
        self.assertIsNone(facts_of("typescript", files, {"name": "lib", "paths": ["src/**"]})["linter"])


class TsconfigCodeTest(unittest.TestCase):
    """A tsconfig that checks none of the component's other sources and under half of its
    tests (one .ts test beside .js code and .js tests) configures no type checker for it."""

    def configured(self, include, extra):
        files = {"tsconfig.json": json.dumps({"include": include}), **extra}
        got = checks_of(run(files, [{"name": "root", "stack": "typescript", "paths": ["**"]}]), "root")
        return got["l2.typechecker_configured"]

    def test_one_ts_test_of_js_code(self):
        got = self.configured(["test/**/*.ts"], {"cli.js": "x\n", "test/a.test.ts": "x\n", "test/b.test.js": "x\n",
                                                 "test/c.test.js": "x\n"})
        self.assertEqual(got["result"], "fail")
        self.assertIn("but 1 of its 3 test files", got["detail"])

    def test_declaration_file_counts(self):
        self.assertEqual(self.configured(["*.d.ts"], {"index.js": "x\n", "index.d.ts": "export {}\n"})["result"],
                         "pass")

    def test_test_package_passes(self):  # a package of tests beside a vitest config
        got = self.configured(["tests"], {"vitest.config.js": "x\n", "tests/a.spec.ts": "x\n"})
        self.assertEqual(got["result"], "pass")


FORBID = "#!/usr/bin/env bash\nset -euo pipefail\n\n! rg \\\n  --glob !CHANGELOG.md \\\n  --ignore-case \\\n  'dbg!|todo' \\\n  .\n"
GEN = [{"name": "app", "stack": "generic", "paths": ["Cargo.toml", "src/**"]},
       {"name": "sh", "stack": "generic", "paths": ["www/install.sh"]}]


class BanScriptTest(unittest.TestCase):
    """A CI script that searches the source with rg/grep and fails on a match bans those APIs."""

    def results(self, script, step="./bin/forbid", name="app"):
        files = {**RUST, "www/install.sh": "echo hi\n", "bin/forbid": script,
                 ".github/workflows/ci.yml": ci("cargo clippy -- -D warnings", step)}
        got = checks_of(run(files, GEN), name)
        return got["l1.banned_api_list"]["result"], got["l2.custom_rules_present"]["result"]

    def test_negated_rg_script(self):
        self.assertEqual(self.results(FORBID), ("pass", "pass"))

    def test_shell_only_component_not_credited(self):
        self.assertEqual(self.results(FORBID, name="sh"), ("fail", "fail"))

    def test_grep_then_exit(self):
        script = "#!/bin/sh\nif grep -rn 'unwrap()' src; then\n  echo found\n  exit 1\nfi\n"
        self.assertEqual(self.results(script), ("pass", "pass"))

    def test_search_elsewhere_or_not_failing(self):
        self.assertEqual(self.results("#!/bin/sh\n! rg 'dbg!' docs\n"), ("fail", "fail"))
        self.assertEqual(self.results("#!/bin/sh\nrg 'dbg!' . || true\n"), ("fail", "fail"))

    def test_inline_step(self):
        self.assertEqual(self.results("", step="\"! grep -rE 'dbg!' src\""), ("pass", "pass"))


PY = {"pkg/__init__.py": "x = 1\n"}
PYC = {"name": "root", "paths": ["**"]}


class MypyStrictTest(unittest.TestCase):
    """"mypy strict mode is off" names the flags left out; mypy strict counts beside
    ty; warn_redundant_casts = false (it checks no types) does not void strict."""

    def facts(self, toml):
        return facts_of("python", {**PY, "pyproject.toml": toml}, PYC)

    def test_missing_flags_named(self):
        got = self.facts("[tool.mypy]\nwarn_unused_ignores = true\ndisallow_untyped_defs = true\n")
        self.assertFalse(got["strict"])
        self.assertIn("strict_equality", got["strict_detail"])
        self.assertIn("extra_checks", got["strict_detail"])
        self.assertNotIn("disallow_untyped_defs", got["strict_detail"])

    def test_mypy_strict_beside_ty(self):
        got = self.facts("[tool.mypy]\nstrict = true\nwarn_redundant_casts = false\n\n[tool.ty]\n")
        self.assertTrue(got["strict"], got["strict_detail"])
        self.assertIsNone(got["strict_na"])

    def test_return_any_off_still_voids(self):
        self.assertFalse(self.facts("[tool.mypy]\nstrict = true\nwarn_return_any = false\n")["strict"])


if __name__ == "__main__":
    unittest.main()
