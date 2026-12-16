"""A component every file of which ruff's `exclude` covers has no linter, even when CI runs ruff."""
import unittest

from tests.test_heldout_h3 import CI, checks, comp

FILES = {"pkg/a.py": "x = 1\n", "pkg/sub/b.py": "x = 1\n", "other/c.py": "x = 1\n",
         ".github/workflows/ci.yml": CI + "      - run: ruff check .\n"}


def lint(ruff_toml):
    got = checks({**FILES, "ruff.toml": ruff_toml}, comp("pkg/**"))
    return got["l2.linter_configured"], got["l2.linter_in_ci"][0]


class RuffExcludeTest(unittest.TestCase):
    def test_every_file_excluded_is_no_linter(self):
        (result, detail), in_ci = lint('exclude = ["pkg/a.py", "pkg/sub"]\n')
        self.assertEqual(result, "fail")
        self.assertIn("exclude", detail)
        self.assertNotEqual(in_ci, "pass")

    def test_extend_exclude_counts_too(self):
        self.assertEqual(lint('extend-exclude = ["pkg"]\n')[0][0], "fail")

    def test_some_files_left_is_still_a_linter(self):
        self.assertEqual(lint('exclude = ["pkg/a.py"]\n')[0][0], "pass")

    def test_other_folders_excluded_is_still_a_linter(self):
        self.assertEqual(lint('exclude = ["other"]\n')[0][0], "pass")

    def test_a_toml_11_file_still_has_its_exclude_read(self):
        # a multi-line inline table, which tomllib (TOML 1.0) cannot parse
        text = 'per-file-target-version = {\n  "x.py" = "py37",\n}\nexclude = [\n  "pkg/a.py",\n  "pkg/sub",\n]\n'
        self.assertEqual(lint(text)[0][0], "fail")


class ExcludedViaHookTest(unittest.TestCase):
    """pre-commit's ruff hook lints nothing where ruff's exclude covers the files."""

    def test_hook_and_banned_api_respect_the_exclude(self):
        from tests.test_runners_tools import checks_of, run
        hooks = ("repos:\n-   repo: https://github.com/astral-sh/ruff-pre-commit\n    rev: v1\n    hooks:\n"
                 "    -   id: ruff-check\n")
        files = {"pyproject.toml": ('[tool.ruff]\nexclude = ["docs"]\n[tool.ruff.lint]\nselect = ["TID"]\n'
                                    '[tool.ruff.lint.flake8-tidy-imports.banned-api]\n"os.system".msg = "no"\n'),
                 "pkg/a.py": "x = 1\n", "docs/b.py": "x = 1\n", ".pre-commit-config.yaml": hooks,
                 ".github/workflows/ci.yml": CI + "      - run: pre-commit run --all-files\n"}
        got = checks_of(run(files, [{"name": "docs", "paths": ["docs/**"], "stack": "python"},
                                    {"name": "pkg", "paths": ["pkg/**"], "stack": "python"}]), "docs")
        self.assertNotEqual(got["l2.linter_configured"]["result"], "pass")


if __name__ == "__main__":
    unittest.main()
