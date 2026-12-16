"""Findings, headline and drafting. Invented repos only."""
import json
import unittest

from slopdr import audit, check
from tests.helpers import make_repo
from tests.test_runners_tools import checks_of, run

PY = [{"name": "api", "stack": "python", "paths": ["api/**"]}]
PYPROJECT = '[project]\nname = "api"\n\n[tool.ruff]\n\n[tool.mypy]\nstrict = true\n'
PY_CI = ("on: [pull_request]\njobs:\n  lint:\n    runs-on: ubuntu-latest\n    steps:\n"
         "      - run: ruff check api\n      - run: mypy api\n")


def kinds(result, kind):
    return [f for f in result["findings"] if f["kind"] == kind]


def headline(result):
    return audit._headline(result, None)


SOURCES = {f"api/m{i}.py": "x = 1\n" for i in range(10)}


class NoTestsTest(unittest.TestCase):
    """Code and not one test file is a finding, ranked above rule-gap advice."""

    def test_untested_component_is_a_finding_ahead_of_rule_gaps(self):
        r = run({"api/pyproject.toml": PYPROJECT, **SOURCES, ".github/workflows/ci.yml": PY_CI}, PY)
        got = kinds(r, "no_tests")
        self.assertEqual([f["component"] for f in got], ["api"], r["findings"])
        self.assertIn("no tests at all", got[0]["text"])
        # A finding of groups 1 to 4 at the top is the pick
        steps = [line for line in headline(r) if line.startswith(("Worth doing first", "1. "))]
        self.assertIn("no tests at all", steps[0])

    def test_small_component_or_docs_site_has_none(self):
        r = run({"api/pyproject.toml": PYPROJECT, "api/app.py": "x = 1\n", ".github/workflows/ci.yml": PY_CI}, PY)
        self.assertEqual(kinds(r, "no_tests"), [])
        docs = {f"docs/src/p{i}.js": "export const a = 1;\n" for i in range(12)}
        r = run({**docs, "docs/package.json": '{"name": "docs"}'},
                [{"name": "site", "stack": "typescript", "paths": ["docs/src/**"]}])
        self.assertEqual(kinds(r, "no_tests"), [])

    def test_a_test_file_anywhere_holds_it_for_python(self):
        # Python tests often live outside the package: a test file elsewhere in the repo is no "no tests at all"
        r = run({"api/pyproject.toml": PYPROJECT, "api/app.py": "x = 1\n", "tests/test_app.py": "def test(): pass\n",
                 ".github/workflows/ci.yml": PY_CI}, PY)
        self.assertEqual(kinds(r, "no_tests"), [])

    def test_component_with_tests_has_none(self):
        r = run({"api/pyproject.toml": PYPROJECT, "api/app.py": "x = 1\n", "api/test_app.py": "def test(): pass\n",
                 ".github/workflows/ci.yml": PY_CI}, PY)
        self.assertEqual(kinds(r, "no_tests"), [])


class SuiteNeverRunTest(unittest.TestCase):
    """A jest suite set in package.json, or mocha started by a script, that no CI step runs."""

    WF = ("on: [pull_request]\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n"
          "      - run: npx playwright test\n        working-directory: web\n")

    def suite(self, manifest):
        files = {"web/package.json": json.dumps(manifest), "web/src/a.js": "export const a = 1;\n",
                 "web/src/a.test.js": "test('a', () => {});\n", "web/e2e/a.spec.js": "test('b', () => {});\n",
                 "web/playwright.config.js": "export default {};\n", ".github/workflows/ci.yml": self.WF}
        r = run(files, [{"name": "web", "stack": "typescript", "paths": ["web/**"]}])
        return [f for f in kinds(r, "not_in_ci") if "no CI step runs it" in f["text"]]

    def test_jest_key_in_package_json(self):
        got = self.suite({"name": "web", "scripts": {"test": "jest", "e2e": "playwright test"}, "jest": {}})
        self.assertEqual(len(got), 1, got)
        self.assertIn("jest is configured (web/package.json)", got[0]["text"])

    def test_mocha_script(self):
        got = self.suite({"name": "web", "scripts": {"test": "mocha 'src/**/*.test.js'", "e2e": "playwright test"}})
        self.assertEqual(len(got), 1, got)
        self.assertIn("mocha", got[0]["text"])

    def test_script_ci_runs_is_none(self):
        self.WF = self.WF + "      - run: npm test\n        working-directory: web\n"
        self.assertEqual(self.suite({"name": "web", "scripts": {"test": "mocha", "e2e": "playwright test"}}), [])


