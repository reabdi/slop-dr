"""0.41.0 adoption path: enforced skip patterns counted like the others, ledger source lines found again after they
move, the fix named for a ledger entry with no check entry, and vendor leaving alone a Ruff config the repo's own
check reads. Every repo here is invented."""
import json
import unittest
from pathlib import Path

from slopdr import audit, garden, ledger, vendor
from tests.helpers import make_repo
from tests.test_adoption_path import BAD_FIXTURE, PY, SKIP_PATTERN, audit_of, prose

ROOT = Path(__file__).resolve().parent.parent
SKIPPED = {"tests/test_b.py": "import pytest\n\n\n@pytest.mark.skip\ndef test_b():\n    pass\n"}


def cfg_with(**extra) -> dict:
    return {"version": 1, "components": [{"name": "root", "paths": ["**"], "stack": "python"}], **extra}


class EnforcedPatternCountsTest(unittest.TestCase):
    def test_the_audit_counts_an_enforced_pattern_as_a_suppression(self):
        def count(**extra):
            files = {**PY, **SKIPPED, ".slop-dr/config.json": json.dumps(cfg_with(**extra))}
            return audit.run_audit(make_repo(files), write=False)["metrics"]["suppressions"]
        self.assertEqual(count(), 0)
        self.assertEqual(count(enforce_patterns=["test-skip-py"]), 1)

    def test_vendor_names_an_enforced_pattern_with_no_baseline(self):
        for enforce, expected in (([], []), (["test-skip-py"], ["test-skip-py"])):
            repo = make_repo({**SKIPPED, ".slop-dr/config.json": json.dumps(cfg_with(enforce_patterns=enforce)),
                              ".slop-dr/bin/suppressions.json": json.dumps([SKIP_PATTERN])})
            notes = vendor._unbaselined_suppressions(repo)
            self.assertEqual([n.rsplit(" ", 1)[1] for n in notes], expected, notes)

    def test_an_upgrade_baselines_a_new_enforced_pattern(self):
        for enforce, written in (([], False), (["test-skip-py"], True)):
            repo = make_repo(SKIPPED)
            vendor._baseline_new_patterns(repo, cfg_with(enforce_patterns=enforce), [SKIP_PATTERN])
            self.assertEqual((repo / ".slop-dr/baseline/suppressions--test-skip-py.json").exists(), written)

    def test_garden_does_not_list_an_enforced_pattern_as_observed(self):
        repo, result = make_repo(SKIPPED), {"review_process": [], "components": []}
        for enforce, listed in (([], True), (["test-skip-py"], False)):
            rows = garden.observed(repo, list(SKIPPED), cfg_with(enforce_patterns=enforce), result)
            self.assertEqual({"pattern": "test-skip-py", "found": 1} in rows, listed, rows)


MD = "# Rules\n\n1. **Time comes from the clock.** Never call\n   `time.time()` directly; use `app.clock`.\n"
MOVED = "# Rules\n\n1. **No `print()` in `app/`.** Use the logger.\n\n" + MD[len("# Rules\n\n"):].replace("1.", "2.", 1)
RULE_LINE = "1. **Time comes from the clock.** Never call"
CHECKS = [{"tool": "ast-grep", "format": "ast_grep", "command": "ast-grep scan --json", "cwd": "."}]


def entry(source_hash=None, ref="CLAUDE.md:3") -> str:
    data = {"id": "2026-01-01-x", "correction": "Never call time.time() directly; take the time from app.clock.",
            "source": "prose", "rung": 2, "tool": "ast-grep", "rule": "no-wall-time", "baseline_count": 0,
            "fixtures": None, "prose_removed": None, "date": "2026-01-01", "component": "root", "subject": None,
            "source_ref": ref, "trigger": None, "question": None}
    return json.dumps({**data, **({"source_hash": source_hash} if source_hash else {})})


def ledger_problems(md: str, text: str, kind: str = "source_") -> list[str]:
    repo = make_repo({"CLAUDE.md": md, ".slop-dr/ledger/2026-01-01-x.json": text})
    out = garden.ledger_section(repo, ["CLAUDE.md"], {"checks": CHECKS, "components": []})
    return [garden.LEDGER_TEXT[e["problem"]].format(**e) for e in out if e["problem"].startswith(kind)]


