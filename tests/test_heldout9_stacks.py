"""Stack adapters: ESLint blocks scoped by `files` credit only the components they reach; a
barrel-import ban is no boundary."""
import json
import unittest

from tests.test_runners_tools import checks_of, ci, facts_of, run

SRC = {"name": "src", "paths": ["src/**"]}
CLI = {"name": "cli", "paths": ["cli/**"]}

# an inline plugin and a restricted-imports rule, both scoped to src/runtime
NUXT = ("const rule = {create() {}};\n"
        "export default createConfigForNuxt({}).append({\n"
        "  files: ['src/runtime/components/**/*.vue'],\n"
        "  plugins: {'nuxt-ui': {rules: {'no-bare': rule}}},\n"
        "  rules: {'nuxt-ui/no-bare': 'error'}\n"
        "}).append({\n"
        "  files: ['src/runtime/components/**/*.vue', 'src/runtime/composables/**/*.ts'],\n"
        "  rules: {'no-restricted-imports': ['error', {paths: [{name: '../types', message: 'barrel'}]}]}\n"
        "})\n")


def files(config, **more):
    return {"eslint.config.mjs": config, "src/runtime/components/A.vue": "<script setup lang=\"ts\"></script>\n",
            "src/runtime/composables/b.ts": "x\n", "src/runtime/types/index.ts": "x\n",
            "src/runtime/types/c.ts": "x\n", "cli/index.mjs": "x\n", **more}


class FilesScopeTest(unittest.TestCase):
    def test_scoped_rules_credit_only_the_component_they_reach(self):
        got = facts_of("typescript", files(NUXT), CLI)
        self.assertFalse(got["banned_api"])
        self.assertFalse(got["custom_rules"])
        got = facts_of("typescript", files(NUXT), SRC)
        self.assertTrue(got["banned_api"])
        self.assertTrue(got["custom_rules"])

    def test_block_ignores_leave_the_component_out(self):
        config = ("export default [{files: ['**/*.mjs', '**/*.ts'], ignores: ['cli/**'],\n"
                  "  rules: {'no-restricted-syntax': ['error', 'CallExpression[callee.name=\"eval\"]']}}];\n")
        self.assertFalse(facts_of("typescript", files(config), CLI)["banned_api"])
        self.assertTrue(facts_of("typescript", files(config), SRC)["banned_api"])

    def test_unscoped_block_reaches_everything(self):
        config = "export default [{rules: {'no-restricted-syntax': ['error', 'WithStatement']}}];\n"
        self.assertTrue(facts_of("typescript", files(config), CLI)["custom_rules"])

    def test_legacy_override_pattern_matches_at_any_depth(self):
        config = json.dumps({"overrides": [{"files": ["*.mjs"], "rules": {
            "no-restricted-globals": ["error", "event"]}}]})
        self.assertTrue(facts_of("typescript", {k: v for k, v in files("", **{".eslintrc.json": config}).items() if k != "eslint.config.mjs"}, CLI)["banned_api"])

    def test_oxlint_override_scope(self):
        config = json.dumps({"overrides": [{"files": ["src/**"], "rules": {
            "no-restricted-imports": ["error", {"paths": ["lodash"]}]}}]})
        tree = {".oxlintrc.json": config, "src/a.ts": "x\n", "cli/b.ts": "x\n"}
        self.assertFalse(facts_of("typescript", tree, CLI)["banned_api"])
        self.assertTrue(facts_of("typescript", tree, SRC)["banned_api"])


class BarrelBanTest(unittest.TestCase):
    def test_a_ban_of_a_folder_index_is_no_boundary(self):
        self.assertFalse(facts_of("typescript", files(NUXT), SRC)["boundaries"])

    def test_a_pattern_ban_of_another_folder_still_is(self):
        config = ("export default [{files: ['src/runtime/components/**'], rules: {'no-restricted-imports': "
                  "['error', {patterns: ['**/cli/**']}]}}];\n")
        self.assertEqual(facts_of("typescript", files(config), SRC)["boundaries"], "eslint")


PY = {"name": "pkg", "paths": ["pkg/**"], "stack": "python"}


def lint(pyproject, **more):
    got = checks_of(run({"pyproject.toml": pyproject, "pkg/a.py": "x = 1\n", **more}, [PY]), "pkg")
    return got["l2.linter_configured"]["result"]


class SharedRuffTableTest(unittest.TestCase):
    def test_target_version_only_is_no_linter(self):
        self.assertEqual(lint('[tool.ruff]\ntarget-version = "py39"\n'), "fail")

    def test_ruff_run_or_named_still_counts(self):
        table = '[tool.ruff]\nline-length = 100\n'
        self.assertEqual(lint(table + '[dependency-groups]\ndev = ["ruff>=0.5"]\n'), "pass")
        self.assertEqual(lint(table, **{".github/workflows/ci.yml": ci("ruff check pkg")}), "pass")
        self.assertEqual(lint(table, **{"requirements-dev.txt": "ruff\n"}), "pass")
        self.assertEqual(lint('[tool.ruff]\nline-length = 100\n[tool.ruff.lint]\nselect = ["E"]\n'), "pass")


TS = {"name": "src", "paths": ["src/**"], "stack": "typescript"}


