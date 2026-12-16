"""ty `src.exclude` entries written as `./dir/` (leading ./, trailing /) exclude that folder."""
import unittest

from tests.test_heldout_h3 import checks, comp


def configured(exclude):
    files = {"pyproject.toml": f"[tool.ty.src]\nexclude = [{exclude}]\n", "pkg/a.py": "x = 1\n",
             "other/b.py": "x = 1\n"}
    return checks(files, comp("pkg/**"))["l2.typechecker_configured"][0]


class TyExcludeTest(unittest.TestCase):
    def test_dot_slash_and_trailing_slash_exclude_the_folder(self):
        self.assertNotEqual(configured('"./pkg/"'), "pass")
        self.assertNotEqual(configured('"pkg/"'), "pass")
        self.assertNotEqual(configured('"pkg"'), "pass")

    def test_other_folders_leave_it_configured(self):
        self.assertEqual(configured('"./other/"'), "pass")


if __name__ == "__main__":
    unittest.main()
