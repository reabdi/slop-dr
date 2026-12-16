"""Second first-user round: scaffold recipes that must work as written."""
import json
import os
import re
import shutil
import stat
import unittest
from pathlib import Path
from unittest import mock

from slopdr import vendor
from tests.helpers import make_repo
from tests.test_verify import run

ROOT = Path(__file__).resolve().parent.parent
GO = shutil.which("go")

MAIN_GO = '''package main

import (
\t"fmt"
\t"os"
)

func main() {
\tb, err := os.ReadFile(os.Args[1])
\tif err != nil {
\t\tfmt.Fprintln(os.Stderr, err)
\t\tos.Exit(1)
\t}
\tif err := os.WriteFile("out.txt", b, 0o644); err != nil {
\t\tos.Exit(1)
\t}
\tfmt.Printf("%s", b)
}
'''


def scaffold_go_wrapper() -> str:
    """The Go wrapper exactly as the cli scaffold prescribes it."""
    text = (ROOT / "adapters/components/cli/scaffold.md").read_text()
    m = re.search(r"a shell script that runs\s+`(.+?)` under a `#!/bin/sh` line", text, re.DOTALL)
    assert m, "the cli scaffold no longer gives a Go wrapper"
    return re.sub(r"\s*\n\s*", " ", m.group(1))


@unittest.skipUnless(GO and os.name == "posix", "needs Go and a POSIX shell")
class GoWrapperTest(unittest.TestCase):
    def test_scaffold_wrapper_runs_cases_in_their_own_directory(self):
        wrapper = ".slop-dr/verify/tool/mytool"
        component = {"name": "tool", "kind": "cli", "sensitive": False, "paths": ["**"],
                     "commands": {"cli": wrapper}, "verify": {"cases_dir": "cases"}}
        case = {"args": ["in.txt"], "files": {"in.txt": "seed"}, "stdout_text": "seed", "creates": ["out.txt"]}
        repo = make_repo({".slop-dr/config.json": json.dumps({"version": 1, "components": [component]}),
                          "go.mod": "module example.com/mytool\n\ngo 1.21\n",
                          "cmd/mytool/main.go": MAIN_GO,
                          "cases/reads-and-writes.json": json.dumps(case),
                          wrapper: "#!/bin/sh\n" + scaffold_go_wrapper() + "\n"}, git=False)
        script = repo / wrapper
        script.chmod(script.stat().st_mode | stat.S_IXUSR)
        path = f"{Path(GO).parent}{os.pathsep}{os.environ.get('PATH', '')}"
        with mock.patch.dict(os.environ, {"PATH": path}):
            code, out, err = run(repo, "ci")
        self.assertEqual(code, 0, out + err)
        self.assertIn("1/1 cases passed", out)
        self.assertFalse((repo / "out.txt").exists(), "the tool ran in the repository")


class RuffMarkerNoteTest(unittest.TestCase):
    def notes(self, files):
        return [n for n in vendor.notes(make_repo(files, git=False)) if "Ruff" in n]

    def test_select_all_gets_the_exclude_note(self):
        got = self.notes({"pyproject.toml": '[tool.ruff.lint]\nselect = ["ALL"]\n'})
        self.assertEqual(len(got), 1)
        self.assertIn("selects PGH004", got[0])
        self.assertIn('".slop-dr"', got[0])
        self.assertIn("pyproject.toml, under [tool.ruff]", got[0])

    def test_preview_adds_ruf105(self):
        got = self.notes({"ruff.toml": 'preview = true\n[lint]\nextend-select = ["PGH", "RUF"]\n'})
        self.assertIn("PGH004 and RUF105", got[0])
        self.assertIn("ruff.toml, at the top level", got[0])

    def test_no_note_when_excluded_ignored_or_not_selected(self):
        for text in ('extend-exclude = [".slop-dr"]\n[lint]\nselect = ["ALL"]\n',
                     '[lint]\nselect = ["ALL"]\nignore = ["PGH004"]\n',
                     '[lint]\nselect = ["E", "F", "B"]\n'):
            self.assertEqual(self.notes({"ruff.toml": text}), [], text)


WORKFLOW = ".github/workflows/slop-dr.yml"


def adopted(checks=(), files=None):
    cfg = {"version": 1, "components": [{"name": "app", "stack": "python", "paths": ["**"]}], "checks": list(checks)}
    repo = make_repo({".slop-dr/config.json": json.dumps(cfg), **(files or {})})
    return repo, cfg


class WorkflowNotesTest(unittest.TestCase):
    def test_an_edit_outside_the_block_is_quiet_while_the_template_is_unchanged(self):
        repo, _ = adopted()
        vendor.vendor(repo)
        path = repo / WORKFLOW
        path.write_text(path.read_text().replace("contents: read", "contents: read  # reviewed"))
        self.assertEqual([n for n in vendor.notes(repo) if "edited outside" in n or "stamp" in n], [])
        self.assertNotIn(WORKFLOW, vendor.vendor(repo))

    def test_a_check_added_after_the_workflow_names_its_missing_install(self):
        repo, cfg = adopted()
        vendor.vendor(repo)
        sg = {"tool": "ast-grep", "format": "ast_grep", "command": "ast-grep scan --json", "cwd": "."}
        (repo / ".slop-dr/config.json").write_text(json.dumps({**cfg, "checks": [sg]}))
        before = (repo / WORKFLOW).read_text()
        with mock.patch.object(vendor, "_local_version", {"ast-grep": "0.51.3"}.get):
            vendor.vendor(repo)
            got = [n for n in vendor.notes(repo) if "installs nothing" in n]
        self.assertEqual((repo / WORKFLOW).read_text(), before)  # the person's block is never rewritten
        self.assertEqual(len(got), 1)
        self.assertIn(f"{WORKFLOW} installs nothing for ast-grep", got[0])
        self.assertIn("- run: npm install -g @ast-grep/cli@0.51.3", got[0])

    def test_node_is_drafted_only_for_a_command_that_needs_it(self):
        repo, _ = adopted(files={"web/package-lock.json": "{}"})
        vendor.vendor(repo)
        self.assertNotIn("setup-node", (repo / WORKFLOW).read_text())
        self.assertNotIn("npm ci", (repo / WORKFLOW).read_text())


if __name__ == "__main__":
    unittest.main()
