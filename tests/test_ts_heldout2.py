"""TypeScript: strict by default from TS 6, `extends` into a workspace package, Biome's own file filters."""
import json
import unittest

from tests.test_ts_strict_roots import run

ROOT = {"name": "root", "paths": ["**"]}
APP = {"name": "app", "paths": ["apps/web/**"]}
LAX = json.dumps({"compilerOptions": {"target": "ES2022"}})


def pkg(**deps) -> str:
    return json.dumps({"name": "repo", "devDependencies": deps})


class StrictDefaultTest(unittest.TestCase):
    def test_ts6_missing_strict_is_strict(self):
        for spec in ("~6.0.2", "^7.0.0", "7.0.0-beta", ">=6.0.0"):
            with self.subTest(spec=spec):
                self.assertTrue(run({"package.json": pkg(typescript=spec), "tsconfig.json": LAX, "a.ts": ""},
                                    ROOT)["strict"])

    def test_ts5_or_unknown_version_missing_strict_is_off(self):
        for deps in ({"typescript": "^5.5.4"}, {"typescript": "latest"}, {"typescript": ">=5 <8"}, {}):
            with self.subTest(deps=deps):
                self.assertFalse(run({"package.json": pkg(**deps), "tsconfig.json": LAX, "a.ts": ""}, ROOT)["strict"])

    def test_native_preview_counts_as_7(self):
        tree = {"package.json": pkg(**{"@typescript/native-preview": "7.0.0-dev.2025"}), "tsconfig.json": LAX}
        self.assertTrue(run(tree, ROOT)["strict"])

    def test_explicit_false_and_relaxed_flag_still_off(self):
        tree = {"package.json": pkg(typescript="^6.0.0"),
                "tsconfig.json": json.dumps({"compilerOptions": {"strict": False}})}
        self.assertFalse(run(tree, ROOT)["strict"])
        tree["tsconfig.json"] = json.dumps({"compilerOptions": {"noImplicitAny": False}})
        f = run(tree, ROOT)
        self.assertFalse(f["strict"])
        self.assertIn("noImplicitAny: false", f["strict_detail"])

    def test_component_version_wins_over_root(self):
        tree = {"package.json": pkg(typescript="^6.0.0"), "apps/web/package.json": pkg(typescript="^5.4.0"),
                "apps/web/tsconfig.json": LAX, "apps/web/a.ts": ""}
        self.assertFalse(run(tree, APP)["strict"])
        tree["apps/web/package.json"] = json.dumps({"name": "web"})
        self.assertTrue(run(tree, APP)["strict"])

    def test_unread_base_keeps_the_default_off(self):
        for ext in ("@tsconfig/svelte/tsconfig.json", "./missing.json"):
            with self.subTest(ext=ext):
                tree = {"package.json": pkg(typescript="^6.0.0"), "tsconfig.json": json.dumps({"extends": ext})}
                self.assertFalse(run(tree, ROOT)["strict"])

    def test_solution_config_covering_none_of_the_files_is_not_strict(self):
        tree = {"package.json": pkg(typescript="^6.0.0"), "web/a.ts": "", "gen/b.js": "",
                "tsconfig.json": json.dumps({"files": [], "references": [{"path": "./web"}]}),
                "web/tsconfig.json": LAX}
        self.assertFalse(run(tree, {"name": "gen", "paths": ["gen/**"]})["strict"])
        self.assertTrue(run(tree, {"name": "web", "paths": ["web/**"]})["strict"])

    def test_pnpm_catalog(self):
        tree = {"package.json": pkg(typescript="catalog:"), "tsconfig.json": LAX,
                "pnpm-workspace.yaml": "packages:\n  - apps/*\ncatalog:\n  typescript: ^6.0.3\n  vitest: ^3\n"}
        self.assertTrue(run(tree, ROOT)["strict"])
        tree["pnpm-workspace.yaml"] = "catalogs:\n  old:\n    typescript: ~5.8.0\n  new:\n    typescript: ^7.0.0\n"
        tree["package.json"] = pkg(typescript="catalog:new")
        self.assertTrue(run(tree, ROOT)["strict"])
        tree["package.json"] = pkg(typescript="catalog:old")
        self.assertFalse(run(tree, ROOT)["strict"])


def workspace(config_pkg: dict, files: dict, ext) -> dict:
    tree = {"package.json": json.dumps({"name": "repo", "workspaces": ["packages/*", "apps/*"]}),
            "packages/tsconfig/package.json": json.dumps({"name": "@acme/tsconfig", **config_pkg}),
            "apps/web/package.json": json.dumps({"name": "web"}),
            "apps/web/tsconfig.json": json.dumps({"extends": ext}), "apps/web/a.ts": ""}
    tree.update({f"packages/tsconfig/{k}": v for k, v in files.items()})
    return tree


STRICT = json.dumps({"compilerOptions": {"strict": True}})


