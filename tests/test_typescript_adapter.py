import importlib.util
import json
import unittest

from slopdr import adapters
from slopdr.check import list_files, load_normalizer
from tests.helpers import fixture, make_repo

TYPESCRIPT = adapters.ADAPTERS_ROOT / "stacks" / "typescript"
ROOT = {"name": "root", "paths": ["**"]}


def ts():
    # Load only this adapter, so a broken sibling adapter cannot fail these tests.
    spec = importlib.util.spec_from_file_location("slopdr_adapter_typescript", TYPESCRIPT / "adapter.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def facts(repo, files, component):
    return ts().facts(repo, files, component)


class TypeScriptAdapterTest(unittest.TestCase):
    def test_detect_finds_root(self):
        repo = fixture("ts_repo")
        self.assertEqual(ts().detect(repo, list_files(repo)), [{"root": ".", "stack": "typescript"}])

    def test_detect_keeps_nested_roots_and_ignores_node_modules(self):
        repo = make_repo({"tsconfig.json": "{}", "packages/a/tsconfig.json": "{}",
                          "node_modules/x/tsconfig.json": "{}"}, git=False)
        files = ["node_modules/x/tsconfig.json", "packages/a/tsconfig.json", "tsconfig.json"]
        self.assertEqual(ts().detect(repo, files), [{"root": ".", "stack": "typescript"},
                                                    {"root": "packages/a", "stack": "typescript"}])

    def test_facts_on_fixture(self):
        repo = fixture("ts_repo")
        files = list_files(repo)
        f = facts(repo, files, ROOT)
        self.assertEqual(f["linter"], "eslint")
        self.assertEqual(f["typechecker"], "tsc")
        self.assertFalse(f["strict"])
        self.assertFalse(f["boundaries"])
        self.assertIn("npm run lint", f["ci_tokens"]["linter"])
        self.assertIn("npm run typecheck", f["ci_tokens"]["typechecker"])

    def test_lint_through_npm_script_counts_as_ci(self):
        repo = fixture("ts_repo")
        files = list_files(repo)
        checks = adapters.standard_checks(ROOT, facts(repo, files, ROOT), adapters.ci_text(repo, files))
        got = {c.id: c.result for c in checks}
        self.assertEqual(got["l2.linter_in_ci"], "pass")
        self.assertEqual(got["l2.typechecker_in_ci"], "fail")

    def test_nested_npm_scripts_are_followed(self):
        pkg = {"scripts": {"test": "npm run build && vitest", "build": "yarn compile", "compile": "pnpm types",
                           "types": "tsc -p .", "loop": "npm run loop2", "loop2": "npm run loop"}}
        wf = "on: pull_request\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n      - run: npm test\n"
        repo = make_repo({"tsconfig.json": "{}", "package.json": json.dumps(pkg), "src/a.ts": "let a = 1\n",
                          ".github/workflows/ci.yml": wf})
        files = list_files(repo)
        f = facts(repo, files, ROOT)
        self.assertIn("npm test", f["ci_tokens"]["typechecker"])
        self.assertNotIn("npm run loop", f["ci_tokens"]["typechecker"])
        got = {c.id: c.result for c in adapters.standard_checks(ROOT, f, adapters.ci_text(repo, files))}
        self.assertEqual(got["l2.typechecker_in_ci"], "pass")

    def test_npm_script_chain_stops_at_depth_five(self):
        names = ["s0", "s1", "s2", "s3", "s4", "s5", "s6"]
        pkg = {"scripts": {n: f"npm run {names[i + 1]}" for i, n in enumerate(names[:-1])}}
        pkg["scripts"]["s6"] = "tsc"
        repo = make_repo({"tsconfig.json": "{}", "package.json": json.dumps(pkg)}, git=False)
        tokens = facts(repo, ["package.json", "tsconfig.json"], ROOT)["ci_tokens"]["typechecker"]
        self.assertIn("npm run s1", tokens)
        self.assertNotIn("npm run s0", tokens)

    def test_strict_true_via_extends(self):
        repo = make_repo({
            "tsconfig.json": '{\n  // child\n  "extends": "./tsconfig.base.json",\n  "include": ["src"],\n}\n',
            "tsconfig.base.json": '{"compilerOptions": {"strict": true}}',
        }, git=False)
        self.assertTrue(facts(repo, ["tsconfig.base.json", "tsconfig.json"], ROOT)["strict"])

    def test_strict_with_package_extends_is_false(self):
        repo = make_repo({"tsconfig.json": '{"extends": "@tsconfig/node20/tsconfig.json"}'}, git=False)
        self.assertFalse(facts(repo, ["tsconfig.json"], ROOT)["strict"])

    def test_unparseable_tsconfig_is_false(self):
        repo = make_repo({"tsconfig.json": "{{{"}, git=False)
        self.assertFalse(facts(repo, ["tsconfig.json"], ROOT)["strict"])

    def test_no_restricted_imports_is_banned_api_not_boundaries(self):
        repo = make_repo({"tsconfig.json": "{}",
                          "eslint.config.js": 'export default [{rules: {"no-restricted-imports": ["error", "lodash"]}}];\n'},
                         git=False)
        f = facts(repo, ["eslint.config.js", "tsconfig.json"], ROOT)
        self.assertFalse(f["boundaries"])
        self.assertTrue(f["banned_api"])

    def test_boundaries_from_no_restricted_paths(self):
        repo = make_repo({"tsconfig.json": "{}",
                          "eslint.config.js": 'export default [{rules: {"import/no-restricted-paths": "error"}}];\n'},
                         git=False)
        f = facts(repo, ["eslint.config.js", "tsconfig.json"], ROOT)
        self.assertTrue(f["boundaries"])

    def test_boundaries_from_package_json_eslint_config(self):
        pkg = {"eslintConfig": {"rules": {"no-restricted-imports": ["error", "lodash"], "import/no-restricted-paths": "error"}}}
        repo = make_repo({"tsconfig.json": "{}", "package.json": json.dumps(pkg)}, git=False)
        f = facts(repo, ["package.json", "tsconfig.json"], ROOT)
        self.assertTrue(f["boundaries"])
        self.assertTrue(f["banned_api"])

    def test_config_found_at_or_above_component_root(self):
        pkg = {"scripts": {"lint": "eslint .", "deps": "depcruise packages"}}
        repo = make_repo({"tsconfig.json": '{"compilerOptions": {"strict": true}}', "package.json": json.dumps(pkg),
                          "eslint.config.js": 'export default [{rules: {"no-restricted-syntax": ["error", "WithStatement"]}}];\n',
                          ".dependency-cruiser.cjs": "module.exports = {forbidden: [{severity: 'error'}]};\n", "packages/web/src/a.ts": "let a = 1\n"},
                         git=False)
        files = [".dependency-cruiser.cjs", "eslint.config.js", "package.json", "packages/web/src/a.ts", "tsconfig.json"]
        f = facts(repo, files, {"name": "web", "paths": ["packages/web/**"]})
        self.assertEqual((f["linter"], f["typechecker"], f["strict"], f["boundaries"], f["custom_rules"]),
                         ("eslint", "tsc", True, "dependency-cruiser", True))
        self.assertIn("npm run lint", f["ci_tokens"]["linter"])

    def test_nearest_tsconfig_wins(self):
        repo = make_repo({"tsconfig.json": '{"compilerOptions": {"strict": true}}',
                          "web/tsconfig.json": '{"compilerOptions": {"strict": false}}', "biome.json": "{}"}, git=False)
        f = facts(repo, ["biome.json", "tsconfig.json", "web/tsconfig.json"], {"name": "web", "paths": ["web/**"]})
        self.assertFalse(f["strict"])
        self.assertEqual(f["linter"], "biome")

    def test_eslint_normalizer_missing_or_null_line_is_0(self):
        norm = load_normalizer("eslint", TYPESCRIPT / "normalizers")
        out = json.dumps([{"filePath": "a.ts", "messages": [{"ruleId": "x", "line": None, "message": "m"},
                                                             {"ruleId": "y", "message": "m"}]}])
        self.assertEqual([v["line"] for v in norm(out)], [0, 0])

    def test_eslint_normalizer(self):
        norm = load_normalizer("eslint", TYPESCRIPT / "normalizers")
        out = json.dumps([{"filePath": "/r/src/a.ts", "messages": [{"ruleId": "no-var", "line": 3, "message": "m"}, {"ruleId": None, "line": 1, "message": "parse"}]}])
        self.assertEqual([(v["rule"], v["path"], v["line"]) for v in norm(out)], [("no-var", "/r/src/a.ts", 3), ("eslint-fatal", "/r/src/a.ts", 1)])

    def test_tsc_normalizer(self):
        norm = load_normalizer("tsc", TYPESCRIPT / "normalizers")
        out = "src/a.ts(4,7): error TS2322: Type 'x' is not assignable.\nFound 1 error.\n"
        self.assertEqual(norm(out), [{"rule": "TS2322", "path": "src/a.ts", "line": 4, "message": "Type 'x' is not assignable."}])


if __name__ == "__main__":
    unittest.main()
