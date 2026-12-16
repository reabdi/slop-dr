import json
import subprocess
import sys
import unittest

from slopdr import audit, config, findings
from tests.helpers import fixture, make_repo

HEADINGS = ["# Slop Doctor audit", "## Guardrails", "## Top gaps", "## Metrics", "## Judgement findings"]


def component(result, name):
    return next(c for c in result["components"] if c["name"] == name)


class AuditTest(unittest.TestCase):
    def test_first_run_drafts_config(self):
        repo = fixture("mixed_repo")
        result = audit.run_audit(repo)
        self.assertTrue(result["config_drafted"])
        cfg = config.load_config(repo)
        self.assertEqual([(c["name"], c["stack"]) for c in cfg["components"]], [("svc", "python"), ("web", "typescript")])

    def test_finds_planted_gaps(self):
        result = audit.run_audit(fixture("mixed_repo"))
        gaps = {(g["component"], g["id"]) for g in result["gaps"]}
        # with ESLint configured, a rule check the audit found nothing for is unknown, not a gap
        self.assertNotIn(("web", "l1.boundaries_declared"), gaps)
        web = {c["id"]: c["result"] for c in component(result, "web")["checks"]}
        self.assertEqual([web[i] for i in ("l1.boundaries_declared", "l1.banned_api_list", "l2.custom_rules_present")],
                         ["unknown"] * 3)
        self.assertIn(("svc", "l1.banned_api_list"), gaps)
        self.assertIn(("web", "l2.typechecker_in_ci"), gaps)
        self.assertIn(("svc", "l2.typechecker_configured"), gaps)
        self.assertNotIn(("web", "l2.linter_in_ci"), gaps)
        self.assertNotIn(("svc", "l2.linter_in_ci"), gaps)

    def test_verify_skill_remedy(self):
        result = audit.run_audit(fixture("mixed_repo"))
        gap = next(g for g in result["gaps"] if (g["component"], g["id"]) == ("web", "l3.verify_skill_present"))
        self.assertEqual(gap["remedy"], "Run /slop-dr:verify-init for this component.")

    def test_levels(self):
        result = audit.run_audit(fixture("mixed_repo"))
        web, svc = component(result, "web"), component(result, "svc")
        self.assertEqual(web["levels"]["2"], 1)
        web_l2 = {c["id"]: c["result"] for c in web["checks"] if c["layer"] == 2}
        self.assertEqual(web_l2["l2.linter_configured"], "pass")
        self.assertEqual(web_l2["l2.typechecker_configured"], "pass")
        self.assertEqual(web_l2["l2.typechecker_in_ci"], "fail")
        self.assertEqual(svc["levels"]["2"], 0)
        for comp in (web, svc):
            self.assertEqual(comp["levels"]["1"], 0)
            self.assertEqual(comp["levels"]["3"], 0)

    def test_metrics(self):
        metrics = audit.run_audit(fixture("mixed_repo"))["metrics"]
        self.assertEqual(metrics["suppressions"], 2)
        self.assertEqual(metrics["prose_instruction_lines"], 3)
        self.assertEqual(metrics["ledger_entries"], 0)
        self.assertIsNone(metrics["ledger_rung_1_3_share"])

    def test_prose_lines_skip_bold_flags_fences_and_count_nested_files(self):
        text = ("- Keep it small.\n**Bold** line\n--flag line\n* starred\n1. numbered\n2.not a list\n"
                "```\n- inside a fence\n```\n~~~\n1. also fenced\n~~~\n")
        repo = make_repo({"CLAUDE.md": text, "pkg/AGENTS.md": "- nested\n", "pkg/sub/CLAUDE.md": "- deeper\n",
                          ".claude/rules/a.md": "- rule\n", "docs/README.md": "- not an instruction file\n"})
        self.assertEqual(audit._prose_lines(repo, sorted(["CLAUDE.md", "pkg/AGENTS.md", "pkg/sub/CLAUDE.md",
                                                          ".claude/rules/a.md", "docs/README.md"])), 6)

    def test_a_glob_that_matches_no_file_is_warned_about(self):
        cfg = {"version": 1, "exclude": ["pkg/template-*/**", "gone/**"],
               "components": [{"name": "root", "stack": "python", "paths": ["**"]},
                              {"name": "web", "stack": "python", "paths": ["web/**", "wbe/**"]}]}
        repo = make_repo({"pkg/template-a/x.py": "x = 1\n", "web/a.py": "x = 1\n", "a.py": "x = 1\n",
                          ".slop-dr/config.json": json.dumps(cfg)})
        warnings = audit.run_audit(repo, write=False)["warnings"]
        hits = [w for w in warnings if "matches no file" in w]
        self.assertEqual(len(hits), 2, warnings)
        self.assertIn("'gone/**'", hits[0] + hits[1])
        self.assertIn("'wbe/**'", hits[0] + hits[1])
        self.assertFalse(any("template-" in w for w in hits))

    def test_prose_lines_read_every_agent_instruction_file(self):
        files = {".github/copilot-instructions.md": "- a\n", ".github/Agents.md": "- b\n", "agents.md": "- c\n",
                 ".cursorrules": "- d\n", ".cursor/rules/x.mdc": "- e\n", ".windsurfrules": "- f\n",
                 "docs/copilot-instructions.md": "- not at .github\n", "REVIEW.md": "- review, not instructions\n"}
        repo = make_repo(files)
        self.assertEqual(audit._prose_lines(repo, sorted(files)), 6)
        chosen = findings.instruction_rules(repo, sorted(files))[0]
        self.assertEqual(sorted(chosen), sorted(set(files) - {"docs/copilot-instructions.md"}))

    def test_gap_order_is_by_priority(self):
        gaps = audit.run_audit(fixture("mixed_repo"))["gaps"]
        priorities = [g["priority"] for g in gaps]
        self.assertEqual(priorities, sorted(priorities, reverse=True))
        self.assertEqual(gaps[0]["priority"], 12)

    def test_audit_is_deterministic(self):
        repo = fixture("mixed_repo")
        audit.run_audit(repo)  # first run drafts the config, so it is not compared
        audit.run_audit(repo); second = (repo / ".slop-dr/audit.json").read_bytes()
        audit.run_audit(repo); third = (repo / ".slop-dr/audit.json").read_bytes()
        self.assertEqual(second, third)

    def test_runs_without_git(self):
        result = audit.run_audit(fixture("mixed_repo", git=False))
        self.assertIsNone(result["metrics"]["revert_rate"])

    def test_unknown_stack_gets_core_checks_only(self):
        cfg = {"version": 1, "components": [{"name": "legacy", "stack": "cobol", "paths": ["**"]}]}
        repo = make_repo({".slop-dr/config.json": json.dumps(cfg), "MAIN.cbl": "DISPLAY 'HI'.\n"})
        result = audit.run_audit(repo)
        # 3 phase 1 core checks plus the 5 other generic layer 3 checks; no component adapter for "unclassified"
        self.assertEqual(len(component(result, "legacy")["checks"]), 8)
        warning = ("Component 'legacy' has stack 'cobol', which has no adapter; only the core checks apply. "
                   "Use 'generic' to get ast-grep rule support.")
        self.assertEqual(result["warnings"], [warning])
        details = {c["id"]: c["detail"] for c in component(result, "legacy")["checks"] if c["result"] == "fail"}
        self.assertTrue(details["l2.ratchet_in_ci"].startswith(audit.NO_RATCHET))
        self.assertEqual(details["l3.doctor_command"], "commands.doctor is not set")
        self.assertIn(f"- {warning}", (repo / ".slop-dr/audit.md").read_text())

    def test_level_needs_an_applicable_check_at_or_below_the_rung(self):
        cfg = {"version": 1, "components": [{"name": "legacy", "stack": "cobol", "paths": ["**"]}]}
        repo = make_repo({".slop-dr/config.json": json.dumps(cfg), "MAIN.cbl": "DISPLAY 'HI'.\n"})
        legacy = component(audit.run_audit(repo, full=True), "legacy")
        # layer 2 has only l2.ratchet_in_ci (rung 3, failing): rungs 1 and 2 are not reached vacuously
        self.assertEqual(legacy["levels"]["2"], 0)
        self.assertIn("| legacy | cobol | 0 of 1 (level 0) | 0 of 1 (level 0) |", (repo / ".slop-dr/audit.md").read_text())

    def test_ast_grep_rule_credits_only_the_component_owning_its_files(self):
        cfg = {"version": 1, "components": [{"name": "root", "stack": "python", "paths": ["**"]},
                                            {"name": "ios", "stack": "generic", "paths": ["ios/**"]}]}
        repo = make_repo({".slop-dr/config.json": json.dumps(cfg), "sgconfig.yml": "ruleDirs:\n  - .slop-dr/rules\n", ".slop-dr/rules/swift.yml": "id: s\nlanguage: swift\nmetadata:\n  slop-dr: banned-api\n",
                          "app.py": "x = 1\n", "ios/A.swift": "let a = 1\n"})
        got = {c["name"]: {k["id"]: k["result"] for k in c["checks"]} for c in audit.run_audit(repo)["components"]}
        self.assertEqual(got["ios"]["l1.banned_api_list"], "pass")
        self.assertEqual(got["root"]["l1.banned_api_list"], "fail")  # root's ** glob matches ios/, but ios owns it

    def test_generic_component_with_declared_tools_leaves_level_0(self):
        cfg = {"version": 1, "components": [{"name": "core", "stack": "generic", "paths": ["core/**"],
                                             "tools": {"linter": "cargo clippy", "typechecker": "cargo check"}}]}
        ci = "jobs:\n  c:\n    steps:\n      - run: cargo clippy -- -D warnings\n      - run: cargo check\n"
        repo = make_repo({".slop-dr/config.json": json.dumps(cfg), ".github/workflows/ci.yml": ci, "core/a.rs": "fn main() {}\n"})
        core = component(audit.run_audit(repo), "core")
        got = {c["id"]: c["result"] for c in core["checks"]}
        self.assertEqual([got[i] for i in ("l2.linter_configured", "l2.linter_in_ci", "l2.typechecker_configured",
                                           "l2.typechecker_in_ci", "l2.typechecker_strict")],
                         ["pass", "pass", "pass", "pass", "na"])
        self.assertEqual(core["levels"]["2"], 2)

    def test_ci_credit_follows_workflow_paths_filters(self):
        cfg = {"version": 1, "components": [{"name": "svc", "stack": "python", "paths": ["svc/**"]},
                                            {"name": "api", "stack": "python", "paths": ["api/**"]}]}
        wf = ("on:\n  pull_request:\n    paths: ['svc/**']\n"
              "jobs:\n  l:\n    steps:\n      - run: ruff check .\n")
        repo = make_repo({".slop-dr/config.json": json.dumps(cfg), ".github/workflows/svc.yml": wf,
                          "svc/pyproject.toml": "[tool.ruff]\n", "api/pyproject.toml": "[tool.ruff]\n",
                          "svc/a.py": "x = 1\n", "api/a.py": "x = 1\n"})
        got = {c["name"]: {k["id"]: k["result"] for k in c["checks"]} for c in audit.run_audit(repo)["components"]}
        self.assertEqual((got["svc"]["l2.linter_in_ci"], got["api"]["l2.linter_in_ci"]), ("pass", "fail"))

    def test_warns_when_ratchet_runs_only_on_pull_requests(self):
        ratchet = "jobs:\n  s:\n    steps:\n      - run: python3 .slop-dr/bin/check.py check\n"
        build = "jobs:\n  b:\n    steps:\n      - run: make\n"
        def warnings(ratchet_on, build_on):
            repo = make_repo({".github/workflows/slop.yml": f"on: {ratchet_on}\n" + ratchet,
                              ".github/workflows/build.yml": f"on: {build_on}\n" + build, "a.py": "x = 1\n"})
            result = audit.run_audit(repo)
            return result["warnings"], (repo / ".slop-dr/audit.md").read_text()
        got, md = warnings("[pull_request]", "[push]")
        self.assertEqual(got, [audit.PR_ONLY_WARNING])
        self.assertIn("## Warnings\n\n- " + audit.PR_ONLY_WARNING + "\n", md)
        for ratchet_on, build_on in (("[pull_request, push]", "[push]"), ("[pull_request]", "[pull_request]")):
            got, md = warnings(ratchet_on, build_on)
            self.assertEqual(got, [])
            self.assertNotIn("## Warnings", md)

    def test_unsupported_code_is_counted_per_component(self):
        cfg = {"version": 1, "components": [{"name": "root", "stack": "python", "paths": ["app/**", "*.py"]},
                                            {"name": "ios", "stack": "generic", "paths": ["ios/**"]}]}
        files = {".slop-dr/config.json": json.dumps(cfg), "main.py": "", "app/a.py": "", "app/b.kt": "",
                 "app/c.kt": "", "app/d.rs": "", "app/notes.md": "", "ios/A.swift": "", "tools/x.go": ""}
        repo = make_repo(files)
        result = audit.run_audit(repo, full=True)
        self.assertEqual(result["unsupported"], [
            {"component": "root", "stack": "python", "counts": {".kt": 2, ".rs": 1}},
            {"component": None, "stack": None, "counts": {".go": 1}}])
        md = (repo / ".slop-dr/audit.md").read_text()
        section = md.split("## Code outside its component's stack\n\n", 1)[1].split("\n## ", 1)[0]
        self.assertEqual(section.splitlines()[:2], ["- root (python): 2 .kt, 1 .rs", "- unowned files: 1 .go"])
        self.assertIn("stack `generic`", section)

    def test_no_unsupported_section_when_empty(self):
        repo = fixture("mixed_repo")
        self.assertEqual(audit.run_audit(repo)["unsupported"], [])
        self.assertNotIn("## Code outside", (repo / ".slop-dr/audit.md").read_text())

    def test_gitignore_written(self):
        repo = fixture("mixed_repo")
        audit.run_audit(repo)
        lines = (repo / ".slop-dr/.gitignore").read_text().splitlines()
        for entry in ("audit.json", "audit.md", "evidence/"):
            self.assertIn(entry, lines)

    def test_audit_md_sections(self):
        repo = fixture("mixed_repo")
        md_path = repo / ".slop-dr/audit.md"
        audit.run_audit(repo, full=True)
        first = md_path.read_text()
        audit.run_audit(repo, full=True)
        second = md_path.read_text()
        for text in (first, second):
            lines = text.splitlines()
            self.assertEqual([h for h in lines if h in HEADINGS], HEADINGS)
        self.assertIn("## Config not reviewed", first.splitlines())
        self.assertIn("## Config not reviewed", second.splitlines())
        self.assertTrue(json.loads((repo / ".slop-dr/audit.json").read_text())["config_drafted"] is False)
        path = repo / ".slop-dr/config.json"
        cfg = json.loads(path.read_text())
        cfg["reviewed"] = True
        path.write_text(json.dumps(cfg))
        result = audit.run_audit(repo, full=True)
        self.assertIs(result["config_reviewed"], True)
        self.assertNotIn("## Config not reviewed", md_path.read_text().splitlines())

    def test_config_reviewed_in_audit_json(self):
        result = audit.run_audit(fixture("mixed_repo"))
        self.assertIs(result["config_reviewed"], False)
        self.assertIs(result["config_drafted"], True)

    def test_failing_gap_detail_is_not_the_description(self):
        repo = fixture("mixed_repo")
        result = audit.run_audit(repo)
        gap_lines = [l for l in (repo / ".slop-dr/audit.md").read_text().splitlines() if l[:1].isdigit()]
        self.assertTrue(gap_lines)
        for line in gap_lines:
            self.assertNotIn("(a banned-API list is configured)", line)
        gap = next(g for g in result["gaps"] if g["id"] == "l1.banned_api_list")
        self.assertEqual(gap["detail"], "no banned-API list found for this component: a ruff `banned-api` table "
                                        "(TID251) counts (an ast-grep rule counts as one only when its file has the "
                                        "top-level block `metadata:` with `  slop-dr: banned-api`)")

    def test_gap_order_prerequisites_then_size(self):
        cfg = {"version": 1, "components": [{"name": "alpha", "stack": "generic", "paths": ["alpha/**"]},
                                            {"name": "zulu", "stack": "generic", "paths": ["zulu/**"]}]}
        files = {".slop-dr/config.json": json.dumps(cfg), "alpha/a.txt": "a\n"}
        files.update({f"zulu/{i}.txt": "z\n" for i in range(5)})
        gaps = audit.run_audit(make_repo(files))["gaps"]
        self.assertEqual([(g["component"], g["id"]) for g in gaps[:2]],
                         [("zulu", "l2.linter_configured"), ("alpha", "l2.linter_configured")])
        # the generic stack cannot detect a type checker, so l2.typechecker_configured is not applicable
        self.assertEqual([g["id"] for g in gaps[2:4]], ["l1.banned_api_list"] * 2)

    def test_progress_counts(self):
        repo = fixture("mixed_repo")
        result = audit.run_audit(repo, full=True)
        web = component(result, "web")
        for layer in ("1", "2", "3"):
            checks = [c for c in web["checks"] if str(c["layer"]) == layer]
            passed = sum(c["result"] == "pass" for c in checks)
            applicable = sum(c["result"] != "na" for c in checks)  # a check the audit cannot tell still counts
            self.assertEqual(web["progress"][layer], [passed, applicable])
        self.assertEqual(web["progress"]["2"][0], 3)  # linter, type checker, linter in CI
        row = next(l for l in (repo / ".slop-dr/audit.md").read_text().splitlines() if l.startswith("| web "))
        p = web["progress"]
        self.assertEqual(row, f"| web | typescript | {p['1'][0]} of {p['1'][1]} (level 0) "
                              f"| {p['2'][0]} of {p['2'][1]} (level 1) | {p['3'][0]} of {p['3'][1]} (level 0) |")

    def test_next_steps(self):
        repo = fixture("mixed_repo")
        result = audit.run_audit(repo, full=True)
        md = (repo / ".slop-dr/audit.md").read_text()
        self.assertLess(md.index("## Guardrails"), md.index("## Next steps"))
        self.assertLess(md.index("## Next steps"), md.index("## Top gaps"))
        lines = md.split("## Next steps\n\n", 1)[1].split("\n\n", 1)[0].splitlines()
        self.assertIn("- svc layer 2 -> level 1: l2.typechecker_configured", lines)
        self.assertIn("- web layer 2 -> level 2: l2.typechecker_in_ci", lines)
        # grouped by check: a step shared by components is one line naming them all
        expected = {c["name"] for c in result["components"] for n in ("1", "2", "3") if c["levels"][n] not in (None, 3)}
        self.assertEqual({n for ln in lines for n in ln[2:].split(" layer ")[0].split(", ")}, expected)
        self.assertEqual(len(lines), len({ln.split(" layer ", 1)[1] for ln in lines}))

    def test_levels_cell_dash_without_applicable_checks(self):
        self.assertEqual(audit._cell(None, [0, 0]), "-")

    def test_judgement_findings_from_file(self):
        repo = fixture("mixed_repo")
        (repo / ".slop-dr").mkdir(exist_ok=True)
        (repo / ".slop-dr/judgement.md").write_text("\n- web/src/a.ts mixes fetch and state.\n\n")
        audit.run_audit(repo)
        text = (repo / ".slop-dr/audit.md").read_text()
        section = text.split("## Judgement findings\n", 1)[1]
        self.assertTrue(section.startswith("\n- web/src/a.ts mixes fetch and state.\n\n"
                                           "_Judgement findings do not affect the levels above._\n"))
        self.assertNotIn("_None recorded.", text)
        self.assertNotIn("mixes fetch", (repo / ".slop-dr/audit.json").read_text())

    def test_judgement_findings_placeholder_when_absent_or_empty(self):
        repo = fixture("mixed_repo")
        for content in (None, " \n\n"):
            if content is not None:
                (repo / ".slop-dr/judgement.md").write_text(content)
            audit.run_audit(repo, full=True)
            lines = (repo / ".slop-dr/audit.md").read_text().splitlines()
            i = lines.index("## Judgement findings")
            self.assertEqual(lines[i + 1:i + 3], ["", audit.JUDGEMENT])

    def test_cli_exit_2_on_bad_config(self):
        repo = make_repo({".slop-dr/config.json": "{"})
        out = subprocess.run([sys.executable, "bin/slopdr", "audit", "--repo", str(repo)],
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 2)
        self.assertIn(".slop-dr/config.json", out.stderr)


