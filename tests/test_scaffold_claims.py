"""The stack scaffolds' and encode skill's statements about tool behaviour, as checked by running
the tools (versions are named at the top of each scaffold). These keep a wrong claim from
coming back, and feed each normalizer real output captured from those runs (invented code)."""
import unittest
from pathlib import Path

from slopdr.check import load_normalizer

ROOT = Path(__file__).resolve().parent.parent
STACKS = ROOT / "adapters" / "stacks"


def read(rel: str) -> str:
    """The file's text with all whitespace runs collapsed, so phrases can wrap anywhere."""
    return " ".join((ROOT / rel).read_text().split())


PY, TS, GEN = (f"adapters/stacks/{s}/scaffold.md" for s in ("python", "typescript", "generic"))
ENCODE = "skills/encode/SKILL.md"


class ClaimTexts(unittest.TestCase):
    def assertHas(self, rel, *phrases):
        text = read(rel)
        for p in phrases:
            self.assertIn(p, text, f"{rel} lost: {p}")

    def assertLacks(self, rel, *phrases):
        text = read(rel)
        for p in phrases:
            self.assertNotIn(p, text, f"{rel} again says: {p}")

    def test_versions_recorded(self):
        self.assertHas(PY, "Checked against Ruff 0.17.5, mypy 2.4.1")
        self.assertHas(TS, "Checked against ESLint 10.15", "TypeScript 5.9, 6.0 and 7.0")
        self.assertHas(GEN, "Checked against ast-grep 0.51.3")

    def test_python_mypy_skips_dot_folders(self):
        self.assertHas(PY, "mypy: nothing to add", "skips folders whose names start with `.`")
        self.assertLacks(PY, "[tool.mypy]", "`ruff check .` and `mypy .` do not")

    def test_python_pyright_never_analyzes_excluded_fixture(self):
        self.assertHas(PY, "replaces that default before pyright 1.1.414",
                       "even one named on the command line",
                       "`summary.filesAnalyzed` 0 there",
                       "inside the component's source tree")
        self.assertLacks(PY, "the exclude caught the fixture")

    def test_python_ruff_exclude_and_explicit_path(self):
        self.assertHas(PY, 'extend-exclude = [".slop-dr"]', "`exclude` replaces Ruff's default list",
                       "pass `--no-force-exclude`", "Make sure `TID251` is selected")

    def test_typescript_tsc_skips_dot_folders_and_fixture_tsconfig(self):
        self.assertHas(TS, "`tsconfig.json`: nothing to add", "(TS18003)", "TS5112",
                       '"include": ["*.ts"], "exclude": []}')
        self.assertLacks(TS, '"exclude": ["node_modules", ".slop-dr"]',
                         "`tsc` given a file name ignores `tsconfig.json` completely")

    def test_typescript_eslint_ignores(self):
        self.assertHas(TS, '`{ ignores: [".slop-dr/", ".claude/skills/verify-*/"] }`', "`File ignored because of a matching ignore pattern`",
                       "`File ignored by default`", "eslint --no-ignore --format json")
        self.assertLacks(TS, "add `\".slop-dr/\"` to `ignorePatterns`")

    def test_generic_scope_and_metavariables(self):
        self.assertHas(GEN, "(an `ignores:`-only rule still does)",
                       "`$` followed by an upper-case letter or `_` starts a metavariable",
                       "`\"$ID\"` matches any string", "crosses `/`", "--debug-query=ast")
        self.assertLacks(GEN, "does not parse as written",
                         "A rule with `files:` or `ignores:` only matches files inside that scope")

    def test_encode_matches_scaffolds(self):
        self.assertHas(ENCODE, "`ruff check .` or `eslint .` (flat config) does not",
                       "pyright with its default exclude already skip folders",
                       "whose `files:` globs do not cover `.slop-dr/rules/fixtures/`")
        self.assertLacks(ENCODE, "`mypy .`, or `tsc` does not",
                         "scoped with `files:` or `ignores:` never matches")


