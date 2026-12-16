"""Second first-user pass: what the report says (Already enforced, headline, ledger credit, findings)."""
import json
import unittest
from pathlib import Path

from slopdr import audit, findings
from tests.helpers import make_repo
from tests.test_firstuser_report import check, comp, result

PY_CI = """name: ci
on: pull_request
jobs:
  t:
    runs-on: ubuntu-latest
    steps:
      - run: {lint}
      - run: pytest
"""


def run(files: dict[str, str]) -> dict:
    return audit.run_audit(make_repo(files), write=False)


def enforced(res: dict) -> list[tuple[str, str]]:
    return [(e["text"], e["evidence"]) for e in res.get("enforced", [])]


class AlreadyEnforcedEvidenceTest(unittest.TestCase):
    def test_components_reached_by_different_tools_are_each_named(self):
        a = check("l2.linter_in_ci", detail="the linter runs in CI (ci.yml: golangci/golangci-lint-action@v8)")
        b = check("l2.linter_in_ci", detail="the linter runs in CI (ci.yml: go vet)")
        res = result([{"name": "api", "checks": [a]}, {"name": "tools", "checks": [b]}])
        self.assertEqual([(e["text"], e["evidence"]) for e in findings._plain_guards(res)],
                         [("a linter runs in CI on every component",
                           "api: ci.yml: golangci/golangci-lint-action@v8; tools: ci.yml: go vet")])

    def test_a_linter_run_on_src_only_is_not_every_file(self):
        files = {"pyproject.toml": "[project]\nname='x'\n[tool.ruff]\n", "src/x/__init__.py": "",
                 "src/x/a.py": "A = 1\n", "tests/test_a.py": "def test_a():\n    pass\n",
                 ".github/workflows/ci.yml": PY_CI.format(lint="ruff check src")}
        got = enforced(run(files))
        self.assertIn(("a linter runs in CI on part of the component's files", "ci.yml: ruff"), got)
        files[".github/workflows/ci.yml"] = PY_CI.format(lint="ruff check .")
        self.assertIn(("the linter runs in CI on every component", "ci.yml: ruff"), enforced(run(files)))


class SkippedTestsTest(unittest.TestCase):
    def test_only_test_skips_every_run(self):
        repo = make_repo({"loadgen/main_test.go": 'package main\n\nimport "testing"\n\nfunc TestX(t *testing.T) {\n'
                                                  '\tt.Skip("needs a server")\n}\n',
                          "api/a_test.go": "package api\n\nfunc TestA(t *testing.T) {\n\tif testing.Short() {\n"
                                           "\t\tt.Skip()\n\t}\n}\n",
                          "t/test_a.py": "import pytest\n\n@pytest.mark.skip(reason='x')\ndef test_a():\n    pass\n"
                                         "\ndef test_b():\n    pytest.skip('no')\n",
                          "u/test_b.py": "import pytest\n\n@pytest.mark.skipif(True, reason='x')\ndef test_a():\n"
                                         "    pass\n"})
        self.assertTrue(audit._skip_only(repo, ["loadgen/main_test.go"]))
        self.assertFalse(audit._skip_only(repo, ["api/a_test.go"]))
        self.assertTrue(audit._skip_only(repo, ["t/test_a.py"]))
        self.assertFalse(audit._skip_only(repo, ["u/test_b.py"]))
        self.assertFalse(audit._skip_only(repo, []))

    def test_headline_names_the_component(self):
        res = result([comp("api", check("l3.verify_in_ci")), {**comp("loadgen", check("l3.verify_in_ci")),
                                                             "skip_only": True}])
        head = " ".join(audit._headline(res, None))
        self.assertNotIn(audit.WELL_GUARDED, head)
        self.assertIn("tests gate all but loadgen (every test skips on every run).", head)


