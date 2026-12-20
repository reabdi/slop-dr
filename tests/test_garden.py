"""slopdr garden: a report of what has decayed; it changes nothing it reports on."""
import contextlib
import io
import json
import subprocess
import unittest
from pathlib import Path

from slopdr import VERSION, vendor
from slopdr.__main__ import main
from tests.helpers import commit_all, make_repo

CONFIG = {"version": 1, "reviewed": True, "components": [
    {"name": "web", "stack": "generic", "paths": ["web/**"], "kind": "ui", "sensitive": False}],
    "checks": [{"tool": "ruff", "format": "ruff", "command": "ruff check --output-format json .", "cwd": "."}]}
MAP = """---
paths:
  - "web/src/cart/**"
  - "web/src/gone/**"
unreachable: []
---
# Cart

## Sub-features
- add-item: adds an item

## How to get to it
Open the page.

## Driving it
Click.

## Gotchas
None.
"""
SECTIONS = ["## Levels", "## Baselines", "## Maps", "## Ledger", "## Instruction files", "## Vendored scripts",
            "## Observed"]


def run(repo: Path, *extra: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = main(["garden", "--repo", str(repo), *extra])
    return code, out.getvalue()


def section(text: str, heading: str) -> str:
    start = text.index(heading + "\n")
    rest = text[start + len(heading) + 1:]
    nxt = [rest.index(h + "\n") for h in SECTIONS if h + "\n" in rest]
    return rest[:min(nxt)] if nxt else rest


def baseline(tool: str, rule: str, paths: dict) -> str:
    return json.dumps({"tool": tool, "rule": rule, "total": sum(paths.values()), "paths": paths})


def ledger_entry(**kw) -> str:
    entry = {"id": kw.pop("id"), "correction": "c", "source": "typed", "rung": 2, "tool": None, "rule": None,
             "trigger": None, "question": None}
    return json.dumps({**entry, **kw})


class GardenTest(unittest.TestCase):
    def test_empty_repo_reports_nothing_in_every_section_in_order(self):
        repo = make_repo({".slop-dr/config.json": json.dumps({**CONFIG, "checks": []}), "web/a.txt": "x\n"})
        vendor.vendor(repo)
        commit_all(repo, "vendor")
        code, text = run(repo)
        self.assertEqual(code, 0)
        positions = [text.index(h + "\n") for h in SECTIONS]
        self.assertEqual(positions, sorted(positions))
        for h in ["## Baselines", "## Maps", "## Ledger", "## Instruction files", "## Vendored scripts"]:
            self.assertEqual(section(text, h).strip(), "nothing to report", h)
        self.assertIn("no committed levels.json", section(text, "## Levels"))

    def test_levels_compared_with_the_committed_file(self):
        repo = make_repo({".slop-dr/config.json": json.dumps(CONFIG), "web/a.txt": "x\n"})
        from slopdr import audit
        result = audit.run_audit(repo)
        now = {c["name"]: {"levels": c["levels"], "progress": c["progress"]} for c in result["components"]}
        old = json.loads(json.dumps(now))
        old["web"]["levels"]["1"] = 3
        old["web"]["progress"]["1"] = [9, 9]
        old["api"] = old["web"]
        (repo / ".slop-dr/levels.json").write_text(json.dumps({"version": 1, "components": old}))
        commit_all(repo, "levels")
        code, text = run(repo)
        part = section(text, "## Levels")
        self.assertEqual(code, 0)
        self.assertIn(f"web layer 1: level 3, 9 of 9 -> level {now['web']['levels']['1']}, "
                      f"{now['web']['progress']['1'][0]} of {now['web']['progress']['1'][1]}", part)
        self.assertNotIn("web layer 2", part)
        self.assertIn("api layer 1: level 3, 9 of 9 -> absent", part)

    def test_baselines_largest_first_with_top_three_files(self):
        repo = make_repo({".slop-dr/config.json": json.dumps(CONFIG),
                          ".slop-dr/baseline/ruff--E501.json": baseline("ruff", "E501", {"a.py": 1, "b.py": 5}),
                          ".slop-dr/baseline/ruff--F401.json": baseline(
                              "ruff", "F401", {"a.py": 4, "b.py": 3, "c.py": 2, "d.py": 7})})
        part = section(run(repo)[1], "## Baselines")
        self.assertEqual(part.strip().splitlines(), [
            "- ruff F401: 16", "  - d.py: 7", "  - a.py: 4", "  - b.py: 3",
            "- ruff E501: 6", "  - b.py: 5", "  - a.py: 1"])

    def test_maps_unmatched_globs_and_drift(self):
        repo = make_repo({".slop-dr/config.json": json.dumps(CONFIG), "web/src/cart/a.ts": "1\n",
                          ".claude/skills/verify-web/references/cart.md": MAP})
        for i in (2, 3):
            (repo / "web/src/cart/a.ts").write_text(f"{i}\n")
            commit_all(repo, f"change {i}")
        (repo / "web/other.ts").write_text("x\n")
        commit_all(repo, "unrelated")
        part = section(run(repo)[1], "## Maps")
        self.assertIn(".claude/skills/verify-web/references/cart.md: web/src/gone/** matches no file", part)
        self.assertIn(".claude/skills/verify-web/references/cart.md: 2 commits to its files since the map changed",
                      part)
        self.assertNotIn("web/src/cart/** matches no file", part)

    def test_ledger_findings(self):
        repo = make_repo({
            ".slop-dr/config.json": json.dumps(CONFIG), "web/a.ts": "x\n",
            ".slop-dr/rules/kept.yml": "id: kept-rule\nlanguage: ts\n",
            ".slop-dr/ledger/1.json": ledger_entry(id="no-tool", tool="eslint", rule="x"),
            ".slop-dr/ledger/2.json": ledger_entry(id="ruff-ok", tool="ruff", rule="E1"),
            ".slop-dr/ledger/3.json": ledger_entry(id="supp", tool="suppressions", rule="noqa"),
            ".slop-dr/ledger/4.json": ledger_entry(id="sg-gone", tool="ast-grep", rule="gone-rule"),
            ".slop-dr/ledger/5.json": ledger_entry(id="sg-kept", tool="ast-grep", rule="kept-rule"),
            ".slop-dr/ledger/6.json": ledger_entry(id="trig", rung=5, trigger={"paths": ["nowhere/**", "web/**"]},
                                                   question="q?"),
        })
        cfg = json.loads((repo / ".slop-dr/config.json").read_text())
        cfg["checks"].append({"tool": "ast-grep", "format": "ast_grep", "command": "ast-grep scan --json", "cwd": "."})
        (repo / ".slop-dr/config.json").write_text(json.dumps(cfg))
        lines = section(run(repo)[1], "## Ledger").strip().splitlines()
        self.assertEqual(lines, [("- no-tool: tool eslint has no check entry in the config, so the ratchet never "
                                  "runs it; add one to `checks` in .slop-dr/config.json (a tool with no normalizer, "
                                  "such as import-linter, runs as a `generic` wrapper that reports the entry's rule)"),
                                 "- sg-gone: ast-grep rule gone-rule has no rule file",
                                 "- trig: trigger path nowhere/** matches no file"])

    def test_instruction_files_budget_and_candidates(self):
        long = "Always run the tests before you push, and never skip the linter. " * 3
        repo = make_repo({".slop-dr/config.json": json.dumps(CONFIG),
                          "CLAUDE.md": "# Notes\nThe app is a shop.\n" + long + "\n",
                          ".claude/rules/db.md": "Do not use raw SQL.\nDon't log tokens.\nAvoidable fluff.\n",
                          "REVIEW.md": "You must check migrations.\n"})
        cfg = json.loads((repo / ".slop-dr/config.json").read_text())
        cfg["garden"] = {"instruction_line_budget": 4}
        (repo / ".slop-dr/config.json").write_text(json.dumps(cfg))
        lines = section(run(repo)[1], "## Instruction files").strip().splitlines()
        self.assertEqual(lines[0], "- 7 lines in 3 files, budget 4: over by 3")
        self.assertIn("- .claude/rules/db.md:1: Do not use raw SQL.", lines)
        self.assertIn("- .claude/rules/db.md:2: Don't log tokens.", lines)
        self.assertIn("- REVIEW.md:1: You must check migrations.", lines)
        self.assertIn("- CLAUDE.md:3: " + long[:116].rsplit(" ", 1)[0] + " ...", lines)  # cut at a word
        self.assertFalse(any("Avoidable" in line or "shop" in line for line in lines))

    def test_instruction_candidates_skip_fenced_code_headings_and_encoded_review_bullets(self):
        repo = make_repo({".slop-dr/config.json": json.dumps(CONFIG),
                          "CLAUDE.md": "## Never edit generated files\nYou must pin versions.\n```sh\n"
                                       "# never run this in prod\n```\n~~~\nalways quoted\n~~~\nAvoid globals.\n",
                          "REVIEW.md": "- Never call the payments API from a view.\n- Must the cache be cleared?\n"
                                       "- Always check migrations.\n",
                          ".slop-dr/ledger/1.json": ledger_entry(
                              id="e1", correction="never call  the payments API from a view",
                              question="Must the cache be cleared?")})
        lines = section(run(repo)[1], "## Instruction files").strip().splitlines()
        self.assertEqual(lines[1:], ["- CLAUDE.md:2: You must pin versions.", "- CLAUDE.md:9: Avoid globals.",
                                     "- REVIEW.md:3: - Always check migrations."])

    def test_counts_are_singular_for_one(self):
        repo = make_repo({".slop-dr/config.json": json.dumps(CONFIG), "web/src/cart/a.ts": "1\n",
                          ".claude/skills/verify-web/references/cart.md": MAP, "CLAUDE.md": "Never guess.\n"})
        (repo / "web/src/cart/a.ts").write_text("2\n")
        commit_all(repo, "change")
        text = run(repo)[1]
        self.assertIn("cart.md: 1 commit to its files since the map changed", section(text, "## Maps"))
        self.assertIn("- 1 line in 1 file, budget 200", section(text, "## Instruction files"))

    def test_vendored_scripts_stale_and_missing(self):
        repo = make_repo({".slop-dr/config.json": json.dumps(CONFIG)})
        self.assertIn("not vendored", section(run(repo)[1], "## Vendored scripts"))
        (repo / ".slop-dr/bin").mkdir(parents=True)
        (repo / ".slop-dr/bin/VERSION").write_text("0.0.1+deadbeef\n")
        part = section(run(repo)[1], "## Vendored scripts")
        self.assertIn("- 0.0.1+deadbeef, plugin ", part)
        self.assertIn(f"{VERSION}+", part)
        self.assertIn("stale: re-run slopdr vendor", part)

    def test_observed_checks_and_patterns(self):
        repo = make_repo({".slop-dr/config.json": json.dumps(
            {**CONFIG, "components": [{"name": "py", "stack": "python", "paths": ["**"], "sensitive": False}]}),
            # split so this repo's own observed-pattern scan does not count the fixture text
            "test_a.py": "import pytest\n@pytest.mark." + "skip\ndef test_x(): pass  # secret source\n"})
        part = section(run(repo)[1], "## Observed")
        self.assertIn("- pattern test-skip-py: 1 found", part)
        self.assertIn("- pattern test-xfail-py: 0 found", part)
        self.assertRegex(part, r"- \S+: (pass|fail)")
        self.assertNotIn("secret source", part)
        self.assertNotIn("pytest.mark", part)

    def test_json_shape_and_exit_codes(self):
        repo = make_repo({".slop-dr/config.json": json.dumps(CONFIG)})
        code, text = run(repo, "--json")
        self.assertEqual(code, 0)
        data = json.loads(text)
        self.assertEqual(sorted(data), ["baselines", "instruction_files", "ledger", "levels", "maps", "observed",
                                        "vendored"])
        self.assertEqual(data["levels"], {"committed": False, "changes": []})
        self.assertEqual(data["vendored"]["found"], None)
        self.assertEqual(sorted(data["instruction_files"]), ["budget", "candidates", "files", "lines"])
        broken = make_repo({".slop-dr/config.json": "{not json"})
        self.assertEqual(run(broken)[0], 2)
        self.assertEqual(run(repo / "missing")[0], 2)

    def test_does_not_touch_tracked_files(self):
        repo = make_repo({".slop-dr/config.json": json.dumps(CONFIG), "CLAUDE.md": "Never guess.\n"})
        run(repo)
        status = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=repo,
                                capture_output=True, text=True, check=True).stdout
        self.assertEqual(status, "")


class GardenSkillTest(unittest.TestCase):
    def test_skill_runs_garden_and_routes_changes_through_skills(self):
        text = (Path(__file__).resolve().parent.parent / "skills/garden/SKILL.md").read_text()
        front = text.split("---")[1]
        self.assertIn("name: garden", front)
        self.assertIn("description:", front)
        for needle in ["## Running the tool", "../../bin/slopdr", "slopdr garden --repo .", "at most three",
                       "/slop-dr:encode", "/slop-dr:verify-init", "slopdr vendor --repo .", "check.py tighten",
                       "pull request", "agreed"]:
            self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
