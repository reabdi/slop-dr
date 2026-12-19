"""Computed precision. A guarded formatter step is a gate; prose rules only when they instruct about code,
name a construct the code holds and nothing enforces them; warn-rule and linter scope from the flat config's
`files`; test excludes; clippy restriction lints and help-regeneration diffs; remedies that fit the language and
never depend on hash order; gitignored agent files on purpose; unknown, not na, for unread tests; and "no pull
requests" read as the team's own way of working. Invented repos only."""
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from slopdr import audit, bite_gate
from tests.helpers import make_repo
from tests.test_runners_tools import checks_of

PY = {"pyproject.toml": "[project]\nname = \"app\"\nversion = \"1\"\n", "app/__init__.py": "x = 1\n",
      "tests/test_a.py": "def test_a():\n    assert True\n"}
APP = {"name": "app", "stack": "python", "paths": ["**"]}


def wf(on: str, *runs: str) -> str:
    steps = "".join(f"      - run: {r}\n" if "\n" not in r else "      - run: |\n" + "".join(
        f"          {line}\n" for line in r.splitlines()) for r in runs)
    return f"on: {on}\njobs:\n  j:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/checkout@v4\n" + steps


def kinds(result, kind):
    return [f for f in result["findings"] if f["kind"] == kind]


def dry(files, comps):
    cfg = {"version": 1, "components": [dict(c, kind=c.get("kind", "library")) for c in comps]}
    return audit.run_audit(make_repo({".slop-dr/config.json": json.dumps(cfg), **files}), write=False)


GO = [{"name": "root", "stack": "go", "paths": ["**"]}]
GO_FILES = {"go.mod": "module x\n\ngo 1.23\n", "a.go": "package a\n", "a_test.go": "package a\n"}


class FormatterGateTest(unittest.TestCase):
    """A step that counts gofmt's output and exits 1 on it is a gate; a bare `gofmt -l .` is not."""

    def gates_nothing(self, cmd):
        r = dry({**GO_FILES, ".github/workflows/ci.yml": wf("[pull_request]", cmd, "go test ./...")}, GO)
        return [f for f in r["findings"] if "gates nothing" in f["headline"]]

    def test_guarded_and_bare(self):
        self.assertTrue(self.gates_nothing("gofmt -l ."))
        for cmd in ('if [ "$(gofmt -l . | wc -l)" -gt 0 ]; then\n  gofmt -l .\n  exit 1\nfi',
                    'test -z "$(gofmt -l .)"', "gofmt -l .\ngit diff --exit-code"):
            self.assertEqual(self.gates_nothing(cmd), [], cmd)


class ProseRuleTest(unittest.TestCase):
    """(a) an instruction about code, (b) naming a construct the code or config holds, (c) not enforced."""

    def prose(self, agents, extra=None):
        return [f["evidence"] for f in kinds(dry({**PY, "AGENTS.md": agents, **(extra or {})}, [APP]), "prose_rule")]

    def test_a_rule_naming_code_the_repo_holds(self):
        code = {"app/core.py": "def legacy_save():\n    pass\n"}
        self.assertEqual(self.prose("- Never call `legacy_save()` from new code.\n", code), ["AGENTS.md:1"])
        self.assertEqual(self.prose("- Never call `legacy_save()` from new code.\n"), [])  # nothing holds it

    def test_descriptions_tools_and_people_steps_are_none(self):
        code = {"app/core.py": "STORE = 'record'\nNO_PROXY = 1\n"}
        for line in ("The resolved value never lands in the `record` store.\n",  # describes the product
                     "- **Type checking**: `mypy` must pass.\n",  # running a tool
                     "- Always go through `uv`; never invoke bare `python`.\n",
                     "- Never claim a `NO_PROXY` change was tested unless it was.\n",  # what an agent claims
                     "- Do not add speculative coverage or placeholder results.\n",  # names no construct
                     "- Document each `NO_PROXY` option in `docs/`, never in the README.\n"):
            self.assertEqual(self.prose(line, code), [], line)

    def test_a_config_sample_explained_is_documentation(self):
        agents = "Users write:\n\n```toml\nfrom_file = \"/abs\"\n```\n\n`from_file` paths must be absolute.\n"
        self.assertEqual(self.prose(agents, {"app/core.py": "from_file = None\n"}), [])

    def test_enforced_by_a_test_a_lint_or_a_guard_script(self):
        line = "- Each sensitive key must have a `pii` segment.\n"
        code = {"app/core.py": "KEY = 'lk.pii.name'\n"}
        self.assertEqual(self.prose(line, code), ["AGENTS.md:1"])
        named = {**code, "tests/test_keys.py": "def test_sensitive_keys_carry_pii_segment():\n    assert True\n"}
        self.assertEqual(self.prose(line, named), [])
        rust = {"Cargo.toml": "[package]\nname = \"a\"\n[lints.clippy]\nallow_attributes = \"deny\"\n",
                "src/lib.rs": "#[allow(dead_code)]\nfn a() {}\n"}
        self.assertEqual(self.prose("- Never a bare `#[allow]`.\n", rust), [])
        guard = {"src/lib.rs": "#[test]\nfn a() {}\n", "tools/lint/source.mjs": "const UNIT = /#\\[test\\]/;\n",
                 ".github/workflows/ci.yml": wf("[pull_request]", "node tools/lint/source.mjs", "pytest")}
        self.assertEqual(self.prose("- Do not add unit tests: no `#[test]` in `src`.\n", guard), [])


