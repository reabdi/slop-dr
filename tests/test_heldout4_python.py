"""Python and pre-commit: `.mypy.ini`, pre-commit.ci without a `ci:` block, local
pygrep hooks as banned-API lists, and tox envs named by the job's matrix."""
import unittest

from slopdr import adapters
from tests.test_heldout_h3 import CI, checks, comp
from tests.test_runners_tools import checks_of, run

STRICT = ("disallow_any_generics", "disallow_subclassing_any", "disallow_untyped_calls", "disallow_untyped_defs",
          "disallow_incomplete_defs", "check_untyped_defs", "disallow_untyped_decorators", "warn_redundant_casts",
          "warn_unused_ignores", "warn_return_any", "strict_equality", "extra_checks")


INI = "[mypy]\nfiles = pkg, tests\n" + "".join(f"{f} = True\n" for f in STRICT) + "implicit_reexport = False\n"
MYPY_FILES = {".mypy.ini": INI, "setup.py": "", "pkg/a.py": "x\n", "tests/t.py": "x\n", "requirements/sync.py": "x\n"}


class DotMypyIniTest(unittest.TestCase):
    FILES = MYPY_FILES

    def test_dot_mypy_ini_is_read_with_its_strict_flags(self):
        got = checks(self.FILES, comp("pkg/**", "tests/**"))
        self.assertEqual(got["l2.typechecker_configured"][0], "pass")
        self.assertEqual(got["l2.typechecker_strict"][0], "pass")

    def test_its_files_scope_leaves_other_components_out(self):
        got = checks(self.FILES, comp("requirements/**"))
        self.assertEqual(got["l2.typechecker_configured"][0], "fail")
        self.assertIn(".mypy.ini", got["l2.typechecker_configured"][1])

    def test_mypy_ini_wins_over_the_dotfile(self):
        files = {**self.FILES, "mypy.ini": "[mypy]\nfiles = requirements\n"}
        self.assertEqual(checks(files, comp("requirements/**"))["l2.typechecker_configured"][0], "pass")


HOOKS = ("repos:\n-   repo: https://github.com/astral-sh/ruff-pre-commit\n    rev: v1\n    hooks:\n"
         "    -   id: ruff-check\n        exclude: ^gen/\n")


class PreCommitCiTest(unittest.TestCase):
    def linter_in_ci(self, extra, path="app/**"):
        files = {"pyproject.toml": "[tool.ruff]\n", "app/a.py": "x = 1\n", "gen/b.py": "x = 1\n",
                 ".pre-commit-config.yaml": HOOKS, **extra}
        return checks(files, comp(path))["l2.linter_in_ci"]

    def test_a_readme_badge_means_pre_commit_ci_runs_the_hooks(self):
        for name, badge in (("README.rst", ".. image:: https://results.pre-commit.ci/badge/github/o/r/main.svg\n"),
                            ("docs/contributing.md", "[ci](https://pre-commit.ci)\n")):
            got = self.linter_in_ci({name: badge})
            self.assertEqual(got[0], "pass", name)
            self.assertIn(f"pre-commit.ci runs the hooks (badge in {name})", got[1])

    def test_the_badge_does_not_widen_a_hook_scope(self):
        self.assertNotEqual(self.linter_in_ci({"README.md": "https://results.pre-commit.ci/x\n"}, "gen/**")[0], "pass")

    def test_without_a_badge_the_hooks_may_run_outside_the_repository(self):
        got = self.linter_in_ci({"README.md": "pre-commit is nice\n"})
        self.assertEqual(got[0], "unknown")
        self.assertIn("may run on pre-commit.ci, which is configured outside the repository", got[1])
        # only the check whose tool a hook runs: no hook type-checks
        files = {"pyproject.toml": "[tool.ruff]\n[tool.mypy]\n", "app/a.py": "x\n", ".pre-commit-config.yaml": HOOKS}
        self.assertEqual(checks(files, comp("app/**"))["l2.typechecker_in_ci"][0], "fail")

    def test_a_workflow_running_pre_commit_is_read_instead(self):
        wf = CI + "      - run: pre-commit run ruff-format --all-files\n"
        got = self.linter_in_ci({"README.md": "https://results.pre-commit.ci/x\n", ".github/workflows/ci.yml": wf})
        self.assertNotIn("pre-commit.ci", got[1])


