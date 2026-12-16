"""Drafting and findings: cases on invented files."""
import json
import unittest

from slopdr import audit, check
from slopdr import findings as findings_mod
from tests.helpers import make_repo, vocab
from tests.test_closed_world import job
from tests.test_runners_tools import checks_of, run

TS = "export const a = 1\n"


def drafted(files):
    repo = make_repo(files)
    return audit.draft(repo, check.list_files(repo), audit.load_adapters())


def src(d, n=6, ext="ts"):
    return {f"{d}/f{k}.{ext}": TS for k in range(n)}


class DocsInSourceTreeTest(unittest.TestCase):
    """A `docs` folder inside an app's source tree is source, not documentation."""

    def test_docs_under_src_app_components_is_owned(self):
        d = drafted({"package.json": json.dumps({"name": "x"}), **src("src/features/space/components/docs", ext="tsx"),
                     **src("app/docs", 2, "tsx"), **src("src/lib")})
        self.assertEqual(d.get("exclude", []), [])

    def test_top_level_docs_is_still_excluded(self):
        d = drafted({"package.json": json.dumps({"name": "x"}), **src("docs/snippets"), **src("src/lib"),
                     **src("content/docs", 2)})
        self.assertEqual(d["exclude"], ["content/docs/**", "docs/**"])


ARTIFACT_FILES = {"package.json": json.dumps({"name": "x"}), **src("src"), "test/a.test.ts": TS,
         **{f"test/artifacts/go/{k}/go.mod": "module example.test/m\n\ngo 1.22\n" for k in ("passing", "failing")},
         **{f"test/artifacts/go/{k}/m{i}.go": "package m\n" for k in ("passing", "failing") for i in range(4)}}


class TestArtifactsTest(unittest.TestCase):
    """Sample projects under `test/artifacts` are fixtures, never components."""

    def test_artifacts_under_a_test_folder_are_excluded(self):
        d = drafted(ARTIFACT_FILES)
        self.assertEqual([c["name"] for c in d["components"]], ["root"])
        self.assertEqual(d["exclude"], ["test/artifacts/**"])

    def test_artifacts_elsewhere_is_code(self):
        d = drafted({"package.json": json.dumps({"name": "x"}), **src("src/artifacts"), **src("src/lib")})
        self.assertEqual(d.get("exclude", []), [])


class KindsTest(unittest.TestCase):
    """A console-script app is proposed `cli`, not drafted `library`; a Go command serving
    HTTP through fasthttp or a server variable is proposed `api`."""

    PY = ('[build-system]\nrequires = ["setuptools"]\n\n[project]\nname = "tool"\nversion = "1"\n'
          '[tool.setuptools]\npy-modules = ["cli", "scan"]\n')

    def kinds(self, files):
        return {c["name"]: (c["kind"], c.get("proposed_kinds", {})) for c in drafted(files)["components"]}

    def flat(self, pyproject):
        # a second component, so the root owns `*.py` and not the pyproject.toml above it
        return {"pyproject.toml": pyproject, "cli.py": "def main():\n    pass\n", "scan.py": "x = 1\n",
                "util.py": "y = 1\n", "ext/package.json": json.dumps({"name": "ext"}), **src("ext/src")}

    def test_console_script_app_is_cli_not_library(self):
        kind, proposed = self.kinds(self.flat(self.PY + '[project.scripts]\ntool = "cli:main"\n'))["root"]
        self.assertEqual(kind, "unclassified")
        self.assertEqual(list(proposed), ["cli"])

    def test_no_console_script_is_still_a_library(self):
        self.assertEqual(self.kinds(self.flat(self.PY))["root"], ("library", {}))

    def go(self, main):
        return {"go.mod": "module example.test/srv\n\ngo 1.22\n", "cmd/srv/main.go": main,
                **{f"internal/h/h{k}.go": "package h\n" for k in range(5)}}

    def test_fasthttp_server_is_api(self):
        main = ('package main\n\nimport "github.com/valyala/fasthttp"\n\nfunc main() {\n'
                '\tserver := &fasthttp.Server{Name: "srv"}\n\t_ = server.ListenAndServe(":8080")\n}\n')
        self.assertEqual(list(self.kinds(self.go(main))["root"][1]), ["api"])

    def test_plain_command_is_cli(self):
        self.assertEqual(list(self.kinds(self.go('package main\n\nfunc main() { println("hi") }\n'))["root"][1]), ["cli"])


