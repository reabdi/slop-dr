"""User rulings of 2026-11-27 (invented repos)."""
import json
import unittest

from slopdr import audit
from tests.helpers import make_repo
from tests.test_runners_tools import checks_of, facts_of, run

APP = [{"name": "app", "stack": "python", "paths": ["app/**"]}]
SRC = {"name": "web", "paths": ["src/**"]}


class DefaultReportTest(unittest.TestCase):
    """The level table, adoption steps, review-process checks and metrics are behind --full."""

    def setUp(self):
        self.repo = make_repo({"app/a.py": "x = 1\n", "pyproject.toml": "[project]\nname = 'a'\n"})

    def test_default_report(self):
        md = audit.dry_run(self.repo)
        heads = [line for line in md.splitlines() if line.startswith("## ")]
        for gone in ("## Guardrails", f"## {audit.LEVEL_STEPS}", "## Metrics", f"## {audit.ADOPTING}",
                     "## Review process (observed)", "## Judgement findings"):
            self.assertNotIn(gone, heads)
        self.assertIn("## Top gaps", heads)
        self.assertTrue(md.rstrip().splitlines()[-1].startswith("Not shown: the Guardrails table"))
        self.assertNotIn("\n\n\n", md)

    def test_full_and_json_keep_everything(self):
        md = audit.dry_run(self.repo, full=True)
        for shown in ("## Guardrails", "## Metrics", "## Judgement findings"):
            self.assertIn(shown, md)
        self.assertNotIn("Not shown:", md)
        audit.run_audit(self.repo)
        data = json.loads((self.repo / ".slop-dr/audit.json").read_text())
        self.assertIn("levels", data["components"][0])
        self.assertIn("suppressions", data["metrics"])

    def test_a_recorded_judgement_still_shows(self):
        (self.repo / ".slop-dr").mkdir()
        (self.repo / ".slop-dr/judgement.md").write_text("- Judgement: app, `a.py`: two ways to do it.\n")
        audit.run_audit(self.repo)
        self.assertIn("## Judgement findings", (self.repo / ".slop-dr/audit.md").read_text())


class SelectorNamesAnApiTest(unittest.TestCase):
    """`no-restricted-syntax` is a banned-API list only when a selector names an API."""

    def facts(self, entries, oxlint=False):
        if oxlint:
            files = {".oxlintrc.json": json.dumps({"rules": {"no-restricted-syntax": ["error", *entries]}})}
        else:
            files = {"eslint.config.js": "export default [{rules: {'no-restricted-syntax': ['error', "
                                         + ", ".join(entries) + "]}}];\n"}
        return facts_of("typescript", {**files, "src/a.ts": "x\n"}, SRC)

    def test_named_api_counts(self):
        for sel in ("CallExpression[callee.name='fetch']", "MemberExpression[object.name='process'][property.name='env']",
                    "ImportDeclaration[source.value='lodash']", "NewExpression[callee.name='Date']",
                    "ForInStatement, CallExpression[callee.name=/^eval$/]", "ImportExpression > Literal[value='ioredis']"):
            self.assertTrue(self.facts([json.dumps({"selector": sel})])["banned_api"], sel)
            self.assertTrue(self.facts([{"selector": sel, "message": "m"}], oxlint=True)["banned_api"], sel)

    def test_syntax_forms_do_not(self):
        for sel in ("ForInStatement", "TSEnumDeclaration", "LabeledStatement", "WithStatement", "SequenceExpression",
                    "*", "CallExpression[callee.object.name='helper'] > ObjectExpression:not(:has(SpreadElement))",
                    "CallExpression:not([callee.name='ok'])"):
            got = self.facts([json.dumps(sel)])
            self.assertFalse(got["banned_api"], sel)
            self.assertNotIn("l1.banned_api_list", got["config_unknown"], sel)
            self.assertTrue(got["custom_rules"], sel)
            self.assertFalse(self.facts([sel], oxlint=True)["banned_api"], sel)

    def test_unreadable_selector_is_unknown(self):
        for entry in ("...shared", "{selector: SELECTOR, message: 'm'}", "`${prefix}Statement`"):
            got = self.facts([entry])
            self.assertFalse(got["banned_api"], entry)
            self.assertIn("cannot read", got["config_unknown"]["l1.banned_api_list"], entry)

    def test_a_spread_of_a_local_array_is_read(self):
        for sel, banned in (("CallExpression[callee.name='fetch']", True), ("ForInStatement", False)):
            config = (f"const bans = [{{selector: {json.dumps(sel)}}}];\n"
                      "export default [{rules: {'no-restricted-syntax': ['error', ...bans]}}];\n")
            got = facts_of("typescript", {"eslint.config.js": config, "src/a.ts": "x\n"}, SRC)
            self.assertEqual(got["banned_api"], banned, sel)
            self.assertNotIn("l1.banned_api_list", got["config_unknown"])

    def test_a_name_bound_to_an_entry_is_read(self):
        for value, banned in (("{selector: 'TSEnumDeclaration[const=true]'}", False),
                              ("{selector: [`JSXAttribute[name.name=${names}]`, 'X > Literal'].join(', ')}", True)):
            config = (f"const ban = {value};\n"
                      "export default [{rules: {'no-restricted-syntax': ['error', ban]}}];\n")
            got = facts_of("typescript", {"eslint.config.js": config, "src/a.ts": "x\n"}, SRC)
            self.assertEqual(got["banned_api"], banned, value)
            self.assertNotIn("l1.banned_api_list", got["config_unknown"])

    def test_yaml_config(self):
        for sel, banned in (("CallExpression[callee.name='fetch']", True), ("ForInStatement", False)):
            text = f"rules:\n  no-restricted-syntax:\n    - error\n    - selector: \"{sel}\"\n      message: m\n"
            got = facts_of("typescript", {".eslintrc.yml": text, "src/a.ts": "x\n"}, SRC)
            self.assertEqual(got["banned_api"], banned, sel)


