"""A generic rule gap is no step, and the report lists
what the repo already enforces."""
import json
import unittest

from slopdr import audit
from tests.test_0360_e3 import PY_API, PY_CFG, PY_SRC, wf
from tests.test_runners_tools import run


class AuditPatchTest(unittest.TestCase):
    def test_generic_rule_gaps_leave_top_gaps_and_next_steps(self):
        r = run({"api/pyproject.toml": PY_CFG, **PY_SRC, "api/test_a.py": "def test(): pass\n",
                 ".github/workflows/ci.yml": wf("ruff check api", "pytest api")}, PY_API)
        shown, _ = audit._split(r)
        self.assertFalse([g for g in shown if g["id"] in ("l1.banned_api_list", "l1.boundaries_declared")], shown)
        self.assertTrue([g for g in r["gaps"] if g.get("generic")])  # still in audit.json

    def test_already_enforced_section(self):
        root = {"name": "root", "scripts": {"deps:check": "node scripts/check-cross-package-paths.mjs"}}
        files = {"package.json": json.dumps(root), "a.ts": "export const a = 1;\n"}
        r = run(files, [{"name": "app", "stack": "typescript", "paths": ["**"]}])
        md = audit._markdown(r, "", None, False)
        # An import guard beside the component's failing l1.boundaries_declared is not listed
        self.assertEqual(r["components"][0]["checks"][[k["id"] for k in r["components"][0]["checks"]].index(
            "l1.boundaries_declared")]["result"], "fail")
        self.assertNotIn("## Already enforced here", md)


if __name__ == "__main__":
    unittest.main()
