"""Y3: CLI checks and drafting. trycmd case files are read for help snapshots and error cases; Go CLI tests are read;
drafting keeps tool configs and drafts a nested Go module CI never builds."""
import json
import unittest

from slopdr import adapters, audit, check
from tests.helpers import make_repo

RS_BASE = {"Cargo.toml": '[package]\nname = "kitty"\n', "src/main.rs": "fn main() {}\n"}
GO_BASE = {"go.mod": "module example.com/kitty\n", "main.go": "package main\nfunc main() {}\n"}
TRYCMD = '#[test]\nfn cli() {\n    trycmd::TestCases::new().case("tests/cmd/*.toml");\n}\n'


def cli_checks(files, stack="generic"):
    repo = make_repo(files)
    comp = {"name": "kitty", "paths": ["**"], "stack": stack, "kind": "cli", "commands": {}, "verify": {}}
    cli = adapters.load_component_adapters()["cli"]
    return {c.id: c for c in cli.module.checks(repo, check.list_files(repo), comp, "")}


class TrycmdCaseTest(unittest.TestCase):
    def test_a_help_case_with_a_stdout_file_is_a_help_snapshot(self):
        # tests/ptests/ptest_x.toml runs `<cli> dir --help` and pins the help in ptest_x.stdout
        files = {**RS_BASE, "tests/cli_tests.rs": TRYCMD, "tests/cmd/help.toml": 'bin.name = "kitty"\nargs = "dir --help "\n',
                 "tests/cmd/help.stdout": "Usage: kitty [OPTIONS]\n"}
        got = cli_checks(files)["l3.cli_interface_snapshot"]
        self.assertEqual(got.result, "pass", got.detail)
        self.assertIn("tests/cmd/help.toml", got.detail)

    def test_a_help_case_with_no_stdout_or_outside_the_cases_glob_is_not(self):
        bare = {**RS_BASE, "tests/cli_tests.rs": TRYCMD, "tests/cmd/help.toml": 'bin.name = "kitty"\nargs = ["--help"]\n'}
        stray = {**RS_BASE, "tests/cli_tests.rs": TRYCMD, "other/help.toml": 'bin.name = "kitty"\nargs = "--help"\n',
                 "other/help.stdout": "Usage: kitty\n"}
        for files in (bare, stray):
            got = cli_checks(files)["l3.cli_interface_snapshot"]
            self.assertEqual(got.result, "fail", got.detail)

    def test_a_non_zero_status_code_is_an_error_case(self):
        files = {**RS_BASE, "tests/cli_tests.rs": TRYCMD, "tests/cmd/missing.toml":
                 'bin.name = "kitty"\nargs = "nonexistentdir"\nstatus.code = 2\n', "tests/cmd/missing.stderr": "no\n"}
        got = cli_checks(files)["l3.cli_error_cases"]
        self.assertEqual(got.result, "pass", got.detail)
        self.assertIn("tests/cmd/missing.toml", got.detail)

    def test_a_zero_status_code_is_not(self):
        files = {**RS_BASE, "tests/cli_tests.rs": TRYCMD, "tests/cmd/ok.toml": 'bin.name = "kitty"\nstatus.code = 0\n'}
        got = cli_checks(files)["l3.cli_error_cases"]
        self.assertNotEqual(got.result, "pass", got.detail)


