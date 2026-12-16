import json
import unittest
from pathlib import Path

from slopdr import ledger, prove
from tests.test_prove import (
    DOCTOR_PASS,
    VERIFY_PASS,
    branch_repo,
    cli,
    evidence,
    record,
    result_line,
    section,
    set_sensitive,
    write,
)

ARGS = {"correction": "Old transcripts must still load.", "source": "typed", "rung": 5, "tool": None, "rule": None,
            "baseline_count": 0, "fixtures": None, "prose_removed": None, "date": "2026-11-22"}
QUESTION = "Does a transcript saved before this change still load?"


def entry(repo: Path, paths: list[str], added: str | None = None, correction: str = ARGS["correction"]) -> str:
    trigger = {"paths": paths} if added is None else {"paths": paths, "added": added}
    return ledger.add_entry(repo, **{**ARGS, "correction": correction}, trigger=trigger, question=QUESTION).stem


def answers(repo: Path, data) -> None:
    d = repo / prove.evidence_dir(repo)
    d.mkdir(parents=True, exist_ok=True)
    (d / "answers.json").write_text(json.dumps(data))


def proven(repo: Path) -> Path:
    d = evidence(repo, exercised=[record("reveal-message")], verify=VERIFY_PASS)
    (d / "verify-doctor.json").write_text(json.dumps(DOCTOR_PASS))
    return repo


class EntryTest(unittest.TestCase):
    def setUp(self):
        self.repo = branch_repo()

    def test_trigger_and_question_are_stored(self):
        p = ledger.add_entry(self.repo, **ARGS, trigger={"paths": ["web/**"], "added": r"\bx\b"}, question=QUESTION)
        e = json.loads(p.read_text())
        self.assertEqual((e["trigger"], e["question"]), ({"paths": ["web/**"], "added": r"\bx\b"}, QUESTION))
        self.assertEqual(e["correction"], ARGS["correction"])

    def test_plain_entry_has_null_keys(self):
        e = json.loads(ledger.add_entry(self.repo, **ARGS).read_text())
        self.assertEqual((e["trigger"], e["question"]), (None, None))

    def test_invalid(self):
        bad = [{"trigger": {"paths": ["web/**"]}},
               {"question": QUESTION},
               {"trigger": {"paths": ["web/**"]}, "question": QUESTION, "rung": 4},
               {"trigger": {"paths": []}, "question": QUESTION},
               {"trigger": {"paths": [""]}, "question": QUESTION},
               {"trigger": {"paths": "web/**"}, "question": QUESTION},
               {"trigger": {"paths": ["web/**"], "added": "("}, "question": QUESTION},
               {"trigger": {"paths": ["web/**"], "added": 3}, "question": QUESTION},
               {"trigger": {"paths": ["web/**"]}, "question": " "}]
        for extra in bad:
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                ledger.add_entry(self.repo, **{**ARGS, **extra})


class CliTest(unittest.TestCase):
    def add(self, repo, *extra):
        return cli("ledger", "add", "--repo", str(repo), "--correction", "Old transcripts load.", "--source", "typed",
                   "--date", "2026-11-22", *extra)

    def test_flags(self):
        repo = branch_repo()
        out = self.add(repo, "--rung", "5", "--trigger-path", "web/**", "--trigger-path", "src/*.py",
                       "--trigger-added", "new_field", "--question", QUESTION)
        self.assertEqual(out.returncode, 0, out.stderr)
        e = json.loads(Path(out.stdout.strip()).read_text())
        self.assertEqual(e["trigger"], {"paths": ["web/**", "src/*.py"], "added": "new_field"})
        self.assertEqual(e["question"], QUESTION)

    def test_errors_exit_2(self):
        repo = branch_repo()
        for extra in (["--rung", "2", "--trigger-path", "web/**", "--question", QUESTION],
                      ["--rung", "5", "--trigger-path", "web/**"],
                      ["--rung", "5", "--question", QUESTION],
                      ["--rung", "5", "--trigger-added", "x", "--question", QUESTION],
                      ["--rung", "5", "--trigger-path", "web/**", "--trigger-added", "(", "--question", QUESTION]):
            with self.subTest(extra=extra):
                out = self.add(repo, *extra)
                self.assertEqual(out.returncode, 2)
                self.assertTrue(out.stderr.startswith("slopdr: "), out.stderr)


