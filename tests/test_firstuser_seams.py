"""Seams between one step's output and the next: files the tool puts in a repo stay out of the repo's own lint,
vendor drafts CI steps from what the repo does and says what it cannot, and the skills end on the repo's own checks."""
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from slopdr import vendor
from tests.helpers import make_repo, needs_posix_shell

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ".github/workflows/slop-dr.yml"
COPIED_HELPERS = ["adapters/components/data-model/templates/scratch_db.py", "adapters/components/api/templates/call.py",
                  "adapters/components/data-model/templates/stacks/scratch_settings.py"]
SABOTAGE_SCAFFOLDS = ["cli", "data-model", "api", "agent-pipeline"]
# built from parts, so this file holds no suppression comment of its own for the ratchet to count
NOQA, TY_IGNORE = "# no" + "qa", "# ty: " + "ignore"


def text(rel: str) -> str:
    return (ROOT / rel).read_text()


NPX = {"tool": "tsc", "format": "tsc", "command": "npx tsc --noEmit --pretty false", "cwd": "."}


def config(checks=(), stack="python"):
    return json.dumps({"version": 1, "components": [{"name": "app", "stack": stack, "paths": ["**"]}],
                       "checks": list(checks)})


def ruff() -> str | None:
    return shutil.which("ruff")


class OwnFilesStayOutOfTheRepoLint(unittest.TestCase):
    MARKS = ("# ruff: noqa\n", "# flake8: noqa\n", "# pylint: skip-file\n", "# fmt: off\n")

    def vendored(self, files=None):
        repo = make_repo({".slop-dr/config.json": config(), **(files or {})})
        vendor.vendor(repo)
        return repo

    def test_every_vendored_python_file_carries_the_marker_after_its_shebang(self):
        repo = self.vendored()
        scripts = sorted((repo / ".slop-dr/bin").rglob("*.py"))
        self.assertTrue(scripts)
        for path in scripts:
            data = path.read_text()
            for mark in self.MARKS:
                self.assertIn(mark, data, path)
            source = (ROOT / "slopdr" / path.name)
            if source.exists() and source.read_text().startswith("#!"):
                self.assertTrue(data.startswith("#!/usr/bin/env python3\n# Copied in by Slop Doctor"), path)
        # the plugin's own source is linted as usual: only the copies are marked
        self.assertNotIn("# ruff: noqa", text("slopdr/check.py"))

    def test_marked_copies_still_run(self):
        repo = self.vendored()
        out = subprocess.run([sys.executable, ".slop-dr/bin/check.py", "check"], cwd=repo, check=False,
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)

    def test_copied_helper_templates_carry_the_marker(self):
        for rel in COPIED_HELPERS:
            for mark in self.MARKS:
                self.assertIn(mark, text(rel), rel)

    def test_marker_is_not_a_counted_suppression(self):
        noqa = next(p for p in json.loads((ROOT / ".slop-dr/bin/suppressions.json").read_text())
                    if p["name"] == "noqa")
        self.assertFalse(any(re.search(noqa["regex"], m) for m in self.MARKS))

    @unittest.skipUnless(ruff(), "ruff not installed")
    def test_a_strict_team_ruff_config_passes_on_the_vendored_and_copied_files(self):
        pyproject = ('[tool.ruff]\nline-length = 79\n[tool.ruff.lint]\n'
                     'select = ["E", "F", "W", "I", "B", "UP", "SIM", "S", "PT", "RUF", "N", "D"]\n')
        repo = self.vendored({"pyproject.toml": pyproject, "app.py": '"""App."""\n\nx = 1\n'})
        skill = repo / ".claude/skills/verify-data"
        skill.mkdir(parents=True)
        for rel in COPIED_HELPERS:
            shutil.copy(ROOT / rel, skill)
        for args in (["check", "."], ["format", "--check", "."]):
            out = subprocess.run([ruff(), *args], check=False, cwd=repo, capture_output=True, text=True)
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)