class DeclaredLinterNotRunTest(unittest.TestCase):
    def test_the_declared_tool_is_named(self):
        files = {"Cargo.toml": "[package]\nname='t'\nversion='0.1.0'\n", "src/main.rs": "fn main() {}\n",
                 "clippy.toml": "", ".github/workflows/ci.yml": PY_CI.format(lint="cargo clippy -- -D warnings")}
        repo = make_repo(files)
        audit.run_audit(repo, write=True)
        cfg = json.loads((repo / ".slop-dr/config.json").read_text())
        cfg["components"][0]["tools"] = {"linter": "shellcheck"}
        (repo / ".slop-dr/config.json").write_text(json.dumps(cfg))
        texts = [f["text"] for f in audit.run_audit(repo, write=False)["findings"]]
        self.assertIn("t: shellcheck is declared as the linter but no CI workflow runs it", texts)
        self.assertFalse([t for t in texts if t.startswith("t: clippy is configured but not run")])


TS_WS = {
    "package.json": json.dumps({"name": "root", "private": True, "workspaces": ["a", "b"], "scripts": {
        "test": "npm test --workspace=a", "test:all": "npm test -ws --if-present"}, "devDependencies": {"typescript": "5"}}),
    "a/package.json": json.dumps({"name": "a", "scripts": {
        "test": "tsc -p tsconfig.test.json && node --test dist-test/test/*.test.js"}}),
    "a/tsconfig.json": "{}", "b/tsconfig.json": "{}",
    "a/tsconfig.test.json": json.dumps({"compilerOptions": {"outDir": "dist-test"}, "include": ["src", "test"]}),
    "a/src/index.ts": "export const x = 1;\n", "b/src/index.ts": "export const y = 1;\n",
    "a/test/a.test.ts": 'import {test} from "node:test";\ntest("a", () => {});\n',
    "b/test/b.test.ts": 'import {test} from "node:test";\ntest("b", () => {});\n',
    "b/package.json": json.dumps({"name": "b", "scripts": {"test": "node --test test/"}}),
    ".github/workflows/ci.yml": "name: ci\non: pull_request\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n"
                                "      - run: npm ci\n      - run: npm test\n"}


class WorkspaceTestScriptTest(unittest.TestCase):
    def test_root_test_script_reaches_the_named_workspace_only(self):
        res = run(TS_WS)
        got = {c["name"]: k for c in res["components"] for k in c["checks"] if k["id"] == "l3.verify_in_ci"}
        self.assertEqual(got["a"]["result"], "pass", got["a"]["detail"])
        self.assertEqual(got["b"]["result"], "fail", got["b"]["detail"])
        self.assertIn("b: 1 test file (b/test/b.test.ts) and no CI workflow runs it", [f["text"] for f in res["findings"]])

    def test_compiled_sources_follow_out_dir(self):
        from slopdr.adapters.testing import compiled_sources
        repo = make_repo({k: v for k, v in TS_WS.items() if k.startswith("a/")})
        self.assertEqual(compiled_sources(repo, "a", "dist-test/test/*.test.js"), ["a/test/*.test.ts"])
        self.assertEqual(compiled_sources(repo, "a", "build/test/*.test.js"), [])


RUST_COMP = {"name": "t", "stack": "generic", "kind": "cli", "paths": ["**"]}
CLIPPY = {"tool": "clippy", "rule": "clippy::unwrap_used", "rung": 1}


class LedgerCreditTest(unittest.TestCase):
    def credits(self, files, entry, comp=RUST_COMP):
        repo = make_repo(files)
        return findings.ledger_credits(repo, sorted(files), comp, entry, set())

    def test_clippy_lint_on_allowed_or_gone(self):
        base = {"Cargo.toml": "[package]\nname='t'\n\n[lints.clippy]\nunwrap_used = \"warn\"\n", "src/main.rs": ""}
        self.assertTrue(self.credits(base, CLIPPY))
        self.assertFalse(self.credits({**base, "Cargo.toml": base["Cargo.toml"].replace('"warn"', '"allow"')}, CLIPPY))
        self.assertFalse(self.credits({**base, "Cargo.toml": "[package]\nname='t'\n"}, CLIPPY))
        self.assertFalse(self.credits({**base, ".cargo/config.toml": '[build]\nrustflags = ["-A", "clippy::unwrap_used"]\n'},
                                      CLIPPY))

    def test_no_tool_or_ruff_rule_not_selected(self):
        py = {"pyproject.toml": "[tool.ruff.lint]\nselect = ['E', 'F', 'B']\n", "a.py": ""}
        comp = {"name": "t", "stack": "python", "kind": "cli", "paths": ["**"]}
        self.assertFalse(self.credits(py, {"correction": "Be nice.", "rung": 3}, comp))
        self.assertFalse(self.credits(py, {"tool": "ruff", "rule": "TID251", "rung": 1}, comp))
        self.assertTrue(self.credits(py, {"tool": "ruff", "rule": "B006", "rung": 1}, comp))


