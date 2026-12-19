"""Adoption-path fixes from a field report: prose rules (recall, precision, order, all shown, ledger-linked prose),
hunt snippets with backquotes, ast-grep from pip, Ruff excluding the bad fixtures, observed patterns that can be
enforced, and API contract checks for a server on the standard library. Every repo here is invented."""
import json
import tomllib
import unittest
from unittest import mock

from slopdr import audit, hunt, vendor
from tests.helpers import make_repo, needs_posix_shell, vocab
from tests.test_check import run as run_check
from tests.test_guardrail_changes import (
    check_head,
    guard_lines,
    guard_repo,
    supp,
    write_config,
)

PY = {"pyproject.toml": "[project]\nname = 'app'\nversion = '1'\n", "app/__init__.py": "",
      "app/domain/__init__.py": "", "app/api/__init__.py": "", "app/storage/__init__.py": "",
      "app/run.py": "import os\n", "tests/test_a.py": "import pytest\n"}
COMPS = [{"name": "root", "paths": ["**"], "stack": "python", "kind": "library"}]

RULES = [
    ("1. **No `print()` in `app/`.** Use the logger.", "No `print()` in `app/`."),
    ("2. **`domain/` imports nothing from `storage/` or `api/`.** Keep it pure.",
     "`domain/` imports nothing from `storage/` or `api/`."),
    ("3. **`api/` does not import `storage/`.** Go through the services.", "`api/` does not import `storage/`."),
    ("4. No `pytest.mark.skip`, no `xfail`.", "No `pytest.mark.skip`, no `xfail`."),
    ("5. Calling `os.system` is not allowed.", "Calling `os.system` is not allowed."),
    ("6. Handlers reach the database only through `app/storage/`.",
     "Handlers reach the database only through `app/storage/`."),
    ("7. No print calls in app/ either.", "No print calls in app/ either."),
]
# guidance, descriptions and slogans: never a rule, even where every word is in the repo's vocabulary
NOT_RULES = ["- The parser does not handle tabs yet.", "- Use `get_logger` for diagnostics.",
             "- There is no need to restart the server.", "- No problem if the cache is cold.",
             "- Results are written to `cache/`.", "- This only works on Linux.",
             "- The `api/` layer calls `app.storage` through the services."]


def audit_of(files: dict, git_vocab: bool = True, full: bool = False) -> dict:
    cfg = {"version": 1, "components": COMPS}
    files = {".slop-dr/config.json": json.dumps(cfg), **files}
    return audit.run_audit(make_repo(vocab(files) if git_vocab else files), write=False, full=full)


def prose(result: dict) -> list[dict]:
    return [f for f in result["findings"] if f["kind"] == "prose_rule"]


class ProseRuleFinderTest(unittest.TestCase):
    def test_plain_rule_sentences_are_found_and_guidance_is_not(self):
        text = "# Rules\n\n" + "\n\n".join(r for r, _ in RULES) + "\n\n## Notes\n\n" + "\n".join(NOT_RULES) + "\n"
        got = prose(audit_of({**PY, "CLAUDE.md": text}))
        quoted = [f["text"].split('"')[1] for f in got]
        self.assertEqual(quoted, [s for _, s in RULES])  # every rule, nothing else, in file order

    def test_a_banned_dotted_call_counts_by_its_module(self):
        # no vocabulary file: `pytest.mark.skip` is nowhere in the code, but the repo uses pytest
        got = prose(audit_of({**PY, "CLAUDE.md": "- No `pytest.mark.skip`, no `xfail`.\n"}, git_vocab=False))
        self.assertEqual([f["evidence"] for f in got], ["CLAUDE.md:1"])
        got = prose(audit_of({**PY, "CLAUDE.md": "- No `celery.task`, no `kombu.x`.\n"}, git_vocab=False))
        self.assertEqual(got, [])

    def test_every_rule_is_listed_in_the_same_order_on_every_run(self):
        lines = "".join(f"- Never call `app.f{i}()` directly.\n" for i in range(14))
        files = {**PY, "CLAUDE.md": lines, "app/x.py": "".join(f"def f{i}(): pass\n" for i in range(14))}
        first, again = audit_of(files), audit_of(files)
        self.assertEqual([f["evidence"] for f in prose(first)], [f"CLAUDE.md:{i}" for i in range(1, 15)])
        self.assertEqual([f["evidence"] for f in prose(again)], [f["evidence"] for f in prose(first)])
        # the default report shows ten and the count; --full shows all
        short = audit._markdown(first, "")
        self.assertIn("CLAUDE.md:10)", short)
        self.assertNotIn("CLAUDE.md:11)", short)
        self.assertIn("- 4 more prose rules a check could enforce, 14 in all: `slopdr audit --full` lists every one",
                      short)
        self.assertIn("CLAUDE.md:14)", audit._markdown(first, "", full=True))