class HeadlineTest(unittest.TestCase):
    """No "settle N checks" lead over a real finding or fail; "add a CI step" when no step can be widened;
    optional advice never leads."""

    def result(self, findings=(), gaps=(), unknown=True):
        checks = [{"id": "l2.linter_in_ci", "result": "unknown" if unknown else "pass", "observed": False,
                   "detail": "CI runs commands the audit cannot read (ci.yml: `make lint`)"}]
        return {"components": [{"name": "app", "stack": "go", "kind": "unclassified", "checks": checks}],
                "config_reviewed": True, "findings": list(findings), "gaps": list(gaps), "ci_found": True}

    def gap(self, cid, detail="d"):
        return {"component": "app", "id": cid, "remedy": "", "detail": detail, "adoption": False}

    def test_settle_leads_over_rule_advice_only(self):
        lines = headline(self.result(gaps=[self.gap("l1.banned_api_list")]))
        self.assertEqual(lines[2], audit.NOTHING_READ.format(n=1, s="", are="is"), lines)  # no "settle" lead

    def test_fail_leads_and_settle_follows(self):
        # The failing check leads Next steps with no line over it, and no settle line follows
        lines = headline(self.result(gaps=[self.gap("l2.linter_configured", "no linter")]))
        self.assertEqual(lines[2:4], ["Next steps:", "1. app: no linter"], lines)
        self.assertFalse(any("settle" in line.lower() for line in lines), lines)

    def test_strong_finding_leads(self):
        f = {"kind": "inert_linter", "component": None, "text": "T", "headline": "INERT", "evidence": "x:1"}
        lines = headline(self.result(findings=[f]))
        self.assertEqual(lines[2], "Worth doing first: INERT (x:1)")  # group 2, the pick

    def test_optional_gap_comes_last(self):
        opt = self.gap("l2.typechecker_configured", "type-checking it is optional and means `checkJs`")
        f = {"kind": "suppressions", "component": "app", "text": "T", "headline": "SUPPRESSIONS", "evidence": "x"}
        lines = headline(self.result(findings=[f], gaps=[opt], unknown=False))
        steps = [line for line in lines if line[:3] in ("1. ", "2. ", "3. ")]
        self.assertIn("SUPPRESSIONS", steps[0])
        self.assertIn("optional", steps[-1])

    def test_build_only_type_check_is_a_new_step(self):
        f = {"kind": "partial_scope", "text": "no CI tsc run type-checks its test files (a.test.ts); "
             + "CI's only type check is `next build`, which leaves test files out: a tsc step of its own checks them"}
        self.assertEqual(audit._cost(f), audit.NEW_STEP_COST)
        self.assertEqual(audit._cost({"kind": "partial_scope", "text": "no CI tsc run type-checks its test files"}),
                         audit.COST["partial_scope"])

    def test_next_build_finding_says_add_a_step(self):
        files = {"package.json": json.dumps({"name": "a", "scripts": {"build": "next build", "test": "vitest run"}}),
                 "tsconfig.json": '{"compilerOptions": {"strict": true}, "include": ["**/*.ts"]}',
                 "app/page.ts": "export const a = 1;\n", "app/page.test.ts": "test('a', () => {});\n",
                 ".github/workflows/ci.yml": "on: [pull_request]\njobs:\n  b:\n    runs-on: ubuntu-latest\n"
                                             "    steps:\n      - run: npm run build\n      - run: npm test\n"}
        r = run(files, [{"name": "root", "stack": "typescript", "paths": ["**"]}])
        got = [f for f in kinds(r, "partial_scope") if "test files" in f["text"]]
        self.assertEqual(len(got), 1, r["findings"])
        self.assertIn("`next build`", got[0]["text"])
        self.assertEqual(audit._cost(got[0]), audit.NEW_STEP_COST)


