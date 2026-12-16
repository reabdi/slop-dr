"""First-user fixes to what the report says: the headline, findings, gaps and component checks."""
import unittest
from typing import ClassVar

from slopdr import audit, findings, hunt


def check(cid: str, result: str = "pass", detail: str = "") -> dict:
    return {"id": cid, "result": result, "observed": False, "detail": detail, "remedy": "", "layer": int(cid[1]),
            "rung": 1}


GUARDED = [check("l2.linter_configured"), check("l2.linter_in_ci", detail="the linter runs in CI (ci.yml: ruff)"),
           check("l2.typechecker_configured"), check("l2.typechecker_in_ci", detail="runs (ci.yml: mypy)")]


def comp(name: str, *extra: dict, code: int = 20) -> dict:
    return {"name": name, "stack": "python", "kind": "unclassified", "code_files": code, "reachable": None,
            "checks": GUARDED + list(extra)}


def result(comps, gaps=(), found=(), **more) -> dict:
    return {"components": list(comps), "gaps": list(gaps), "findings": list(found), "config_reviewed": True,
            "config_committed": True, "ci_found": True, **more}


def gap(cid: str, component: str = "app", **more) -> dict:
    return {"id": cid, "component": component, "detail": "d", "remedy": "r", "adoption": False, **more}


FORMAT = {"kind": "not_in_ci", "component": None, "components": [], "group": 5,
          "headline": findings.FORMAT_HOOKS_HEAD, "text": "pre-commit hooks (end-of-file-fixer) run in no CI workflow",
          "evidence": ".pre-commit-config.yaml"}
REPORT = {"warnings": [], "review_process": [], "declared": [], "unsupported": [], "changes": None,
          "hunt": [], "lead": [], "aside": [],
          "metrics": {"suppressions": 0, "prose_instruction_lines": 0, "ledger_entries": 0,
                      "ledger_rung_1_3_share": None, "revert_rate": None, "revert_window": 100,
                      "verified_commits": {"proven": 0, "commits": 0, "stamped": 0},
                      "reverts_answered": {"reverts": 0, "answered": 0}}}


class WellGuardedTest(unittest.TestCase):
    def test_a_component_with_no_test_file_stops_the_sentence(self):
        res = result([comp("app", check("l3.verify_in_ci", detail="CI runs it (ci.yml: pytest)")),
                      comp("cli", check("l3.verify_in_ci", "na", audit.NO_TEST_FILES), code=1)])
        head = " ".join(audit._headline(res, None))
        self.assertNotIn(audit.WELL_GUARDED, head)
        self.assertIn("Lint and types gate every component in CI; tests gate all but cli, which has no test files.",
                      head)

    def test_every_component_tested_keeps_the_sentence(self):
        res = result([comp("app", check("l3.verify_in_ci", detail="CI runs it (ci.yml: pytest)"))])
        self.assertIn(audit.WELL_GUARDED, audit._headline(res, None))


class ClosingWordsTest(unittest.TestCase):
    def test_hidden_rule_gaps_are_named_not_denied(self):
        res = result([comp("app", check("l3.verify_in_ci"))], gaps=[gap("l1.banned_api_list", generic=True),
                                                                   gap("l1.boundaries_declared", generic=True)])
        md = audit._markdown({**res, **REPORT}, "")
        self.assertIn("Next steps: none; 2 rule checks fail with no concrete candidate (see --full).", md)
        self.assertNotIn("No gaps found", md)
        self.assertIn("No gaps listed; 2 rule checks fail", md)

    def test_after_a_lead_line_nothing_else(self):
        res = result([comp("app", check("l3.verify_in_ci"))],
                     found=[{**FORMAT, "kind": "weakened_gate", "headline": "app: 3 noqa comments silence nothing",
                             "group": 5}])
        head = audit._headline(res, None)
        self.assertTrue(any(line.startswith("Sharpest edge") for line in head), head)
        self.assertIn("Next steps: nothing else; every scored check passes.", head)


