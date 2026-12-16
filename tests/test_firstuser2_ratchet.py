"""Second first-user pass: the ratchet, the runner and the tier as CI runs them; config keys; refusals; remove."""
import contextlib
import io
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

from slopdr import config, prove, remove
from slopdr.__main__ import main
from tests.helpers import commit_all, make_repo, needs_posix_shell
from tests.test_tier import base_repo, change, line
from tests.test_tier import run as run_tier
from tests.test_workflow_base_copy import CHECK, run_step

ROOT = Path(__file__).resolve().parent.parent
VERIFY = ROOT / "slopdr" / "verify.py"
TIER = ROOT / "slopdr" / "tier.py"
CHECKER = ("import json, pathlib\n"
           "print(json.dumps([{'rule': 'no-bad', 'path': str(p), 'line': 1, 'message': 'bad'}\n"
           "    for p in sorted(pathlib.Path('src').glob('*.txt')) if 'BAD' in p.read_text()]))\n")


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


def vendored(files: dict, cfg: dict) -> Path:
    """A committed repo with the ratchet, verify.py and tier.py vendored beside each other, on branch `main`."""
    repo = make_repo({".slop-dr/config.json": json.dumps({"version": 1, **cfg}),
                      ".slop-dr/bin/suppressions.json": "[]", **files})
    for script in (CHECK, VERIFY, TIER):
        shutil.copy(script, repo / ".slop-dr" / "bin" / script.name)
    (repo / ".slop-dr/bin/normalizers").mkdir()
    for normalizer in ROOT.glob("adapters/stacks/*/normalizers/*.py"):
        shutil.copy(normalizer, repo / ".slop-dr/bin/normalizers")
    commit_all(repo, "adopt")
    git(repo, "branch", "-M", "main")
    return repo


def cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


def ratchet(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(repo / ".slop-dr/bin/check.py"), "check", *args],
                          capture_output=True, text=True, check=False)


@needs_posix_shell
class RuleFileInCITest(unittest.TestCase):
    """The workflow restores the base's checkers and rules before the ratchet runs."""

    def test_weakened_checker_is_reported_and_enforced(self):
        repo = vendored({".slop-dr/checkers/no_bad.py": CHECKER, "src/a.txt": "fine\n"},
                        {"guardrail_changes": "enforce", "checks": [
                            {"tool": "nobad", "format": "generic", "cwd": ".",
                             "command": "python3 .slop-dr/checkers/no_bad.py"}]})
        git(repo, "checkout", "-q", "-b", "weaken")
        (repo / ".slop-dr/checkers/no_bad.py").write_text("print('[]')\n")
        commit_all(repo, "weaken")
        out = run_step(repo, "main")
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("GUARDRAIL CHANGED rule file changed: .slop-dr/checkers/no_bad.py", out.stdout)
        self.assertIn("slop-dr: failing: the base's config enforces guardrail changes", out.stdout)

    def test_deleted_rule_is_reported(self):
        repo = vendored({".slop-dr/rules/no-open.yml": "id: no-open\nseverity: error\n", "src/a.txt": "x\n"},
                        {"checks": []})
        git(repo, "checkout", "-q", "-b", "drop")
        (repo / ".slop-dr/rules/no-open.yml").unlink()
        commit_all(repo, "drop")
        out = run_step(repo, "main")
        self.assertIn("GUARDRAIL CHANGED rule file removed: .slop-dr/rules/no-open.yml", out.stdout)


CLIPPY = {"tool": "clippy", "format": "generic", "cwd": ".", "command": "cat v.json"}
CARGO = '[package]\nname = "x"\nversion = "0.1.0"\n\n[lints.clippy]\nunwrap_used = "warn"\n'


@needs_posix_shell
class ClippyConfigTest(unittest.TestCase):
    def repo(self, files=None):
        return vendored({"Cargo.toml": CARGO, "v.json": "[]", **(files or {})}, {"checks": [CLIPPY]})

    def test_lint_set_to_allow_is_reported(self):
        repo = self.repo()
        (repo / "Cargo.toml").write_text(CARGO.replace('"warn"', '"allow"'))
        out = ratchet(repo, "--base-ref", "main")
        self.assertIn("GUARDRAIL CHANGED tool config changed: Cargo.toml [lints]", out.stdout)

    def test_version_bump_is_quiet(self):
        repo = self.repo()
        (repo / "Cargo.toml").write_text(CARGO.replace("0.1.0", "0.2.0"))
        out = ratchet(repo, "--base-ref", "main")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertNotIn("GUARDRAIL", out.stdout)

    def test_rustflags_and_clippy_toml(self):
        repo = self.repo({"clippy.toml": "allow-unwrap-in-tests = true\n"})
        (repo / ".cargo").mkdir()
        (repo / ".cargo/config.toml").write_text('[build]\nrustflags = ["-A", "clippy::unwrap_used"]\n')
        (repo / "clippy.toml").write_text("allow-unwrap-in-tests = false\n")
        out = ratchet(repo, "--base-ref", "main")
        self.assertIn("GUARDRAIL CHANGED tool config added: .cargo/config.toml", out.stdout)
        self.assertIn("GUARDRAIL CHANGED tool config changed: clippy.toml", out.stdout)

    def test_dropped_ledger_rule_is_named(self):
        ledger = json.dumps({"tool": "clippy", "rule": "clippy::unwrap_used", "correction": "No unwrap."})
        repo = self.repo({".slop-dr/ledger/2026-01-01-unwrap.json": ledger})
        (repo / "Cargo.toml").write_text(CARGO.replace('unwrap_used = "warn"\n', 'todo = "warn"\n'))
        out = ratchet(repo, "--base-ref", "main")
        self.assertIn("tool config changed: Cargo.toml [lints] (no longer names clippy::unwrap_used)", out.stdout)


