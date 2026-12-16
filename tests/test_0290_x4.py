"""Findings and the headline (invented results and repos)."""
import json
import unittest

from slopdr import audit
from tests.helpers import make_repo
from tests.test_0220_p3 import RUN, _result
from tests.test_0270_v3 import ci


def _with_detail(result, details):
    for k in result["components"][0]["checks"]:
        k["detail"] = details.get(k["id"], "")
    return result


class SettleLineTest(unittest.TestCase):
    """The "First, settle" line names what is unread, and goes when only test steps
    are unknown."""

    def test_names_the_first_unread_command(self):
        result = _with_detail(_result({**RUN, "l2.typechecker_in_ci": "unknown", "l3.verify_in_ci": "unknown"}), {
            "l2.typechecker_in_ci": "CI runs make (test.yml: make vet), whose recipe the audit cannot read"})
        # The line leads Could not tell, not the headline
        self.assertTrue(audit._settle_line(result["components"]).endswith(
            "could not read, such as `make vet` in test.yml."))
        self.assertFalse(any("settle" in line.lower() for line in audit._headline(result, None)))

    def test_names_a_config_file(self):
        result = _with_detail(_result({**RUN, "l2.linter_in_ci": "unknown"}), {
            "l2.linter_in_ci": "eslint.config.mjs configures a linter that the generic stack cannot read"})
        self.assertTrue(audit._settle_line(result["components"]).endswith("could not read: `eslint.config.mjs`."))

    def test_only_test_steps_unknown_drops_the_line(self):
        result = _with_detail(_result({**RUN, "l3.verify_in_ci": "unknown"}), {
            "l3.verify_in_ci": "CI runs commands the audit cannot read, which could run the tests (main.yml: `npx ava`)"})
        lines = audit._headline(result, None)
        self.assertEqual(lines[2], audit.NO_FIRST)
        self.assertEqual(audit._settle_line(result["components"]), "")


TS = {"package.json": json.dumps({"name": "x", "scripts": {"test": "tsc --noEmit"}}),
      "tsconfig.json": json.dumps({"compilerOptions": {"strict": True}, "include": ["src"]}),
      "src/a.ts": "export const a = 1;\n", "test/a.test.ts": "import {a} from '../src/a';\n",
      ".github/workflows/ci.yml": ci("npx tsc --noEmit")}


def ts_tests(files):
    return [f["text"] for f in audit.run_audit(make_repo(files), write=False)["findings"]
            if f["kind"] == "partial_scope" and "test files" in f["text"]]


class TestsOutsideTscTest(unittest.TestCase):
    """Tests outside every CI tsc project are their own finding."""

    def test_tests_outside_the_tsc_project(self):
        self.assertEqual(ts_tests(TS), ["root: no CI tsc run type-checks its test files (test/a.test.ts)"])

    def test_no_finding_when_the_project_includes_tests(self):
        files = {**TS, "tsconfig.json": json.dumps({"compilerOptions": {"strict": True}, "include": ["src", "test"]})}
        self.assertEqual(ts_tests(files), [])

    def test_a_runner_not_read_makes_no_claim(self):
        self.assertEqual(ts_tests({**TS, ".github/workflows/ci.yml": ci("npx tsc --noEmit", "npx lerna run test")}), [])

    def test_tsc_build_references_make_no_claim(self):
        # `tsc --build` reaches each package's tsconfig.spec.json through references
        self.assertEqual(ts_tests({**TS, ".github/workflows/ci.yml": ci("npx tsc --build")}), [])

    def test_fixture_folders_are_no_tests(self):
        # test/lint-fixtures holds lint inputs
        files = {**TS, "tsconfig.json": json.dumps({"compilerOptions": {"strict": True}, "include": ["src", "test/*.ts"]}),
                 "test/lint-fixtures/bad.ts": "export const x = 1;\n", "test/e2e/page.test.ts": "export {};\n"}
        self.assertEqual(ts_tests(files), [])

    def test_nx_runs_each_package_script(self):
        pkg = json.dumps({"name": "p", "scripts": {"test:types": "tsc"}})
        files = {"package.json": json.dumps({"name": "x"}), "nx.json": "{}",
                 "pnpm-workspace.yaml": "packages:\n  - packages/*\n",
                 "packages/p/package.json": pkg, "packages/p/src/a.ts": "export const a = 1;\n",
                 "packages/p/tsconfig.json": json.dumps({"compilerOptions": {"strict": True}, "include": ["src"]}),
                 "packages/p/tests/a.test.ts": "import {a} from '../src/a';\n",
                 ".github/workflows/ci.yml": ci("npx nx affected --targets=test:types")}
        found = ts_tests(files)
        self.assertEqual(len(found), 1)
        self.assertIn("packages/p/tests/a.test.ts", found[0])
        # an Nx plugin may define the target elsewhere: no claim
        self.assertEqual(ts_tests({**files, "nx.json": json.dumps({"plugins": ["@nx/js"]})}), [])


