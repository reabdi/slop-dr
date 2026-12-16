import json
import unittest
from pathlib import Path

from slopdr import audit
from slopdr.adapters import load_component_adapters
from slopdr.check import list_files
from slopdr.config import load_config
from tests.helpers import fixture, make_repo

CASES = "tool/cases"
MEASURED = ".slop-dr/verify/tool/measured.json"
IDS = ["l3.cli_runs_present", "l3.cli_interface_snapshot", "l3.cli_cases_valid", "l3.cli_error_cases",
       "l3.cli_stable", "l3.cli_sabotage_caught"]


def adapter():
    return load_component_adapters()["cli"]


def component_of(repo: Path, commands=None, **verify) -> dict:
    component = load_config(repo)["components"][0]
    component["commands"].update(commands or {})
    for key, value in verify.items():
        if value is None:
            component["verify"].pop(key, None)
        else:
            component["verify"][key] = value
    return component


def run_checks(repo: Path, component: dict | None = None) -> dict:
    component = component or component_of(repo)
    return {c.id: c for c in adapter().module.checks(repo, list_files(repo), component, "")}


def results(repo: Path, component: dict | None = None) -> dict[str, str]:
    return {cid: c.result for cid, c in run_checks(repo, component).items()}


def write(repo: Path, rel: str, text: str) -> None:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def write_case(repo: Path, name: str, data) -> None:
    write(repo, f"{CASES}/{name}.json", data if isinstance(data, str) else json.dumps(data))


def no_cases(repo: Path) -> dict:
    """The component without verify.cases_dir."""
    return component_of(repo, cases_dir=None)


def write_measured(repo: Path, stability=None, sabotage=None) -> None:
    data = {"version": 1, "stability": stability or {"runs": 3, "unstable": []},
            "sabotage": [{"mutation": "flipped the exit code of greet", "caught": True}] if sabotage is None
            else sabotage}
    write(repo, MEASURED, json.dumps(data))


class LoadTest(unittest.TestCase):
    def test_meta(self):
        self.assertEqual(adapter().kind, "component")
        self.assertEqual(adapter().meta["map_headings"],
                         ["Commands", "How to run it", "Driving it", "What usually misleads"])

    def test_all_ids_and_rungs(self):
        got = run_checks(fixture("cli_repo"))
        self.assertEqual(sorted(got), sorted(IDS))
        self.assertEqual({cid: got[cid].rung for cid in IDS}, dict(zip(IDS, [1, 2, 2, 3, 3, 3], strict=True)))
        self.assertEqual({c.layer for c in got.values()}, {3})

    def test_fixture(self):
        got = results(fixture("cli_repo"))
        for cid in IDS[:4]:
            self.assertEqual(got[cid], "pass", cid)
        self.assertEqual((got["l3.cli_stable"], got["l3.cli_sabotage_caught"]), ("fail", "fail"))

    def test_audit_runs_the_adapter(self):
        report = audit.run_audit(fixture("cli_repo"))
        got = {k["id"]: k["result"] for c in report["components"] for k in c["checks"]}
        self.assertEqual(got["l3.kind_set"], "pass")
        for cid in IDS:
            self.assertIn(cid, got)


class VerifyRemedyTest(unittest.TestCase):
    def remedy(self, kind):
        cfg = {"version": 1, "components": [{"name": "tool", "kind": kind, "stack": "python", "paths": ["tool/**"],
                                             "commands": {"doctor": "x"}}]}
        repo = make_repo({".slop-dr/config.json": json.dumps(cfg), "tool/cli.py": "print(1)\n",
                          "tool/test_cli.py": "def test_x():\n    assert True\n"})
        [check] = [k for c in audit.run_audit(repo)["components"] for k in c["checks"]
                   if k["id"] == "l3.verify_in_ci"]
        self.assertEqual(check["result"], "fail")
        return check["remedy"]

    def test_names_every_runnable_step(self):
        for kind in ("api", "cli", "data-model"):
            remedy = self.remedy(kind)
            for key in ("commands.verify", "commands.drift", "commands.migrate", "verify.snapshots"):
                self.assertIn(key, remedy, kind)
            self.assertEqual("verify.cases_dir" in remedy, kind == "cli", kind)


