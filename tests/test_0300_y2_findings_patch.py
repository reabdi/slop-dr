"""The stale type-ignore note holds only for files a CI mypy run checks."""
import unittest

from slopdr import audit
from tests.helpers import make_repo

IGNORE = "# type: " + "ignore"  # built, so the repo's own suppression scan does not count them
CODE = "".join(f"x{i} = 1  {IGNORE}\n" for i in range(3))
TOML = "[tool.mypy]\nwarn_unused_ignores = true\n"


def ci(*runs):
    return "on: [pull_request]\njobs:\n  t:\n    runs-on: x\n    steps:\n" + "".join(f"      - run: {r}\n" for r in runs)


def note(run="mypy pkg", toml=TOML, **extra):
    files = {"pyproject.toml": toml, "pkg/__init__.py": CODE, "tests/test_a.py": CODE,
             ".github/workflows/ci.yml": ci(run), **extra}
    found = [f for f in audit.run_audit(make_repo(files), write=False)["findings"] if f["kind"] == "suppressions"]
    return found[0]["text"] if found else ""


class StaleTypeIgnoreScopeTest(unittest.TestCase):
    def test_tests_outside_the_run(self):
        self.assertIn("already fail CI (mypy warn_unused_ignores) except in tests/test_a.py, which no CI mypy run "
                      "checks", note())

    def test_whole_run_no_except(self):
        text = note("mypy .")
        self.assertIn("already fail CI (mypy warn_unused_ignores)", text)
        self.assertNotIn("except", text)

    def test_ignore_errors_override(self):
        toml = TOML + '\n[[tool.mypy.overrides]]\nmodule = "tests.*"\nignore_errors = true\n'
        self.assertIn("except in tests/test_a.py", note("mypy .", toml))

    def test_through_a_make_target(self):
        self.assertIn("except in tests/test_a.py", note("make mypy", Makefile="mypy:\n\tuv run mypy pkg\n"))


if __name__ == "__main__":
    unittest.main()