class DraftedSteps(unittest.TestCase):
    def drafted(self, files, checks=(), local=None):
        repo = make_repo({".slop-dr/config.json": config(checks), **files})
        with mock.patch.object(vendor, "_local_version", (local or {}).get):
            vendor.vendor(repo)
        body = (repo / WORKFLOW).read_text()
        return repo, body[body.index(vendor.START):body.index(vendor.END)]

    CI = ("name: ci\non: [push]\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n"
          "      - uses: actions/setup-node@v4\n        with:\n          node-version: 22\n          cache: npm\n"
          "      - run: npm ci\n      - run: npm run build\n      - run: npm test\n")

    def test_node_version_and_build_follow_the_repos_ci(self):
        _, part = self.drafted({"package-lock.json": "{}", ".github/workflows/ci.yml": self.CI}, [NPX])
        self.assertIn("node-version: 22", part)
        self.assertNotIn("lts/*", part)
        self.assertIn("- run: npm run build", part)
        self.assertNotIn("npm test", part)

    def test_node_version_file_when_ci_names_none(self):
        _, part = self.drafted({"package-lock.json": "{}", ".nvmrc": "20\n"}, [NPX])
        self.assertIn("node-version-file: .nvmrc", part)

    def test_python_tool_pinned_from_the_repo_else_this_machine_else_todo(self):
        ruff_check = {"tool": "ruff", "format": "ruff", "command": "ruff check --output-format json .", "cwd": "."}
        ci = "jobs:\n  l:\n    steps:\n      - run: pip install ruff==0.8.4 && ruff check .\n"
        _, part = self.drafted({".github/workflows/ci.yml": ci}, [ruff_check], {"ruff": "0.17.5"})
        self.assertIn("- run: pip install ruff==0.8.4", part)
        _, part = self.drafted({}, [ruff_check], {"ruff": "0.17.5"})
        self.assertIn("- run: pip install ruff==0.17.5", part)
        repo, part = self.drafted({}, [ruff_check])
        self.assertIn("# slop-dr: TODO install ruff", part)
        self.assertTrue(any("fill in, then delete" in n and "install ruff" in n for n in vendor.notes(repo)))

    def test_ast_grep_is_drafted_or_left_as_a_todo(self):
        sg = {"tool": "ast-grep", "format": "ast_grep", "command": "ast-grep scan --json", "cwd": "."}
        _, part = self.drafted({}, [sg], {"ast-grep": "0.51.3"})
        self.assertIn("- run: pip install ast-grep-cli==0.51.3", part)
        _, part = self.drafted({}, [sg])
        self.assertIn("# slop-dr: TODO install ast-grep", part)

    def test_a_bare_node_tool_command_is_a_todo_not_a_guess(self):
        bare = {"tool": "eslint", "format": "eslint", "command": "eslint . --format json", "cwd": "."}
        npx = {"tool": "tsc", "format": "tsc", "command": "npx tsc --noEmit --pretty false", "cwd": "."}
        _, part = self.drafted({"package-lock.json": "{}"}, [bare, npx])
        self.assertIn("TODO install what `eslint . --format json` needs, or run it through npx", part)
        self.assertNotIn("npx tsc", part)
        _, part = self.drafted({}, [npx])
        self.assertIn("TODO install Node and this repo's packages", part)

    def test_go_setup_and_golangci_lint_v2(self):
        lint = {"tool": "golangci-lint", "format": "golangci", "cwd": ".",
                "command": "golangci-lint run --path-mode=abs --output.json.path=stdout ./..."}
        ci = ("jobs:\n  t:\n    steps:\n      - uses: actions/setup-go@v5\n        with:\n"
              "          go-version: '1.24'\n      - uses: golangci/golangci-lint-action@v8\n"
              "        with:\n          version: v2.16.0\n")
        _, part = self.drafted({"go.mod": "module x\n", ".github/workflows/ci.yml": ci}, [lint])
        self.assertIn("- uses: actions/setup-go@v5", part)
        self.assertIn("go-version: '1.24'", part)
        # the prebuilt binary through the action the repo already uses, never a build from source
        self.assertIn("- uses: golangci/golangci-lint-action@v8", part)
        self.assertIn("version: v2.16.0", part)
        self.assertIn("install-only: true", part)
        self.assertNotIn("go install", part)
        _, part = self.drafted({"go.mod": "module x\n"}, [lint], {"golangci-lint": "1.64.8"})
        self.assertIn("go-version-file: go.mod", part)
        self.assertIn("# slop-dr: TODO install golangci-lint v<version>", part)  # v1 cannot read current Go
        nested = dict(lint, command="GOWORK=off golangci-lint run ./...", cwd="tools/x")
        _, part = self.drafted({"tools/x/go.mod": "module y\n"}, [nested], {"golangci-lint": "2.16.0"})
        self.assertIn("# slop-dr: TODO set up Go", part)
        self.assertIn("# slop-dr: TODO install golangci-lint v2.16.0", part)
        self.assertIn("install-only: true", part)
        script = "curl -sSfL https://golangci-lint.run/install.sh | sh -s -- -b $(go env GOPATH)/bin v2.16.0"
        _, part = self.drafted({"go.mod": "module x\n", ".github/workflows/ci.yml":
                                f"jobs:\n  t:\n    steps:\n      - run: {script}\n"}, [lint])
        self.assertIn(f"- run: {script}", part)

    def test_checker_scripts_and_cargo_need_no_step(self):
        clippy = {"tool": "clippy", "format": "generic", "command": "python3 .slop-dr/checkers/clippy.py",
                  "cwd": ".", "paths": ["src/**"]}
        repo, part = self.drafted({}, [clippy])
        self.assertNotIn("TODO", part)
        self.assertEqual([n for n in vendor.notes(repo) if "TODO" in n or "fill in" in n], [])


