"""A workflow run only on pushed tags gates no change, so it credits no in-CI check."""
import unittest

from tests.test_heldout_h3 import checks, comp

TSC = {"package.json": '{"scripts": {"typecheck": "tsc --noEmit"}}', "tsconfig.json": '{"compilerOptions": {}}',
       "src/a.ts": "export const a = 1\n"}
TAGS = "on:\n  push:\n    tags:\n      - \"v*\"\njobs:\n  a:\n    runs-on: x\n    steps:\n      - run: npx tsc --noEmit\n"
BOTH = ("on:\n  push:\n    branches: [main]\n    tags:\n      - \"v*\"\njobs:\n  a:\n    runs-on: x\n    steps:\n"
        "      - run: npx tsc --noEmit\n")


class TagOnlyTest(unittest.TestCase):
    def typechecker_in_ci(self, wf):
        return checks({**TSC, ".github/workflows/w.yml": wf}, comp("src/**", stack="typescript"),
                      stack="typescript")["l2.typechecker_in_ci"]

    def test_a_tag_only_workflow_credits_nothing(self):
        self.assertNotEqual(self.typechecker_in_ci(TAGS)[0], "pass")

    def test_branches_and_tags_still_gate(self):
        self.assertEqual(self.typechecker_in_ci(BOTH)[0], "pass")


if __name__ == "__main__":
    unittest.main()
