"""verify.py CLI scripted cases: verify.cases_dir with commands.cli."""
import json
import os
import shlex
import sys
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import make_repo
from tests.test_verify import run

# A tiny CLI: `greet NAME` prints a line; `env KEY` prints a variable; `write PATH`; `cat` echoes stdin;
# `pwd` prints the working directory; `flip` alternates output between runs; `sleep`; bad args exit 2.
CLI = r'''
import os, sys, time
a = sys.argv[1:]
if a[:1] == ["greet"] and len(a) == 2: print(f"hello {a[1]}")
elif a[:1] == ["env"]: print(os.environ.get(a[1], ""))
elif a[:1] == ["write"]:
    os.makedirs(os.path.dirname(a[1]) or ".", exist_ok=True); open(a[1], "w").write("x")
elif a[:1] == ["cat"]: sys.stdout.write(sys.stdin.read().upper())
elif a[:1] == ["read"]: print(open(a[1]).read())
elif a[:1] == ["pwd"]: print(os.getcwd())
elif a[:1] == ["flip"]:
    f = os.path.join(os.path.dirname(os.path.abspath(__file__)), "flip")
    if os.path.exists(f): os.remove(f); print("b")
    else: open(f, "w").close(); print("a")
elif a[:1] == ["sleep"]: time.sleep(30)
else: print("usage: cli greet NAME", file=sys.stderr); sys.exit(2)
'''


def repo_with(cases: dict, sensitive: bool = False, extra: dict | None = None, cli: str | None = None) -> Path:
    component = {"name": "tool", "kind": "cli", "sensitive": sensitive, "paths": ["tool/**"],
                 "commands": {"cli": cli if cli is not None else f"{shlex.quote(sys.executable)} {{repo}}/tool/cli.py"},
                 "verify": {"cases_dir": "tool/cases"}}
    files = {".slop-dr/config.json": json.dumps({"version": 1, "components": [component]}), "tool/cli.py": CLI}
    for name, case in cases.items():
        files[f"tool/cases/{name}.json"] = case if isinstance(case, str) else json.dumps(case)
    return make_repo({**files, **(extra or {})}, git=False)


