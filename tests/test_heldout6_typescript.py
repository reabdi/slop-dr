"""Plain tsc on a solution tsconfig checks nothing; type tests, test data and string
literals hold no suppressions; a script run through a launcher and a shell is followed."""
import json
import unittest

from slopdr import adapters, audit
from tests.test_heldout4_core import make_repo
from tests.test_heldout4_typescript import SRC, tc
from tests.test_runners_tools import ci, pkg

SOLUTION = {"files": [], "references": [{"path": "./tsconfig.app.json"}]}
APP = {"compilerOptions": {"strict": True}, "include": ["src"]}


class SolutionTsconfigTest(unittest.TestCase):
    def files(self, script):
        return {"tsconfig.json": json.dumps(SOLUTION), "tsconfig.app.json": json.dumps(APP), "src/a.ts": "x\n",
                "package.json": pkg(check=script), ".github/workflows/ci.yml": ci("npm run check")}

    def test_plain_tsc_on_a_solution_config_checks_nothing(self):
        for script in ("tsc", "tsc --noEmit", "tsc -p tsconfig.json"):
            self.assertEqual(tc(self.files(script), SRC)["l2.typechecker_in_ci"], "fail", script)

    def test_tsc_build_follows_the_references(self):
        for script in ("tsc -b", "tsc --build", "tsc -b tsconfig.json", "tsc -b --verbose"):
            self.assertEqual(tc(self.files(script), SRC)["l2.typechecker_in_ci"], "pass", script)

    def test_plain_tsc_in_ci_on_a_solution_config(self):
        files = self.files("tsc")
        files[".github/workflows/ci.yml"] = ci("npx tsc")
        self.assertEqual(tc(files, SRC)["l2.typechecker_in_ci"], "fail")
        files[".github/workflows/ci.yml"] = ci("npx tsc -b")
        self.assertEqual(tc(files, SRC)["l2.typechecker_in_ci"], "pass")


# the patterns built at run time: the repo's own ratchet does not skip strings
NQ, TI = "no" + "qa", "type: " + "ignore"
E = "// @ts-expect-error\nconst x: number = 'a'\n"


class TypeTestTest(unittest.TestCase):
    def test_type_test_layouts_are_not_counted(self):
        files = {"package.json": "{}", "src/a.ts": E, "tests/basic.test.tsx": "it('a', () => {\n" + E + "})\n",
                 "tests/types.test.tsx": "it('a', () => {\n" + E + "})\n",
                 "tests/middlewareTypes.test.tsx": "it('a', () => {\n" + E + "})\n",
                 "src/x.types.test.ts": E, "src/x.test-d.ts": E, "type-tests/a.ts": E, "types-tests/a.ts": E,
                 "test/types/a.ts": E, "tests/types/a.tsx": E,
                 "tests/only-types.test.ts": "import { assertType } from 'vitest'\n" + E}
        files["tests/types.test.tsx"] = E * 4  # a hot spot in a type test is no finding either
        r = audit.run_audit(make_repo(files), write=False)
        self.assertEqual(r["metrics"]["suppressions"], 2)  # the source file and the runtime test
        self.assertEqual([f for f in r["findings"] if f["kind"] == "suppressions"], [])

    def test_type_assertions_outside_a_test_file_still_count(self):
        self.assertFalse(audit.type_test("src/a.ts", "expectTypeOf(1)\n"))
        self.assertTrue(audit.type_test("tests/a.test.ts", "expectTypeOf(1)\n"))
        self.assertFalse(audit.type_test("tests/a.test.ts", "test('x', () => expectTypeOf(1))\n"))


class TestDataAndStringsTest(unittest.TestCase):
    def test_test_data_folders_are_not_counted(self):
        s = "x = 1  # NQ\n".replace("NQ", NQ)
        files = {"pyproject.toml": "", "src/a.py": s, "tests/data/a.py": s, "test/fixtures/b.py": s,
                 "src/__fixtures__/c.py": s, "pkg/testdata/d.py": s, "tests/test_a.py": s}
        r = audit.run_audit(make_repo(files), write=False)
        self.assertEqual(r["metrics"]["suppressions"], 2)

    def test_a_match_in_a_string_is_not_counted(self):
        files = {"pyproject.toml": "",
                 "src/a.py": "if c.startswith(('# type:', '# NQ')):\n"
                             "    pass\n"
                             "s = \"x  # TI\\n\"  # NQ: E501\n"  # the comment counts, the string not
                             "y = 'it''s'  # TI\n"
                             "z = a // b  # NQ\n".replace("NQ", NQ).replace("TI", TI)}
        r = audit.run_audit(make_repo(files), write=False)
        self.assertEqual(r["metrics"]["suppressions"], 3)
        files = {"package.json": "{}", "src/b.ts": "const s = '// @ts-ignore'\nconst t = `eslint-disable`\n"
                                                   "f(\"it's\") // eslint-disable-line\n"}
        r = audit.run_audit(make_repo(files), write=False)
        self.assertEqual(r["metrics"]["suppressions"], 1)

    def test_in_string(self):
        self.assertTrue(audit.in_string("x = '# zz'", 5))
        self.assertFalse(audit.in_string("x = 1  # zz", 7))
        self.assertFalse(audit.in_string("x = 'a'  # zz", 9))
        self.assertTrue(audit.in_string('x = "a \\" # zz"', 10))
        self.assertFalse(audit.in_string("/* eslint-disable */", 3))


class LauncherShellTest(unittest.TestCase):
    def test_a_launcher_then_a_shell_runs_the_script(self):
        for cmd in ("uv run bash scripts/test.sh", "poetry run sh scripts/test", "npx bash scripts/test.sh",
                    "uv run --python 3.12 bash -e scripts/test.sh x"):
            self.assertIn(adapters.script_path(cmd), ("scripts/test.sh", "scripts/test"), cmd)

    def test_a_launcher_alone_is_no_script(self):
        self.assertIsNone(adapters.script_path("uv run pytest tests"))
        self.assertIsNone(adapters.script_path("uv run bash -c 'pytest'"))


if __name__ == "__main__":
    unittest.main()
