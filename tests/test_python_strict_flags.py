"""mypy strict mode set flag by flag, and `--strict` on the command line that runs mypy."""
import unittest

from slopdr import adapters
from slopdr.check import list_files
from tests.helpers import make_repo

ROOT = {"name": "root", "paths": ["**"]}
FLAGS = ("disallow_any_generics", "disallow_subclassing_any", "disallow_untyped_calls", "disallow_untyped_defs",
         "disallow_incomplete_defs", "check_untyped_defs", "disallow_untyped_decorators", "warn_redundant_casts",
         "warn_unused_ignores", "warn_return_any", "strict_equality", "extra_checks")


def python():
    return adapters.load_adapters()["python"].module


def checks(files, component=ROOT):
    repo = make_repo(files)
    listed = list_files(repo)
    owned = adapters.owned_files(listed, component)
    f = python().facts(repo, listed, component, owned)
    got = adapters.standard_checks(component, f, adapters.ci_text(repo, listed, component, owned), owned, listed,
                                   adapters.ci_runs(repo, listed, component, owned))
    return f, {c.id: c for c in got}


def toml(lines):
    return "[tool.mypy]\n" + "".join(f"{line}\n" for line in lines)


WF = "on: [push]\njobs:\n  t:\n    steps:\n      - run: {}\n"


class FlagByFlagTest(unittest.TestCase):
    def test_every_strict_flag_is_strict(self):
        f, _ = checks({"pyproject.toml": toml([f"{k} = true" for k in FLAGS] + ["no_implicit_reexport = true"]),
                       "a.py": ""})
        self.assertTrue(f["strict"])

    def test_implicit_reexport_false_counts_as_no_implicit_reexport(self):
        f, _ = checks({"pyproject.toml": toml([f"{k} = true" for k in FLAGS] + ["implicit_reexport = false"]),
                       "a.py": ""})
        self.assertTrue(f["strict"])

    def test_one_flag_missing_is_not_strict(self):
        f, _ = checks({"pyproject.toml": toml([f"{k} = true" for k in FLAGS[1:]] + ["no_implicit_reexport = true"]),
                       "a.py": ""})
        self.assertFalse(f["strict"])

    def test_reexport_missing_is_not_strict(self):
        f, _ = checks({"pyproject.toml": toml([f"{k} = true" for k in FLAGS]), "a.py": ""})
        self.assertFalse(f["strict"])

    def test_flags_in_mypy_ini(self):
        ini = "[mypy]\n" + "".join(f"{k} = True\n" for k in FLAGS) + "implicit_reexport = False\n"
        f, _ = checks({"mypy.ini": ini, "setup.py": "", "a.py": ""})
        self.assertTrue(f["strict"])

    def test_an_override_relaxing_the_component_still_wins(self):
        text = toml([f"{k} = true" for k in FLAGS] + ["no_implicit_reexport = true"]) + \
            '\n[[tool.mypy.overrides]]\nmodule = "tests.*"\ndisallow_untyped_defs = false\n'
        f, _ = checks({"pyproject.toml": text, "tests/test_a.py": ""})
        self.assertFalse(f["strict"])
        self.assertIn("tests.*", f["strict_detail"])


class CommandLineStrictTest(unittest.TestCase):
    def test_strict_on_the_ci_command_line(self):
        f, got = checks({"pyproject.toml": toml(["check_untyped_defs = true"]), "src/a.py": "",
                         ".github/workflows/ci.yml": WF.format("mypy --strict src")})
        self.assertTrue(f["strict"])
        self.assertEqual(got["l2.typechecker_strict"].result, "pass")
        self.assertIn("ci.yml", f["strict_source"])

    def test_strict_through_uv_run(self):
        f, _ = checks({"pyproject.toml": toml([]), "a.py": "",
                       ".github/workflows/ci.yml": WF.format("uv run mypy --strict .")})
        self.assertTrue(f["strict"])

    def test_strict_command_that_does_not_reach_the_component(self):
        comp = {"name": "app", "paths": ["app/**"]}
        f, got = checks({"pyproject.toml": toml([]), "app/a.py": "", "tools/b.py": "",
                         ".github/workflows/ci.yml": WF.format("mypy --strict tools") + "      - run: mypy app\n"},
                        comp)
        self.assertFalse(f["strict"])
        self.assertEqual(got["l2.typechecker_strict"].result, "fail")

    def test_strict_after_double_dash_is_a_file_name(self):
        f, _ = checks({"pyproject.toml": toml([]), "a.py": "",
                       ".github/workflows/ci.yml": WF.format("mypy -- --strict")})
        self.assertFalse(f["strict"])

    def test_strict_in_a_make_target_ci_runs(self):
        f, _ = checks({"pyproject.toml": toml([]), "src/a.py": "", "Makefile": "types:\n\tmypy --strict src\n",
                       ".github/workflows/ci.yml": WF.format("make types")})
        self.assertTrue(f["strict"])
        # the audit follows the make recipe into CI's runs, so the recipe's own command can be the source
        self.assertRegex(f["strict_source"], r"make types|mypy --strict src")

    def test_strict_in_a_make_target_ci_never_runs(self):
        f, _ = checks({"pyproject.toml": toml([]), "src/a.py": "", "Makefile": "types:\n\tmypy --strict src\n",
                       ".github/workflows/ci.yml": WF.format("mypy src")})
        self.assertFalse(f["strict"])

    def test_strict_in_a_pre_commit_hook(self):
        hooks = ("repos:\n  - repo: https://github.com/pre-commit/mirrors-mypy\n    hooks:\n"
                 "      - id: mypy\n        args: [--strict]\n")
        f, got = checks({"pyproject.toml": toml([]), "a.py": "", ".pre-commit-config.yaml": hooks,
                         ".github/workflows/ci.yml": WF.format("pre-commit run --all-files")})
        self.assertTrue(f["strict"])
        self.assertEqual(got["l2.typechecker_strict"].result, "pass")

    def test_strict_in_a_hook_scoped_away_from_the_component(self):
        hooks = ("repos:\n  - repo: https://github.com/pre-commit/mirrors-mypy\n    hooks:\n"
                 "      - id: mypy\n        args: [--strict]\n        files: ^tools/\n")
        comp = {"name": "app", "paths": ["app/**"]}
        f, _ = checks({"pyproject.toml": toml([]), "app/a.py": "", "tools/b.py": "",
                       ".pre-commit-config.yaml": hooks,
                       ".github/workflows/ci.yml": WF.format("pre-commit run --all-files")}, comp)
        self.assertFalse(f["strict"])

    def test_command_line_strict_keeps_override_relaxation(self):
        text = toml([]) + '\n[[tool.mypy.overrides]]\nmodule = "tests.*"\nignore_errors = false\n' \
            'disallow_untyped_defs = false\n'
        f, _ = checks({"pyproject.toml": text, "tests/test_a.py": "",
                       ".github/workflows/ci.yml": WF.format("mypy --strict tests")})
        self.assertFalse(f["strict"])

    def test_command_line_strict_with_relaxed_global_section_stays_off(self):
        f, _ = checks({"pyproject.toml": toml(["disallow_untyped_defs = false"]), "a.py": "",
                       ".github/workflows/ci.yml": WF.format("mypy --strict .")})
        self.assertFalse(f["strict"])

    def test_pyright_is_not_made_strict_by_a_mypy_command(self):
        f, _ = checks({"pyrightconfig.json": "{}", "setup.py": "", "a.py": "",
                       ".github/workflows/ci.yml": WF.format("mypy --strict .")})
        self.assertFalse(f["strict"])


if __name__ == "__main__":
    unittest.main()