GOLANGCI = """version: "2"
linters:
  default: none
  enable: [depguard]
  settings:
    depguard:
      rules:
        handlers:
          files: [{glob}, "!$test"]
          deny:
            - pkg: example.com/m/internal/store
              desc: no
"""


class DepguardGlobTest(unittest.TestCase):
    def files(self, glob):
        return {"go.mod": "module example.com/m\n\ngo 1.22\n", ".golangci.yml": GOLANGCI.format(glob=glob),
                "internal/api/a.go": 'package api\n\nimport _ "example.com/m/internal/store"\n',
                "internal/store/s.go": "package store\n",
                ".github/workflows/ci.yml": "on: pull_request\njobs:\n  l:\n    runs-on: ubuntu-latest\n    steps:\n"
                                            "      - uses: golangci/golangci-lint-action@v8\n"}

    def test_relative_glob_is_no_boundary_and_no_ledger_credit(self):
        comp = {"name": "root", "stack": "go", "kind": "unclassified", "paths": ["**"]}
        entry = {"tool": "golangci-lint", "rule": "depguard", "rung": 1}
        bad = self.files('"internal/api/*.go"')
        repo = make_repo(bad)
        self.assertFalse(findings.ledger_credits(repo, sorted(bad), comp, entry, set()))
        got = {k["id"]: k for c in audit.run_audit(repo, write=False)["components"] for k in c["checks"]}
        # not failed (the glob reading is the audit's own): left unknown, with the dead glob in the detail
        self.assertNotIn(got["l1.boundaries_declared"]["result"], ("pass", "fail"))
        self.assertIn("looks like it matches none", got["l1.boundaries_declared"]["detail"])
        good = self.files('"**/internal/api/*.go"')
        self.assertTrue(findings.ledger_credits(make_repo(good), sorted(good), comp, entry, set()))


class PlainSqlDriftTest(unittest.TestCase):
    def test_a_committed_schema_dump_pins_the_schema(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "dm", Path(__file__).resolve().parent.parent / "adapters/components/data-model/adapter.py")
        dm = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(dm)
        files = {"db/migrations/0001_init.sql": "create table t (id int);\n", "db/schema.sql": "CREATE TABLE t (id int);\n",
                 "db/__init__.py": ""}
        repo = make_repo(files)
        snap = {"name": "schema", "command": "python3 .claude/skills/verify-data/scratch_db.py -- sh -c 'x'",
                "file": "db/schema.sql"}
        comp = {"name": "data", "stack": "python", "kind": "data-model", "paths": ["db/**"],
                "commands": {"migrate": "x"}, "verify": {"snapshots": [snap]}}
        got = {c.id: c for c in dm.checks(repo, sorted(files), comp, "")}
        self.assertEqual(got["l3.dm_drift"].result, "pass", got["l3.dm_drift"].detail)
        comp["verify"] = {"snapshots": [{**snap, "file": "db/other.txt", "command": "true"}]}
        self.assertEqual({c.id: c for c in dm.checks(repo, sorted(files), comp, "")}["l3.dm_drift"].result, "fail")


