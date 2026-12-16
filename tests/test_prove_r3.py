"""Round-3 prove fixes: a skipped verify caps the result, coverage_exclude, kinds with no adapter, stale evidence."""
import json
import os
import unittest
from pathlib import Path

from slopdr import prove
from tests.helpers import commit_all
from tests.test_prove import (
    DOCTOR_PASS,
    VERIFY_PASS,
    branch_repo,
    evidence,
    record,
    result_line,
    section,
    write,
)

SKIPPED_VERIFY = {"version": 1, "results": [dict(VERIFY_PASS["results"][0], status="skipped")]}


def edit_config(repo: Path, edit) -> None:
    path = repo / ".slop-dr/config.json"
    cfg = json.loads(path.read_text())
    edit(cfg)
    path.write_text(json.dumps(cfg))
    commit_all(repo, "config")


def with_cli(cfg: dict) -> None:
    cfg["components"].append({"name": "tool", "kind": "native-app", "paths": ["tools/**"], "stack": "generic",
                              "commands": {"verify": "true"}})


def ready(repo: Path, verify: dict, exercised: list | None = None) -> Path:
    d = evidence(repo, exercised=[record("reveal-message")] if exercised is None else exercised, verify=verify)
    (d / "verify-doctor.json").write_text(json.dumps(DOCTOR_PASS))
    return d


class SkippedVerifyTest(unittest.TestCase):
    REASON = "web: no commands.verify registered, so its tests did not run"

    def test_nothing_deterministic_ran_is_not_proven(self):
        # A skipped verify with no other passing step means no deterministic check ran at all.
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n"})
        prove.plan(repo)
        ready(repo, SKIPPED_VERIFY)
        text, line = prove.summary_with_trailer(repo)
        self.assertEqual(result_line(text), "**Result: not proven.** deterministic verification not run for web")
        self.assertIn("Slop-Dr-Verified: not-proven ", line)

    def test_pipeline_replay_passing_still_needs_verify(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n"})
        prove.plan(repo)
        # Edit the plan before writing evidence: evidence older than plan.json is ignored as stale.
        plan_file = repo / prove.evidence_dir(repo) / "plan.json"
        p = json.loads(plan_file.read_text())
        p["components"][0]["kind"] = "agent-pipeline"
        plan_file.write_text(json.dumps(p))
        ready(repo, {"version": 1, "results": [
            dict(SKIPPED_VERIFY["results"][0]),
            {"component": "web", "step": "index", "status": "pass", "detail": "", "cases": []},
            {"component": "web", "step": "replay", "status": "pass", "detail": "", "cases": []}]})
        self.assertEqual(result_line(prove.summary(repo)), f"**Result: partly proven.** {self.REASON}")

    def test_other_reasons_keep_not_proven(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n"})
        prove.plan(repo)
        ready(repo, SKIPPED_VERIFY, exercised=[])
        self.assertEqual(result_line(prove.summary(repo)),
                         "**Result: not proven.** deterministic verification not run for web; "
                         "1 planned entry not exercised (1 no record)")


class CoverageExcludeTest(unittest.TestCase):
    def test_excluded_changed_file_is_not_unmapped(self):
        repo = branch_repo()
        edit_config(repo, lambda cfg: cfg["components"][0].update(verify={"coverage_exclude": ["web/tests/**"]}))
        write(repo, {"web/src/panel/panel.js": "// changed\n", "web/tests/panel.test.js": "// test\n"})
        commit_all(repo, "change")
        c = prove.plan(repo)["components"][0]
        self.assertEqual(c["unmapped"], [])
        ready(repo, VERIFY_PASS)
        self.assertEqual(result_line(prove.summary(repo)), "**Result: proven.**")


class NoAdapterTest(unittest.TestCase):
    def repo(self, changes: dict) -> Path:
        repo = branch_repo()
        edit_config(repo, with_cli)
        write(repo, changes)
        commit_all(repo, "change")
        prove.plan(repo)
        return repo

    def test_listed_and_verdict_left_alone(self):
        repo = self.repo({"web/src/panel/panel.js": "// changed\n", "tools/run.py": "# changed\n"})
        ready(repo, VERIFY_PASS)
        text = prove.summary(repo)
        self.assertEqual(result_line(text), "**Result: proven.**")
        self.assertEqual(section(text, "### Not verifiable here").strip(), "- tool (native-app)")
        self.assertNotIn("tools/run.py", section(text, "### Not covered by any map"))

    def test_only_unverifiable_is_nothing_to_verify(self):
        repo = self.repo({"tools/run.py": "# changed\n"})
        text, line = prove.summary_with_trailer(repo)
        self.assertEqual(result_line(text), "**Result: nothing to verify.**")
        self.assertIn("Slop-Dr-Verified: nothing-to-verify ", line)

    def test_reasons_name_the_component(self):
        repo = self.repo({"web/src/panel/panel.js": "// changed\n", "tools/run.py": "# changed\n"})
        evidence(repo, exercised=[record("reveal-message")])
        self.assertEqual(result_line(prove.summary(repo)), "**Result: not proven.** readiness not checked for web; "
                                                           "deterministic verification not run for web")


class StaleEvidenceTest(unittest.TestCase):
    def test_evidence_older_than_plan_is_ignored(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n"})
        prove.plan(repo)
        d = ready(repo, VERIFY_PASS)
        (d / "answers.json").write_text("[]")
        old = (d / "plan.json").stat().st_mtime - 10
        for name in ("exercised.json", "answers.json"):
            os.utime(d / name, (old, old))
        text = prove.summary(repo)
        self.assertEqual(result_line(text), "**Result: not proven.** 1 planned entry not exercised (1 no record)")
        self.assertIn("Ignored answers.json: written before the current plan.\n", text)
        self.assertIn("Ignored exercised.json: written before the current plan.\n", text)

    def test_evidence_after_plan_is_used(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n"})
        prove.plan(repo)
        ready(repo, VERIFY_PASS)
        text = prove.summary(repo)
        self.assertEqual(result_line(text), "**Result: proven.**")
        self.assertNotIn("Ignored", text)

    def test_skill_says_to_rewrite_evidence(self):
        skill = (Path(__file__).resolve().parent.parent / "skills/prove/SKILL.md").read_text()
        self.assertIn("after re-planning, write `exercised.json` and `answers.json` again", " ".join(skill.split()))


if __name__ == "__main__":
    unittest.main()
