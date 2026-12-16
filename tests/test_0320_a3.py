"""Drafting. Go files inside another stack's folder (an embed shim) belong to the Go module of the nearest
go.mod; a published npm launcher of a prebuilt binary and a stack language's few stray
files are no component; a Go command that serves HTTP is proposed `api`, not `cli`."""
import json
import unittest

from slopdr import audit, check, config
from tests.helpers import make_repo

GO_MOD = "module example.test/app\n\ngo 1.22\n"
GO_PKGS = {f"internal/p{i}/p.go": f"package p{i}\n" for i in range(5)}
CMD = 'package main\n\nimport "github.com/spf13/cobra"\n\nfunc main() { _ = cobra.Command{} }\n'
EMBED = 'package web\n\nimport "embed"\n\n//go:embed dist/*\nvar assets embed.FS\n'
WEB = {"web/package.json": json.dumps({"name": "web", "private": True, "dependencies": {"vue": "3"}}),
       "web/tsconfig.json": '{"compilerOptions": {"strict": true}}',
       **{f"web/src/m{i}.ts": "export {}\n" for i in range(6)}}

LAUNCHER = {"npm/cli/package.json": json.dumps({"name": "@x/cli", "version": "1.0.0", "bin": {"x": "bin/x.js"},
                                                "optionalDependencies": {"@x/cli-linux-x64": "1.0.0"}}),
            "npm/cli/bin/x.js": "require('child_process').spawnSync('x')\n"}


def drafted(files):
    repo = make_repo(files)
    return audit.draft(repo, check.list_files(repo), audit.load_adapters())["components"]


def owner(comps, path):
    c = config.component_for(path, comps)
    return c and c["name"]


class GoEmbedShim(unittest.TestCase):
    def test_go_files_in_a_ts_folder_join_the_root_module(self):
        comps = drafted({"go.mod": GO_MOD, "main.go": CMD, **GO_PKGS, **WEB, "web/assets.go": EMBED,
                         "web/embed_dev.go": "//go:build dev\n\npackage web\n"})
        self.assertNotIn("go", [c["name"] for c in comps])
        self.assertEqual(owner(comps, "web/assets.go"), "root")
        self.assertEqual(owner(comps, "web/src/m0.ts"), "web")

    def test_go_files_join_a_nested_module_component(self):
        files = {"go.mod": GO_MOD, "main.go": CMD, **GO_PKGS, "svc/go.mod": "module example.test/svc\n\ngo 1.22\n",
                 **{f"svc/pkg/s{i}.go": "package pkg\n" for i in range(5)},
                 **{k.replace("web/", "svc/web/"): v for k, v in WEB.items()}, "svc/web/assets.go": EMBED,
                 ".github/workflows/ci.yml": "on: pull_request\njobs:\n  t:\n    runs-on: x\n    steps:\n"
                                             "      - run: go test ./...\n        working-directory: svc\n"}
        comps = drafted(files)
        self.assertEqual(owner(comps, "svc/web/assets.go"), owner(comps, "svc/pkg/s0.go"))
        self.assertEqual(next(c for c in comps if c["name"] == owner(comps, "svc/web/assets.go"))["stack"], "go")


class TrivialComponents(unittest.TestCase):
    def test_published_binary_launcher_is_no_component(self):
        comps = drafted({"go.mod": GO_MOD, "main.go": CMD, **GO_PKGS, **LAUNCHER})
        self.assertEqual([c["name"] for c in comps], ["root"])
        self.assertNotIn("package.json", comps[0].get("proposed_kinds", {}).get("cli", ""))

    def test_published_cli_without_platform_binaries_stays(self):
        pkg = {"name": "@x/cli", "version": "1.0.0", "bin": {"x": "bin/x.js"}}
        comps = drafted({"go.mod": GO_MOD, "main.go": CMD, **GO_PKGS, **LAUNCHER,
                         "npm/cli/package.json": json.dumps(pkg)})
        self.assertIn("cli", [c["name"] for c in comps])

    def test_few_stray_scripts_and_tool_config_are_no_component(self):
        stray = {"commitlint.config.js": "module.exports = {}\n", "tools/a.mjs": "export {}\n",
                 "tools/b.mjs": "export {}\n", "tools/a.test.mjs": "export {}\n",
                 **{f"ops/s{i}.sh": "echo\n" for i in range(6)}, "ops/t/load_test.ts": "export {}\n"}
        comps = drafted({"go.mod": GO_MOD, "main.go": CMD, **GO_PKGS, **stray})
        self.assertNotIn("typescript", [c["stack"] for c in comps])

    def test_a_test_suite_folder_is_still_a_component(self):
        suite = {f"e2e/specs/s{i}.spec.js": "test('x', () => {})\n" for i in range(6)}
        comps = drafted({"go.mod": GO_MOD, "main.go": CMD, **GO_PKGS, **suite})
        self.assertEqual(owner(comps, "e2e/specs/s0.spec.js"), "typescript")


class GoHttpServerKind(unittest.TestCase):
    SERVE = 'package cmd\n\nimport "net/http"\n\nfunc serve() {\n\tsrv := &http.Server{Addr: ":80"}\n\t_ = srv\n}\n'

    def kinds(self, **extra):
        comps = drafted({"go.mod": GO_MOD, "cmd/app/main.go": CMD, **GO_PKGS, **extra})
        return comps[0].get("proposed_kinds", {})

    def test_go_command_serving_http_is_api(self):
        got = self.kinds(**{"cmd/app/root.go": self.SERVE})
        self.assertEqual(list(got), ["api"])
        self.assertIn("cmd/app/root.go", got["api"])

    def test_gin_listener_is_api(self):
        got = self.kinds(**{"internal/srv/r.go": 'package srv\n\nfunc R() { r := gin.Default(); _ = r }\n'})
        self.assertEqual(list(got), ["api"])

    def test_http_only_in_tests_keeps_cli(self):
        got = self.kinds(**{"cmd/app/root_test.go": self.SERVE})
        self.assertEqual(list(got), ["cli"])

    def test_cobra_in_a_test_file_is_no_cli(self):
        comps = drafted({"go.mod": GO_MOD, "cmd/cmd_test.go": CMD.replace("package main", "package cmd"),
                         "cmd/root.go": "package cmd\n", **GO_PKGS})
        self.assertNotIn("cli", comps[0].get("proposed_kinds", {}))


if __name__ == "__main__":
    unittest.main()
