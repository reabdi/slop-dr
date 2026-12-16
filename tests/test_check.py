import json
import subprocess
import sys
import unittest
from pathlib import Path

from slopdr import check
from tests.helpers import commit_all, make_repo, needs_posix_shell

SCRIPT = Path(__file__).resolve().parent.parent / "slopdr" / "check.py"


def violation(rule: str, path: str, line: int) -> dict:
    return {"rule": rule, "path": path, "line": line, "message": f"{rule} at {path}:{line}"}


def fake_repo(violations: list[dict], command: str = "cat violations.json",
              components: list[dict] | None = None) -> Path:
    config = {"checks": [{"tool": "fake", "format": "generic", "command": command, "cwd": "."}]}
    if components is not None:
        config["components"] = components
    return make_repo({
        ".slop-dr/config.json": json.dumps(config),
        "violations.json": json.dumps(violations),
    })


def set_violations(repo: Path, violations: list[dict]) -> None:
    (repo / "violations.json").write_text(json.dumps(violations))


def run(repo: Path, *args: str, suppressions: Path | None = None) -> subprocess.CompletedProcess:
    supp = suppressions or (repo.parent / "no-such-suppressions.json")
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args, "--repo", str(repo), "--suppressions-file", str(supp)],
        capture_output=True, text=True,
    )


TWO = [violation("R1", "a.py", 1), violation("R1", "b.py", 2)]


class PureFunctionTest(unittest.TestCase):
    def test_rel_posix_absolute_and_backslash(self):
        repo = Path("/r"); cwd = repo / "web"
        self.assertEqual(check.rel_posix("/r/web/src/a.ts", repo, cwd), "web/src/a.ts")
        self.assertEqual(check.rel_posix("src\\a.ts", repo, cwd), "web/src/a.ts")
        self.assertEqual(check.rel_posix("src/a.ts", repo, repo), "src/a.ts")

    def test_baseline_path_sanitizes_rule(self):
        p = check.baseline_path(Path("/r"), "eslint", "@typescript-eslint/no-explicit-any")
        self.assertEqual(p.name, "eslint--@typescript-eslint__no-explicit-any.json")

    def test_list_files_without_git_skips_vendor_dirs(self):
        repo = make_repo({"a.py": "", "node_modules/x.js": "", ".venv/y.py": ""}, git=False)
        self.assertEqual(check.list_files(repo), ["a.py"])

    def test_scan_suppressions_counts_lines(self):
        repo = make_repo({"a.ts": "// eslint-disable-next-line\nx\n// eslint-disable\n", "b.py": "x  # noqa\n"})
        pats = [{"name": "eslint-disable", "regex": "eslint-disable", "globs": ["*.ts"]}]
        v = check.scan_suppressions(repo, pats, check.list_files(repo))
        self.assertEqual([(x["path"], x["line"]) for x in v], [("a.ts", 1), ("a.ts", 3)])
        self.assertEqual({x["tool"] for x in v}, {"suppressions"})
        self.assertEqual({x["message"] for x in v}, {"eslint-disable"})  # never the source line


