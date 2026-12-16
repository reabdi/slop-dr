"""An ESLint boundary rule switched off ("off" or 0) is no boundary check."""
import unittest

from adapters.stacks.typescript.adapter import facts
from tests.helpers import make_repo

ROOT = {"name": "root", "paths": ["**"]}


def boundaries(rule_value):
    repo = make_repo({"tsconfig.json": "{}",
                      "eslint.config.js": f'export default [{{rules: {{"import/no-restricted-paths": {rule_value}}}}}];\n'},
                     git=False)
    return facts(repo, ["eslint.config.js", "tsconfig.json"], ROOT)["boundaries"]


class RuleOffTest(unittest.TestCase):
    def test_off_is_no_boundary(self):
        self.assertFalse(boundaries('"off"'))
        self.assertFalse(boundaries("0"))
        self.assertFalse(boundaries('[0]'))

    def test_on_is_a_boundary(self):
        self.assertTrue(boundaries('"error"'))
        self.assertTrue(boundaries('["warn", {zones: []}]'))


if __name__ == "__main__":
    unittest.main()
