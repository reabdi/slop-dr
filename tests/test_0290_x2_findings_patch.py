"""A golangci-lint config no CI runs is a
not_in_ci finding; one CI runs is not."""
import unittest

from tests.test_0290_x2 import GO_MOD, GOLANGCI, SHOP
from tests.test_runners_tools import run


def not_in_ci(steps):
    wf = "on: [pull_request]\njobs:\n  lint:\n    steps:\n" + steps
    files = {**GO_MOD, ".golangci.yml": GOLANGCI, ".github/workflows/ci.yml": wf}
    return [f for f in run(files, SHOP)["findings"] if f["kind"] == "not_in_ci" and "golangci" in f["text"]]


class DeadGolangciFindingTest(unittest.TestCase):
    def test_dead_config_is_a_finding(self):
        got = not_in_ci("      - uses: dominikh/staticcheck-action@v1\n")
        self.assertEqual([f["evidence"] for f in got], [".golangci.yml"], got)
        self.assertIn("golangci-lint", got[0]["text"])

    def test_config_ci_runs_is_not(self):
        self.assertEqual(not_in_ci("      - uses: golangci/golangci-lint-action@v8\n"), [])
        self.assertEqual(not_in_ci("      - run: golangci-lint run ./...\n"), [])