@needs_posix_shell
class RatchetTest(unittest.TestCase):
    def test_check_passes_when_violations_are_baselined(self):
        repo = fake_repo(TWO)
        self.assertEqual(run(repo, "baseline", "--tool", "fake").returncode, 0)
        self.assertEqual(json.loads(check.baseline_path(repo, "fake", "R1").read_text())["total"], 2)
        out = run(repo, "check")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("no new violations", out.stdout)

    def test_baseline_with_no_violations_says_so(self):
        repo = fake_repo([])
        out = run(repo, "baseline", "--tool", "fake")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout, "no violations; no baseline written\n")
        self.assertFalse(check.baseline_dir(repo).exists() and any(check.baseline_dir(repo).iterdir()))

    def test_check_fails_on_new_violation(self):
        repo = fake_repo(TWO)
        run(repo, "baseline", "--tool", "fake")
        set_violations(repo, TWO + [violation("R1", "c.py", 3)])
        out = run(repo, "check")
        self.assertEqual(out.returncode, 1)
        self.assertIn("R1", out.stdout)

    def test_check_fails_on_unbaselined_rule(self):
        repo = fake_repo(TWO)
        run(repo, "baseline", "--tool", "fake")
        set_violations(repo, TWO + [violation("R2", "a.py", 5)])
        out = run(repo, "check")
        self.assertEqual(out.returncode, 1)
        self.assertIn("R2", out.stdout)

    def test_moving_a_violation_between_files_passes(self):
        repo = fake_repo(TWO)
        self.assertEqual(run(repo, "baseline", "--tool", "fake").returncode, 0)
        set_violations(repo, [violation("R1", "a.py", 1), violation("R1", "c.py", 9)])
        out = run(repo, "check")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("no new violations", out.stdout)

    def test_baseline_growth_against_base_ref_fails(self):
        repo = fake_repo(TWO)
        run(repo, "baseline", "--tool", "fake")
        commit_all(repo, "baseline")
        path = check.baseline_path(repo, "fake", "R1")
        self.assertEqual(json.loads(path.read_text())["total"], 2)
        check.write_baseline(repo, "fake", "R1", {"a.py": 1, "b.py": 2})
        self.assertEqual(run(repo, "check").returncode, 0)  # the ratchet alone passes
        out = run(repo, "check", "--base-ref", "HEAD")
        self.assertEqual(out.returncode, 1)
        self.assertIn("R1", out.stdout)

    def test_new_baseline_file_since_base_ref_is_allowed(self):
        repo = fake_repo(TWO)
        check.write_baseline(repo, "fake", "R1", {"a.py": 1, "b.py": 1})
        self.assertEqual(check.baseline_growth(repo, "HEAD"), [])

    def test_tighten_lowers_and_deletes(self):
        repo = fake_repo([violation("R1", "a.py", 1)])
        check.write_baseline(repo, "fake", "R1", {"a.py": 2, "b.py": 1})
        check.write_baseline(repo, "fake", "R2", {"a.py": 2})
        self.assertEqual(run(repo, "tighten").returncode, 0)
        self.assertEqual(json.loads(check.baseline_path(repo, "fake", "R1").read_text())["total"], 1)
        self.assertFalse(check.baseline_path(repo, "fake", "R2").exists())

    def test_missing_tool_is_exit_2(self):
        repo = fake_repo(TWO, command="no-such-tool-xyz")
        out = run(repo, "check")
        self.assertEqual(out.returncode, 2)
        self.assertIn("no-such-tool-xyz", out.stderr)

    def test_nonzero_exit_with_no_violations_is_exit_2(self):
        repo = fake_repo(TWO, command="echo '[]'; exit 3")
        self.assertEqual(run(repo, "check").returncode, 2)

    def test_nonzero_exit_with_violations_is_normal(self):
        repo = fake_repo(TWO, command="cat violations.json; exit 1")
        self.assertEqual(run(repo, "baseline", "--tool", "fake").returncode, 0)
        self.assertEqual(json.loads(check.baseline_path(repo, "fake", "R1").read_text())["total"], 2)
        out = run(repo, "check")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("no new violations", out.stdout)

    def test_violations_under_slop_dr_are_not_counted(self):
        repo = fake_repo([violation("R1", ".slop-dr/rules/fixtures/r1/bad.py", 1),
                          violation("R1", ".slop-dr/bin/check.py", 2)])
        out = run(repo, "check")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("no new violations (0 known)", out.stdout)

    def test_nonzero_exit_with_only_slop_dr_violations_is_clean(self):
        repo = fake_repo([violation("R1", ".slop-dr/bin/check.py", 2)], command="cat violations.json; exit 1")
        out = run(repo, "check")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)

    def test_lookalike_slop_dr_paths_are_counted(self):
        # A nested .slop-dr/ folder is Slop Doctor's too (a copy vendored into a subfolder); a lookalike name is not.
        repo = fake_repo([violation("R1", "src/.slop-dr/x.py", 1), violation("R1", ".slop-drx/a.py", 2)])
        out = run(repo, "check")
        self.assertEqual(out.returncode, 1)
        self.assertNotIn("src/.slop-dr/x.py", out.stdout)
        self.assertIn(".slop-drx/a.py", out.stdout)

    def test_unparseable_output_is_exit_2(self):
        repo = fake_repo(TWO, command="echo not-json")
        self.assertEqual(run(repo, "check").returncode, 2)

    def test_suppression_growth_fails_check(self):
        repo = make_repo({".slop-dr/config.json": json.dumps({"checks": []}), "a.ts": "// eslint-disable\n"})
        supp = make_repo({"suppressions.json": json.dumps(
            [{"name": "eslint-disable", "regex": "eslint-disable", "globs": ["*.ts"]}])}, git=False) / "suppressions.json"
        self.assertEqual(run(repo, "baseline", "--tool", "suppressions", suppressions=supp).returncode, 0)
        self.assertEqual(json.loads(check.baseline_path(repo, "suppressions", "eslint-disable").read_text())["total"], 1)
        (repo / "a.ts").write_text("// eslint-disable\n// eslint-disable\n")
        out = run(repo, "check", suppressions=supp)
        self.assertEqual(out.returncode, 1)
        self.assertIn("eslint-disable", out.stdout)