class TopGapsTextTest(unittest.TestCase):
    """Quoted spans pair left to right (no mid-word cut); Go and Rust are told their own tools."""

    def test_short_spans_are_kept_whole(self):
        text = ("forbidigo `forbid` or depguard `deny` in the config counts (a rule counts only when its file has "
                "the top-level block `metadata:` with `slop-dr: banned-api` in it, read as one)")
        self.assertEqual(audit._plain(text), text)

    def test_long_span_is_cut(self):
        self.assertIn(" ...`", audit._plain("run `" + "a" * 150 + "` here"))

    def test_go_detail_drops_ast_grep_and_rust_names_clippy(self):
        files = {"go.mod": "module example.test/x\n\ngo 1.23\n", "main.go": "package main\n",
                 "main_test.go": "package main\n", "core/Cargo.toml": '[package]\nname = "core"\n',
                 "core/src/lib.rs": "#[test]\nfn t() {}\n",
                 ".github/workflows/ci.yml": "on: [pull_request]\njobs:\n  t:\n    runs-on: ubuntu-latest\n"
                                             "    steps:\n      - run: go test ./...\n"}
        r = run(files, [{"name": "root", "stack": "go", "paths": ["*.go"]},
                        {"name": "core", "stack": "generic", "paths": ["core/**"]}])
        gaps = {(g["component"], g["id"]): g for g in r["gaps"]}
        go = gaps[("root", "l1.banned_api_list")]
        self.assertNotIn("ast-grep", go["detail"])
        self.assertIn("depguard", go["remedy"])
        rust = gaps[("core", "l1.banned_api_list")]
        self.assertNotIn("ast-grep", rust["detail"])
        self.assertIn("disallowed-methods", rust["remedy"])

    def test_declared_rule_fail_says_encode(self):
        self.assertIn("/slop-dr:encode", audit.DECLARED_RULE_FAIL)
        self.assertNotIn("Make CI run", audit.DECLARED_RULE_FAIL)


GO = [{"name": "app", "stack": "go", "paths": ["**"]}]
GO_FILES = {"go.mod": "module example.test/app\n\ngo 1.23\n", "main.go": "package main\n",
            "main_test.go": "package main\n",
            ".github/workflows/ci.yml": "on: [pull_request]\njobs:\n  t:\n    runs-on: ubuntu-latest\n    steps:\n"
                                        "      - run: go test ./...\n      - run: golangci-lint run\n"}


class InertLinterTest(unittest.TestCase):
    """An enabled linter that can report nothing is a finding."""

    def inert(self, golangci):
        return kinds(run({**GO_FILES, ".golangci.yml": golangci}, GO), "inert_linter")

    def test_gomodguard_without_blocked_modules(self):
        got = self.inert('version: "2"\nlinters:\n  enable:\n    - gomodguard\n')
        self.assertEqual(len(got), 1, got)
        self.assertIn("gomodguard", got[0]["text"])
        self.assertEqual(got[0]["evidence"], ".golangci.yml:4")

    def test_gomodguard_with_a_list_is_none(self):
        self.assertEqual(self.inert('version: "2"\nlinters:\n  enable:\n    - gomodguard\n  settings:\n'
                                    '    gomodguard:\n      blocked:\n        modules:\n'
                                    '          - github.com/pkg/errors: {}\n'), [])

    def test_paralleltest_with_tests_excluded(self):
        got = self.inert("version: \"2\"\nlinters:\n  enable:\n    - paralleltest\n  exclusions:\n    paths:\n"
                         "      - '_test\\.go$'\n")
        self.assertEqual([f["text"].split(" in ")[0] for f in got], ["golangci-lint enables paralleltest"], got)
        self.assertEqual(self.inert('version: "2"\nlinters:\n  enable:\n    - paralleltest\n'), [])
        self.assertEqual(len(self.inert('version: "2"\nrun:\n  tests: false\nlinters:\n  enable:\n    - tparallel\n')),
                         1)


class NoPullRequestsTest(unittest.TestCase):
    """A repo that takes no pull requests gets no PR-template or review advice."""

    def test_disabled_prs(self):
        files = {**GO_FILES, "CONTRIBUTING.md": "# Contributing\n\n## Pull Requests\n\nPull requests are currently "
                                                 "disabled in this repository.\n",
                 ".github/pull_request_template.md": "## Summary\n"}
        r = run(files, GO)
        # The template says the team opens pull requests: the checks stay computed, no template advice
        self.assertIn("fail", {c["result"] for c in r["review_process"]}, r["review_process"])
        self.assertEqual(kinds(r, "no_test_prompt"), [])
        del files[".github/pull_request_template.md"]
        files[".github/workflows/ci.yml"] = GO_FILES[".github/workflows/ci.yml"].replace("[pull_request]", "[push]")
        r = run(files, GO)
        self.assertEqual({c["result"] for c in r["review_process"]}, {"na"}, r["review_process"])
        self.assertIn("CONTRIBUTING.md:5", r["review_process"][0]["detail"])

    def test_prs_welcome(self):
        r = run({**GO_FILES, "CONTRIBUTING.md": "Pull requests are welcome.\n"}, GO)
        self.assertIn("fail", {c["result"] for c in r["review_process"]})


