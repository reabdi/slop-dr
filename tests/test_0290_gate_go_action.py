"""golangci-lint-action run at the root lints the root's Go module only; a nested
module (a folder with its own go.mod) is not reached, for the linter nor for golangci-lint as the type check."""
import unittest

from tests.test_runners_tools import checks_of, run

WORKFLOW = ("on: [pull_request]\njobs:\n  lint:\n    runs-on: x\n    steps:\n      - uses: actions/checkout@v4\n"
            "      - uses: golangci/golangci-lint-action@v8\n")
FILES = {"go.mod": "module example.com/x\n", "x.go": "package x\n", ".golangci.yml": "version: \"2\"\n",
         "sub/go.mod": "module example.com/x/sub\n", "sub/sub.go": "package sub\n",
         ".github/workflows/ci.yml": WORKFLOW}
COMPS = [{"name": "root", "paths": ["**"], "stack": "go"}, {"name": "sub", "paths": ["sub/**"], "stack": "go"}]


class NestedModuleActionTest(unittest.TestCase):
    def test_root_action_does_not_reach_a_nested_module(self):
        got = run(FILES, COMPS)
        for check in ("l2.linter_in_ci", "l2.typechecker_in_ci"):
            self.assertNotEqual(checks_of(got, "sub")[check]["result"], "pass", check)
        self.assertEqual(checks_of(got, "root")["l2.linter_in_ci"]["result"], "pass")

    def test_an_action_run_in_the_nested_module_reaches_it(self):
        wf = WORKFLOW + "        with:\n          working-directory: sub\n"
        got = run({**FILES, ".github/workflows/ci.yml": wf}, COMPS)
        self.assertEqual(checks_of(got, "sub")["l2.linter_in_ci"]["result"], "pass")


if __name__ == "__main__":
    unittest.main()
