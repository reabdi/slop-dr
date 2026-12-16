import json
import unittest

from slopdr import audit
from tests.helpers import fixture, make_repo


def results(comp):
    return {c["id"]: c["result"] for c in comp["checks"]}


class AuditLayer3Test(unittest.TestCase):
    def test_agent_fixture_layer3(self):
        r = audit.run_audit(fixture("agent_repo"))
        ids = {c["id"]: c["result"] for c in r["components"][0]["checks"]}
        self.assertEqual(ids["l3.kind_set"], "pass")
        self.assertEqual(ids["l3.ap_index_present"], "pass")
        self.assertEqual(ids["l3.verify_skill_present"], "fail")     # the fixture has no skill directory
        self.assertEqual(r["components"][0]["levels"]["3"], 0)

    def test_ui_fixture_layer3(self):
        r = audit.run_audit(fixture("ui_repo"))
        ids = {c["id"]: c for c in r["components"][0]["checks"]}
        self.assertEqual(ids["l3.maps_wellformed"]["result"], "pass")
        self.assertEqual(ids["l3.maps_cover_paths"]["result"], "fail")
        # the one map matches web/src/panel/panel.js only; every other source file is named
        self.assertEqual(ids["l3.maps_cover_paths"]["detail"],
                         "1 of 4 source files are matched by a map; not matched: "
                         "web/index.html, web/server/health.js, web/src/list/list.js")
        self.assertEqual(ids["l3.verify_in_ci"]["result"], "fail")

    def test_gap_carries_detail(self):
        repo = fixture("ui_repo")
        r = audit.run_audit(repo)
        gap = next(g for g in r["gaps"] if g["id"] == "l3.maps_cover_paths")
        self.assertIn("server", gap["detail"])
        line = next(l for l in (repo / ".slop-dr/audit.md").read_text().splitlines() if "l3.maps_cover_paths" in l)
        self.assertIn("server", line)

    def test_coverage_exclude_passes_and_is_visible(self):
        repo = fixture("ui_repo")
        path = repo / ".slop-dr/config.json"
        cfg = json.loads(path.read_text())
        cfg["components"][0]["verify"] = {"coverage_exclude": ["web/server/**", "web/index.html", "web/src/list/**"]}
        path.write_text(json.dumps(cfg))
        ids = {c["id"]: c for c in audit.run_audit(repo)["components"][0]["checks"]}
        self.assertEqual(ids["l3.maps_cover_paths"]["result"], "pass")
        self.assertEqual(ids["l3.maps_cover_paths"]["detail"],
                         "every source file of the component is matched by a map (1 of 1); "
                         "3 files excluded by verify.coverage_exclude")

    def test_uncovered_detail_lists_at_most_five(self):
        repo = fixture("ui_repo")
        for i in range(7):
            (repo / f"web/src/list/x{i}.js").write_text("export {}\n")
        ids = {c["id"]: c for c in audit.run_audit(repo)["components"][0]["checks"]}
        self.assertEqual(ids["l3.maps_cover_paths"]["result"], "fail")
        self.assertEqual(ids["l3.maps_cover_paths"]["detail"],
                         "1 of 11 source files are matched by a map; not matched: web/index.html, "
                         "web/server/health.js, web/src/list/list.js, web/src/list/x0.js, web/src/list/x1.js"
                         " and 5 more")

    def test_uncovered_detail_keeps_exclude_suffix(self):
        repo = fixture("ui_repo")
        path = repo / ".slop-dr/config.json"
        cfg = json.loads(path.read_text())
        cfg["components"][0]["verify"] = {"coverage_exclude": ["web/server/**"]}
        path.write_text(json.dumps(cfg))
        ids = {c["id"]: c for c in audit.run_audit(repo)["components"][0]["checks"]}
        self.assertEqual(ids["l3.maps_cover_paths"]["detail"],
                         "1 of 3 source files are matched by a map; not matched: web/index.html, "
                         "web/src/list/list.js; 1 file excluded by verify.coverage_exclude")

    def test_unclassified_kind(self):
        r = audit.run_audit(fixture("mixed_repo"))
        for comp in r["components"]:
            ids = {c["id"]: c["result"] for c in comp["checks"]}
            self.assertEqual(ids["l3.kind_set"], "fail")
            self.assertEqual(ids["l3.maps_wellformed"], "na")
            self.assertFalse(any(i.startswith("l3.ap_") or i.startswith("l3.ui_") for i in ids))

    def test_kind_without_adapter(self):
        for kind in ("native-app", "library"):
            cfg = {"version": 1, "components": [{"name": "svc", "kind": kind, "stack": "generic", "paths": ["**"]}]}
            repo = make_repo({".slop-dr/config.json": json.dumps(cfg), "main.txt": "hello\n"})
            r = audit.run_audit(repo)
            # the kind is set and the test check is scored: no CI runs tests here, so layer 3 is 1 of 2
            layer3 = [c for c in r["components"][0]["checks"] if c["layer"] == 3
                      and c["id"] not in ("l3.verify_in_ci", "l3.kind_set")]
            self.assertTrue(layer3)
            for c in layer3:
                self.assertEqual((c["result"], c["detail"]), ("na", f"no verification adapter for kind '{kind}' yet"), c["id"])
            self.assertEqual(r["components"][0]["levels"]["3"], 1)
            self.assertEqual(r["components"][0]["progress"]["3"], [1, 2])

    def test_unclassified_kind_remedy_lists_all_kinds(self):
        r = audit.run_audit(fixture("mixed_repo"))
        gap = next(g for g in r["gaps"] if g["id"] == "l3.kind_set")
        self.assertEqual(gap["remedy"],
                         "Set this component's kind in .slop-dr/config.json to one of: ui, agent-pipeline, api, cli, "
                         "data-model, native-app, library. ui, agent-pipeline, api, cli and data-model have a verification adapter; the "
                         "others are honest kinds whose layer 3 scores only their tests in CI yet (native-app for a desktop or mobile "
                         "app, library for code that other code imports and that has no app of its own).")

    def test_malformed_map_detail_names_file(self):
        repo = fixture("ui_repo")
        (repo / ".claude/skills/verify-web/references/panel.md").write_text("# Message panel\n\nno frontmatter\n")
        comp = audit.run_audit(repo)["components"][0]
        ids = {c["id"]: c for c in comp["checks"]}
        self.assertEqual(ids["l3.maps_wellformed"]["result"], "fail")
        self.assertIn("panel.md", ids["l3.maps_wellformed"]["detail"])
        self.assertEqual(ids["l3.maps_cover_paths"]["result"], "na")

    def test_verify_in_ci_passes_when_workflow_mentions_it(self):
        repo = fixture("ui_repo")
        wf = repo / ".github/workflows/ci.yml"
        wf.parent.mkdir(parents=True)
        wf.write_text("jobs:\n  verify:\n    steps:\n      - run: python3 .slop-dr/bin/verify.py ci\n")
        comp = audit.run_audit(repo)["components"][0]
        self.assertEqual(results(comp)["l3.verify_in_ci"], "pass")
        self.assertEqual(comp["levels"]["3"], 2)  # maps_cover_paths (rung 3) still fails

    def two_component_repo(self, cwd):
        cfg = {"version": 1,
               "checks": [{"tool": "fake", "format": "generic", "command": "true", "cwd": cwd, "paths": ["**"]}],
               "components": [
                   {"name": "first", "stack": "generic", "paths": ["first/**"], "commands": {"verify": "true"}},
                   {"name": "second", "stack": "generic", "paths": ["second/**"]}]}
        ci = ("jobs:\n  slop:\n    steps:\n      - run: python3 .slop-dr/bin/check.py check\n"
              "      - run: python3 .slop-dr/bin/verify.py ci\n")
        return make_repo({".slop-dr/config.json": json.dumps(cfg), ".github/workflows/ci.yml": ci,
                          "first/a.txt": "a\n", "second/b.txt": "b\n"})

    def test_ci_checks_need_per_component_evidence(self):
        r = audit.run_audit(self.two_component_repo("first"))
        comps = {c["name"]: {k["id"]: k for k in c["checks"]} for c in r["components"]}
        self.assertEqual(comps["first"]["l2.ratchet_in_ci"]["result"], "pass")
        self.assertEqual(comps["first"]["l3.verify_in_ci"]["result"], "pass")
        self.assertEqual(comps["second"]["l2.ratchet_in_ci"]["result"], "fail")
        self.assertIn("/slop-dr:encode", comps["second"]["l2.ratchet_in_ci"]["remedy"])
        self.assertEqual(comps["second"]["l3.verify_in_ci"]["result"], "fail")
        self.assertEqual(comps["second"]["l3.verify_in_ci"]["detail"],
                         "CI runs verify.py but this component registers nothing for it to run")

    def test_check_cwd_dot_covers_every_component(self):
        r = audit.run_audit(self.two_component_repo("."))
        for comp in r["components"]:
            self.assertEqual(results(comp)["l2.ratchet_in_ci"], "pass", comp["name"])

    def test_check_entry_covers_only_components_its_tool_can_see(self):
        def ratchet(tool):
            cfg = {"version": 1, "checks": [{"tool": tool, "format": "generic", "command": "true", "cwd": "."}],
                   "components": [{"name": "svc", "stack": "python", "paths": ["svc/**"]},
                                  {"name": "web", "stack": "typescript", "paths": ["web/**"]},
                                  {"name": "old", "stack": "cobol", "paths": ["old/**"]}]}
            repo = make_repo({".slop-dr/config.json": json.dumps(cfg), "sgconfig.yml": "ruleDirs:\n  - .slop-dr/rules\n", ".slop-dr/rules/py.yml": "id: p\nlanguage: python\n",
                              ".github/workflows/ci.yml": "jobs:\n  s:\n    steps:\n      - run: python3 .slop-dr/bin/check.py check\n",
                              "svc/a.py": "x = 1\n", "web/a.ts": "let a = 1\n", "old/A.cbl": "X.\n"})
            return {c["name"]: results(c)["l2.ratchet_in_ci"] for c in audit.run_audit(repo)["components"]}
        self.assertEqual(ratchet("ruff"), {"svc": "pass", "web": "fail", "old": "fail"})
        self.assertEqual(ratchet("ast-grep"), {"svc": "pass", "web": "fail", "old": "fail"})
        # a tool no stack adapter lists is credited to nothing until its entry declares "paths"
        self.assertEqual(ratchet("detekt"), {"svc": "fail", "web": "fail", "old": "fail"})

    def test_check_cwd_inside_or_above_component_covers_it(self):
        for cwd in ("first/sub", "./first/"):
            r = audit.run_audit(self.two_component_repo(cwd))
            got = {c["name"]: results(c)["l2.ratchet_in_ci"] for c in r["components"]}
            self.assertEqual(got, {"first": "pass", "second": "fail"}, cwd)

    def test_agent_pipeline_index_and_replay_count_for_verify_in_ci(self):
        repo = fixture("agent_repo")
        wf = repo / ".github/workflows/ci.yml"
        wf.parent.mkdir(parents=True)
        wf.write_text("jobs:\n  verify:\n    steps:\n      - run: python3 .slop-dr/bin/verify.py ci\n")
        self.assertEqual(results(audit.run_audit(repo)["components"][0])["l3.verify_in_ci"], "pass")

    def test_layer3_level_one(self):
        comp = audit.run_audit(fixture("ui_repo"))["components"][0]
        ids = results(comp)
        for cid in ("l3.kind_set", "l3.verify_skill_present", "l3.doctor_command", "l3.maps_wellformed",
                    "l3.ui_driver_present", "l3.ui_proof_bar"):
            self.assertEqual(ids[cid], "pass", cid)
        self.assertEqual(ids["l3.verify_in_ci"], "fail")
        self.assertEqual(comp["levels"]["3"], 1)

    def test_audit_still_deterministic(self):
        repo = fixture("ui_repo")
        audit.run_audit(repo); first = (repo / ".slop-dr/audit.json").read_bytes()
        audit.run_audit(repo); second = (repo / ".slop-dr/audit.json").read_bytes()
        self.assertEqual(first, second)
        repo = fixture("agent_repo")
        audit.run_audit(repo); first = (repo / ".slop-dr/audit.json").read_bytes()
        audit.run_audit(repo); second = (repo / ".slop-dr/audit.json").read_bytes()
        self.assertEqual(first, second)


if __name__ == "__main__":
    unittest.main()


class UiVerifyE2eTest(unittest.TestCase):
    """A ui component whose verify command is a stand-in stops at level 2."""

    def _audit(self, e2e):
        repo = fixture("ui_repo")
        cfg = json.loads((repo / ".slop-dr/config.json").read_text())
        comp = next(c for c in cfg["components"] if c.get("kind") == "ui")
        comp.setdefault("verify", {})
        if e2e is not None:
            comp["verify"]["e2e"] = e2e
        (repo / ".slop-dr/config.json").write_text(json.dumps(cfg))
        result = audit.run_audit(repo)
        found = next(c for c in result["components"] if c["name"] == comp["name"])
        return next(c for c in found["checks"] if c["id"] == "l3.ui_verify_e2e")

    def test_fails_at_rung_3_when_not_declared(self):
        check = self._audit(None)
        self.assertEqual((check["result"], check["rung"]), ("fail", 3))
        self.assertIn('"e2e": true', check["remedy"])

    def test_passes_when_declared(self):
        self.assertEqual(self._audit(True)["result"], "pass")