def findings(files, comps, kind):
    return [f for f in run(files, comps)["findings"] if f["kind"] == kind]


PY_ROOT = [{"name": "root", "stack": "python", "paths": ["**"]}]


class ProseRuleTest(unittest.TestCase):
    """Slogans are no prose rule; firm rules naming code come first."""

    AGENTS = ("Kindness comes first, always.\n\nThey do not need a separate essay.\n\n"
              "Always use short names.\n\nAvoid long functions in `core.py`.\n\nKeep `util.py` small; always.\n\n"
              "The price tables are in two places that **must stay in sync**:\n\n"
              "Do not add `pkg.` to imports, which splits module state.\n")

    def got(self):
        return [f["evidence"] for f in findings(vocab({"AGENTS.md": self.AGENTS, "a.py": "x = 1\n"}), PY_ROOT, "prose_rule")]

    def test_slogans_are_dropped_and_firm_rules_lead(self):
        # lines 1 and 3 are slogans; 13 (do not + code span) and 11 (in sync) lead, then the first rule naming a file
        # (a rule naming code ranks above one that names none); "in sync" names no construct
        self.assertEqual(self.got(), ["AGENTS.md:13", "AGENTS.md:7", "AGENTS.md:9"])


NO_TOOLS_CHECKS = {"l2.linter_configured": "fail", "l2.linter_in_ci": "na", "l2.typechecker_configured": "fail",
        "l2.typechecker_in_ci": "na", "l3.verify_in_ci": "pass"}


class NoToolsHeadlineTest(unittest.TestCase):
    """With no linter and no type checker anywhere, the headline says so."""

    def test_no_linter_or_type_checker_leads(self):
        from tests.test_0220_p3 import _result
        lines = audit._headline(_result(NO_TOOLS_CHECKS), None)
        self.assertEqual(lines[2], "No linter or type checker in this repository; the next steps follow.")
        self.assertNotIn(audit.NO_FIRST, lines)

    def test_one_tool_configured_keeps_the_old_line(self):
        from tests.test_0220_p3 import _result
        for other in ("pass", "unknown"):
            lines = audit._headline(_result({**NO_TOOLS_CHECKS, "l2.typechecker_configured": other}), None)
            self.assertEqual(lines[2], audit.NO_FIRST)

    def test_end_to_end(self):
        files = {"a.py": "x = 1\n", "tests/test_a.py": "def test_a():\n    assert True\n",
                 ".github/workflows/ci.yml": job("pip install pytest", "pytest")}
        self.assertIn(audit.NO_TOOLS, audit._headline(run(files, PY_ROOT), None))


TS_ROOT = [{"name": "root", "stack": "typescript", "paths": ["**"]}]


def wf(on, *commands):
    return f"on:\n{on}jobs:\n  j:\n    runs-on: x\n    steps:\n" + "".join(f"      - run: {c}\n" for c in commands)


TS_BASE = {"package.json": json.dumps({"name": "x", "scripts": {"typecheck": "tsc --noEmit"}}),
        "tsconfig.json": json.dumps({"compilerOptions": {"strict": True}, "include": ["src"]}), "src/a.ts": TS}