def pr(paths, *commands):
    steps = "".join(f"      - run: {c}\n" for c in commands)
    return ("on:\n  pull_request:\n    paths:\n" + "".join(f"      - '{p}'\n" for p in paths)
            + "jobs:\n  check:\n    runs-on: ubuntu-latest\n    steps:\n" + steps)


PY = {"pyproject.toml": "[project]\nname = 'a'\n[tool.ruff]\n", "app/a.py": "x = 1\n",
      "app/test_a.py": "def test_a():\n    assert True\n"}


class PathsFilterTest(unittest.TestCase):
    """A pull request workflow's `paths:` filter backs a component only when it matches one of its
    files; one that matches none says CI skips the run."""

    def test_a_filter_matching_the_component_backs_a_pass(self):
        got = checks_of(run({**PY, ".github/workflows/t.yml": pr(["app/**"], "ruff check .", "pytest app")}, APP),
                        "app")
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass")
        self.assertEqual(got["l3.verify_in_ci"]["result"], "pass")

    def test_a_filter_matching_none_says_ci_skips_it(self):
        got = checks_of(run({**PY, ".github/workflows/t.yml": pr(["web/**"], "ruff check .", "pytest app")}, APP),
                        "app")
        for cid in ("l2.linter_in_ci", "l3.verify_in_ci"):
            self.assertEqual(got[cid]["result"], "fail", cid)
            self.assertIn("CI skips `t.yml: ", got[cid]["detail"], cid)
            self.assertIn("when only this component's files change", got[cid]["detail"], cid)

    def test_through_a_called_workflow(self):
        called = ("on:\n  workflow_call:\njobs:\n  check:\n    runs-on: ubuntu-latest\n    steps:\n"
                  "      - run: pytest app\n")
        caller = ("on:\n  pull_request:\n    paths: ['web/**']\njobs:\n  call:\n"
                  "    uses: ./.github/workflows/tests.yml\n")
        got = checks_of(run({**PY, ".github/workflows/tests.yml": called, ".github/workflows/pr.yml": caller}, APP),
                        "app")["l3.verify_in_ci"]
        self.assertEqual(got["result"], "fail")
        self.assertIn("CI skips `tests.yml: pytest", got["detail"])


if __name__ == "__main__":
    unittest.main()
