"""First-user fixes: the command-line entry refuses a folder below the git top level and a folder outside git, names
an unreadable baseline, rejects unknown config keys and formats; remove says what it cannot give back; ledger add
checks its input; the hook stays quiet when it cannot run."""
import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from slopdr import config, remove, vendor
from slopdr.__main__ import main
from tests.helpers import commit_all, make_repo

ROOT = Path(__file__).resolve().parent.parent
CONFIG = {"version": 1, "components": [{"name": "app", "stack": "python", "paths": ["**"]}]}
BASELINE = ".slop-dr/baseline/suppressions--noqa.json"


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main(list(argv))
        except SystemExit as e:  # argparse
            code = e.code
    return code, out.getvalue(), err.getvalue()


def run_remove(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = remove.cli(list(argv))
    return code, out.getvalue(), err.getvalue()


def adopted(**extra):
    return make_repo({".slop-dr/config.json": json.dumps({**CONFIG, **extra}), "src/pkg/a.py": "x = 1\n"})


class RepoRootTest(unittest.TestCase):
    def test_subfolder_refused_by_every_command_before_writing(self):
        repo = adopted()
        sub = repo / "src" / "pkg"
        for argv in (["audit"], ["audit", "--dry-run"], ["vendor"], ["garden"],
                     ["ledger", "add", "--correction", "x", "--source", "typed", "--rung", "2"]):
            code, _, err = run(*argv, "--repo", str(sub))
            self.assertEqual(code, 2, argv)
            self.assertIn("not the top of its git repository", err)
            self.assertIn(str(repo.resolve()), err)
        code, _, err = run_remove("--repo", str(sub), "--yes")
        self.assertEqual(code, 2)
        self.assertIn("not the top of its git repository", err)
        self.assertEqual(sorted(p.name for p in sub.iterdir()), ["a.py"])
        self.assertTrue((repo / ".slop-dr/config.json").exists())

    def test_outside_git_refused_before_writing(self):
        repo = make_repo({"a.py": "x = 1\n"}, git=False)
        for argv in (["audit"], ["vendor"]):  # the dry run writes nothing, so it is allowed
            code, _, err = run(*argv, "--repo", str(repo))
            self.assertEqual(code, 2, argv)
            self.assertIn("is not in a git work tree", err)
        self.assertEqual([p.name for p in repo.iterdir()], ["a.py"])


class BaselineTest(unittest.TestCase):
    def broken(self, text, name=BASELINE):
        repo = adopted()
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
        return repo

    def test_audit_names_the_file(self):
        for text, said in (('{"paths": ', "is not valid JSON"), ("[1, 2]", "is malformed")):
            repo = self.broken(text)
            for argv in (["audit"], ["audit", "--dry-run"]):
                code, _, err = run(*argv, "--repo", str(repo))
                self.assertEqual(code, 2)
                self.assertIn("suppressions--noqa.json", err)
                self.assertIn(said, err)
                self.assertNotIn("Traceback", err)

    def test_duplicate_baseline_named(self):
        data = json.dumps({"tool": "suppressions", "rule": "noqa", "total": 0, "paths": {}})
        repo = self.broken(data)
        (repo / ".slop-dr/baseline/zz.json").write_text(data)
        code, _, err = run("audit", "--repo", str(repo))
        self.assertEqual(code, 2)
        self.assertIn("zz.json duplicates", err)

    def test_garden_reports_the_line(self):
        repo = self.broken('{"paths": ')
        code, out, _ = run("garden", "--repo", str(repo))
        self.assertEqual(code, 0)
        self.assertIn("- baselines unreadable: baseline suppressions--noqa.json is not valid JSON", out)
        self.assertIn("- not read: the audit cannot run until the baseline is fixed", out)


class ConfigKeysTest(unittest.TestCase):
    def error(self, raw):
        repo = make_repo({".slop-dr/config.json": json.dumps(raw)}, git=False)
        with self.assertRaises(config.ConfigError) as cm:
            config.load_config(repo)
        return str(cm.exception)

    def test_top_level_typo_named_with_spelling(self):
        self.assertIn('unknown key "guardrail_change" (did you mean "guardrail_changes"?)',
                      self.error({**CONFIG, "guardrail_change": "enforce"}))

    def test_component_key_at_top_level(self):
        self.assertIn('unknown key "declared" (it belongs inside a component)', self.error({**CONFIG, "declared": {}}))

    def test_component_typo(self):
        comp = {**CONFIG["components"][0], "sensitve": False}
        self.assertIn("component 'app': unknown key \"sensitve\" (did you mean \"sensitive\"?)",
                      self.error({**CONFIG, "components": [comp]}))

    def test_drafted_keys_accepted(self):
        comp = {**CONFIG["components"][0], "kind": "unclassified", "sensitive": True, "trust_level": 0,
                "proposed_kinds": {"cli": "x"}}
        repo = make_repo({".slop-dr/config.json": json.dumps(
            {**CONFIG, "components": [comp], "checks": [], "revert_window": 200, "reviewed": False,
             "guardrail_changes": "observe", "exclude": [], "exclude_reasons": {}, "folded": {}, "notes": {}})},
            git=False)
        config.load_config(repo)

    def test_unknown_format_rejected(self):
        entry = {"tool": "clippy", "format": "clippy", "command": "cargo clippy", "cwd": "."}
        self.assertIn('check 0: "format" must be one of generic, ast_grep', self.error({**CONFIG, "checks": [entry]}))
        repo = adopted(checks=[entry])
        code, _, err = run("audit", "--repo", str(repo))
        self.assertEqual(code, 2)
        self.assertIn('not "clippy"', err)


class RemoveTest(unittest.TestCase):
    def test_lists_work_git_cannot_give_back(self):
        repo = adopted()
        (repo / ".github/workflows").mkdir(parents=True)
        (repo / vendor.WORKFLOW).write_text("name: slop-dr\n")
        commit_all(repo, "adopt")
        (repo / ".slop-dr/judgement.md").write_text("notes\n")
        (repo / vendor.WORKFLOW).write_text("name: slop-dr\n# mine\n")
        code, out, _ = run_remove("--repo", str(repo))
        self.assertEqual(code, 0)
        self.assertIn("would delete, not recoverable from git: .github/workflows/slop-dr.yml (uncommitted changes)",
                      out)
        self.assertIn("would delete, not recoverable from git: .slop-dr/judgement.md (untracked)", out)
        self.assertNotIn(".slop-dr/config.json (", out)

    def test_pr_template_vendor_wrote_is_removed_whole(self):
        repo = adopted()
        vendor.vendor(repo, pr_template=True)
        _, out, _ = run_remove("--repo", str(repo), "--yes")
        self.assertIn("removed: .github/pull_request_template.md (slopdr vendor --pr-template wrote it whole)", out)
        self.assertFalse((repo / ".github/pull_request_template.md").exists())
        self.assertEqual(run_remove("--repo", str(repo))[1], "nothing to remove\n")

    def test_appended_section_taken_back_out(self):
        repo = make_repo({".slop-dr/config.json": json.dumps(CONFIG),
                          ".github/pull_request_template.md": "## Summary\n\nx\n"})
        vendor.vendor(repo, pr_template=True)
        _, out, _ = run_remove("--repo", str(repo), "--yes")
        self.assertIn("removed: .github/pull_request_template.md: its ## Verification evidence section", out)
        self.assertEqual((repo / ".github/pull_request_template.md").read_text(), "## Summary\n\nx\n")
        self.assertEqual(run_remove("--repo", str(repo))[1], "nothing to remove\n")

    def test_names_what_encode_left(self):
        repo = adopted()
        (repo / ".slop-dr/ledger").mkdir()
        (repo / ".slop-dr/ledger/e.json").write_text(json.dumps(
            {"correction": "Use the client.", "tool": "ruff", "rule": "TID251", "prose_removed": "CLAUDE.md"}))
        (repo / ".claude/skills/verify-app").mkdir(parents=True)
        _, out, _ = run_remove("--repo", str(repo), "--yes")
        self.assertIn('left in place: CLAUDE.md: encode deleted a prose rule from it ("Use the client.")', out)
        self.assertIn('left in place: ruff rule TID251 ("Use the client."), in your own config', out)
        self.assertFalse((repo / ".claude").exists())


class LedgerTest(unittest.TestCase):
    def add(self, repo, *extra):
        return run("ledger", "add", "--repo", str(repo), "--source", "typed", "--rung", "2", *extra)

    def test_rejects_bad_input(self):
        repo = adopted()
        for extra, said in ((["--correction", "  "], "correction must not be empty"),
                            (["--correction", "x", "--component", "nosuch"], "component 'nosuch' is not in"),
                            (["--correction", "x", "--bad", "no.py", "--good", "no2.py"], "--bad no.py: no such file")):
            code, _, err = self.add(repo, *extra)
            self.assertEqual(code, 2, extra)
            self.assertIn(said, err)
        self.assertFalse((repo / ".slop-dr/ledger").exists())
        self.assertEqual(self.add(repo, "--correction", "x", "--component", "app")[0], 0)


class MessagesTest(unittest.TestCase):
    def test_vendor_and_garden_without_config(self):
        repo = make_repo({"a.py": "x = 1\n"})
        for cmd in ("vendor", "garden"):
            code, _, err = run(cmd, "--repo", str(repo))
            self.assertEqual(code, 2)
            self.assertIn("run `slopdr audit` first", err)

    def test_version_flag(self):
        out = subprocess.run([sys.executable, str(ROOT / "bin/slopdr"), "--version"],
                             capture_output=True, text=True, check=False)
        self.assertEqual((out.returncode, out.stdout.strip()), (0, run("version")[1].strip()))

    def test_scorecard_repo_without_write_key(self):
        out = subprocess.run([sys.executable, str(ROOT / "bin/slopdr"), "scorecard", "--key", "k", "--repo", "d"],
                             capture_output=True, text=True, check=False)
        self.assertEqual(out.returncode, 2)
        self.assertIn("--repo goes only with --write-key", out.stderr)


@unittest.skipIf(os.name == "nt", "the hook command runs in a POSIX shell")
class HookTest(unittest.TestCase):
    def command(self):
        hooks = json.loads((ROOT / "hooks/hooks.json").read_text())["hooks"]["PostToolUse"][0]["hooks"]
        return hooks[0]["command"]

    def test_silent_when_plugin_files_or_python_missing(self):
        payload = json.dumps({"tool_input": {"file_path": "/r/CLAUDE.md"}})
        for env in ({"CLAUDE_PLUGIN_ROOT": "/nonexistent", "PATH": os.environ["PATH"]},
                    {"PATH": os.environ["PATH"]},
                    {"CLAUDE_PLUGIN_ROOT": str(ROOT), "PATH": "/nonexistent"}):
            out = subprocess.run(["/bin/sh", "-c", self.command()], input=payload, env=env, capture_output=True,
                                 text=True, check=False)
            self.assertEqual((out.returncode, out.stdout, out.stderr), (0, "", ""), env)

    def test_runs_when_present(self):
        payload = json.dumps({"tool_input": {"file_path": "x/agents.md"}})
        out = subprocess.run(["/bin/sh", "-c", self.command()], input=payload,
                             env={**os.environ, "CLAUDE_PLUGIN_ROOT": str(ROOT)}, capture_output=True, text=True,
                             check=False)
        self.assertEqual(out.returncode, 0)
        self.assertIn("/slop-dr:encode", out.stdout)

    def test_instruction_files_garden_counts(self):
        script = ROOT / "hooks/prose_nudge.py"
        for path in (".claude/rules/x.md", "/r/agents.md", "/r/.github/copilot-instructions.md", "/r/.cursorrules"):
            out = subprocess.run([sys.executable, str(script)], input=json.dumps({"tool_input": {"file_path": path}}),
                                 capture_output=True, text=True, check=False)
            self.assertIn("/slop-dr:encode", out.stdout, path)


if __name__ == "__main__":
    unittest.main()
