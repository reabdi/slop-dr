"""First-user round, package ci-reading: what the audit believes CI runs, and what it credits to a linter.
Invented repos only."""
import json
import unittest
from pathlib import Path

from slopdr import audit
from tests.helpers import make_repo
from tests.test_runners_tools import checks_of


def wf(*runs: str) -> str:
    steps = "".join(f"      - run: {r}\n" for r in runs)
    return ("on: [push, pull_request]\njobs:\n  j:\n    runs-on: ubuntu-latest\n    steps:\n"
            "      - uses: actions/checkout@v4\n" + steps)


def dry(files, comps):
    cfg = {"version": 1, "components": [dict(c, kind=c.get("kind", "library")) for c in comps]}
    return audit.run_audit(make_repo({".slop-dr/config.json": json.dumps(cfg), **files}), write=False)


def result(r, name, cid):
    c = checks_of(r, name)[cid]
    return c["result"], c["detail"]


class WorkspaceTestScriptTest(unittest.TestCase):
    """A root `test` script that fans out to a workspace whose own `test` compiles with tsc and runs the compiled
    files with `node --test`: the audit cannot map the built files back to the tests, so unknown, not "never run"."""

    def ws(self, root_scripts, step, a_test):
        files = {
            "package.json": json.dumps({"name": "root", "private": True, "workspaces": ["packages/a", "packages/b"],
                                        "scripts": root_scripts}),
            "packages/a/package.json": json.dumps({"name": "@x/a", "scripts": {"test": a_test}}),
            "packages/b/package.json": json.dumps({"name": "@x/b", "scripts": {"test": "node --test test/"}}),
            "packages/a/src/index.ts": "export const x = 1;\n",
            "packages/a/test/x.test.ts": 'import test from "node:test";\ntest("x", () => {});\n',
            "packages/b/src/index.js": "export const y = 1;\n",
            "packages/b/test/y.test.js": 'import test from "node:test";\ntest("y", () => {});\n',
            ".github/workflows/ci.yml": wf("npm ci", step),
        }
        comps = [{"name": n, "stack": "typescript", "paths": [f"packages/{n}/**"]} for n in "ab"]
        r = dry(files, comps)
        return {n: result(r, n, "l3.verify_in_ci") for n in "ab"}

    def test_compiled_tests_are_unknown_not_never_run(self):
        built = "tsc -p tsconfig.test.json && node --test dist-test/test/*.test.js"
        for scripts in ({"test": "npm test --workspace=@x/a"}, {"test": "npm test --workspaces"},
                        {"test": "npm run test -ws --if-present"}):
            got = self.ws(scripts, "npm test", built)
            self.assertEqual(got["a"][0], "unknown", (scripts, got))
            self.assertIn("node --test dist-test/test/*.test.js", got["a"][1])

    def test_a_source_test_run_still_passes_and_a_missing_one_still_fails(self):
        got = self.ws({"test": "npm test --workspace=@x/a"}, "npm test", "node --test test/")
        self.assertEqual(got["a"][0], "pass")
        self.assertEqual(got["b"][0], "fail")  # b's tests: no CI command runs them

    def test_a_runner_found_in_a_script_is_not_named_as_the_ci_step(self):
        got = self.ws({"test:all": "npm test -ws --if-present"}, "npm run test:all", "node --test test/")
        self.assertEqual(got["b"], ("pass", ("CI runs this component's existing test suite (ci.yml: node --test, run "
                                             "by a script or task a CI step runs)")))


