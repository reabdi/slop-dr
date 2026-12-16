"""The agent sets aside prose-rule lines that are no rule about code (.slop-dr/aside.json), and a Go test that
walks real source, inspects the parsed tree and fails is a project rule whatever its file is called. Invented repos
only."""
import json
import unittest

from slopdr import audit, findings
from tests.helpers import make_repo
from tests.test_0370_h2 import report

AGENTS = ("- Never call `legacy_save()` from new code.\n"
          "- Never call `old_fetch()` when you answer; always greet first.\n")
FILES = {"AGENTS.md": AGENTS, "pyproject.toml": "[project]\nname = 'app'\n",
         "app/core.py": "def legacy_save():\n    pass\n\n\ndef old_fetch():\n    pass\n",
         ".slop-dr/config.json": json.dumps({"version": 1, "components": [
             {"name": "app", "stack": "python", "kind": "library", "paths": ["**"]}]})}


def prose(result):
    return [f["evidence"] for f in result["findings"] if f["kind"] == "prose_rule"]


class AsideTest(unittest.TestCase):
    def run_with(self, aside):
        repo = make_repo({**FILES, **({} if aside is None else {".slop-dr/aside.json": json.dumps(aside)})})
        return repo, audit.run_audit(repo)

    def test_a_prose_rule_set_aside_leaves_the_findings_and_is_listed_with_why(self):
        _, before = self.run_with(None)
        cited = prose(before)
        self.assertTrue(cited, "the fixture must produce a prose-rule line")
        repo, after = self.run_with([{"line": cited[0], "why": "an instruction about replies, not code"}])
        self.assertEqual(prose(after), cited[1:])
        md = report(repo)
        self.assertIn(f"## Prose rules set aside\n\n- {cited[0]}: an instruction about replies, not code", md)

    def test_an_entry_that_cites_no_prose_rule_line_is_said_and_removes_nothing(self):
        _, before = self.run_with(None)
        repo, after = self.run_with([{"line": "AGENTS.md:999", "why": "x"}, {"line": "AGENTS.md:3"},
                                     {"line": prose(before)[0] + "9", "why": "a longer line number"}])
        self.assertEqual(prose(after), prose(before))
        md = report(repo).split("## Set-aside entries not applied")[1]
        self.assertIn('"AGENTS.md:999": no prose-rule line of this report cites it', md)
        self.assertIn("exactly the keys line and why", md)
        self.assertNotIn("## Prose rules set aside", report(repo))

    def test_no_file_changes_nothing(self):
        self.assertEqual(report(self.run_with(None)[0]), report(self.run_with([])[0]))


GUARD = '''package store

import (
	"go/ast"
	"go/parser"
	"go/token"
	"path/filepath"
	"testing"
)

func TestCollectorsReadThroughStore(t *testing.T) {
	files, err := filepath.Glob("*.go")
	if err != nil {
		t.Fatal(err)
	}
	for _, f := range files {
		check(t, f)
	}
}

func check(t *testing.T, file string) {
	parsed, _ := parser.ParseFile(token.NewFileSet(), file, nil, 0)
	ast.Inspect(parsed, func(n ast.Node) bool {
		if sel, ok := n.(*ast.SelectorExpr); ok && sel.Sel.Name == "ReadFile" {
			t.Errorf("%s reads a file directly", file)
		}
		return true
	})
}
'''


class GoRuleTestByBodyTest(unittest.TestCase):
    def found(self, text):
        repo = make_repo({"go.mod": "module x\n", "store/store.go": "package store\n", "store/collectors_test.go": text})
        return findings.rule_tests(repo, ["go.mod", "store/store.go", "store/collectors_test.go"], "go")[0]

    def test_a_test_that_walks_source_inspects_the_tree_and_fails_is_a_rule(self):
        self.assertEqual(self.found(GUARD), "store/collectors_test.go")

    def test_one_that_reads_fixtures_or_a_temporary_directory_is_not(self):
        self.assertIsNone(self.found(GUARD.replace('"*.go"', '"testdata/*.go"')))
        self.assertIsNone(self.found(GUARD.replace("files, err :=", "_ = t.TempDir()\n\tfiles, err :=")))

    def test_one_that_never_inspects_the_tree_is_not(self):
        self.assertIsNone(self.found(GUARD.replace("ast.Inspect(parsed, func", "visit(parsed, func")))


PY_GUARD = '''import ast
from pathlib import Path

import pytest

PACKAGE = Path(__file__).parents[2] / "app"


@pytest.fixture
def db(tmp_path):
    return tmp_path / "x.db"


def test_nothing_else_reads_the_header():
    offenders = []
    for path in sorted(PACKAGE.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Constant) and node.value == "x-caller":
                offenders.append(str(path))
    assert offenders == []
'''


class PythonRuleTestByBodyTest(unittest.TestCase):
    def found(self, text):
        files = {"app/core.py": "X = 1\n", "tests/unit/test_caller.py": text}
        return findings.rule_tests(make_repo(files), list(files), "python")[0]

    def test_a_function_that_walks_parses_and_asserts_none_found_is_a_rule(self):
        self.assertEqual(self.found(PY_GUARD), "tests/unit/test_caller.py")

    def test_one_reading_a_temporary_directory_or_asserting_something_else_is_not(self):
        self.assertIsNone(self.found(PY_GUARD.replace("def test_nothing_else_reads_the_header():",
                                                      "def test_nothing_else_reads_the_header(tmp_path):")))
        self.assertIsNone(self.found(PY_GUARD.replace("assert offenders == []", "assert len(offenders) == 3")))


class StandInWorkflowTest(unittest.TestCase):
    """A canceller, or a workflow reporting a required check for skipped paths, is no test run that runs no test."""

    def got(self, name, text):
        from tests.test_0370_g2 import APP, PY, kinds
        from tests.test_runners_tools import run
        return kinds(run({**PY, f".github/workflows/{name}": text}, [APP]), "gate_no_test")

    def test_a_smoke_workflow_of_echo_still_counts(self):
        from tests.test_0370_g2 import wf
        self.assertEqual(len(self.got("smoke-test.yml", wf("[pull_request]", "echo ok"))), 1)

    def test_a_finish_or_cancel_workflow_and_a_paths_ignore_stand_in_do_not(self):
        from tests.test_0370_g2 import wf
        self.assertEqual(self.got("pr-test-finish.yml", wf("[pull_request]", "echo none changed")), [])
        self.assertEqual(self.got("cancel-tests.yml", wf("[pull_request]", "echo cancelled")), [])
        ignore = "\n  pull_request:\n    paths-ignore:\n      - 'src/**'"
        self.assertEqual(self.got("tests.yml", wf(ignore, "echo no test paths changed")), [])


if __name__ == "__main__":
    unittest.main()
