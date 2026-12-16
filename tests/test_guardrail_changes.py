import json
import unittest
from pathlib import Path

from tests.helpers import commit_all, make_repo, needs_posix_shell
from tests.test_check import run, violation

NOTE = "slop-dr: note: guardrail changes are observed, not enforced"
CMD = "cat violations.json"


def entry(tool="fake", cwd=".", command=CMD, **extra):
    return {"tool": tool, "format": "generic", "command": command, "cwd": cwd, **extra}


def write_config(repo: Path, **config) -> None:
    (repo / ".slop-dr" / "config.json").write_text(json.dumps(config))


def guard_repo(checks=None, patterns=None, files=None, **config) -> Path:
    """A committed repo with a config, a suppression file, and no violations."""
    config = {"checks": checks if checks is not None else [entry()], **config}
    return make_repo({
        ".slop-dr/config.json": json.dumps(config),
        ".slop-dr/bin/suppressions.json": json.dumps(patterns or []),
        "violations.json": "[]",
        **(files or {}),
    })


def supp(repo: Path) -> Path:
    return repo / ".slop-dr" / "bin" / "suppressions.json"


def check_head(repo: Path):
    return run(repo, "check", "--base-ref", "HEAD", suppressions=supp(repo))


def guard_lines(out) -> list[str]:
    return [l for l in out.stdout.splitlines() if l.startswith("GUARDRAIL CHANGED")]


