"""V4: drafting. A library (Go root package not main, a built Python package with no app, a published npm package with
no bin) is drafted kind `library`, still sensitive; a Next.js app proposes `ui`; a package's own bench workspace is
excluded with a reason; root shell scripts join the shell component and a Vim `plugin/` folder is its own."""
import json
import unittest

from slopdr import audit, check
from tests.helpers import make_repo


def draft(files):
    repo = make_repo(files)
    return audit.draft(repo, check.list_files(repo), audit.load_adapters())


def comp(got, name="root"):
    return next(c for c in got["components"] if c["name"] == name)


GO = {"go.mod": "module example.com/x/toml\n", **{f"f{i}.go": "package toml\n" for i in range(3)}}
BUILD = "[build-system]\nrequires = ['hatchling']\nbuild-backend = 'hatchling.build'\n"
PY = {f"pkg/m{i}.py": "x = 1\n" for i in range(3)}


class GoLibraryTest(unittest.TestCase):
    def test_a_module_whose_root_package_is_not_main_is_a_library(self):
        c = comp(draft(GO))
        self.assertEqual((c["kind"], c["sensitive"]), ("library", True))
        self.assertNotIn("proposed_kinds", c)

    def test_helper_commands_not_named_after_the_module_keep_it_a_library(self):
        c = comp(draft({**GO, "cmd/toml-test-decoder/main.go": "package main\n", "cmd/tomlv/main.go": "package main\n"}))
        self.assertEqual(c["kind"], "library")

    def test_a_command_named_after_the_module_is_a_cli(self):
        c = comp(draft({**GO, "cmd/toml/main.go": "package main\n"}))
        self.assertEqual((c["kind"], c["sensitive"]), ("unclassified", True))
        self.assertIn("cli", c["proposed_kinds"])

    def test_a_major_version_suffix_is_not_the_module_name(self):
        files = {"go.mod": "module example.com/caddy/v2\n", **{f"f{i}.go": "package caddy\n" for i in range(3)},
                 "cmd/caddy/main.go": "package main\n"}
        self.assertIn("cli", comp(draft(files))["proposed_kinds"])

    def test_a_main_package_at_the_root_is_no_library(self):
        c = comp(draft({**GO, "main.go": "package main\n"}))
        self.assertEqual(c["kind"], "unclassified")


class PythonLibraryTest(unittest.TestCase):
    def test_a_built_package_with_no_app_is_a_library(self):
        c = comp(draft({**PY, "pyproject.toml": BUILD + "[project]\nname = 'pkg'\nversion = '1'\n"}))
        self.assertEqual((c["kind"], c["sensitive"]), ("library", True))

    def test_a_project_with_no_build_system_is_an_app_not_a_library(self):
        c = comp(draft({**PY, "pyproject.toml": "[project]\nname = 'pkg'\nversion = '1'\n"}))
        self.assertEqual(c["kind"], "unclassified")

    def test_a_framework_whose_only_cli_is_a_console_script_is_a_library(self):
        toml = BUILD + ("[project]\nname = 'pkg'\nversion = '1'\nclassifiers = ['Framework :: Flask', "
                        "'Topic :: Internet :: WWW/HTTP :: WSGI :: Application Frameworks']\n"
                        "[project.scripts]\npkg = 'pkg.cli:main'\n")
        c = comp(draft({**PY, "pyproject.toml": toml}))
        self.assertEqual(c["kind"], "library")
        self.assertNotIn("proposed_kinds", c)

    def test_a_console_tool_stays_a_proposed_cli(self):
        toml = BUILD + ("[project]\nname = 'pkg'\nversion = '1'\nclassifiers = ['Environment :: Console', "
                        "'Topic :: Software Development :: Libraries']\n[project.scripts]\npkg = 'pkg.cli:main'\n")
        c = comp(draft({**PY, "pyproject.toml": toml}))
        self.assertEqual(c["kind"], "unclassified")
        self.assertIn("cli", c["proposed_kinds"])

    def test_a_package_with_routes_is_no_library(self):
        files = {**PY, "pyproject.toml": BUILD + "[project]\nname = 'pkg'\nversion = '1'\n",
                 "pkg/app.py": "from fastapi import FastAPI\napp = FastAPI()\n"}
        self.assertEqual(comp(draft(files))["kind"], "unclassified")


TS = {f"src/a{i}.ts": "export const a = 1\n" for i in range(3)}


