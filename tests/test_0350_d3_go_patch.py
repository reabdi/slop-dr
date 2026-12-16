"""An inert nolint is cited at its own
file and line; a double-quoted golangci-lint path pattern is unescaped."""
import unittest

from tests.test_0350_d3 import GO, GO_FILES, kinds
from tests.test_runners_tools import run


class GoPatchTest(unittest.TestCase):
    def test_inert_nolint_cites_its_line(self):
        files = {**GO_FILES, ".golangci.yml": 'version: "2"\nlinters:\n  enable:\n    - govet\n',
                 "a/a.go": "package a\n\n// x\n//nolint:lll // long\nvar A = 1 //nolint:govet\nvar B = 1 //nolint:govet\n"
                           "var C = 1 //nolint:govet\n"}
        got = kinds(run(files, GO), "weakened_gate")  # its own finding, ranked with weakened gates
        self.assertTrue(got)
        self.assertIn("1 nolint comment names only linters", got[0]["text"])
        self.assertIn("so it silences nothing", got[0]["text"])
        self.assertEqual(got[0]["evidence"], "a/a.go:4")

    def test_double_quoted_exclusion_is_unescaped(self):
        cfg = ('version: "2"\nlinters:\n  enable:\n    - paralleltest\n  exclusions:\n    paths:\n'
               '      - ".*\\\\_test\\\\.go$"\n')
        got = kinds(run({**GO_FILES, ".golangci.yml": cfg}, GO), "inert_linter")
        self.assertEqual(len(got), 1, got)


if __name__ == "__main__":
    unittest.main()