@needs_posix_shell
class GuardrailChangesTest(unittest.TestCase):
    def test_no_change_prints_nothing(self):
        out = check_head(guard_repo())
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual(guard_lines(out), [])
        self.assertNotIn(NOTE, out.stdout)

    def test_check_entry_removed(self):
        repo = guard_repo(checks=[entry(), entry(tool="other", cwd="web")])
        write_config(repo, checks=[entry()])
        out = check_head(repo)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual(guard_lines(out), ["GUARDRAIL CHANGED check entry removed: tool=other cwd=web"])
        self.assertIn(NOTE, out.stdout)
        self.assertIn("no new violations", out.stdout)

    def test_check_entry_changed_names_keys_not_command(self):
        repo = guard_repo()
        write_config(repo, checks=[entry(command="echo '[]' # secret-cmd", paths=["src/*"])])
        out = check_head(repo)
        self.assertEqual(guard_lines(out),
                         ["GUARDRAIL CHANGED check entry changed: tool=fake cwd=. (command, paths)"])
        self.assertNotIn("secret-cmd", out.stdout + out.stderr)

    def test_adding_check_entry_or_pattern_prints_nothing(self):
        repo = guard_repo(patterns=[{"name": "noqa", "regex": "noqa", "globs": ["*.py"]}])
        write_config(repo, checks=[entry(), entry(tool="new", cwd="x")])
        supp(repo).write_text(json.dumps([{"name": "noqa", "regex": "noqa", "globs": ["*.py"]},
                                          {"name": "zz", "regex": "zz", "globs": ["*.py"]}]))
        (repo / "x").mkdir()
        (repo / "x" / "violations.json").write_text("[]")
        out = check_head(repo)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        # The suppression file is compared by pattern, not as a bin file, so adding one prints nothing.
        self.assertEqual(guard_lines(out), [])

    def test_observed_on_prints_pattern_line_only(self):
        repo = guard_repo(patterns=[{"name": "noqa", "regex": "noqa", "globs": ["*.py"]}])
        supp(repo).write_text(json.dumps([{"name": "noqa", "regex": "noqa", "globs": ["*.py"], "observed": True}]))
        self.assertEqual(guard_lines(check_head(repo)), ["GUARDRAIL CHANGED suppression pattern changed: noqa (observed)"])

    def test_adding_pattern_passes_in_enforce_mode(self):
        repo = guard_repo(patterns=[{"name": "noqa", "regex": "noqa", "globs": ["*.py"]}], guardrail_changes="enforce")
        supp(repo).write_text(json.dumps([{"name": "noqa", "regex": "noqa", "globs": ["*.py"]},
                                          {"name": "zz", "regex": "zz", "globs": ["*.py"]}]))
        out = check_head(repo)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual(guard_lines(out), [])

    def test_suppression_pattern_removed_and_changed(self):
        repo = guard_repo(patterns=[{"name": "a", "regex": "aaa", "globs": ["*.py"]},
                                    {"name": "b", "regex": "bbb", "globs": ["*.py"]},
                                    {"name": "c", "regex": "ccc", "globs": ["*.py"]}])
        supp(repo).write_text(json.dumps([{"name": "a", "regex": "aaa", "globs": ["*.py", "*.pyi"]},
                                          {"name": "c", "regex": "ccc", "globs": ["*.py"], "observed": True}]))
        out = check_head(repo)
        self.assertEqual(guard_lines(out), [
            "GUARDRAIL CHANGED suppression pattern changed: a (globs)",
            "GUARDRAIL CHANGED suppression pattern changed: c (observed)",
            "GUARDRAIL CHANGED suppression pattern removed: b",
        ])

    def test_bin_files_added_removed_changed(self):
        repo = guard_repo(files={".slop-dr/bin/check.py": "x\n", ".slop-dr/bin/normalizers/a.py": "a\n"})
        (repo / ".slop-dr/bin/check.py").write_text("y\n")
        (repo / ".slop-dr/bin/normalizers/a.py").unlink()
        (repo / ".slop-dr/bin/new.py").write_text("n\n")
        (repo / ".slop-dr/bin/normalizers/__pycache__").mkdir()
        (repo / ".slop-dr/bin/normalizers/__pycache__/a.cpython-311.pyc").write_bytes(b"\0")
        out = check_head(repo)
        self.assertEqual(guard_lines(out), [
            "GUARDRAIL CHANGED bin file added: .slop-dr/bin/new.py",
            "GUARDRAIL CHANGED bin file changed: .slop-dr/bin/check.py",
            "GUARDRAIL CHANGED bin file removed: .slop-dr/bin/normalizers/a.py",
        ])

    def test_workflow_changed_and_removed(self):
        wf = ".github/workflows/slop-dr.yml"
        repo = guard_repo(files={wf: "on: push\n"})
        (repo / wf).write_text("on: workflow_dispatch\n")
        self.assertEqual(guard_lines(check_head(repo)), [f"GUARDRAIL CHANGED workflow changed: {wf}"])
        (repo / wf).unlink()
        self.assertEqual(guard_lines(check_head(repo)), [f"GUARDRAIL CHANGED workflow removed: {wf}"])

    def test_workflow_added_prints_nothing(self):
        repo = guard_repo()
        (repo / ".github/workflows").mkdir(parents=True)
        (repo / ".github/workflows/slop-dr.yml").write_text("on: push\n")
        self.assertEqual(guard_lines(check_head(repo)), [])

    def test_component_no_longer_sensitive(self):
        comps = [{"name": "api", "stack": "python", "paths": ["api/**"]},
                 {"name": "web", "stack": "typescript", "paths": ["web/**"], "sensitive": False}]
        repo = guard_repo(components=comps)
        write_config(repo, checks=[entry()], components=[
            {"name": "api", "stack": "python", "paths": ["api/**"], "sensitive": False},
            {"name": "web", "stack": "typescript", "paths": ["web/**"], "sensitive": True}])
        self.assertEqual(guard_lines(check_head(repo)), ["GUARDRAIL CHANGED component no longer sensitive: api"])

    def test_base_without_config_prints_nothing(self):
        repo = make_repo({"violations.json": "[]"})
        (repo / ".slop-dr/bin").mkdir(parents=True)
        supp(repo).write_text("[]")
        write_config(repo, checks=[entry()])
        out = check_head(repo)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual(guard_lines(out), [])
        self.assertNotIn(NOTE, out.stdout)

    def test_all_zero_base_ref_prints_nothing(self):
        repo = guard_repo(checks=[entry(), entry(tool="other", cwd="web")])
        write_config(repo, checks=[entry()])
        out = run(repo, "check", "--base-ref", "0" * 40, suppressions=supp(repo))
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual(guard_lines(out), [])

    def test_enforce_from_base_fails(self):
        repo = guard_repo(checks=[entry(), entry(tool="other", cwd="web")], guardrail_changes="enforce")
        write_config(repo, checks=[entry()], guardrail_changes="enforce")
        out = check_head(repo)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertEqual(guard_lines(out), ["GUARDRAIL CHANGED check entry removed: tool=other cwd=web"])
        self.assertNotIn(NOTE, out.stdout)
        self.assertNotIn("no new violations", out.stdout)

    def test_mode_is_read_from_base_not_working_tree(self):
        repo = guard_repo(checks=[entry(), entry(tool="other", cwd="web")], guardrail_changes="enforce")
        write_config(repo, checks=[entry()], guardrail_changes="observe")  # cannot switch itself off
        self.assertEqual(check_head(repo).returncode, 1)
        repo = guard_repo(checks=[entry(), entry(tool="other", cwd="web")])
        write_config(repo, checks=[entry()], guardrail_changes="enforce")  # nor on, for itself
        self.assertEqual(check_head(repo).returncode, 0)

    def test_guardrail_lines_follow_new_violations(self):
        repo = guard_repo(checks=[entry(), entry(tool="other", cwd="web")])
        write_config(repo, checks=[entry()])
        (repo / "violations.json").write_text(json.dumps([violation("R1", "a.py", 1)]))
        out = check_head(repo)
        self.assertEqual(out.returncode, 1)
        lines = out.stdout.splitlines()
        self.assertTrue(lines[0].startswith("NEW VIOLATIONS fake R1"), out.stdout)
        self.assertEqual(lines[2], "GUARDRAIL CHANGED check entry removed: tool=other cwd=web", out.stdout)


