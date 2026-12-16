import json
import unittest

from slopdr import adapters
from slopdr.check import list_files, load_normalizer
from tests.helpers import fixture, make_repo

PYTHON = adapters.ADAPTERS_ROOT / "stacks" / "python"
ROOT = {"name": "root", "paths": ["**"]}


def python():
    return adapters.load_adapters()["python"].module


def facts_of(files):
    repo = make_repo(files)
    return python().facts(repo, list_files(repo), ROOT)


class DetectTest(unittest.TestCase):
    def test_detect_finds_root(self):
        repo = fixture("py_repo")
        self.assertEqual(python().detect(repo, list_files(repo)), [{"root": ".", "stack": "python"}])

    def test_detect_requirements_only_repo(self):
        repo = make_repo({"a.py": "x = 1\n", "requirements.txt": "requests\n"})
        self.assertEqual(python().detect(repo, list_files(repo)), [{"root": ".", "stack": "python"}])

    def test_detect_ignores_venv(self):
        repo = make_repo({".venv/lib/pyproject.toml": "[project]\nname = 'x'\n"})
        self.assertEqual(python().detect(repo, list_files(repo)), [])


class FactsTest(unittest.TestCase):
    def test_facts_on_fixture(self):
        repo = fixture("py_repo")
        f = python().facts(repo, list_files(repo), ROOT)
        self.assertEqual(f["linter"], "ruff")
        self.assertIsNone(f["typechecker"])
        self.assertFalse(f["boundaries"])
        self.assertIn("make lint", f["ci_tokens"]["linter"])

    def test_lint_through_make_counts_as_ci(self):
        repo = fixture("py_repo")
        files = list_files(repo)
        f = python().facts(repo, files, ROOT)
        got = {c.id: c.result for c in adapters.standard_checks(ROOT, f, adapters.ci_text(repo, files))}
        self.assertEqual(got["l2.linter_in_ci"], "pass")
        self.assertEqual(got["l2.typechecker_configured"], "fail")

    def test_pre_commit_counts_as_ci(self):
        files = {
            "pyproject.toml": "[tool.ruff]\nline-length = 100\n",
            ".pre-commit-config.yaml": "repos:\n  - repo: https://github.com/astral-sh/ruff-pre-commit\n"
                                       "    hooks:\n      - id: ruff\n",
            ".github/workflows/ci.yml": "jobs:\n  lint:\n    steps:\n      - run: pre-commit run --all-files\n",
        }
        repo = make_repo(files)
        listed = list_files(repo)
        f = python().facts(repo, listed, ROOT)
        got = {c.id: c.result for c in adapters.standard_checks(ROOT, f, adapters.ci_text(repo, listed))}
        self.assertEqual(got["l2.linter_in_ci"], "pass")

    def test_pre_commit_with_todays_hook_ids_counts_as_ci(self):
        # ruff-pre-commit's hooks are now ruff-check and ruff-format, and mypy comes from mirrors-mypy: none of them
        # is the bare tool name, so a whole-word match never credited them.
        files = {
            "pyproject.toml": "[tool.ruff]\nline-length = 100\n\n[tool.mypy]\nstrict = true\n",
            ".pre-commit-config.yaml": "repos:\n  - repo: https://github.com/astral-sh/ruff-pre-commit\n"
                                       "    hooks:\n      - id: ruff-check\n      - id: ruff-format\n"
                                       "  - repo: https://github.com/pre-commit/mirrors-mypy\n"
                                       "    hooks:\n      - id: mypy\n",
            ".github/workflows/ci.yml": "on: [push]\njobs:\n  lint:\n    steps:\n"
                                       "      - run: python -m pip install pre-commit\n"
                                       "      - run: pre-commit run --all-files\n",
        }
        repo = make_repo(files)
        listed = list_files(repo)
        f = python().facts(repo, listed, ROOT)
        got = {c.id: c.result for c in adapters.standard_checks(ROOT, f, adapters.ci_text(repo, listed))}
        self.assertEqual(got["l2.linter_in_ci"], "pass")
        self.assertEqual(got["l2.typechecker_in_ci"], "pass")

    def test_a_tool_named_only_inside_another_word_is_not_credited(self):
        # "ruffle" is not ruff
        files = {"pyproject.toml": "[tool.ruff]\n", ".pre-commit-config.yaml": "repos:\n  - repo: x/ruffle\n",
                 ".github/workflows/ci.yml": "on: [push]\njobs:\n  l:\n    steps:\n      - run: pre-commit run -a\n"}
        repo = make_repo(files)
        listed = list_files(repo)
        f = python().facts(repo, listed, ROOT)
        got = {c.id: c.result for c in adapters.standard_checks(ROOT, f, adapters.ci_text(repo, listed))}
        self.assertEqual(got["l2.linter_in_ci"], "fail")

    def test_mypy_strict_from_pyproject(self):
        f = facts_of({"pyproject.toml": "[tool.mypy]\nstrict = true\n"})
        self.assertEqual(f["typechecker"], "mypy")
        self.assertTrue(f["strict"])

    def test_mypy_strict_from_mypy_ini(self):
        f = facts_of({"setup.py": "", "mypy.ini": "[mypy]\nstrict = True\n"})
        self.assertTrue(f["strict"])

    def test_pyright_strict(self):
        f = facts_of({"pyproject.toml": '[tool.pyright]\ntypeCheckingMode = "strict"\n'})
        self.assertTrue(f["strict"])

    def test_banned_api_from_ruff(self):
        f = facts_of({"pyproject.toml": '[tool.ruff.lint]\nselect = ["TID"]\n[tool.ruff.lint.flake8-tidy-imports.banned-api]\n'
                                        '"requests".msg = "Use app.http instead."\n'})
        self.assertTrue(f["banned_api"])
        self.assertFalse(f["boundaries"])

    def test_boundaries_from_importlinter_table(self):
        f = facts_of({"pyproject.toml": '[tool.importlinter]\nroot_package = "app"\n'})
        self.assertTrue(f["boundaries"])
        self.assertFalse(f["banned_api"])

    def test_boundary_ci_tokens_exclude_ruff(self):
        f = facts_of({"pyproject.toml": "[tool.importlinter]\n", "Makefile": "check:\n\tlint-imports\nlint:\n\truff check .\n"})
        self.assertEqual(f["ci_tokens"]["boundary"], ["lint-imports", "import-linter", "make check"])

    def test_banned_api_from_ruff_toml(self):
        f = facts_of({"setup.py": "", "ruff.toml": '[lint]\nselect = ["TID"]\n[lint.flake8-tidy-imports.banned-api]\n'
                                                   '"requests".msg = "Use app.http instead."\n'})
        self.assertTrue(f["banned_api"])
        self.assertFalse(f["boundaries"])

    def test_broken_ruff_toml_does_not_crash(self):
        f = facts_of({"setup.py": "", "ruff.toml": "[[["})
        self.assertFalse(f["banned_api"])

    def test_mypy_ini_wins_over_pyproject(self):
        f = facts_of({"pyproject.toml": "[tool.mypy]\nstrict = false\n", "mypy.ini": "[mypy]\nstrict = True\n"})
        self.assertTrue(f["strict"])

    def test_pyrightconfig_wins_over_pyproject(self):
        f = facts_of({"pyproject.toml": '[tool.pyright]\ntypeCheckingMode = "basic"\n',
                      "pyrightconfig.json": '{"typeCheckingMode": "strict"}\n'})
        self.assertTrue(f["strict"])

    def test_broken_pyproject_does_not_crash(self):
        f = facts_of({"pyproject.toml": "[[["})
        self.assertIsNone(f["linter"])

    def test_config_found_at_or_above_component_root(self):
        repo = make_repo({"pyproject.toml": '[tool.ruff]\n[tool.mypy]\nstrict = true\n[tool.importlinter]\n',
                          "Makefile": "lint:\n\truff check .\n", "src/app/main.py": "x = 1\n"})
        f = python().facts(repo, list_files(repo), {"name": "app", "paths": ["src/app/**"]})
        self.assertEqual((f["linter"], f["typechecker"], f["strict"], f["boundaries"]), ("ruff", "mypy", True, "import-linter"))
        self.assertIn("make lint", f["ci_tokens"]["linter"])

    def test_nearest_config_wins(self):
        repo = make_repo({"pyproject.toml": "[tool.mypy]\nstrict = true\n",
                          "src/app/mypy.ini": "[mypy]\nstrict = False\n", "src/app/main.py": "x = 1\n"})
        f = python().facts(repo, list_files(repo), {"name": "app", "paths": ["src/app/**"]})
        self.assertEqual((f["typechecker"], f["strict"]), ("mypy", False))

    def test_config_in_sibling_directory_is_not_found(self):
        repo = make_repo({"other/pyproject.toml": "[tool.ruff]\n", "src/app/main.py": "x = 1\n"})
        f = python().facts(repo, list_files(repo), {"name": "app", "paths": ["src/app/**"]})
        self.assertIsNone(f["linter"])