class RunnableTest(unittest.TestCase):
    def comp(self, commands=None, verify=None):
        return {"name": "tool", "kind": "cli", "commands": commands or {}, "verify": {"snapshots": [], **(verify or {})}}

    def test_runnable(self):
        runnable = adapter().module.runnable
        self.assertFalse(runnable(self.comp()))
        self.assertFalse(runnable(self.comp({"doctor": "x"})))
        self.assertFalse(runnable(self.comp(verify={"cases_dir": "cases"})))
        self.assertFalse(runnable(self.comp({"cli": "tool"})))
        self.assertTrue(runnable(self.comp({"cli": "tool"}, {"cases_dir": "cases"})))
        self.assertTrue(runnable(self.comp({"verify": "pytest"})))
        self.assertTrue(runnable(self.comp({"drift": "x"})))


class RunsPresentTest(unittest.TestCase):
    def test_pass_on_a_valid_case(self):
        repo = fixture("cli_repo")
        check = run_checks(repo)["l3.cli_runs_present"]
        self.assertEqual(check.result, "pass")
        self.assertIn("2 valid cases", check.detail)

    def test_pass_on_a_golden_signal_in_a_test(self):
        repo = fixture("cli_repo")
        write(repo, "tool/tests/test_golden.py",
              "from click.testing import CliRunner\n\ndef test_help():\n    CliRunner().invoke(None)\n")
        check = run_checks(repo, no_cases(repo))["l3.cli_runs_present"]
        self.assertEqual(check.result, "pass")
        self.assertIn("tool/tests/test_golden.py", check.detail)

    def test_pass_on_a_snapshot_file(self):
        repo = fixture("cli_repo")
        write(repo, "tool/tests/__snapshots__/test_cli.ambr", "x\n")
        self.assertEqual(results(repo, no_cases(repo))["l3.cli_runs_present"], "pass")

    def test_fail_when_nothing_and_the_scan_is_complete(self):
        repo = fixture("cli_repo")
        check = run_checks(repo, no_cases(repo))["l3.cli_runs_present"]
        self.assertEqual(check.result, "fail")
        self.assertTrue(check.remedy)

    def test_a_comment_or_readme_does_not_count(self):
        repo = fixture("cli_repo")
        write(repo, "tool/tests/test_more.py", "# from click.testing import CliRunner\nx = 'syrupy'\n")
        write(repo, "tool/README.md", "We use CliRunner and syrupy.\n")
        self.assertEqual(results(repo, no_cases(repo))["l3.cli_runs_present"], "fail")

    def test_only_invalid_cases_do_not_count(self):
        repo = fixture("cli_repo")
        write_case(repo, "greet", "{not json")
        write_case(repo, "bad-flag", {"args": "--nope"})
        self.assertEqual(results(repo)["l3.cli_runs_present"], "fail")

    def test_unknown_when_a_test_file_is_unscanned(self):
        repo = fixture("cli_repo")
        write(repo, "tool/cmd/main_test.go", "package main\nfunc TestRun(t *testing.T) { _ = rootCmd.Execute() }\n")
        check = run_checks(repo, no_cases(repo))["l3.cli_runs_present"]
        self.assertEqual(check.result, "unknown")
        self.assertIn("tool/cmd/main_test.go", check.detail)
        self.assertIn("declared", check.remedy)

    def test_a_valid_case_passes_even_with_unscanned_files(self):
        repo = fixture("cli_repo")
        write(repo, "tool/cmd/main_test.go", "package main\n")
        self.assertEqual(results(repo)["l3.cli_runs_present"], "pass")