class UpgradeNamesUnbaselinedPatterns(unittest.TestCase):
    def test_a_pattern_with_comments_and_no_baseline_gets_a_note_until_it_is_baselined(self):
        repo = make_repo({".slop-dr/config.json": config(), "src/io.py": "def f(x):  " + TY_IGNORE + "[x]\n    return x\n"})
        vendor.vendor(repo)
        notes = vendor.notes(repo)
        self.assertIn("1 `ty-ignore` suppression comment and no baseline for them, so the ratchet fails on them; "
                      "record them before merging: python3 .slop-dr/bin/check.py baseline --tool suppressions "
                      "--rule ty-ignore", notes)
        subprocess.run([sys.executable, ".slop-dr/bin/check.py", "baseline", "--tool", "suppressions", "--rule",
                        "ty-ignore"], cwd=repo, check=True, capture_output=True)
        self.assertFalse([n for n in vendor.notes(repo) if "ty-ignore" in n])

    def test_an_upgrade_baselines_the_patterns_it_adds(self):
        repo = make_repo({".slop-dr/config.json": config(), "src/io.py": "def f(x):  " + TY_IGNORE + "[x]\n    return x\n",
                          "src/b.py": "y = 1  " + NOQA + "\n"})
        vendor.vendor(repo)
        old = repo / ".slop-dr/bin/suppressions.json"
        # an older version without the ty-ignore pattern
        old.write_text(json.dumps([p for p in json.loads(old.read_text()) if p["name"] != "ty-ignore"]))
        out = subprocess.run([sys.executable, str(ROOT / "bin/slopdr"), "vendor", "--repo", str(repo)],
                             check=False, capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("baselined new suppression pattern ty-ignore: 1 existing", out.stdout)
        data = json.loads((repo / ".slop-dr/baseline/suppressions--ty-ignore.json").read_text())
        self.assertEqual((data["total"], data["paths"]), (1, {"src/io.py": 1}))
        # only the new pattern: an old one with no baseline is left for the person (the note names it)
        self.assertFalse((repo / ".slop-dr/baseline/suppressions--noqa.json").exists())
        self.assertIn("note: 1 `noqa` suppression comment and no baseline", out.stderr)

    def test_first_adoption_baselines_nothing_by_itself(self):
        repo = make_repo({".slop-dr/config.json": config(), "a.py": "x = 1  " + NOQA + "\n"})
        vendor.vendor(repo)
        self.assertFalse((repo / ".slop-dr/baseline").exists())

    def test_observed_patterns_and_excluded_paths_get_no_note(self):
        cfg = json.loads(config())
        cfg["exclude"] = ["vendored/**"]
        repo = make_repo({".slop-dr/config.json": json.dumps(cfg), "vendored/a.py": "x = 1  " + NOQA + "\n",
                          "tests/test_a.py": "import pytest\n@pytest.mark.skip\ndef test_a():\n    pass\n"})
        vendor.vendor(repo)
        self.assertEqual([n for n in vendor.notes(repo) if "suppression" in n], [])

    def test_cli_prints_the_note(self):
        repo = make_repo({".slop-dr/config.json": config(), "a.py": "x = 1  " + NOQA + "\n"})
        out = subprocess.run([sys.executable, str(ROOT / "bin/slopdr"), "vendor", "--repo", str(repo)],
                             check=False, capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("note: 1 `noqa` suppression comment and no baseline", out.stderr)

    def test_upgrading_doc_and_garden_say_so(self):
        self.assertIn("baseline --tool suppressions", text("skills/garden/SKILL.md"))
        self.assertIn("A new version can count suppression comments the old one did not", text("docs/getting-started.md"))


class SkillsEndOnTheRepoOwnChecks(unittest.TestCase):
    def test_encode_and_verify_init_run_the_repos_own_ci_commands_and_the_ratchet(self):
        for rel, heading in (("skills/encode/SKILL.md", "## 10. Leave the repo's own checks green"),
                             ("skills/verify-init/SKILL.md", "## 8. Leave the repo's own checks green")):
            body = text(rel).split(heading, 1)[1]
            for phrase in ("python3 .slop-dr/bin/check.py check", "pre-commit run --all-files",
                           '{ ignores: [".slop-dr/", ".claude/skills/verify-*/"] }', ".prettierignore",
                           "Do not finish until every command is green"):
                self.assertIn(phrase, body, (rel, phrase))

    def test_audit_vendor_step_and_garden_check_the_repos_own_lint(self):
        for rel in ("skills/audit/SKILL.md", "skills/garden/SKILL.md"):
            self.assertIn("the repo's own lint, format, and test commands as its CI runs them",
                          " ".join(text(rel).split()), rel)

    def test_encode_puts_the_baseline_choice_to_the_person(self):
        body = text("skills/encode/SKILL.md")
        for phrase in ("**A baseline and the team's own lint step.**", "ruff check --extend-ignore <rule> .",
                       "eslint --rule '<rule>: off' .", "**Run the tool only through the ratchet.**",
                       "Never use a per-file ignore"):
            self.assertIn(phrase, body)

    def test_encode_adds_the_check_entry_before_it_vendors(self):
        body = text("skills/encode/SKILL.md")
        self.assertLess(body.index("Add the tool's check entry"), body.index("slopdr vendor --repo .\n```\n\nIt prints"))

    def test_encode_version_advice_covers_node_ast_grep_and_rust(self):
        body = text("skills/encode/SKILL.md")
        for phrase in ("pip install ast-grep-cli==<version>", "npm install -g @ast-grep/cli@<version>", "(`npx eslint`)",
                       "rust-toolchain.toml"):
            self.assertIn(phrase, body)

    def test_verify_init_checks_ci_from_a_clean_checkout(self):
        body = text("skills/verify-init/SKILL.md")
        self.assertIn('git worktree add --detach "$clean" HEAD', body)
        self.assertIn("python3 .slop-dr/bin/verify.py ci", body.split('git worktree add --detach "$clean"')[1])


class ScaffoldCommandsRunAsWritten(unittest.TestCase):
    def test_typescript_check_commands_go_through_npx(self):
        ts = text("adapters/stacks/typescript/scaffold.md")
        self.assertIn('"command": "npx eslint . --format json"', ts)
        self.assertIn('"command": "npx tsc --noEmit --pretty false"', ts)
        self.assertNotRegex(ts, r'"command": "(eslint|tsc) ')

    def test_go_scaffold_is_v2_with_absolute_paths_and_new_issue_gating(self):
        go = text("adapters/stacks/go/scaffold.md")
        self.assertIn("golangci-lint run --path-mode=abs --output.json.path=stdout", go)
        self.assertIn("go install github.com/golangci/golangci-lint/v2/cmd/golangci-lint@v2.16.0", go)
        for phrase in ("golangci-lint migrate", ".golangci.bck.yml", "only-new-issues: true", "--new-from-rev",
                       "GOWORK=off"):
            self.assertIn(phrase, go)
        self.assertNotIn("--out-format=json", go)

    def test_skills_know_the_go_stack(self):
        encode = " ".join(text("skills/encode/SKILL.md").split())
        for phrase in ("`<stack>` is `typescript`, `python`, `go`, `rust`, or `generic`", "depguard", "golangci-lint"):
            self.assertIn(phrase, encode)
        self.assertIn("GOCACHE", text("adapters/components/cli/scaffold.md"))

    def test_generic_scaffold_says_how_to_install_ast_grep(self):
        for line in ("pip install ast-grep-cli==0.51.3", "npm install -g @ast-grep/cli@0.51.3"):
            self.assertIn(line, text("adapters/stacks/generic/scaffold.md"))


class SabotageTestsTheScratchCopy(unittest.TestCase):
    def test_each_scaffold_checks_where_the_code_loads_from_before_a_miss(self):
        for kind in SABOTAGE_SCAFFOLDS:
            body = text(f"adapters/components/{kind}/scaffold.md")
            self.assertIn("**Before you record a miss, check that the run tested the scratch copy.**", body, kind)
            self.assertIn('PYTHONPATH="$scratch/src"', body, kind)
            self.assertNotIn("point at the main tree's interpreter", body, kind)
            self.assertNotIn("virtual environment, point at the main tree's copies", body, kind)


@needs_posix_shell
class ClippyWrapper(unittest.TestCase):
    """The rust scaffold's clippy checker, run against a stand-in `cargo` that prints clippy's JSON lines."""

    def script(self) -> str:
        body = text("adapters/stacks/rust/scaffold.md").split("Save this as `.slop-dr/checkers/clippy.py`:", 1)[1]
        return re.search(r"```python\n(.*?)```", body, re.DOTALL)[1]

    def run_with(self, lines, code):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        (folder / "clippy.py").write_text(self.script())
        (folder / "out.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines) + "not json\n")
        cargo = folder / "cargo"
        cargo.write_text(f"#!/bin/sh\ncat '{folder}/out.jsonl'\necho 'error: could not compile' >&2\nexit {code}\n")
        cargo.chmod(cargo.stat().st_mode | stat.S_IEXEC)
        env = {**os.environ, "PATH": f"{folder}{os.pathsep}{os.environ['PATH']}"}
        return subprocess.run([sys.executable, str(folder / "clippy.py")], check=False, capture_output=True, text=True, env=env)

    @staticmethod
    def diag(code, path, line, col=5, level="warning"):
        return {"reason": "compiler-message", "message": {
            "level": level, "message": "used `unwrap()` on secret_value", "code": code and {"code": code},
            "spans": [{"is_primary": False, "file_name": "src/other.rs", "line_start": 1, "column_start": 1},
                      {"is_primary": True, "file_name": path, "line_start": line, "column_start": col}]}}

    def test_lints_become_violations_once_each_without_the_source_text(self):
        unwrap = self.diag("clippy::unwrap_used", "src/time.rs", 12)
        out = self.run_with([unwrap, unwrap, self.diag("clippy::unwrap_used", "/rustc/lib/core.rs", 3),
                             self.diag(None, "src/time.rs", 1, level="error"),
                             {"reason": "build-finished", "success": True}], 0)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout), [{"rule": "clippy::unwrap_used", "path": "src/time.rs", "line": 12,
                                                   "message": "clippy::unwrap_used: run `cargo clippy --all-targets` "
                                                              "to see it"}])

    def test_a_failed_build_with_nothing_to_report_is_a_tool_failure(self):
        out = self.run_with([{"reason": "build-finished", "success": False}], 101)
        self.assertEqual(out.returncode, 1)
        self.assertEqual(json.loads(out.stdout), [])
        self.assertIn("could not compile", out.stderr)

    def test_denied_lints_still_report(self):
        out = self.run_with([self.diag("clippy::unwrap_used", "src/a.rs", 2, level="error")], 101)
        self.assertEqual(out.returncode, 0)
        self.assertEqual(len(json.loads(out.stdout)), 1)


class DataModelWithoutAnOrm(unittest.TestCase):
    @needs_posix_shell
    def test_canary_message_names_the_parts_the_command_may_read(self):
        out = subprocess.run([sys.executable, str(ROOT / COPIED_HELPERS[0]), "--canary", "--", "sh", "-c", "exit 1"],
                             check=False, capture_output=True, text=True)
        self.assertEqual(out.returncode, 4)
        self.assertIn("DATABASE_URL and the SCRATCH_DB_* parts", out.stderr)

    def test_scaffold_and_skill_have_a_path_for_hand_written_sql(self):
        self.assertIn("**Hand-written SQL, no ORM**", text("adapters/components/data-model/scaffold.md"))
        self.assertIn("If this component has no drift command", text("adapters/components/data-model/templates/SKILL.md"))


class SmallTexts(unittest.TestCase):
    def test_lead_picks_are_redone_in_a_fixing_pull_request(self):
        self.assertIn("A pull\nrequest that fixes a picked item", text("skills/audit/SKILL.md"))

    def test_docs_promise_up_to_three_next_steps(self):
        for rel in ("README.md", "docs/getting-started.md"):
            self.assertNotIn("three most valuable", text(rel).replace("\n", " "), rel)

    def test_api_skill_template_has_wording_for_no_contract_and_bare_values(self):
        self.assertIn("If the API has no committed contract", text("adapters/components/api/templates/SKILL.md"))
        self.assertIn("write the bare value", text("skills/verify-init/SKILL.md"))


if __name__ == "__main__":
    unittest.main()
