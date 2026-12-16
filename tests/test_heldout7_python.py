"""Python and pre-commit: hooks judged by their entry, text-typed pygrep hooks,
ruff banned-module-level-imports, basedpyright, negated per-file-ignores."""
import unittest

from tests.test_heldout_h3 import CI, checks, comp

MYPY = "[tool.mypy]\nstrict = true\n"


def hooks(repo: str, hook: str) -> str:
    return f"repos:\n  - repo: {repo}\n    hooks:\n      - id: mypy\n{hook}"


class HookEntryTest(unittest.TestCase):
    def in_ci(self, config):
        files = {"pyproject.toml": MYPY, "pkg/a.py": "x\n", ".pre-commit-config.yaml": config,
                 ".github/workflows/ci.yml": CI + "      - run: pre-commit run -a\n"}
        return checks(files, comp("pkg/**"))["l2.typechecker_in_ci"][0]

    def test_an_overridden_entry_that_runs_no_tool_credits_nothing(self):
        mirror = "https://github.com/pre-commit/mirrors-mypy"
        for entry in ('bash -c "export MYPYPATH=src"', "true", "echo mypy", "sh -c 'echo mypy'"):
            self.assertEqual(self.in_ci(hooks(mirror, f"        entry: {entry}\n")), "fail", entry)
        # the mirror without an entry runs mypy, and an entry that runs it (also through `bash -c`) counts
        self.assertEqual(self.in_ci(hooks(mirror, "        args: [--strict]\n")), "pass")
        for entry in ("mypy --strict", 'bash -c "cd src && mypy ."', "uv run mypy"):
            self.assertEqual(self.in_ci(hooks(mirror, f"        entry: {entry}\n")), "pass", entry)

    def test_a_local_hook_counts_only_when_its_entry_runs_the_tool(self):
        self.assertEqual(self.in_ci(hooks("local", "        entry: ./scripts/noop.sh\n        language: script\n")),
                         "fail")
        self.assertEqual(self.in_ci(hooks("local", "        entry: mypy\n        language: system\n")), "pass")

    def test_an_entry_running_a_repo_script_counts_when_the_script_names_the_tool(self):
        hook = hooks("local", "        entry: uv run --only-group lint dev/check.py\n        language: system\n")
        for body, expected in (('CMD = [sys.executable, "-m", "mypy"]\n', "pass"), ("print('hi')\n", "fail")):
            files = {"pyproject.toml": MYPY, "pkg/a.py": "x\n", ".pre-commit-config.yaml": hook, "dev/check.py": body,
                     ".github/workflows/ci.yml": CI + "      - run: pre-commit run -a\n"}
            self.assertEqual(checks(files, comp("pkg/**"))["l2.typechecker_in_ci"][0], expected, body)


TODO = ("repos:\n  - repo: local\n    hooks:\n      - id: todo\n        language: pygrep\n        entry: WIP\n"
        "        args: [-i]\n")


class TextPygrepTest(unittest.TestCase):
    def got(self, types):
        files = {".pre-commit-config.yaml": TODO + types, "src/a.py": "x\n", "README.rst": "x\n"}
        return checks(files, comp("src/**"))

    def test_a_text_typed_pygrep_hook_is_a_project_rule_for_python_files(self):
        for types in ("        types: [text]\n", "        types: [file, text]\n", "        types_or: [text, rst]\n"):
            self.assertEqual(self.got(types)["l2.custom_rules_present"][0], "pass", types)
            # a ban on a word in every text file bans no Python API (a WIP hook)
            self.assertEqual(self.got(types)["l1.banned_api_list"][0], "fail", types)

    def test_types_that_leave_python_files_out_credit_nothing(self):
        for types in ("        types: [text, rst]\n", "        types: [binary]\n", "        types_or: [rst, yaml]\n"):
            self.assertEqual(self.got(types)["l2.custom_rules_present"][0], "fail", types)

    def test_a_text_hook_matching_only_escaped_bytes_is_generic_hygiene(self):
        hook = TODO.replace("entry: WIP", r"entry: '\xc2\xa0|\xe2\x80[\x8b-\x8f]|\xef\xbb\xbf'") + "        types: [text]\n"
        files = {".pre-commit-config.yaml": hook, "src/a.py": "x\n"}
        self.assertEqual(checks(files, comp("src/**"))["l2.custom_rules_present"][0], "fail")


