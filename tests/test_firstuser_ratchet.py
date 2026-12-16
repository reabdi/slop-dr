"""First-user fixes to the ratchet, the verifier's evidence and prove's summary."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

from slopdr import audit, prove
from slopdr.adapters import load_component_adapters
from tests.helpers import commit_all, fixture, make_repo, needs_posix_shell
from tests.test_api_templates import DriverTest
from tests.test_check import SCRIPT, violation
from tests.test_guardrail_changes import (
    check_head,
    entry,
    guard_lines,
    guard_repo,
    supp,
)

NORMALIZER = "import json\n\ndef normalize(stdout):\n    return json.loads(stdout)\n"


def run_check(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args, "--repo", str(repo),
         "--normalizers-dir", str(repo / ".slop-dr/bin/normalizers"), "--suppressions-file", str(supp(repo))],
        capture_output=True, text=True, check=False)


@needs_posix_shell
class BytecodeTest(unittest.TestCase):
    def test_loading_a_normalizer_writes_no_bytecode(self):
        repo = guard_repo(checks=[entry(format="fake")], files={".slop-dr/bin/normalizers/fake.py": NORMALIZER})
        out = run_check(repo, "check")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual(list(repo.rglob("__pycache__")), [])

    def test_committed_bytecode_is_not_a_bin_file(self):
        repo = guard_repo(files={".slop-dr/bin/normalizers/__pycache__/fake.cpython-314.pyc": "old"})
        out = check_head(repo)
        self.assertEqual(guard_lines(out), [], out.stdout)
        # Rewritten or deleted later: still not a guardrail change.
        (repo / ".slop-dr/bin/normalizers/__pycache__/fake.cpython-314.pyc").unlink()
        self.assertEqual(guard_lines(check_head(repo)), [])

    def test_audit_ignores_bytecode_under_slop_dr(self):
        self.assertIn("__pycache__/", audit.IGNORED)


@needs_posix_shell
class NestedSlopDrTest(unittest.TestCase):
    def test_nested_slop_dr_folder_is_never_counted(self):
        nested = "src/pkg/.slop-dr/bin/check.py"
        repo = guard_repo(patterns=[{"name": "noqa", "regex": "noqa", "globs": ["*.py"]}],
                          files={"violations.json": json.dumps([violation("E501", nested, 3)]),
                                 nested: "x = 1  # no" "qa\n"})
        out = check_head(repo)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("no new violations (0 known)", out.stdout)


def baseline(repo: Path, text: str) -> None:
    path = repo / ".slop-dr/baseline/suppressions--noqa.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@needs_posix_shell
class BaselineFileTest(unittest.TestCase):
    def test_bad_json_names_the_file(self):
        repo = guard_repo()
        baseline(repo, '{"paths": ')
        out = check_head(repo)
        self.assertEqual(out.returncode, 2)
        self.assertIn("baseline .slop-dr/baseline/suppressions--noqa.json is not valid JSON", out.stderr)

    def test_negative_count_is_rejected(self):
        repo = guard_repo()
        baseline(repo, json.dumps({"tool": "suppressions", "rule": "noqa", "total": -3, "paths": {"a.py": -3}}))
        out = check_head(repo)
        self.assertEqual(out.returncode, 2)
        self.assertIn("counts must be whole numbers of 0 or more", out.stderr)

    def test_paths_that_do_not_sum_to_total_are_rejected(self):
        repo = guard_repo()
        baseline(repo, json.dumps({"tool": "suppressions", "rule": "noqa", "total": 5, "paths": {"a.py": 1}}))
        out = check_head(repo)
        self.assertEqual(out.returncode, 2)
        self.assertIn("total 5 is not the sum of its paths (1)", out.stderr)

    def test_inconsistent_baseline_at_the_base_does_not_block_the_repair(self):
        repo = guard_repo()
        baseline(repo, json.dumps({"tool": "suppressions", "rule": "noqa", "total": 5, "paths": {"a.py": 1}}))
        commit_all(repo, "hand edit")
        baseline(repo, json.dumps({"tool": "suppressions", "rule": "noqa", "total": 1, "paths": {"a.py": 1}}))
        out = check_head(repo)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)


@needs_posix_shell
class MissingToolTest(unittest.TestCase):
    def test_missing_program_is_named(self):
        repo = guard_repo(checks=[entry(tool="lint", command="nosuch-linter-zz --json .")])
        out = check_head(repo)
        self.assertEqual(out.returncode, 2)
        self.assertIn("slop-dr: tool failure: lint: 'nosuch-linter-zz' was not found on PATH "
                      "(command 'nosuch-linter-zz --json .' exited 127)", out.stderr)
        self.assertNotIn("output withheld", out.stderr)

    def test_other_exit_127_keeps_output_withheld(self):
        repo = guard_repo(checks=[entry(tool="lint", command="echo secret >&2; exit 127")])
        out = check_head(repo)
        self.assertEqual(out.returncode, 2)
        self.assertIn("output withheld", out.stderr)
        self.assertNotIn("secret", out.stderr.replace("echo secret", ""))


@needs_posix_shell
class SmallMessagesTest(unittest.TestCase):
    def test_message_is_set_off_from_the_line_numbers(self):
        repo = guard_repo(components=[{"name": "a", "paths": ["**"], "sensitive": False}],
                          files={"violations.json": json.dumps([violation("R1", "a.rs", 12)])})
        out = check_head(repo)
        self.assertIn("  a.rs: 1 (baseline 0), lines 12: R1 at a.rs:12\n", out.stdout)

    def test_config_slopdr_rejects_is_exit_2(self):
        for bad in ({"components": {}}, {"components": [{"paths": ["**"]}]}, {"exclude": "dist/**"}):
            with self.subTest(bad=bad):
                repo = guard_repo(**bad)
                out = check_head(repo)
                self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
                self.assertIn("slop-dr: error: config.json: ", out.stderr)

    def test_tighten_always_says_what_it_did(self):
        repo = guard_repo(files={"violations.json": json.dumps([violation("R1", "a.py", 1)])})
        out = run_check(repo, "tighten")
        self.assertEqual(out.stdout, "slop-dr: nothing to tighten (no baseline is above its current count)\n")
        self.assertEqual(run_check(repo, "baseline", "--tool", "fake").returncode, 0)
        (repo / "violations.json").write_text("[]")
        out = run_check(repo, "tighten")
        self.assertEqual(out.stdout, "removed .slop-dr/baseline/fake--R1.json (1 -> 0)\nslop-dr: 1 baseline lowered\n")


PYPROJECT = '[project]\nname = "x"\nversion = "1"\n\n[tool.ruff.lint]\nselect = ["E", "TID251"]\n'


def tool_repo(fmt: str, cwd: str = ".", files: dict | None = None) -> Path:
    """A committed repo whose one check has format `fmt` (read by a stand-in normalizer) and finds nothing."""
    return guard_repo(checks=[entry(tool=fmt, format=fmt, cwd=cwd, command="echo '[]'")],
                      files={f".slop-dr/bin/normalizers/{fmt}.py": NORMALIZER, **(files or {})})


def tool_lines(repo: Path) -> list[str]:
    out = run_check(repo, "check", "--base-ref", "HEAD")
    return [l for l in out.stdout.splitlines() if l.startswith("GUARDRAIL CHANGED")]


@needs_posix_shell
class ToolConfigGuardTest(unittest.TestCase):
    def test_rule_dropped_from_ruff_select_is_reported(self):
        repo = tool_repo("ruff", files={"pyproject.toml": PYPROJECT})
        (repo / "pyproject.toml").write_text(PYPROJECT.replace(', "TID251"', ""))
        self.assertEqual(tool_lines(repo), ["GUARDRAIL CHANGED tool config changed: pyproject.toml [tool.ruff]"])

    def test_unrelated_pyproject_edit_is_not_reported(self):
        repo = tool_repo("ruff", files={"pyproject.toml": PYPROJECT})
        (repo / "pyproject.toml").write_text(PYPROJECT.replace('version = "1"', 'version = "2"') + "\n# note\n")
        self.assertEqual(tool_lines(repo), [])

    def test_new_ruff_toml_that_overrides_pyproject_is_reported(self):
        repo = tool_repo("ruff", cwd="api", files={"pyproject.toml": PYPROJECT, "api/x.py": ""})
        (repo / "api/ruff.toml").write_text("[lint]\nselect = []\n")
        self.assertEqual(tool_lines(repo), ["GUARDRAIL CHANGED tool config added: api/ruff.toml"])

    def test_eslint_config_above_the_cwd_is_guarded(self):
        config = "export default [{rules: {'no-restricted-imports': ['error', 'lodash']}}];\n"
        repo = tool_repo("eslint", cwd="web", files={"eslint.config.js": config, "web/a.ts": ""})
        (repo / "eslint.config.js").write_text("export default [];\n")
        self.assertEqual(tool_lines(repo), ["GUARDRAIL CHANGED tool config changed: eslint.config.js"])

    def test_mypy_section_of_setup_cfg_and_removed_mypy_ini(self):
        repo = tool_repo("mypy", files={"setup.cfg": "[metadata]\nname = x\n\n[mypy-legacy.*]\nignore_errors = false\n",
                                        "mypy.ini": "[mypy]\nstrict = true\n"})
        (repo / "setup.cfg").write_text("[metadata]\nname = y\n\n[mypy-legacy.*]\nignore_errors = true\n")
        (repo / "mypy.ini").unlink()
        self.assertEqual(tool_lines(repo), ["GUARDRAIL CHANGED tool config changed: setup.cfg [mypy]",
                                            "GUARDRAIL CHANGED tool config removed: mypy.ini"])

    def test_linter_dropped_from_golangci_config_is_reported(self):
        config = "linters:\n  enable:\n    - depguard\n    - errcheck\n"
        repo = tool_repo("golangci", files={".golangci.yml": config, "go.mod": "module x\n"})
        (repo / ".golangci.yml").write_text(config.replace("    - depguard\n", ""))
        self.assertEqual(tool_lines(repo), ["GUARDRAIL CHANGED tool config changed: .golangci.yml"])

    def test_ast_grep_rule_dirs_are_rule_files(self):
        repo = tool_repo("ast_grep", files={"sgconfig.yml": "ruleDirs:\n  - lint-rules # ours\n",
                                            "lint-rules/no-unwrap.yml": "id: no-unwrap\nseverity: error\n"})
        (repo / "lint-rules/no-unwrap.yml").write_text("id: no-unwrap\nseverity: off\n")
        self.assertEqual(tool_lines(repo), ["GUARDRAIL CHANGED rule file changed: lint-rules/no-unwrap.yml"])

    def test_config_named_in_the_command_prints_once(self):
        repo = guard_repo(checks=[entry(tool="ruff", format="ruff", command="echo '[]' # --config ruff.toml")],
                          files={".slop-dr/bin/normalizers/ruff.py": NORMALIZER, "ruff.toml": "line-length = 100\n"})
        (repo / "ruff.toml").write_text("line-length = 200\n")
        self.assertEqual(tool_lines(repo), ["GUARDRAIL CHANGED rule file changed: ruff.toml"])


class CallTwiceTest(unittest.TestCase):
    # The API driver's harness, borrowed without inheriting (and so re-running) its tests.
    setUpClass = classmethod(DriverTest.setUpClass.__func__)
    tearDownClass = classmethod(DriverTest.tearDownClass.__func__)
    repo, call, exchange = DriverTest.repo, DriverTest.call, DriverTest.exchange

    def test_same_request_twice_keeps_both_exchanges(self):
        repo = self.repo(sensitive=False)
        first = self.call(repo, {"id": "get-pet", "method": "GET", "path": "/pets/7"})
        second = self.call(repo, {"id": "get-pet", "method": "GET", "path": "/missing"})
        self.assertIn("exchanges/get-pet.json", first.stdout)
        self.assertIn("exchanges/get-pet-2.json", second.stdout)
        self.assertEqual(self.exchange(repo, "get-pet")["status"], 200)
        self.assertEqual(self.exchange(repo, "get-pet-2")["status"], 404)


VERIFY = Path(__file__).resolve().parent.parent / "slopdr" / "verify.py"
CLI = "import sys\nprint('hello ' + sys.argv[2])\n"


def kind_repo(kind: str) -> Path:
    """A repo with one component of `kind`, committed, then a change to one of its files."""
    if kind == "agent-pipeline":
        repo = fixture("agent_repo")
        changed = "pipeline/tool.py"
    else:
        component = {"name": "c", "kind": kind, "stack": "generic", "paths": ["src/**"], "sensitive": False,
                     "commands": {"verify": "true"}}
        files = {"src/a.txt": "a\n"}
        if kind == "cli":
            component["commands"]["cli"] = f"{sys.executable} {{repo}}/src/cli.py"
            component["verify"] = {"cases_dir": "src/cases"}
            files |= {"src/cli.py": CLI,
                      "src/cases/greet.json": json.dumps({"args": ["greet", "x"], "stdout_text": "hello x\n"})}
        repo = make_repo({".slop-dr/config.json": json.dumps({"version": 1, "components": [component]}), **files})
        changed = "src/a.txt"
    with (repo / changed).open("a") as f:
        f.write("\n")
    return repo


@needs_posix_shell
class VerifyEvidenceReadByProveTest(unittest.TestCase):
    """What `verify.py ci --evidence` writes, `slopdr prove summary` reads, for every kind."""

    def test_every_kind(self):
        kinds = sorted(load_component_adapters())
        self.assertEqual(kinds, ["agent-pipeline", "api", "cli", "data-model", "ui"])
        for kind in kinds:
            with self.subTest(kind=kind):
                repo = kind_repo(kind)
                plan = prove.plan(repo, "HEAD")
                self.assertEqual([c["kind"] for c in plan["components"]], [kind])
                ran = subprocess.run([sys.executable, str(VERIFY), "ci", "--repo", str(repo),
                                      "--evidence", plan["evidence_dir"]], capture_output=True, text=True, check=False)
                self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
                text = prove.summary(repo)
                section = text.split("### Deterministic verification\n", 1)[1].split("\n### ", 1)[0]
                self.assertIn("- pass ", section)
                if kind == "cli":
                    self.assertIn("- pass c cases: 1/1 case passed", section)
                if kind == "agent-pipeline":
                    self.assertRegex(section, r"\d+/\d+ (structural )?cases passed")


class UncountedFilesTest(unittest.TestCase):
    def test_changed_files_outside_every_map_are_listed(self):
        repo = kind_repo("ui")
        config = json.loads((repo / ".slop-dr/config.json").read_text())
        config["components"][0]["stack"] = "typescript"  # whose source is *.ts and the like, not a tsconfig
        (repo / ".slop-dr/config.json").write_text(json.dumps(config))
        (repo / "src/tsconfig.json").write_text("{}\n")
        plan = prove.plan(repo, "HEAD")
        self.assertEqual(plan["components"][0]["unmapped"], [])
        text = prove.summary(repo)
        # The map gap list agrees with the plan's `unmapped`; the file is still listed, under its own heading.
        section = text.split("### Not covered by any map\n", 1)[1].split("\n### ", 1)[0]
        self.assertIn("None.", section)
        section = text.split("### Changed, outside map coverage", 1)[1].split("\n### ", 1)[0]
        self.assertIn("- c: src/tsconfig.json", section)


if __name__ == "__main__":
    unittest.main()
