import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from slopdr import prove
from tests.helpers import commit_all, fixture

ROOT = Path(__file__).resolve().parent.parent
MAP = ".claude/skills/verify-web/references/panel.md"
TWO_ENTRY_MAP = """---
paths:
  - "web/src/panel/**"
---
# Message panel

## Sub-features
- entry-a: first behaviour
- entry-b: second behaviour

## How to get to it (user POV)
Home page.

## Driving it
Click.

## Gotchas
None.
"""


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


def write(repo: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text)


def branch_repo(changes: dict[str, str] | None = None) -> Path:
    """ui_repo with origin/HEAD at the initial commit and branch feature/x carrying `changes` committed."""
    repo = fixture("ui_repo")
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    git(repo, "checkout", "-q", "-b", "feature/x")
    if changes:
        write(repo, changes)
        commit_all(repo, "change")
    return repo


def cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(ROOT / "bin" / "slopdr"), *args], capture_output=True, text=True)


def section(text: str, heading: str) -> str:
    start = text.index(heading + "\n") + len(heading) + 1
    end = text.find("\n### ", start)
    return text[start:] if end == -1 else text[start:end]


def set_sensitive(repo: Path, sensitive: bool) -> None:
    path = repo / ".slop-dr/config.json"
    cfg = json.loads(path.read_text())
    cfg["components"][0]["sensitive"] = sensitive
    path.write_text(json.dumps(cfg))


def evidence(repo: Path, exercised: list | None = None, verify: dict | None = None) -> Path:
    d = repo / prove.evidence_dir(repo)
    d.mkdir(parents=True, exist_ok=True)
    if exercised is not None:
        (d / "exercised.json").write_text(json.dumps(exercised))
    if verify is not None:
        (d / "verify.json").write_text(json.dumps(verify))
    return d


def record(entry: str, status: str = "exercised", **extra) -> dict:
    return {"component": "web", "map": "panel.md", "entry": entry, "status": status,
            "observed": "", "artifacts": [], "reason": "", **extra}


DOCTOR_PASS = {"version": 1, "results": [
    {"component": "web", "step": "doctor", "status": "pass", "detail": "", "cases": []}]}
VERIFY_PASS = {"version": 1, "results": [
    {"component": "web", "step": "verify", "status": "pass", "detail": "", "cases": []}]}


def keep_mtime(path: Path, text: str) -> None:
    """Rewrite a file without making it newer: an edited plan.json must not make earlier evidence look stale."""
    st = path.stat()
    path.write_text(text)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))


def result_line(text: str) -> str:
    return text.splitlines()[2]


def case(cid: str, passed: int, failures: list[str]) -> dict:
    return {"id": cid, "judge": "structural", "runs": 1, "passed": passed, "failures": failures}