# Real output, captured from the runs; machine paths replaced by /repo.
RUFF = '[{"cell":null,"code":"E402","end_location":{"column":10,"row":4},"filename":"/repo/app/main.py","fix":null,"location":{"column":1,"row":4},"message":"Module level import not at top of file","name":"module-import-not-at-top-of-file","noqa_row":4,"severity":"error","url":"https://docs.astral.sh/ruff/rules/module-import-not-at-top-of-file"},{"cell":null,"code":"F401","end_location":{"column":10,"row":4},"filename":"/repo/app/main.py","fix":{"applicability":"safe","edits":[{"content":"","end_location":{"column":1,"row":5},"location":{"column":1,"row":4}}],"message":"Remove unused import: `os`"},"location":{"column":8,"row":4},"message":"`os` imported but unused","name":"unused-import","noqa_row":4,"severity":"error","url":"https://docs.astral.sh/ruff/rules/unused-import"}]'
RUFF_SYNTAX = '[{"cell":null,"code":"invalid-syntax","end_location":{"column":6,"row":1},"filename":"/repo/app/broken.py","fix":null,"location":{"column":5,"row":1},"message":"Expected an identifier","name":"invalid-syntax","noqa_row":null,"severity":"error","url":null}]'
PYRIGHT = '{"version":"1.1.414","time":"1795075512533","generalDiagnostics":[{"file":"/repo/app/main.py","severity":"error","message":"Argument of type \\"Literal[\'no\']\\" cannot be assigned to parameter \\"a\\" of type \\"int\\" in function \\"g\\"\\n\\u00a0\\u00a0\\"Literal[\'no\']\\" is not assignable to \\"int\\"","range":{"start":{"line":2,"character":2},"end":{"line":2,"character":6}},"rule":"reportArgumentType"}],"summary":{"filesAnalyzed":2,"errorCount":1,"warningCount":0,"informationCount":0,"timeInSec":0.453}}'
MYPY = '.slop-dr/rules/fixtures/no-raw-requests/bad.py:1: error: Library stubs not installed for "requests"  [import-untyped]\n.slop-dr/rules/fixtures/no-raw-requests/bad.py:1: note: Hint: "python3 -m pip install types-requests"\n.slop-dr/rules/fixtures/no-raw-requests/bad.py:1: note: (or run "mypy --install-types" to install all missing stub packages)\n.slop-dr/rules/fixtures/no-raw-requests/bad.py:1: note: See https://mypy.readthedocs.io/en/stable/running_mypy.html#missing-imports\n.slop-dr/rules/fixtures/no-raw-requests/bad.py:3: error: Incompatible types in assignment (expression has type "str", variable has type "int")  [assignment]\nFound 2 errors in 1 file (checked 1 source file)\n'
ESLINT = '[{"filePath":"/repo/src/a.ts","messages":[],"suppressedMessages":[],"errorCount":0,"fatalErrorCount":0,"warningCount":0,"fixableErrorCount":0,"fixableWarningCount":0,"usedDeprecatedRules":[]},{"filePath":"/repo/src/c.ts","messages":[{"ruleId":"no-restricted-imports","severity":2,"message":"\'axios\' import is restricted from being used. Use the shared client from src/lib/http.ts; it adds auth headers, retries, and timeouts.","line":1,"column":1,"messageId":"pathWithCustomMessage","endLine":1,"endColumn":27}],"suppressedMessages":[],"errorCount":1,"fatalErrorCount":0,"warningCount":0,"fixableErrorCount":0,"fixableWarningCount":0,"source":"import axios from \\"axios\\";\\nexport { axios };\\n","usedDeprecatedRules":[]}]'
TSC = "src/b.ts(1,14): error TS2322: Type 'number' is not assignable to type 'string'.\nsrc/b.ts(3,3): error TS2345: Argument of type 'string' is not assignable to parameter of type 'number'.\n"
AST_GREP = '[{"text":"setTimeout(run, 10)","range":{"byteOffset":{"start":0,"end":19},"start":{"line":0,"column":0},"end":{"line":0,"column":19}},"file":"src/jobs/run.ts","lines":"setTimeout(run, 10);","charCount":{"leading":0,"trailing":1},"language":"TypeScript","metaVariables":{"single":{},"multi":{"ARGS":[{"text":"run","range":{"byteOffset":{"start":11,"end":14},"start":{"line":0,"column":11},"end":{"line":0,"column":14}}}]},"transformed":{}},"ruleId":"no-raw-timeout","severity":"error","note":null,"message":"Use the shared scheduler from src/lib/schedule.ts so timers are cancelled on shutdown.","labels":[{"text":"setTimeout(run, 10)","range":{"byteOffset":{"start":0,"end":19},"start":{"line":0,"column":0},"end":{"line":0,"column":19}},"style":"primary"}]}]'


class RealOutputNormalizes(unittest.TestCase):
    def norm(self, stack, fmt, out):
        return load_normalizer(fmt, STACKS / stack / "normalizers")(out)

    def test_ruff(self):
        self.assertEqual(
            [(v["rule"], v["path"], v["line"]) for v in self.norm("python", "ruff", RUFF)],
            [("E402", "/repo/app/main.py", 4), ("F401", "/repo/app/main.py", 4)])
        # Ruff 0.17 reports a syntax error with code "invalid-syntax", not null.
        self.assertEqual(self.norm("python", "ruff", RUFF_SYNTAX)[0]["rule"], "invalid-syntax")

    def test_mypy_skips_notes_and_summary(self):
        self.assertEqual(
            [(v["rule"], v["line"]) for v in self.norm("python", "mypy", MYPY)],
            [("import-untyped", 1), ("assignment", 3)])

    def test_pyright(self):
        [v] = self.norm("python", "pyright", PYRIGHT)
        self.assertEqual((v["rule"], v["path"], v["line"]), ("reportArgumentType", "/repo/app/main.py", 3))

    def test_eslint(self):
        [v] = self.norm("typescript", "eslint", ESLINT)
        self.assertEqual((v["rule"], v["path"], v["line"]), ("no-restricted-imports", "/repo/src/c.ts", 1))
        self.assertIn("Use the shared client", v["message"])

    def test_tsc(self):
        self.assertEqual(
            [(v["rule"], v["path"], v["line"]) for v in self.norm("typescript", "tsc", TSC)],
            [("TS2322", "src/b.ts", 1), ("TS2345", "src/b.ts", 3)])

    def test_ast_grep(self):
        [v] = self.norm("generic", "ast_grep", AST_GREP)
        self.assertEqual((v["rule"], v["path"], v["line"]), ("no-raw-timeout", "src/jobs/run.ts", 1))


if __name__ == "__main__":
    unittest.main()