def strict(tsconfig, **deps):
    tree = {"tsconfig.json": json.dumps(tsconfig), "src/a.ts": "x\n",
            "package.json": json.dumps({"name": "x", "devDependencies": deps})}
    got = checks_of(run(tree, [TS]), "src")["l2.typechecker_strict"]
    return got["result"], got.get("detail") or ""


class TsconfigBaseTest(unittest.TestCase):
    def test_a_generated_base_not_in_the_checkout_is_unknown(self):
        result, why = strict({"extends": "./.nuxt/tsconfig.json"})
        self.assertEqual(result, "unknown")
        self.assertIn("not in the checkout", why)

    def test_a_known_strict_base_counts_when_declared(self):
        self.assertEqual(strict({"extends": "astro/tsconfigs/strict"}, astro="^5")[0], "pass")
        self.assertEqual(strict({"extends": "@tsconfig/node20/tsconfig.json"}, **{"@tsconfig/node20": "^20"})[0],
                         "pass")
        self.assertEqual(strict({"extends": "@tsconfig/strictest"}, **{"@tsconfig/strictest": "^2"})[0], "pass")
        # not a dependency, or not in the table: unknown as before
        self.assertEqual(strict({"extends": "astro/tsconfigs/strict"})[0], "unknown")
        self.assertEqual(strict({"extends": "astro/tsconfigs/base"}, astro="^5")[0], "unknown")

    def test_known_base_can_still_be_switched_off(self):
        got = strict({"extends": "@tsconfig/strictest", "compilerOptions": {"noImplicitAny": False}},
                     **{"@tsconfig/strictest": "^2"})
        self.assertEqual(got[0], "fail")


class SuppressionSourcesTest(unittest.TestCase):
    def test_sfc_and_new_python_checkers(self):
        from slopdr import adapters, check
        from tests.helpers import make_repo
        ts = {"src/A.vue": "<script setup>\n// @ts-expect-error\nx()\n</script>\n",
              "src/B.svelte": "<script>\n// eslint-disable-next-line\n</script>\n",
              "src/C.astro": "---\n// @ts-ignore\n---\n",
              "a.py": "x = 1  # t" "y: ignore[unresolved-import]\ny = 2  # pyre" "fly: ignore\n"}  # split: no hit here
        found = {}
        for stack in ("typescript", "python"):
            pats = adapters.load_adapters()[stack].meta["suppressions"]
            for h in check.scan_suppressions(make_repo(ts), pats, list(ts)):
                found[h["path"]] = found.get(h["path"], 0) + 1
        self.assertEqual(found, {"src/A.vue": 1, "src/B.svelte": 1, "src/C.astro": 1, "a.py": 2})


class DraftShapeTest(unittest.TestCase):
    """L7: benchmark and e2e trees are one component each; published workspace packages are their own; adapter
    kinds are proposed, never set."""

    def draft(self, files):
        from slopdr import audit, config
        from tests.helpers import make_repo
        repo = make_repo(files)
        audit.run_audit(repo)
        return {c["name"]: c for c in config.load_config(repo)["components"]}

    def test_benchmark_and_e2e_trees_fold_and_published_packages_stay(self):
        def pkg_json(name, **more):
            return json.dumps({"name": name, **more})
        files = {"package.json": pkg_json("root", private=True, workspaces=["packages/*", "e2e/*", "benchmarks/*/*"]),
                 **{f"scripts/{n}.ts": "x\n" for n in "abc"}}
        for i in range(10):
            files[f"packages/p{i}/package.json"] = pkg_json(f"@x/p{i}", version="1.0.0")
            files[f"packages/p{i}/src/index.ts"] = "x\n"
            files[f"e2e/app{i}/package.json"] = pkg_json(f"app{i}", private=True)
            files[f"e2e/app{i}/src/a.ts"] = "x\n"
            files[f"benchmarks/ssr/s{i}/package.json"] = pkg_json(f"s{i}", private=True)
            files[f"benchmarks/ssr/s{i}/a.ts"] = "x\n"
        comps = self.draft(files)
        self.assertEqual(sorted(comps), sorted(["benchmarks", "e2e", "root"] + [f"p{i}" for i in range(10)]))
        self.assertEqual(comps["e2e"]["paths"], sorted(f"e2e/app{i}/**" for i in range(10)))
        self.assertEqual(comps["p3"]["paths"], ["packages/p3/**"])

    def test_adapter_kinds_are_proposed_for_review(self):
        comps = self.draft({
            "svc/pyproject.toml": "[project]\nname = 'svc'\n[project.scripts]\nsvc = 'svc.cli:main'\n",
            "svc/svc/__init__.py": "", "svc/svc/cli.py": "x\n",
            "svc/svc/migrations/0001_initial.py": "from django.db import migrations\n",
            "web/package.json": json.dumps({"name": "web"}), "web/openapi.yaml": "openapi: 3.1.0\n",
            "web/src/a.ts": "x\n",
            "tool/go.mod": "module x\n", "tool/cmd/tool/main.go": "package main\n",
            **{f"tool/internal/f{i}.go": "package x\n" for i in range(5)}})
        self.assertEqual(comps["svc"]["kind"], "unclassified")
        self.assertEqual(sorted(comps["svc"]["proposed_kinds"]), ["cli", "data-model"])
        self.assertEqual(sorted(comps["web"]["proposed_kinds"]), ["api"])
        go = next(c for c in comps.values() if c["stack"] == "go")
        self.assertIn("cli", go["proposed_kinds"])


if __name__ == "__main__":
    unittest.main()