GO_CI = """on: pull_request
jobs:
  lint:
    runs-on: ubuntu-latest
    steps:
      - uses: golangci/golangci-lint-action@v8
        with:
          only-new-issues: true
  nested:
    runs-on: ubuntu-latest
    steps:
      - run: go vet ./...
        working-directory: tools/x
      - run: go test ./...
        working-directory: tools/x
  ratchet:
    runs-on: ubuntu-latest
    steps:
      - run: python3 .slop-dr/bin/check.py check
"""
GO_FILES = {"go.mod": "module example.com/m\n\ngo 1.22\n", ".golangci.yml": 'version: "2"\nlinters:\n  enable: [errcheck]\n',
            "a.go": "package m\n", "a_test.go": "package m\n\nimport \"testing\"\n\nfunc TestA(t *testing.T) {}\n",
            "tools/x/go.mod": "module example.com/x\n\ngo 1.22\n", "tools/x/main.go": "package main\n\nfunc main() {}\n",
            "tools/x/main_test.go": "package main\n\nimport \"testing\"\n\nfunc TestX(t *testing.T) {}\n",
            ".github/workflows/ci.yml": GO_CI}


class GoNestedTest(unittest.TestCase):
    def test_renamed_entry_by_format_covers_its_module(self):
        from slopdr.adapters import load_adapters
        comp = {"name": "x", "stack": "go", "kind": "cli", "paths": ["tools/x/**"]}
        entry = {"tool": "golangci-lint-x", "format": "golangci", "cwd": "tools/x", "command": "golangci-lint run"}
        owned = ["tools/x/go.mod", "tools/x/main.go"]
        self.assertTrue(audit._entry_covers(entry, comp, load_adapters(), False, owned))
        self.assertFalse(audit._entry_covers({**entry, "format": "generic"}, comp, load_adapters(), False, owned))

    def test_ratchet_backlog_and_vet_only_module(self):
        repo = make_repo({**GO_FILES, ".slop-dr/config.json": json.dumps({"checks": [
            {"tool": "golangci-lint", "format": "golangci", "cwd": ".", "command": "golangci-lint run"}]})})
        texts = [f["text"] for f in findings._not_in_ci(repo, sorted(GO_FILES), {}, {"components": [], "gaps": []}, {})]
        self.assertFalse([t for t in texts if "only-new-issues" in t])
        repo = make_repo(GO_FILES)
        texts = [f["text"] for f in run(GO_FILES)["findings"]]
        self.assertTrue([t for t in texts if "changed lines only" in t])
        self.assertTrue([t for t in texts if "golangci-lint is configured but no CI run lints this module" in t], texts)

    def test_v1_config_with_no_version_named(self):
        from slopdr.adapters import load_adapters
        go = load_adapters()["go"].module
        files = {"go.mod": "module m\n", ".golangci.yml": "linters:\n  enable: [errcheck]\n", "Makefile": "lint:\n\tgolangci-lint run\n"}
        why = go.unloadable(make_repo(files), sorted(files), ".golangci.yml")
        self.assertIn("nothing in the repository pins a golangci-lint version", why)
        files[".github/workflows/ci.yml"] = "steps:\n  - uses: golangci/golangci-lint-action@v6\n"
        self.assertIsNone(go.unloadable(make_repo(files), sorted(files), ".golangci.yml"))

    def test_nested_module_note_says_gowork_off(self):
        from slopdr import check
        from slopdr.adapters import load_adapters
        files = {**GO_FILES, "go.work": "go 1.22\n\nuse (\n\t.\n)\n", "loadgen/go.mod": "module l\n",
                 "loadgen/main.go": "package main\n", ".github/workflows/ci.yml": "on: pull_request\njobs:\n  t:\n"
                 "    runs-on: ubuntu-latest\n    steps:\n      - run: go test ./...\n"}
        repo = make_repo(files)
        notes = audit.draft(repo, check.list_files(repo), load_adapters()).get("notes", {})
        self.assertIn("GOWORK=off", notes.get("loadgen", ""))
        self.assertIn("working-directory: tools/x", notes.get("tools", "") + notes.get("x", ""))


class PreviousAuditBranchTest(unittest.TestCase):
    def test_an_audit_from_another_branch_is_no_comparison(self):
        from tests.helpers import _git, commit_all
        repo = make_repo({"a.py": "x = 1\n"})
        _git(repo, "checkout", "-q", "-b", "side")
        (repo / "b.py").write_text("y = 2\n")
        commit_all(repo, "side")
        prev = {"commit": audit._head(repo), "review": {}, "components": {}}
        self.assertIs(audit._ancestral(repo, prev), prev)
        _git(repo, "checkout", "-q", "-")
        self.assertIsNone(audit._ancestral(repo, prev))
        self.assertEqual(audit._ancestral(repo, {**prev, "commit": None})["commit"], None)


