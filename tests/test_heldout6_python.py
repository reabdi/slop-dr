"""Python: ruff per-file-ignores, mypy hook path scope, switched-off type checkers,
pre-commit.ci and hook scope, `.pyi` stubs."""
import json
import unittest

from slopdr.adapters import ADAPTERS_ROOT
from tests.test_heldout_h3 import CI, checks, comp

BANNED = '"rich".msg = "use rich_utils"\n'


def ruff(section: str, ignores: str, table: str = "tool.ruff.lint") -> dict:
    return {"pyproject.toml": f"[{table}]\nselect = [\"TID\"]\n[{table}.flake8-tidy-imports.banned-api]\n{BANNED}"
                              f"[{section}]\n{ignores}",
            "pkg/a.py": "x\n", "docs_src/a.py": "x\n", "docs_src/sub/b.py": "x\n"}


class RuffPerFileIgnoresTest(unittest.TestCase):
    def assert_credit(self, files, path, expected):
        got = checks(files, comp(path))
        for cid in ("l1.banned_api_list", "l2.custom_rules_present"):
            self.assertEqual(got[cid][0], expected, (path, cid))

    def test_an_ignore_of_the_tid_family_over_every_file_takes_the_credit_away(self):
        for section, table in (("tool.ruff.lint.per-file-ignores", "tool.ruff.lint"),
                               ("tool.ruff.lint.extend-per-file-ignores", "tool.ruff.lint"),
                               ("tool.ruff.per-file-ignores", "tool.ruff"),
                               ("tool.ruff.extend-per-file-ignores", "tool.ruff.lint")):
            for code in ("TID", "TID251", "TID2", "ALL"):
                files = ruff(section, f'"docs_src/*" = ["{code}"]\n', table)
                self.assert_credit(files, "docs_src/**", "fail")
                self.assert_credit(files, "pkg/**", "pass")

    def test_other_codes_or_part_of_the_files_keep_the_credit(self):
        for ignores in ('"docs_src/*" = ["TID253", "B006"]\n', '"docs_src/sub/*" = ["TID"]\n',
                        '"!docs_src/*" = ["TID"]\n'):
            self.assert_credit(ruff("tool.ruff.lint.per-file-ignores", ignores), "docs_src/**", "pass")

    def test_a_basename_pattern_and_ruff_toml(self):
        files = {"ruff.toml": f"[lint]\nselect = [\"TID\"]\n[lint.flake8-tidy-imports.banned-api]\n{BANNED}[lint.per-file-ignores]\n"
                              '"*.py" = ["TID"]\n', "pkg/a.py": "x\n"}
        self.assert_credit(files, "pkg/**", "fail")
        # patterns are relative to the config's directory
        files = {"svc/pyproject.toml": ruff("tool.ruff.lint.per-file-ignores", '"docs_src/*" = ["TID"]\n')
                 ["pyproject.toml"], "svc/docs_src/a.py": "x\n", "svc/pkg/a.py": "x\n"}
        self.assert_credit(files, "svc/docs_src/**", "fail")
        self.assert_credit(files, "svc/pkg/**", "pass")


LOCAL_MYPY = ("repos:\n-   repo: local\n    hooks:\n      - id: local-mypy\n        name: mypy check\n"
              "        entry: uv run mypy typer\n        language: unsupported\n        pass_filenames: false\n")


class MypyHookScopeTest(unittest.TestCase):
    def in_ci(self, hooks, path):
        files = {"pyproject.toml": "[tool.mypy]\nstrict = true\n", "typer/a.py": "x\n", "docs_src/b.py": "x\n",
                 ".pre-commit-config.yaml": hooks, ".github/workflows/ci.yml": CI + "      - run: prek run\n"}
        return checks(files, comp(path))["l2.typechecker_in_ci"][0]

    def test_a_hook_that_runs_mypy_on_paths_reaches_only_those(self):
        self.assertEqual(self.in_ci(LOCAL_MYPY, "typer/**"), "pass")
        self.assertEqual(self.in_ci(LOCAL_MYPY, "docs_src/**"), "fail")

    def test_a_hook_given_the_changed_files_reaches_every_component(self):
        hooks = LOCAL_MYPY.replace("        pass_filenames: false\n", "")
        self.assertEqual(self.in_ci(hooks, "docs_src/**"), "pass")

    def test_args_add_to_the_entry(self):
        hooks = LOCAL_MYPY.replace("mypy typer", "mypy") + "        args: [docs_src]\n"
        self.assertEqual(self.in_ci(hooks, "docs_src/**"), "pass")
        self.assertEqual(self.in_ci(hooks, "typer/**"), "fail")


