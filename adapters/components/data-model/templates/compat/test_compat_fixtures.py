"""Every committed sample of data in an older shape still loads, and loads as the value it should.

One JSON file per shape in the compat folder (verify.compat_dir), each {"shape", "stored", "loads_as"}: "shape" says
in words which version it is, "stored" is the data as that version wrote it, "loads_as" is what loading it must give
today. Values are invented, never copied from real records. Replace store.codec.load_order with the repo's own loader.
"""
import json
import unittest
from pathlib import Path

from store.codec import load_order

COMPAT = Path(__file__).parent / "compat"


class CompatFixtures(unittest.TestCase):
    def test_every_fixture_loads_as_it_should(self):
        fixtures = sorted(COMPAT.glob("*.json"))
        self.assertTrue(fixtures, f"no compat fixtures in {COMPAT}")
        for path in fixtures:
            with self.subTest(fixture=path.name):
                fixture = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(load_order(fixture["stored"]), fixture["loads_as"])


if __name__ == "__main__":
    unittest.main()
