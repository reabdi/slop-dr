"""Report shape (invented results and repos)."""
import unittest

from slopdr import audit
from tests.test_0220_p3 import RUN, _result
from tests.test_runners_tools import ci, run


def gap(comp, cid, detail="d"):
    return {"component": comp, "id": cid, "remedy": "", "detail": detail, "adoption": False}


def steps(lines):
    return [line for line in lines if line[:3] in ("1. ", "2. ", "3. ")]


class HeadlineTest(unittest.TestCase):
    """No "settle N checks" headline, no optional or docs-only Next step 1, the plain gate line."""

    def test_well_guarded_line(self):
        self.assertEqual(audit._headline(_result(RUN), None)[2], audit.WELL_GUARDED)

    def test_well_guarded_then_the_sharpest_weakened_gate(self):
        edge = {"kind": "weakened_gate", "component": "root", "components": ["root"], "text": "T",
                "headline": "root: ESLint warnings never fail", "evidence": "ci.yml:3"}
        lines = audit._headline(_result(RUN, found=[edge]), None)
        self.assertEqual(lines[2:4], [audit.WELL_GUARDED, "Sharpest edge: root: ESLint warnings never fail (ci.yml:3)"])
        self.assertFalse(any("ESLint" in line for line in steps(lines)))

    def test_no_settle_line_in_the_headline(self):
        result = _result({**RUN, "l2.linter_in_ci": "unknown"})
        lines = audit._headline(result, None)
        self.assertIn(audit.NOTHING_READ.format(n=1, s="", are="is"), lines)
        self.assertFalse(any("settle" in line.lower() for line in lines))

    def test_settle_line_leads_could_not_tell(self):
        files = {"pyproject.toml": "[project]\nname = 'a'\n[tool.ruff]\n", "a.py": "x = 1\n",
                 ".github/workflows/ci.yml": ci("./lint-all")}
        result = run(files, [{"name": "root", "stack": "python", "paths": ["**"]}])
        md = audit._markdown(result, "")
        tell = md.split(f"## {audit.COULD_NOT_TELL}\n\n", 1)[1]
        self.assertTrue(tell.startswith("Settle first: "), tell[:300])
        self.assertNotIn("Settle first", md.split("## ", 1)[0])

    def test_docs_component_is_never_next_step_1(self):
        result = _result(RUN)
        result["components"].append({"name": "docs-site", "stack": "typescript", "kind": "unclassified", "checks": []})
        result["gaps"] = [gap("docs-site", "l2.linter_configured", "no linter"), gap("root", "l2.linter_in_ci", "x")]
        self.assertTrue(steps(audit._headline(result, None))[0].startswith("1. root:"))

    def test_strictness_change_is_never_next_step_1(self):
        result = _result(RUN)
        result["gaps"] = [gap("root", "l2.typechecker_strict", "strict is off")]
        lines = audit._headline(result, None)
        self.assertEqual(steps(lines), [])
        self.assertIn(audit.NOT_FIRST_ONLY, lines)

    def test_real_fail_leads_with_no_line_over_it(self):
        result = _result({**RUN, "l2.linter_in_ci": "unknown"})
        result["gaps"] = [gap("root", "l2.typechecker_configured", "no type checker")]
        lines = audit._headline(result, None)
        self.assertEqual(lines[2:4], ["Next steps:", "1. root: no type checker"])


FILES = {"a/pyproject.toml": "[project]\nname = 'a'\n", "a/a.py": "x = 1\n",
         "b/pyproject.toml": "[project]\nname = 'b'\n", "b/b.py": "x = 1\n",
         ".travis.yml": "script: make\n", ".github/workflows/ci.yml": ci("echo hi")}
COMPS = [{"name": "a", "stack": "python", "paths": ["a/**"]}, {"name": "b", "stack": "python", "paths": ["b/**"]}]


class OtherCiTest(unittest.TestCase):
    """CI the audit does not read is said once, and its unknowns fold
    into one line."""

    def test_once_at_the_top_and_one_line(self):
        result = run(FILES, COMPS)
        self.assertEqual(result["other_ci"], ".travis.yml defines CI the audit does not read")
        waits = audit._foreign_waits(result)
        self.assertTrue(waits)
        head = audit._headline(result, None)
        self.assertIn(f"{len(waits)} in-CI checks are not graded: .travis.yml defines CI the audit does not read "
                      f"(under {audit.COULD_NOT_TELL}).", head)
        md = audit._markdown(result, "")
        tell = md.split(f"## {audit.COULD_NOT_TELL}\n\n", 1)[1]
        self.assertEqual(sum(".travis.yml" in line for line in tell.splitlines()), 1, tell)
        self.assertIn(f"- {len(waits)} in-CI checks of **a**, **b**: .travis.yml", tell)

    def test_none_without_another_ci_system(self):
        files = {k: v for k, v in FILES.items() if k != ".travis.yml"}
        result = run(files, COMPS)
        self.assertNotIn("other_ci", result)
        self.assertEqual(audit._foreign_waits(result), [])


if __name__ == "__main__":
    unittest.main()