class SwitchedOffTypeCheckerTest(unittest.TestCase):
    def test_pyright_off_is_not_configured(self):
        for files in ({"pyproject.toml": '[tool.pyright]\ntypeCheckingMode = "off"\n'},
                      {"pyrightconfig.json": '{"typeCheckingMode": "off"}', "pyproject.toml": "[tool.pyright]\n"}):
            got = checks({**files, "pkg/a.py": "x\n"}, comp("pkg/**"))
            self.assertEqual(got["l2.typechecker_configured"][0], "fail", files)
            self.assertIn("typeCheckingMode", got["l2.typechecker_configured"][1])
            self.assertNotEqual(got["l2.typechecker_strict"][0], "fail")

    def test_mypy_ignoring_every_error_is_not_configured(self):
        for files in ({"pyproject.toml": "[tool.mypy]\nignore_errors = true\n"},
                      {"mypy.ini": "[mypy]\nignore_errors = True\n"}):
            got = checks({**files, "pkg/a.py": "x\n"}, comp("pkg/**"))
            self.assertEqual(got["l2.typechecker_configured"][0], "fail", files)
            self.assertIn("ignore_errors", got["l2.typechecker_configured"][1])

    def test_another_configured_checker_is_judged(self):
        files = {"pyproject.toml": '[tool.mypy]\nignore_errors = true\n[tool.pyright]\ntypeCheckingMode = "strict"\n',
                 "pkg/a.py": "x\n"}
        got = checks(files, comp("pkg/**"))
        self.assertIn("pyright", got["l2.typechecker_configured"][1])
        self.assertEqual(got["l2.typechecker_strict"][0], "pass")

    def test_ci_running_the_switched_off_checker_does_not_credit_it(self):
        files = {"pyproject.toml": '[tool.pyright]\ntypeCheckingMode = "off"\n', "pkg/a.py": "x\n",
                 ".github/workflows/ci.yml": CI + "      - run: pyright pkg\n"}
        got = checks(files, comp("pkg/**"))
        self.assertEqual(got["l2.typechecker_configured"][0], "fail")
        self.assertNotEqual(got["l2.typechecker_in_ci"][0], "pass")

    def test_basic_mode_is_still_configured(self):
        files = {"pyproject.toml": '[tool.pyright]\ntypeCheckingMode = "basic"\n', "pkg/a.py": "x\n"}
        self.assertEqual(checks(files, comp("pkg/**"))["l2.typechecker_configured"][0], "pass")


class PreCommitCiHookScopeTest(unittest.TestCase):
    def test_a_hook_excluding_the_component_makes_a_plain_fail(self):
        hooks = ("repos:\n-   repo: https://github.com/pycqa/flake8\n    rev: v1\n    hooks:\n"
                 "      - id: flake8\n        exclude: ^src/blib2to3/\n")
        files = {"tox.ini": "[flake8]\n", "src/black/a.py": "x\n", "src/blib2to3/b.py": "x\n",
                 ".pre-commit-config.yaml": hooks}
        self.assertEqual(checks(files, comp("src/blib2to3/**"))["l2.linter_in_ci"][0], "fail")
        self.assertEqual(checks(files, comp("src/black/**"))["l2.linter_in_ci"][0], "unknown")


class StubsArePythonTest(unittest.TestCase):
    def test_pyi_is_a_python_source(self):
        meta = json.loads((ADAPTERS_ROOT / "stacks" / "python" / "adapter.json").read_text())
        self.assertIn("*.pyi", meta["source_globs"])


if __name__ == "__main__":
    unittest.main()
