"""Findings scope and wording (invented repos)."""
import unittest

from tests.test_heldout8_report import PY, PYPROJECT, suppressions
from tests.test_runners_tools import ci, run


class NegatedPerFileIgnoreTest(unittest.TestCase):
    """RUF100 off by a negated per-file-ignores glob; no "already fails CI" where it is off."""

    def toml(self, glob):
        return PYPROJECT + f'\n[tool.ruff.lint.per-file-ignores]\n"{glob}" = ["RUF100"]\n'

    def test_negated_glob_reads_as_outside(self):
        text = suppressions({**PY, "pyproject.toml": self.toml("!app/**.py")})
        self.assertIn("stale noqa comments already fail CI (ruff RUF100) except in files outside app/**.py", text)

    def test_no_except_when_no_noqa_file_is_off(self):
        text = suppressions({**PY, "pyproject.toml": self.toml("docs/**.py")})
        self.assertIn("stale noqa comments already fail CI (ruff RUF100);", text + ";")

    def test_no_claim_when_every_noqa_file_is_off(self):
        for glob in ("!lib/**.py", "**/*.py", "*.py"):
            text = suppressions({**PY, "pyproject.toml": self.toml(glob)})
            self.assertNotIn("stale noqa", text, glob)
            self.assertIn("stale type-ignore", text)  # mypy still polices


class TestsOnlyTypecheckTest(unittest.TestCase):
    """pyright through a pre-commit hook running `make typecheck`, config including only tests/."""

    HOOK = ("repos:\n- repo: local\n  hooks:\n  - id: typecheck\n    name: typecheck\n    entry: make\n"
            "    args: [typecheck]\n    types: [python]\n    language: system\n    pass_filenames: false\n")

    def found(self, include):
        files = {"pyproject.toml": f'[project]\nname = "a"\n[tool.pyright]\ninclude = {include}\n',
                 ".pre-commit-config.yaml": self.HOOK, "Makefile": "typecheck:\n\tpyright\n",
                 ".github/workflows/ci.yml": ci("pre-commit run --all-files"),
                 **{f"scripts/s{i}.py": "x = 1\n" for i in range(3)}, "tests/test_a.py": "def test_a():\n    pass\n"}
        got = run(files, [{"name": "root", "paths": ["**"], "stack": "python"}])
        k = {k["id"]: k for c in got["components"] for k in c["checks"]}["l2.typechecker_in_ci"]
        return k, [f["text"] for f in got["findings"] if f["kind"] == "partial_scope"]

    def test_tests_only_include_is_partial(self):
        k, found = self.found('["tests"]')
        self.assertEqual(k["result"], "pass")  # it does check the tests
        self.assertEqual(found, ["root: pyright in CI covers 0 of 3 source files"])

    def test_whole_include_is_not(self):
        self.assertEqual(self.found('["scripts", "tests"]')[1], [])


SOFT_JOB = """  advisories:
    runs-on: x
    continue-on-error: true
    strategy:
      matrix:
        checks: [advisories]
    steps:
      - uses: EmbarkStudios/cargo-deny-action@v2
        with:
          command: check ${{ matrix.checks }}
"""
GATE_JOB = SOFT_JOB.replace("advisories:\n", "deny:\n").replace("    continue-on-error: true\n", "").replace(
    "[advisories]", "[bans licenses]")


class SoftSecurityScopeTest(unittest.TestCase):
    """cargo-deny cannot fail only for the matrix values that are continue-on-error."""

    def text(self, jobs):
        from tests.test_0250_findings import not_in_ci
        files = {"Cargo.toml": '[package]\nname = "m"\n', "src/lib.rs": "pub fn a() {}\n", "deny.toml": "",
                 ".github/workflows/ci.yml": "on: [pull_request]\njobs:\n" + jobs}
        found = not_in_ci(files, "cargo-deny")
        self.assertEqual(len(found), 1, found)
        return found[0]["text"]

    def test_a_gating_job_scopes_it(self):
        text = self.text(SOFT_JOB + GATE_JOB)
        self.assertIn("cargo-deny runs in CI but cannot fail for checks advisories: job advisories", text)
        self.assertIn("; job deny (bans licenses) gates", text)

    def test_matrix_expression_scopes_it(self):
        from tests.test_0250_findings import DENY
        text = self.text(DENY.split("jobs:\n", 1)[1])
        self.assertIn("cannot fail for checks advisories: job deny-check", text)
        self.assertIn("; bans gates", text)

    def test_alone_it_is_whole(self):
        self.assertIn("cargo-deny runs in CI but cannot fail: job advisories", self.text(SOFT_JOB))


if __name__ == "__main__":
    unittest.main()