@needs_posix_shell
class GuardrailMessagesTest(unittest.TestCase):
    def test_sgconfig_comment_is_not_a_change(self):
        repo = vendored({"sgconfig.yml": "ruleDirs:\n  - .slop-dr/rules\n", "v.json": "[]"},
                        {"checks": [{"tool": "ast-grep", "format": "ast_grep", "cwd": ".", "command": "cat v.json"}]})
        (repo / "sgconfig.yml").write_text("# project config\nruleDirs:\n\n  - .slop-dr/rules\n")
        out = ratchet(repo, "--base-ref", "main")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertNotIn("GUARDRAIL", out.stdout)
        (repo / "sgconfig.yml").write_text("ruleDirs:\n  - rules\n")
        self.assertIn("GUARDRAIL CHANGED tool config changed: sgconfig.yml", ratchet(repo, "--base-ref", "main").stdout)

    def test_rule_switched_off_names_its_baseline(self):
        base = {"tool": "clippy", "rule": "clippy::unwrap_used", "total": 1, "paths": {"src/a.rs": 1}}
        v = json.dumps([{"rule": "clippy::unwrap_used", "path": "src/a.rs", "line": 1, "message": "m"}])
        repo = self.vendored_with(base, v)
        (repo / "Cargo.toml").write_text(CARGO.replace('"warn"', '"allow"'))
        (repo / "v.json").write_text("[]")  # the tool stops reporting it; src/a.rs is unchanged
        out = ratchet(repo, "--base-ref", "main")
        self.assertIn("slop-dr: note: clippy clippy::unwrap_used finds 0 where its baseline has 1, in files this "
                      "change leaves alone", out.stdout)

    def vendored_with(self, base, v):
        return vendored({"Cargo.toml": CARGO, "v.json": v, "src/a.rs": "fn main() {}\n",
                         ".slop-dr/baseline/clippy--clippy__unwrap_used.json": json.dumps(base)}, {"checks": [CLIPPY]})

    def test_adoption_prints_one_bin_line(self):
        repo = make_repo({".slop-dr/config.json": json.dumps({"version": 1, "checks": []})})
        git(repo, "branch", "-M", "main")
        (repo / ".slop-dr/bin/normalizers").mkdir(parents=True)
        for script in (CHECK, VERIFY, TIER):
            shutil.copy(script, repo / ".slop-dr/bin" / script.name)
        (repo / ".slop-dr/bin/suppressions.json").write_text("[]")
        out = ratchet(repo, "--base-ref", "main")
        self.assertEqual([ln for ln in out.stdout.splitlines() if ln.startswith("GUARDRAIL")],
                         ["GUARDRAIL CHANGED bin file added: .slop-dr/bin/ (3 files; the base had none)"])