def secret(rule: str, path: str, line: int) -> dict:
    return {"rule": rule, "path": path, "line": line, "message": f"SECRET-{path}"}


def comp(name: str, paths: list[str], sensitive=None) -> dict:
    c = {"name": name, "paths": paths}
    if sensitive is not None:
        c["sensitive"] = sensitive
    return c


class SensitiveOutputTest(unittest.TestCase):
    def test_message_withheld_without_components(self):
        repo = fake_repo([secret("R1", "a.py", 7)])
        out = run(repo, "check")
        self.assertEqual(out.returncode, 1)
        self.assertIn("  a.py: 1 (baseline 0), lines 7\n", out.stdout)
        self.assertNotIn("SECRET", out.stdout + out.stderr)

    def test_sensitive_defaults_to_true(self):
        repo = fake_repo([secret("R1", "a.py", 7)], components=[comp("root", ["**"])])
        out = run(repo, "check")
        self.assertNotIn("SECRET", out.stdout + out.stderr)

    def test_message_shown_only_for_non_sensitive_owner(self):
        comps = [comp("root", ["**"], False), comp("vault", ["vault/**"], True), comp("web", ["web/*.ts"], False)]
        repo = fake_repo([secret("R1", "a.py", 1), secret("R1", "vault/k.py", 2), secret("R1", "web/x.ts", 3)],
                         components=comps)
        out = run(repo, "check")
        self.assertEqual(out.returncode, 1)
        self.assertIn("  a.py: 1 (baseline 0), lines 1: SECRET-a.py\n", out.stdout)
        self.assertIn("  web/x.ts: 1 (baseline 0), lines 3: SECRET-web/x.ts\n", out.stdout)
        self.assertIn("  vault/k.py: 1 (baseline 0), lines 2\n", out.stdout)
        self.assertNotIn("SECRET-vault", out.stdout)

    def test_unowned_path_is_withheld(self):
        repo = fake_repo([secret("R1", "other/a.py", 1)], components=[comp("web", ["web/**"], False)])
        out = run(repo, "check")
        self.assertIn("  other/a.py: 1 (baseline 0), lines 1\n", out.stdout)
        self.assertNotIn("SECRET", out.stdout)

    def test_suppression_regression_never_prints_source_line(self):
        repo = make_repo({".slop-dr/config.json": json.dumps({"checks": [], "components": [comp("r", ["**"], False)]}),
                          "a.py": "token = 'hunter2'  # noqa\n"})
        supp = make_repo({"s.json": json.dumps([{"name": "noqa", "regex": "#\\s*noqa", "globs": ["*.py"]}])},
                         git=False) / "s.json"
        out = run(repo, "check", suppressions=supp)
        self.assertEqual(out.returncode, 1)
        self.assertIn("  a.py: 1 (baseline 0), lines 1: noqa\n", out.stdout)
        self.assertNotIn("hunter2", out.stdout)

    def failure(self, components):
        repo = fake_repo([], command="echo LEAKED-LINE >&2; exit 127", components=components)
        out = run(repo, "check")
        self.assertEqual(out.returncode, 2)
        return out.stderr

    def test_tool_failure_withholds_stderr_by_default(self):
        for comps in (None, [], [comp("a", ["**"])], [comp("a", ["a/**"], False), comp("b", ["b/**"], True)]):
            err = self.failure(comps)
            self.assertNotIn("LEAKED", err.replace("echo LEAKED-LINE", ""), comps)
            self.assertIn("output withheld (sensitive component); re-run locally: echo LEAKED-LINE", err)

    def test_tool_failure_shows_stderr_when_nothing_is_sensitive(self):
        err = self.failure([comp("a", ["a/**"], False), comp("b", ["b/**"], False)])
        self.assertIn("\nLEAKED-LINE", err)
        self.assertNotIn("withheld", err)

    def test_parse_failure_withholds_stderr(self):
        repo = fake_repo([], command="echo LEAKED-LINE >&2; echo not-json")
        out = run(repo, "check")
        self.assertEqual(out.returncode, 2)
        self.assertNotIn("\nLEAKED-LINE", out.stderr)
        self.assertIn("output withheld", out.stderr)


