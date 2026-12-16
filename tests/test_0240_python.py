"""Python checkers. Every configured type checker is seen (a one-file mypy does not hide a repo-wide strict
pyright); flake8-tidy-imports banned-modules; a wrapper script named for the tool; a local hook running `make lint`."""
import unittest

from tests.test_heldout_h3 import checks, comp

PYPROJECT = ('[tool.pyright]\ntypeCheckingMode = "strict"\ninclude = ["pkg", "tests", "scripts/a.py"]\n'
             '[tool.mypy]\nfiles = "tests/typed.py"\nstrict = true\n')
CI = ".github/workflows/ci.yml"


def wf(*runs):
    return "on: pull_request\njobs:\n  c:\n    runs-on: ubuntu-latest\n    steps:\n" + "".join(
        f"      - run: {r}\n" for r in runs)


class EveryTypeCheckerTest(unittest.TestCase):
    def setUp(self):
        self.files = {"pyproject.toml": PYPROJECT, "pkg/m.py": "x = 1\n", "tests/typed.py": "x = 1\n",
                      "tests/test_m.py": "x = 1\n", "scripts/a.py": "x = 1\n", "scripts/b.py": "x = 1\n",
                      CI: wf("uv run pyright", "uv run mypy")}

    def test_narrow_mypy_does_not_shadow_pyright(self):
        got = checks(self.files, comp("pkg/**"))
        self.assertEqual(got["l2.typechecker_configured"][0], "pass")
        self.assertIn("pyright", got["l2.typechecker_configured"][1])
        self.assertEqual(got["l2.typechecker_strict"][0], "pass")
        self.assertEqual(got["l2.typechecker_in_ci"][0], "pass")

    def test_the_checker_reaching_most_files_is_credited(self):
        got = checks(self.files, comp("tests/**", "scripts/**"))
        self.assertIn("pyright", got["l2.typechecker_configured"][1])

    def test_no_checker_reaching_still_fails(self):
        files = {**self.files, "other/m.py": "x = 1\n"}
        self.assertEqual(checks(files, comp("other/**"))["l2.typechecker_configured"][0], "fail")

    def test_nearest_reaching_checker_beats_a_wider_root_one(self):
        files = {"pyproject.toml": '[tool.mypy]\nstrict = true\n[[tool.mypy.overrides]]\nmodule = "*"\n'
                                   'disallow_untyped_defs = false\n',
                 "pkgs/a/pyproject.toml": '[project]\nname = "a"\n[tool.pyright]\ninclude = ["src"]\n'
                                          'typeCheckingMode = "strict"\n',
                 "pkgs/a/src/m.py": "x = 1\n", "pkgs/a/tests/t.py": "x = 1\n", "pkgs/a/tests/u.py": "x = 1\n"}
        got = checks(files, comp("pkgs/a/**"))
        self.assertIn("pyright", got["l2.typechecker_configured"][1])
        self.assertEqual(got["l2.typechecker_strict"][0], "pass")

    def test_mypy_ignore_errors_override_is_not_scope(self):
        files = {"pyproject.toml": '[tool.mypy]\nfiles = ["pkg"]\nstrict = true\n[[tool.mypy.overrides]]\n'
                                   'module = "pkg.vendor.*"\nignore_errors = true\n'
                                   '[tool.ty.src]\ninclude = ["pkg"]\nexclude = ["pkg/vendor/**"]\n',
                 "pkg/m.py": "x = 1\n", "pkg/vendor/v.py": "x = 1\n", CI: wf("mypy")}
        got = checks(files, comp("pkg/**"))
        self.assertIn("mypy", got["l2.typechecker_configured"][1])

    def test_pyright_excluding_the_component_does_not_shadow_mypy(self):
        files = {"pyproject.toml": '[tool.mypy]\nstrict = true\n[tool.pyright]\nexclude = ["pkg"]\n',
                 "pkg/m.py": "x = 1\n", CI: wf("mypy pkg")}
        got = checks(files, comp("pkg/**"))
        self.assertEqual(got["l2.typechecker_configured"][0], "pass")
        self.assertIn("mypy", got["l2.typechecker_configured"][1])


HOOK = ("repos:\n- repo: https://github.com/PyCQA/flake8\n  rev: 7.0.0\n  hooks:\n  - id: flake8\n"
        "    additional_dependencies:\n    - flake8-tidy-imports\n")


