"""Config drafting: components come from real code roots; fixtures, vendored, generated code and docs stay out."""
import os
import unittest

from slopdr import audit, config
from tests.helpers import make_repo


def drafted(files):
    repo = make_repo(files)
    audit.run_audit(repo)
    cfg = config.load_config(repo)
    return {c["name"]: (c["stack"], c["paths"]) for c in cfg["components"]}, cfg["exclude"]


def many(prefix, ext, n=5):
    return {f"{prefix}/f{i}{ext}": "x\n" for i in range(n)}


class DraftingTest(unittest.TestCase):
    def test_single_python_root_with_fixtures_is_one_component_and_fixtures_are_excluded(self):
        comps, exclude = drafted({"pyproject.toml": "", **many("pkg", ".py"), **many("tests", ".py"),
                                  "tests/fixtures/demo/pyproject.toml": "", "tests/fixtures/demo/app.py": "x\n",
                                  "tests/fixtures/web/package.json": "{}", "tests/fixtures/web/a.ts": "x\n",
                                  "docs/guide.md": "# Guide\n"})
        self.assertEqual(comps, {"root": ("python", ["**"])})
        self.assertEqual(exclude, ["tests/fixtures/**"])

    def test_nested_build_roots_get_their_own_components_and_no_catch_all(self):
        comps, _ = drafted({"pyproject.toml": "", **many("src/app", ".py"), **many("tests", ".py"), "run.py": "x\n",
                            "apps/relay/requirements.txt": "", "apps/relay/main.py": "x\n",
                            "apps/web/package.json": "{}", "apps/web/tsconfig.json": "{}", **many("apps/web/src", ".ts"),
                            "notes/plan.md": "prose\n", "config/app.yaml": "a: 1\n"})
        self.assertEqual(comps, {"relay": ("python", ["apps/relay/**"]), "web": ("typescript", ["apps/web/**"]),
                                 "root": ("python", ["*.py", "src/**", "tests/**"])})

    def test_sibling_roots_of_one_language_are_one_component(self):
        comps, _ = drafted({"pyproject.toml": "", **many("py", ".py"), "Cargo.toml": "[workspace]\n",
                            "crates/a/Cargo.toml": "", **many("crates/a/src", ".rs", 2),
                            "crates/b/Cargo.toml": "", **many("crates/b/src", ".rs", 2),
                            "android/build.gradle.kts": "", "android/app/build.gradle.kts": "",
                            **many("android/app/src", ".kt"),
                            "services/worker/requirements.txt": "", "services/worker/w.py": "x\n",
                            "services/README.md": "prose\n"})
        self.assertEqual(comps, {"crates": ("generic", ["crates/**"]), "android": ("generic", ["android/**"]),
                                 "services": ("python", ["services/**"]), "root": ("python", ["py/**"])})

    def test_other_language_in_a_python_directory_gets_an_extension_glob(self):
        comps, _ = drafted({"pyproject.toml": "", **many("scripts", ".py", 3), **many("scripts", ".sh", 3),
                            **many("docker", ".sh", 2)})
        self.assertEqual(comps, {"shell": ("generic", ["docker/**", "scripts/*.sh"]),
                                 "root": ("python", ["scripts/**"])})

    def test_vendored_generated_and_docs_code_is_excluded_and_never_drafted(self):
        comps, exclude = drafted({"pyproject.toml": "", **many("app", ".py"), "app/api_pb2.py": "x\n",
                                  "vendor/lib/setup.py": "", "vendor/lib/x.py": "x\n",
                                  "third_party/dep/package.json": "{}", "third_party/dep/i.js": "x\n",
                                  "src/generated/client.py": "x\n", "web/schema.gen.ts": "x\n",
                                  "docs/conf.py": "x\n", "docs/index.md": "# Docs\n",
                                  ".agent/hook.sh": "x\n", **many(".tools", ".py")})
        self.assertEqual(comps, {"root": ("python", ["**"])})
        self.assertEqual(exclude, ["*.gen.*", "*_pb2.py", "docs/**", "src/generated/**", "third_party/**",
                                   "vendor/**"])

    def test_a_docs_named_folder_with_a_build_file_and_code_is_a_package(self):
        # a docs generator with its own package.json and tests
        comps, exclude = drafted({"package.json": "{}", "pnpm-workspace.yaml": "packages:\n  - pkgs/*\n",
                                  "pkgs/core/package.json": "{}", **many("pkgs/core/src", ".ts"),
                                  "pkgs/docs/package.json": "{}", **many("pkgs/docs/src", ".ts"),
                                  "docs/package.json": "{}", "docs/guide.md": "# Guide\n",
                                  "site/docs/pyproject.toml": "", "site/docs/conf.py": "x\n"})
        self.assertEqual(comps["docs"], ("typescript", ["pkgs/docs/**"]))
        self.assertIn("core", comps)
        # a docs folder whose build file holds no other code stays out
        self.assertNotIn("docs/**", [p for _, ps in comps.values() for p in ps])
        self.assertEqual(exclude, ["site/docs/**"])

    def test_fixtures_without_code_are_not_excluded(self):
        _, exclude = drafted({"pyproject.toml": "", **many("app", ".py"), "tests/fixtures/data.json": "{}"})
        self.assertEqual(exclude, [])

    def test_build_files_inside_test_folders_belong_to_the_enclosing_component(self):
        comps, exclude = drafted({"pyproject.toml": "", **many("src/app", ".py"), **many("tests", ".py"),
                                  "tests/data/pkg_a/setup.py": "", "tests/data/pkg_a/a.py": "x\n",
                                  "tests/data/pkg_b/pyproject.toml": "", "tests/data/pkg_b/b.py": "x\n",
                                  "web/package.json": "{}", **many("web/src", ".ts"),
                                  "web/__tests__/app/package.json": "{}", "web/__tests__/app/t.ts": "x\n",
                                  "web/spec/e2e/package.json": "{}", "web/spec/e2e/s.ts": "x\n"})
        self.assertEqual(comps, {"root": ("python", ["src/**", "tests/**"]), "web": ("typescript", ["web/**"])})
        self.assertEqual(exclude, [])

    def test_example_folders_at_the_root_or_with_a_build_file_are_excluded_and_never_drafted(self):
        comps, exclude = drafted({"pyproject.toml": "", **many("lib", ".py"),
                                  "examples/chat/package.json": "{}", **many("examples/chat", ".ts"),
                                  "demo/hello/requirements.txt": "", "demo/hello/run.py": "x\n",
                                  "lib/samples/basic/setup.py": "", "lib/samples/basic/b.py": "x\n",
                                  "playground/main.py": "x\n", "cookbook/recipe.py": "x\n",
                                  "templates/starter/package.json": "{}", "templates/starter/index.ts": "x\n",
                                  "lib/templates/page.html": "<p>\n", "lib/templates/render.py": "x\n",
                                  "lib/demo/view.py": "x\n", "templates/base.html": "<p>\n"})
        self.assertEqual(comps, {"root": ("python", ["**"])})
        self.assertEqual(exclude, ["cookbook/**", "demo/**", "examples/**", "lib/samples/**", "playground/**",
                                   "templates/**"])

    def test_more_than_eight_sibling_packages_of_one_stack_are_one_component(self):
        packages = {f: "x\n" for i in range(9) for f in (f"libs/p{i}/package.json", f"libs/p{i}/index.ts")}
        comps, _ = drafted({"package.json": "{}", **many("src", ".ts"), **packages, "libs/shared.ts": "x\n",
                            "libs/tool/pyproject.toml": "", **many("libs/tool", ".py")})
        self.assertEqual(comps, {"libs": ("typescript", ["libs/**"]), "tool": ("python", ["libs/tool/**"]),
                                 "root": ("typescript", ["src/**"])})

    def test_eight_sibling_packages_stay_separate(self):
        packages = {f: "x\n" for i in range(8) for f in (f"libs/p{i}/package.json", f"libs/p{i}/index.ts")}
        comps, _ = drafted({"package.json": "{}", **many("src", ".ts"), **packages, "libs/shared.ts": "x\n"})
        self.assertEqual(sorted(comps), sorted([f"p{i}" for i in range(8)] + ["root"]))

    def test_components_with_the_same_name_and_stack_are_named_after_their_paths(self):
        comps, _ = drafted({"js/package.json": "{}", **many("js", ".ts"), "client/js/package.json": "{}",
                            **many("client/js", ".ts"), "client/py/pyproject.toml": "", **many("client/py", ".py")})
        self.assertEqual(comps, {"js": ("typescript", ["js/**"]), "client-js": ("typescript", ["client/js/**"]),
                                 "py": ("python", ["client/py/**"])})

    def test_pnpm_workspace_members_are_one_component_each(self):
        members = {f: "x\n" for d in ("packages/a", "packages/b", "apps/web/x", "apps/web/y")
                   for f in (f"{d}/package.json", f"{d}/index.ts")}
        comps, exclude = drafted({"package.json": "{}", **many("src", ".ts"), **members, "pnpm-workspace.yaml":
                                  "catalog:\n  react: ^19\npackages:\n  - 'packages/*'\n  - \"apps/*/*\"\n\nx: []\n",
                                  "packages/a/examples/pnpm-workspace.yaml": "packages:\n- '*'\n",
                                  "packages/a/examples/demo/package.json": "{}", "packages/a/examples/demo/d.ts": "x\n"})
        self.assertEqual(comps, {"a": ("typescript", ["packages/a/**"]), "b": ("typescript", ["packages/b/**"]),
                                 "x": ("typescript", ["apps/web/x/**"]), "y": ("typescript", ["apps/web/y/**"]),
                                 "root": ("typescript", ["src/**"])})
        self.assertEqual(exclude, ["packages/a/examples/**"])

    def test_npm_workspace_members_inside_another_root_follow_their_globs(self):
        comps, _ = drafted({"web/package.json": '{"workspaces": {"packages": ["libs/*", "!libs/skip"]}}',
                            **many("web/src", ".ts"), "web/libs/ui/package.json": "{}", "web/libs/ui/i.ts": "x\n",
                            "web/libs/skip/package.json": "{}", "web/libs/skip/s.ts": "x\n",
                            "web/libs/notes/a.ts": "x\n"})
        self.assertEqual(comps, {"web": ("typescript", ["web/libs/notes/**", "web/libs/skip/**", "web/src/**"]),
                                 "ui": ("typescript", ["web/libs/ui/**"])})

    def test_uv_cargo_and_nx_members_are_components(self):
        comps, _ = drafted({"pyproject.toml": '[tool.uv.workspace]\nmembers = ["svc/*"]\nexclude = ["svc/old"]\n',
                            **many("app", ".py"), "svc/requirements.txt": "", "svc/main.py": "x\n",
                            "svc/one/pyproject.toml": "", "svc/one/o.py": "x\n",
                            "svc/two/pyproject.toml": "", "svc/two/t.py": "x\n",
                            "svc/old/pyproject.toml": "", "svc/old/o.py": "x\n",
                            "rust/Cargo.toml": '[workspace]\nmembers = ["crates/core"]\n', **many("rust/src", ".rs"),
                            "rust/crates/core/Cargo.toml": "", **many("rust/crates/core/src", ".rs"),
                            "rust/crates/cli/Cargo.toml": "", **many("rust/crates/cli/src", ".rs"),
                            "nx.json": "{}", "tools/api/project.json": "{}", **many("tools/api", ".ts"),
                            "tools/x.py": "x\n"})
        self.assertEqual(comps, {"svc": ("python", ["svc/*.py", "svc/old/**"]), "one": ("python", ["svc/one/**"]),
                                 "two": ("python", ["svc/two/**"]),
                                 "rust": ("generic", ["rust/crates/cli/**", "rust/src/**"]), "core": ("generic", ["rust/crates/core/**"]),
                                 "api": ("typescript", ["tools/api/**"]),
                                 "root": ("python", ["app/**", "tools/*.py"])})

    def test_sibling_packages_with_their_own_lint_or_type_config_are_never_folded(self):
        py_configs = ["[tool.ruff]\n", "[tool.mypy]\n", "[tool.pyright]\n", "[tool.ty]\n", "[tool.pylint]\n"]
        py = {f"libs/p{i}/pyproject.toml": py_configs[i] if i < 5 else "[project]\n" for i in range(9)}
        py.update({"libs/p5/ruff.toml": "", "libs/p6/mypy.ini": "", "libs/p7/.ruff.toml": "",
                   "libs/p8/pyrightconfig.json": "{}", **{f"libs/p{i}/m.py": "x\n" for i in range(9)}})
        ts_configs = [("tsconfig.json", '{"compilerOptions": {"strict": true}}'), (".eslintrc.json", "{}"),
                      ("eslint.config.mjs", ""), (".oxlintrc.json", "{}"), ("oxlintrc.json", "{}"),
                      ("biome.json", "{}"), ("biome.jsonc", "{}"), ("oxlint.config.ts", ""), (".eslintrc.cjs", "")]
        ts = {f: t for i, (name, text) in enumerate(ts_configs)
              for f, t in ((f"apps/a{i}/package.json", "{}"), (f"apps/a{i}/{name}", text), (f"apps/a{i}/i.ts", "x\n"))}
        plain = {f: "x\n" for i in range(9) for f in (f"tools/t{i}/package.json", f"tools/t{i}/i.ts")}
        comps, _ = drafted({"pyproject.toml": "", **many("src", ".py"), **py, **ts, **plain,
                            "pair/a/tsconfig.json": '{"compilerOptions": {}}', "pair/a/a.ts": "x\n",
                            "pair/b/tsconfig.json": '{"extends": "../../tsconfig.json"}', "pair/b/b.ts": "x\n"})
        self.assertEqual(comps, {**{f"p{i}": ("python", [f"libs/p{i}/**"]) for i in range(9)},
                                 **{f"a{i}": ("typescript", [f"apps/a{i}/**"]) for i in range(9)},
                                 "tools": ("typescript", ["tools/**"]), "a": ("typescript", ["pair/a/**"]),
                                 "b": ("typescript", ["pair/b/**"]), "root": ("python", ["src/**"])})

    def configured_members(self, n, extra=()):
        members = {f: t for i in range(n) for f, t in ((f"integrations/m{i}/package.json", "{}"),
                                                       (f"integrations/m{i}/tsconfig.json", '{"compilerOptions": {}}'),
                                                       (f"integrations/m{i}/i.ts", "x\n"))}
        return drafted({"package.json": '{"workspaces": ["integrations/*"]}', **many("src", ".ts"), **members,
                        "integrations/py/pyproject.toml": "[tool.ruff]\n", "integrations/py/p.py": "x\n",
                        **dict.fromkeys(extra, "{}")})[0]

    def test_six_configured_members_are_six_components(self):
        self.assertEqual(self.configured_members(6), {**{f"m{i}": ("typescript", [f"integrations/m{i}/**"])
                                                         for i in range(6)}, "py": ("python", ["integrations/py/**"]),
                                                      "root": ("typescript", ["src/**"])})

    def test_past_25_components_configured_members_fold_with_a_glob_each(self):
        self.assertEqual(self.configured_members(30), {
            "integrations": ("typescript", sorted(f"integrations/m{i}/**" for i in range(30))),
            "py": ("python", ["integrations/py/**"]), "root": ("typescript", ["src/**"])})
        # the members' parent is itself a package: one component, its glob and the members'
        self.assertEqual(self.configured_members(30, ["integrations/package.json", "integrations/index.ts"])[
            "integrations"], ("typescript", sorted(["integrations/**"] + [f"integrations/m{i}/**" for i in range(30)])))

    def test_a_package_mixing_rust_and_python_is_two_components(self):
        comps, _ = drafted({"pyproject.toml": "", **many("app", ".py"),
                            "core/Cargo.toml": "", "core/pyproject.toml": "[tool.maturin]\n", **many("core/src", ".rs"),
                            **many("core/python/core", ".py"), **many("core/tests", ".py", 3), "core/tests/it.rs": "x\n",
                            "core/gen.py": "x\n", "core/src/schema.py": "x\n",
                            "ext/Cargo.toml": "", "ext/pyproject.toml": "", **many("ext/src", ".rs"),
                            **many("ext/python/ext", ".py")})
        self.assertEqual(comps, {"core": ("generic", ["core/**", "core/tests/*.rs"]),
                                 "core-python": ("python", ["core/*.py", "core/python/**", "core/src/*.py",
                                                                 "core/tests/**"]),
                                 "ext": ("generic", ["ext/**"]), "ext-python": ("python", ["ext/python/**"]),
                                 "root": ("python", ["app/**"])})

    def test_svelte_and_vue_files_stay_in_their_typescript_package(self):
        comps, _ = drafted({"package.json": "{}", **many("src", ".ts"),
                            "ui/package.json": "{}", **many("ui/src", ".svelte", 7), "ui/src/index.ts": "x\n",
                            "kit/package.json": "{}", **many("kit/src", ".vue", 6), **many("kit/src", ".ts", 2)})
        self.assertEqual(comps, {"ui": ("typescript", ["ui/**"]), "kit": ("typescript", ["kit/**"]),
                                 "root": ("typescript", ["src/**"])})

    @unittest.skipIf(os.name == "nt", "symlinks")
    def test_a_package_whose_code_is_only_symlinks_is_not_a_component(self):
        repo = make_repo({"pyproject.toml": "", **many("app", ".py"), "dist/slim/setup.py": "x\n",
                          "dist/slim/pyproject.toml": "", "web/package.json": "{}", **many("web", ".ts")})
        (repo / "dist/slim/app").symlink_to("../../app", target_is_directory=True)
        (repo / "dist/slim/one.py").symlink_to("../../app/f0.py")
        audit.run_audit(repo)
        comps = {c["name"]: c["paths"] for c in config.load_config(repo)["components"]}
        self.assertEqual(comps, {"root": ["app/**", "dist/**"], "web": ["web/**"]})

    def test_a_few_scattered_shell_scripts_go_to_the_nearest_component(self):
        comps, _ = drafted({"pyproject.toml": "", **many("app", ".py"), "app/run.sh": "x\n", "deploy.sh": "x\n",
                            "ops/a.sh": "x\n", "ops/b.sh": "x\n", "libs/core/pyproject.toml": "",
                            **many("libs/core", ".py"), **many("libs/core/scripts", ".sh", 4)})
        self.assertEqual(comps, {"libs": ("python", ["libs/**"]),
                                 "root": ("python", ["*.sh", "app/**", "ops/**"])})

    def test_drafted_exclude_is_honoured_by_the_audit(self):
        repo = make_repo({"pyproject.toml": "", **many("app", ".py"), **many("tests/fixtures/rs", ".rs", 9)})
        result = audit.run_audit(repo)
        self.assertEqual(result["unsupported"], [])


if __name__ == "__main__":
    unittest.main()