class InterfaceSnapshotTest(unittest.TestCase):
    def test_pass_on_a_snapshot_entry(self):
        check = run_checks(fixture("cli_repo"))["l3.cli_interface_snapshot"]
        self.assertEqual(check.result, "pass")
        self.assertIn("help", check.detail)

    def test_pass_on_drift(self):
        repo = fixture("cli_repo")
        self.assertEqual(results(repo, component_of(repo, {"drift": "make check-help"}, snapshots=[]))
                         ["l3.cli_interface_snapshot"], "pass")

    def test_fail_on_neither(self):
        repo = fixture("cli_repo")
        check = run_checks(repo, component_of(repo, snapshots=[]))["l3.cli_interface_snapshot"]
        self.assertEqual(check.result, "fail")
        self.assertIn("snapshot", check.remedy)


class CasesValidTest(unittest.TestCase):
    def bad(self, repo: Path) -> str:
        check = run_checks(repo)["l3.cli_cases_valid"]
        self.assertEqual(check.result, "fail")
        return check.detail

    def test_pass(self):
        check = run_checks(fixture("cli_repo"))["l3.cli_cases_valid"]
        self.assertEqual(check.result, "pass")
        self.assertIn("2 cases", check.detail)

    def test_na_without_cases_dir(self):
        repo = fixture("cli_repo")
        self.assertEqual(results(repo, no_cases(repo))["l3.cli_cases_valid"], "na")

    def test_fail_on_bad_json(self):
        repo = fixture("cli_repo")
        write_case(repo, "broken", "{not json")
        self.assertIn("broken", self.bad(repo))

    def test_fail_on_a_missing_expected_file(self):
        repo = fixture("cli_repo")
        (repo / CASES / "expected" / "greet.out").unlink()
        self.assertIn("greet", self.bad(repo))

    def test_fail_on_an_expected_file_outside_the_repo(self):
        repo = fixture("cli_repo")
        write_case(repo, "escape", {"args": [], "stdout": "../../../../etc/hostname"})
        self.assertIn("escape", self.bad(repo))

    def test_fail_on_bad_fields(self):
        for name, data in [("not-object", []), ("no-args", {"exit": 0}), ("args-str", {"args": "x"}),
                           ("exit-str", {"args": [], "exit": "0"}), ("exit-bool", {"args": [], "exit": True}),
                           ("env", {"args": [], "env": {"A": 1}}), ("files", {"args": [], "files": ["a"]}),
                           ("creates", {"args": [], "creates": "x"}), ("stdin", {"args": [], "stdin": 1}),
                           ("contains", {"args": [], "stderr_contains": "x"}),
                           ("norm-shape", {"args": [], "normalize": [["a"]]}),
                           ("norm-regex", {"args": [], "normalize": [["(", "x"]]}),
                           ("typo", {"args": [], "exit_code": 1})]:
            with self.subTest(name=name):
                repo = fixture("cli_repo")
                write_case(repo, name, data)
                self.assertIn(name, self.bad(repo))

    def test_the_runner_keys_are_accepted(self):
        repo = fixture("cli_repo")
        write(repo, f"{CASES}/expected/usage.err", "usage: tool\n")
        write_case(repo, "more", {"args": ["x"], "stdout_text": "", "stderr": "expected/usage.err",
                                  "stdout_contains": [], "timeout": 5, "exit": 2})
        self.assertEqual(results(repo)["l3.cli_cases_valid"], "pass")

    def test_fail_on_a_missing_stderr_file(self):
        repo = fixture("cli_repo")
        write_case(repo, "noerr", {"args": [], "stderr": "expected/none.err"})
        self.assertIn("noerr", self.bad(repo))

    def test_fail_on_a_git_ignored_golden(self):
        repo = fixture("cli_repo")
        write(repo, ".gitignore", "new.out\n")
        write(repo, f"{CASES}/expected/new.out", "x\n")
        write_case(repo, "ignored", {"args": [], "stdout": "expected/new.out"})
        self.assertIn("ignored (its stdout file is not listed by git)", self.bad(repo))

    def test_fail_when_the_dir_holds_no_case(self):
        repo = fixture("cli_repo")
        detail = run_checks(repo, component_of(repo, cases_dir="tool/nowhere"))["l3.cli_cases_valid"].detail
        self.assertIn("tool/nowhere", detail)
        self.assertEqual(results(repo, component_of(repo, cases_dir="tool/nowhere"))["l3.cli_cases_valid"], "fail")

    def test_files_in_subfolders_are_not_cases(self):
        repo = fixture("cli_repo")
        write(repo, f"{CASES}/expected/listing.json", '{"items": []}\n')
        self.assertEqual(results(repo)["l3.cli_cases_valid"], "pass")

    def test_names_at_most_ten(self):
        repo = fixture("cli_repo")
        for i in range(12):
            write_case(repo, f"bad{i:02d}", "{")
        detail = self.bad(repo)
        self.assertIn("bad09", detail)
        self.assertNotIn("bad10", detail)
        self.assertIn("2 more", detail)