HOOKS = """repos:
  - repo: local
    hooks:
      - id: mypy
        name: mypy
        entry: mypy src
        language: {lang}
        types: [python]
"""


class SystemHookTest(unittest.TestCase):
    def test_a_system_hook_is_no_pre_commit_ci_run(self):
        files = {"pyproject.toml": "[project]\nname='x'\n[tool.ruff]\n[tool.mypy]\nstrict = true\n",
                 "src/x/__init__.py": "", "tests/test_a.py": "def test_a():\n    pass\n",
                 ".pre-commit-config.yaml": HOOKS.format(lang="system"),
                 ".github/workflows/ci.yml": PY_CI.format(lint="ruff check .")}

        def got(fs):
            return {k["id"]: k for c in run(fs)["components"] for k in c["checks"]}["l2.typechecker_in_ci"]
        self.assertEqual(got(files)["result"], "fail", got(files)["detail"])
        self.assertEqual(got({**files, ".pre-commit-config.yaml": HOOKS.format(lang="python")})["result"], "unknown")


class BannedApiOffTest(unittest.TestCase):
    def test_table_with_rule_not_selected_is_switched_off(self):
        fs = {"pyproject.toml": "[project]\nname='x'\n[tool.ruff.lint]\nselect=['E','F']\n"
                                "[tool.ruff.lint.flake8-tidy-imports.banned-api]\n\"os.system\".msg='no'\n",
              "x/__init__.py": "", ".github/workflows/ci.yml": PY_CI.format(lint="ruff check .")}
        k = {k["id"]: k for c in run(fs)["components"] for k in c["checks"]}["l1.banned_api_list"]
        self.assertEqual(k["detail"], "the ruff `banned-api` table is switched off: TID251 is not selected in the ruff "
                                      "config; select it again")


class ProseRuleShapesTest(unittest.TestCase):
    def test_only_may_and_no_span_are_rules(self):
        self.assertTrue(findings.rule_said("- Only `src/x/db.py` may call `sqlite3.connect`."))
        self.assertTrue(findings.rule_said("- No `fmt.Println` outside `cmd/`; log with slog."))
        self.assertFalse(findings.rule_said("No problem: only one file is read."))
        self.assertFalse(findings.rule_said("Only a few tests run here."))

    def test_prose_metric_follows_pointers(self):
        repo = make_repo({"CLAUDE.md": "Read CONTRIBUTING.md first.\n",
                          "CONTRIBUTING.md": "- one rule\n- another rule\n"})
        self.assertEqual(audit._prose_lines(repo, ["CLAUDE.md", "CONTRIBUTING.md"]), 2)
        (repo / "CLAUDE.md").write_text("Be brief.\n")
        self.assertEqual(audit._prose_lines(repo, ["CLAUDE.md", "CONTRIBUTING.md"]), 0)


RULE = "id: no-unwrap\nlanguage: rust\nrule:\n  pattern: $X.unwrap()\nseverity: error\n"