class FormattingHooksTest(unittest.TestCase):
    def test_never_lead_even_when_picked(self):
        res = result([comp("app", check("l3.verify_in_ci"))], found=[dict(FORMAT)],
                     lead=[{"item": findings.FORMAT_HOOKS_HEAD, "why": "w"}])
        head = audit._headline(res, None)
        self.assertFalse(any(line.startswith("Worth doing first") for line in head), head)
        self.assertIn(audit.WELL_GUARDED, head)

    def test_last_of_the_order(self):
        weak = {"kind": "prose_rule", "component": "app", "components": ["app"], "headline": "app: a rule",
                "text": "a rule", "evidence": "AGENTS.md:3"}
        out = findings.rank([dict(FORMAT), weak], {"app": 20})
        self.assertEqual(out[-1]["headline"], findings.FORMAT_HOOKS_HEAD)
        self.assertEqual(hunt.lead_picks({"lead": [{"item": findings.FORMAT_HOOKS_HEAD, "why": "w"}]},
                                         [("finding", dict(FORMAT))]), [])


class AlreadyEnforcedTest(unittest.TestCase):
    def test_plain_guards_on_every_component(self):
        ratchet = check("l2.ratchet_in_ci", detail="x (slop-dr.yml: .slop-dr/bin/check.py)")
        res = result([comp("app", check("l2.typechecker_strict"), ratchet),
                      comp("cli", check("l2.typechecker_strict", "fail"), ratchet)],
                     review_process=[{"id": "review.codeowners", "result": "pass",
                                      "detail": ".github/CODEOWNERS assigns an owner to every workflow"}])
        got = [(e["text"], e["evidence"]) for e in findings._plain_guards(res)]
        self.assertEqual(got, [("the linter runs in CI on every component", "ci.yml: ruff"),
                               ("the type checker runs in CI on every component", "ci.yml: mypy"),
                               ("Slop Doctor's ratchet runs in CI over every component",
                                "slop-dr.yml: .slop-dr/bin/check.py"),
                               ("CODEOWNERS names an owner for the workflows and the Slop Doctor config",
                                ".github/CODEOWNERS")])

    def test_a_declared_pass_credits_nothing(self):
        res = result([{"name": "app", "checks": [{**check("l2.linter_in_ci"), "declared": True}]}])
        self.assertEqual(findings._plain_guards(res), [])


class DryRunLabelTest(unittest.TestCase):
    def test_adopted_repo_is_not_adopting(self):
        res = result([comp("app", check("l3.verify_in_ci"))], config_drafted=False)
        head = " ".join(audit._headline(res, [".slop-dr/audit.json"]))
        self.assertNotIn("Adopting writes", head)
        self.assertIn("Without --dry-run, the audit writes: .slop-dr/audit.json", head)


class SetKindKeepsNeverRunTestsTest(unittest.TestCase):
    """Marking a component ui must not hide that CI never runs its tests: the finding follows CI, not the kind."""
    FILES: ClassVar[dict] = {"package.json": '{"scripts": {"test": "vitest"}}', "src/a.ts": "export const a = 1\n",
             "src/a.test.ts": "test('a', () => {})\n"}

    def found(self, kind: str, command: str) -> list[str]:
        from tests.test_0320_a4 import texts, wf
        from tests.test_runners_tools import run
        res = run({**self.FILES, **wf(command)}, [{"name": "web", "stack": "typescript", "paths": ["**"], "kind": kind}])
        return [t for t in texts(res) if "test file" in t]

    def test_same_finding_whatever_the_kind(self):
        for kind in ("unclassified", "ui"):
            self.assertEqual(self.found(kind, "npx tsc --noEmit"),
                             ["web: 1 test file (src/a.test.ts) and no CI workflow runs it"], kind)

    def test_ci_running_the_tests_gives_none(self):
        self.assertEqual(self.found("ui", "npm test"), [])