def ruff(table: str, extra: str = "") -> dict:
    return {"pyproject.toml": f"[tool.ruff.lint]\nselect = [\"TID\"]\n[{table}]\n"
                              f"banned-module-level-imports = [\"twisted.internet.reactor\"]\n{extra}",
            "pkg/a.py": "x\n", "docs/b.py": "x\n"}


class BannedModuleLevelImportsTest(unittest.TestCase):
    def credit(self, files, path):
        got = checks(files, comp(path))
        return got["l1.banned_api_list"][0], got["l2.custom_rules_present"][0]

    def test_a_banned_module_level_import_list_bans_an_api(self):
        for table in ("tool.ruff.lint.flake8-tidy-imports", "tool.ruff.flake8-tidy-imports"):
            self.assertEqual(self.credit(ruff(table), "pkg/**"), ("pass", "pass"), table)

    def test_an_empty_list_or_tid253_ignored_credits_nothing(self):
        empty = {"pyproject.toml": "[tool.ruff.lint.flake8-tidy-imports]\nbanned-module-level-imports = []\n",
                 "pkg/a.py": "x\n"}
        self.assertEqual(self.credit(empty, "pkg/**"), ("fail", "fail"))
        files = ruff("tool.ruff.lint.flake8-tidy-imports", '[tool.ruff.lint.per-file-ignores]\n"docs/*" = ["TID253"]\n')
        self.assertEqual(self.credit(files, "docs/**"), ("fail", "fail"))
        self.assertEqual(self.credit(files, "pkg/**"), ("pass", "pass"))


class NegatedPerFileIgnoresTest(unittest.TestCase):
    def test_a_negated_pattern_exempts_the_files_it_does_not_match(self):
        files = {"pyproject.toml": '[tool.ruff.lint]\nselect = ["TID"]\n'
                                   '[tool.ruff.lint.flake8-tidy-imports.banned-api]\n"rich".msg = "no"\n'
                                   '[tool.ruff.lint.per-file-ignores]\n"!src/**" = ["TID251"]\n',
                 "src/a.py": "x\n", "scripts/b.py": "x\n"}
        self.assertEqual(checks(files, comp("scripts/**"))["l1.banned_api_list"][0], "fail")
        self.assertEqual(checks(files, comp("src/**"))["l1.banned_api_list"][0], "pass")


class BasedpyrightTest(unittest.TestCase):
    def got(self, files, path="pkg/**"):
        return checks({"pkg/a.py": "x\n", **files}, comp(path))

    def test_basedpyright_config_is_a_type_checker(self):
        for files in ({"pyproject.toml": '[tool.basedpyright]\ntypeCheckingMode = "standard"\n'},
                      {"basedpyrightconfig.json": '{"typeCheckingMode": "basic"}', "pyproject.toml": ""}):
            got = self.got(files)
            self.assertEqual(got["l2.typechecker_configured"][0], "pass", files)
            self.assertEqual(got["l2.typechecker_strict"][0], "fail", files)
        for mode in ("strict", "all"):
            got = self.got({"pyproject.toml": f'[tool.basedpyright]\ntypeCheckingMode = "{mode}"\n'})
            self.assertEqual(got["l2.typechecker_strict"][0], "pass", mode)

    def test_switched_off_credits_nothing(self):
        got = self.got({"pyproject.toml": '[tool.basedpyright]\ntypeCheckingMode = "off"\n'})
        self.assertEqual(got["l2.typechecker_configured"][0], "fail")

    def test_basedpyright_in_ci_with_its_path_scope(self):
        files = {"pyproject.toml": '[tool.basedpyright]\ntypeCheckingMode = "strict"\n', "other/b.py": "x\n",
                 ".github/workflows/ci.yml": CI + "      - run: uv run basedpyright pkg\n"}
        self.assertEqual(self.got(files)["l2.typechecker_in_ci"][0], "pass")
        self.assertEqual(self.got(files, "other/**")["l2.typechecker_in_ci"][0], "fail")


if __name__ == "__main__":
    unittest.main()
