"""A CI-run repo script that parses the repo's source and exits non-zero on
a finding is a custom rule, for the components whose files it reads; never by its name alone."""
import unittest

from tests.test_closed_world import checks, job

CHECKER = '''import ast
import sys
from pathlib import Path


def main() -> int:
    errors = []
    for path in sorted((Path(__file__).resolve().parent.parent / "tests").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        errors += [f"{path}: {n.name}" for n in tree.body if isinstance(n, ast.ClassDef) and n.name.startswith("x")]
    if errors:
        print("\\n".join(errors), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''
ARGV_CHECKER = CHECKER.replace('(Path(__file__).resolve().parent.parent / "tests")', "Path(sys.argv[1])")
APP = [{"name": "app", "paths": ["src/**", "tests/**"], "stack": "python"},
       {"name": "other", "paths": ["lib/**"], "stack": "python"}]
TREE = {"src/a.py": "x = 1\n", "tests/test_a.py": "def test_a():\n    pass\n", "lib/b.py": "y = 2\n"}


class CheckerScriptTest(unittest.TestCase):
    def result(self, script, cmd, name="app"):
        files = {**TREE, "scripts/check_x.py": script, ".github/workflows/ci.yml": job(cmd)}
        return checks(files, name, APP)["l2.custom_rules_present"]

    def test_an_ast_checker_ci_runs_is_a_custom_rule(self):
        got = self.result(CHECKER, "python scripts/check_x.py")
        self.assertEqual(got["result"], "pass")
        self.assertIn("scripts/check_x.py", got["detail"])
        self.assertEqual(self.result(CHECKER, "python scripts/check_x.py", "other")["result"], "fail")

    def test_the_paths_it_is_given_scope_it(self):
        self.assertEqual(self.result(ARGV_CHECKER, "uv run python scripts/check_x.py lib", "other")["result"], "pass")
        self.assertEqual(self.result(ARGV_CHECKER, "uv run python scripts/check_x.py lib")["result"], "fail")

    def test_name_alone_never_counts(self):
        for script in (CHECKER.replace("ast.parse(", "len("),  # parses nothing
                       CHECKER.replace("return 1", "return 0"),  # never fails
                       CHECKER.replace("raise SystemExit(main())", "main()"),
                       CHECKER.replace('/ "tests"', '/ "nothing-here"'),  # reads no repo source
                       "print('check')\n"):
            self.assertEqual(self.result(script, "python scripts/check_x.py")["result"], "fail", script[:60])
        self.assertEqual(self.result(CHECKER, "echo scripts/check_x.py")["result"], "fail")

    def test_a_js_parser_script_counts(self):
        js = ("import { parse } from '@babel/parser';\nimport { readFileSync } from 'node:fs';\n"
              "const ast = parse(readFileSync('src/a.js', 'utf8'));\nif (ast.program.body.length) process.exit(1);\n")
        files = {"src/a.js": "export const a = 1;\n", "package.json": '{"name": "x"}',
                 "scripts/check.mjs": js, ".github/workflows/ci.yml": job("node scripts/check.mjs")}
        comps = [{"name": "web", "paths": ["src/**"], "stack": "typescript"}]
        self.assertEqual(checks(files, "web", comps)["l2.custom_rules_present"]["result"], "pass")
        files["scripts/check.mjs"] = js.replace("@babel/parser", "./mine.mjs")
        self.assertEqual(checks(files, "web", comps)["l2.custom_rules_present"]["result"], "fail")

    def test_another_stack_or_the_scripts_own_folder_never_counts(self):
        js = ("import ts from 'typescript';\nimport { readFileSync } from 'node:fs';\n"
              "const f = ts.createSourceFile('x', readFileSync('crate/src/glue.js', 'utf8'));\n"
              "if (f.statements.length) process.exit(1);\n")
        files = {"crate/src/glue.js": "x\n", "crate/src/lib.rs": "pub fn a() {}\n", "package.json": '{"name": "x"}',
                 "scripts/check.mjs": js, ".github/workflows/ci.yml": job("node scripts/check.mjs")}
        comps = [{"name": "crate", "paths": ["crate/**"], "stack": "generic"},
                 {"name": "tools", "paths": ["scripts/**"], "stack": "typescript"}]
        self.assertEqual(checks(files, "crate", comps)["l2.custom_rules_present"]["result"], "fail")
        files["scripts/check.mjs"] = js.replace("crate/src/glue.js", "scripts")  # reads its own folder only
        self.assertEqual(checks(files, "tools", comps)["l2.custom_rules_present"]["result"], "fail")


if __name__ == "__main__":
    unittest.main()
