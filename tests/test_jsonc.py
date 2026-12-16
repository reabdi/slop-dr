import unittest

from slopdr import jsonc


class JsoncTest(unittest.TestCase):
    def test_jsonc_comments_and_trailing_commas(self):
        text = '{\n // c\n "a": "http://x", /* b */ "b": [1, 2,],\n}'
        self.assertEqual(jsonc.loads(text), {"a": "http://x", "b": [1, 2]})


if __name__ == "__main__":
    unittest.main()
