""""Could not tell" folds the three rule checks into one line when the same components wait on
them. Needs B1's audit.patch. Add as tests/test_0330_b1_patch.py once it is applied."""
import json
import unittest

from slopdr import audit
from tests.helpers import make_repo
from tests.test_closed_world import job

IDS = ("l1.banned_api_list", "l1.boundaries_declared", "l2.custom_rules_present")


def could_not_tell(files, comps):
    cfg = {"version": 1, "components": [dict(c, kind="library", stack="typescript") for c in comps]}
    repo = make_repo({".slop-dr/config.json": json.dumps(cfg), **files})
    text = audit._markdown(audit.run_audit(repo, write=False), "")
    section = text.split("## Could not tell", 1)[1].split("\n## ", 1)[0]
    return [line for line in section.splitlines() if line.startswith("- ")]


def repo(config, names=("a", "b")):
    files = {"package.json": json.dumps({"name": "r", "workspaces": ["packages/*"], "scripts": {"lint": "eslint ."},
                                         "devDependencies": {"eslint": "^9"}}),
             "eslint.config.mjs": config, ".github/workflows/ci.yml": job("npm ci", "npm run lint")}
    for n in names:
        files[f"packages/{n}/package.json"] = json.dumps({"name": f"@acme/{n}"})
        files[f"packages/{n}/src/index.ts"] = "export const a = 1\n"
    return files, [{"name": n, "paths": [f"packages/{n}/**"]} for n in names]


class FoldedRuleChecksTest(unittest.TestCase):
    def test_same_components_fold_into_one_line(self):
        lines = could_not_tell(*repo("import shared from '@acme/eslint-config'\nexport default [...shared]\n"))
        rule = [line for line in lines if any(cid in line for cid in IDS)]
        self.assertEqual(len(rule), 1, lines)
        self.assertTrue(rule[0].startswith("- **a**, **b** `l1.banned_api_list`, `l1.boundaries_declared`, "
                                           "`l2.custom_rules_present`: "), rule[0])
        self.assertIn("a banned-API list, an import boundary or project-specific rules", rule[0])
        self.assertEqual(rule[0].count("**a**"), 1)

    def test_a_check_with_other_components_keeps_its_own_line(self):
        # b's files have a ban of their own: l1.banned_api_list is unknown for a alone
        config = ("export default [\n  { rules: { 'no-var': 'error' } },\n  { files: ['packages/b/**'], rules: { "
                  "'no-restricted-imports': ['error', { paths: [{ name: 'lodash', message: 'use es-toolkit' }] }] "
                  "} },\n]\n")
        lines = could_not_tell(*repo(config))
        banned = [line for line in lines if "`l1.banned_api_list`" in line]
        self.assertEqual(len(banned), 1, lines)
        self.assertTrue(banned[0].startswith("- **a** `l1.banned_api_list`: "), banned[0])
        folded = [line for line in lines if "`l1.boundaries_declared`" in line]
        self.assertEqual(len(folded), 1, lines)
        self.assertIn("**a**, **b** `l1.boundaries_declared`", folded[0])

    def test_other_reasons_keep_the_pair_form(self):
        same = {"CI runs x. Follow it.": [("a", "l2.linter_in_ci"), ("b", "l2.linter_in_ci")]}
        self.assertEqual(audit._could_not_tell(same),
                         ["- **a** `l2.linter_in_ci`, **b** `l2.linter_in_ci`: CI runs x. Follow it."])


if __name__ == "__main__":
    unittest.main()