class CasesTest(unittest.TestCase):
    def ci(self, repo, *args):
        return run(repo, "ci", *args)

    def test_passing_cases(self):
        repo = repo_with({"greet": {"args": ["greet", "x"], "stdout_text": "hello x\n"},
                          "golden": {"args": ["greet", "y"], "stdout": "expected/y.out"},
                          "bad": {"args": ["nope"], "exit": 2, "stderr_contains": ["usage:"]},
                          "stdin": {"args": ["cat"], "stdin": "abc", "stdout_text": "ABC"}},
                         extra={"tool/cases/expected/y.out": "hello y\r\n"})
        code, out, err = self.ci(repo)
        self.assertEqual(code, 0, out + err)
        self.assertIn("pass tool cases", out)
        self.assertIn("4/4 cases passed", out)

    def test_unset_cases_dir_leaves_no_row(self):
        repo = make_repo({".slop-dr/config.json": json.dumps({"version": 1, "components": [
            {"name": "tool", "kind": "cli", "sensitive": False, "commands": {"verify": "true"}}]})}, git=False)
        code, out, err = self.ci(repo)
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("cases", out)

    def test_runs_in_fresh_temporary_directory(self):
        repo = repo_with({"files": {"args": ["read", "in.txt"], "files": {"in.txt": "seed"}, "stdout_text": "seed\n",
                                    "creates": []},
                          "home": {"args": ["env", "HOME"], "stdout_text": "<home>\n", "normalize": [[r"^.*[/\\]home$", "<home>"]]},
                          "tz": {"args": ["env", "TZ"], "stdout_text": "UTC\n"},
                          "creates": {"args": ["write", "x/config.toml"], "creates": ["x/config.toml"]}})
        code, out, err = self.ci(repo)
        self.assertEqual(code, 0, out + err)
        self.assertIn("4/4 cases passed", out)
        self.assertFalse((repo / "x").exists())

    def test_environment_is_allowlisted(self):
        repo = repo_with({"token": {"args": ["env", "GH_TOKEN"], "stdout_text": "\n"},
                          "key": {"args": ["env", "SOME_API_KEY"], "stdout_text": "\n"},
                          "path": {"args": ["env", "PATH"], "stdout_text": os.environ["PATH"] + "\n"},
                          "own": {"args": ["env", "MINE"], "env": {"MINE": "yes"}, "stdout_text": "yes\n"}})
        with mock.patch.dict(os.environ, {"GH_TOKEN": "secret", "SOME_API_KEY": "x"}):
            code, out, err = self.ci(repo)
        self.assertEqual(code, 0, out + err)
        self.assertIn("4/4 cases passed", out)

    def test_mismatch_writes_diff(self):
        repo = repo_with({"greet": {"args": ["greet", "x"], "stdout_text": "hello z\n", "exit": 1}})
        code, out, err = self.ci(repo, "--evidence", "d")
        self.assertEqual(code, 1, out + err)
        self.assertIn("fail tool cases", out)
        self.assertIn("greet: exit, stdout", out)
        diff = (repo / "d/cases/greet.diff").read_text()
        self.assertIn("-hello z", diff)
        self.assertIn("+hello x", diff)
        self.assertIn("expected exit 1, got 0", diff)

    def test_sensitive_prints_only_ids_and_parts(self):
        repo = repo_with({"greet": {"args": ["greet", "SECRET-7"], "stdout_text": "RECORD-9\n"}}, sensitive=True)
        code, out, err = self.ci(repo, "--evidence", "d")
        self.assertEqual(code, 1, out + err)
        self.assertIn("greet: stdout", out)
        self.assertNotIn("SECRET", out + err)
        self.assertNotIn("RECORD", out + err)
        self.assertFalse((repo / "d/cases").exists())
        self.assertNotIn("SECRET", (repo / "d/verify.json").read_text())

    def test_normalize(self):
        repo = repo_with({"pwd": {"args": ["pwd"], "stdout_text": "<tmp>\n", "normalize": [["^/.*$", "<tmp>"]]}})
        code, out, err = self.ci(repo)
        self.assertEqual(code, 0, out + err)

    def test_timeout_fails_case(self):
        repo = repo_with({"slow": {"args": ["sleep"], "timeout": 1}})
        code, out, err = self.ci(repo)
        self.assertEqual(code, 1, out + err)
        self.assertIn("slow: timeout", out)

    def test_invalid_case_is_error(self):
        repo = repo_with({"ok": {"args": ["greet", "x"]}, "broken": "{not json", "badargs": {"args": "greet x"},
                          "nogold": {"args": ["greet", "x"], "stdout": "expected/missing.out"},
                          "escape": {"args": ["pwd"], "files": {"../x": "a"}}})
        code, out, err = self.ci(repo)
        self.assertEqual(code, 2, out + err)
        self.assertIn("error tool cases", out)
        for case in ("broken", "badargs", "nogold", "escape"):
            self.assertIn(f"{case}: ", out)

    def test_missing_cli_command_is_error(self):
        repo = repo_with({"ok": {"args": ["greet", "x"]}}, cli="")
        code, out, err = self.ci(repo)
        self.assertEqual(code, 2, out + err)
        self.assertIn("commands.cli", out)

    def test_missing_program_is_error(self):
        repo = repo_with({"ok": {"args": ["greet", "x"]}}, cli="definitely-not-a-program-xyz")
        code, out, err = self.ci(repo)
        self.assertEqual(code, 2, out + err)
        self.assertIn("ok: could not start", out)

    def test_empty_cases_dir_fails(self):
        repo = repo_with({}, extra={"tool/cases/README": "none yet"})
        code, out, err = self.ci(repo)
        self.assertEqual(code, 1, out + err)
        self.assertIn("no case files", out)

    def test_measure_names_unstable_case(self):
        repo = repo_with({"flip": {"args": ["flip"], "stdout_text": "a\n"},
                          "greet": {"args": ["greet", "x"], "stdout_text": "hello x\n"}})
        code, out, err = run(repo, "measure", "--component", "tool", "--runs", "2")
        self.assertEqual(code, 0, out + err)
        measured = json.loads((repo / ".slop-dr/verify/tool/measured.json").read_text())
        self.assertEqual(measured["stability"], {"runs": 2, "unstable": ["cases", "cases:flip"]})


if __name__ == "__main__":
    unittest.main()
