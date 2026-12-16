import unittest
from pathlib import Path
from types import SimpleNamespace

from slopdr import audit
from slopdr.adapters import Adapter, layer3_checks, load_component_adapters, runs_a_step


class ComponentAdaptersTest(unittest.TestCase):
    def test_load_component_adapters(self):
        got = load_component_adapters()
        self.assertIn("agent-pipeline", got)
        self.assertEqual(got["agent-pipeline"].kind, "component")
        self.assertEqual(len(got["agent-pipeline"].meta["map_headings"]), 4)

    def test_layer3_checks_shape(self):
        rows = [("l3.x_pass", 1, True, False, "x ok", "fix x"),
                ("l3.x_na", 2, False, True, "x n/a", "fix x"),
                ("l3.x_fail", 3, False, False, "x bad", "fix x")]
        got = {c.id: c for c in layer3_checks({"name": "pipeline"}, rows)}
        self.assertEqual({c.layer for c in got.values()}, {3})
        self.assertEqual({c.component for c in got.values()}, {"pipeline"})
        self.assertEqual([got[i].rung for i in ("l3.x_pass", "l3.x_na", "l3.x_fail")], [1, 2, 3])
        self.assertEqual((got["l3.x_pass"].result, got["l3.x_pass"].remedy), ("pass", ""))
        self.assertEqual((got["l3.x_na"].result, got["l3.x_na"].remedy), ("na", ""))
        self.assertEqual((got["l3.x_fail"].result, got["l3.x_fail"].remedy), ("fail", "fix x"))


def verify_in_ci(comp: dict, module) -> str:
    adapter = Adapter("api", "component", Path("."), {"map_headings": ["A"]}, module)
    checks, _ = audit._layer3_checks(Path("/nonexistent"), [], comp, f"python3 {audit.VERIFY} ci", adapter, ["*"],
                                     ["api"])
    return {c.id: c.result for c in checks}["l3.verify_in_ci"]


class RunnableHookTest(unittest.TestCase):
    def comp(self, commands=None, verify=None):
        return {"name": "svc", "kind": "api", "paths": ["**"], "commands": commands or {},
                "verify": {"snapshots": [], "coverage_exclude": [], **(verify or {})}}

    def test_runs_a_step(self):
        self.assertFalse(runs_a_step(self.comp()))
        self.assertFalse(runs_a_step(self.comp({"doctor": "x"})))
        for commands, verify in (({"verify": "x"}, None), ({"drift": "x"}, None), ({"migrate": "x"}, None),
                                 ({}, {"snapshots": [{"name": "a", "command": "x", "file": "a.txt"}]})):
            with self.subTest(commands=commands, verify=verify):
                self.assertTrue(runs_a_step(self.comp(commands, verify)))

    def test_an_adapter_runnable_hook_counts(self):
        module = SimpleNamespace(checks=lambda *a: [], runnable=runs_a_step)
        self.assertEqual(verify_in_ci(self.comp({"drift": "x"}), module), "pass")
        self.assertEqual(verify_in_ci(self.comp(), module), "fail")

    def test_without_a_hook_only_commands_verify_counts(self):
        module = SimpleNamespace(checks=lambda *a: [])
        self.assertEqual(verify_in_ci(self.comp({"drift": "x"}), module), "fail")
        self.assertEqual(verify_in_ci(self.comp({"verify": "x"}), module), "pass")


if __name__ == "__main__":
    unittest.main()