def ledger(correction: str, source_ref: str, prose_removed=None) -> str:
    return json.dumps({"id": "2026-01-01-x", "correction": correction, "source": "prose", "rung": 2,
                       "tool": "ast-grep", "rule": "no-wall-time", "baseline_count": 0, "fixtures": None,
                       "prose_removed": prose_removed, "date": "2026-01-01", "component": "root", "subject": None,
                       "source_ref": source_ref, "trigger": None, "question": None})


class EncodedProseTest(unittest.TestCase):
    MD = "# Rules\n\n1. **Time comes from the clock.** Never call\n   `time.time()` directly; use `app.clock`.\n"

    def test_kept_prose_with_a_ledger_entry_is_enforced(self):
        entry = ledger("Never call time.time() directly; take the time from app.clock.", "CLAUDE.md:3")
        got = audit_of({**PY, "CLAUDE.md": self.MD, ".slop-dr/ledger/2026-01-01-x.json": entry})
        self.assertEqual(prose(got), [])
        self.assertIn({"text": "a prose rule encoded as a check (ast-grep `no-wall-time`, ledger 2026-01-01-x)",
                       "evidence": "CLAUDE.md:3", "imports": False}, got["enforced"])

    def test_no_entry_a_removed_prose_or_another_rule_leaves_the_finding(self):
        for entry in (None, ledger("Never call time.time() directly; use app.clock.", "CLAUDE.md:3", "CLAUDE.md"),
                      ledger("Prices are integer cents, never floats.", "CLAUDE.md:3")):
            files = {**PY, "CLAUDE.md": self.MD, **({".slop-dr/ledger/2026-01-01-x.json": entry} if entry else {})}
            self.assertEqual([f["evidence"] for f in prose(audit_of(files))], ["CLAUDE.md:3"], entry)


class HuntSnippetTest(unittest.TestCase):
    def _apply(self, evidence: str) -> list[dict]:
        repo = make_repo({"CLAUDE.md": "a\n2. **No `print()` in `src/`.** Use the logger.\n"})
        entry = {"class": "i", "component": None, "claim": "1 rule is prose only", "evidence": [evidence],
                 "count": 1, "remedy": "encode it", "effort": "S", "confidence": "certain"}
        (repo / ".slop-dr").mkdir()
        (repo / hunt.HUNT_FILE).write_text(json.dumps([entry]))
        return hunt.apply(repo, {"CLAUDE.md"}, {"components": [], "findings": []})[1]

    def test_a_snippet_with_backquotes_in_double_backquotes_is_accepted(self):
        self.assertEqual(self._apply("CLAUDE.md:2 ``No `print()` in `src/`.``")[0]["status"], "shown")
        # and a gone snippet is still stale
        self.assertEqual(self._apply("CLAUDE.md:2 ``No `input()` here``")[0]["status"], "stale")

    def test_an_escaped_backquote_is_invalid_and_says_how_to_quote(self):
        rec = self._apply("CLAUDE.md:2 `2. **No \\`print()\\` in \\`src/\\`.**`")[0]
        self.assertEqual(rec["status"], "invalid")
        self.assertIn("double backquotes", rec["why"])


SG_CFG = {"version": 1, "components": [{"name": "root", "paths": ["**"], "stack": "generic"}],
          "checks": [{"tool": "ast-grep", "format": "ast_grep", "command": "ast-grep scan --json", "cwd": "."}]}


class AstGrepFromPipTest(unittest.TestCase):

    def test_a_pinned_pip_package_needs_no_install_line_and_no_note(self):
        repo = make_repo({".slop-dr/config.json": json.dumps(SG_CFG),
                          "requirements-dev.txt": "ruff==0.17.5\nast-grep-cli==0.51.3\n"})
        steps = "".join(vendor._install_steps(repo, SG_CFG))
        self.assertIn("pip install -r requirements-dev.txt", steps)
        self.assertNotIn("npm", steps)
        self.assertEqual(steps.count("ast-grep"), 0, steps)
        (repo / vendor.WORKFLOW).parent.mkdir(parents=True)
        (repo / vendor.WORKFLOW).write_text("steps:\n      - run: pip install -r requirements-dev.txt\n")
        self.assertEqual(vendor._missing_installs(repo), [])

    def test_otherwise_it_is_drafted_from_pip(self):
        repo = make_repo({".slop-dr/config.json": json.dumps(SG_CFG)})
        with mock.patch.object(vendor, "_local_version", return_value="0.51.3"):
            self.assertIn("- run: pip install ast-grep-cli==0.51.3", "".join(vendor._install_steps(repo, SG_CFG)))
        with mock.patch.object(vendor, "_local_version", return_value=None):
            self.assertIn("pip install ast-grep-cli==<version>", "".join(vendor._install_steps(repo, SG_CFG)))