class BaseRefTest(unittest.TestCase):
    def test_all_zero_base_ref_skips_growth(self):
        repo = fake_repo(TWO)
        run(repo, "baseline", "--tool", "fake")
        out = run(repo, "check", "--base-ref", "0" * 40)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        notes = [l for l in out.stdout.splitlines() if "all-zero" in l]
        self.assertEqual(len(notes), 1, out.stdout)

    def test_unknown_base_ref_is_exit_2(self):
        repo = fake_repo(TWO)
        run(repo, "baseline", "--tool", "fake")
        out = run(repo, "check", "--base-ref", "0" * 39 + "1")
        self.assertEqual(out.returncode, 2)
        self.assertIn("not found", out.stderr)



def ledger_entry(repo: Path, name: str, data) -> None:
    folder = repo / ".slop-dr" / "ledger"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(data if isinstance(data, str) else json.dumps(data))


class RegressionOutputTest(unittest.TestCase):
    def test_lists_every_line_of_the_rule_in_the_path(self):
        repo = fake_repo([violation("R1", "src/a.kt", 265)])
        run(repo, "baseline", "--tool", "fake")
        set_violations(repo, [violation("R1", "src/a.kt", 301), violation("R1", "src/a.kt", 265),
                              violation("R2", "src/a.kt", 5)])
        out = run(repo, "check")
        self.assertEqual(out.returncode, 1)
        self.assertIn("NEW VIOLATIONS fake R1: 2 now, baseline 1\n  src/a.kt: 2 (baseline 1), lines 265, 301\n",
                      out.stdout)

    def test_more_than_ten_lines_end_with_dots(self):
        repo = fake_repo([violation("R1", "a.py", n) for n in range(12, 0, -1)])
        out = run(repo, "check")
        self.assertIn("  a.py: 12 (baseline 0), lines 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, ...\n", out.stdout)

    def test_non_sensitive_shows_first_message_after_lines(self):
        repo = fake_repo([secret("R1", "a.py", 9), secret("R1", "a.py", 3)], components=[comp("r", ["**"], False)])
        out = run(repo, "check")
        self.assertIn("  a.py: 2 (baseline 0), lines 3, 9: SECRET-a.py\n", out.stdout)


