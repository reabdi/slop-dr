"""Config reading in the stacks and drafting."""
import unittest

from tests.test_runners_tools import checks_of, ci, facts_of, pkg, run

SITE = {"name": "site", "paths": ["site/**"]}
FLAT = ("import { defineConfig, globalIgnores } from 'eslint/config'\n"
        "export default defineConfig(\n  %s,\n  {rules: {eqeqeq: 'error'}},\n)\n")


class GlobalIgnoresTest(unittest.TestCase):
    """`globalIgnores([...])` leaves paths out like an ignores-only object."""

    def files(self, call):
        return {"eslint.config.mjs": FLAT % call, "site/a.js": "x\n", "src/a.ts": "x\n",
                "package.json": pkg(lint="eslint ."), ".github/workflows/ci.yml": ci("npm run lint")}

    def test_global_ignores_call_leaves_the_folder_out(self):
        files = self.files("globalIgnores(['dist/', 'site/'])")
        self.assertIsNone(facts_of("typescript", files, SITE)["linter"])
        got = checks_of(run(files, [dict(SITE, stack="typescript")]), "site")
        self.assertNotEqual(got["l2.linter_configured"]["result"], "pass")
        self.assertNotEqual(got["l2.linter_in_ci"]["result"], "pass")
        self.assertEqual(facts_of("typescript", files, {"name": "src", "paths": ["src/**"]})["linter"], "eslint")

    def test_a_name_argument_and_an_ignores_only_object(self):
        for call in ("globalIgnores(['site/'], 'ignore site')", "{ ignores: ['site/'] }"):
            self.assertIsNone(facts_of("typescript", self.files(call), SITE)["linter"], call)

    def test_an_unreadable_argument_ignores_nothing(self):
        self.assertEqual(facts_of("typescript", self.files("globalIgnores(skipped)"), SITE)["linter"], "eslint")


BASE = ('export default {\n  overrides: [{ files: ["**/*.ts"], jsPlugins: ["@acme/lint-plugin"],\n'
        '    rules: { "acme/no-raw-redis": "error",\n'
        '      "no-restricted-globals": ["error", { name: "redis", message: "use the pool" }] } }],\n}\n')


class OxlintPackageBaseTest(unittest.TestCase):
    """An Oxlint base config imported by a workspace package's name is read."""

    def facts(self, spec="@acme/oxlint-config"):
        files = {"package.json": '{"workspaces": ["packages/*", "svc"]}',
                 "packages/ox/package.json": '{"name": "@acme/oxlint-config", "exports": {".": "./lib.js"}}',
                 "packages/ox/lib.js": BASE, "packages/plug/package.json": '{"name": "@acme/lint-plugin"}',
                 "svc/package.json": '{"name": "svc", "scripts": {"lint": "oxlint"}}', "svc/src/a.ts": "x\n",
                 "svc/oxlint.config.mts": f'import base from "{spec}";\nexport default {{ ...base }};\n'}
        return facts_of("typescript", files, {"name": "svc", "paths": ["svc/**"]})

    def test_base_rules_and_plugin_count(self):
        got = self.facts()
        self.assertTrue(got["banned_api"])
        self.assertTrue(got["custom_rules"])

    def test_a_package_not_in_the_repo_is_not_read(self):
        got = self.facts(spec="oxlint-config-elsewhere")
        self.assertFalse(got["banned_api"])
        self.assertFalse(got["custom_rules"])


    def test_an_eslint_base_by_package_name(self):
        files = {"package.json": '{"workspaces": ["packages/*", "svc"]}',
                 "packages/es/package.json": '{"name": "@acme/eslint-config", "exports": "./index.js"}',
                 "packages/es/index.js": "export default [{rules: {'no-restricted-syntax': ['error', 'WithStatement']}}]",
                 "svc/package.json": '{"name": "svc"}', "svc/src/a.ts": "x\n",
                 "svc/eslint.config.js": 'import base from "@acme/eslint-config";\nexport default [...base];\n'}
        self.assertTrue(facts_of("typescript", files, {"name": "svc", "paths": ["svc/**"]})["custom_rules"])


class BoundaryToolTest(unittest.TestCase):
    """eslint-plugin-boundaries in Oxlint is the boundary tool; a warn-only
    dependency-cruiser config credits nothing."""

    def boundaries(self, cruiser, rule='"boundaries/dependencies": ["error", {}]'):
        files = {"web/package.json": '{"name": "web", "scripts": {"lint": "oxlint", "deps": "depcruise src"}}', "web/src/a.ts": "x\n",
                 "web/.dependency-cruiser.js": cruiser,
                 "web/.oxlintrc.json": '{"settings": {"boundaries/elements": []}, "rules": {' + rule + '}}'}
        return facts_of("typescript", files, {"name": "web", "paths": ["web/**"]})["boundaries"]

    def test_warn_only_cruiser_gives_way_to_oxlint_boundaries(self):
        self.assertEqual(self.boundaries("module.exports = {forbidden: [{severity: 'warn'}, {name: 'x'}]}"),
                         "oxlint")

    def test_an_error_rule_keeps_cruiser(self):
        self.assertEqual(self.boundaries("module.exports = {forbidden: [{severity: 'error'}]}"), "dependency-cruiser")

    def test_settings_or_an_off_rule_are_no_boundary(self):
        for rule in ('"eqeqeq": "error"', '"boundaries/dependencies": "off"'):
            self.assertFalse(self.boundaries("module.exports = {}", rule), rule)


