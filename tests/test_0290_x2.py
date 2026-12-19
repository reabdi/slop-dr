"""Tool configs (JSONC oxlint ignores, pyrefly, rule shapes, dead golangci configs, clippy allow-all)."""
import json
import unittest

from tests.test_runners_tools import checks_of, ci, facts_of, pkg, run

PKG = {"name": "p", "paths": ["packages/p/**"]}
PY_ROOT = {"name": "root", "stack": "python", "kind": "library", "paths": ["**"]}
WEB = {"name": "web", "paths": ["src/**"]}


class OxlintJsoncIgnoresTest(unittest.TestCase):
    """A comment in .oxlintrc.json is no ignore pattern."""

    def linter(self, config):
        files = {".oxlintrc.json": config, "packages/p/src/a.ts": "x\n", "package.json": pkg(lint="oxlint .")}
        return facts_of("typescript", files, PKG)["linter"]

    def test_comment_is_not_a_pattern(self):
        config = ('{\n  // never lint `packages/` output folders: see "dist"\n  /* or `packages/` */\n'
                  '  "ignorePatterns": [\n    // `packages/`\n    "**/dist/**"\n  ]\n}\n')
        self.assertEqual(self.linter(config), "oxlint")

    def test_real_pattern_still_ignores(self):
        self.assertIsNone(self.linter('{\n  // all\n  "ignorePatterns": ["packages/**"]\n}\n'))


class PyreflyTest(unittest.TestCase):
    """pyrefly is a Python type checker; preset "all" or "strict" is strict."""

    def checks(self, files):
        files = {"src/p/m.py": "x = 1\n", ".github/workflows/ci.yml": ci("pyrefly check"), **files}
        return checks_of(run(files, [PY_ROOT]), "root")

    def test_pyproject_preset_all(self):
        got = self.checks({"pyproject.toml": '[project]\nname = "p"\n\n[tool.pyrefly]\npreset = "all"\n'})
        for key in ("l2.typechecker_configured", "l2.typechecker_in_ci", "l2.typechecker_strict"):
            self.assertEqual(got[key]["result"], "pass", key)

    def test_pyrefly_toml_default_preset_is_not_strict(self):
        got = self.checks({"pyproject.toml": '[project]\nname = "p"\n', "pyrefly.toml": 'project-includes = ["src"]\n'})
        self.assertEqual(got["l2.typechecker_configured"]["result"], "pass")
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass")
        self.assertEqual(got["l2.typechecker_strict"]["result"], "fail")

    def test_excludes_leave_the_component_out(self):
        got = self.checks({"pyproject.toml": '[tool.pyrefly]\nproject-excludes = ["src"]\n'})
        self.assertNotEqual(got["l2.typechecker_configured"]["result"], "pass")


class EveryNodeSelectorTest(unittest.TestCase):
    """A restricted-syntax selector matching every node bans a file type, not an API."""

    def facts(self, entries):
        config = ("export default [{files: ['src/**/*.js'], rules: {'no-restricted-syntax': ['error', "
                  + entries + "]}}];\n")
        return facts_of("typescript", {"eslint.config.js": config, "src/a.js": "x\n"}, WEB)

    def test_every_node_is_no_banned_api(self):
        for entries in ("{selector: '*', message: 'write TypeScript'}", "'Program'",
                        '{message: "TS only", selector: "Program"}'):
            got = self.facts(entries)
            self.assertFalse(got["banned_api"], entries)
            self.assertTrue(got["custom_rules"], entries)

    def test_a_real_selector_beside_it_still_bans(self):
        self.assertTrue(self.facts("{selector: '*'}, {selector: 'CallExpression[callee.name=\"eval\"]'}")["banned_api"])