class ConfigKeysTest(unittest.TestCase):
    """slopdr, check.py, verify.py and tier.py refuse the same misspelt keys."""

    CASES = (
        ({"checks": [{**CLIPPY, "pahts": ["src/**"]}]}, 'check 0 (clippy): unknown key "pahts" (did you mean "paths"?)'),
        ({"checks": [{"tool": "x", "format": "generic", "cwd": ".", "comand": "true"}]},
         'check 0 needs string tool, format, command and cwd (unknown key "comand" (did you mean "command"?))'),
        ({"guardrail_change": "enforce"}, 'unknown key "guardrail_change" (did you mean "guardrail_changes"?)'),
        ({"components": [{"name": "c", "stack": "python", "paths": ["**"], "verify": {"treshold": 0.5}}]},
         "component 'c': \"verify\" has unknown key \"treshold\" (did you mean \"threshold\"?)"),
        ({"components": [{"name": "c", "stack": "python", "paths": ["**"], "commands": {"verfy": "true"}}]},
         "component 'c': \"commands\" has unknown key \"verfy\" (did you mean \"verify\"?)"),
        ({"components": [{"name": "c", "stack": "python", "paths": ["**"], "comands": {"verify": "true"}}]},
         "component 'c': unknown key \"comands\" (did you mean \"commands\"?)"),
        ({"components": [{"name": "c", "stack": "python", "paths": ["**"], "kind": "webapp"}]},
         "component 'c': \"kind\" must be one of"),
    )

    def test_every_reader_refuses(self):
        for cfg, message in self.CASES:
            with self.subTest(cfg=cfg):
                repo = vendored({"v.json": "[]"}, {"checks": []})
                git(repo, "checkout", "-q", "-b", "typo")
                (repo / ".slop-dr/config.json").write_text(json.dumps({"version": 1, **cfg}))
                commit_all(repo, "typo")
                with self.assertRaises(config.ConfigError) as e:
                    config.load_config(repo)
                self.assertIn(message, str(e.exception))
                for argv in (["check.py", "check", "--base-ref", "main"], ["verify.py", "ci"],
                             ["tier.py", "--base-ref", "main"]):
                    out = subprocess.run([sys.executable, str(repo / ".slop-dr/bin" / argv[0]), *argv[1:]],
                                         capture_output=True, text=True, check=False)
                    self.assertEqual(out.returncode, 2, (argv, out.stdout, out.stderr))
                    self.assertIn(message, out.stderr, argv)

    def test_every_documented_key_loads(self):
        comp = {"name": "c", "stack": "python", "paths": ["**"], "kind": "cli", "sensitive": False,
                "trust_level": 0, "tools": {}, "declared": {}, "proposed_kinds": ["cli"],
                "commands": {k: "true" for k in ("doctor", "verify", "drift", "migrate", "cli", "index", "run",
                                                 "replay")},
                "verify": {"threshold": 1.0, "live_threshold": 0.9, "live_runs": 3, "local_cases_dir": None,
                           "invariants": [], "required_tags": [], "not_met_outcomes": ["not_met"],
                           "coverage_exclude": [], "e2e": False, "snapshots": [], "contract": "a.yaml",
                           "cases_dir": "cases", "compat_dir": "compat", "contract_tests": ["t"],
                           "property_tests": ["p"]}}
        cfg = {"version": 1, "components": [comp], "checks": [{**CLIPPY, "paths": ["src/**"]}], "revert_window": 200,
               "reviewed": True, "guardrail_changes": "observe", "exclude": [], "tier": {"mode": "observe"},
               "garden": {"instruction_line_budget": 200}, "exclude_reasons": {}, "folded": {}, "notes": {}}
        repo = make_repo({".slop-dr/config.json": json.dumps(cfg)})
        config.load_config(repo)


@needs_posix_shell
class VerifyMissingToolTest(unittest.TestCase):
    def test_names_the_program(self):
        repo = make_repo({".slop-dr/config.json": json.dumps({"version": 1, "components": [
            {"name": "c", "stack": "python", "paths": ["**"], "commands": {"verify": "no-such-tool-xyz --run"}}]})})
        out = subprocess.run([sys.executable, str(VERIFY), "ci", "--repo", str(repo)],
                             capture_output=True, text=True, check=False)
        self.assertIn("'no-such-tool-xyz' was not found on PATH (command exited 127)", out.stdout)
        self.assertIn("output withheld", out.stdout)  # still sensitive by default


class TierGuardrailTest(unittest.TestCase):
    def test_tool_config_change_blocks_tier_zero(self):
        checks = [{"tool": "eslint", "format": "eslint", "cwd": ".", "command": "npx eslint -f json ."}]
        repo = base_repo({"eslint.config.js": "export default [{rules: {'no-restricted-imports': 'error'}}];\n",
                          "README": "x\n"}, checks=checks)
        change(repo, {"eslint.config.js": "export default [];\n"})
        out = run_tier(repo)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("guardrail change (eslint.config.js)", line(out.stdout, "would be 0:"))

    def test_unrelated_file_is_no_guardrail_change(self):
        checks = [{"tool": "eslint", "format": "eslint", "cwd": ".", "command": "npx eslint -f json ."}]
        repo = base_repo({"eslint.config.js": "export default [];\n", "README": "x\n"}, checks=checks)
        change(repo, {"README": "y\n"})
        self.assertNotIn("guardrail change", line(run_tier(repo).stdout, "would be 0:"))