ESLINT_CALL = ("import tseslint from 'typescript-eslint'\nexport default tseslint.config(\n  { ignores: ['dist'] },\n"
               "  { files: ['src/**/*.ts'], rules: { 'no-console': 'warn' } },\n)\n")
TS = {"package.json": json.dumps({"name": "web", "scripts": {"lint": "eslint ."}}), "tsconfig.json": "{}\n",
      "eslint.config.js": ESLINT_CALL, "src/a.ts": "export const a = 1;\n", "sdk/b.ts": "export const b = 1;\n",
      ".github/workflows/ci.yml": wf("[pull_request]", "npx eslint .", "npx tsc --noEmit")}
TS_COMPS = [{"name": "web", "stack": "typescript", "paths": ["src/**", "package.json", "eslint.config.js"]},
            {"name": "sdk", "stack": "typescript", "paths": ["sdk/**"]}]


class LintScopeTest(unittest.TestCase):
    """A `tseslint.config(...)` block's `files` reach some components only; helm lint lints no Go."""

    def test_flat_config_call_form(self):
        r = dry(TS, TS_COMPS)
        self.assertEqual(checks_of(r, "sdk")["l2.linter_configured"]["result"], "fail")
        self.assertEqual(checks_of(r, "web")["l2.linter_configured"]["result"], "pass")
        warned = [f["component"] for f in r["findings"] if "at warn" in f["headline"]]
        self.assertNotIn("sdk", warned)

    def test_helm_lint_is_no_go_linter(self):
        files = {**GO_FILES, "chart/Chart.yaml": "name: x\n",
                 ".github/workflows/ci.yml": wf("[pull_request]", "helm lint chart", "go test ./...")}
        self.assertEqual(checks_of(dry(files, GO), "root")["l2.linter_configured"]["result"], "fail")


class TestExcludeTest(unittest.TestCase):
    """An exclude or ignore list that leaves out every test of the component earns no tests-in-CI pass."""

    def verify(self, files, comps):
        return {c["name"]: checks_of(dry(files, comps), c["name"])["l3.verify_in_ci"]["result"] for c in comps}

    def test_pytest_ignore(self):
        comps = [{"name": "app", "stack": "python", "paths": ["app/**", "pyproject.toml"]},
                 {"name": "lib", "stack": "python", "paths": ["lib/**"]}]
        files = {"pyproject.toml": PY["pyproject.toml"], "app/__init__.py": "", "app/tests/test_a.py": PY["tests/test_a.py"],
                 "lib/__init__.py": "", "lib/tests/test_b.py": PY["tests/test_a.py"],
                 ".github/workflows/ci.yml": wf("[pull_request]", "pytest --ignore=lib")}
        got = self.verify(files, comps)
        self.assertEqual(got["app"], "pass")
        self.assertNotEqual(got["lib"], "pass")

    def test_vitest_exclude(self):
        comps = [{"name": "web", "stack": "typescript", "paths": ["**"]}]
        base = {"package.json": json.dumps({"name": "web"}), "tsconfig.json": "{}\n", "src/a.ts": "x\n",
                "src/a.test.ts": "test('a', () => {})\n", ".github/workflows/ci.yml": wf("[pull_request]", "npx vitest run")}
        self.assertEqual(self.verify({**base, "vitest.config.ts": "export default {test: {}}\n"}, comps)["web"], "pass")
        excluded = {**base, "vitest.config.ts": "export default {test: {exclude: ['src/**']}}\n"}
        self.assertNotEqual(self.verify(excluded, comps)["web"], "pass")