class ErrorCasesTest(unittest.TestCase):
    def test_pass_on_a_case_with_a_nonzero_exit(self):
        check = run_checks(fixture("cli_repo"))["l3.cli_error_cases"]
        self.assertEqual(check.result, "pass")
        self.assertIn("bad-flag", check.detail)

    def test_pass_on_a_test_assertion(self):
        repo = fixture("cli_repo")
        write(repo, "tool/tests/test_errors.py",
              "def test_bad(run):\n    result = run('--nope')\n    assert result.exit_code == 2\n")
        check = run_checks(repo, no_cases(repo))["l3.cli_error_cases"]
        self.assertEqual(check.result, "pass")
        self.assertIn("tool/tests/test_errors.py", check.detail)

    def test_fail_when_only_zero_exits(self):
        repo = fixture("cli_repo")
        (repo / CASES / "bad-flag.json").unlink()
        check = run_checks(repo)["l3.cli_error_cases"]
        self.assertEqual(check.result, "fail")
        self.assertTrue(check.remedy)

    def test_fail_without_cases(self):
        repo = fixture("cli_repo")
        self.assertEqual(results(repo, no_cases(repo))["l3.cli_error_cases"], "fail")

    def test_an_invalid_case_does_not_count(self):
        repo = fixture("cli_repo")
        write_case(repo, "bad-flag", {"args": ["--nope"], "exit": 2, "stdout": "expected/missing.out"})
        self.assertEqual(results(repo)["l3.cli_error_cases"], "fail")

    def test_unknown_when_a_test_file_is_unscanned(self):
        repo = fixture("cli_repo")
        (repo / CASES / "bad-flag.json").unlink()
        write(repo, "tool/spec/cli_spec.rb", "describe 'x' do end\n")
        check = run_checks(repo)["l3.cli_error_cases"]
        self.assertEqual(check.result, "unknown")
        self.assertIn("tool/spec/cli_spec.rb", check.detail)


class MeasuredTest(unittest.TestCase):
    def check(self, repo: Path, cid: str):
        return run_checks(repo)[cid]

    def test_pass(self):
        repo = fixture("cli_repo")
        write_measured(repo)
        got = results(repo)
        self.assertEqual((got["l3.cli_stable"], got["l3.cli_sabotage_caught"]), ("pass", "pass"))

    def test_fail_when_missing(self):
        repo = fixture("cli_repo")
        for cid in ("l3.cli_stable", "l3.cli_sabotage_caught"):
            check = self.check(repo, cid)
            self.assertEqual(check.result, "fail")
            self.assertIn("measure", check.detail)

    def test_fail_when_malformed(self):
        repo = fixture("cli_repo")
        write(repo, MEASURED, '{"stability": {"runs": "3"}, "sabotage": "x"}')
        got = results(repo)
        self.assertEqual((got["l3.cli_stable"], got["l3.cli_sabotage_caught"]), ("fail", "fail"))

    def test_stable_fails_on_unstable(self):
        repo = fixture("cli_repo")
        write_measured(repo, stability={"runs": 3, "unstable": ["case:greet"]})
        check = self.check(repo, "l3.cli_stable")
        self.assertEqual(check.result, "fail")
        self.assertIn("case:greet", check.detail)

    def test_stable_fails_on_fewer_runs(self):
        repo = fixture("cli_repo")
        write_measured(repo, stability={"runs": 2, "unstable": []})
        self.assertEqual(self.check(repo, "l3.cli_stable").result, "fail")

    def test_sabotage_fails_on_a_miss(self):
        repo = fixture("cli_repo")
        write_measured(repo, sabotage=[{"mutation": "renamed --name", "caught": False},
                                       {"mutation": "flipped an exit code", "caught": True}])
        check = self.check(repo, "l3.cli_sabotage_caught")
        self.assertEqual(check.result, "fail")
        self.assertIn("renamed --name", check.detail)

    def test_sabotage_fails_when_none_recorded(self):
        repo = fixture("cli_repo")
        write_measured(repo, sabotage=[])
        self.assertEqual(self.check(repo, "l3.cli_sabotage_caught").result, "fail")