if __name__ == "__main__":
    unittest.main()


class SuppressionRatchetTest(unittest.TestCase):
    """A baseline for one kind of suppression comment does not ratchet another kind."""

    def _repo(self, baselines):
        files = {
            ".github/workflows/ci.yml": "on: push\njobs:\n  a:\n    steps:\n"
                                        "      - run: python3 .slop-dr/bin/check.py check\n",
            ".slop-dr/config.json": json.dumps({"version": 1, "components": [
                {"name": "svc", "stack": "python", "paths": ["svc/**"]},
                {"name": "core", "stack": "generic", "paths": ["core/**"]}]}),
            "svc/a.py": "import os  # noqa\n",
            "core/lib.rs": "#[allow(dead_code)]\nfn f() {}\n",
        }
        for rule in baselines:
            files[f".slop-dr/baseline/suppressions--{rule}.json"] = json.dumps(
                {"tool": "suppressions", "rule": rule, "total": 1, "paths": {"x": 1}})
        return make_repo(files)

    def _check(self, result, name):
        return next(c for c in component(result, name)["checks"] if c["id"] == "l1.suppressions_ratcheted")

    def test_baseline_for_another_pattern_does_not_count(self):
        result = audit.run_audit(self._repo(["noqa"]))
        self.assertEqual(self._check(result, "svc")["result"], "pass")
        core = self._check(result, "core")
        self.assertEqual(core["result"], "fail")
        self.assertEqual(core["detail"], "1 suppression comments with no baseline (allow)")

    def test_passes_when_every_pattern_found_has_a_baseline(self):
        result = audit.run_audit(self._repo(["noqa", "allow"]))
        self.assertEqual(self._check(result, "core")["result"], "pass")