class LedgerRuleOnTest(unittest.TestCase):
    """A ledger entry credits l2.custom_rules_present only while its rule is on; garden says when it is not."""
    ENTRY: ClassVar[dict] = {"id": "e1", "tool": "ruff", "rule": "TID251", "rung": 2, "component": "app", "correction": "c"}

    def repo(self, select: str):
        import json

        from tests.helpers import make_repo
        cfg = {"version": 1, "components": [{"name": "app", "stack": "python", "paths": ["**"]}],
               "checks": [{"tool": "ruff", "format": "ruff", "command": "ruff check --output-format json .",
                           "cwd": "."}]}
        return make_repo({".slop-dr/config.json": json.dumps(cfg), "app.py": "x = 1\n",
                          "pyproject.toml": f"[tool.ruff.lint]\nselect = {select}\n",
                          ".slop-dr/ledger/e1.json": json.dumps(self.ENTRY)})

    def test_rule_on_and_off(self):
        from slopdr import config
        for select, on in (('["E", "TID251"]', True), ('["E", "TID"]', True), ('["E"]', False)):
            repo = self.repo(select)
            comp = config.load_config(repo)["components"][0]
            self.assertEqual(findings.ledger_rule_on(repo, ["app.py"], comp, self.ENTRY, {"ruff"}), on, select)
        self.assertFalse(findings.ledger_rule_on(repo, ["app.py"], comp, {**self.ENTRY, "tool": "suppressions"},
                                                 {"ruff", "suppressions"}))
        self.assertFalse(findings.ledger_rule_on(repo, ["app.py"], comp, {**self.ENTRY, "rule": None}, {"ruff"}))
        # credit: off only when a read tool shows the rule off, or for a suppressions count
        self.assertFalse(findings.ledger_credits(repo, ["app.py"], comp, self.ENTRY, {"ruff"}))
        self.assertFalse(findings.ledger_credits(repo, ["app.py"], comp, {**self.ENTRY, "tool": "suppressions"},
                                                 {"ruff", "suppressions"}))
        self.assertTrue(findings.ledger_credits(repo, ["app.py"], comp, {**self.ENTRY, "tool": "semgrep"},
                                                {"semgrep"}))

    def test_garden_names_a_rule_switched_off(self):
        from slopdr import check, config, garden
        repo = self.repo('["E"]')
        cfg = config.load_config(repo)
        got = garden.ledger_section(repo, check.list_files(repo), cfg)
        self.assertEqual(got, [{"entry": "e1", "problem": "rule_off", "tool": "ruff", "rule": "TID251"}])
        self.assertEqual(garden.ledger_section(self.repo('["TID251"]'), ["app.py"], cfg), [])


class SinceLastAuditTest(unittest.TestCase):
    def test_a_check_new_with_a_kind_is_no_regression(self):
        before = {"commit": "abc", "components": {"cli": {"cells": {}, "checks": {"l3.kind_set": "fail",
                                                                                  "l3.maps_wellformed": "na"}}}}
        after = [{"name": "cli", "progress": {n: [0, 1] for n in "123"}, "levels": {n: 0 for n in "123"},
                  "checks": [{"id": "l3.kind_set", "result": "pass"}, {"id": "l3.maps_wellformed", "result": "fail"},
                             {"id": "l3.cli_stable", "result": "fail"}]}]
        got = audit._changes(before, after)
        self.assertEqual(got["now_failing"], [])
        self.assertEqual(got["now_passing"], [{"component": "cli", "id": "l3.kind_set"}])
        self.assertEqual(got["now_applicable"], [{"component": "cli", "id": "l3.cli_stable", "result": "fail"},
                                                 {"component": "cli", "id": "l3.maps_wellformed", "result": "fail"}])