class PostMergeTest(unittest.TestCase):
    """A pass resting on a push-to-main run says "only after merge"."""

    MAIN = "  push:\n    branches: [main]\n"

    def audit(self, **workflows):
        return run({**TS_BASE, **{f".github/workflows/{n}.yml": t for n, t in workflows.items()}}, TS_ROOT)

    def test_push_to_main_only_pass_says_after_merge(self):
        r = self.audit(image=wf(self.MAIN, "npm ci", "npm run typecheck"),
                       pr="on:\n  pull_request:\njobs:\n  j:\n    steps:\n      - uses: some/cla-bot@v1\n")
        k = checks_of(r, "root")["l2.typechecker_in_ci"]
        self.assertEqual(k["result"], "pass")
        self.assertIn("(only after merge: image.yml runs on a push to main, not on pull requests)", k["detail"])
        self.assertTrue(k["post_merge"])
        found = [f for f in r["findings"] if f["kind"] == "ci_triggers"]
        self.assertEqual([f["headline"] for f in found], ["root: the type checker runs only after merge"])
        self.assertFalse(audit._all_run(r["components"][0]))

    def test_pull_request_run_is_a_gate(self):
        for on in ("  pull_request:\n", "  push:\n", "  push:\n    branches: ['**']\n"):
            r = self.audit(ci=wf(on, "npm ci", "npm run typecheck"))
            k = checks_of(r, "root")["l2.typechecker_in_ci"]
            self.assertEqual(k["result"], "pass", on)
            self.assertNotIn("after merge", k["detail"])
            self.assertNotIn("post_merge", k)
            self.assertEqual([f for f in r["findings"] if f["kind"] == "ci_triggers"], [])

    def test_a_pull_request_workflow_for_the_component_may_run_it(self):
        r = self.audit(image=wf(self.MAIN, "npm ci", "npm run typecheck"),
                       pr=wf("  pull_request:\n", "node ./scripts/run-changed.mjs"))
        self.assertNotIn("after merge", checks_of(r, "root")["l2.typechecker_in_ci"]["detail"])

    def test_both_runs_is_a_gate(self):
        r = self.audit(image=wf(self.MAIN, "npm ci", "npm run typecheck"),
                       pr=wf("  pull_request:\n", "npm ci", "npm run typecheck"))
        self.assertNotIn("after merge", checks_of(r, "root")["l2.typechecker_in_ci"]["detail"])

    def test_reusable_workflow_called_on_pull_requests_is_a_gate(self):
        r = self.audit(ci=wf("  workflow_call:\n" + self.MAIN, "npm ci", "npm run typecheck"),
                       pr="on:\n  pull_request:\njobs:\n  ci:\n    uses: ./.github/workflows/ci.yml\n")
        k = checks_of(r, "root")["l2.typechecker_in_ci"]
        self.assertEqual(k["result"], "pass")
        self.assertNotIn("after merge", k["detail"])

    def test_no_pull_request_workflow_gives_the_one_repo_finding(self):
        r = self.audit(image=wf(self.MAIN, "npm ci", "npm run typecheck"))
        self.assertIn("only after merge", checks_of(r, "root")["l2.typechecker_in_ci"]["detail"])
        found = [f["text"] for f in r["findings"] if f["kind"] == "ci_triggers"]
        self.assertEqual(len(found), 1)
        self.assertIn("image.yml runs on a push to named branches only", found[0])

    def test_tag_only_workflow_is_named_by_its_trigger(self):
        r = self.audit(release=wf("  push:\n    tags: ['v*']\n", "npm ci", "npm run typecheck"))
        self.assertEqual(checks_of(r, "root")["l2.typechecker_in_ci"]["result"], "fail")
        self.assertIn("1 workflow runs only on pushed tags (a release, after the merge) and is not counted: release.yml",
                      r["warnings"])
        self.assertIn("release.yml runs on pushed tags only",
                      next(f["text"] for f in r["findings"] if f["kind"] == "ci_triggers"))


WEB_COMPS = [{"name": "web", "stack": "typescript", "paths": ["web/**"]}]


