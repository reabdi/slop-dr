import json
import subprocess
import sys
import unittest
from pathlib import Path

from slopdr import audit, ledger
from tests.helpers import fixture, make_repo

SLOPDR = Path(__file__).resolve().parent.parent / "bin" / "slopdr"


def cli_add(repo, *extra):
    return subprocess.run([sys.executable, str(SLOPDR), "ledger", "add", "--repo", str(repo),
                           "--correction", "Use the shared client.", "--rung", "2", *extra],
                          capture_output=True, text=True)

ARGS = dict(correction="Do not use setTimeout in product code!", source="typed", rung=2,
            tool="eslint", rule="no-restricted-globals", baseline_count=4, fixtures=None,
            prose_removed="CLAUDE.md", date="2026-11-16")


class LedgerTest(unittest.TestCase):
    def test_add_entry_writes_file(self):
        repo = fixture("py_repo")
        p = ledger.add_entry(repo, **ARGS)
        self.assertEqual(p.name, "2026-11-16-do-not-use-settimeout-in-product.json")
        self.assertEqual(json.loads(p.read_text())["baseline_count"], 4)

    def test_duplicate_slug_gets_suffix(self):
        repo = fixture("py_repo")
        ledger.add_entry(repo, **ARGS)
        p = ledger.add_entry(repo, **ARGS)
        self.assertTrue(p.name.endswith("-2.json"))

    def test_bad_rung_or_source_raises(self):
        repo = fixture("py_repo")
        with self.assertRaises(ValueError):
            ledger.add_entry(repo, **{**ARGS, "rung": 6})
        with self.assertRaises(ValueError):
            ledger.add_entry(repo, **{**ARGS, "source": "chat"})

    def test_empty_slug_falls_back_to_correction(self):
        repo = fixture("py_repo")
        p = ledger.add_entry(repo, **{**ARGS, "correction": "!!!"})
        self.assertEqual(p.name, "2026-11-16-correction.json")

    def test_cli_bad_source_exits_2(self):
        self.assertEqual(cli_add(fixture("py_repo"), "--source", "chat").returncode, 2)

    def test_cli_bad_without_good_exits_2(self):
        self.assertEqual(cli_add(fixture("py_repo"), "--source", "typed", "--bad", "x").returncode, 2)

    def test_cli_valid_add_prints_existing_path(self):
        out = cli_add(fixture("py_repo"), "--source", "typed")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue(Path(out.stdout.strip()).is_file())

    def test_entry_records_component_and_subject(self):
        repo = fixture("py_repo")
        p = ledger.add_entry(repo, **ARGS, component="web", subject="asyncio.create_task")
        entry = json.loads(p.read_text())
        self.assertEqual((entry["component"], entry["subject"]), ("web", "asyncio.create_task"))
        self.assertEqual(p.name, "2026-11-16-do-not-use-settimeout-in-product.json")

    def test_cli_component_and_subject(self):
        out = cli_add(fixture("py_repo"), "--source", "typed", "--component", "svc", "--subject", "requests.get")
        self.assertEqual(out.returncode, 0, out.stderr)
        entry = json.loads(Path(out.stdout.strip()).read_text())
        self.assertEqual((entry["component"], entry["subject"]), ("svc", "requests.get"))

    def test_several_components_stored_sorted_unique(self):
        repo = fixture("py_repo")
        entry = json.loads(ledger.add_entry(repo, **ARGS, component=["web", "api", "web"]).read_text())
        self.assertEqual(entry["component"], ["api", "web"])
        entry = json.loads(ledger.add_entry(repo, **ARGS, component=["web"]).read_text())
        self.assertEqual(entry["component"], "web")

    def test_cli_component_repeatable(self):
        out = cli_add(fixture("py_repo"), "--source", "typed", "--component", "svc", "--component", "api")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(Path(out.stdout.strip()).read_text())["component"], ["api", "svc"])

    def test_cli_source_ref(self):
        out = cli_add(fixture("py_repo"), "--source", "prose", "--source-ref", "CLAUDE.md:57")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(Path(out.stdout.strip()).read_text())["source_ref"], "CLAUDE.md:57")

    def test_source_ref_is_null_when_absent(self):
        entry = json.loads(ledger.add_entry(fixture("py_repo"), **ARGS).read_text())
        self.assertIsNone(entry["source_ref"])

    def test_ledger_entry_counts_as_custom_rule_for_its_component(self):
        # only when the audit sees the rule on in a tool the ratchet runs in CI (first-user round: an entry alone,
        # "Be nice.", passed the check)
        cfg = {"version": 1, "components": [{"name": "alpha", "stack": "generic", "paths": ["alpha/**"]},
                                            {"name": "beta", "stack": "generic", "paths": ["beta/**"]}],
               "checks": [{"tool": "eslint", "format": "eslint", "command": "npx eslint . --format json", "cwd": "."}]}
        wf = "on: pull_request\njobs:\n  r:\n    runs-on: x\n    steps:\n      - run: python3 .slop-dr/bin/check.py check\n"
        files = {".slop-dr/config.json": json.dumps(cfg), "alpha/a.txt": "a\n", "beta/b.txt": "b\n",
                 ".github/workflows/r.yml": wf}
        on = {"eslint.config.js": 'export default [{rules: {"no-restricted-globals": ["error", "setTimeout"]}}];\n'}
        for extra, want in (({}, "fail"), (on, "pass")):
            repo = make_repo({**files, **extra})
            ledger.add_entry(repo, **{**ARGS, "rung": 3}, component="alpha", subject="setTimeout")
            ledger.add_entry(repo, **{**ARGS, "rung": 4}, component="beta", subject="setTimeout")
            got = {c["name"]: {k["id"]: k["result"] for k in c["checks"]} for c in audit.run_audit(repo)["components"]}
            self.assertEqual(got["alpha"]["l2.custom_rules_present"], want, extra)
            self.assertEqual(got["beta"]["l2.custom_rules_present"], "fail")

    def test_audit_counts_ledger(self):
        repo = fixture("py_repo")
        ledger.add_entry(repo, **ARGS)
        metrics = audit.run_audit(repo)["metrics"]
        self.assertEqual(metrics["ledger_entries"], 1)
        self.assertEqual(metrics["ledger_rung_1_3_share"], 1.0)

    def test_ledger_share_counts_rungs_1_to_3(self):
        repo = fixture("py_repo")
        for rung in (1, 3, 4, 5):
            ledger.add_entry(repo, **{**ARGS, "rung": rung})
        audit.run_audit(repo, full=True)
        self.assertEqual(json.loads((repo / ".slop-dr/audit.json").read_text())["metrics"]["ledger_rung_1_3_share"], 0.5)
        self.assertIn("- Ledger share at rung 1 to 3: 0.5", (repo / ".slop-dr/audit.md").read_text().splitlines())


if __name__ == "__main__":
    unittest.main()