class RefusalsTest(unittest.TestCase):
    def test_dry_run_outside_git_writes_nothing(self):
        repo = make_repo({"a.py": "x = 1\n"}, git=False)
        code, out, err = cli("audit", "--dry-run", "--repo", str(repo))
        self.assertEqual(code, 0, err)
        self.assertIn("# Slop Doctor audit", out)
        self.assertEqual([p.name for p in repo.iterdir()], ["a.py"])

    def test_dry_run_in_a_subfolder_is_still_refused(self):
        repo = make_repo({"pkg/a.py": "x = 1\n"})
        code, _, err = cli("audit", "--dry-run", "--repo", str(repo / "pkg"))
        self.assertEqual(code, 2)
        self.assertIn("not the top of its git repository", err)

    def test_prove_and_harvest_refuse_like_the_rest(self):
        repo = make_repo({".slop-dr/config.json": json.dumps({"version": 1}), "pkg/a.py": "x = 1\n"})
        for argv in (["prove", "plan"], ["prove", "status"], ["prove", "summary"], ["harvest"]):
            code, _, err = cli(*argv, "--repo", str(repo / "pkg"))
            self.assertEqual(code, 2, argv)
            self.assertIn("not the top of its git repository", err, argv)
        bare = make_repo({"a.py": "x = 1\n"}, git=False)
        code, _, err = cli("harvest", "--repo", str(bare))
        self.assertEqual(code, 2)
        self.assertIn("is not in a git work tree", err)


class RemoveTest(unittest.TestCase):
    def run_remove(self, repo, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            remove.cli(["--repo", str(repo), *argv])
        return out.getvalue()

    def test_ast_grep_rule_goes_with_slopdr_and_sgconfig_is_named(self):
        repo = make_repo({
            ".slop-dr/config.json": json.dumps({"version": 1, "checks": [
                {"tool": "ast-grep", "format": "ast_grep", "cwd": ".", "command": "ast-grep scan --json"}]}),
            ".slop-dr/rules/no-open.yml": "id: no-open\nseverity: error\n",
            ".slop-dr/ledger/a.json": json.dumps({"tool": "ast-grep", "rule": "no-open", "correction": "No open."}),
            "sgconfig.yml": "ruleDirs:\n  - .slop-dr/rules\n"})
        out = self.run_remove(repo)
        self.assertIn('would delete with .slop-dr/: ast-grep rule no-open ("No open."); it lives there', out)
        self.assertNotIn("keeps working", out)
        self.assertIn("left in place: sgconfig.yml:2 names .slop-dr/; edit it by hand", out)

    def test_rule_the_team_ci_skips_is_said(self):
        repo = make_repo({
            ".slop-dr/config.json": json.dumps({"version": 1}),
            ".slop-dr/ledger/a.json": json.dumps({"tool": "ruff", "rule": "TID251", "correction": "Use db."}),
            ".github/workflows/ci.yml": "jobs:\n  l:\n    steps:\n      - run: ruff check --extend-ignore TID251 .\n",
            "pyproject.toml": '[tool.ruff]\nextend-exclude = [".slop-dr"]\n'})
        out = self.run_remove(repo)
        self.assertIn('left in place: ruff rule TID251 ("Use db."), in your own config, but '
                      ".github/workflows/ci.yml:4 skips it", out)
        self.assertIn("left in place: pyproject.toml:2 names .slop-dr/", out)


class ProveTestFilesTest(unittest.TestCase):
    def test_changed_test_file_is_not_unmapped(self):
        from tests.test_firstuser_ratchet import kind_repo
        repo = kind_repo("ui")
        (repo / "src/tests").mkdir(parents=True, exist_ok=True)
        (repo / "src/tests/test_page.py").write_text("def test_x():\n    pass\n")
        plan = prove.plan(repo, "HEAD")
        comp = plan["components"][0]
        self.assertNotIn("src/tests/test_page.py", comp["unmapped"])
        self.assertIn("src/tests/test_page.py", comp["uncounted"])


if __name__ == "__main__":
    unittest.main()


class EnforceSwitchedOffTest(unittest.TestCase):
    """A change cannot turn enforcement off unseen."""

    def test_switching_to_observe_is_reported_and_fails(self):
        repo = vendored({"src/a.txt": "ok\n"}, {"guardrail_changes": "enforce"})
        git(repo, "checkout", "-q", "-b", "change")
        (repo / ".slop-dr/config.json").write_text(json.dumps({"version": 1, "guardrail_changes": "observe"}))
        commit_all(repo, "observe")
        out = ratchet(repo, "--repo", str(repo), "--base-ref", "main")
        self.assertIn("GUARDRAIL CHANGED guardrail_changes switched from enforce to observe", out.stdout)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)


class VerifyMessagePathTest(unittest.TestCase):
    """CI logs name the config by its path in the repository, never the runner's absolute path."""

    def test_config_error_names_the_relative_path(self):
        repo = vendored({}, {"comands": {}})
        out = subprocess.run([sys.executable, str(repo / ".slop-dr/bin/verify.py"), "ci", "--repo", str(repo)],
                             capture_output=True, text=True, check=False)
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertIn(".slop-dr/config.json: ", out.stderr)
        self.assertNotIn(str(repo), out.stderr)