GO = {"go.mod": "module example.com/x\n\ngo 1.22\n", "x.go": "package x\n\nfunc A() int { return 1 }\n",
      "x_test.go": "package x\n\nimport \"testing\"\n\nfunc TestA(t *testing.T) {}\n"}


def go_workflow(lint_with, extra=""):
    return ("on: [pull_request]\njobs:\n  t:\n    runs-on: x\n    steps:\n      - run: go test ./...\n"
            "      - name: lint\n        uses: golangci/golangci-lint-action@v6\n        with:\n" + lint_with + extra)


def findings_of(files, kind):
    return [f for f in audit.run_audit(make_repo(files), write=False)["findings"] if f["kind"] == kind]


class SecurityScansTest(unittest.TestCase):
    """The security scanners CI runs are named, never ranked."""

    def test_named_and_never_a_step(self):
        extra = "      - uses: securego/gosec@v2\n      - run: govulncheck ./...  # gosec too\n"
        result = audit.run_audit(make_repo({**GO, ".github/workflows/ci.yml": go_workflow(
            "          version: v1.60\n", extra)}), write=False)
        found = [f for f in result["findings"] if f["kind"] == "security_scans"]
        self.assertEqual([f["text"] for f in found],
                         ["CI runs security scanners the audit does not grade: gosec, govulncheck"])
        self.assertNotIn(found[0], [item for _, item in audit._ranked(result)])

    def test_none_without_a_scanner(self):
        self.assertEqual(findings_of({**GO, ".github/workflows/ci.yml": go_workflow("          version: v1.60\n")},
                                     "security_scans"), [])


class UnpinnedLinterTest(unittest.TestCase):
    """golangci-lint `version: latest` is a finding."""

    def test_version_latest(self):
        found = findings_of({**GO, ".github/workflows/ci.yml": go_workflow("          version: latest\n")},
                            "unpinned_linter")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["evidence"], ".github/workflows/ci.yml:10")

    def test_pinned_or_another_step(self):
        self.assertEqual(findings_of({**GO, ".github/workflows/ci.yml": go_workflow("          version: v1.60\n")},
                                     "unpinned_linter"), [])
        other = "      - uses: actions/setup-node@v4\n        with:\n          version: latest\n"
        self.assertEqual(findings_of({**GO, ".github/workflows/ci.yml": go_workflow("          version: v1.60\n",
                                                                                     other)}, "unpinned_linter"), [])


class StepCutTest(unittest.TestCase):
    """A next step is cut at a clause, never mid-sentence, and Top gaps does not repeat it."""

    def test_long_detail_cut_at_a_clause(self):
        detail = "no banned-API list found for this component (" + "an ast-grep rule counts " * 12 + ")"
        result = _result({**RUN})
        result["gaps"] = [{"component": "root", "id": "l1.banned_api_list", "layer": 1, "rung": 1, "priority": 9,
                           "remedy": "Write one with /slop-dr:encode.", "detail": detail, "adoption": False}]
        lines = audit._headline(result, None)
        self.assertIn("1. root: no banned-API list found for this component (fix: /slop-dr:encode)", lines)
        self.assertFalse(any(line.endswith("...") or "...(" in line for line in lines))

    def test_top_gaps_drop_a_detail_the_headline_shows(self):
        gap = {"component": "root", "id": "x", "remedy": "Do.", "detail": "short detail"}
        self.assertEqual(audit._top_gaps([gap], headline="1. root: short detail"), ["1. **root** `x`: Do."])
        self.assertEqual(audit._top_gaps([gap]), ["1. **root** `x`: Do. (short detail)"])


if __name__ == "__main__":
    unittest.main()


class TypeTestsRunByTheirRunnerTest(unittest.TestCase):
    """Type-test files checked by tsd in CI, and benchmarks, are no unchecked tests."""

    def test_tsd_type_tests_are_checked(self):
        pkg = json.dumps({"name": "x", "scripts": {"test:typings": "tsd test/typings"}})
        files = {**TS, "package.json": pkg, "test/typings/test-d/a.test-d.ts": "export {};\n",
                 ".github/workflows/ci.yml": ci("npx tsc --noEmit", "npm run test:typings")}
        self.assertTrue(all("a.test-d.ts" not in t for t in ts_tests(files)))
        self.assertTrue(any("a.test.ts" in t for t in ts_tests(files)))  # the plain unit test is still unchecked

    def test_type_tests_without_a_runner_still_count(self):
        files = {**TS, "test/typings/test-d/a.test-d.ts": "export {};\n"}
        self.assertTrue(any("a.test-d.ts" in t for t in ts_tests(files)))

    def test_benchmarks_are_no_tests(self):
        files = {**TS, "test/ts-benchmarks/b.bench.ts": "export {};\n"}
        self.assertTrue(all("b.bench.ts" not in t for t in ts_tests(files)))
