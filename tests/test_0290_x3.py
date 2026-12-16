"""X3: CLI checks and drafting. A help snapshot is a snapshot of the real CLI's help; an exit code passed to a test
harness keyword is an error case; a Rust test pinning the output of the built binary (CARGO_BIN_EXE_) is a CLI run."""
import unittest

from slopdr import adapters, audit, check
from tests.helpers import make_repo

PY_BASE = {"pyproject.toml": '[project]\nname = "kitty"\n[project.scripts]\nkitty = "kitty.cli:main"\n',
           "kitty/__init__.py": "", "kitty/cli.py": "import click\n@click.command()\ndef cli():\n    pass\n"}
RS_BASE = {"Cargo.toml": '[package]\nname = "kitty"\n', "src/main.rs": "fn main() {}\n"}


def cli_checks(files, stack="python"):
    repo = make_repo(files)
    comp = {"name": "kitty", "paths": ["**"], "stack": stack, "kind": "cli", "commands": {}, "verify": {}}
    cli = adapters.load_component_adapters()["cli"]
    return {c.id: c for c in cli.module.checks(repo, check.list_files(repo), comp, "")}


class HelpSnapshotTest(unittest.TestCase):
    def test_help_of_a_command_defined_in_the_test_is_no_snapshot(self):
        # CliRunner runs --help on a throwaway click command; nothing is compared with stored text
        test = ("import click\nfrom click.testing import CliRunner\n\ndef test_help(runner):\n"
                "    @click.command('my-command')\n    def my_command():\n        pass\n"
                "    result = runner.invoke(my_command, ['--help'])\n    assert 'hello' in result.output\n")
        got = cli_checks({**PY_BASE, "tests/test_options.py": test})["l3.cli_interface_snapshot"]
        self.assertEqual(got.result, "fail", got.detail)

    def test_a_runner_on_the_real_cli_with_no_stored_text_is_no_snapshot(self):
        test = ("from click.testing import CliRunner\nfrom kitty.cli import cli\n\ndef test_help():\n"
                "    result = CliRunner().invoke(cli, ['--help'])\n    assert result.output.startswith('Usage:')\n")
        got = cli_checks({**PY_BASE, "tests/test_cli.py": test})["l3.cli_interface_snapshot"]
        self.assertEqual(got.result, "fail", got.detail)

    def test_a_help_call_and_an_output_pin_in_different_tests_is_no_snapshot(self):
        # --help output only `startswith`; another test pins other output
        test = ("from kitty.cli import main\n\ndef test_help(capsys):\n    main(['--help'])\n"
                "    assert capsys.readouterr().out.startswith('usage:')\n\n"
                "def test_version(capsys):\n    main(['--version'])\n    out = capsys.readouterr().out\n"
                "    assert out == '1.0\\n'\n")
        got = cli_checks({**PY_BASE, "tests/test_main.py": test})["l3.cli_interface_snapshot"]
        self.assertEqual(got.result, "fail", got.detail)

    def test_the_real_clis_help_pinned_or_snapshotted_passes(self):
        pinned = ("from click.testing import CliRunner\nfrom kitty.cli import cli\n\ndef test_help():\n"
                  "    result = CliRunner().invoke(cli, ['--help'])\n    assert result.output == HELP\n")
        snap = ("from kitty.cli import cli\n\ndef test_help(runner, file_regression):\n"
                "    file_regression.check(runner.invoke(cli, ['--help']).output)\n")
        regressions = {"pyproject.toml": PY_BASE["pyproject.toml"] + "[dependency-groups]\ndev = ['pytest-regressions']\n"}
        for files in ({"tests/test_cli.py": pinned}, {"tests/test_cli.py": snap, **regressions}):
            got = cli_checks({**PY_BASE, **files})["l3.cli_interface_snapshot"]
            self.assertEqual(got.result, "pass", got.detail)