class OwnRestrictedImportsTest(unittest.TestCase):
    """A restricted-imports ban of the repo's own modules is a custom rule."""

    def custom(self, patterns, files=("src/**/*.ts",)):
        config = json.dumps({"overrides": [
            {"files": list(files), "rules": {"no-restricted-imports": ["error", {"patterns": patterns}]}},
            {"files": ["src/**/*.test.ts"], "rules": {"no-restricted-imports": "off"}}]})
        repo = {".oxlintrc.json": config, "src/a.ts": "x\n", "src/a.test.ts": "x\n", "package.json": pkg(lint="oxlint")}
        return facts_of("typescript", repo, {"name": "r", "paths": ["src/**"]})["custom_rules"]

    def test_own_alias_and_relative_barrels(self):
        self.assertTrue(self.custom([{"regex": "^#(core|http)(/index)?$", "message": "no barrels"}]))
        self.assertTrue(self.custom([{"group": ["#core/index"], "message": "no barrels"}]))

    def test_relative_barrel_ban_is_not(self):
        # `paths: [".", "../index"]` is generic import hygiene
        self.assertFalse(self.custom([{"regex": "^\\./index$", "message": "no barrels"}]))
        self.assertFalse(self.custom([{"group": ["../*/index"], "message": "no barrels"}]))

    def test_third_party_ban_is_not(self):
        self.assertFalse(self.custom([{"group": ["lodash/*"], "message": "use lodash-es (./x is wrong)"}]))

    def test_workspace_package_by_name_is_not(self):
        config = json.dumps({"rules": {"no-restricted-imports": ["error", {"paths": [
            {"name": "app", "message": "import the source directly"}]}]}})
        repo = {".oxlintrc.json": config, "package.json": json.dumps({"name": "root", "workspaces": ["packages/*"],
                                                                      "scripts": {"lint": "oxlint"}}),
                "packages/app/package.json": json.dumps({"name": "app"}), "packages/p/src/a.ts": "x\n"}
        self.assertFalse(facts_of("typescript", repo, PKG)["custom_rules"])

    def test_rule_switched_off_for_every_file_is_not(self):
        self.assertFalse(self.custom([{"regex": "^#core$"}], files=["src/**/*.test.ts"]))


GO_MOD = {"go.mod": "module example.test/shop\n\ngo 1.23\n", "cart/cart.go": "package cart\n"}
GOLANGCI = ('version: "2"\nlinters:\n  enable:\n    - forbidigo\n  settings:\n    forbidigo:\n      forbid:\n'
            "        - pattern: '^fmt\\\\.Print.*$'\n")
SHOP = [{"name": "shop", "stack": "go", "kind": "library", "paths": ["**"]}]


class DeadGolangciTest(unittest.TestCase):
    """A golangci-lint config nothing runs lints nothing; the linter CI runs is named."""

    def checks(self, steps, **more):
        wf = "on: [pull_request]\njobs:\n  lint:\n    steps:\n" + steps
        return checks_of(run({**GO_MOD, ".golangci.yml": GOLANGCI, ".github/workflows/ci.yml": wf, **more}, SHOP),
                         "shop")

    def test_dead_config_and_staticcheck_in_ci(self):
        got = self.checks("      - uses: dominikh/staticcheck-action@v1\n")
        self.assertEqual(got["l2.linter_configured"]["result"], "pass")
        self.assertIn("staticcheck", json.dumps(got["l2.linter_configured"]))
        self.assertNotIn("golangci", json.dumps(got["l2.linter_configured"]))
        self.assertNotEqual(got["l1.banned_api_list"]["result"], "pass")

    def test_dead_config_alone_is_no_linter(self):
        got = self.checks("      - run: go test ./...\n")
        self.assertEqual(got["l2.linter_configured"]["result"], "fail")
        self.assertIn("lints nothing", json.dumps(got["l2.linter_configured"]))

    def test_a_makefile_recipe_keeps_it(self):
        got = self.checks("      - run: go test ./...\n", Makefile="lint:\n\tgolangci-lint run\n")
        self.assertEqual(got["l2.linter_configured"]["result"], "pass")
        self.assertEqual(got["l1.banned_api_list"]["result"], "pass")


class CargoLintsAllowAllTest(unittest.TestCase):
    """`[workspace.lints.clippy] all = "allow"` voids clippy.toml's disallowed-* credit."""

    def facts(self, root_lints):
        files = {"clippy.toml": 'disallowed-methods = [{ path = "std::process::exit", reason = "x" }]\n',
                 ".cargo/config.toml": '[build]\nrustflags = ["-Dwarnings"]\n', "Cargo.toml": '[workspace]\nmembers = ["v"]\n\n' + root_lints,
                 "v/Cargo.toml": "[package]\nname = 'v'\n\n[lints]\nworkspace = true\n", "v/src/lib.rs": "pub fn a() {}\n"}
        got = facts_of("generic", files, {"name": "v", "paths": ["v/**"]})
        return got["banned_api"] or got["custom_rules"]

    def test_allow_all_voids_the_list(self):
        for lints in ('[workspace.lints.clippy]\nall = "allow"\n',
                      '[workspace.lints.clippy]\nall = { level = "allow", priority = -1 }\n',
                      '[workspace.lints.rust]\nwarnings = "allow"\n'):
            self.assertFalse(self.facts(lints), lints)

    def test_narrow_or_restored_keeps_it(self):
        for lints in ("", '[workspace.lints.clippy]\nall = "warn"\nneedless_return = "allow"\n',
                      '[workspace.lints.clippy]\nall = "allow"\nstyle = "warn"\n',
                      '[workspace.lints.clippy]\nall = { level = "allow", priority = -1 }\ndisallowed_methods = "deny"\n'):
            self.assertTrue(self.facts(lints), lints)
