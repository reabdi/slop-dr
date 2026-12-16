"""Checks that need A2's adapters.patch and audit.patch. Add as
tests/test_0320_a2_patch.py once both are applied."""
import unittest

from tests.test_0320_a2 import TS_COMP, dts_repo
from tests.test_closed_world import checks, job


class DtsCreditTest(unittest.TestCase):
    """A dts build under an unread base is no pass; under a plain config it still type-checks."""

    def test_unread_base_makes_in_ci_unknown(self):
        got = checks(dts_repo({"extends": "@acme/tsconfig/shared"}), comps=TS_COMP)
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "unknown", got["l2.typechecker_in_ci"]["detail"])

    def test_isolated_declarations_fails(self):
        got = checks(dts_repo({"compilerOptions": {"isolatedDeclarations": True}}), comps=TS_COMP)
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "fail")

    def test_plain_config_passes(self):
        got = checks(dts_repo({"compilerOptions": {"strict": True}}), comps=TS_COMP)
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass")


class GoUntestedTest(unittest.TestCase):
    """A Go component with code and no _test.go is a verify fail, not unknown."""

    def test_go_no_tests_fails(self):
        files = {"go.mod": "module example.com/m\n\ngo 1.22\n", "main.go": "package main\n",
                 ".github/workflows/ci.yml": job("./scripts/opaque-thing")}
        got = checks(files, comps=[{"name": "root", "stack": "go", "paths": ["*.go", "go.mod"]}])
        self.assertEqual(got["l3.verify_in_ci"]["result"], "fail", got["l3.verify_in_ci"]["detail"])


if __name__ == "__main__":
    unittest.main()