@needs_posix_shell
class RuleFileTest(unittest.TestCase):
    """Checker scripts and ast-grep rules judge the change too, so they are compared like .slop-dr/bin/.

    A command `cat violations.json # <file>` names a file without running it.
    """

    def test_loosened_checker_rule_and_command_script_are_reported(self):
        checks = [entry(tool="lintx", command="python3 tools/lint_x.py --strict"),
                  entry(tool="chk", cwd="web", command="python3 ../.slop-dr/checkers/no_bad.py 'a b'")]
        files = {"tools/lint_x.py": "print('[]')  # base\n",
                 ".slop-dr/checkers/no_bad.py": "# base checker\n",
                 ".slop-dr/checkers/gone.py": "# base\n",
                 ".slop-dr/rules/no-eval.yml": "id: no-eval\n",
                 "web/x.txt": "x\n"}
        repo = guard_repo(checks=checks, files=files)
        (repo / "tools/lint_x.py").write_text("print('[]')  # loosened\n")
        (repo / ".slop-dr/checkers/no_bad.py").write_text("print('[]')\n")
        (repo / ".slop-dr/checkers/gone.py").unlink()
        (repo / ".slop-dr/rules/no-eval.yml").write_text("id: no-eval\nseverity: off\n")
        self.assertEqual(guard_lines(check_head(repo)), [
            "GUARDRAIL CHANGED rule file changed: .slop-dr/checkers/no_bad.py",
            "GUARDRAIL CHANGED rule file changed: .slop-dr/rules/no-eval.yml",
            "GUARDRAIL CHANGED rule file changed: tools/lint_x.py",
            "GUARDRAIL CHANGED rule file removed: .slop-dr/checkers/gone.py",
        ])

    def test_command_script_removed(self):
        repo = guard_repo(checks=[entry(command=f"{CMD} # tools/lint_x.py")], files={"tools/lint_x.py": "x\n"})
        (repo / "tools/lint_x.py").unlink()
        out = check_head(repo)
        self.assertIn("GUARDRAIL CHANGED rule file removed: tools/lint_x.py", guard_lines(out))

    def test_added_rule_files_print_nothing(self):
        repo = guard_repo(files={".slop-dr/checkers/a.py": "a\n"})
        (repo / ".slop-dr/checkers/b.py").write_text("b\n")
        (repo / ".slop-dr/rules").mkdir()
        (repo / ".slop-dr/rules/r.yml").write_text("id: r\n")
        self.assertEqual(guard_lines(check_head(repo)), [])

    def test_file_in_two_rules_prints_once(self):
        repo = guard_repo(checks=[entry(command=f"{CMD} # .slop-dr/checkers/a.py"),
                                  entry(tool="t2", command=f"{CMD} # ./.slop-dr/checkers/a.py")],
                          files={".slop-dr/checkers/a.py": "a\n"})
        (repo / ".slop-dr/checkers/a.py").write_text("print('[]')\n")
        self.assertEqual(guard_lines(check_head(repo)), ["GUARDRAIL CHANGED rule file changed: .slop-dr/checkers/a.py"])

    def test_unbalanced_quotes_fall_back_to_whitespace(self):
        repo = guard_repo(checks=[entry(command=f"{CMD} # tools/lint_x.py \"oops")], files={"tools/lint_x.py": "x\n"})
        (repo / "tools/lint_x.py").write_text("y\n")
        self.assertIn("GUARDRAIL CHANGED rule file changed: tools/lint_x.py", guard_lines(check_head(repo)))

    def test_bin_file_named_in_command_prints_bin_line_only(self):
        repo = guard_repo(checks=[entry(command=f"{CMD} # .slop-dr/bin/x.py")], files={".slop-dr/bin/x.py": "x\n"})
        (repo / ".slop-dr/bin/x.py").write_text("y\n")
        self.assertEqual(guard_lines(check_head(repo)), ["GUARDRAIL CHANGED bin file changed: .slop-dr/bin/x.py"])


