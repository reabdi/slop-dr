"""The headline and the report."""
import unittest

from slopdr import assets, audit
from tests.helpers import make_repo


def scan(files: dict[str, str], asset: str) -> list[str]:
    return assets.scan(make_repo(files, git=False), sorted(files), asset)


class UnittestErrorExitTests(unittest.TestCase):
    """Unittest-style non-zero exit assertions count for l3.cli_error_cases."""

    def test_assert_raises_system_exit(self):
        files = {"tests/test_a.py": ("import unittest\n\nclass T(unittest.TestCase):\n    def test_x(self):\n"
                                     "        with self.assertRaises(SystemExit) as cm:\n"
                                     "            main(['--bad'])\n        self.assertEqual(cm.exception.code, 2)\n"),
                 "tests/test_b.py": ("class T:\n    def test_x(self):\n        with self.assertRaises(SystemExit):\n"
                                     "            main(['--version'])\n"),  # exits 0
                 "tests/test_c.py": "class T:\n    def test_x(self):\n        self.assertEqual(cm.exception.code, 3)\n"}
        self.assertEqual(scan(files, "error_exit"), ["tests/test_a.py", "tests/test_c.py"])

    def test_name_bound_to_an_invocation(self):
        files = {"tests/test_a.py": ("class T:\n    def test_x(self):\n        result = main(['--set-env', 'X'])\n"
                                     "        self.assertEqual(result, 1)\n"),
                 "tests/test_b.py": ("class T:\n    def test_x(self):\n        result = compute(3)\n"
                                     "        self.assertEqual(result, 1)\n"),
                 "tests/test_c.py": ("class T:\n    def test_x(self):\n        result = main(['--exit'])\n"
                                     "        self.assertEqual(result, 0)\n")}
        self.assertEqual(scan(files, "error_exit"), ["tests/test_a.py"])


def _result(checks, found=(), ci=True):
    comp = {"name": "root", "stack": "python", "kind": "library",
            "checks": [{"id": i, "result": r, "observed": False} for i, r in checks.items()]}
    return {"components": [comp], "config_reviewed": True, "config_committed": True, "findings": list(found),
            "gaps": [], "review_process": [], "ci_found": ci}


RUN = {"l2.linter_configured": "pass", "l2.linter_in_ci": "pass", "l2.typechecker_configured": "pass",
       "l2.typechecker_in_ci": "pass", "l3.verify_in_ci": "pass"}


class NothingStandsOutTests(unittest.TestCase):
    """"Nothing stands out" printed with no linter and no type checker configured (the in-CI checks na)."""

    def test_needs_every_linter_and_type_checker_configured_and_in_ci(self):
        self.assertIn(audit.WELL_GUARDED, audit._headline(_result(RUN), None))
        arnold = {**RUN, "l2.linter_configured": "fail", "l2.linter_in_ci": "na",
                  "l2.typechecker_configured": "fail", "l2.typechecker_in_ci": "na"}
        self.assertNotIn(audit.WELL_GUARDED, audit._headline(_result(arnold), None))
        no_types = {**RUN, "l2.typechecker_configured": "fail", "l2.typechecker_in_ci": "na"}
        self.assertNotIn(audit.WELL_GUARDED, audit._headline(_result(no_types), None))
        # a component with nothing to lint or type-check (a Markdown site) is not held against it
        site = {"l2.linter_configured": "na", "l2.linter_in_ci": "na", "l2.typechecker_configured": "na",
                "l2.typechecker_in_ci": "na", "l3.verify_in_ci": "na"}
        self.assertIn(audit.WELL_GUARDED, audit._headline(_result(site), None))


class NoCiTests(unittest.TestCase):
    """With no CI configuration at all, the headline says so first."""

    def test_no_ci_leads_the_headline(self):
        lines = audit._headline(_result({**RUN, "l2.linter_in_ci": "fail"}, ci=False), None)
        self.assertEqual(lines[2], audit.NO_CI)
        self.assertNotIn(audit.NO_CI, audit._headline(_result(RUN), None))
        self.assertNotIn(audit.WELL_GUARDED, audit._headline(_result(RUN, ci=False), None))

    def test_run_audit_records_whether_any_ci_config_exists(self):
        repo = make_repo({"pyproject.toml": "[project]\nname = 'a'\n", "a/__init__.py": ""})
        self.assertFalse(audit.run_audit(repo, write=False)["ci_found"])
        repo = make_repo({"pyproject.toml": "[project]\nname = 'a'\n", "a/__init__.py": "",
                          ".github/workflows/ci.yml": "on: push\njobs: {}\n"})
        self.assertTrue(audit.run_audit(repo, write=False)["ci_found"])


API_FILES = {"pyproject.toml": "[project]\nname = 'svc'\n", "svc/__init__.py": "",
             "svc/main.py": "from fastapi import FastAPI\napp = FastAPI()\n"}


class ProposedKindTests(unittest.TestCase):
    """The act-on gap (no committed API contract) showed only after kind = api; the dry run drafts the kind
    unclassified though it proposes api. The proposed kind's first failing adapter check shows, marked proposed."""

    def test_dry_run_shows_the_proposed_kinds_first_gap_unscored(self):
        repo = make_repo(API_FILES)
        result = audit.run_audit(repo, write=False)
        root = result["components"][0]
        self.assertEqual(root["kind"], "unclassified")
        self.assertEqual([p["kind"] for p in root["proposed"]], ["api"])
        self.assertEqual(root["proposed"][0]["id"], "l3.api_contract_present")
        self.assertFalse(any(k["id"].startswith("l3.api_") for k in root["checks"]))  # not scored
        md = audit.dry_run(repo, full=True)
        self.assertIn("- root (proposed kind api, not scored until the kind is set): `l3.api_contract_present` "
                      "fails", md)

    def test_nothing_proposed_once_the_kind_is_set(self):
        repo = make_repo({**API_FILES, ".slop-dr/config.json": (
            '{"version": 1, "components": [{"name": "root", "stack": "python", "paths": ["**"], "kind": "api",'
            ' "proposed_kinds": {"api": "FastAPI"}}]}')})
        self.assertNotIn("proposed", audit.run_audit(repo, write=False)["components"][0])


if __name__ == "__main__":
    unittest.main()
