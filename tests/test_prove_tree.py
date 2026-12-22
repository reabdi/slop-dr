"""prove evidence tied to the tree it exercised. Run from the repository root."""
import json
import unittest
from pathlib import Path

from slopdr import prove
from tests.helpers import _tempdir, commit_all
from tests.test_prove import DOCTOR_PASS, VERIFY_PASS, branch_repo, cli, evidence, git, record, write

PROVE_SKILL = Path("skills/prove/SKILL.md")


def ignored_branch_repo(changes: dict[str, str] | None = None) -> Path:
    """branch_repo with the evidence folder git-ignored, as `slopdr audit` leaves it."""
    repo = branch_repo(changes)
    write(repo, {".slop-dr/.gitignore": "evidence/\n"})
    commit_all(repo, "ignore evidence")
    return repo


class TreeHashTest(unittest.TestCase):
    def test_clean_tree_equals_head_tree(self):
        repo = ignored_branch_repo()
        self.assertEqual(prove.tree_hash(repo), git(repo, "rev-parse", "HEAD^{tree}").strip())

    def test_writes_nothing_under_dot_git(self):
        # a sandbox may mount .git read-only; the hash must not need to store the new blob there
        repo = ignored_branch_repo()
        write(repo, {"web/src/panel/new.js": "// not committed anywhere\n"})
        def stored():
            # git's own background maintenance, started by the setup commit, may hold this lock for a moment
            return sorted(str(f) for f in (repo / ".git").rglob("*") if f.is_file() and f.name != "maintenance.lock")
        before = stored()
        with_new = prove.tree_hash(repo)
        self.assertEqual(stored(), before)
        git(repo, "add", "-A")
        self.assertEqual(git(repo, "write-tree").strip(), with_new)

    def test_includes_uncommitted_and_untracked_but_not_ignored_or_evidence(self):
        repo = ignored_branch_repo()
        clean = prove.tree_hash(repo)
        write(repo, {".gitignore": "*.log\n"})
        commit_all(repo, "ignore logs")
        base = prove.tree_hash(repo)
        self.assertNotEqual(base, clean)
        write(repo, {"debug.log": "x\n"})
        self.assertEqual(prove.tree_hash(repo), base)
        write(repo, {"web/src/panel/panel.js": "// edited\n"})
        edited = prove.tree_hash(repo)
        self.assertNotEqual(edited, base)
        write(repo, {"web/src/panel/new.js": "// untracked\n"})
        self.assertNotEqual(prove.tree_hash(repo), edited)

    def test_evidence_excluded_even_when_not_ignored(self):
        repo = branch_repo()
        before = prove.tree_hash(repo)
        write(repo, {".slop-dr/evidence/feature-x/shot.png": "pixels\n"})
        self.assertEqual(prove.tree_hash(repo), before)

    def test_real_index_untouched(self):
        repo = ignored_branch_repo()
        write(repo, {"web/src/panel/new.js": "// untracked\n", "web/src/list/list.js": "// edited\n"})
        git(repo, "add", "web/src/list/list.js")
        index = (repo / ".git/index").read_bytes()
        status = git(repo, "status", "--porcelain")
        prove.tree_hash(repo)
        self.assertEqual((repo / ".git/index").read_bytes(), index)
        self.assertEqual(git(repo, "status", "--porcelain"), status)
        self.assertEqual(sorted(p.name for p in (repo / ".git").iterdir() if "index" in p.name), ["index"])

    def test_repo_without_commits(self):
        repo = _tempdir()
        git(repo, "init", "-q")
        empty = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
        self.assertEqual(prove.tree_hash(repo), empty)
        write(repo, {"a.txt": "a\n"})
        self.assertNotEqual(prove.tree_hash(repo), empty)


class PlanTreeTest(unittest.TestCase):
    def test_plan_records_tree_and_commit_of_it_matches(self):
        repo = ignored_branch_repo()
        write(repo, {"web/src/panel/panel.js": "// changed\n"})
        p = prove.plan(repo)
        self.assertEqual(p["tree"], prove.tree_hash(repo))
        self.assertEqual(json.loads((repo / p["evidence_dir"] / "plan.json").read_text())["tree"], p["tree"])
        commit_all(repo, "the exercised change")
        self.assertEqual(git(repo, "rev-parse", "HEAD^{tree}").strip(), p["tree"])