class NormalizerTest(unittest.TestCase):
    def test_ruff_normalizer(self):
        norm = load_normalizer("ruff", PYTHON / "normalizers")
        out = json.dumps([{"code": "F401", "filename": "/r/a.py", "location": {"row": 2, "column": 1}, "message": "unused"}])
        self.assertEqual(norm(out), [{"rule": "F401", "path": "/r/a.py", "line": 2, "message": "unused"}])

    def test_mypy_normalizer(self):
        norm = load_normalizer("mypy", PYTHON / "normalizers")
        out = 'a.py:3: error: Incompatible types  [assignment]\na.py:3: note: hint\nFound 1 error in 1 file\n'
        self.assertEqual(norm(out), [{"rule": "assignment", "path": "a.py", "line": 3, "message": "Incompatible types"}])

    def test_pyright_normalizer(self):
        norm = load_normalizer("pyright", PYTHON / "normalizers")
        out = json.dumps({"generalDiagnostics": [
            {"file": "/r/a.py", "severity": "error", "message": "bad type", "rule": "reportGeneralTypeIssues",
             "range": {"start": {"line": 4, "character": 0}}},
            {"file": "/r/b.py", "severity": "warning", "message": "meh",
             "range": {"start": {"line": 0, "character": 0}}},
        ]})
        self.assertEqual(norm(out), [{"rule": "reportGeneralTypeIssues", "path": "/r/a.py", "line": 5, "message": "bad type"}])


if __name__ == "__main__":
    unittest.main()