class LedgerCorrectionTest(unittest.TestCase):
    def check(self, entries, components=None):
        repo = fake_repo([secret("R1", "a.py", 1)], components=components)
        for name, data in entries.items():
            ledger_entry(repo, name, data)
        out = run(repo, "check")
        self.assertEqual(out.returncode, 1, out.stderr)
        self.assertNotIn("SECRET", out.stdout + out.stderr)
        return out.stdout

    def test_correction_printed_for_sensitive_component(self):
        stdout = self.check({"a.json": {"tool": "fake", "rule": "R1", "correction": "Use  the\n shared client."},
                             "b.json": {"tool": "fake", "rule": "R2", "correction": "Other rule."},
                             "c.json": {"tool": "other", "rule": "R1", "correction": "Other tool."}},
                            components=[comp("root", ["**"])])
        self.assertIn("  a.py: 1 (baseline 0), lines 1\n  rule: Use the shared client.\n", stdout)
        self.assertNotIn("Other", stdout)

    def test_no_match_prints_nothing_extra(self):
        stdout = self.check({"a.json": {"tool": "fake", "rule": "R9", "correction": "x"}})
        self.assertNotIn("rule:", stdout)

    def test_malformed_ledger_files_are_skipped(self):
        stdout = self.check({"a.json": "{not json", "b.json": ["list"], "c.json": {"tool": "fake", "rule": "R1"},
                             "d.json": {"tool": "fake", "rule": "R1", "correction": 5},
                             "e.json": {"tool": "fake", "rule": "R1", "correction": "Good one."}})
        self.assertEqual([l for l in stdout.splitlines() if "rule:" in l], ["  rule: Good one."])

    def test_long_correction_is_capped(self):
        stdout = self.check({"a.json": {"tool": "fake", "rule": "R1", "correction": "word " * 100}})
        line = next(l for l in stdout.splitlines() if l.startswith("  rule: "))
        self.assertEqual(len(line[len("  rule: "):]), 300)

    def test_at_most_five_then_count(self):
        stdout = self.check({f"{n}.json": {"tool": "fake", "rule": "R1", "correction": f"Fix {n}."} for n in range(7)})
        got = [l for l in stdout.splitlines() if "rule:" in l]
        self.assertEqual(got, [f"  rule: Fix {n}." for n in range(5)] + ["  rule: and 2 more in .slop-dr/ledger/"])

if __name__ == "__main__":
    unittest.main()


class SuppressionScanSpeedTest(unittest.TestCase):
    """The whole-file pre-check must not change which lines are found."""

    def test_precheck_finds_the_same_lines(self):
        import tempfile
        from pathlib import Path
        from slopdr import check
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d)
            (repo / "a.py").write_text("x = 1\ny = 2  # noqa\n\nz = 3  #   noqa: E501\n")
            (repo / "b.py").write_text("print('nothing here')\n" * 50)
            (repo / "c.py").write_bytes(b"\xff\xfe binary-ish # noqa\n")
            patterns = [{"name": "noqa", "regex": "#\\s*noqa", "globs": ["*.py"]},
                        {"name": "uni", "regex": "café", "globs": ["*.py"]}]
            found = check.scan_suppressions(repo, patterns, ["a.py", "b.py", "c.py"])
        self.assertEqual([(f["rule"], f["path"], f["line"]) for f in found],
                         [("noqa", "a.py", 2), ("noqa", "a.py", 4), ("noqa", "c.py", 1)])


class ExcludeTest(unittest.TestCase):
    def _repo(self, exclude, files=None):
        vs = [violation("R1", "src/a.py", 1), violation("R1", "data/b.py", 2), violation("R1", "gen/c_pb2.py", 3)]
        config = {"checks": [{"tool": "fake", "format": "generic", "command": "cat violations.json", "cwd": "."}],
                  "exclude": exclude}
        return make_repo({".slop-dr/config.json": json.dumps(config), "violations.json": json.dumps(vs),
                          **(files or {})})

    def test_excluded_files_drop_tool_violations(self):
        out = run(self._repo(["data/**", "*_pb2.py"]), "check")
        self.assertEqual(out.returncode, 1)
        self.assertIn("NEW VIOLATIONS fake R1: 1 now, baseline 0", out.stdout)
        self.assertIn("src/a.py", out.stdout)
        self.assertNotIn("data/b.py", out.stdout)
        self.assertNotIn("c_pb2.py", out.stdout)

    def test_suppression_scan_skips_excluded_files(self):
        repo = self._repo(["vendor/**"], {"src/x.py": "x  # MARK\n", "vendor/y.py": "y  # MARK\n"})
        supp = repo.parent / f"{repo.name}-supp.json"
        supp.write_text(json.dumps([{"name": "mark", "regex": "MARK", "globs": ["*.py"]}]))
        run(repo, "baseline", "--tool", "suppressions", suppressions=supp)
        data = json.loads(check.baseline_path(repo, "suppressions", "mark").read_text())
        self.assertEqual(data["paths"], {"src/x.py": 1})

    def test_everything_excluded_passes(self):
        out = run(self._repo(["**"]), "check")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("no new violations (0 known)", out.stdout)
