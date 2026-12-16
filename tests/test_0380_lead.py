"""The lead. The agent names up to three report lines in .slop-dr/lead.json; the audit shows the ones it can
match as the headline, in that order, lists the rest with why, and falls back to its own order. A repo's own boundary
script that CI runs passes the boundary checks. Invented repos only."""
import json
import unittest

from slopdr import audit
from tests.helpers import make_repo
from tests.test_0370_h2 import CONFIG, FILES, entry, report

SECOND = entry(**{"class": "b"}, claim="2 tests under tests/slow run in no CI job", count=2,
               evidence=[".github/workflows/ci.yml:7 `ruff check .`"], remedy="run them", effort="M")


def led(picks, files=FILES):
    repo = make_repo({".slop-dr/config.json": json.dumps(CONFIG), **files,
                      ".slop-dr/hunt.json": json.dumps([entry(), SECOND]),
                      **({} if picks is None else {".slop-dr/lead.json": json.dumps(picks)})})
    return repo, audit.run_audit(repo)


class LeadTest(unittest.TestCase):
    def test_a_pick_leads_whatever_the_order_says(self):
        repo, _ = led(None)
        self.assertIn("Worth doing first (S, under 30 minutes): app: 3 tests cannot fail", report(repo))
        repo, result = led([{"item": "- app: 2 tests under tests/slow run in no CI job", "why": "they hold the core"}])
        md = report(repo)
        self.assertIn("Worth doing first (M, half a day): app: 2 tests under tests/slow", md)
        self.assertIn("1. app: 3 tests cannot fail", md)
        self.assertNotIn("Lead picks not shown", md)
        self.assertEqual(result["lead"], [{"item": "- app: 2 tests under tests/slow run in no CI job",
                                           "why": "they hold the core"}])

    def test_a_top_gap_is_picked_by_component_and_check(self):
        repo, _ = led([{"item": "**app** `l2.typechecker_configured`", "why": "no types at all"},
                       {"item": "app: 2 tests under tests/slow run in no CI job", "why": "next"}])
        head = report(repo).split("## ")[0]
        self.assertNotIn("Worth doing first", head)
        self.assertIn("1. app: no type checker config found", head)
        self.assertIn("2. app: 2 tests under tests/slow", head)

    def test_picks_that_match_nothing_or_are_malformed_are_listed(self):
        repo, _ = led([{"item": "a line this report does not have", "why": "x"}, {"item": "short", "why": "x"},
                       {"item": "app: 3 tests cannot fail", "note": "x"},
                       {"item": "app: 2 tests under tests/slow run", "why": "x"}])
        md = report(repo)
        self.assertIn("Worth doing first (S, under 30 minutes): app: 3 tests cannot fail", md)  # the audit's order
        shown = md.split("## Lead picks not shown")[1]
        self.assertIn('"a line this report does not have": no line of this report starts with it', shown)
        self.assertIn('"short": item must give 20 characters', shown)
        self.assertIn("exactly the keys item and why", shown)
        self.assertIn("more than 3 picks", shown)

    def test_a_file_that_is_not_a_list_is_said(self):
        repo, _ = led({"item": "x"})
        self.assertIn(".slop-dr/lead.json: .slop-dr/lead.json must hold a list of picks", report(repo))

    def test_an_empty_list_changes_nothing(self):
        self.assertEqual(report(led([])[0]), report(led(None)[0]))


TS = {"package.json": json.dumps({"name": "w", "private": True, "workspaces": ["apps/*"],
                                  "scripts": {"check:boundaries": "node scripts/check-boundaries.mjs"}}),
      "apps/web/package.json": '{"name": "web"}', "apps/web/src/a.ts": "export const a = 1\n",
      "apps/api/package.json": '{"name": "api"}', "apps/api/src/b.ts": "export const b = 1\n",
      "scripts/check-boundaries.mjs": "const RULES = {'web': ['api']}\nprocess.exit(1)\n"}
CFG = {"version": 1, "components": [
    {"name": "web", "stack": "typescript", "kind": "library", "paths": ["apps/web/**"]},
    {"name": "api", "stack": "typescript", "kind": "library", "paths": ["apps/api/**"]}]}


class OwnBoundaryScriptTest(unittest.TestCase):
    def results(self, run_line):
        wf = ("on: [pull_request]\njobs:\n  check:\n    runs-on: ubuntu-latest\n    steps:\n"
              f"      - uses: actions/checkout@v4\n      - run: {run_line}\n")
        repo = make_repo({".slop-dr/config.json": json.dumps(CFG), **TS, ".github/workflows/ci.yml": wf})
        return {(c["name"], k["id"]): k["result"] for c in audit.run_audit(repo)["components"] for k in c["checks"]}

    def test_a_boundary_script_ci_runs_passes_the_components_it_names(self):
        got = self.results("npm run check:boundaries")
        self.assertEqual(got[("web", "l1.boundaries_declared")], "pass")
        self.assertEqual(got[("web", "l1.boundaries_in_ci")], "pass")
        self.assertEqual(got[("api", "l1.boundaries_declared")], "pass")

    def test_a_script_ci_does_not_run_passes_nothing(self):
        got = self.results("npm test")
        self.assertEqual(got[("web", "l1.boundaries_declared")], "fail")
