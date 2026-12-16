"""A run that only asks for the version pins no command's output."""
import unittest

from slopdr import assets

TEST = '''import subprocess, sys, unittest
from app import VERSION

class T(unittest.TestCase):
    def test_run(self):
        r = subprocess.run([sys.executable, "cli.py", {args}], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.strip(), {want})
'''


class VersionRunTest(unittest.TestCase):
    def pinned(self, args, want):
        return assets._py_facts(TEST.format(args=args, want=want))[5]

    def test_a_version_run_pins_nothing(self):
        for args in ('"--version"', '"-V"', '"version"'):
            self.assertFalse(self.pinned(args, "VERSION"), args)

    def test_a_command_run_compared_exactly_still_pins(self):
        self.assertTrue(self.pinned('"report", "--days", "1"', '"ok"'))
        self.assertTrue(self.pinned('"report"', "VERSION"))


if __name__ == "__main__":
    unittest.main()
