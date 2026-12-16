"""Usefulness design C (2026-11-24): one thing worth doing, chosen by rule, at the top of the headline."""
import unittest

from slopdr import audit


def finding(kind, comp, sources, headline="h", evidence="e", text="t"):
    return {"kind": kind, "component": comp, "components": [comp], "sources": sources, "headline": headline,
            "evidence": evidence, "text": text}


def gap(comp, cid="l1.banned_api_list", detail="d"):
    return {"component": comp, "id": cid, "detail": detail, "remedy": "r", "adoption": False, "priority": 9}


def result(found=(), gaps=(), checks=None):
    comp = {"name": "root", "stack": "python", "kind": "library",
            "checks": checks if checks is not None else [{"id": "l2.linter_in_ci", "result": "pass", "observed": False}]}
    return {"components": [comp], "config_reviewed": True, "config_committed": True, "findings": list(found),
            "gaps": list(gaps), "review_process": []}


class FirstItemTest(unittest.TestCase):
    def test_order_by_kind_then_source_files(self):
        found = [finding("strict_holes", "big", 500), finding("partial_scope", "a", 10),
                 finding("not_in_ci", "small", 5), finding("not_in_ci", "large", 50)]
        self.assertEqual(audit._first(result(found))["component"], "large")
        self.assertEqual(audit._first(result(found[:2]))["kind"], "partial_scope")

    def test_never_a_component_without_source_nor_a_test_only_strict_hole(self):
        found = [finding("not_in_ci", "shell", 0),
                 finding("strict_holes", "root", 40, text="root: mypy strict is on in pyproject.toml, but its "
                         "override for tests.* sets disallow_untyped_defs = false for 15 of this component's 39 files")]
        self.assertIsNone(audit._first(result(found)))

    def test_never_observed_checks_adoption_steps_or_weak_findings(self):
        found = [finding("unowned_package", None, 90), finding("suppressions", "root", 90)]
        self.assertIsNone(audit._first(result(found, [gap("root")])))

    def test_the_line_names_its_cost_from_the_table(self):
        lines = audit._headline(result([finding("not_in_ci", "b", 9, headline="b: eslint configured but not run in CI",
                                                evidence="eslint.config.js",
                                                text="b: eslint ... packages/b has no test:eslint script")]), None)
        self.assertIn("Worth doing first (one line in a package.json): b: eslint configured but not run in CI "
                      "(eslint.config.js)", lines)
        for kind in audit.FIRST_KINDS:
            self.assertIn(kind, audit.COST)

    def test_nothing_stands_out_only_when_lint_types_and_tests_run(self):
        ok = [{"id": i, "result": "pass", "observed": False}
              for i in ("l2.linter_in_ci", "l2.typechecker_in_ci", "l3.verify_in_ci")]
        self.assertIn(audit.WELL_GUARDED, audit._headline(result(checks=ok), None))
        unknown = ok[:2] + [{"id": "l3.verify_in_ci", "result": "unknown", "observed": False}]
        self.assertNotIn(audit.WELL_GUARDED, audit._headline(result(checks=unknown), None))

    def test_ranked_list_leads_with_the_pick_and_keeps_three_items(self):
        found = [finding("suppressions", "root", 9), finding("not_in_ci", "root", 9)]
        ranked = audit._ranked(result(found, [gap("root"), gap("root", "l1.boundaries_declared")]))
        self.assertEqual(ranked[0], ("finding", found[1]))
        lines = audit._headline(result(found, [gap("root"), gap("root", "l1.boundaries_declared")]), None)
        steps = [ln for ln in lines if ln[:3] in ("1. ", "2. ", "3. ")]
        self.assertEqual(len(steps), 2, lines)


if __name__ == "__main__":
    unittest.main()