BAD_FIXTURE = {".slop-dr/rules/fixtures/no-x/bad.py": "import x\n"}


class RuffExcludesFixturesTest(unittest.TestCase):

    def test_vendor_adds_the_exclude_to_the_config_ruff_reads(self):
        for name, text, read in (
                ("pyproject.toml", "[project]\nname = 'a'\n\n[tool.ruff]\nline-length = 100\n",
                 lambda d: d["tool"]["ruff"]),
                ("pyproject.toml", "[tool.ruff.lint]\nselect = ['E']\n", lambda d: d["tool"]["ruff"]),
                ("ruff.toml", "line-length = 100\n\n[lint]\nselect = ['E']\n", lambda d: d)):
            repo = make_repo({name: text, **BAD_FIXTURE})
            said = vendor.exclude_fixtures(repo)
            self.assertIn(f'added ".slop-dr" to Ruff\'s extend-exclude in {name}', said)
            data = read(tomllib.loads((repo / name).read_text()))
            self.assertEqual(data["extend-exclude"], [".slop-dr"])
            self.assertEqual(data.get("line-length", 100), 100)
            self.assertIsNone(vendor.exclude_fixtures(repo))  # once

    def test_left_alone_when_set_elsewhere_or_nothing_to_exclude(self):
        text = "[tool.ruff]\nextend-exclude = ['build']\n"
        repo = make_repo({"pyproject.toml": text, **BAD_FIXTURE})
        self.assertTrue(vendor.exclude_fixtures(repo).startswith("note: "))
        self.assertEqual((repo / "pyproject.toml").read_text(), text)
        self.assertIsNone(vendor.exclude_fixtures(make_repo({"pyproject.toml": "[tool.ruff]\n"})))
        self.assertIsNone(vendor.exclude_fixtures(make_repo({"pyproject.toml": "[project]\nname = 'a'\n", **BAD_FIXTURE})))


SKIP_PATTERN = {"name": "test-skip-py", "regex": r"@pytest\.mark\.skip", "globs": ["*.py"], "observed": True}


@needs_posix_shell
class EnforcedPatternTest(unittest.TestCase):

    def test_an_observed_pattern_named_in_enforce_patterns_fails_the_check(self):
        repo = guard_repo(patterns=[SKIP_PATTERN], enforce_patterns=["test-skip-py"])
        (repo / "t.py").write_text("@pytest.mark.skip\ndef test_a(): pass\n")
        out = run_check(repo, "check", suppressions=supp(repo))
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("NEW VIOLATIONS suppressions test-skip-py: 1 now, baseline 0", out.stdout)

    def test_dropping_it_is_a_guardrail_change(self):
        repo = guard_repo(patterns=[SKIP_PATTERN], enforce_patterns=["test-skip-py"])
        write_config(repo, checks=json.loads((repo / ".slop-dr/config.json").read_text())["checks"])
        self.assertIn("GUARDRAIL CHANGED enforced pattern dropped: test-skip-py", guard_lines(check_head(repo)))

    def test_a_malformed_list_is_refused(self):
        repo = guard_repo(patterns=[SKIP_PATTERN], enforce_patterns="test-skip-py")
        self.assertEqual(run_check(repo, "check", suppressions=supp(repo)).returncode, 2)


class StdlibServerContractTest(unittest.TestCase):
    def _checks(self, files: dict) -> dict:
        cfg = {"version": 1, "components": [{"name": "svc", "paths": ["**"], "stack": "python", "kind": "api"}]}
        result = audit.run_audit(make_repo({".slop-dr/config.json": json.dumps(cfg), **files}), write=False)
        return {k["id"]: k for c in result["components"] for k in c["checks"] if "contract" in k["id"]}

    def test_a_server_on_http_server_has_no_contract_to_check(self):
        got = self._checks({"svc/server.py": "from http.server import BaseHTTPRequestHandler\n"})
        self.assertEqual({k: v["result"] for k, v in got.items()}, dict.fromkeys(
            ("l3.api_contract_present", "l3.api_contract_drift", "l3.api_contract_tests", "l3.api_contract_complete"),
            "na"))
        self.assertIn("standard library (`http.server`)", got["l3.api_contract_present"]["detail"])

    def test_a_framework_or_unread_code_still_fails(self):
        for files in ({"svc/server.py": "from http.server import x\n", "svc/app.py": "from fastapi import FastAPI\n"},
                      {"svc/app.py": "from flask import Flask\n"}, {"svc/main.go": "package main\n"}):
            self.assertEqual(self._checks(files)["l3.api_contract_present"]["result"], "fail", files)


if __name__ == "__main__":
    unittest.main()
