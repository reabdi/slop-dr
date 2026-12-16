"""The gap hunt. Entries the agent records in .slop-dr/hunt.json are parsed, validated like declarations
(file listed, line in range, backquoted snippet near it), ranked with the computed findings, merged with a computed
finding about the same file and fact, and rendered; a dry run says the hunt is not done. Invented repos only."""
import json
import unittest

from slopdr import audit, hunt
from tests.helpers import make_repo

CI = ("on: [pull_request]\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n"
      "      - uses: actions/checkout@v4\n      - run: ruff check .\n      - run: pytest tests || true\n")
FILES = {"pyproject.toml": "[project]\nname = \"app\"\nversion = \"1\"\n[tool.ruff]\nline-length = 100\n",
         "app/__init__.py": "x = 1\n", "tests/test_a.py": "def test_a():\n    assert True\n\n\ndef test_b():\n    assert True\n\n\ndef test_c():\n    assert True\n",
         ".github/workflows/ci.yml": CI}
CONFIG = {"version": 1, "components": [{"name": "app", "stack": "python", "kind": "library", "paths": ["**"]}]}


def entry(**over):
    e = {"class": "c", "component": "app", "claim": "3 tests cannot fail: `|| true` drops pytest's exit code",
         "evidence": [".github/workflows/ci.yml:8 `pytest tests || true`"], "count": 3,
         "remedy": "remove `|| true` from the pytest step", "effort": "S", "confidence": "certain"}
    return {**e, **over}


def audit_with(entries, files=FILES):
    repo = make_repo({".slop-dr/config.json": json.dumps(CONFIG), **files,
                      **({} if entries is None else {".slop-dr/hunt.json": json.dumps(entries)})})
    return repo, audit.run_audit(repo)


def report(repo):
    return (repo / ".slop-dr/audit.md").read_text()


class ParseRenderTest(unittest.TestCase):
    def test_a_valid_entry_is_a_finding_from_the_hunt_that_can_lead(self):
        repo, result = audit_with([entry()])
        self.assertEqual([r["status"] for r in result["hunt"]], ["shown"])
        md = report(repo)
        self.assertIn("Worth doing first (S, under 30 minutes): app: 3 tests cannot fail", md)
        self.assertIn("(from the hunt: certain, effort S) (.github/workflows/ci.yml:8)", md)
        self.assertNotIn("Hunt entries not shown", md)

    def test_a_leading_entry_with_long_evidence_does_not_crash(self):
        # three cited lines and a long claim: the evidence tail was wider than a headline line, the wrap width went
        # negative and the audit raised, leaving a stale report
        long = ("3 tests cannot fail because the pytest step drops its exit code and the suite also runs under a "
                "blanket retry in every job the workflow defines, so a broken change still shows green on the "
                "pull request and nobody is told")
        ev = [".github/workflows/ci.yml:8 `pytest tests || true`", ".github/workflows/ci.yml:7 `ruff check .`",
              ".github/workflows/ci.yml:1 `pull_request`", "pyproject.toml:5 `line-length = 100`"]
        repo, result = audit_with([entry(claim=long, evidence=ev)])
        self.assertIn(result["hunt"][0]["status"], ("shown", "merged"))
        head = report(repo).split("## ")[0]
        self.assertIn("Worth doing first", head)
        self.assertIn("pyproject.toml:5", head)
        self.assertFalse([line for line in head.splitlines() if len(line) > audit.HEADLINE_WIDTH])

    def test_malformed_entries_are_listed_not_shown(self):
        bad = [entry(**{"class": "z"}), entry(evidence=[".github/workflows/ci.yml:8 runs pytest"]),
               {"claim": "no keys"}, entry(component="nope"), entry(effort="XL")]
        repo, result = audit_with(bad)
        self.assertEqual([r["status"] for r in result["hunt"]], ["invalid"] * 5)
        self.assertFalse([f for f in result["findings"] if f["kind"] == "hunt"])
        md = report(repo)
        self.assertIn("## Hunt entries not shown", md)
        self.assertIn("class must be one of", md)
        self.assertIn("quote what the line says in backquotes", md)

    def test_a_file_that_is_not_a_list_is_one_record(self):
        repo = make_repo({".slop-dr/config.json": json.dumps(CONFIG), **FILES, ".slop-dr/hunt.json": "{oops"})
        result = audit.run_audit(repo)
        self.assertEqual(result["hunt"][0]["status"], "invalid")
        self.assertIn("is not JSON", report(repo))