class RatchetAndRulesTest(unittest.TestCase):
    def test_yaml_rule_files_count(self):
        from slopdr.adapters import ast_grep_rules
        files = {"sgconfig.yml": "ruleDirs:\n  - .slop-dr/rules\n", ".slop-dr/rules/no-unwrap.yaml": RULE,
                 "src/main.rs": "fn main() {}\n"}
        self.assertEqual(ast_grep_rules(make_repo(files), sorted(files), ["src/main.rs"]),
                         [".slop-dr/rules/no-unwrap.yaml"])

    def test_ratchet_that_cannot_run(self):
        entry = {"tool": "ast-grep", "format": "ast_grep", "command": "ast-grep scan --json", "cwd": "."}
        files = {"sgconfig.yml": "ruleDirs:\n  - .slop-dr/rules\n", ".slop-dr/rules/r.yml": RULE}
        repo = make_repo(files)
        self.assertIsNone(audit._ratchet_broken(repo, sorted(files), [entry]))
        self.assertIn("no sgconfig.yml at or above its cwd", audit._ratchet_broken(repo, [".slop-dr/rules/r.yml"], [entry]))
        typo = {k: v for k, v in entry.items() if k != "command"}
        self.assertIn("check entry 0 has no string command", audit._ratchet_broken(repo, sorted(files), [typo]))

    def test_hunt_snippet_extended_by_the_fix_is_stale(self):
        repo = make_repo({"ci.yml": "steps:\n  - run: cargo test --locked\n"})
        self.assertIsNotNone(audit._stale(repo, {"ci.yml"}, "ci.yml:2 `- run: cargo test`", "hunt"))
        self.assertIsNone(audit._stale(repo, {"ci.yml"}, "ci.yml:2 `- run: cargo test`", "l3.cli_runs_present"))


class HeadlineWordsTest(unittest.TestCase):
    def test_one_reason_is_one_step(self):
        why = "no CI workflow for this component runs check.py"
        res = result([comp("tally", check("l3.verify_in_ci"))],
                     gaps=[{"id": "l1.suppressions_ratcheted", "component": "tally", "detail": why, "remedy": "r",
                            "adoption": False},
                           {"id": "l2.ratchet_in_ci", "component": "tally", "detail": why,
                            "remedy": "/slop-dr:encode", "adoption": False}])
        head = audit._headline({**res, "review_process": [], "hunt": [], "lead": []}, None)
        self.assertEqual(sum(why in line for line in head), 1, head)

    def test_redraft_is_said_in_the_headline(self):
        res = result([comp("tally", check("l3.verify_in_ci"))], warnings=[audit.REDRAFTED])
        self.assertIn("restore the config", " ".join(audit._headline(res, None)))


class GardenAnsweredTest(unittest.TestCase):
    def test_source_ref_line_is_answered(self):
        from slopdr import garden
        repo = make_repo({"AGENTS.md": "- Never import `internal/store` from `internal/api`.\n- Never call `os.Exit`.\n",
                          ".slop-dr/ledger/e.json": json.dumps({"id": "e", "source_ref": "AGENTS.md:1", "rung": 2})})
        got = garden.instruction_files(repo, ["AGENTS.md"], {})["candidates"]
        self.assertEqual([c["line"] for c in got], [2])


class WordingTest(unittest.TestCase):
    def test_format_hooks_head_names_file_checks(self):
        self.assertIn("file-check", findings.FORMAT_HOOKS_HEAD)

    def test_rust_linter_remedy_lints_tests(self):
        self.assertIn("--all-targets", findings.ADD_TOOL[("rust", "linter")])


class SanctionedHelperTest(unittest.TestCase):
    def test_the_wrapper_the_rule_names_is_no_break(self):
        from tests.test_runners_tools import run
        files = {"AGENTS.md": "- Never call `sqlite3.connect` directly. Open connections with `pantry.db.connect()`,\n"
                              "  which creates the schema.\n",
                 "pantry/db.py": "import sqlite3\ndef connect():\n    return sqlite3.connect('x')\n",
                 "pantry/export.py": "import sqlite3\nconn = sqlite3.connect('y')\n"}
        got = [f["text"] for f in run(files, [
            {"name": "app", "stack": "python", "paths": ["**"]}])["findings"] if f["kind"] == "prose_rule"]
        self.assertTrue(any("1 file calls `sqlite3.connect` now (pantry/export.py:2)" in t for t in got), got)


class StdlibServerKindTest(unittest.TestCase):
    def test_base_http_request_handler_is_api(self):
        from slopdr import draft_kinds
        repo = make_repo({"pantry/server.py": "from http.server import BaseHTTPRequestHandler\n\n"
                                              "class Handler(BaseHTTPRequestHandler):\n    pass\n"})
        self.assertIn("api", draft_kinds.proposed(repo, ["pantry/server.py"]))


if __name__ == "__main__":
    unittest.main()