class SummaryTreeTest(unittest.TestCase):
    def proven_repo(self) -> Path:
        repo = ignored_branch_repo({"web/src/panel/panel.js": "// changed\n"})
        prove.plan(repo)
        evidence(repo, [record("reveal-message")], VERIFY_PASS)
        (repo / prove.evidence_dir(repo) / "verify-doctor.json").write_text(json.dumps(DOCTOR_PASS))
        return repo

    def test_summary_shows_tree_and_no_warning_when_fresh(self):
        repo = self.proven_repo()
        tree = json.loads((repo / prove.evidence_dir(repo) / "plan.json").read_text())["tree"]
        text = prove.summary(repo)
        self.assertIn("**Result: proven.**", text)
        self.assertIn(f"Exercised tree: {tree[:12]}\n", text)
        self.assertNotIn("stale", text)
        _, line = prove.summary_with_trailer(repo)
        self.assertEqual(line, f"trailer: Slop-Dr-Verified: proven tree={tree}")

    def test_summary_warns_when_code_changed_after_plan(self):
        repo = self.proven_repo()
        write(repo, {"web/src/panel/panel.js": "// changed again\n"})
        self.assertIn("Warning: the code changed after the plan was made; this evidence is stale.",
                      prove.summary(repo))
        # Stale evidence must not be offered as a stamp for any commit.
        _, line = prove.summary_with_trailer(repo)
        self.assertEqual(line, "trailer: none (the evidence is stale; run `slopdr prove plan` again)")

    def test_cli_summary_prints_trailer_last(self):
        repo = self.proven_repo()
        tree = json.loads((repo / prove.evidence_dir(repo) / "plan.json").read_text())["tree"]
        proc = cli("prove", "summary", "--repo", str(repo))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = proc.stdout.splitlines()
        self.assertTrue(lines[0].endswith("summary.md"))
        self.assertEqual(lines[-1], f"trailer: Slop-Dr-Verified: proven tree={tree}")

    def test_trailer_results_map_from_verdicts(self):
        repo = ignored_branch_repo({"README.md": "# readme\n"})
        tree = prove.plan(repo)["tree"]
        self.assertEqual(prove.summary_with_trailer(repo)[1],
                         f"trailer: Slop-Dr-Verified: nothing-to-verify tree={tree}")
        repo = ignored_branch_repo({"web/src/panel/panel.js": "// changed\n"})
        tree = prove.plan(repo)["tree"]
        self.assertEqual(prove.summary_with_trailer(repo)[1], f"trailer: Slop-Dr-Verified: not-proven tree={tree}")

    def test_plan_without_tree_still_summarises(self):
        repo = self.proven_repo()
        path = repo / prove.evidence_dir(repo) / "plan.json"
        p = json.loads(path.read_text())
        del p["tree"]
        path.write_text(json.dumps(p))
        text, line = prove.summary_with_trailer(repo)
        self.assertIn("Exercised tree: not recorded", text)
        self.assertFalse(line.startswith("trailer: Slop-Dr-Verified:"))


class TrailerTest(unittest.TestCase):
    def test_trailer(self):
        tree = "a" * 40
        for result in ["proven", "partly-proven", "not-proven", "nothing-to-verify"]:
            self.assertEqual(prove.trailer(result, tree), f"Slop-Dr-Verified: {result} tree={tree}")
        with self.assertRaises(ValueError):
            prove.trailer("not proven", tree)


class StatusTest(unittest.TestCase):
    def test_status_none_fresh_stale(self):
        repo = ignored_branch_repo({"web/src/panel/panel.js": "// changed\n"})
        self.assertEqual(prove.status(repo), (1, "none"))
        proc = cli("prove", "status", "--repo", str(repo))
        self.assertEqual((proc.returncode, proc.stdout), (1, "none\n"))

        tree = prove.plan(repo)["tree"]
        self.assertEqual(prove.status(repo), (0, f"fresh {tree[:12]}"))
        proc = cli("prove", "status", "--repo", str(repo))
        self.assertEqual((proc.returncode, proc.stdout), (0, f"fresh {tree[:12]}\n"))

        write(repo, {"web/src/panel/panel.js": "// changed again\n"})
        now = prove.tree_hash(repo)
        self.assertEqual(prove.status(repo), (1, f"stale {tree[:12]} -> {now[:12]}"))
        proc = cli("prove", "status", "--repo", str(repo))
        self.assertEqual((proc.returncode, proc.stdout), (1, f"stale {tree[:12]} -> {now[:12]}\n"))

    def test_status_none_when_plan_has_no_tree(self):
        repo = ignored_branch_repo({"web/src/panel/panel.js": "// changed\n"})
        path = repo / prove.plan(repo)["evidence_dir"] / "plan.json"
        p = json.loads(path.read_text())
        del p["tree"]
        path.write_text(json.dumps(p))
        self.assertEqual(prove.status(repo), (1, "none"))


class ProveSkillTrustTest(unittest.TestCase):
    def test_skill_wording(self):
        text = " ".join(PROVE_SKILL.read_text().split())
        for needle in ["slopdr prove status --repo .", "Slop-Dr-Verified:", "do not add it unasked",
                       "three fix rounds", "Never skip, sleep on, or retry a failing test",
                       "delete the test and say why in the pull request", "`stale`", "Exercised tree:"]:
            self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
