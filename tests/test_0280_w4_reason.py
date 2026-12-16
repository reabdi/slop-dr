"""A could-not-tell reason never names shell plumbing (invented commands)."""
import unittest

from slopdr.adapters import opaque_reason


class PlumbingReasonTest(unittest.TestCase):
    def test_plumbing_is_skipped(self):
        opaque = [("t.yml", 'Add-Content -Path C:\\hosts -Value "1.2.3.4 a.test"', 0), ("t.yml", "echo tests", 0),
                  ("t.yml", "export CI=1", 0), ("t.yml", "cat tests/x.txt", 0), ("t.yml", "./run-suite", 0)]
        self.assertEqual(opaque_reason(opaque, "tests"),
                         "CI runs commands the audit cannot read, which could run the tests (t.yml: `./run-suite`)")

    def test_only_plumbing_names_no_command(self):
        got = opaque_reason([("t.yml", 'Add-Content -Path C:\\hosts -Value "x"', 0)], "tests")
        self.assertNotIn("Add-Content", got)
        self.assertIn("setup", got)

    def test_a_tool_named_like_plumbing_is_kept(self):
        self.assertIn("catalyst-test", opaque_reason([("t.yml", "catalyst-test run", 0)], "tests"))


if __name__ == "__main__":
    unittest.main()