class ExitCodeKeywordTest(unittest.TestCase):
    def test_a_non_zero_exit_code_keyword_on_a_harness_call_is_an_error_case(self):
        # runner.pip_sync(..., expect_exit_code=2), the harness fails the test on a mismatch
        test = "def test_bad(runner):\n    out = runner.pip_sync(['x'], expect_exit_code=2)\n    assert 'x' in out.stderr\n"
        got = cli_checks({**PY_BASE, "tests/test_sync.py": test})["l3.cli_error_cases"]
        self.assertEqual(got.result, "pass", got.detail)
        self.assertIn("tests/test_sync.py", got.detail)

    def test_a_zero_exit_code_keyword_is_not(self):
        test = "def test_ok(runner):\n    runner.pip_sync(['x'], expect_exit_code=0)\n"
        got = cli_checks({**PY_BASE, "tests/test_sync.py": test})["l3.cli_error_cases"]
        self.assertEqual(got.result, "fail", got.detail)


class CargoBinExeTest(unittest.TestCase):
    HARNESS = ("use std::process;\nfn exe() -> std::path::PathBuf { env!(\"CARGO_BIN_EXE_kitty\").into() }\n"
               "pub fn assert_output(args: &[&str], expected: &str) {\n"
               "    let output = process::Command::new(exe()).args(args).output().unwrap();\n"
               "    assert_eq!(expected.as_bytes(), &output.stdout[..]);\n}\n")

    def test_a_harness_pinning_the_built_binarys_stdout_is_a_cli_run(self):
        # tests/testenv/mod.rs runs CARGO_BIN_EXE_fd through process::Command and compares stdout
        got = cli_checks({**RS_BASE, "tests/testenv/mod.rs": self.HARNESS}, "generic")["l3.cli_runs_present"]
        self.assertEqual(got.result, "pass", got.detail)
        self.assertIn("tests/testenv/mod.rs", got.detail)

    def test_running_the_binary_with_no_output_comparison_stays_unknown(self):
        rs = self.HARNESS.replace("assert_eq!(expected.as_bytes(), &output.stdout[..]);", "check(output);")
        got = cli_checks({**RS_BASE, "tests/testenv/mod.rs": rs}, "generic")["l3.cli_runs_present"]
        self.assertEqual(got.result, "unknown", got.detail)


def draft(files):
    repo = make_repo(files)
    return audit.draft(repo, check.list_files(repo), audit.load_adapters())


WORKSPACE = {"Cargo.toml": '[package]\nname = "kitty"\n[workspace]\nmembers = [".", "crates/*"]\n',
             **{f"src/m{i}.rs": "fn a() {}\n" for i in range(5)}, "src/main.rs": "fn main() {}\n",
             "crates/html/Cargo.toml": '[package]\nname = "kitty-html"\n',
             **{f"crates/html/src/m{i}.rs": "fn a() {}\n" for i in range(12)}}
SAMPLE = {"guide/src/dev/wordcount/Cargo.toml": '[package]\nname = "wordcount"\n',
          **{f"guide/src/dev/wordcount/src/m{i}.rs": "fn a() {}\n" for i in range(5)}}


