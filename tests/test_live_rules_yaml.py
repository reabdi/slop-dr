"""Restricted-* rules in a YAML ESLint config count only with a live entry, as in JSON and JS configs."""
import unittest

from adapters.stacks.typescript.adapter import _live_rules

BLOCK = """rules:
  no-restricted-globals:
    - error
    - name: Buffer
      message: use node:buffer
  eqeqeq: error
"""


class YamlLiveRulesTest(unittest.TestCase):
    def test_block_list_with_an_entry_is_live(self):
        self.assertEqual(_live_rules(BLOCK), {"no-restricted-globals"})

    def test_flow_list_with_an_entry_is_live(self):
        self.assertEqual(_live_rules("rules:\n  no-restricted-imports: [error, lodash]\n"), {"no-restricted-imports"})

    def test_severity_only_or_off_is_not(self):
        self.assertEqual(_live_rules("rules:\n  no-restricted-syntax: error\n"), set())
        self.assertEqual(_live_rules("rules:\n  no-restricted-syntax:\n    - off\n    - WithStatement\n"), set())
        self.assertEqual(_live_rules("rules:\n  no-restricted-syntax:\n    - error\n    # - WithStatement\n"), set())


if __name__ == "__main__":
    unittest.main()
