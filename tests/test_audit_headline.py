"""The audit leads with check counts, says what changed since the last run, and what can be exercised."""
import json
import unittest

from slopdr import audit
from tests.helpers import fixture

PANEL = ".claude/skills/verify-web/references/panel.md"


def section(md: str, heading: str) -> list[str]:
    return md.split(f"\n{heading}\n\n", 1)[1].split("\n\n", 1)[0].splitlines()


def svc(result):
    return next(c for c in result["components"] if c["name"] == "svc")


class HeadlineTest(unittest.TestCase):
    def test_guardrails_table_leads_with_counts(self):
        repo = fixture("mixed_repo")
        result = audit.run_audit(repo, full=True)
        md = (repo / ".slop-dr/audit.md").read_text()
        self.assertNotIn("## Levels", md)
        self.assertNotIn("## What blocks the next level", md)
        p = svc(result)["progress"]["2"]
        row = next(l for l in md.splitlines() if l.startswith("| svc "))
        self.assertIn(f"| {p[0]} of {p[1]} (level {svc(result)['levels']['2']}) |", row)
        after_table = md.split("## Guardrails\n", 1)[1].split("\n\n", 2)[1]
        self.assertEqual(after_table.split("\n\n")[0], audit.GUARDRAILS_NOTE)
        self.assertLess(md.index("## Guardrails"), md.index("## Next steps"))
        self.assertIn("- svc layer 2 -> level 1: l2.typechecker_configured", section(md, "## Next steps"))

    def test_cell_format(self):
        self.assertEqual(audit._cell(0, [4, 5]), "4 of 5 (level 0)")
        self.assertEqual(audit._cell(None, [0, 0]), "-")

    def test_no_changes_section_on_first_run_or_when_nothing_changed(self):
        repo = fixture("mixed_repo")
        first = audit.run_audit(repo)
        self.assertIsNone(first["changes"])
        self.assertNotIn("## Since the last audit", (repo / ".slop-dr/audit.md").read_text())
        second = audit.run_audit(repo)
        self.assertIsNone(second["changes"])
        self.assertNotIn("## Since the last audit", (repo / ".slop-dr/audit.md").read_text())

    def test_no_changes_section_when_previous_is_unreadable(self):
        for bad in ("{", "[]", '{"components": [{"name": 1}]}'):
            repo = fixture("mixed_repo")
            (repo / ".slop-dr").mkdir(exist_ok=True)
            (repo / ".slop-dr/audit.json").write_text(bad)
            result = audit.run_audit(repo)
            self.assertIsNone(result["changes"], bad)
            self.assertNotIn("## Since the last audit", (repo / ".slop-dr/audit.md").read_text())

    def test_since_the_last_audit(self):
        repo = fixture("mixed_repo")
        prev = audit.run_audit(repo, full=True)
        comp = svc(prev)
        check = next(c for c in comp["checks"] if c["layer"] == 2 and c["result"] == "pass")
        check["result"] = "fail"
        comp["progress"]["2"][0] -= 1
        (repo / ".slop-dr/audit.json").write_text(json.dumps(prev))
        result = audit.run_audit(repo, full=True)
        p, level = svc(result)["progress"]["2"], svc(result)["levels"]["2"]
        md = (repo / ".slop-dr/audit.md").read_text()
        self.assertEqual(section(md, "## Since the last audit"), [f"Compared with the audit at {prev['commit'][:7]}."])
        lines = md.split("## Since the last audit\n\n", 1)[1].split("\n\n")[1].splitlines()
        self.assertEqual(lines, [f"- svc layer 2: {p[0] - 1} of {p[1]} (level {level}) -> "
                                 f"{p[0]} of {p[1]} (level {level})",
                                 f"- now passing: svc {check['id']}"])
        self.assertLess(md.index("## Next steps"), md.index("## Since the last audit"))
        self.assertLess(md.index("## Since the last audit"), md.index("## Top gaps"))
        self.assertEqual(result["changes"], {
            "cells": [{"component": "svc", "layer": 2,
                       "before": {"passed": p[0] - 1, "applicable": p[1], "level": level},
                       "after": {"passed": p[0], "applicable": p[1], "level": level}}],
            "now_passing": [{"component": "svc", "id": check["id"]}], "now_failing": [], "now_applicable": [],
            "observed": [], "added": [], "removed": [], "since": prev["commit"]})

    def test_now_failing(self):
        repo = fixture("mixed_repo")
        prev = audit.run_audit(repo, full=True)
        check = next(c for c in svc(prev)["checks"] if c["result"] == "fail")
        check["result"] = "pass"
        (repo / ".slop-dr/audit.json").write_text(json.dumps(prev))
        result = audit.run_audit(repo, full=True)
        self.assertEqual(result["changes"]["now_failing"], [{"component": "svc", "id": check["id"]}])
        self.assertIn(f"- now failing: svc {check['id']}", (repo / ".slop-dr/audit.md").read_text())


