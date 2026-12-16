"""The speed-ups answer as the slow paths did. A test file the text prefilter passes over could not signal."""
import ast
import unittest

from slopdr import adapters, assets
from tests.helpers import make_repo


def scan(files: dict[str, str], asset: str) -> list[str]:
    return assets.scan(make_repo(files, git=False), sorted(files), asset)


class TextPrefilterTests(unittest.TestCase):
    def test_every_test_asset_has_needs(self):
        self.assertEqual(set(assets.NEEDS), assets.IN_TESTS)

    def test_signals_still_found(self):
        cases = {
            "property_tests": "from hypothesis import given\n@given(x=1)\ndef test_a(x):\n    pass\n",
            "contract_tests": "import jsonschema\ndef test_a():\n    jsonschema.validate({}, {})\n",
        }
        for asset, text in cases.items():
            self.assertEqual(scan({"tests/test_a.py": text}, asset), ["tests/test_a.py"], asset)

    def test_normalized_identifier_still_found(self):
        # the parser reads a fullwidth letter as its ASCII letter (NFKC): the module is `hypothesis`
        text = "from \uff48ypothesis import given\n@given(x=1)\ndef test_a(x):\n    pass\n"
        self.assertEqual(scan({"tests/test_a.py": text}, "property_tests"), ["tests/test_a.py"])

    def test_a_longer_word_is_not_the_name(self):
        self.assertEqual(scan({"tests/test_a.py": "impact = 1\ndef test_a():\n    pass\n"}, "contract_tests"), [])

    def test_js_signals_still_found(self):
        cases = {"property_tests": "import fc from 'fast-check'\nfc.assert(fc.property())\n",
                 "snapshot": "expect(x).toMatchSnapshot()\n",
                 "error_exit": "expect(r.exitCode).toBe(1)\n"}
        for asset, text in cases.items():
            self.assertEqual(scan({"src/a.test.ts": text}, asset), ["src/a.test.ts"], asset)


class EquivalenceTests(unittest.TestCase):
    def test_preorder_is_walk(self):
        tree = ast.parse("def test_a(x):\n    with f() as g:\n        assert g(x) == [1, {2: 3}]\nclass C:\n"
                         "    def test_b(self):\n        return lambda y: y\n")
        nodes, end = assets._preorder(tree)
        self.assertCountEqual(map(id, nodes), map(id, ast.walk(tree)))
        for i, n in enumerate(nodes):
            self.assertCountEqual(map(id, nodes[i:end[i]]), map(id, ast.walk(n)))

    def test_holds_is_under(self):
        for owned in ([], ["a/b/c.py", "d.py"]):
            holds = adapters._holds(owned)
            for p in (".", "a", "a/b", "a/b/c.py", "d.py", "d", "a/bb", "b", ""):
                self.assertEqual(holds(p), any(adapters._under(f, p) for f in owned), (owned, p))


if __name__ == "__main__":
    unittest.main()
