"""An in-repo script with no extension, run by path from CI, is followed like a .sh script."""
import json
import unittest

from slopdr import audit
from tests.helpers import make_repo

WF = "on: [push, pull_request]\njobs:\n  t:\n    runs-on: x\n    steps:\n      - run: scripts/check\n"


def checks(script: str):
    cfg = {"version": 1, "reviewed": True, "components": [{"name": "root", "stack": "python", "paths": ["**"]}]}
    repo = make_repo({"pyproject.toml": "[tool.ruff]\n[tool.mypy]\nstrict = true\n", "src/a.py": "x = 1\n",
                      "scripts/check": script, ".github/workflows/ci.yml": WF,
                      ".slop-dr/config.json": json.dumps(cfg)})
    return {k["id"]: k for k in audit.run_audit(repo, write=False)["components"][0]["checks"]}


class ExtensionlessScriptTest(unittest.TestCase):
    def test_a_shell_script_without_extension_is_followed(self):
        k = checks("#!/bin/sh -e\nset -x\nmypy src\nruff check src\n")
        self.assertEqual(k["l2.linter_in_ci"]["result"], "pass", k["l2.linter_in_ci"])
        self.assertEqual(k["l2.typechecker_in_ci"]["result"], "pass")

    def test_no_shebang_is_run_by_the_shell(self):
        self.assertEqual(checks("ruff check src\n")["l2.linter_in_ci"]["result"], "pass")

    def test_a_python_shebang_is_not_read_as_shell(self):
        self.assertNotEqual(checks("#!/usr/bin/env python3\nimport os\nos.system('echo ruff')\n")
                            ["l2.linter_in_ci"]["result"], "pass")




class PrefixVariableTest(unittest.TestCase):
    def test_a_path_prefix_variable_glued_to_the_program_is_dropped(self):
        k = checks('#!/bin/sh -e\nexport PREFIX=""\n${PREFIX}ruff check src\n$PREFIX mypy src\n')
        self.assertEqual(k["l2.linter_in_ci"]["result"], "pass", k["l2.linter_in_ci"])

    def test_a_bare_variable_is_still_unknown_to_the_audit(self):
        self.assertNotEqual(checks("#!/bin/sh\n$LINTER src\n")["l2.linter_in_ci"]["result"], "pass")


if __name__ == "__main__":
    unittest.main()