class ExtendsPackageTest(unittest.TestCase):
    def test_subpath_file_in_workspace_member(self):
        for ext in ("@acme/tsconfig/base.json", "@acme/tsconfig/base"):
            with self.subTest(ext=ext):
                self.assertTrue(run(workspace({}, {"base.json": STRICT}, ext), APP)["strict"])

    def test_bare_name_reads_tsconfig_json_or_named_file(self):
        self.assertTrue(run(workspace({}, {"tsconfig.json": STRICT}, "@acme/tsconfig"), APP)["strict"])
        for field in ({"tsconfig": "./strict.json"}, {"exports": "./strict.json"},
                      {"exports": {".": "./strict.json"}}, {"exports": {".": {"default": "./strict.json"}}}):
            with self.subTest(field=field):
                tree = workspace(field, {"strict.json": STRICT, "tsconfig.json": LAX}, "@acme/tsconfig")
                self.assertTrue(run(tree, APP)["strict"])

    def test_exports_subpath(self):
        tree = workspace({"exports": {"./react": "./configs/react.json"}}, {"configs/react.json": STRICT},
                         "@acme/tsconfig/react")
        self.assertTrue(run(tree, APP)["strict"])

    def test_chain_inside_the_package_and_array_order(self):
        files = {"base.json": STRICT,
                 "react.json": json.dumps({"extends": "./base.json", "compilerOptions": {"jsx": "react-jsx"}}),
                 "lax.json": json.dumps({"compilerOptions": {"strict": False}})}
        self.assertTrue(run(workspace({}, files, "@acme/tsconfig/react.json"), APP)["strict"])
        self.assertFalse(run(workspace({}, files, ["@acme/tsconfig/react.json", "@acme/tsconfig/lax.json"]),
                             APP)["strict"])
        self.assertTrue(run(workspace({}, files, ["@acme/tsconfig/lax.json", "@acme/tsconfig/react.json"]),
                            APP)["strict"])

    def test_package_not_in_repo_reads_as_today(self):
        self.assertFalse(run(workspace({}, {"base.json": STRICT}, "@other/tsconfig/base.json"), APP)["strict"])

    def test_node_modules_copy_is_not_a_member(self):
        tree = workspace({}, {}, "@ext/tsconfig/base.json")
        tree["node_modules/@ext/tsconfig/package.json"] = json.dumps({"name": "@ext/tsconfig"})
        tree["node_modules/@ext/tsconfig/base.json"] = STRICT
        self.assertFalse(run(tree, APP)["strict"])


PKGS = {"name": "pkgs", "paths": ["packages/**"]}


def biome(config: dict, name="biome.json") -> dict:
    return {name: json.dumps(config), "packages/keep/a.ts": "", "packages/drop/b.ts": "", "packages/drop/c.js": ""}


DROP = {"name": "drop", "paths": ["packages/drop/**"]}
KEEP = {"name": "keep", "paths": ["packages/keep/**"]}


class BiomeFilesTest(unittest.TestCase):
    def linter(self, config, component, name="biome.json"):
        return run(biome(config, name), component)["linter"]

    def test_biome1_ignore_folder(self):
        config = {"files": {"ignore": ["packages/drop"]}}
        self.assertIsNone(self.linter(config, DROP))
        self.assertEqual(self.linter(config, KEEP), "biome")

    def test_biome1_globs_match_at_any_depth_and_star_crosses_slash(self):
        self.assertIsNone(self.linter({"files": {"ignore": ["drop"]}}, DROP))
        self.assertIsNone(self.linter({"files": {"ignore": ["packages/*.ts", "*.js"]}}, DROP))

    def test_biome1_include(self):
        config = {"files": {"include": ["packages/keep/**"]}}
        self.assertIsNone(self.linter(config, DROP))
        self.assertEqual(self.linter(config, KEEP), "biome")

    def test_biome1_some_files_left_keeps_biome(self):
        self.assertEqual(self.linter({"files": {"ignore": ["*.js"]}}, DROP), "biome")

    def test_biome2_negated_includes(self):
        for includes in (["**", "!packages/drop"], ["**", "!!packages/drop/**"], ["packages/keep/**"],
                         ["**", "!**/drop"]):
            with self.subTest(includes=includes):
                config = {"files": {"includes": includes}}
                self.assertIsNone(self.linter(config, DROP, "biome.jsonc"))
                self.assertEqual(self.linter(config, KEEP, "biome.jsonc"), "biome")

    def test_biome2_last_match_wins_and_star_stays_in_segment(self):
        self.assertEqual(self.linter({"files": {"includes": ["**", "!packages/drop/*", "packages/drop/b.ts"]}},
                                     DROP), "biome")
        self.assertEqual(self.linter({"files": {"includes": ["**", "!packages/*.ts"]}}, DROP), "biome")
        self.assertEqual(self.linter({"files": {"includes": ["**", "!drop"]}}, DROP), "biome")  # root-only

    def test_linter_section_narrows_too(self):
        self.assertIsNone(self.linter({"linter": {"includes": ["**", "!packages/drop/**"]}}, DROP))
        self.assertIsNone(self.linter({"linter": {"ignore": ["packages/drop"]}}, DROP))

    def test_judged_over_the_whole_component(self):
        tree = biome({"files": {"ignore": ["*.js"]}})
        tree["configs/r.js"] = ""
        self.assertEqual(run(tree, {"name": "mixed", "paths": ["packages/keep/**", "configs/**"]})["linter"], "biome")
        self.assertIsNone(run(tree, {"name": "js", "paths": ["configs/**"]})["linter"])

    def test_no_filters_keeps_biome(self):
        self.assertEqual(self.linter({}, DROP), "biome")


if __name__ == "__main__":
    unittest.main()
