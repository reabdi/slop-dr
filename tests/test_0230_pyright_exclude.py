"""A pyright / basedpyright `exclude` that covers a component's files leaves it unchecked."""
import unittest

from tests.test_heldout_h3 import checks, comp


def got(files, path="ext/**"):
    return checks(files, comp(path))


class PyrightExcludeTest(unittest.TestCase):
    def files(self, table="pyright"):
        return {"pyproject.toml": f'[tool.{table}]\ninclude = ["."]\nexclude = ["ext", "**/__pycache__"]\n'
                                  'typeCheckingMode = "strict"\n',
                "core/a.py": "x = 1\n", "ext/b.py": "x = 1\n", "ext/sub/c.py": "x = 1\n"}

    def test_pyproject_exclude_covers_the_component(self):
        for table in ("pyright", "basedpyright"):
            c = got(self.files(table))
            self.assertEqual(c["l2.typechecker_configured"][0], "fail", table)
            self.assertIn("exclude", c["l2.typechecker_configured"][1])
            self.assertNotEqual(c["l2.typechecker_strict"][0], "pass", table)

    def test_other_component_still_checked_and_strict(self):
        c = got(self.files(), "core/**")
        self.assertEqual(c["l2.typechecker_configured"][0], "pass")
        self.assertEqual(c["l2.typechecker_strict"][0], "pass")

    def test_pyrightconfig_json_exclude(self):
        files = {"pyrightconfig.json": '{"exclude": ["./ext/"], "typeCheckingMode": "strict"}',
                 "core/a.py": "x = 1\n", "ext/b.py": "x = 1\n"}
        self.assertEqual(got(files)["l2.typechecker_configured"][0], "fail")
        self.assertEqual(got(files, "core/**")["l2.typechecker_configured"][0], "pass")

    def test_exclude_of_part_leaves_it_configured(self):
        files = {"pyrightconfig.json": '{"exclude": ["ext/sub"]}', "ext/b.py": "x = 1\n", "ext/sub/c.py": "x\n"}
        self.assertEqual(got(files)["l2.typechecker_configured"][0], "pass")


class PyrightExtendsTest(unittest.TestCase):
    def test_strict_from_the_extended_pyproject(self):
        files = {"py/pyproject.toml": '[tool.pyright]\ntypeCheckingMode = "strict"\n',
                 "py/pkgs/a/pyproject.toml": '[project]\nname = "a"\n[tool.pyright]\nextends = "../../pyproject.toml"\n'
                                             'include = ["src"]\n',
                 "py/pkgs/a/src/m.py": "x = 1\n"}
        self.assertEqual(checks(files, comp("py/pkgs/a/**"))["l2.typechecker_strict"][0], "pass")

    def test_extended_json_and_own_mode_wins(self):
        files = {"base.json": '{"typeCheckingMode": "strict"}',
                 "a/pyrightconfig.json": '{"extends": "../base.json"}', "a/m.py": "x = 1\n",
                 "b/pyrightconfig.json": '{"extends": "../base.json", "typeCheckingMode": "basic"}', "b/m.py": "x\n"}
        self.assertEqual(checks(files, comp("a/**"))["l2.typechecker_strict"][0], "pass")
        self.assertNotEqual(checks(files, comp("b/**"))["l2.typechecker_strict"][0], "pass")

    def test_extends_outside_the_repo_is_not_strict(self):
        files = {"a/pyrightconfig.json": '{"extends": "../../elsewhere.json"}', "a/m.py": "x = 1\n"}
        self.assertNotEqual(checks(files, comp("a/**"))["l2.typechecker_strict"][0], "pass")


if __name__ == "__main__":
    unittest.main()