class TypeScriptKindsTest(unittest.TestCase):
    def test_a_published_package_with_exports_and_no_bin_is_a_library(self):
        pkg = {"name": "lib", "version": "1.0.0", "exports": {".": "./dist/index.js"}}
        c = comp(draft({**TS, "package.json": json.dumps(pkg)}))
        self.assertEqual((c["kind"], c["sensitive"]), ("library", True))

    def test_a_private_or_bin_package_is_no_library(self):
        for pkg in ({"name": "app", "version": "1", "private": True, "main": "x.js"},
                    {"name": "tool", "version": "1", "main": "x.js", "bin": {"tool": "x.js"}}):
            self.assertEqual(comp(draft({**TS, "package.json": json.dumps(pkg)}))["kind"], "unclassified")

    def test_a_server_an_editor_extension_a_browser_app_or_an_npm_init_stub_is_no_library(self):
        base = {"name": "x", "version": "1.0.0", "main": "./dist/main.js"}
        for pkg, extra in (({**base, "dependencies": {"fastify": "5"}}, {}),
                           ({**base, "engines": {"vscode": "^1.90"}}, {}),
                           (base, {"index.html": "<div id=app></div>\n"}),
                           ({**base, "main": "index.js"}, {})):
            got = comp(draft({**TS, "package.json": json.dumps(pkg), **extra}))
            self.assertEqual(got["kind"], "unclassified", pkg)

    def test_a_docs_package_is_no_library(self):
        files = {"package.json": json.dumps({"name": "mono", "private": True, "workspaces": ["docs", "lib"]}),
                 **{f"{d}/package.json": json.dumps({"name": d, "version": "1", "exports": "./x.js"}) for d in ("docs", "lib")},
                 **{f"{d}/src/a{i}.ts": "export const a = 1\n" for d in ("docs", "lib") for i in range(3)}}
        got = draft(files)
        self.assertEqual((comp(got, "docs")["kind"], comp(got, "lib")["kind"]), ("unclassified", "library"))

    def test_a_next_app_proposes_ui(self):
        pkg = {"name": "site", "private": True, "dependencies": {"next": "15", "react": "19"}}
        c = comp(draft({**TS, "package.json": json.dumps(pkg), "next.config.mjs": "export default {}\n",
                        "src/app/page.tsx": "export default function P() { return null }\n"}))
        self.assertIn("ui", c["proposed_kinds"])
        self.assertEqual(c["kind"], "unclassified")

    def test_a_package_that_only_peers_on_next_proposes_nothing(self):
        pkg = {"name": "env-next", "version": "1", "main": "x.js", "peerDependencies": {"next": "15"}}
        c = comp(draft({**TS, "package.json": json.dumps(pkg)}))
        self.assertNotIn("proposed_kinds", c)


def member(d):
    return {f"{d}/package.json": json.dumps({"name": d.replace("/", "-"), "version": "1", "private": True}),
            **{f"{d}/src/a{i}.ts": "export const a = 1\n" for i in range(3)}}


class BenchTest(unittest.TestCase):
    def test_a_packages_own_bench_workspace_is_excluded_with_a_reason(self):
        files = {"package.json": json.dumps({"name": "mono", "private": True}),
                 "pnpm-workspace.yaml": "packages:\n  - packages/*\n  - packages/*/bench\n",
                 **member("packages/a"), **member("packages/a/bench"), **member("packages/b"),
                 **member("packages/b/bench")}
        got = draft(files)
        self.assertEqual(sorted(c["name"] for c in got["components"]), ["a", "b"])
        self.assertIn("packages/a/bench/**", got["exclude"])
        self.assertIn("benchmarks", got["exclude_reasons"]["packages/b/bench/**"])

    def test_a_top_level_bench_stays_a_component(self):
        files = {"package.json": json.dumps({"name": "mono", "private": True}),
                 "pnpm-workspace.yaml": "packages:\n  - packages/*\n  - bench\n", **member("packages/a"),
                 **member("bench")}
        self.assertIn("bench", [c["name"] for c in draft(files)["components"]])


FZF = {**GO, "main.go": "package main\n", **{f"shell/s{i}.sh": "echo\n" for i in range(5)},
       "install": "#!/usr/bin/env bash\necho\n", "uninstall": "#!/bin/sh\necho\n",
       "Makefile": "all:\n", "LICENSE": "MIT\n", "plugin/fzf.vim": "let g:x = 1\n"}


class ShellAndVimTest(unittest.TestCase):

    def test_root_shell_scripts_join_the_shell_component(self):
        paths = comp(draft(FZF), "shell")["paths"]
        self.assertIn("install", paths)
        self.assertIn("uninstall", paths)
        self.assertNotIn("Makefile", paths)

    def test_a_vim_plugin_folder_is_its_own_component(self):
        c = comp(draft(FZF), "vim")
        self.assertEqual((c["stack"], c["paths"]), ("generic", ["plugin/**"]))


if __name__ == "__main__":
    unittest.main()
