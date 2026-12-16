"""`slopdr audit --dry-run` writes nothing; audit.md opens with a short headline; verified commits count proven."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

from slopdr import audit, gitstats
from tests.helpers import commit_all, make_repo

ROOT = Path(__file__).resolve().parent.parent
FILES = {"pyproject.toml": "[project]\nname = 'x'\n", "src/app.py": "print(1)\n"}


def dry_run(repo: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(ROOT / "bin/slopdr"), "audit", "--dry-run", "--repo", str(repo)],
                          capture_output=True, text=True, check=False)


def git_status(repo: Path) -> str:
    return subprocess.run(["git", "status", "--porcelain", "--ignored"], cwd=repo, capture_output=True,
                          text=True, check=True).stdout


def snapshot(repo: Path) -> dict:
    return {str(p): (p.read_bytes(), p.stat().st_mtime_ns) for p in sorted((repo / ".slop-dr").rglob("*"))
            if p.is_file()}


def headline(md: str) -> list[str]:
    return md.split("\n## ", 1)[0].rstrip("\n").splitlines()


def adopting_text(md: str) -> str:
    """The Adopting writes line with its wrapped continuation lines joined."""
    return " ".join(headline(md)).split("Adopting writes: ", 1)[1]


class DryRunTest(unittest.TestCase):
    def test_no_config_writes_nothing(self):
        repo = make_repo(FILES)
        before = git_status(repo)
        out = dry_run(repo)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(git_status(repo), before)
        self.assertFalse((repo / ".slop-dr").exists())
        self.assertTrue(out.stdout.startswith("# Slop Doctor audit\n"))
        self.assertIn("## Top gaps", out.stdout)
        self.assertIn("[drafted, not yet reviewed]", out.stdout)
        adopting = adopting_text(out.stdout)
        for path in (".slop-dr/config.json", ".slop-dr/audit.json", ".slop-dr/audit.md", ".slop-dr/levels.json",
                     ".slop-dr/.gitignore"):
            self.assertIn(path, adopting)

    def test_same_report_as_a_real_run(self):
        repo = make_repo(FILES)
        dry = audit.run_audit(repo, write=False)
        self.assertFalse((repo / ".slop-dr").exists())
        real = audit.run_audit(repo)
        self.assertEqual(dry, real)

    def test_existing_config_is_untouched(self):
        repo = make_repo(FILES)
        audit.run_audit(repo)
        (repo / "src/b.py").write_text("print(2)\n")  # a change, so a real run would rewrite audit.prev.json
        before = snapshot(repo)
        out = dry_run(repo)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(snapshot(repo), before)
        self.assertNotIn("Adopting writes", out.stdout)  # nothing is adopted twice
        adopting = " ".join(headline(out.stdout)).split("Without --dry-run, the audit writes: ", 1)[1]
        self.assertNotIn("config.json", adopting)

    def test_real_run_has_no_adopting_line(self):
        repo = make_repo(FILES)
        audit.run_audit(repo)
        md = (repo / ".slop-dr/audit.md").read_text()
        self.assertFalse(any(line.startswith("Adopting writes") for line in md.splitlines()))


class ShortHeadlineTest(unittest.TestCase):
    def test_headline(self):
        repo = make_repo(FILES)
        result = audit.run_audit(repo)
        lines = headline((repo / ".slop-dr/audit.md").read_text())
        self.assertLessEqual(len(lines), 15)
        self.assertEqual(lines[0], "# Slop Doctor audit")
        comps = ", ".join(f"{c['name']} ({c['stack']}, {c['kind']})" for c in result["components"])
        n = len(result["components"])
        self.assertEqual(lines[1], f"{n} component{'s' * (n != 1)}: {comps} [drafted, not yet reviewed]")
        self.assertEqual(lines.pop(2), audit.NO_CI)  # the fixture has no CI at all
        self.assertEqual(lines[2], "Next steps:")
        # findings first, then the repo's own gaps (adoption steps wait for a committed config)
        # the strong kinds lead; prose rules and suppression hot spots come after the repo's own gaps
        weak = ("prose_rule", "suppressions")
        firsts = [f["headline"][:20] for f in result["findings"] if f["kind"] not in weak]
        # A rule gap with no concrete candidate is no step
        firsts += [f"{g['component']}: " for g in result["gaps"] if not g["adoption"] and not g.get("generic")]
        firsts += [f["headline"][:20] for f in result["findings"] if f["kind"] in weak]
        for i, first in enumerate(firsts[:3], 1):
            # what is wrong in this repo, not the generic remedy (which can name files inside the plugin)
            self.assertTrue(lines[2 + i].startswith(f"{i}. {first}"), lines[2 + i])
            self.assertNotIn("scaffold.md", lines[2 + i])
        self.assertTrue(all(len(line) < 120 for line in lines))

    def test_weak_findings_come_after_gaps(self):
        result = audit.run_audit(make_repo(FILES), write=False)
        self.assertTrue([g for g in result["gaps"] if not g["adoption"]])
        result["findings"] = [{"kind": "prose_rule", "component": None, "text": "PROSE-LEAD", "headline": "PROSE-LEAD", "evidence": "A.md:1"}]
        steps = [ln for ln in audit._headline(result, None) if ln[:2] in ("1.", "2.", "3.")]
        self.assertNotIn("PROSE-LEAD", steps[0])
        result["findings"] = [{"kind": "not_in_ci", "component": None, "text": "STRONG", "headline": "STRONG", "evidence": "ci.yml:1"}]
        # A repo-wide gate finding of group 1 is the pick
        steps = [ln for ln in audit._headline(result, None) if ln[:2] in ("1.", "2.", "3.") or ln.startswith("Worth")]
        self.assertIn("STRONG", steps[0])

    def test_reviewed_config_has_no_marker(self):
        repo = make_repo(FILES)
        audit.run_audit(repo)
        cfg = json.loads((repo / ".slop-dr/config.json").read_text())
        cfg["reviewed"] = True
        (repo / ".slop-dr/config.json").write_text(json.dumps(cfg))
        audit.run_audit(repo)
        self.assertNotIn("[drafted", (repo / ".slop-dr/audit.md").read_text())

    def test_long_lines_are_cut(self):
        result = audit.run_audit(make_repo(FILES), write=False)
        result["gaps"][0]["detail"] = "word " * 60
        result["components"] = result["components"] * 20
        lines = headline(audit._markdown(result, "", adopting=[".slop-dr/audit.json"] * 9))
        self.assertLessEqual(len(lines), 15)
        self.assertTrue(all(len(line) < 120 for line in lines), lines)
        # the long gap's step (a "no tests at all" finding for FILES may rank first)
        at = next(i for i, line in enumerate(lines) if line[:3] in ("1. ", "2. ", "3. ") and "word word" in line)
        self.assertIn("...", lines[at + 1])  # wrapped onto a second line, then cut
        self.assertIn("[drafted, not yet reviewed]", "\n".join(lines))


class SkillTest(unittest.TestCase):
    def test_audit_skill_offers_the_dry_run_first(self):
        text = (ROOT / "skills/audit/SKILL.md").read_text()
        step1 = text.split("## 1. Run the audit", 1)[1].split("## 2.", 1)[0]
        self.assertLess(step1.index("slopdr audit --dry-run --repo ."), step1.index("slopdr audit --repo ."))
        for needle in ("without writing anything", "unreviewed draft", "Adopting writes:", "Next steps:"):
            self.assertIn(needle, step1)


class ProvenStampsTest(unittest.TestCase):
    def test_proven_counts_only_proven_for_own_tree(self):
        repo = make_repo({"a.txt": "1"})

        def tree():
            return subprocess.run(["git", "write-tree"], cwd=repo, capture_output=True, text=True,
                                  check=True).stdout.strip()

        for i, result in enumerate(["proven", "failed", "proven"]):
            (repo / "a.txt").write_text(str(i + 2))
            subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
            stamp = tree() if i < 2 else "0" * 40  # the last one names another tree
            commit_all(repo, f"c{i}\n\nSlop-Dr-Verified: {result} tree={stamp}")
        stats = gitstats.stamp_stats(repo, 200)
        self.assertEqual(stats["proven"], 1)
        self.assertEqual(stats["stamped"], 3)
        md = audit._markdown(audit.run_audit(repo, write=False), "", full=True)
        self.assertIn("- Verified commits (last 200): 1 of 4 carry proven evidence for their own tree (3 stamped; "
                      "merge commits skipped)", md)


if __name__ == "__main__":
    unittest.main()