class HeldOut9CliTest(unittest.TestCase):
    """The adapters' check on public-repo shapes."""

    def test_a_test_that_runs_the_cli_and_pins_its_output_counts(self):
        # run_pipx_cli([...]) then capsys.readouterr().out == "..."; pre-commit: main.main([...]), out == ...
        for n, body in enumerate((
                ("def test_x(capsys):\n    assert not run_pipx_cli(['list'])\n"
                "    assert capsys.readouterr().out == 'nothing\\n'\n"),
                ("from tool import cli\n\ndef test_x(capsys):\n    cli.main(['greet', 'x'])\n"
                "    out, _ = capsys.readouterr()\n    assert out == expected\n"),
                ("import subprocess\n\ndef test_x():\n    p = subprocess.run(['tool', 'greet'], capture_output=True)\n"
                "    assert p.stdout == b'hello'\n"))):
            with self.subTest(body):
                repo = fixture("cli_repo")
                write(repo, f"tool/tests/test_pin{n}.py", body)
                check = run_checks(repo, no_cases(repo))["l3.cli_runs_present"]
                self.assertEqual(check.result, "pass", check.detail)
                self.assertIn(f"test_pin{n}.py", check.detail)
        # running it without pinning the output, or pinning output it never ran, is no golden test
        for n, body in enumerate(("def test_x(capsys):\n    run_pipx_cli(['list'])\n    assert 'x' in capsys.readouterr().out\n",
                                  "def test_x(capsys):\n    print('a')\n    assert capsys.readouterr().out == 'a\\n'\n",
                                  "def test_x(capsys):\n    run_pipx_cli(['list'])\n    assert capsys.readouterr().out is None\n")):
            with self.subTest(body):
                repo = fixture("cli_repo")
                write(repo, f"tool/tests/test_nopin{n}.py", body)
                self.assertEqual(results(repo, no_cases(repo))["l3.cli_runs_present"], "fail")

    def test_a_committed_help_snapshot_suite_passes_the_interface_snapshot(self):
        # file_regression of `run_cli(<cmd>, "--help")`; npm: tap snapshots named `usage <command>`
        regressions = {"pyproject.toml": "[project]\ndependencies = ['pytest-regressions']\n"}
        npm_snaps = {"tap-snapshots/tool/test/docs.js.test.cjs":
                     "exports[`tool/test/docs.js TAP usage access > must match snapshot 1`] = `x`\n"
                     "exports[`tool/test/docs.js TAP usage audit > must match snapshot 1`] = `y`\n"}
        for rel, body, extra in (
                ("tool/tests/test_help.py", ("def test_help(capsys, file_regression):\n    run_cli('bump', '--help')\n"
                 "    file_regression.check(capsys.readouterr().out)\n"), regressions),
                ("tool/tests/test_sub.py", ("def test_help(capsys, file_regression):\n    main(['help', 'bump'])\n"
                 "    file_regression.check(capsys.readouterr().out)\n"), regressions),
                ("tool/test/help.js", "t.matchSnapshot(await run(['init', '-h']))\n", {}),
                ("tool/test/docs.js", "t.test('usage', async t => {\n  t.matchSnapshot(npm.usage)\n})\n", npm_snaps)):
            with self.subTest(rel):
                repo = fixture("cli_repo")
                for k, v in extra.items():
                    write(repo, k, v)
                write(repo, rel, body)
                comp = component_of(repo, snapshots=None)
                comp["paths"].append("tap-snapshots/**")  # npm's snapshots sit at its package root
                check = run_checks(repo, comp)["l3.cli_interface_snapshot"]
                self.assertEqual(check.result, "pass", check.detail)
                self.assertIn(rel, check.detail)
        # a snapshot test that only mentions the words, or snapshots something else, does not
        for rel, body, extra in (
                ("tool/test/x.js", "t.matchSnapshot(render())\n", {}),
                ("tool/test/docs.js", "t.test('usage', async t => {\n  t.matchSnapshot(npm.usage)\n})\n", {}),
                ("tool/test/notify.js", "t.matchSnapshot(msg, 'help text for the update notice')\n", {}),
                ("tool/tests/test_words.py", ("def test_x(file_regression):\n    out = render(title='help')\n"
                 "    file_regression.check(out, basename='usage')\n"), regressions)):
            with self.subTest(rel):
                repo = fixture("cli_repo")
                for k, v in extra.items():
                    write(repo, k, v)
                write(repo, rel, body)
                self.assertEqual(results(repo, component_of(repo, snapshots=None))["l3.cli_interface_snapshot"],
                                 "fail")

    def test_a_non_zero_exit_in_any_assertion_form_counts(self):
        for n, (rel, body) in enumerate((
                ("tool/test/a.js", "t.equal(process.exitCode, 1)\n"),  # npm (tap)
                ("tool/tests/test_a.py", "def test_x():\n    assert run_pipx_cli(['install', 'nope']) == 1\n"),
                ("tool/tests/test_b.py", "def test_x(excinfo):\n    assert excinfo.value.code == 2\n"),
                ("tool/tests/test_c.py", ("import pytest\n\ndef test_x():\n    with pytest.raises(SystemExit):\n"
                                         "        main(['--bad'])\n")),
                ("tool/testdata/fail.txtar", "! exec tool --bad\nstderr 'unknown flag'\n"))):  # a testscript case
            with self.subTest(rel):
                repo = fixture("cli_repo")
                write(repo, rel.replace("a.", f"a{n}.") if rel.endswith(".js") else rel, body)
                check = run_checks(repo, no_cases(repo))["l3.cli_error_cases"]
                self.assertEqual(check.result, "pass", check.detail)

    def test_systemexit_around_help_is_not_an_error_case(self):
        # --help exits 0 through SystemExit
        for n, body in enumerate((
                "import pytest\n\ndef test_x():\n    with pytest.raises(SystemExit):\n        main(['bump', '--help'])\n",
                "import pytest\n\ndef test_x():\n    pytest.raises(SystemExit, main, ['--version'])\n",
                "def test_x():\n    assert run_cli(['list']) == 0\n")):
            with self.subTest(body):
                repo = fixture("cli_repo")
                write(repo, f"tool/tests/test_help{n}.py", body)
                self.assertEqual(results(repo, no_cases(repo))["l3.cli_error_cases"], "fail")

    def test_the_audit_scans_only_the_files_the_component_owns(self):
        # npm: a drafted `*.js` pattern also matches workspaces/ files another component owns
        repo = fixture("cli_repo", git=False)
        cfg = json.loads((repo / ".slop-dr/config.json").read_text())
        cfg["components"][0]["paths"] = ["tool/**", "**/*.py"]
        cfg["components"][0]["verify"].pop("cases_dir")
        cfg["components"].append({"name": "ws", "stack": "python", "paths": ["workspaces/**"]})
        write(repo, ".slop-dr/config.json", json.dumps(cfg))
        write(repo, "workspaces/lib/tests/test_lib.py", "def test_x(r):\n    assert r.exit_code == 2\n")
        from tests.helpers import _init
        _init(repo)
        got = {(comp["name"], c["id"]): c for comp in audit.run_audit(repo, write=False)["components"]
               for c in comp["checks"]}
        self.assertNotIn("test_lib.py", got[("tool", "l3.cli_error_cases")]["detail"])
        self.assertEqual(got[("tool", "l3.cli_error_cases")]["result"], "fail")


if __name__ == "__main__":
    unittest.main()