class DraftTest(unittest.TestCase):
    def test_a_crate_outside_the_workspace_members_that_ci_never_builds_is_excluded(self):
        got = draft({**WORKSPACE, **SAMPLE})
        self.assertIn("guide/src/dev/wordcount/**", got["exclude"])
        self.assertIn("workspace", got["exclude_reasons"]["guide/src/dev/wordcount/**"])
        self.assertNotIn("wordcount", [c["name"] for c in got["components"]])

    def test_a_non_member_crate_ci_builds_or_a_member_depends_on_is_kept(self):
        ci = {".github/workflows/ci.yml": "on: push\njobs:\n  t:\n    runs-on: x\n    steps:\n"
              "      - run: cargo test --manifest-path guide/src/dev/wordcount/Cargo.toml\n"}
        dep = {"crates/html/Cargo.toml": '[package]\nname = "kitty-html"\n[dependencies]\n'
               'wordcount = { path = "../../guide/src/dev/wordcount" }\n'}
        wd = {".github/workflows/ci.yml": "on: push\njobs:\n  t:\n    runs-on: x\n    steps:\n      - run: cargo test\n"
              "        working-directory: ${{ env.WS }}/guide/src/dev/wordcount\n"}  # uv's trampoline
        for extra in (ci, dep, wd):
            got = draft({**WORKSPACE, **SAMPLE, **extra})
            self.assertNotIn("guide/src/dev/wordcount/**", got["exclude"])

    def test_a_front_end_folder_inside_a_crate_is_its_own_typescript_component(self):
        # the root package.json lints crates/mdbook-html/front-end by path
        front = {**{f"crates/html/front-end/js/a{i}.js": "export const a = 1\n" for i in range(6)},
                 "crates/html/front-end/css/a.css": "a {}\n"}
        lint = {"package.json": '{"scripts": {"lint": "eslint crates/html/front-end/**/*js"}}\n'}
        got = draft({**WORKSPACE, **front, **lint})
        ts = [c for c in got["components"] if c["stack"] == "typescript"]
        self.assertEqual([(c["name"], c["paths"]) for c in ts], [("front-end", ["crates/html/front-end/**"])])
        self.assertTrue(ts[0]["sensitive"])
        # JavaScript in a crate that nothing names stays the crate's
        got = draft({**WORKSPACE, **front})
        self.assertFalse([c for c in got["components"] if c["stack"] == "typescript"])

    def test_a_vendored_suite_of_json_files_is_excluded(self):
        suite = {"json/package.json": '{"name": "test-suite", "version": "0.1.0"}\n', "json/bin/annotate.ts": "x\n",
                 **{f"json/tests/draft/t{i}.json": "[]\n" for i in range(30)}}
        py = {"pyproject.toml": '[project]\nname = "kitty"\n', **{f"kitty/m{i}.py": "x = 1\n" for i in range(5)}}
        got = draft({**py, **suite})
        self.assertEqual([c["name"] for c in got["components"]], ["root"])
        self.assertIn("json/**", got["exclude"])
        self.assertIn("json/**", got["exclude_reasons"])
        # a package with scripts or dependencies is code, kept
        got = draft({**py, **suite, "json/package.json": '{"name": "s", "scripts": {"test": "x"}}\n'})
        self.assertNotIn("json/**", got["exclude"])

    def test_a_named_fixtures_folder_is_excluded(self):
        ts = {"package.json": '{"name": "kitty", "private": true}\n', **{f"src/m{i}.ts": "x\n" for i in range(5)},
              "scripts/type-error-fixtures/tsconfig.json": "{}\n",
              **{f"scripts/type-error-fixtures/t{i}.ts": "x\n" for i in range(5)}}
        got = draft(ts)
        self.assertIn("scripts/type-error-fixtures/**", got["exclude"])
        self.assertNotIn("type-error-fixtures", [c["name"] for c in got["components"]])

    def test_a_rust_binary_crate_with_an_argument_parser_proposes_cli(self):
        for manifest, extra in (('[dependencies]\nclap = "4"\n', {"src/main.rs": "fn main() {}\n"}),
                                ('[[bin]]\nname = "kt"\npath = "crates/core/main.rs"\n[dependencies]\nlexopt = "0.3"\n',
                                 {"crates/core/main.rs": "fn main() {}\n"})):
            got = draft({"Cargo.toml": '[package]\nname = "kitty"\n' + manifest,
                         **{f"src/m{i}.rs": "fn a() {}\n" for i in range(5)}, **extra})
            comp = next(c for c in got["components"] if c["name"] == "kitty")
            self.assertIn("cli", comp.get("proposed_kinds", {}), comp)
        lib = draft({"Cargo.toml": '[package]\nname = "kitty"\n[dependencies]\nclap = "4"\n',
                     **{f"src/m{i}.rs": "fn a() {}\n" for i in range(5)}})
        self.assertNotIn("cli", lib["components"][0].get("proposed_kinds", {}))
        for name, deps in (("xtask", 'clap = "4"'), ("kitty", 'clap = "4"\ntauri = "2"')):  # dev tool, desktop app
            got = draft({"Cargo.toml": f'[package]\nname = "{name}"\n[dependencies]\n{deps}\n',
                         "src/main.rs": "fn main() {}\n", **{f"src/m{i}.rs": "fn a() {}\n" for i in range(5)}})
            self.assertNotIn("cli", got["components"][0].get("proposed_kinds", {}), name)


if __name__ == "__main__":
    unittest.main()
