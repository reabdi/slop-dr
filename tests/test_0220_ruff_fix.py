"""ruff `fix = true` in CI."""
import unittest


class RuffFixTrueTest(unittest.TestCase):
    """`fix = true` makes `ruff check` in CI fix what it can and pass, so fixable rules never fail it."""
    def suppressions(self, cmd, fix="fix = true\n"):
        from tests.test_heldout8_report import PY, PYPROJECT, WORKFLOW, suppressions
        return suppressions({**PY, "pyproject.toml": PYPROJECT.replace("[tool.ruff.lint]", f"[tool.ruff]\n{fix}"
                                                                       "[tool.ruff.lint]"),
                             ".github/workflows/ci.yml": WORKFLOW.replace("ruff check .", cmd)})

    def test_fix_true_is_no_stale_noqa_gate(self):
        self.assertNotIn("RUF100", self.suppressions("ruff check ."))

    def test_no_fix_flag_keeps_it(self):
        self.assertIn("(ruff RUF100)", self.suppressions("ruff check --no-fix ."))
        self.assertIn("(ruff RUF100)", self.suppressions("ruff check --exit-non-zero-on-fix ."))

    def test_fix_flag_alone_is_no_gate_either(self):
        self.assertNotIn("RUF100", self.suppressions("ruff check --fix .", fix=""))

    def test_lint_still_passes_and_says_so(self):
        from tests.test_heldout_h3 import CI, checks, comp
        got = checks({"pyproject.toml": "[tool.ruff]\nfix = true\n", "pkg/a.py": "x = 1\n",
                      ".github/workflows/ci.yml": CI + "      - run: ruff check pkg\n"}, comp("pkg/**"))
        self.assertEqual(got["l2.linter_in_ci"][0], "pass")
        self.assertIn("fixable violations never fail it", got["l2.linter_in_ci"][1])



if __name__ == "__main__":
    unittest.main()