class ProseRulesTest(unittest.TestCase):
    PY: ClassVar[list] = [{"name": "app", "stack": "python", "paths": ["**"], "kind": "unclassified"}]

    def prose(self, files: dict) -> list[str]:
        from tests.test_runners_tools import run
        return [f["text"] for f in run(files, self.PY)["findings"] if f["kind"] == "prose_rule"]

    def test_a_pointed_contributing_file_is_read_and_its_calls_counted(self):
        files = {"CLAUDE.md": "# Notes\n\nRead CONTRIBUTING.md first; its rules apply to you too.\n",
                 "CONTRIBUTING.md": "## Rules\n\n- Never call `sqlite3.connect` directly.\n",
                 "app.py": "import sqlite3\nconn = sqlite3.connect('x')\n"}
        self.assertEqual(self.prose(files), [('a rule written as prose, which a check could enforce: "Never call '
                                              '`sqlite3.connect` directly."; 1 file calls `sqlite3.connect` now '
                                              '(app.py:2); /slop-dr:encode turns the rule into a check')])
        # without the pointer, CONTRIBUTING.md is not an instruction file
        self.assertEqual(self.prose({**files, "CLAUDE.md": "# Notes\n"}), [])

    def test_a_no_list_ban(self):
        rule = "- Keep the API on the standard library: no Flask, no requests.\n"
        self.assertEqual(findings.no_list(rule), ["Flask", "requests"])
        self.assertEqual(findings.no_list("There is no need, no doubt."), [])
        got = self.prose({"AGENTS.md": rule, "app.py": "import flask\n"})
        self.assertEqual(got, [('a rule written as prose, which a check could enforce: "Keep the API on the standard '
                                'library: no Flask, no requests."; the repo breaks it now: 1 file (app.py:1)')])
        # nothing in the code names either: no finding (a prose rule is shown only for what the code knows)
        self.assertEqual(self.prose({"AGENTS.md": rule, "app.py": "x = 1\n"}), [])

    def test_garden_cites_a_wrapped_bullet_at_its_first_line(self):
        from slopdr import garden
        from tests.helpers import make_repo
        text = ("## Rules\n\n- Import another package only through its name, and\n"
                "  never reach into its `src/` folder with a relative path; never\n  import a deep path.\n")
        repo = make_repo({"AGENTS.md": text})
        got = garden.instruction_files(repo, ["AGENTS.md"], {})["candidates"]
        self.assertEqual([(c["line"], c["text"][:40]) for c in got], [(3, "- Import another package only through it")])


class PlainSqlMigrationsTest(unittest.TestCase):
    """Hand-written .sql migrations with no migration tool: how CI applies them is unknown, and the drift remedy
    names no ORM."""

    def checks(self, extra=None, **commands):
        from tests.test_dm_adapter import component_of, dm_repo, run_checks, write
        repo = dm_repo()
        (repo / "store/migrations/0001_initial.py").unlink()
        write(repo, "store/migrations/0001_init.sql", "CREATE TABLE t (id INTEGER);\n")
        for rel, text in (extra or {}).items():
            write(repo, rel, text)
        return run_checks(repo, component_of(repo, commands))

    def test_unknown_with_a_true_reason(self):
        got = self.checks()
        self.assertEqual(got["l3.dm_migrations_apply"].result, "unknown")
        self.assertIn("hand-written SQL", got["l3.dm_migrations_apply"].detail)
        self.assertNotIn("makemigrations", got["l3.dm_drift"].remedy)
        self.assertIn("verify.snapshots", got["l3.dm_drift"].remedy)
        self.assertEqual(self.checks(migrate="python3 migrate.py")["l3.dm_migrations_apply"].result, "pass")

    def test_a_migration_tool_keeps_the_old_reading(self):
        got = self.checks({"prisma/schema.prisma": "datasource db {}\n"})
        self.assertEqual(got["l3.dm_migrations_apply"].result, "fail")
        self.assertIn("prisma migrate diff", got["l3.dm_drift"].remedy)


class MapsCoverSourceTest(unittest.TestCase):
    def test_docs_lockfiles_manifests_dotfiles_and_tests_are_no_source(self):
        from tests.helpers import fixture
        repo = fixture("ui_repo")  # a generic-stack component over web/**
        for rel in ("web/README.md", "web/.gitignore", "web/Cargo.lock", "web/Cargo.toml", "web/docs/x.html",
                    "web/settings.yml", "web/test/list.test.js"):
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (repo / rel).write_text("x\n")
        ids = {c["id"]: c for c in audit.run_audit(repo)["components"][0]["checks"]}
        self.assertEqual(ids["l3.maps_cover_paths"]["detail"],
                         "1 of 4 source files are matched by a map; not matched: "
                         "web/index.html, web/server/health.js, web/src/list/list.js")