class GoBoundaryWordingTest(unittest.TestCase):
    """The Go boundary finding says why the check is not applicable, so the two agree."""

    def test_finding_names_the_na(self):
        files = dict(GO_FILES)
        for i in range(12):
            files[f"pkg/p{i}/p.go"] = f"package p{i}\n"
        r = run(files, GO)
        self.assertEqual(checks_of(r, "app")["l1.boundaries_declared"]["result"], "na")
        got = kinds(r, "no_boundaries")
        self.assertTrue(got, r["findings"])
        self.assertIn("stays not applicable", got[0]["text"])


def draft(files):
    repo = make_repo(files)
    return audit.draft(repo, check.list_files(repo), audit.load_adapters())


def ts_pkg(d, n=3, **extra):
    return {f"{d}/package.json": json.dumps({"name": d.replace("/", "-"), "version": "1", **extra}),
            **{f"{d}/src/a{i}.ts": "export const a = 1\n" for i in range(n)}}


WS = {"package.json": json.dumps({"name": "mono", "private": True}),
      "pnpm-workspace.yaml": "packages:\n  - packages/*\n  - packages/_vendored/*\n  - stores/*\n"}


class DraftTest(unittest.TestCase):
    """Test apps, lone config files, example trees, vendored copies and e2e trees."""

    def test_small_test_app_with_a_dockerfile_is_excluded_with_a_reason(self):
        # a module of one file a test image builds
        got = draft({"go.mod": "module example.test/app\n\ngo 1.23\n",
                     **{f"internal/p{i}/p.go": "package p\n" for i in range(4)},
                     "integration/testapp/go.mod": "module example.test/testapp\n\ngo 1.23\n",
                     "integration/testapp/main.go": "package main\n",
                     "integration/testapp/Dockerfile": "FROM golang\nRUN go build .\n"})
        self.assertEqual([c["name"] for c in got["components"]], ["root"])
        self.assertIn("integration/testapp/**", got["exclude"])
        self.assertIn("test app", got["exclude_reasons"]["integration/testapp/**"])

    def test_lone_ts_file_at_a_go_root_is_not_the_roots(self):
        # a release-config.ts
        got = draft({"go.mod": "module example.test/app\n\ngo 1.23\n", "main.go": "package main\n",
                     **{f"pkg/p{i}/p.go": "package p\n" for i in range(4)},
                     "release-config.ts": "export default {};\n"})
        root = next(c for c in got["components"] if c["name"] == "root")
        self.assertNotIn("*.ts", root["paths"])
        self.assertIn("release-config.ts", got["exclude"])
        self.assertIn("lone typescript file", got["exclude_reasons"]["release-config.ts"])

    def test_example_trees_have_a_reason_and_a_tested_playground_member_is_kept(self):
        got = draft({**WS, **ts_pkg("packages/core"), **ts_pkg("packages/playground"),
                     "packages/playground/src/a.test.ts": "test('a', () => {})\n",
                     **ts_pkg("stores/pg"), **ts_pkg("stores/_examples/demo")})
        names = {c["name"] for c in got["components"]}
        self.assertIn("playground", names)
        self.assertIn("stores/_examples/**", got["exclude"])
        self.assertIn("example", got["exclude_reasons"]["stores/_examples/**"])
        self.assertNotIn("demo", names)

    def test_vendored_copies_fold(self):
        got = draft({**WS, **ts_pkg("packages/core"), **ts_pkg("packages/_vendored/ai_v4"),
                     **ts_pkg("packages/_vendored/ai_v5")})
        vendored = next(c for c in got["components"] if "packages/_vendored/ai_v4/**" in c["paths"])
        self.assertIn("packages/_vendored/ai_v5/**", vendored["paths"])
        self.assertIn("vendored", got["folded"][vendored["name"]])

    def test_e2e_tests_tree_is_one_component(self):
        got = draft({**WS, **ts_pkg("packages/core"), **ts_pkg("e2e-tests/a"),
                     **ts_pkg("e2e-tests/monorepo/template/apps/custom")})
        e2e = [c for c in got["components"] if any(p.startswith("e2e-tests/") for p in c["paths"])]
        self.assertEqual(len(e2e), 1, got["components"])


if __name__ == "__main__":
    unittest.main()