class PlanTest(unittest.TestCase):
    def test_no_triggered_entries(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n"})
        ledger.add_entry(repo, **{**ARGS, "rung": 2})
        p = prove.plan(repo)
        self.assertEqual(p["questions"], [])
        self.assertNotIn("ledger_errors", p)
        self.assertEqual(set(p), {"version", "base", "evidence_dir", "components", "unowned", "tooling", "tree",
                                  "questions"})

    def test_match_by_path(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n", "web/a.js": "1\n"})
        hit = entry(repo, ["web/src/**"])
        entry(repo, ["other/**"], correction="Another thing.")
        self.assertEqual(prove.plan(repo)["questions"],
                         [{"id": hit, "question": QUESTION, "files": ["web/src/panel/panel.js"], "files_total": 1}])

    def test_files_capped_at_ten(self):
        repo = branch_repo({f"web/f{i:02}.js": "1\n" for i in range(12)})
        entry(repo, ["web/*.js"])
        q = prove.plan(repo)["questions"][0]
        self.assertEqual((q["files"], q["files_total"]), ([f"web/f{i:02}.js" for i in range(10)], 12))

    def test_match_by_added_line(self):
        repo = branch_repo()
        write(repo, {"web/server/health.js": "new_field = 1\n", "web/src/panel/panel.js": "// rewritten\n"})
        hit = entry(repo, ["web/**"], added=r"\bnew_field\b")
        # `Reveals` is only on a removed line of panel.js: removed lines never match.
        entry(repo, ["web/**"], added="Reveals", correction="Removed lines do not count.")
        qs = prove.plan(repo)["questions"]
        self.assertEqual([(q["id"], q["files"]) for q in qs], [(hit, ["web/server/health.js"])])

    def test_added_in_committed_change(self):
        repo = branch_repo({"web/a.js": "new_field\n"})
        hit = entry(repo, ["web/**"], added="new_field")
        self.assertEqual([q["id"] for q in prove.plan(repo)["questions"]], [hit])

    def test_untracked_file_every_line(self):
        repo = branch_repo()
        write(repo, {"web/new.js": "a\nnew_field\n"})
        hit = entry(repo, ["web/**"], added="^new_field$")
        (repo / "web/bin.dat").write_bytes(b"\0new_field\xff\n")
        self.assertEqual([(q["id"], q["files"]) for q in prove.plan(repo)["questions"]], [(hit, ["web/new.js"])])

    def test_ledger_errors(self):
        repo = branch_repo({"web/a.js": "1\n"})
        hit = entry(repo, ["web/**"])
        folder = repo / ".slop-dr/ledger"
        (folder / "z-broken.json").write_text("{")
        (folder / "a-bad-trigger.json").write_text(json.dumps({"id": "a", "trigger": {"paths": 3}, "question": "q"}))
        p = prove.plan(repo)
        self.assertEqual([q["id"] for q in p["questions"]], [hit])
        self.assertEqual(p["ledger_errors"], ["a-bad-trigger.json", "z-broken.json"])


class SummaryTest(unittest.TestCase):
    def repo(self, sensitive=True):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n"})
        if not sensitive:
            set_sensitive(repo, False)
        self.id = entry(repo, ["web/**"])
        prove.plan(repo)
        return proven(repo)

    def test_unanswered_downgrades_result_and_trailer(self):
        repo = self.repo()
        text, line = prove.summary_with_trailer(repo)
        self.assertEqual(result_line(text), "**Result: not proven.** 1 triggered question(s) unanswered")
        self.assertEqual(section(text, "### Triggered questions").strip(), f"- {self.id}: unanswered\n  {QUESTION}")
        self.assertIn("Slop-Dr-Verified: not-proven ", line)

    def test_reason_appended_to_other_reasons(self):
        repo = self.repo()
        (repo / prove.evidence_dir(repo) / "verify.json").unlink()
        self.assertEqual(result_line(prove.summary(repo)), "**Result: not proven.** deterministic verification "
                                                           "not run for web; 1 triggered question(s) unanswered")

    def test_answered_sensitive_withholds_text(self):
        repo = self.repo()
        answers(repo, [{"id": self.id, "status": "answered", "answer": "yes, tested"},
                       {"id": "not-planned", "status": "answered", "answer": "x"}])
        text, line = prove.summary_with_trailer(repo)
        self.assertEqual(result_line(text), "**Result: proven.**")
        self.assertEqual(section(text, "### Triggered questions").strip(),
                         f"- {self.id}: answered\n  {QUESTION}\n  (answer withheld: sensitive component)")
        self.assertIn("Slop-Dr-Verified: proven ", line)

    def test_answered_non_sensitive_shows_text(self):
        repo = self.repo(sensitive=False)
        answers(repo, [{"id": self.id, "status": "not_applicable", "answer": "no  stored\nformat change"}])
        text = prove.summary(repo)
        self.assertEqual(result_line(text), "**Result: proven.**")
        self.assertEqual(section(text, "### Triggered questions").strip(),
                         f"- {self.id}: not_applicable\n  {QUESTION}\n  no stored format change")

    def test_unowned_file_withholds(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n", "README.md": "x\n"})
        set_sensitive(repo, False)
        qid = entry(repo, ["**"])
        prove.plan(repo)
        answers(repo, [{"id": qid, "status": "answered", "answer": "fine"}])
        self.assertIn("(answer withheld: sensitive component)", prove.summary(repo))

    def test_no_section_without_questions(self):
        repo = branch_repo({"web/src/panel/panel.js": "// changed\n"})
        prove.plan(repo)
        self.assertNotIn("### Triggered questions", prove.summary(proven(repo)))

    def test_answers_wrong_shape_cli(self):
        repo = self.repo()
        answers(repo, {"id": "x"})
        out = cli("prove", "summary", "--repo", str(repo))
        self.assertEqual((out.returncode, out.stderr), (2, "slopdr: answers.json: wrong shape\n"))

    def test_answers_wrong_shapes(self):
        repo = self.repo()
        for bad in ({"id": "x"}, [{"id": "x", "status": "maybe", "answer": "a"}],
                    [{"id": 1, "status": "answered", "answer": "a"}], [{"id": "x", "status": "answered"}], ["x"]):
            with self.subTest(bad=bad):
                answers(repo, bad)
                with self.assertRaisesRegex(ValueError, "^answers.json: wrong shape$"):
                    prove.summary(repo)


if __name__ == "__main__":
    unittest.main()