class JsSuiteNeverRunTest(unittest.TestCase):
    """A vitest or jest suite no CI step runs, where verify_in_ci does not fail."""

    def web(self, ci, **scripts):
        scripts = {"test:unit": "vitest run", "test:e2e": "playwright test", **scripts}
        return {"web/package.json": json.dumps({"name": "web", "scripts": scripts}), "web/vitest.config.ts": TS,
                "web/playwright.config.ts": "export default { testDir: './e2e' }\n", "web/src/a.ts": TS,
                "web/src/a.test.ts": "import { it, expect } from 'vitest'\nit('a', () => expect(1).toBe(1))\n",
                "web/e2e/home.spec.ts": "import { test } from '@playwright/test'\ntest('home', async () => {})\n",
                "Makefile": "include ci.mk\n", "ci.mk": "check:\n\tcd web && npx vitest run\n" if "make" in ci else "",
                ".github/workflows/ci.yml": ci}

    def found(self, files, comps=None):
        r = run(files, comps or WEB_COMPS)
        return r, [f for f in r["findings"] if f["kind"] == "not_in_ci" and "no CI step runs it" in f["text"]]

    def test_vitest_beside_a_playwright_pass(self):
        r, found = self.found(self.web(job("cd web && npm ci", "cd web && npm run test:e2e")))
        self.assertEqual(checks_of(r, "web")["l3.verify_in_ci"]["result"], "pass")
        self.assertEqual([f["headline"] for f in found], ["web: vitest tests never run in CI"])
        self.assertIn("(`test:unit`)", found[0]["text"])
        self.assertEqual(found[0]["evidence"], "web/vitest.config.ts")
        self.assertNotIn("uncertain", found[0])

    def test_started_by_name_script_hook_or_direct_run_is_no_finding(self):
        for ci, scripts in ((job("cd web && npm run test:unit", "cd web && npm run test:e2e"), {}),
                            (job("cd web && npx vitest run", "cd web && npm run test:e2e"), {}),
                            (job("cd web && npm run check", "cd web && npm run test:e2e"), {"check": "npm run test:unit"}),
                            (job("cd web && npm run test:e2e"), {"pretest:e2e": "vitest run"}),
                            (job("cd web && npm run all"), {"all": "run-s 'test:*'"}),
                            (job("make check", "cd web && npm run test:e2e"), {}),
                            (job("cd web && npm ci", "cd web && npm run test:e2e"), {"prepare": "vitest run"})):
            self.assertEqual(self.found(self.web(ci, **scripts))[1], [], ci)

    def test_started_through_a_task_dependency_is_no_finding(self):
        files = {**self.web(job("npx turbo run build", "cd web && npm run test:e2e"), build="vite build"),
                 "turbo.json": json.dumps({"tasks": {"build": {"dependsOn": ["test:unit"]}, "test:unit": {}}})}
        self.assertEqual(self.found(files)[1], [])
        files["turbo.json"] = json.dumps({"tasks": {"build": {}, "test:unit": {}}})
        self.assertEqual(len(self.found(files)[1]), 1)

    def test_script_the_task_runner_never_starts(self):
        # CI runs `test:coverage` through turbo; the ui package has only a `test` script
        files = {"package.json": json.dumps({"name": "r", "private": True, "workspaces": ["packages/*"],
                                             "scripts": {"test:coverage": "turbo run test:coverage"}}),
                 "turbo.json": json.dumps({"pipeline": {"test": {}, "test:coverage": {}}}),
                 ".github/workflows/ci.yml": job("npm ci", "npm run test:coverage")}
        for name, script in (("api", "test:coverage"), ("ui", "test")):
            files.update({f"packages/{name}/package.json": json.dumps({"name": name, "scripts": {script: "jest"}}),
                          f"packages/{name}/jest.config.js": "module.exports = {}\n",
                          f"packages/{name}/src/a.js": "module.exports = 1\n",
                          f"packages/{name}/src/a.test.js": "test('a', () => expect(1).toBe(1))\n"})
        comps = {n: {"name": n, "stack": "typescript", "paths": [f"packages/{n}/**"]} for n in ("api", "ui")}
        repo = make_repo(files)
        # invented results: the audit credits api through turbo, and cannot tell for ui (an action it does not read)
        result = {"ci_found": True, "components": [
            {"name": n, "checks": [{"id": "l3.verify_in_ci", "result": r, "detail": d}]}
            for n, r, d in (("api", "pass", "CI runs this component's existing test suite (ci.yml: jest)"),
                            ("ui", "unknown", "CI runs commands the audit cannot read (ci.yml: `some/action@v1`)"))]}
        items = findings_mod._js_suite_never_run(repo, check.list_files(repo), comps, result)
        self.assertEqual([(c, headline, where) for c, _, headline, where in items],
                         [("ui", "jest tests may never run in CI", "packages/ui/jest.config.js")])
        self.assertTrue(items[0][1].endswith(findings_mod.UNSURE_TEXT))
        self.assertIn("(`test`)", items[0][1])

if __name__ == "__main__":
    unittest.main()