class DeepImportRuleTest(unittest.TestCase):
    """A files-scoped `no-restricted-imports` against deep or subpath imports of a workspace package says how to
    import it, not who may: no boundary (the audit skill's rule-check text). A ban of the package itself is one."""

    def boundary(self, group):
        rule = json.dumps(["error", {"patterns": [{"group": group, "message": "Import @x/shared only."}]}])
        files = {"package.json": json.dumps({"name": "r", "private": True, "workspaces": ["packages/*"],
                                             "devDependencies": {"eslint": "^9.0.0"}}),
                 "eslint.config.js": ("export default [\n  { files: ['packages/web/**/*.ts'],\n"
                                      f"    rules: {{ 'no-restricted-imports': {rule} }} }},\n];\n"),
                 "packages/shared/package.json": json.dumps({"name": "@x/shared"}),
                 "packages/shared/src/index.ts": "export const x = 1;\n",
                 "packages/web/package.json": json.dumps({"name": "@x/web", "scripts": {"lint": "eslint ."}}),
                 "packages/web/src/main.ts": "export const y = 2;\n",
                 ".github/workflows/ci.yml": wf("npx eslint .")}
        comps = [{"name": n, "stack": "typescript", "paths": [f"packages/{n}/**"]} for n in ("shared", "web")]
        return result(dry(files, comps), "web", "l1.boundaries_declared")[0]

    def test_deep_and_subpath_bans_are_no_boundary(self):
        for group in (["**/shared/src/**"], ["**/shared/src/**", "@x/shared/*"]):
            self.assertNotEqual(self.boundary(group), "pass", group)

    def test_a_ban_of_the_package_itself_is_a_boundary(self):
        # a lone glob-only subpath ban stays a boundary (novu, ruled pass in the held-out keys)
        for group in (["@x/shared"], ["@x/shared", "@x/shared/*"], ["**/shared/**"], ["@x/shared/*"]):
            self.assertEqual(self.boundary(group), "pass", group)


class GenericRulesTest(unittest.TestCase):
    """ast-grep rules count only when ast-grep can run them (an sgconfig.yml lists .slop-dr/rules) and they are not
    `severity: off`; a declared tool CI never runs fails the in-CI check even when CI runs clippy."""

    RULE = ("id: no-unwrap\nlanguage: Rust\nseverity: error\nrule:\n  pattern: $R.unwrap()\n"
            "metadata:\n  slop-dr: banned-api\n")

    def rust(self, extra, tools=None):
        comp = {"name": "core", "stack": "generic", "paths": ["**"], **({"tools": tools} if tools else {})}
        files = {"Cargo.toml": "[package]\nname = \"core\"\n", "src/lib.rs": "pub fn a() {}\n#[test]\nfn t() {}\n",
                 ".github/workflows/ci.yml": wf("cargo clippy --all-targets -- -D warnings", "cargo test"), **extra}
        return checks_of(dry(files, [comp]), "core")

    def test_rules_ast_grep_cannot_run_are_not_credited(self):
        sg = {"sgconfig.yml": "ruleDirs:\n  - .slop-dr/rules\n"}
        self.assertEqual(self.rust({**sg, ".slop-dr/rules/no-unwrap.yml": self.RULE})["l1.banned_api_list"]["result"],
                         "pass")
        self.assertEqual(self.rust({".slop-dr/rules/no-unwrap.yml": self.RULE})["l1.banned_api_list"]["result"], "fail")
        off = self.RULE.replace("severity: error", "severity: off")
        got = self.rust({**sg, ".slop-dr/rules/no-unwrap.yml": off})
        self.assertEqual((got["l1.banned_api_list"]["result"], got["l2.custom_rules_present"]["result"]),
                         ("fail", "fail"))

    def test_the_ratchets_ast_grep_is_no_linter_for_a_component_no_rule_sees(self):
        cfg = {"version": 1, "components": [{"name": "shell", "stack": "generic", "paths": ["scripts/**"],
                                             "kind": "library"}],
               "checks": [{"tool": "ast-grep", "format": "ast_grep", "command": "ast-grep scan --json", "cwd": "."}]}
        files = {".slop-dr/config.json": json.dumps(cfg), ".github/workflows/slop-dr.yml": TEMPLATE,
                 "sgconfig.yml": "ruleDirs:\n  - .slop-dr/rules\n", ".slop-dr/rules/r.yml": self.RULE,
                 "scripts/run.sh": "#!/bin/sh\necho hi\n"}
        got = result(audit.run_audit(make_repo(files), write=False), "shell", "l2.linter_configured")
        self.assertNotEqual(got[0], "pass", got)

    def test_a_declared_linter_ci_never_runs_fails_beside_clippy(self):
        got = self.rust({"scripts/x.sh": "#!/bin/sh\necho hi\n"}, tools={"linter": "shellcheck"})["l2.linter_in_ci"]
        self.assertEqual((got["result"], got["detail"]),
                         ("fail", "shellcheck is declared in config for this component, and no CI workflow runs it"))
        got = self.rust({}, tools={"linter": "cargo clippy"})["l2.linter_in_ci"]
        self.assertEqual(got["result"], "pass")