PYGREP = ("repos:\n-   repo: local\n    hooks:\n    -   id: py-deprecated\n        name: py is deprecated\n"
          "        language: pygrep\n        entry: \\bpy\\.path\\.local\n        exclude: ^legacy/\n"
          "        types: [python]\n    -   id: changelog-role\n        language: pygrep\n        entry: ':user:'\n"
          "        types:\n          - file\n          - rst\n")


class LocalPygrepTest(unittest.TestCase):
    def test_a_local_pygrep_hook_bans_a_construct_where_it_runs(self):
        files = {".pre-commit-config.yaml": PYGREP, "src/a.py": "x\n", "legacy/b.py": "x\n", "doc/c.rst": "x\n"}
        got = checks(files, comp("src/**"))
        self.assertEqual(got["l1.banned_api_list"][0], "pass")
        self.assertEqual(got["l2.custom_rules_present"][0], "pass")
        for path in ("legacy/**", "doc/**"):  # excluded, and an rst-only hook is not a Python rule
            got = checks(files, comp(path))
            self.assertEqual(got["l1.banned_api_list"][0], "fail", path)
            self.assertEqual(got["l2.custom_rules_present"][0], "fail", path)

    def test_a_negated_or_non_pygrep_hook_does_not_count(self):
        for change in (("language: pygrep", "language: system"),
                       ("types: [python]", "types: [python]\n        args: [--negate]")):
            files = {".pre-commit-config.yaml": PYGREP.replace(*change), "src/a.py": "x\n"}
            self.assertEqual(checks(files, comp("src/**"))["l1.banned_api_list"][0], "fail", change)


MATRIX = """on: [push]
jobs:
  build:
    runs-on: ${{ matrix.os }}
    strategy:
      matrix:
        name: [
          "a",
          "doc",
        ]
        include:
          - name: "a"
            tox_env: "py312"
          - name: "doc"
            tox_env: 'doctesting'
    steps:
      - run: tox run -e ${{ matrix.tox_env }}-coverage --installpkg dist/x.tar.gz
"""
TOX = "[tox]\nenvlist = py312\n[testenv]\ncommands =\n    !doctesting: pytest testing\n    doctesting: pytest doc\n"


class ToxMatrixTest(unittest.TestCase):
    def test_matrix_values_name_the_envs(self):
        self.assertEqual(adapters._matrix(MATRIX.splitlines()),
                         {"name": ["a", "doc"], "tox_env": ["py312", "doctesting"]})
        cmds = adapters.parse_workflow(MATRIX)["commands"]
        self.assertIn("tox run -e py312-coverage,doctesting-coverage --installpkg dist/x.tar.gz", cmds)

    def test_tests_run_through_the_matrix_env(self):
        files = {"pyproject.toml": "[project]\nname = 'p'\n", "tox.ini": TOX, ".github/workflows/ci.yml": MATRIX,
                 "testing/test_a.py": "def test_a():\n    pass\n", "doc/test_d.py": "def test_d():\n    pass\n",
                 "other/test_o.py": "def test_o():\n    pass\n"}
        comps = [{"name": n, "stack": "python", "paths": [f"{n}/**"], "kind": "unclassified"}
                 for n in ("testing", "doc", "other")]
        result = run(files, comps)
        self.assertEqual(checks_of(result, "testing")["l3.verify_in_ci"]["result"], "pass")
        self.assertEqual(checks_of(result, "doc")["l3.verify_in_ci"]["result"], "pass")
        self.assertNotEqual(checks_of(result, "other")["l3.verify_in_ci"]["result"], "pass")

    def test_env_substitutions_read_as_their_default(self):
        self.assertEqual(adapters._tox_line("{env:COV:} pytest {posargs:{env:ARGS:-x}}", "py312"), "pytest -x")

    def test_a_value_set_by_an_expression_stays_unresolved(self):
        wf = MATRIX.replace('tox_env: "py312"', "tox_env: ${{ fromJSON(x) }}")
        self.assertNotIn("tox_env", adapters._matrix(wf.splitlines()))
        self.assertTrue(any("${{ matrix.tox_env }}" in c for c in adapters.parse_workflow(wf)["commands"]))


if __name__ == "__main__":
    unittest.main()