class Flake8BannedModulesTest(unittest.TestCase):
    def files(self, **over):
        return {"pyproject.toml": '[project]\nname = "p"\n[tool.flake8]\nbanned-modules = "json = use p.json!"\n',
                ".pre-commit-config.yaml": HOOK, "p/m.py": "x = 1\n", CI: wf("pre-commit run --all-files"), **over}

    def test_banned_modules_run_in_ci_is_a_banned_list_and_a_rule(self):
        got = checks(self.files(), comp("p/**"))
        self.assertEqual(got["l1.banned_api_list"][0], "pass")
        self.assertEqual(got["l2.custom_rules_present"][0], "pass")

    def test_ini_sections(self):
        for name in (".flake8", "setup.cfg", "tox.ini"):
            got = checks(self.files(**{"pyproject.toml": '[project]\nname = "p"\n',
                                       name: "[flake8]\nbanned-modules =\n  json = use p.json!\n"}), comp("p/**"))
            self.assertEqual(got["l1.banned_api_list"][0], "pass", name)

    def test_not_run_in_ci_or_no_plugin_is_no_list(self):
        for over in ({CI: wf("pytest")}, {".pre-commit-config.yaml": HOOK.replace("    additional_dependencies:\n"
                                                                                 "    - flake8-tidy-imports\n", "")}):
            got = checks(self.files(**over), comp("p/**"))
            self.assertNotEqual(got["l1.banned_api_list"][0], "pass", over)
            self.assertNotEqual(got["l2.custom_rules_present"][0], "pass", over)

    def test_tox_run_with_only_the_flake8_section_is_not_flake8_in_ci(self):
        files = self.files(**{"pyproject.toml": '[project]\nname = "p"\n', CI: wf("tox -e py"),
                              ".pre-commit-config.yaml": "repos: []\n",
                              "tox.ini": "[testenv]\ncommands = pytest\ndeps = flake8-tidy-imports\n"
                                         "[flake8]\nbanned-modules = json = no\n"})
        self.assertNotEqual(checks(files, comp("p/**"))["l1.banned_api_list"][0], "pass")
        files["tox.ini"] = files["tox.ini"].replace("pytest", "flake8 p")
        self.assertEqual(checks(files, comp("p/**"))["l1.banned_api_list"][0], "pass")


class WrapperScriptTest(unittest.TestCase):
    RUN_MYPY = "#!/usr/bin/env python3\nimport subprocess, sys\nsys.exit(subprocess.call(['mypy', '--', *sys.argv[1:]]))\n"

    def files(self, **over):
        return {"pyproject.toml": '[tool.mypy]\nstrict = true\n', "p/m.py": "x = 1\n",
                "tools/run-mypy": self.RUN_MYPY, CI: wf("./tools/run-mypy --version", "./tools/run-mypy"), **over}

    def test_wrapper_named_for_the_tool_runs_it(self):
        self.assertEqual(checks(self.files(), comp("p/**"))["l2.typechecker_in_ci"][0], "pass")

    def test_wrapper_that_does_not_name_the_tool_is_not_it(self):
        got = checks(self.files(**{"tools/run-mypy": "#!/bin/sh\necho hi\n"}), comp("p/**"))
        self.assertNotEqual(got["l2.typechecker_in_ci"][0], "pass")

    def test_other_names_are_not_wrappers(self):
        got = checks(self.files(**{"tools/check": self.RUN_MYPY, CI: wf("./tools/run-mypy-x", "./tools/lint")}),
                     comp("p/**"))
        self.assertNotEqual(got["l2.typechecker_in_ci"][0], "pass")


class LocalMakeHookTest(unittest.TestCase):
    HOOK = ("repos:\n- repo: local\n  hooks:\n  - id: lint\n    name: Lint\n    entry: make\n    args: [lint]\n"
            "    types: [python]\n    language: system\n    pass_filenames: false\n")

    def files(self, recipe="uv run ruff check"):
        return {"pyproject.toml": '[tool.ruff]\nline-length = 100\n[tool.ruff.lint]\nselect = ["E"]\n',
                "Makefile": f"install:\n\tuv sync\n.PHONY: lint\nlint: ## Lint\n\t{recipe}\n", ".pre-commit-config.yaml": self.HOOK,
                "p/m.py": "x = 1\n", CI: wf("pre-commit run --all-files")}

    def test_local_hook_running_a_make_target_that_lints(self):
        self.assertEqual(checks(self.files(), comp("p/**"))["l2.linter_in_ci"][0], "pass")

    def test_make_target_that_does_not_lint(self):
        self.assertNotEqual(checks(self.files("uv run pytest"), comp("p/**"))["l2.linter_in_ci"][0], "pass")


if __name__ == "__main__":
    unittest.main()