HOOKS = "repos:\n  - repo: %s\n    rev: v0.11.0.1\n    hooks:\n      - id: shellcheck\n"


class ShellcheckHookTest(unittest.TestCase):
    """A published shellcheck pre-commit/prek hook is the shell component's linter."""

    def checks(self, repo="https://github.com/shellcheck-py/shellcheck-py"):
        files = {".pre-commit-config.yaml": HOOKS % repo, "docker/start.sh": "#!/bin/sh\necho hi\n",
                 ".github/workflows/lint.yml": ci("pre-commit run --all-files")}
        got = checks_of(run(files, [{"name": "shell", "paths": ["docker/**"], "stack": "generic"}]), "shell")
        return got["l2.linter_configured"]["result"], got["l2.linter_in_ci"]["result"]

    def test_the_hook_is_configured_and_runs_in_ci(self):
        self.assertEqual(self.checks(), ("pass", "pass"))
        self.assertEqual(self.checks("https://github.com/koalaman/shellcheck-precommit"), ("pass", "pass"))

    def test_another_hook_is_no_shell_linter(self):
        self.assertNotEqual(self.checks("https://github.com/scop/pre-commit-shfmt")[0], "pass")


class RootSectionNotRunTest(unittest.TestCase):
    """A root [tool.pyright] no CI runs is a not_in_ci finding; the credited checker's is not."""

    def test_root_section_of_an_uncredited_checker(self):
        from tests.test_usefulness_a import PYREPO, not_in_ci
        wf = {".github/workflows/ci.yml": ci("ruff check .", "mypy src")}
        self.assertEqual(not_in_ci(wf), [])  # the credited mypy's own root section
        got = not_in_ci({**wf, "pyproject.toml": PYREPO["pyproject.toml"] + "[tool.pyright]\nstrict = ['src']\n"})
        self.assertEqual([(f["component"], f["evidence"]) for f in got], [("root", "pyproject.toml")], got)
        self.assertIn("pyright", got[0]["text"])


class DraftingTest(unittest.TestCase):
    """Test packages and a base-config folder fold into root; a foreign-language test package is its
    own component; root `*.mts`."""

    def test_nitro_like_tree_is_one_component(self):
        from tests.test_drafting import drafted
        member = '{"name": "fx", "version": "1.0.0", "devDependencies": {"app": "workspace:*"}}'
        got, _ = drafted({"package.json": '{"name": "app", "version": "1.0.0"}', "pnpm-workspace.yaml":
                          "packages:\n  - test/fixture\n", "tsconfig.json": '{"extends": "./lib/tsconfig.json"}',
                          "lib/tsconfig.json": '{"compilerOptions": {"strict": true}}', "lib/h3.mjs": "x\n",
                          "lib/h3.d.mts": "x\n", "src/a.ts": "x\n", "src/b.ts": "x\n", "test/a.test.ts": "x\n",
                          "test/fixture/package.json": member, "test/fixture/server.ts": "x\n",
                          "test/fixture/nitro.config.ts": "x\n", "vitest.config.mts": "x\n"})
        self.assertEqual(list(got), ["root"], got)

    def test_typescript_e2e_package_in_a_python_repo(self):
        from tests.test_drafting import drafted
        py = {f"app/m{i}.py": "x = 1\n" for i in range(6)}
        got, _ = drafted({"pyproject.toml": "[project]\nname = 'app'\n", **py, "tests/test_a.py": "x = 1\n",
                          "tests/e2e/package.json": '{"name": "e2e", "private": true}',
                          "tests/e2e/login.spec.ts": "x\n", "tests/e2e/playwright.config.ts": "x\n"})
        self.assertEqual(got.get("e2e"), ("typescript", ["tests/e2e/**"]), got)
        self.assertNotIn("tests/e2e/**", got["root"][1])

    def test_root_mts_is_owned(self):
        from tests.test_drafting import drafted
        got, _ = drafted({"package.json": '{"name": "a"}', "eslint.config.mjs": "x\n", "vitest.config.mts": "x\n",
                          "src/a.ts": "x\n", "site/package.json": '{"name": "site"}', "site/a.js": "x\n", "site/b.js": "x\n"})
        self.assertIn("*.mts", got["root"][1], got)


class ClippyDisallowedTest(unittest.TestCase):
    """clippy.toml disallowed-methods is a banned-API list and a custom rule."""

    def facts(self, toml):
        # the disallowed-* lints only warn: a build that denies warnings makes the list bite
        files = {".cargo/config.toml": "[build]\nrustflags = [\"-Dwarnings\"]\n", "gw/Cargo.toml": "[package]\nname = 'gw'\n", "gw/src/main.rs": "fn main() {}\n",
                 "gw/clippy.toml": toml}
        return facts_of("generic", files, {"name": "gw", "paths": ["gw/**"]})

    def test_a_listed_method_counts(self):
        got = self.facts('disallowed-methods = [\n  { path = "std::process::exit", reason = "x" },\n]\n')
        self.assertTrue(got["banned_api"] and got["custom_rules"])

    def test_an_empty_list_counts_for_nothing(self):
        got = self.facts("disallowed-methods = []\n")
        self.assertFalse(got["banned_api"] or got["custom_rules"])


if __name__ == "__main__":
    unittest.main()