class StaticGapsTest(unittest.TestCase):
    """A type-checker exclude of a whole package, and a test folder outside testpaths beside tests CI runs."""
    PY: ClassVar[list] = [{"name": "app", "stack": "python", "paths": ["**"], "kind": "unclassified"}]
    TEST = "def test_a():\n    assert True\n"

    def files(self, mypy_extra: str = "", testpaths: str = '["tests"]') -> dict:
        from tests.test_0320_a4 import wf
        return {"pyproject.toml": f'[tool.mypy]\nstrict = true\nfiles = ["src"]\n{mypy_extra}\n'
                                  f'[tool.pytest.ini_options]\ntestpaths = {testpaths}\n',
                "src/app/__init__.py": "", "src/app/main.py": "x: int = 1\n", "src/app/more.py": "y: int = 2\n",
                "src/app/reports/__init__.py": "", "src/app/reports/summary.py": "def s(): return 1\n",
                "tests/test_main.py": self.TEST, "tests_integration/test_cli.py": self.TEST,
                **wf("pip install mypy pytest", "mypy", "pytest")}

    def found(self, files: dict) -> list[tuple[str, str]]:
        from tests.test_runners_tools import run
        return [(f["headline"], f["evidence"]) for f in run(files, self.PY)["findings"]
                if f["kind"] in ("checker_reach", "tests_unreached")]

    def test_both_planted_gaps_are_found(self):
        got = self.found(self.files('exclude = ["src/app/reports/"]'))
        self.assertIn(("app: mypy config excludes src/app/reports/ (2 source files)", "pyproject.toml:4"), got)
        self.assertIn(("app: 1 of 2 test files run in CI", "pyproject.toml:6"), got)

    def test_none_when_nothing_is_left_out(self):
        self.assertEqual(self.found(self.files(testpaths='["tests", "tests_integration"]')), [])

    def test_a_ci_command_naming_the_folder_reaches_it(self):
        from tests.test_0320_a4 import wf
        files = {**self.files(), **wf("pip install mypy pytest", "mypy", "pytest", "pytest tests_integration")}
        self.assertEqual(self.found(files), [])


class SmallTextTest(unittest.TestCase):
    def test_one_unread_check_is(self):
        self.assertIn("1 check it could not read is under", audit.NOTHING_READ.format(n=1, s="", are="is"))

    def test_a_missing_codeowners_shows_outside_full(self):
        res = result([comp("app", check("l3.verify_in_ci"))], review_process=[
            {"id": "review.codeowners", "result": "fail", "observed": True, "detail": "no CODEOWNERS file",
             "remedy": "r"}])
        md = audit._markdown({**res, **REPORT, "review_process": res["review_process"]}, "")
        self.assertIn("CODEOWNERS (`review.codeowners`, observed): no CODEOWNERS file.", md)

    def test_a_redrafted_config_beside_an_adoption_warns(self):
        from tests.helpers import make_repo
        repo = make_repo({"app.py": "x = 1\n", ".slop-dr/ledger/e.json": "{}\n"})
        self.assertIn(audit.REDRAFTED, audit.run_audit(repo, write=False)["warnings"])
        self.assertNotIn(audit.REDRAFTED, audit.run_audit(make_repo({"app.py": "x = 1\n"}), write=False)["warnings"])

    def test_stale_hunt_note_allows_a_fixed_gap(self):
        lines = hunt.not_shown({"hunt": [{"entry": 1, "claim": "c", "status": "stale", "why": "w"}]})
        self.assertIn("which may mean the gap was fixed", lines[-1])


if __name__ == "__main__":
    unittest.main()