class ValidateTest(unittest.TestCase):
    def test_a_snippet_no_longer_near_its_line_is_stale(self):
        repo, result = audit_with([entry(evidence=[".github/workflows/ci.yml:8 `pytest tests --lf || true`"])])
        self.assertEqual(result["hunt"][0]["status"], "stale")
        self.assertIn("is not within 3 lines", result["hunt"][0]["why"])
        self.assertNotIn("from the hunt:", report(repo).split("## Hunt entries not shown")[0])

    def test_a_missing_file_or_line_is_stale(self):
        _, result = audit_with([entry(evidence=["ci/gone.yml:3 `pytest`"]),
                                entry(evidence=[".github/workflows/ci.yml:80 `pytest`"])])
        self.assertEqual([r["why"] for r in result["hunt"]],
                         ["ci/gone.yml is not in the repository", ".github/workflows/ci.yml has no line 80"])

    def test_an_edit_to_the_cited_line_makes_it_stale(self):
        _, first = audit_with([entry()])
        _, later = audit_with([entry()], {**FILES, ".github/workflows/ci.yml": CI.replace(" || true", "")})
        self.assertEqual((first["hunt"][0]["status"], later["hunt"][0]["status"]), ("shown", "stale"))

    def test_more_than_ten_are_dropped(self):
        _, result = audit_with([entry(claim=f"claim {i}") for i in range(11)])
        self.assertEqual([r["status"] for r in result["hunt"]].count("dropped"), 1)

    def test_checks_do_not_change(self):
        _, without = audit_with(None)
        _, with_hunt = audit_with([entry(), entry(**{"class": "a"})])
        self.assertEqual([c["checks"] for c in without["components"]], [c["checks"] for c in with_hunt["components"]])
        self.assertEqual(without["hunt"], [])


def computed(kind, headline, evidence, comp="app"):
    return {"kind": kind, "component": comp, "components": [comp], "headline": headline, "text": headline,
            "evidence": evidence}


class RankMergeTest(unittest.TestCase):
    def apply(self, entries, found):
        repo = make_repo({**FILES, ".slop-dr/hunt.json": json.dumps(entries)})
        listed = set(FILES) | {".slop-dr/hunt.json"}
        return hunt.apply(repo, listed, {"components": [{"name": "app", "code_files": 50}], "findings": found})

    def test_classes_take_their_group(self):
        found = [computed("unpinned_linter", "app: 2 tools unpinned", "ci.yml"),
                 computed("prose_rule", "a prose rule", "AGENTS.md:3")]
        out, _ = self.apply([entry(**{"class": "i", "claim": "a rule nothing checks"}),
                             entry(**{"class": "h", "claim": "3 versions untested", "count": 3}),
                             entry(**{"class": "g", "claim": "40 files skip lint", "count": 40}),
                             entry()], found)
        self.assertEqual([f["headline"].split(" (from")[0] for f in out],
                         ["app: 3 tests cannot fail: `|| true` drops pytest's exit code",
                          "app: 40 files skip lint", "app: 3 versions untested", "app: 2 tools unpinned",
                          "app: a rule nothing checks", "a prose rule"])

    def test_same_file_and_fact_is_one_line(self):
        found = [computed("weakened_gate", "app: pytest cannot fail", ".github/workflows/ci.yml:7")]
        found[0]["group"] = 1
        out, records = self.apply([entry()], found)
        self.assertEqual(len(out), 1)
        self.assertIn("; also from the hunt: 3 tests cannot fail", out[0]["text"])
        self.assertEqual(records[0]["status"], "merged")

    def test_another_fact_in_the_same_file_stays_apart(self):
        found = [computed("unpinned_linter", "app: ruff unpinned", ".github/workflows/ci.yml:7")]
        out, _ = self.apply([entry()], found)
        self.assertEqual([f["kind"] for f in out], ["hunt", "unpinned_linter"])


class DryRunTest(unittest.TestCase):
    def test_the_dry_run_says_the_hunt_is_not_done(self):
        repo = make_repo(FILES)
        md = audit.dry_run(repo)
        self.assertIn(f"\n\n{hunt.NOT_DONE}\n\nNot shown: ", md)
        self.assertFalse((repo / ".slop-dr").exists())


if __name__ == "__main__":
    unittest.main()
