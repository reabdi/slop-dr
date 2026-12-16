"""Ledger lists, the plugin's own files, unchanged cells, native_only, UI pass details."""
import json
import unittest

from slopdr import audit, maps
from slopdr.adapters import load_component_adapters
from slopdr.config import load_config
from tests.helpers import fixture, make_repo
from tests.test_audit_wave7 import checks_of, files_of


class LedgerComponentListTest(unittest.TestCase):
    def test_entry_naming_several_components_credits_each(self):
        # an entry credits only a rule the audit sees on, in a tool the ratchet runs in CI (first-user round)
        cfg = {"version": 1, "components": [{"name": n, "stack": "python", "paths": [f"{n}/**"]} for n in "abc"],
               "checks": [{"tool": "ruff", "format": "ruff", "command": "ruff check --output-format json .",
                           "cwd": "."}]}
        wf = "on: pull_request\njobs:\n  r:\n    runs-on: x\n    steps:\n      - run: python3 .slop-dr/bin/check.py check\n"
        repo = make_repo({".slop-dr/config.json": json.dumps(cfg), "a/x.py": "", "b/x.py": "", "c/x.py": "",
                          "ruff.toml": 'lint.select = ["E", "TID251"]\n', ".github/workflows/r.yml": wf,
                          ".slop-dr/ledger/one.json": json.dumps({"rung": 2, "component": ["a", "b"], "tool": "ruff",
                                                                 "rule": "TID251"})})
        result = audit.run_audit(repo)
        got = {n: checks_of(result, n)["l2.custom_rules_present"]["result"] for n in "abc"}
        self.assertEqual(got, {"a": "pass", "b": "pass", "c": "fail"})


class PluginFilesNotStrayTest(unittest.TestCase):
    def test_verify_skill_files_are_not_code_outside_a_stack(self):
        cfg = {"version": 1, "components": [{"name": "app", "stack": "python", "paths": ["src/**"]}]}
        repo = make_repo({".slop-dr/config.json": json.dumps(cfg), "src/a.py": "",
                          ".claude/skills/verify-app/control.mjs": "", ".slop-dr/bin/tool.sh": "",
                          "tools/run.sh": ""})
        self.assertEqual(audit.run_audit(repo)["unsupported"],
                         [{"component": None, "stack": None, "counts": {".sh": 1}}])

    def test_verify_skill_files_owned_by_a_component_are_skipped_too(self):
        cfg = {"version": 1, "components": [{"name": "app", "stack": "python", "paths": ["**"]}]}
        repo = make_repo({".slop-dr/config.json": json.dumps(cfg), "a.py": "",
                          ".claude/skills/verify-app/control.mjs": ""})
        self.assertEqual(audit.run_audit(repo)["unsupported"], [])


class UnchangedCellTest(unittest.TestCase):
    def test_cell_that_renders_the_same_is_not_a_change(self):
        previous = {"commit": None, "components": {"a": {
            "cells": {"1": (1, 1, 3), "2": (1, 1, 3), "3": (0, 0, 0)}, "checks": {}}}}
        current = [{"name": "a", "progress": {"1": [1, 1], "2": [1, 1], "3": [0, 0]},
                    "levels": {"1": 3, "2": 3, "3": None}, "checks": []}]
        self.assertIsNone(audit._changes(previous, current))


class NativeOnlyReasonTest(unittest.TestCase):
    def test_native_only_is_a_reason_code(self):
        self.assertIn("native_only", maps.REASONS)


class UiPassDetailsTest(unittest.TestCase):
    def test_passing_ui_checks_say_what_was_found(self):
        repo = fixture("ui_repo", git=False)
        component = dict(load_config(repo)["components"][0])
        component["verify"] = dict(component["verify"], e2e=True)
        got = {c.id: c for c in load_component_adapters()["ui"].module.checks(repo, files_of(repo), component, "")}
        skill = maps.skill_dir(component)
        self.assertTrue(all(c.result == "pass" and c.detail for c in got.values()), got)
        self.assertIn(f"{skill}/control.mjs", got["l3.ui_driver_present"].detail)
        self.assertIn(f"{skill}/SKILL.md", got["l3.ui_proof_bar"].detail)


if __name__ == "__main__":
    unittest.main()
