import unittest

from tests.test_runners_tools import checks_of, run

RUST = {"Cargo.toml": '[package]\nname = "app"\nversion = "0.1.0"\n', "src/lib.rs": "pub fn a() {}\n"}
COMP = [{"name": "app", "stack": "generic", "paths": ["**"]}]


def lint(uses):
    wf = ("on: [pull_request]\njobs:\n  clippy:\n    runs-on: ubuntu-latest\n    steps:\n"
          "      - uses: actions/checkout@v4\n"
          f"      - uses: {uses}\n        with:\n          args: --all --tests -- -D warnings\n")
    got = checks_of(run({**RUST, ".github/workflows/ci.yml": wf}, COMP), "app")
    return got["l2.linter_configured"]["result"], got["l2.linter_in_ci"]["result"]


class ClippyActionTest(unittest.TestCase):
    """`actions-rs/clippy-check` and the clippy-action actions run cargo clippy."""

    def test_clippy_check_action(self):
        self.assertEqual(lint("actions-rs/clippy-check@v1"), ("pass", "pass"))

    def test_clippy_action(self):
        self.assertEqual(lint("giraffate/clippy-action@v1"), ("pass", "pass"))

    def test_other_action_is_no_clippy(self):
        self.assertNotEqual(lint("actions-rs/cargo@v1")[1], "pass")


if __name__ == "__main__":
    unittest.main()