class ObservedPatternTest(unittest.TestCase):
    def _repo(self, observed: bool) -> Path:
        pattern = {"name": "test-skip-py", "regex": r"@pytest\.mark\.skip", "globs": ["*.py"]}
        if observed:
            pattern["observed"] = True
        repo = guard_repo(patterns=[pattern])
        (repo / "t.py").write_text("@pytest.mark.skip\ndef test_a(): pass\n@pytest.mark.skip\n")
        return repo

    def test_observed_pattern_with_new_hits_exits_0(self):
        repo = self._repo(observed=True)
        out = run(repo, "check", suppressions=supp(repo))
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("OBSERVED suppressions test-skip-py: 2 now, baseline 0", out.stdout)
        self.assertIn("  t.py: 2 (baseline 0), lines 1, 3\n", out.stdout)
        self.assertNotIn("NEW VIOLATIONS", out.stdout)
        self.assertIn("no new violations", out.stdout)

    def test_same_pattern_not_observed_exits_1(self):
        repo = self._repo(observed=False)
        out = run(repo, "check", suppressions=supp(repo))
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("NEW VIOLATIONS suppressions test-skip-py: 2 now, baseline 0", out.stdout)
        self.assertNotIn("OBSERVED", out.stdout)

    def test_observed_pattern_can_be_baselined(self):
        repo = self._repo(observed=True)
        out = run(repo, "baseline", "--tool", "suppressions", suppressions=supp(repo))
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        out = run(repo, "check", suppressions=supp(repo))
        self.assertNotIn("OBSERVED", out.stdout)