class PlanTest(unittest.TestCase):
    def test_plan_maps_changed_file_to_map_and_entries(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n"})
        p = prove.plan(repo)
        self.assertEqual(p["base"], "origin/HEAD")
        self.assertEqual(len(p["components"]), 1)
        c = p["components"][0]
        self.assertEqual((c["name"], c["kind"], c["sensitive"]), ("web", "ui", True))
        self.assertEqual(c["changed"], ["web/src/panel/panel.js"])
        self.assertEqual(c["maps"], [{"file": MAP, "matched": ["web/src/panel/panel.js"], "entries": ["reveal-message"],
                                     "unreachable": {}}])
        self.assertEqual(c["unmapped"], [])
        self.assertEqual(p["unowned"], [])
        written = json.loads((repo / ".slop-dr/evidence/feature-x/plan.json").read_text())
        self.assertEqual(written, p)

    def test_unmapped_counts_only_stack_source_files(self):
        cfg = json.loads((ROOT / "tests/fixtures/ui_repo/.slop-dr/config.json").read_text())
        cfg["components"][0]["stack"] = "typescript"
        repo = branch_repo({"web/package.json": "{}\n", "web/package-lock.json": "{}\n", "web/src/a.ts": "let a = 1\n",
                            ".slop-dr/config.json": json.dumps(cfg)})
        c = prove.plan(repo)["components"][0]
        self.assertEqual(c["changed"], ["web/package-lock.json", "web/package.json", "web/src/a.ts"])
        self.assertEqual(c["unmapped"], ["web/src/a.ts"])

    def test_plan_reports_unmapped_file(self):
        repo = branch_repo({"web/server/health.js": "// changed\n"})
        c = prove.plan(repo)["components"][0]
        self.assertEqual(c["unmapped"], ["web/server/health.js"])
        self.assertEqual(c["maps"], [])

    def test_plan_reports_unowned_file(self):
        repo = branch_repo({"README.md": "# readme\n"})
        p = prove.plan(repo)
        self.assertEqual(p["unowned"], ["README.md"])
        self.assertEqual(p["components"], [])

    def test_plan_includes_uncommitted_and_untracked(self):
        repo = branch_repo()
        write(repo, {"web/src/list/list.js": "// uncommitted\n", "web/src/panel/new.js": "// untracked\n"})
        c = prove.plan(repo)["components"][0]
        self.assertEqual(c["changed"], ["web/src/list/list.js", "web/src/panel/new.js"])

    def test_plan_includes_deleted_file(self):
        repo = branch_repo()
        (repo / "web/src/panel/panel.js").unlink()
        commit_all(repo, "delete")
        c = prove.plan(repo)["components"][0]
        self.assertEqual(c["maps"][0]["matched"], ["web/src/panel/panel.js"])

    def test_plan_excludes_evidence_dir(self):
        repo = branch_repo()
        write(repo, {".slop-dr/evidence/other/exercised.json": "[]\n"})
        prove.plan(repo)
        p = prove.plan(repo)  # the second run also sees the first run's plan.json
        self.assertEqual((p["components"], p["unowned"]), ([], []))

    def test_plan_lists_slop_doctor_files_as_tooling(self):
        repo = branch_repo({".slop-dr/config.json": (fixture("ui_repo", git=False) / ".slop-dr/config.json").read_text() + "\n",
            MAP: TWO_ENTRY_MAP, "web/src/panel/panel.js": "// changed\n"})
        p = prove.plan(repo)
        self.assertEqual(p["tooling"], [MAP, ".slop-dr/config.json"])
        self.assertEqual(p["unowned"], [])
        self.assertEqual(p["components"][0]["unmapped"], [])
        self.assertEqual(p["components"][0]["changed"], ["web/src/panel/panel.js"])
        text = prove.summary(repo)
        tooling = section(text, "### Slop Doctor files changed")
        self.assertIn(".slop-dr/config.json", tooling)
        self.assertIn(MAP, tooling)
        self.assertNotIn(".slop-dr/config.json", section(text, "### Not covered by any map"))
        self.assertLess(text.index("### Not covered by any map"), text.index("### Slop Doctor files changed"))

    def test_plan_names_adapter_instructions(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n"})
        self.assertEqual(prove.plan(repo)["components"][0]["instructions"], "adapters/components/ui/prove.md")

    def test_plan_lists_malformed_maps(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n", MAP: "no frontmatter\n"})
        c = prove.plan(repo)["components"][0]
        self.assertEqual(c["malformed_maps"], [MAP])
        self.assertEqual(c["unmapped"], ["web/src/panel/panel.js"])

    def test_evidence_dir_sanitises_branch(self):
        repo = branch_repo()
        self.assertEqual(prove.evidence_dir(repo), Path(".slop-dr/evidence/feature-x"))
        self.assertEqual(prove.plan(repo)["evidence_dir"], ".slop-dr/evidence/feature-x")

    def test_plan_cli_prints_plan_path(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n"})
        out = cli("prove", "plan", "--repo", str(repo), "--base", "origin/main")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(Path(out.stdout.strip()), repo / ".slop-dr/evidence/feature-x/plan.json")

    def test_plan_cli_notes_fallback_to_head(self):
        repo = fixture("ui_repo")
        write(repo, {"web/src/panel/panel.js": "// changed\n"})
        out = cli("prove", "plan", "--repo", str(repo))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stderr, "note: no origin/HEAD; comparing against HEAD covers only uncommitted and "
                                     "untracked changes. Pass --base <ref> to include commits.\n")
        self.assertEqual(json.loads(Path(out.stdout.strip()).read_text())["base"], "HEAD")
        self.assertEqual(cli("prove", "plan", "--repo", str(repo), "--base", "HEAD").stderr, "")
        self.assertEqual(cli("prove", "plan", "--repo", str(branch_repo())).stderr, "")

    def test_plan_outside_git_is_exit_2(self):
        repo = fixture("ui_repo", git=False)
        out = cli("prove", "plan", "--repo", str(repo))
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertIn("git", out.stderr)

    def test_unknown_base_ref_is_exit_2(self):
        repo = branch_repo()
        out = cli("prove", "plan", "--repo", str(repo), "--base", "no-such-ref")
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertIn("no-such-ref", out.stderr)


class SummaryTest(unittest.TestCase):
    def test_summary_lists_exercised_and_missing(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n", MAP: TWO_ENTRY_MAP})
        prove.plan(repo)
        evidence(repo, exercised=[record("entry-a")])
        text = prove.summary(repo)
        self.assertIn("entry-a", section(text, "### Exercised"))
        missing = section(text, "### Not exercised")
        self.assertIn("entry-b", missing)
        self.assertIn("no record", missing)
        self.assertNotIn("entry-a", missing)

    def test_summary_marks_record_not_in_plan(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n"})
        prove.plan(repo)
        evidence(repo, exercised=[record("reveal-message"), record("other-entry")])
        self.assertIn("other-entry (not in plan)", section(prove.summary(repo), "### Exercised"))

    def test_summary_reports_unmapped_files(self):
        repo = branch_repo({"web/server/health.js": "// changed\n"})
        prove.plan(repo)
        self.assertIn("web/server/health.js", section(prove.summary(repo), "### Not covered by any map"))

    def test_summary_reports_malformed_maps(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n", MAP: "no frontmatter\n"})
        prove.plan(repo)
        self.assertIn(MAP, section(prove.summary(repo), "### Not covered by any map"))

    def test_summary_without_verify_json_says_not_run(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n"})
        prove.plan(repo)
        text = prove.summary(repo)
        self.assertTrue(text.startswith("## Verification evidence\n\n**Result: not proven.** "))
        self.assertEqual(section(text, "### Deterministic verification").strip(), "Not run.")

    def test_summary_readiness_lists_doctor_results(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n"})
        prove.plan(repo)
        (evidence(repo) / "verify-doctor.json").write_text(json.dumps({"version": 1, "results": [
            {"component": "web", "step": "doctor", "status": "fail", "detail": "ACME-TRACE", "cases": []}]}))
        text = prove.summary(repo)
        self.assertEqual(section(text, "### Readiness").strip(), "- fail web doctor: `true`")
        self.assertNotIn("ACME-TRACE", text)
        self.assertLess(text.index("### Changed components"), text.index("### Readiness"))
        self.assertLess(text.index("### Readiness"), text.index("### Deterministic verification"))

    def test_summary_readiness_without_doctor_file(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n"})
        prove.plan(repo)
        self.assertEqual(section(prove.summary(repo), "### Readiness").strip(), "Not checked.")

    def test_malformed_verify_doctor_is_exit_2(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n"})
        prove.plan(repo)
        (evidence(repo) / "verify-doctor.json").write_text(json.dumps({"version": 1}))
        out = cli("prove", "summary", "--repo", str(repo))
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertIn("verify-doctor.json", out.stderr)

    def test_summary_includes_case_counts_and_failing_ids(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n"})
        prove.plan(repo)
        cases = [case("case-001", 0, ["mismatch:C1"])] + [case(f"case-00{i}", 1, []) for i in (2, 3, 4)]
        evidence(repo, verify={"version": 1, "results": [
            {"component": "web", "step": "replay", "status": "fail", "detail": "x", "cases": cases}]})
        line = section(prove.summary(repo), "### Deterministic verification")
        self.assertIn("fail web replay", line)
        self.assertIn("3/4", line)
        self.assertIn("case-001: mismatch:C1", line)

    def test_summary_includes_live_results(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n"})
        prove.plan(repo)
        d = evidence(repo, verify={"version": 1, "results": [
            {"component": "web", "step": "replay", "status": "pass", "detail": "", "cases": [case("case-001", 1, [])]}]})
        (d / "verify-live.json").write_text(json.dumps({"version": 1, "results": [
            {"component": "web", "step": "live", "status": "fail", "detail": "ACME-TRACE",
             "cases": [case("case-002", 0, ["mismatch:C1"])]}]}))
        found = section(prove.summary(repo), "### Deterministic verification").strip().splitlines()
        self.assertEqual(len(found), 2, found)
        self.assertTrue(found[0].startswith("- pass web replay"), found)
        self.assertTrue(found[1].startswith("- live: fail web live"), found)
        self.assertIn("case-002: mismatch:C1", found[1])
        self.assertNotIn("ACME-TRACE", found[1])

    def test_malformed_verify_live_is_exit_2(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n"})
        prove.plan(repo)
        (evidence(repo) / "verify-live.json").write_text(json.dumps({"version": 1}))
        out = cli("prove", "summary", "--repo", str(repo))
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertIn("verify-live.json", out.stderr)

    def test_sensitive_summary_withholds_text(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n", MAP: TWO_ENTRY_MAP})
        prove.plan(repo)
        evidence(repo, exercised=[
            record("entry-a", observed="ACME-SECRET", artifacts=["acme.png"]),
            record("entry-b", "unreachable", reason="needs ACME login", reason_code="needs_account")],
            verify={"version": 1, "results": [
                {"component": "web", "step": "verify", "status": "fail", "detail": "ACME-TRACE", "cases": []},
                {"component": "web", "step": "replay", "status": "fail", "detail": "ACME-TRACE",
                 "cases": [case("case-001", 0, ["mismatch:C1"])]}]})
        text = prove.summary(repo)
        for leak in ["ACME-SECRET", "acme.png", "needs ACME login", "ACME-TRACE"]:
            self.assertNotIn(leak, text)
        self.assertNotIn("reason withheld", text)
        self.assertIn("- web / panel.md / entry-b: unreachable (needs_account)\n", text)
        self.assertIn("case-001: mismatch:C1", text)

    def test_nonsensitive_summary_shows_observed_and_artifacts(self):
        repo = branch_repo()
        set_sensitive(repo, False)
        write(repo, {"web/src/panel/panel.js": "// changed\n"})
        commit_all(repo, "change")
        prove.plan(repo)
        evidence(repo, exercised=[record("reveal-message", observed="message shown after click",
                                         artifacts=["reveal.png"])])
        exercised = section(prove.summary(repo), "### Exercised")
        self.assertIn("message shown after click", exercised)
        self.assertIn("reveal.png", exercised)

    def test_unreachable_without_reason_is_exit_2(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n"})
        prove.plan(repo)
        evidence(repo, exercised=[record("reveal-message", "unreachable")])
        out = cli("prove", "summary", "--repo", str(repo))
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertIn("reason", out.stderr)

    def test_reason_code_shown_without_free_text_for_sensitive(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n"})
        prove.plan(repo)
        evidence(repo, exercised=[record("reveal-message", "unreachable", reason="ACME backend down",
                                         reason_code="needs_backend")])
        text = prove.summary(repo)
        self.assertEqual(section(text, "### Not exercised").strip(),
                         "- web / panel.md / reveal-message: unreachable (needs_backend)")
        self.assertNotIn("ACME backend down", text)

    def test_reason_code_then_free_text_for_nonsensitive(self):
        repo = branch_repo()
        set_sensitive(repo, False)
        write(repo, {"web/src/panel/panel.js": "// changed\n"})
        commit_all(repo, "change")
        prove.plan(repo)
        evidence(repo, exercised=[record("reveal-message", "skipped", reason="covered by e2e suite",
                                         reason_code="out_of_scope")])
        self.assertEqual(section(prove.summary(repo), "### Not exercised").strip(),
                         "- web / panel.md / reveal-message: skipped (out_of_scope): covered by e2e suite")

    def test_missing_or_unknown_reason_code_is_exit_2(self):
        for extra in ({}, {"reason_code": "lazy"}):
            with self.subTest(extra=extra):
                repo = branch_repo({"web/src/panel/panel.js": "// changed\n"})
                prove.plan(repo)
                evidence(repo, exercised=[record("reveal-message", "skipped", reason="x", **extra)])
                out = cli("prove", "summary", "--repo", str(repo))
                self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
                self.assertIn("reason_code", out.stderr)

    def test_exercised_record_needs_no_reason_code(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n"})
        prove.plan(repo)
        evidence(repo, exercised=[record("reveal-message")])
        self.assertEqual(cli("prove", "summary", "--repo", str(repo)).returncode, 0)

    def test_verify_line_shows_command(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n"})
        prove.plan(repo)
        evidence(repo, verify={"version": 1, "results": [
            {"component": "web", "step": "verify", "status": "pass", "detail": "ACME-TRACE", "cases": []}]})
        text = prove.summary(repo)
        self.assertEqual(section(text, "### Deterministic verification").strip(), "- pass web verify: `true`")
        self.assertNotIn("ACME-TRACE", text)

    def test_verify_line_unchanged_without_command(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n"})
        p = prove.plan(repo)
        p["components"][0]["commands"] = {}
        (repo / p["evidence_dir"] / "plan.json").write_text(json.dumps(p))
        d = evidence(repo, verify={"version": 1, "results": [
            {"component": "web", "step": "verify", "status": "pass", "detail": "", "cases": []}]})
        (d / "verify-doctor.json").write_text(json.dumps(DOCTOR_PASS))
        text = prove.summary(repo)
        self.assertEqual(section(text, "### Deterministic verification").strip(), "- pass web verify")
        self.assertEqual(section(text, "### Readiness").strip(), "- pass web doctor")

    def test_summary_is_deterministic(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n", "web/server/health.js": "// x\n"})
        prove.plan(repo)
        evidence(repo, exercised=[record("reveal-message")])
        first = prove.summary(repo)
        self.assertEqual(prove.summary(repo), first)
        self.assertEqual((repo / ".slop-dr/evidence/feature-x/summary.md").read_text(), first)


class ResultLineTest(unittest.TestCase):
    def proven_repo(self) -> Path:
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n"})
        prove.plan(repo)
        d = evidence(repo, exercised=[record("reveal-message")], verify=VERIFY_PASS)
        (d / "verify-doctor.json").write_text(json.dumps(DOCTOR_PASS))
        return repo

    def test_proven(self):
        text = prove.summary(self.proven_repo())
        self.assertRegex(text, r"\A## Verification evidence\n\n\*\*Result: proven\.\*\*\n\n"
                               r"Exercised tree: [0-9a-f]{12}\n\n### Changed components\n")

    def test_live_results_do_not_affect_result(self):
        repo = self.proven_repo()
        (repo / prove.evidence_dir(repo) / "verify-live.json").write_text(json.dumps({"version": 1, "results": [
            {"component": "web", "step": "live", "status": "fail", "detail": "", "cases": []}]}))
        self.assertEqual(result_line(prove.summary(repo)), "**Result: proven.**")

    def test_each_reason_alone(self):
        def drop(name):
            return lambda repo, d: (d / name).unlink()

        def set_file(name, data):
            return lambda repo, d: (d / name).write_text(json.dumps(data))

        def status(s):
            return {"version": 1, "results": [dict(VERIFY_PASS["results"][0], status=s)]}

        def plan_edit(**fields):
            def f(repo, d):
                p = json.loads((d / "plan.json").read_text())
                p["components"][0].update(fields)
                keep_mtime(d / "plan.json", json.dumps(p))
            return f

        cases = {
            "readiness not checked for web": drop("verify-doctor.json"),
            "readiness failed": set_file("verify-doctor.json", {"version": 1, "results": [
                dict(DOCTOR_PASS["results"][0], status="fail")]}),
            "deterministic verification not run for web": drop("verify.json"),
            "deterministic verification failed": set_file("verify.json", status("error")),
            "1 planned entry not exercised (1 needs_backend)": set_file("exercised.json", [
                record("reveal-message", "unreachable", reason="x", reason_code="needs_backend")]),
            "2 changed files not covered by any map": plan_edit(unmapped=["web/a.js", "web/b.js"]),
            "1 malformed map": plan_edit(malformed_maps=[MAP]),
        }
        for reason, mutate in cases.items():
            with self.subTest(reason=reason):
                repo = self.proven_repo()
                mutate(repo, repo / prove.evidence_dir(repo))
                self.assertEqual(result_line(prove.summary(repo)), f"**Result: not proven.** {reason}")

    def test_every_planned_component_needs_a_pass(self):
        # A doctor or verify file with no result for a planned component, or only a skipped one, proves nothing for it.
        for name, data, reason in [
                ("verify-doctor.json", {"version": 1, "results": []}, "readiness not checked for web"),
                ("verify-doctor.json", {"version": 1, "results": [dict(DOCTOR_PASS["results"][0], status="skipped")]},
                 "readiness not checked for web"),
                ("verify.json", {"version": 1, "results": [dict(VERIFY_PASS["results"][0], component="other")]},
                 "deterministic verification not run for web")]:
            with self.subTest(name=name, data=data):
                repo = self.proven_repo()
                (repo / prove.evidence_dir(repo) / name).write_text(json.dumps(data))
                self.assertEqual(result_line(prove.summary(repo)), f"**Result: not proven.** {reason}")

    def test_no_planned_entries(self):
        repo = branch_repo({"web/server/health.js": "// changed\n"})
        prove.plan(repo)
        d = evidence(repo, verify=VERIFY_PASS)
        (d / "verify-doctor.json").write_text(json.dumps(DOCTOR_PASS))
        self.assertEqual(result_line(prove.summary(repo)),
                         "**Result: not proven.** 1 changed file not covered by any map; no planned entries")

    def test_several_reasons(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n", MAP: TWO_ENTRY_MAP})
        prove.plan(repo)
        evidence(repo, exercised=[record("entry-a")])
        self.assertEqual(result_line(prove.summary(repo)),
                         "**Result: not proven.** readiness not checked for web; deterministic verification not run for web; "
                         "1 planned entry not exercised (1 no record)")

    def test_not_exercised_reason_broken_down_by_code(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n", MAP: TWO_ENTRY_MAP})
        prove.plan(repo)
        evidence(repo, exercised=[record("entry-a", "skipped", reason="x", reason_code="out_of_scope"),
                                  record("entry-b", "unreachable", reason="x", reason_code="needs_backend")])
        self.assertIn("; 2 planned entries not exercised (1 needs_backend, 1 out_of_scope)",
                      result_line(prove.summary(repo)))

    def test_nothing_to_verify(self):
        repo = branch_repo({"README.md": "# readme\n"})
        prove.plan(repo)
        self.assertEqual(result_line(prove.summary(repo)), "**Result: nothing to verify.**")


THREE_ENTRY_MAP = TWO_ENTRY_MAP.replace("---\n# Message", "unreachable:\n  - entry-b: needs_backend\n"
                                        "  - entry-c: needs_hardware\n---\n# Message").replace(
    "- entry-b: second behaviour\n", "- entry-b: second behaviour\n- entry-c: third behaviour\n")
UNREACHABLE_B = record("entry-b", "unreachable", reason="x", reason_code="needs_backend")
UNREACHABLE_C = record("entry-c", "unreachable", reason="x", reason_code="needs_hardware")
DOCTOR_FAIL = {"version": 1, "results": [dict(DOCTOR_PASS["results"][0], status="fail")]}


class PartlyProvenTest(unittest.TestCase):
    def repo(self, exercised: list, doctor: dict = DOCTOR_PASS) -> Path:
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n", MAP: THREE_ENTRY_MAP})
        prove.plan(repo)
        d = evidence(repo, exercised=exercised, verify=VERIFY_PASS)
        (d / "verify-doctor.json").write_text(json.dumps(doctor))
        return repo

    def test_plan_lists_declared_unreachable(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n", MAP: THREE_ENTRY_MAP})
        m = prove.plan(repo)["components"][0]["maps"][0]
        self.assertEqual(m["unreachable"], {"entry-b": "needs_backend", "entry-c": "needs_hardware"})

    def test_partly_proven(self):
        text = prove.summary(self.repo([record("entry-a"), UNREACHABLE_B, UNREACHABLE_C]))
        self.assertEqual(result_line(text),
                         "**Result: partly proven.** Every planned entry that can be exercised was exercised; "
                         "2 declared unreachable were not (1 needs_backend, 1 needs_hardware).")
        self.assertEqual(section(text, "### Not exercised").strip().splitlines(), [
            "- web / panel.md / entry-b (declared unreachable): unreachable (needs_backend)",
            "- web / panel.md / entry-c (declared unreachable): unreachable (needs_hardware)"])

    def test_partly_proven_singular(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n",
                            MAP: TWO_ENTRY_MAP.replace("---\n# Message", "unreachable:\n  - entry-b: needs_backend\n---\n# Message")})
        prove.plan(repo)
        d = evidence(repo, exercised=[record("entry-a"), UNREACHABLE_B], verify=VERIFY_PASS)
        (d / "verify-doctor.json").write_text(json.dumps(DOCTOR_PASS))
        self.assertEqual(result_line(prove.summary(repo)),
                         "**Result: partly proven.** Every planned entry that can be exercised was exercised; "
                         "1 declared unreachable was not (1 needs_backend).")

    def test_stays_not_proven(self):
        wrong_code = dict(UNREACHABLE_C, reason_code="needs_backend")
        skipped = dict(UNREACHABLE_C, status="skipped")
        for name, records, reason in [
                ("undeclared entry", [UNREACHABLE_B, UNREACHABLE_C, record("entry-a", "unreachable", reason="x",
                                                                           reason_code="needs_backend")],
                 "3 planned entries not exercised (2 needs_backend, 1 needs_hardware)"),
                ("different code", [record("entry-a"), UNREACHABLE_B, wrong_code],
                 "2 planned entries not exercised (2 needs_backend)"),
                ("skipped, not unreachable", [record("entry-a"), UNREACHABLE_B, skipped],
                 "2 planned entries not exercised (1 needs_backend, 1 needs_hardware)"),
                ("no record", [record("entry-a"), UNREACHABLE_B],
                 "2 planned entries not exercised (1 needs_backend, 1 no record)")]:
            with self.subTest(name):
                self.assertEqual(result_line(prove.summary(self.repo(records))), f"**Result: not proven.** {reason}")

    def test_nothing_exercised_stays_not_proven(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n", MAP: TWO_ENTRY_MAP.replace(
            "---\n# Message", "unreachable:\n  - entry-a: needs_backend\n  - entry-b: needs_backend\n---\n# Message")})
        prove.plan(repo)
        d = evidence(repo, exercised=[dict(UNREACHABLE_B, entry="entry-a"), UNREACHABLE_B], verify=VERIFY_PASS)
        (d / "verify-doctor.json").write_text(json.dumps(DOCTOR_PASS))
        self.assertEqual(result_line(prove.summary(repo)),
                         "**Result: not proven.** 2 planned entries not exercised (2 needs_backend)")

    def test_other_reason_keeps_not_proven(self):
        repo = self.repo([record("entry-a"), UNREACHABLE_B, UNREACHABLE_C])
        (repo / prove.evidence_dir(repo) / "verify.json").unlink()
        self.assertEqual(result_line(prove.summary(repo)),
                         "**Result: not proven.** deterministic verification not run for web; "
                         "2 planned entries not exercised (1 needs_backend, 1 needs_hardware)")

    def test_no_record_marked_declared(self):
        text = prove.summary(self.repo([record("entry-a"), UNREACHABLE_B]))
        self.assertIn("- web / panel.md / entry-c (declared unreachable): no record", section(text, "### Not exercised"))

    def test_plan_without_unreachable_still_reads(self):
        # A plan.json written before maps carried `unreachable` still summarises.
        repo = self.repo([record("entry-a"), UNREACHABLE_B, UNREACHABLE_C])
        path = repo / prove.evidence_dir(repo) / "plan.json"
        p = json.loads(path.read_text())
        del p["components"][0]["maps"][0]["unreachable"]
        keep_mtime(path, json.dumps(p))
        self.assertTrue(result_line(prove.summary(repo)).startswith("**Result: not proven.** 2 planned"))


class UnreadyEvidenceTest(unittest.TestCase):
    CAVEAT = " (readiness did not pass; this evidence may be about a stale or unready build)"

    def summary(self, doctor) -> str:
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n"})
        prove.plan(repo)
        d = evidence(repo, exercised=[record("reveal-message")], verify=VERIFY_PASS)
        if doctor is not None:
            (d / "verify-doctor.json").write_text(json.dumps(doctor))
        return prove.summary(repo)

    def test_failed_or_missing_readiness_marks_exercised(self):
        for doctor in (DOCTOR_FAIL, None):
            with self.subTest(doctor=doctor):
                lines = section(self.summary(doctor), "### Exercised").strip().splitlines()
                self.assertEqual(lines, [
                    "Readiness did not pass for web, so entries marked below may have been driven on a stale or "
                    "unready build.",
                    "- web / panel.md / reveal-message" + self.CAVEAT])

    def test_passed_readiness_has_no_caveat(self):
        self.assertEqual(section(self.summary(DOCTOR_PASS), "### Exercised").strip(),
                         "- web / panel.md / reveal-message")

    def test_reason_codes_include_native_only(self):
        self.assertIn("native_only", prove.REASON_CODES)


if __name__ == "__main__":
    unittest.main()
