"""The headline and the wording of findings."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from slopdr import audit, findings
from tests.helpers import make_repo

UMAMI = ("tsc strict is on in tsconfig.json, but tsconfig.json sets noImplicitAny: false, strictNullChecks: false, "
         "which switches part of it back off")


def result(in_ci: str, detail: str = UMAMI) -> dict:
    return {"components": [{"name": "root", "checks": [{"id": "l2.typechecker_in_ci", "result": in_ci}]}],
            "gaps": [{"id": "l2.typechecker_strict", "component": "root", "detail": detail}]}


class StrictHolesTest(unittest.TestCase):
    def setUp(self):
        self.repo = Path(tempfile.mkdtemp())
        (self.repo / "tsconfig.json").write_text('{\n  "compilerOptions": {\n    "strict": true,\n'
                                                 '    "noImplicitAny": false,\n    "strictNullChecks": false\n  }\n}\n')

    def test_no_strict_hole_while_the_checker_is_not_in_ci(self):
        # tightening a checker CI never runs changes nothing
        self.assertEqual(findings._strict_holes(self.repo, result("fail")), [])

    def test_unknown_checker_shows_the_hole_uncertain_and_never_first(self):
        # CI the audit cannot read may run tsc; the hole shows, never claiming the checker runs
        got = findings._strict_holes(self.repo, result("unknown"))
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0]["uncertain"])
        self.assertTrue(got[0]["text"].endswith(findings.CHECKER_UNSURE), got[0]["text"])
        self.assertTrue(got[0]["headline"].endswith("(whether CI runs it is unknown)"), got[0]["headline"])
        self.assertIsNone(audit._first({"findings": [dict(got[0], sources=9)]}))
        self.assertNotIn("uncertain", findings._strict_holes(self.repo, result("pass"))[0])
        # nor the first item of Next steps: the repo's own gaps come before it
        gap = {"component": "root", "id": "l1.banned_api_list", "detail": "d", "remedy": "r", "adoption": False,
               "priority": 9}
        res = {"components": [], "findings": [dict(got[0], sources=9)], "gaps": [gap], "config_committed": True}
        self.assertEqual([kind for kind, _ in audit._ranked(res)], ["gap", "finding"])

    def test_strict_hole_names_every_flag_when_the_checker_runs(self):
        got = findings._strict_holes(self.repo, result("pass"))
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["headline"], "root: tsc strict mode has holes (noImplicitAny, strictNullChecks off)")
        self.assertEqual(got[0]["evidence"], "tsconfig.json:4")

    def test_strict_null_checks_is_a_migration_not_one_setting(self):
        f = findings._strict_holes(self.repo, result("pass"))[0]
        self.assertEqual(audit._cost(f), audit.MIGRATION_COST)
        one = findings._strict_holes(self.repo, result("pass", UMAMI.replace(", strictNullChecks: false", "")))[0]
        self.assertEqual(audit._cost(one), audit.COST["strict_holes"])


class UncertainNotInCiTest(unittest.TestCase):
    """A config no CI command the audit read runs is uncertain while an in-CI check is unknown."""
    ITEMS = (("root", "mypy is configured (mypy.ini) but no CI workflow runs it", "mypy configured but not run in CI",
              "mypy.ini"),
             (None, "pre-commit hooks (ruff) run in no CI workflow, and the repo shows no sign of pre-commit.ci",
              "pre-commit hooks run in no CI workflow", ".pre-commit-config.yaml"))

    def found(self, verdict):
        res = {"gaps": [], "components": [{"name": "root", "checks": [{"id": "l2.linter_in_ci", "result": verdict}]}]}
        with mock.patch.object(findings, "_configs_not_run", return_value=self.ITEMS), \
                mock.patch.object(findings, "_commented_steps", return_value=[]):
            return findings._not_in_ci(Path("."), [], {"root": {}}, res, {})

    def test_worded_as_uncertain_and_never_first(self):
        got = self.found("unknown")
        self.assertTrue(all(f["uncertain"] and f["text"].endswith(findings.UNSURE_TEXT) for f in got), got)
        self.assertEqual([f["headline"] for f in got], ["root: mypy configured but maybe not run in CI",
                                                         "pre-commit hooks may run in no CI workflow"])
        self.assertIsNone(audit._first({"findings": [dict(f, sources=9) for f in got]}))

    def test_stated_as_fact_when_ci_was_read(self):
        got = self.found("pass")
        self.assertFalse(any("uncertain" in f for f in got))
        self.assertEqual(got[0]["headline"], "root: mypy configured but not run in CI")


class StrictWordingTest(unittest.TestCase):
    """A strict config is configured strict; whether CI runs it is a separate fact."""
    def detail(self, detail, in_ci):
        res = {"components": [{"name": "root", "checks": [
            {"id": "l2.typechecker_strict", "result": "pass", "detail": detail},
            {"id": "l2.typechecker_in_ci", "result": in_ci}]}]}
        findings._strict_wording(res)
        return res["components"][0]["checks"][0]["detail"]

    def test_configured_strict_never_runs_in_strict_mode(self):
        self.assertEqual(self.detail("the type checker runs in strict mode (pyproject.toml)", "pass"),
                         "the type checker is configured strict (pyproject.toml)")
        self.assertEqual(self.detail("the type checker runs in strict mode", "unknown"),
                         "the type checker is configured strict; whether CI runs the type checker is under Could not tell")
        self.assertEqual(self.detail("the type checker runs in strict mode", "fail"),
                         "the type checker is configured strict; CI does not run the type checker")
        self.assertEqual(self.detail("the type checker runs in strict mode (CI passes --strict in ci.yml: mypy --strict)",
                                     "pass"), "CI runs the type checker with --strict (in ci.yml: mypy --strict)")


class PlainReasonTest(unittest.TestCase):
    def test_no_raw_expressions_and_the_cut_list_points_at_audit_json(self):
        got = audit._plain("CI runs just (main.yml: just python=${{ matrix.py || 'x' }} cov), which the audit does "
                           "not follow; CI runs commands the audit cannot read, which could run the tests (a; b; c; "
                           "and 26 more)")
        self.assertNotIn("${{", got)
        self.assertIn("just python=<expression> cov", got)
        self.assertTrue(got.endswith("and 26 more, all under unread_ci in .slop-dr/audit.json)"), got)

    def test_audit_json_holds_every_unread_command(self):
        wf = ("on: [push, pull_request]\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n"
              + "".join(f"      - run: ./tool{i}\n" for i in range(5)))
        repo = make_repo({"pyproject.toml": "[project]\nname = 'a'\n", "a/__init__.py": "",
                          ".github/workflows/ci.yml": wf})
        comp = audit.run_audit(repo, write=False)["components"][0]
        self.assertIn({"workflow": "ci.yml", "command": "./tool4"}, comp["unread_ci"], comp["unread_ci"])


class KindKeepsTheSuiteTest(unittest.TestCase):
    """Setting a ui or agent-pipeline kind fails l3.verify_in_ci (verify.py), and the
    detail still says the same tests run in CI."""
    def test_fail_names_the_suite_that_runs(self):
        ci = "on: [push, pull_request]\njobs:\n  j:\n    runs-on: x\n    steps:\n      - run: pytest\n"
        for kind in ("ui", "agent-pipeline"):
            repo = make_repo({"pyproject.toml": "[project]\nname = 'a'\n", "lib/a.py": "x = 1\n",
                              "tests/test_a.py": "def test(): pass\n", ".github/workflows/ci.yml": ci,
                              ".slop-dr/config.json": json.dumps({"version": 1, "components": [
                                  {"name": "lib", "kind": kind, "stack": "python", "paths": ["**"]}]})})
            comp = audit.run_audit(repo, write=False)["components"][0]
            k = next(c for c in comp["checks"] if c["id"] == "l3.verify_in_ci")
            self.assertEqual(k["result"], "fail", kind)
            self.assertIn("CI does run this component's test suite (", k["detail"])
            self.assertIn(f"which a {kind} component's layer 3 counts only through verify.py", k["detail"])


if __name__ == "__main__":
    unittest.main()
