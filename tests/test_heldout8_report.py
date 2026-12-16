"""The report (suppressions policing, next steps, workspace members, type tests)."""
import json
import unittest

from slopdr import audit
from tests.helpers import make_repo

# built, so the repo's own suppression scan does not count them
NOQA, IGNORE = "# no" + "qa", "# type: " + "ignore"
EXPECT_ERROR, TS_IGNORE = "// @ts-" + "expect-error", "// @ts-" + "ignore"

PYPROJECT = """[project]
name = "app"
version = "1"

[tool.ruff.lint]
extend-select = ["RUF100"]

[tool.mypy]
warn_unused_ignores = true
"""
WORKFLOW = """on: [push, pull_request]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - run: ruff check .
      - run: mypy app
      - run: pytest
"""
SOURCE = "".join(f"x{i} = 1  {IGNORE}\n" for i in range(3)) + f"y = 1  {NOQA}\n"
PY = {"pyproject.toml": PYPROJECT, "app/__init__.py": "", "app/core.py": SOURCE,
      "tests/test_core.py": f"import os  {NOQA}\n\ndef test_x():\n    assert True\n",
      ".github/workflows/ci.yml": WORKFLOW}


def suppressions(files):
    found = [f for f in audit.run_audit(make_repo(files), write=False)["findings"] if f["kind"] == "suppressions"]
    return found[0]["text"] if found else None


class SuppressionPolicingTest(unittest.TestCase):  # design G
    def test_source_split_from_tests(self):
        self.assertIn("5 suppression comments (4 in source, 1 in tests)", suppressions(PY))

    def test_names_policing_that_runs_in_ci(self):
        text = suppressions(PY)
        self.assertIn("stale type-ignore comments already fail CI (mypy warn_unused_ignores)", text)
        self.assertIn("stale noqa comments already fail CI (ruff RUF100)", text)

    def test_mypy_strict_counts(self):
        text = suppressions({**PY, "pyproject.toml": PYPROJECT.replace("warn_unused_ignores", "strict")})
        self.assertIn("stale type-ignore comments already fail CI (mypy strict)", text)

    def test_policing_not_run_in_ci_is_not_named(self):
        text = suppressions({**PY, ".github/workflows/ci.yml": WORKFLOW.replace("      - run: mypy app\n", "")})
        self.assertNotIn("mypy", text)
        self.assertIn("(ruff RUF100)", text)

    def test_policing_switched_off_is_not_named(self):
        text = suppressions({**PY, "pyproject.toml": PYPROJECT.replace("true", "false")
                             .replace('extend-select = ["RUF100"]', 'select = ["RUF"]\nignore = ["RUF100"]')})
        self.assertNotIn("already fail CI", text)

    def test_module_override_turning_it_off_is_not_named(self):  # fastapi
        text = suppressions({**PY, "pyproject.toml": PYPROJECT.replace("warn_unused_ignores", "strict")
                             + '\n[[tool.mypy.overrides]]\nmodule = "app.x"\nwarn_unused_ignores = false\n'})
        self.assertNotIn("mypy", text)

    def test_run_by_pre_commit_counts(self):  # pip: the credited tool runs through a pre-commit hook
        files = {**PY, ".github/workflows/ci.yml": WORKFLOW.replace("ruff check .", "pre-commit run --all-files")
                 .replace("      - run: mypy app\n", ""),
                 ".pre-commit-config.yaml": "repos:\n  - repo: https://github.com/astral-sh/ruff-pre-commit\n"
                 "    rev: v0.6.0\n    hooks:\n      - id: ruff\n"}
        self.assertIn("(ruff RUF100)", suppressions(files))

    def test_ruf_prefix_and_all_count(self):
        for select in ('select = ["E", "RUF"]', 'select = ["ALL"]'):
            text = suppressions({**PY, "pyproject.toml": PYPROJECT.replace('extend-select = ["RUF100"]', select)})
            self.assertIn("(ruff RUF100)", text, select)

    def test_ignore_without_code(self):
        text = suppressions({**PY, "pyproject.toml": PYPROJECT.replace(
            "warn_unused_ignores = true", 'enable_error_code = ["ignore-without-code"]')})
        self.assertIn("type-ignore comments without an error code already fail CI (mypy ignore-without-code)", text)
        self.assertNotIn("stale type-ignore", text)

    def test_mypy_ini_and_pyright(self):
        files = {**PY, "pyproject.toml": "[project]\nname = 'app'\n",
                 "mypy.ini": "[mypy]\nwarn_unused_ignores = True\n"}
        self.assertIn("(mypy warn_unused_ignores)", suppressions(files))
        files = {**PY, "pyproject.toml": "[project]\nname = 'app'\n",
                 "pyrightconfig.json": json.dumps({"reportUnnecessaryTypeIgnoreComment": "error"}),
                 ".github/workflows/ci.yml": WORKFLOW.replace("mypy app", "pyright")}
        self.assertIn("stale type-ignore comments already fail CI (pyright reportUnnecessaryTypeIgnoreComment)",
                      suppressions(files))
        files["pyrightconfig.json"] = json.dumps({"reportUnnecessaryTypeIgnoreComment": "warning"})
        self.assertNotIn("pyright", suppressions(files))  # a warning does not fail pyright's run

    def test_eslint_and_tsc(self):
        files = {"package.json": json.dumps({"name": "x", "scripts": {"lint": "eslint .", "typecheck": "tsc"}}),
                 "tsconfig.json": json.dumps({"compilerOptions": {"strict": True}}),
                 "eslint.config.js": "export default [{ linterOptions: { reportUnusedDisableDirectives: 'error' } }];\n",
                 "src/a.ts": "".join(f"// eslint-disable-next-line\nconst a{i} = 1;\n" for i in range(3))
                 + f"{EXPECT_ERROR}\nconst b: number = 'x';\n",
                 ".github/workflows/ci.yml": "on: [pull_request]\njobs:\n  t:\n    runs-on: ubuntu-latest\n"
                 "    steps:\n      - run: npx eslint .\n      - run: npx tsc --noEmit\n"}
        text = suppressions(files)
        self.assertIn("stale eslint-disable comments already fail CI (ESLint reportUnusedDisableDirectives)", text)
        self.assertIn("stale ts-expect-error comments already fail CI (tsc)", text)


