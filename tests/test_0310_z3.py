"""Drafting. A Go server serving a buf protobuf contract is proposed `api`, not `cli`; a root of
under three source files of its stack in a workspace root is not drafted (a scripts/, a CSS-only package),
unless one sits at the top or in a folder with a build file of its own; a CI run of `<script>_test.sh` beside the
shell component's own `<script>.sh` is its test suite."""
import json
import unittest

from slopdr import audit, check
from tests.helpers import make_repo
from tests.test_runners_tools import checks_of, run

GO_MOD = "module example.test/srv\n\ngo 1.22\n"
SERVER = 'package api\n\nfunc Serve(s *grpc.Server) {\n\tpb.RegisterNoteServiceServer(s, impl{})\n}\n'
CMD = 'package main\n\nimport "github.com/spf13/cobra"\n\nfunc main() { _ = cobra.Command{} }\n'
PKG = json.dumps({"name": "x", "private": True, "workspaces": ["packages/*"]})


def draft(files):
    repo = make_repo(files)
    return {c["name"]: c for c in audit.draft(repo, check.list_files(repo), audit.load_adapters())["components"]}


def go_server(**extra):
    return {"go.mod": GO_MOD, "cmd/srv/main.go": CMD, "server/api.go": SERVER,
            "proto/note.proto": 'syntax = "proto3";\n', "proto/buf.yaml": "version: v2\n", **extra}


def ts_package(name):
    return {f"packages/{name}/package.json": json.dumps({"name": name, "private": True}),
            f"packages/{name}/tsconfig.json": "{}", **{f"packages/{name}/src/m{i}.ts": "export {}\n" for i in range(5)}}


class ProtoServerKind(unittest.TestCase):
    def test_go_server_with_buf_contract_is_api_not_cli(self):
        got = draft(go_server())["root"]
        self.assertEqual(list(got["proposed_kinds"]), ["api"])
        self.assertIn("proto/buf.yaml", got["proposed_kinds"]["api"])
        self.assertIs(got["sensitive"], True)

    def test_contract_with_no_server_keeps_cli(self):
        got = draft(go_server(**{"server/api.go": "package api\n\nfunc Call(c pb.NoteServiceClient) {}\n"}))["root"]
        self.assertEqual(list(got["proposed_kinds"]), ["cli"])

    def test_server_with_no_buf_config_keeps_cli(self):
        files = go_server()
        del files["proto/buf.yaml"]
        self.assertEqual(list(draft(files)["root"]["proposed_kinds"]), ["cli"])


class TinyRoot(unittest.TestCase):
    def test_scripts_folder_of_shell_and_one_mjs_is_no_component(self):
        got = draft({"package.json": PKG, **ts_package("a"), "scripts/one.sh": "echo\n", "scripts/two.sh": "echo\n",
                     "scripts/three.sh": "echo\n", "scripts/port.mjs": "export {}\n"})
        self.assertNotIn("root", got)
        self.assertFalse([c for c in got.values() if any(p.startswith("scripts") for p in c["paths"])])

    def test_css_only_package_and_root_script_join_no_typescript_root(self):
        shell = {f"deploy/s{i}.sh": "echo\n" for i in range(5)}
        got = draft({"package.json": PKG, **ts_package("a"), **shell, "setup.sh": "echo\n",
                     "packages/tw/package.json": json.dumps({"name": "tw", "private": True}),
                     "packages/tw/index.css": "a {}\n", "packages/tw/postcss.config.js": "module.exports = {}\n"})
        self.assertEqual(sorted(got), ["a", "shell"])
        self.assertIn("setup.sh", got["shell"]["paths"])
        self.assertIs(got["shell"]["sensitive"], True)

    def test_three_source_files_keep_the_root(self):
        got = draft({"package.json": PKG, **ts_package("a"), **{f"tools/t{i}.ts": "export {}\n" for i in range(3)}})
        self.assertEqual(got["root"]["stack"], "typescript")

    def test_a_root_that_is_a_package_keeps_its_folders(self):
        got = draft({"package.json": json.dumps({"name": "x", "version": "1.0.0"}), **ts_package("a"),
                     "src/index.ts": "export {}\n"})
        self.assertIn("root", got)

    def test_source_at_the_top_keeps_the_root(self):
        got = draft({"package.json": PKG, **ts_package("a"), "index.ts": "export {}\n"})
        self.assertIn("root", got)

    def test_folder_with_its_own_manifest_is_never_folded_away(self):
        # one source file in a package of its own (folded into the root as a tool folder): the root stays
        got = draft({"package.json": PKG, **ts_package("a"),
                     "tools/x/package.json": json.dumps({"name": "x", "private": True}), "tools/x/index.js": "1\n"})
        self.assertIn("root", got)
        got = draft({"go.mod": GO_MOD, "main.go": "package main\n\nfunc main() {}\n", **ts_package("a")})
        self.assertIn("root", got)


SMOKE = ("on: [pull_request]\njobs:\n  smoke:\n    runs-on: ubuntu-latest\n    steps:\n"
         "      - uses: actions/checkout@v4\n      - run: ./scripts/{0}\n")
SHELL = [{"name": "shell", "stack": "generic", "paths": ["scripts/*.sh"], "kind": "unclassified"}]


class ShellTestScript(unittest.TestCase):
    def files(self, name):
        return {".github/workflows/smoke.yml": SMOKE.format(name), "scripts/entrypoint.sh": "#!/bin/sh\necho\n",
                "scripts/entrypoint_test.sh": "#!/bin/sh\n./scripts/entrypoint.sh | grep -q x\n",
                "scripts/release.sh": "#!/bin/sh\necho\n"}

    def test_ci_run_of_owned_test_script_is_the_suite(self):
        got = checks_of(run(self.files("entrypoint_test.sh"), SHELL), "shell")["l3.verify_in_ci"]
        self.assertEqual(got["result"], "pass", got["detail"])
        self.assertIn("entrypoint_test.sh", got["detail"])

    def test_ci_run_of_a_plain_script_is_no_test(self):
        got = checks_of(run(self.files("release.sh"), SHELL), "shell")["l3.verify_in_ci"]
        self.assertNotEqual(got["result"], "pass")

    def test_a_test_script_that_tests_no_script_of_the_component_is_no_test(self):
        files = {**self.files("integration_test.sh"), "scripts/integration_test.sh": "#!/bin/sh\nmake test\n"}
        got = checks_of(run(files, SHELL), "shell")["l3.verify_in_ci"]
        self.assertNotEqual(got["result"], "pass")

    def test_component_a_test_runner_reads_is_not_credited_by_a_script(self):
        comp = [{"name": "app", "stack": "python", "paths": ["**"], "kind": "unclassified"}]
        files = {**self.files("entrypoint_test.sh"), "pyproject.toml": "[project]\nname = 'app'\n",
                 "app/core.py": "x = 1\n", "tests/test_core.py": "def test_x():\n    assert True\n"}
        got = checks_of(run(files, comp), "app")["l3.verify_in_ci"]
        self.assertNotEqual(got["result"], "pass")


if __name__ == "__main__":
    unittest.main()
