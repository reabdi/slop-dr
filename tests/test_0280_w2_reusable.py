import json
import unittest

from tests.test_runners_tools import checks_of, run

GO = {"go.mod": "module example.test/shop\n\ngo 1.23\n", "shop.go": "package shop\n",
      ".golangci.yml": 'version: "2"\nlinters:\n  enable:\n    - gosec\n'}
JS = {"package.json": json.dumps({"name": "shop", "scripts": {"lint": "eslint ."}, "devDependencies": {"eslint": "9.0.0"}}),
      "eslint.config.mjs": "export default [{ rules: { 'no-console': 'error' } }];\n", "lib/a.js": "module.exports = 1\n"}


def linter_in_ci(files, stack, with_):
    wf = ("on: [pull_request]\njobs:\n  lint:\n    uses: acme/meta/.github/workflows/lint.yml@main\n"
          "    permissions:\n      contents: read\n    with:\n" + "".join(f"      {k}: {v}\n" for k, v in with_.items()))
    got = checks_of(run({**files, ".github/workflows/ci.yml": wf},
                        [{"name": "shop", "stack": stack, "paths": ["**"]}]), "shop")
    return got["l2.linter_in_ci"]["result"]


class RemoteReusableInputsTest(unittest.TestCase):
    """Another repo's reusable workflow given an input naming a tool's config runs that tool."""

    def test_config_path_input_names_golangci(self):
        self.assertEqual(linter_in_ci(GO, "go", {"golangci_path": ".golangci.yml"}), "pass")

    def test_a_bare_lint_switch_credits_nothing(self):
        # the called workflow is never read: `lint: true` names no tool, so it is no evidence of one
        self.assertNotEqual(linter_in_ci(JS, "typescript", {"lint": "true"}), "pass")

    def test_lint_false_runs_nothing(self):
        self.assertNotEqual(linter_in_ci(JS, "typescript", {"lint": "false"}), "pass")

    def test_nested_module_is_not_reached(self):
        # the root's `golangci-lint run ./...` stops at examples/go.mod
        files = {**GO, "examples/go.mod": "module example.test/ex\n", "examples/main.go": "package main\n"}
        wf = ("on: [pull_request]\njobs:\n  lint:\n    uses: acme/meta/.github/workflows/lint.yml@main\n"
              "    with:\n      golangci_path: .golangci.yml\n")
        got = checks_of(run({**files, ".github/workflows/ci.yml": wf},
                            [{"name": "shop", "stack": "go", "paths": ["**"]},
                             {"name": "ex", "stack": "go", "paths": ["examples/**"]}]), "ex")
        self.assertNotEqual(got["l2.linter_in_ci"]["result"], "pass")

    def test_unrelated_input_runs_nothing(self):
        self.assertNotEqual(linter_in_ci(GO, "go", {"timeout": "10m"}), "pass")


if __name__ == "__main__":
    unittest.main()
