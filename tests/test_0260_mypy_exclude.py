"""mypy's `exclude` leaves files out of the partial_scope count when mypy discovers them from a
directory; a file named outright is still checked (mypy docs, "exclude")."""
import unittest

from tests.test_runners_tools import ci, run

PY = {"pyproject.toml": "[project]\nname = 'p'\n[tool.ruff]\n[tool.mypy]\nstrict = true\nfiles = ['src']\n"
                        "exclude = ['^src/legacy/']\n",
      "src/p/a.py": "x = 1\n", **{f"src/legacy/v{i}.py": "x = 1\n" for i in range(3)}}
COMP = [{"name": "root", "stack": "python", "paths": ["**"]}]


def partial(files):
    return [f["text"] for f in run(files, COMP)["findings"] if f["kind"] == "partial_scope"]


class MypyExcludeTest(unittest.TestCase):
    def test_exclude_drops_discovered_files(self):
        self.assertEqual(partial({**PY, ".github/workflows/ci.yml": ci("mypy")}),
                         ["root: mypy in CI covers 1 of 4 source files"])

    def test_without_exclude_all_are_covered(self):
        toml = PY["pyproject.toml"].replace("exclude = ['^src/legacy/']\n", "")
        self.assertEqual(partial({**PY, "pyproject.toml": toml, ".github/workflows/ci.yml": ci("mypy")}), [])

    def test_a_file_named_outright_is_checked(self):
        cmd = "mypy src/p/a.py src/legacy/v0.py src/legacy/v1.py src/legacy/v2.py"
        self.assertEqual(partial({**PY, ".github/workflows/ci.yml": ci(cmd)}), [])


if __name__ == "__main__":
    unittest.main()