class ConfigKeyTest(unittest.TestCase):
    def test_guardrail_changes_default_and_validation(self):
        from slopdr import config
        repo = make_repo({".slop-dr/config.json": json.dumps({"version": 1})}, git=False)
        self.assertEqual(config.load_config(repo)["guardrail_changes"], "observe")
        for value in ("enforce", "observe"):
            (repo / ".slop-dr/config.json").write_text(json.dumps({"version": 1, "guardrail_changes": value}))
            self.assertEqual(config.load_config(repo)["guardrail_changes"], value)
        for value in ("off", True, None):
            (repo / ".slop-dr/config.json").write_text(json.dumps({"version": 1, "guardrail_changes": value}))
            with self.assertRaises(config.ConfigError):
                config.load_config(repo)


if __name__ == "__main__":
    unittest.main()


class BaseCopyJudgesTest(unittest.TestCase):
    """CI runs the base branch's copy of .slop-dr/bin/ from outside the repo, with its own patterns."""

    def run_base_copy(self, repo: Path, base_patterns: list) -> object:
        import tempfile
        outside = Path(tempfile.mkdtemp(prefix="slopdr-base-"))
        (outside / "suppressions.json").write_text(json.dumps(base_patterns))
        return run(repo, "check", "--base-ref", "HEAD", suppressions=outside / "suppressions.json")

    def test_added_pattern_in_repo_copy_prints_nothing(self):
        noqa = {"name": "noqa", "regex": "noqa", "globs": ["*.py"]}
        repo = guard_repo(patterns=[noqa])
        supp(repo).write_text(json.dumps([noqa, {"name": "new", "regex": "x", "globs": ["*.py"]}]))
        out = self.run_base_copy(repo, [noqa])
        self.assertEqual(guard_lines(out), [], out.stdout + out.stderr)

    def test_removed_pattern_in_repo_copy_is_reported(self):
        noqa = {"name": "noqa", "regex": "noqa", "globs": ["*.py"]}
        repo = guard_repo(patterns=[noqa])
        supp(repo).write_text("[]")
        out = self.run_base_copy(repo, [noqa])
        self.assertEqual(guard_lines(out), ["GUARDRAIL CHANGED suppression pattern removed: noqa"])

    def test_changed_checker_in_repo_is_reported(self):
        repo = guard_repo(files={".slop-dr/bin/check.py": "# base\n"})
        (repo / ".slop-dr" / "bin" / "check.py").write_text("# loosened\n")
        out = self.run_base_copy(repo, [])
        self.assertEqual(guard_lines(out), ["GUARDRAIL CHANGED bin file changed: .slop-dr/bin/check.py"])

    def test_deleted_pattern_file_reports_each_pattern(self):
        noqa = {"name": "noqa", "regex": "noqa", "globs": ["*.py"]}
        repo = guard_repo(patterns=[noqa])
        supp(repo).unlink()
        out = self.run_base_copy(repo, [noqa])
        self.assertEqual(guard_lines(out), ["GUARDRAIL CHANGED suppression pattern removed: noqa"])


class ExcludeWidenedTest(unittest.TestCase):
    def test_new_exclude_globs_are_reported(self):
        repo = guard_repo(exclude=["data/**"])
        write_config(repo, checks=[entry()], exclude=["data/**", "zz/**", "gen/**"])
        out = check_head(repo)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual(guard_lines(out), ["GUARDRAIL CHANGED exclude widened: gen/**, zz/**"])

    def test_exclude_added_where_base_had_none(self):
        repo = guard_repo()
        write_config(repo, checks=[entry()], exclude=["data/**"])
        self.assertEqual(guard_lines(check_head(repo)), ["GUARDRAIL CHANGED exclude widened: data/**"])

    def test_narrowing_exclude_prints_nothing(self):
        repo = guard_repo(exclude=["data/**", "gen/**"])
        write_config(repo, checks=[entry()], exclude=["data/**"])
        self.assertEqual(guard_lines(check_head(repo)), [])