class SourceLineTest(unittest.TestCase):
    HASH = ledger.line_hash(RULE_LINE)

    def test_add_records_the_hash_of_the_cited_line(self):
        repo = make_repo({"CLAUDE.md": MD})
        kw = {"correction": "x y", "source": "prose", "rung": 2, "tool": None, "rule": None, "baseline_count": 0,
              "fixtures": None, "date": "2026-01-01"}
        got = json.loads(ledger.add_entry(repo, prose_removed=None, source_ref="CLAUDE.md:3", **kw).read_text())
        self.assertEqual(got["source_hash"], self.HASH)
        # the prose was removed from the file (the line there is another one now), or the ref is no line
        for removed, ref in (("CLAUDE.md", "CLAUDE.md:3"), (None, "CLAUDE.md:2"), (None, "41"), (None, "NOPE.md:1")):
            got = json.loads(ledger.add_entry(repo, prose_removed=removed, source_ref=ref, **kw).read_text())
            self.assertIsNone(got["source_hash"], ref)

    def test_the_audit_finds_a_moved_line_by_its_text(self):
        got = audit_of({**PY, "CLAUDE.md": MOVED, ".slop-dr/ledger/2026-01-01-x.json": entry(self.HASH)})
        self.assertEqual([f["evidence"] for f in prose(got)], ["CLAUDE.md:3"])  # the other rule, now on line 3
        mine = [e for e in got["enforced"] if "ledger 2026-01-01-x" in e["text"]]
        self.assertEqual([e["evidence"] for e in mine], ["CLAUDE.md:5"])
        self.assertIn("its source_ref CLAUDE.md:3 moved here", mine[0]["text"])

    def test_an_entry_without_a_hash_keeps_its_line(self):
        got = audit_of({**PY, "CLAUDE.md": MOVED, ".slop-dr/ledger/2026-01-01-x.json": entry()})
        self.assertEqual([f["evidence"] for f in prose(got)], ["CLAUDE.md:3", "CLAUDE.md:5"])
        self.assertEqual(ledger_problems(MOVED, entry()), [])

    def test_garden_reports_moved_and_gone(self):
        self.assertEqual(ledger_problems(MD, entry(self.HASH)), [])
        self.assertEqual(ledger_problems(MOVED, entry(self.HASH)),
                         ["source_ref CLAUDE.md:3 moved to line 5; set it to CLAUDE.md:5"])
        gone = ledger_problems(MD.replace("Never call", "Do not call"), entry(self.HASH))
        self.assertEqual(len(gone), 1)
        self.assertTrue(gone[0].startswith("source_ref CLAUDE.md:3: no line of CLAUDE.md holds the text it cited"))

    def test_garden_answers_the_moved_line_not_the_old_one(self):
        repo = make_repo({"CLAUDE.md": MOVED, ".slop-dr/ledger/2026-01-01-x.json": entry(self.HASH)})
        got = garden.instruction_files(repo, ["CLAUDE.md"], {"garden": {}})
        self.assertEqual([c["line"] for c in got["candidates"]], [3])


class LedgerToolTest(unittest.TestCase):
    def test_garden_names_the_fix_for_a_tool_with_no_check_entry(self):
        text = json.dumps({"id": "e", "tool": "import-linter", "rule": "domain-pure", "rung": 2})
        got = ledger_problems("", text, "no_check")
        self.assertEqual(len(got), 1)
        self.assertIn("add one to `checks` in .slop-dr/config.json", got[0])
        self.assertIn("`generic` wrapper", got[0])

    def test_tool_and_rule_are_documented_for_a_rule_no_check_entry_runs(self):
        for rel in ("docs/commands.md", "skills/encode/SKILL.md"):
            text = (ROOT / rel).read_text()
            self.assertIn("lint-imports", text[text.index("--tool"):], rel)
            self.assertIn("contract's `id` as `rule`", text, rel)


class VendorRuffExcludeTest(unittest.TestCase):
    def test_a_ruff_config_the_repos_own_check_reads_is_left_alone(self):
        checker = {"tool": "config-ignores", "format": "generic", "command": "python3 .slop-dr/checkers/c.py",
                   "cwd": ".", "paths": ["pyproject.toml", "**/ruff.toml"]}
        text = "[tool.ruff]\nline-length = 100\n"
        repo = make_repo({"pyproject.toml": text, **BAD_FIXTURE,
                          ".slop-dr/config.json": json.dumps(cfg_with(checks=[checker]))})
        said = vendor.exclude_fixtures(repo)
        self.assertTrue(said.startswith("note: "), said)
        self.assertIn("`config-ignores` check", said)
        self.assertEqual((repo / "pyproject.toml").read_text(), text)
        # a check entry that reads other files does not stop the edit
        checker["paths"] = ["src/**/*.py"]
        (repo / ".slop-dr/config.json").write_text(json.dumps(cfg_with(checks=[checker])))
        self.assertIn("added \".slop-dr\"", vendor.exclude_fixtures(repo))


if __name__ == "__main__":
    unittest.main()