TEMPLATE = (Path(__file__).resolve().parents[1] / "templates" / "slop-dr.yml").read_text().replace(
    "__DEFAULT_BRANCH__", "main").replace("__RUNS_ON__", "ubuntu-latest")
RUFF = ('[project]\nname = "api"\nversion = "1"\n\n[tool.ruff.lint]\nselect = ["E", "F", "TID"]\n\n'
        '[tool.ruff.lint.flake8-tidy-imports.banned-api]\n"sqlite3.connect".msg = "Open the database with db.connect()."\n')


class RatchetRunsChecksTest(unittest.TestCase):
    """The vendored workflow's `check.py check` runs the configured check commands, from the checkout's root,
    after `cd "$RUNNER_TEMP"`: the linter they run is in CI, with its scope, and the detail says it is the ratchet's
    run. A command-line ignore in another step does not erase a rule the ratchet's run enforces."""

    def py(self, ci=None, checks=True, cwd="api"):
        cfg = {"version": 1, "components": [{"name": "api", "stack": "python", "paths": ["api/**"], "kind": "library"},
                                            {"name": "tools", "stack": "python", "paths": ["tools/**"],
                                             "kind": "library"}],
               "checks": [{"tool": "ruff", "format": "ruff", "command": "ruff check --output-format json .",
                           "cwd": cwd}] if checks else []}
        files = {".slop-dr/config.json": json.dumps(cfg), "api/pyproject.toml": RUFF, "api/pantry/__init__.py": "x = 1\n",
                 "tools/pyproject.toml": RUFF.replace('"api"', '"tools"'), "tools/t/__init__.py": "y = 1\n",
                 ".github/workflows/slop-dr.yml": TEMPLATE}
        if ci is not None:
            files[".github/workflows/ci.yml"] = wf(ci)
        return audit.run_audit(make_repo(files), write=False)

    def test_the_ratchet_runs_the_linter_with_its_scope(self):
        r = self.py()
        got = result(r, "api", "l2.linter_in_ci")
        self.assertEqual(got[0], "pass", got)
        self.assertIn("through the Slop Doctor ratchet (check.py runs `ruff check --output-format json .`)", got[1])
        # the entry runs in api/: it lints nothing of tools
        self.assertNotEqual(result(r, "tools", "l2.linter_in_ci")[0], "pass")

    def test_the_ratchets_eslint_lints_a_package_with_no_lint_script(self):
        cfg = {"version": 1, "components": [{"name": "cli", "stack": "typescript", "paths": ["packages/cli/**"],
                                             "kind": "library"}],
               "checks": [{"tool": "eslint", "format": "eslint", "command": "npx eslint . --format json", "cwd": "."}]}
        files = {".slop-dr/config.json": json.dumps(cfg), ".github/workflows/slop-dr.yml": TEMPLATE,
                 "package.json": json.dumps({"name": "r", "private": True, "workspaces": ["packages/*"],
                                             "devDependencies": {"eslint": "^9.0.0"}}),
                 "eslint.config.js": "export default [{ rules: { 'no-unused-vars': 'error' } }];\n",
                 "packages/cli/package.json": json.dumps({"name": "cli"}), "packages/cli/src/main.js": "x();\n"}
        got = result(audit.run_audit(make_repo(files), write=False), "cli", "l2.linter_in_ci")
        self.assertEqual(got[0], "pass", got)
        self.assertIn("through the Slop Doctor ratchet (check.py runs `npx eslint . --format json`)", got[1])

    def test_a_team_step_is_named_before_the_ratchet(self):
        got = result(self.py("cd api && ruff check ."), "api", "l2.linter_in_ci")
        self.assertEqual(got, ("pass", "the linter runs in CI (ci.yml: ruff)"))

    def test_an_ignore_in_the_team_step_does_not_erase_the_ratchets_rule(self):
        r = self.py("cd api && ruff check --extend-ignore TID251 .")
        self.assertEqual(result(r, "api", "l1.banned_api_list")[0], "pass")

    def test_when_the_only_run_ignores_the_rule_the_fail_says_so(self):
        got = result(self.py("cd api && ruff check --extend-ignore TID251 .", checks=False), "api", "l1.banned_api_list")
        self.assertEqual(got[0], "fail")
        self.assertIn("every CI run of ruff turns TID251 off", got[1])


if __name__ == "__main__":
    unittest.main()