def section(md: str, heading: str) -> list[str]:
    return md.split(f"\n{heading}\n\n", 1)[1].split("\n\n", 1)[0].splitlines()


def two_packages():
    pyproject = "[project]\nname = '{0}'\n[tool.ruff]\n"
    return {"a/pyproject.toml": pyproject.format("a"), "a/a/__init__.py": "x = 1\n",
            "b/pyproject.toml": pyproject.format("b"), "b/b/__init__.py": "x = 1\n",
            ".slop-dr/config.json": json.dumps({"version": 1, "components": [
                {"name": "a", "stack": "python", "paths": ["a/**"]},
                {"name": "b", "stack": "python", "paths": ["b/**"]}]})}


class NextStepsTest(unittest.TestCase):  # design H
    def test_next_steps_grouped_by_check(self):
        repo = make_repo(two_packages())
        audit.run_audit(repo, full=True)
        lines = section((repo / ".slop-dr/audit.md").read_text(), "## Next steps")
        self.assertIn("- a, b layer 1 -> level 1: l1.banned_api_list, l1.boundaries_declared", lines)
        self.assertFalse([ln for ln in lines if ln.startswith(("- a layer", "- b layer"))], lines)

    def test_headline_steps_wrap_instead_of_cut(self):
        result = audit.run_audit(make_repo(two_packages()), write=False)
        result["findings"] = []
        result["gaps"][0]["detail"] = "word " * 30 + "END"
        result["gaps"][0]["remedy"] = "Fix it with /slop-dr:encode."
        lines = audit._headline(result, None)
        at = next(i for i, ln in enumerate(lines) if ln[:3] in ("1. ", "2. ", "3. ") and "word" in ln)
        self.assertTrue(lines[at + 1].startswith("   "), lines)
        self.assertIn("END (fix: /slop-dr:encode)", lines[at + 1])
        self.assertNotIn("...", "\n".join(lines))
        self.assertTrue(all(len(ln) <= audit.HEADLINE_WIDTH for ln in lines), lines)

    def test_adopting_numbering_runs_on(self):
        md = audit._markdown(audit.run_audit(make_repo(PY), write=False), "", full=True)
        lines = section(md, f"## {audit.ADOPTING}")
        self.assertTrue(all(ln[0].isdigit() for ln in lines), lines)
        self.assertEqual([int(ln.split(".")[0]) for ln in lines], list(range(1, len(lines) + 1)))
        self.assertTrue(any("review.tier_in_ci" in ln for ln in lines), lines)


