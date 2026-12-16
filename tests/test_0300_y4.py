"""doc_drift, claims an agent instruction file makes about CI that CI contradicts (invented repos)."""
import unittest

from slopdr import audit
from tests.helpers import make_repo

GO = {"go.mod": "module example.com/x\n\ngo 1.22\n", "x.go": "package x\n\nfunc X() int { return 1 }\n",
      "x_test.go": "package x\n\nimport \"testing\"\n\nfunc TestX(t *testing.T) {}\n",
      ".golangci.yaml": "version: \"2\"\n"}
LINT = ("      - uses: golangci/golangci-lint-action@v9\n"
        "        with:\n          version: v2.5.0\n")


def ci(*runs, extra=""):
    return ("on: [pull_request]\njobs:\n  t:\n    runs-on: x\n    steps:\n"
            + "".join(f"      - run: {r}\n" for r in runs) + extra)


def drift(files):
    return [(f["evidence"], f["text"]) for f in audit.run_audit(make_repo(files), write=False)["findings"]
            if f["kind"] == "doc_drift"]


class VersionDriftTest(unittest.TestCase):
    def test_version_differs_from_the_ci_pin(self):
        got = drift({**GO, ".github/workflows/ci.yml": ci("go test ./...", extra=LINT),
                     "CLAUDE.md": "# Notes\n\n```bash\nmake lint  # installs golangci-lint v2.0.1 first\n```\n"})
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0][0], "CLAUDE.md:4")
        self.assertIn("names golangci-lint v2.0.1, but CI pins v2.5.0 (.github/workflows/ci.yml:9)", got[0][1])

    def test_makefile_pin_counts(self):
        got = drift({**GO, ".github/workflows/ci.yml": ci("go test ./...", "make lint"),
                     "Makefile": "lint:\n\tgo run github.com/golangci/golangci-lint/v2/cmd/golangci-lint@v2.5.0 run\n",
                     "AGENTS.md": "Lint with golangci-lint v2.1.0.\n"})
        self.assertEqual([e for e, _ in got], ["AGENTS.md:1"])
        self.assertIn("CI pins v2.5.0 (Makefile:2)", got[0][1])

    def test_same_version_or_a_major_prefix_is_no_drift(self):
        for said in ("v2.5.0", "2.5"):
            self.assertEqual(drift({**GO, ".github/workflows/ci.yml": ci("go test ./...", extra=LINT),
                                    "CLAUDE.md": f"We use golangci-lint {said}.\n"}), [])

    def test_a_minimum_version_or_no_pin_is_no_claim(self):
        self.assertEqual(drift({**GO, ".github/workflows/ci.yml": ci("go test ./...", extra=LINT),
                                "CLAUDE.md": "Needs golangci-lint 2.1.0 or later.\nSince golangci-lint 1.60.0 this "
                                             "works.\n"}), [])
        self.assertEqual(drift({**GO, ".github/workflows/ci.yml": ci("go test ./...", "golangci-lint run"),
                                "CLAUDE.md": "We use golangci-lint v2.0.1.\n"}), [])

    def test_the_action_ref_is_no_pin(self):
        # golangci-lint-action@v9 is the action's version, not golangci-lint's
        self.assertEqual(drift({**GO, ".github/workflows/ci.yml": ci(
            "go test ./...", extra="      - uses: golangci/golangci-lint-action@v9.1.0\n"),
                                "CLAUDE.md": "We use golangci-lint v2.0.1.\n"}), [])


class GateDriftTest(unittest.TestCase):
    def test_benchmarks_named_as_a_gate_ci_never_runs(self):
        got = drift({**GO, ".github/workflows/ci.yml": ci("go test ./...", "golangci-lint run"),
                     "Makefile": "bench:\n\tgo test -run=NONE -bench=. ./...\n",
                     "CLAUDE.md": "- Benchmarks in bench_test.go gate regressions; run `make bench` before a PR.\n"})
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0][0], "CLAUDE.md:1")
        self.assertIn("says CI runs or gates on benchmarks, but no CI step runs benchmarks "
                      "(read: .github/workflows/ci.yml)", got[0][1])

    def test_benchmarks_ci_runs_are_no_drift(self):
        self.assertEqual(drift({**GO, ".github/workflows/ci.yml": ci("go test ./...", "go test -bench=. ./..."),
                                "CLAUDE.md": "Benchmarks gate regressions in CI.\n"}), [])

    def test_a_named_tool_ci_never_runs(self):
        files = {**GO, ".github/workflows/ci.yml": ci("go test ./...", "golangci-lint run"),
                 "CLAUDE.md": "CI runs staticcheck on every PR.\n"}
        self.assertEqual([e for e, _ in drift(files)], ["CLAUDE.md:1"])
        files[".github/workflows/ci.yml"] = ci("go test ./...", "golangci-lint run", "staticcheck ./...")
        self.assertEqual(drift(files), [])

    def test_tests_ci_runs_are_no_drift(self):
        self.assertEqual(drift({**GO, ".github/workflows/ci.yml": ci("go test ./...", "golangci-lint run"),
                                "CLAUDE.md": "CI runs the tests and lint on every PR.\n"}), [])

    def test_local_hedged_or_negated_claims_are_none(self):
        self.assertEqual(drift({**GO, ".github/workflows/ci.yml": ci("go test ./...", "golangci-lint run"),
                                "CLAUDE.md": "Run benchmarks before you push.\n"
                                             "CI does not run benchmarks.\n"
                                             "If CI fails, run staticcheck locally.\n"
                                             "Benchmarks should gate releases.\n"}), [])

    def test_unreadable_ci_claims_no_absence(self):
        self.assertEqual(drift({**GO, ".github/workflows/ci.yml": ci("go test ./...", "golangci-lint run", extra=(
            "  r:\n    uses: example/ci/.github/workflows/go.yml@v1\n")),
                                "CLAUDE.md": "Benchmarks gate regressions.\n"}), [])