class ClippyBansTest(unittest.TestCase):
    """clippy.toml's disallowed-* list bans named APIs; a stock restriction lint (`unwrap_used`) is no
    project's banned-API list (the ruled keys say fail)."""

    def test_disallowed_list_not_restriction_lints(self):
        comps = [{"name": "core", "stack": "generic", "paths": ["**"]}]
        base = {"src/lib.rs": "pub fn a() {}\n", ".github/workflows/ci.yml": wf("[pull_request]", "cargo clippy -- -D warnings")}
        plain = "[package]\nname = \"core\"\n"

        def banned(files):
            return checks_of(dry({**base, **files}, comps), "core")["l1.banned_api_list"]["result"]
        self.assertEqual(banned({"Cargo.toml": plain + "[lints.clippy]\nunwrap_used = \"deny\"\n"}), "fail")
        self.assertEqual(banned({"Cargo.toml": plain, "clippy.toml": "disallowed-methods = [\"std::env::var\"]\n"}),
                         "pass")


class RemedyTest(unittest.TestCase):
    """A C++ file beside its build script gets no ShellCheck advice, and the report is the same under any hash
    seed."""

    def test_no_shellcheck_for_cpp(self):
        comps = [{"name": "plugin", "stack": "generic", "paths": ["**"]}]
        r = dry({"plugin.cc": "int main() {}\n", "build.sh": "#!/bin/sh\ng++ plugin.cc\n"}, comps)
        remedy = checks_of(r, "plugin")["l2.linter_configured"]["remedy"]
        self.assertNotIn("ShellCheck", remedy)

    def test_hash_seed_does_not_change_the_report(self):
        repo = make_repo({".slop-dr/config.json": json.dumps({"version": 1, "components": [
            {"name": "plugin", "stack": "generic", "paths": ["plugin/**"], "kind": "library"},
            {"name": "app", "stack": "python", "paths": ["app/**", "pyproject.toml"], "kind": "library"}]}),
            "plugin/a.cc": "int a;\n", "plugin/b.sh": "echo\n", "pyproject.toml": PY["pyproject.toml"],
            "app/__init__.py": "x = 1\n", "AGENTS.md": "- Never import `app.dev`.\n"})
        root = Path(__file__).resolve().parent.parent
        outs = {subprocess.run([sys.executable, str(root / "bin/slopdr"), "audit", "--dry-run", "--repo", str(repo)],
                               capture_output=True, text=True, check=False, env={**os.environ, "PYTHONHASHSEED": seed}).stdout
                for seed in ("1", "2", "3")}
        self.assertEqual(len(outs), 1)


class AgentFileTest(unittest.TestCase):
    """A CLAUDE.md ignored in a commented block is no finding; otherwise informational."""

    def harness(self, ignore):
        repo = make_repo({"AGENTS.md": "# Agents\n", ".gitignore": ignore, "a.py": "x = 1\n"})
        return bite_gate.harness(repo, ["AGENTS.md", ".gitignore", "a.py"])

    def test_commented_and_plain(self):
        self.assertEqual(self.harness("# personal agent notes\nCLAUDE.md\n"), [])
        got = self.harness("dist/\n\nCLAUDE.md\n")
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0].get("informational"))