class ReachableTest(unittest.TestCase):
    def write_panel(self, repo, unreachable: str, entries: list[str]):
        path = repo / PANEL
        text = path.read_text().replace("- reveal-message: clicking", "".join(
            f"- {e}: does a thing\n" for e in entries) + "- reveal-message: clicking")
        text = text.replace("---\n#", unreachable + "---\n#", 1)
        path.write_text(text)

    def test_all_reachable(self):
        repo = fixture("ui_repo")
        result = audit.run_audit(repo, full=True)
        self.assertEqual(result["components"][0]["reachable"], {"entries": 1, "unreachable": {}})
        md = (repo / ".slop-dr/audit.md").read_text()
        self.assertEqual(section(md, "## What can be exercised"),
                         ["- web: all 1 mapped behaviours can be exercised in the standard setup"])

    def test_some_unreachable(self):
        repo = fixture("ui_repo")
        self.write_panel(repo, "unreachable:\n  - pair-a: needs_hardware\n  - pair-b: needs_hardware\n"
                               "  - sync: needs_backend\n", ["pair-a", "pair-b", "sync"])
        result = audit.run_audit(repo, full=True)
        self.assertEqual(result["components"][0]["reachable"],
                         {"entries": 4, "unreachable": {"needs_hardware": 2, "needs_backend": 1}})
        md = (repo / ".slop-dr/audit.md").read_text()
        self.assertEqual(section(md, "## What can be exercised"),
                         ["- web: 1 of 4 mapped behaviours can be exercised in the standard setup; "
                          "3 cannot (2 needs_hardware, 1 needs_backend)"])
        self.assertLess(md.index("## Next steps"), md.index("## What can be exercised"))
        self.assertNotIn("does a thing", md + (repo / ".slop-dr/audit.json").read_text())

    def test_levels_unchanged_by_unreachable(self):
        repo = fixture("ui_repo")
        before = audit.run_audit(repo)["components"][0]
        self.write_panel(repo, "unreachable:\n  - reveal-message: needs_account\n", [])
        after = audit.run_audit(repo)["components"][0]
        self.assertEqual((before["levels"], before["progress"]), (after["levels"], after["progress"]))
        self.assertEqual(after["reachable"], {"entries": 1, "unreachable": {"needs_account": 1}})

    def test_malformed_maps_report_nothing(self):
        repo = fixture("ui_repo")
        self.write_panel(repo, "unreachable:\n  - nowhere: needs_account\n", [])
        result = audit.run_audit(repo)
        self.assertIsNone(result["components"][0]["reachable"])
        self.assertNotIn("## What can be exercised", (repo / ".slop-dr/audit.md").read_text())

    def test_no_section_without_maps(self):
        repo = fixture("mixed_repo")
        result = audit.run_audit(repo)
        self.assertTrue(all(c["reachable"] is None for c in result["components"]))
        self.assertNotIn("## What can be exercised", (repo / ".slop-dr/audit.md").read_text())


if __name__ == "__main__":
    unittest.main()


class ChangesSurviveARerunTest(unittest.TestCase):
    def test_unchanged_rerun_keeps_showing_the_last_change(self):
        from slopdr import audit
        from tests.helpers import fixture
        repo = fixture("mixed_repo")
        audit.run_audit(repo, full=True)
        (repo / "svc" / "mypy.ini").write_text("[mypy]\nstrict = True\n")
        first = audit.run_audit(repo, full=True)["changes"]
        self.assertIn({"component": "svc", "id": "l2.typechecker_configured"}, first["now_passing"])
        again = audit.run_audit(repo, full=True)["changes"]
        self.assertEqual(again, first)
        self.assertIn("## Since the last audit", (repo / ".slop-dr/audit.md").read_text())
        self.assertIn("audit.prev.json", (repo / ".slop-dr/.gitignore").read_text())
