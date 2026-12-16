"""Under ESLint or Oxlint a rule-content check the audit found nothing for is unknown and can be declared."""
import json
import unittest

from slopdr import audit
from tests.helpers import make_repo

RULES = ("l1.banned_api_list", "l1.boundaries_declared", "l2.custom_rules_present")
WORKFLOW = "on: pull_request\njobs:\n  lint:\n    runs-on: ubuntu-latest\n    steps:\n      - run: npx eslint .\n"


def results(repo):
    return {k["id"]: k for c in audit.run_audit(repo, write=False)["components"] for k in c["checks"]}


def repo_with(files, declared=None):
    comp = {"name": "web", "stack": files.pop("stack", "typescript"), "paths": ["**"]}
    if declared:
        comp["declared"] = declared
    return make_repo({".slop-dr/config.json": json.dumps({"version": 1, "components": [comp]}), **files}, git=False)


ESLINT = {"package.json": json.dumps({"devDependencies": {"eslint": "^9"}}),
          "eslint.config.js": "import shared from '@acme/lint';\nexport default [...shared];\n",
          "src/a.ts": "export const a = 1;\n", ".github/workflows/ci.yml": WORKFLOW}


class RuleChecksTest(unittest.TestCase):
    def test_eslint_with_no_rule_found_is_unknown(self):
        got = results(repo_with(dict(ESLINT)))
        for cid in RULES:
            self.assertEqual(got[cid]["result"], "unknown", cid)
            self.assertIn("needs a read", got[cid]["detail"])
            self.assertIn("declared", got[cid]["remedy"])

    def test_a_rule_the_audit_reads_still_passes(self):
        files = dict(ESLINT)
        files["eslint.config.js"] = ("export default [{rules: {'no-restricted-imports': ['error', "
                                     "{paths: ['lodash']}]}}];\n")
        got = results(repo_with(files))
        self.assertEqual(got["l1.banned_api_list"]["result"], "pass")
        self.assertEqual(got["l2.custom_rules_present"]["result"], "unknown")

    def test_no_linter_stays_a_fail(self):
        got = results(repo_with({"package.json": "{}", "src/a.ts": "export const a = 1;\n"}))
        self.assertEqual(got["l1.banned_api_list"]["result"], "fail")
        self.assertEqual(got["l2.custom_rules_present"]["result"], "fail")

    def test_ruff_stays_a_fail(self):
        got = results(repo_with({"stack": "python", "pyproject.toml": "[tool.ruff.lint]\nselect = ['E']\n",
                                 "pkg/a.py": "x = 1\n"}))
        self.assertEqual(got["l1.banned_api_list"]["result"], "fail")
        self.assertEqual(got["l2.custom_rules_present"]["result"], "fail")

    def test_a_declaration_settles_it(self):
        decl = {"result": "fail", "by": "agent", "date": "2026-11-26",
                "evidence": "eslint.config.js:1 `@acme/lint` holds published presets only"}
        got = results(repo_with(dict(ESLINT), {"l1.banned_api_list": decl}))
        self.assertEqual(got["l1.banned_api_list"]["result"], "fail")
        self.assertIn("declared", got["l1.banned_api_list"]["detail"])
        self.assertEqual(got["l1.boundaries_declared"]["result"], "unknown")


if __name__ == "__main__":
    unittest.main()