class UnreadTestsTest(unittest.TestCase):
    """Test files no known runner reads make tests-in-CI unknown, not na; a compiled C++ file has a compiler."""

    def test_node_script_tests(self):
        comps = [{"name": "docs", "stack": "typescript", "paths": ["**"]}]
        files = {"package.json": json.dumps({"name": "docs"}), "tsconfig.json": "{}\n", "src/a.ts": "x\n",
                 "scripts/test-links.mjs": "import assert from 'node:assert/strict';\nassert.ok(true);\n"}
        self.assertEqual(checks_of(dry(files, comps), "docs")["l3.verify_in_ci"]["result"], "unknown")
        files["scripts/test-links.mjs"] = "console.log('a helper named test-')\n"
        self.assertEqual(checks_of(dry(files, comps), "docs")["l3.verify_in_ci"]["result"], "na")

    def test_cpp_compiled_in_a_dockerfile(self):
        comps = [{"name": "plugin", "stack": "generic", "paths": ["plugin/**"]}]
        files = {"plugin/auth.cc": "int a;\n", "Dockerfile": "RUN g++ -Wall -Werror -shared \\\n  plugin/auth.cc\n",
                 ".github/workflows/ci.yml": wf("[pull_request]", "echo ok")}
        got = checks_of(dry(files, comps), "plugin")
        self.assertEqual(got["l2.typechecker_configured"]["result"], "pass")
        self.assertIn(got["l2.typechecker_in_ci"]["result"], ("fail", "unknown"))
        del files["Dockerfile"]
        self.assertEqual(checks_of(dry(files, comps), "plugin")["l2.typechecker_in_ci"]["result"], "na")


class NoPullRequestsTest(unittest.TestCase):
    """Refusing outsiders' pull requests is no "this team uses none"; a template, CODEOWNERS or pull request
    checks say the team uses them."""

    def review(self, files):
        return {r["id"]: r["result"] for r in dry({**PY, **files}, [APP])["review_process"]}

    def test_outsiders_only(self):
        guide = {"CONTRIBUTING.md": "# Contributing\n\nWe do not accept pull requests from the community.\n",
                 ".github/workflows/ci.yml": wf("[pull_request]", "pytest")}
        got = self.review(guide)
        self.assertEqual(got["review.pr_template"], "na")  # no template advice
        self.assertEqual(got["review.codeowners"], "fail")  # the rest is computed
        self.assertIsNone(bite_gate.no_prs_said(make_repo({"AGENTS.md": "- No PRs from forks.\n"}), ["AGENTS.md"]))

    def test_contrary_evidence_wins(self):
        solo = {"AGENTS.md": "We work solo: no PRs.\n"}
        self.assertEqual(set(self.review({**solo, ".github/workflows/ci.yml": wf("[push]", "pytest")}).values()),
                         {"na"})
        got = self.review({**solo, ".github/workflows/ci.yml": wf("[push]", "pytest"), "CODEOWNERS": "* @a\n"})
        self.assertIn("fail", got.values())
        got = self.review({**solo, ".github/workflows/ci.yml": wf("[pull_request]", "pytest")})
        self.assertIn("fail", got.values())
        # an instruction to push straight to main still holds
        straight = {"AGENTS.md": "Push directly to main.\n", ".github/workflows/ci.yml": wf("[pull_request]", "pytest")}
        self.assertEqual(set(self.review(straight).values()), {"na"})

    def test_an_instruction_to_skip_pull_requests_beats_a_trigger(self):
        # the agent file tells agents to skip the PR workflow and merge directly, after a bold lead-in and a
        # condition; a workflow that also lists pull_request among its triggers does not contradict it
        told = {"CLAUDE.md": "# Rules\n\n- **Skip the PR workflow** - when the task is done and tests pass, commit "
                             "and merge directly to `main`.\n",
                ".github/workflows/ci.yml": wf("[push, pull_request]", "pytest")}
        repo = make_repo({**PY, **told})
        got = bite_gate.no_prs_said(repo, sorted({**PY, **told}))
        self.assertIsNotNone(got)
        self.assertEqual(got[1], "main")
        self.assertEqual(set(self.review(told).values()), {"na"})
        # the skip instruction alone (no "directly to main") also holds against a mere trigger ...
        skip = {"AGENTS.md": "- Skip the PR workflow for this repository.\n",
                ".github/workflows/ci.yml": wf("[push, pull_request]", "pytest")}
        self.assertEqual(set(self.review(skip).values()), {"na"})
        # ... but not against a review artefact
        self.assertIn("fail", self.review({**skip, "CODEOWNERS": "* @a\n"}).values())
        # a description of what something does is still no instruction
        desc = {"AGENTS.md": "When a sync runs, the MCP write pushes straight to main.\n"}
        self.assertIsNone(bite_gate.no_prs_said(make_repo(desc), ["AGENTS.md"]))


if __name__ == "__main__":
    unittest.main()