def pkg(name):
    return json.dumps({"name": name})


def workspace(extra):
    return {"package.json": json.dumps({"name": "root", "private": True}),
            "pnpm-workspace.yaml": "packages:\n  - 'packages/*'\n  - 'shim'\n  - 'reexport'\n  - 'test/e2e/site'\n",
            "packages/a/package.json": pkg("a"), "packages/a/src/index.ts": "export const a = 1;\n",
            "packages/b/package.json": pkg("b"), "packages/b/src/index.ts": "export const b = 2;\n",
            "shim/package.json": json.dumps({"private": True, "main": "../dist/shim/index.js"}),
            "reexport/package.json": pkg("reexport"),
            "reexport/index.js": "// shim\nexport * from '../packages/a/src/index';\nexport { b } from 'b';\n",
            "test/e2e/site/package.json": pkg("site"), "test/e2e/site/app/page.tsx": "export default 1;\n",
            **extra}


def boundaries(files):
    found = [f for f in audit.run_audit(make_repo(files), write=False)["findings"] if f["kind"] == "no_boundaries"]
    return found[0]["text"] if found else None


class WorkspaceMembersTest(unittest.TestCase):
    def test_only_members_with_source_of_their_own_count(self):
        text = boundaries(workspace({}))
        self.assertIn("2 workspace packages (packages/a, packages/b)", text)

    def test_shims_and_test_apps_alone_are_no_finding(self):
        files = workspace({})
        for f in ("packages/b/package.json", "packages/b/src/index.ts"):
            del files[f]
        self.assertIsNone(boundaries(files))

    def test_a_package_named_testing_counts(self):  # @nestjs/testing
        text = boundaries(workspace({"packages/testing/package.json": pkg("testing"),
                                     "packages/testing/index.ts": "export const t = 1;\n"}))
        self.assertIn("3 workspace packages", text)

    def test_a_member_with_code_beside_its_reexports_counts(self):
        text = boundaries(workspace({"reexport/extra.js": "export const c = () => 3;\n"}))
        self.assertIn("3 workspace packages", text)


def counted(files):
    return audit.run_audit(make_repo({"package.json": json.dumps({"name": "x"}), **files}),
                           write=False)["metrics"]["suppressions"]


class TypeTestLayoutsTest(unittest.TestCase):  # test/type/* and other layouts
    def test_a_type_folder_under_tests_is_a_type_test(self):
        body = f"{EXPECT_ERROR}\nmutate(async () => 1)\n"
        self.assertEqual(counted({"test/type/mutate.ts": body, "__tests__/types/a.tsx": body,
                                  "src/types/b.test.ts": body}), 0)
        self.assertTrue(audit.type_test("test/type/config.tsx", ""))
        self.assertFalse(audit.type_test("src/types/index.ts", ""))  # source, not a test
        self.assertFalse(audit.type_test("src/prototype/a.test.ts", ""))

    def test_a_line_asserting_a_type_in_a_runtime_test_is_not_counted(self):
        body = (f"it('x', () => {{\n  {EXPECT_ERROR}\n  expectTypeOf(f(1)).toEqualTypeOf<string>()\n"
                f"  {TS_IGNORE} the next line asserts\n\n  assertType<number>(g())\n"
                f"  {EXPECT_ERROR}\n  window.x = 1\n}})\n")
        self.assertEqual(counted({"tests/basic.test.tsx": body}), 1)

    def test_outside_a_test_file_it_still_counts(self):
        self.assertEqual(counted({"src/a.ts": f"{EXPECT_ERROR}\nexpectTypeOf(1).toBeNumber()\n"}), 1)


if __name__ == "__main__":
    unittest.main()