class PythonBanRemedyTest(unittest.TestCase):
    """The Python banned-API step names ruff TID251 first, kept by the headline's one-clause cut."""

    def test_headline_names_ruff_first(self):
        repo = make_repo({"pyproject.toml": "[project]\nname = \"x\"\n\n[tool.ruff.lint]\nselect = [\"E\"]\n",
                          "x/__init__.py": "A = 1\n", ".github/workflows/ci.yml": ci("ruff check .")})
        result = audit.run_audit(repo, write=False)
        gap = next(g for g in result["gaps"] if g["id"] == "l1.banned_api_list")
        self.assertTrue(gap["detail"].startswith(
            "no banned-API list found for this component: a ruff `banned-api` table (TID251) counts (an ast-grep"))
        # With no concrete candidate (no prose ban, one source file) the generic ask is no headline step
        self.assertTrue(gap["generic"])
        self.assertNotIn("banned-API", " ".join(audit._headline(result, None)))


RELEASE = ("on:\n  release:\n    types: [published]\njobs:\n  publish:\n    runs-on: x\n    steps:\n"
           "      - uses: actions/checkout@v4\n      - run: uv build\n{extra}"
           "      - uses: pypa/gh-action-pypi-publish@release/v1\n")
PY = {"pyproject.toml": "[project]\nname = \"x\"\n", "x/__init__.py": "A = 1\n", "tests/test_x.py": "def test(): pass\n",
      ".github/workflows/ci.yml": ci("pytest")}


def releases(files):
    return [(f["evidence"], f["text"]) for f in audit.run_audit(make_repo(files), write=False)["findings"]
            if f["kind"] == "untested_release"]


class UntestedReleaseTest(unittest.TestCase):
    """A release workflow that publishes without running the tests."""

    def test_publish_without_tests(self):
        got = releases({**PY, ".github/workflows/release.yml": RELEASE.format(extra="")})
        self.assertEqual(got, [(".github/workflows/release.yml:10", ("release.yml publishes the package "
                                "(pypa/gh-action-pypi-publish) without running the tests: no step in it runs a test, "
                                "and it calls or waits for no other workflow"))])

    def test_tests_in_the_release_are_no_finding(self):
        self.assertEqual(releases({**PY, ".github/workflows/release.yml": RELEASE.format(
            extra="      - run: uv run pytest\n")}), [])

    def test_a_called_workflow_or_workflow_run_is_no_finding(self):
        called = RELEASE.format(extra="").replace("jobs:\n", "jobs:\n  test:\n    uses: ./.github/workflows/ci.yml\n")
        self.assertEqual(releases({**PY, ".github/workflows/release.yml": called}), [])
        after = RELEASE.format(extra="").replace("  release:\n    types: [published]\n",
                                                 "  workflow_run:\n    workflows: [ci]\n")
        self.assertEqual(releases({**PY, ".github/workflows/release.yml": after}), [])
        called_by = RELEASE.format(extra="").replace("  release:\n    types: [published]\n", "  workflow_call:\n")
        self.assertEqual(releases({**PY, ".github/workflows/release.yml": called_by}), [])

    def test_a_dry_run_is_no_publish(self):
        dry = RELEASE.format(extra="").replace("      - uses: pypa/gh-action-pypi-publish@release/v1\n",
                                               "      - run: cargo publish --dry-run\n")
        self.assertEqual(releases({**PY, ".github/workflows/release.yml": dry}), [])

    def test_a_gating_workflow_is_no_release(self):
        self.assertEqual(releases({**PY, ".github/workflows/ci.yml": ci("uv build", "uv publish")}), [])


if __name__ == "__main__":
    unittest.main()