class GoCliTest(unittest.TestCase):
    PARSE = ('package main\nimport "testing"\nfunc TestFlags(t *testing.T) {\n'
             '    if err := rootCmd.ParseFlags([]string{"-p"}); err != nil {\n        t.Fatal(err)\n    }\n'
             '    if !pager {\n        t.Error("pager")\n    }\n}\n')
    EXECUTE = ('package main\nimport (\n    "bytes"\n    "testing"\n)\nfunc TestRun(t *testing.T) {\n'
               '    var out bytes.Buffer\n    rootCmd.SetOut(&out)\n    rootCmd.SetArgs([]string{"README.md"})\n'
               '    if err := rootCmd.Execute(); err != nil {\n        t.Fatal(err)\n    }\n'
               '    if out.String() != want {\n        t.Errorf("got %q", out.String())\n    }\n}\n')

    def test_parse_flags_alone_is_no_cli_run(self):
        # the only CLI test calls rootCmd.ParseFlags and checks the flag variables
        got = cli_checks({**GO_BASE, "glow_test.go": self.PARSE}, "go")
        self.assertEqual(got["l3.cli_runs_present"].result, "fail", got["l3.cli_runs_present"].detail)
        self.assertEqual(got["l3.cli_error_cases"].result, "fail", got["l3.cli_error_cases"].detail)

    def test_execute_with_an_output_comparison_pins_a_run(self):
        got = cli_checks({**GO_BASE, "main_test.go": self.EXECUTE}, "go")["l3.cli_runs_present"]
        self.assertEqual(got.result, "pass", got.detail)
        self.assertIn("main_test.go", got.detail)

    def test_the_built_binary_run_and_compared_pins_a_run(self):
        test = ('package main\nimport (\n    "os/exec"\n    "testing"\n)\nfunc TestBin(t *testing.T) {\n'
                '    exec.Command("go", "build", "-o", bin, ".").Run()\n'
                '    out, _ := exec.Command(bin, "--width", "40", "x.md").Output()\n'
                '    if string(out) != want {\n        t.Fatal("diff")\n    }\n}\n')
        got = cli_checks({**GO_BASE, "bin_test.go": test}, "go")["l3.cli_runs_present"]
        self.assertEqual(got.result, "pass", got.detail)

    def test_execute_with_no_output_check_stays_unknown(self):
        test = ('package main\nimport "testing"\nfunc TestRun(t *testing.T) {\n'
                '    rootCmd.SetArgs([]string{"x"})\n    _ = rootCmd.Execute()\n}\n')
        got = cli_checks({**GO_BASE, "main_test.go": test}, "go")["l3.cli_runs_present"]
        self.assertEqual(got.result, "unknown", got.detail)

    def test_a_non_zero_exit_code_is_an_error_case(self):
        test = ('package main\nimport (\n    "os/exec"\n    "testing"\n)\nfunc TestBad(t *testing.T) {\n'
                '    err := exec.Command(bin, "--nope").Run()\n    var ee *exec.ExitError\n'
                '    if !errors.As(err, &ee) || ee.ExitCode() != 1 {\n        t.Fatal(err)\n    }\n}\n')
        got = cli_checks({**GO_BASE, "bad_test.go": test}, "go")["l3.cli_error_cases"]
        self.assertEqual(got.result, "pass", got.detail)


def draft(files):
    repo = make_repo(files)
    return audit.draft(repo, check.list_files(repo), audit.load_adapters())


TS = {"package.json": json.dumps({"name": "mono", "private": True, "workspaces": ["cli", "www"]}),
      **{f"{d}/package.json": json.dumps({"name": d, "version": "1"}) for d in ("cli", "www")},
      **{f"{d}/src/a{i}.ts": "export const a = 1\n" for d in ("cli", "www") for i in range(3)}}


class ToolConfigDraftTest(unittest.TestCase):
    def test_a_root_linter_config_is_never_excluded(self):
        # the drafted exclude held oxlint.config.ts, so the audit never read the linter config
        got = draft({**TS, "oxlint.config.ts": "export default { rules: {} }\n", "reset.d.ts": "import 'x'\n"})
        self.assertEqual(sorted(c["name"] for c in got["components"]), ["cli", "www"])
        self.assertNotIn("oxlint.config.ts", got["exclude"])
        self.assertIn("reset.d.ts", got["exclude"])
        self.assertTrue(all(c["sensitive"] for c in got["components"]))


def go(d, n=3):
    return {f"{d}/go.mod": f"module example.com/{d}\n", **{f"{d}/f{i}.go": "package m\n" for i in range(n)}}


GO_ROOT = {"go.mod": "module example.com/m\n", **{f"f{i}.go": "package m\n" for i in range(3)},
           ".github/workflows/t.yml": "jobs:\n  t:\n    steps:\n      - run: go test ./...\n"}


class NestedGoModuleDraftTest(unittest.TestCase):

    def test_a_nested_module_ci_never_builds_is_a_component_with_a_note(self):
        # remote/ is a published module; excluding it hid the audit's best finding
        got = draft({**GO_ROOT, **go("remote", 1)})
        remote = next(c for c in got["components"] if c["name"] == "remote")
        self.assertEqual(remote["paths"], ["remote/**"])
        self.assertTrue(remote["sensitive"])
        self.assertNotIn("remote/**", got["exclude"])
        self.assertIn("no CI step builds", got["notes"]["remote"])

    def test_an_unbuilt_tutorial_or_example_module_is_still_excluded(self):
        # their reviewers excluded them
        got = draft({**GO_ROOT, **go("tutorials"), **go("_examples/rest")})
        self.assertEqual([c["name"] for c in got["components"]], ["root"])
        self.assertIn("tutorials/**", got["exclude"])
        self.assertIn("_examples/rest/**", got["exclude"])


if __name__ == "__main__":
    unittest.main()
