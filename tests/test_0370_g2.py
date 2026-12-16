"""What blocks a merge (checks only after the merge, under a label or by hand, a recorded pass, a test run
that runs no test), unpinned gate tools, configured linters no CI step runs, test files CI never reaches, the agent
harness and tracked junk. Invented repos only."""
import json
import unittest
from typing import ClassVar

from slopdr import audit, bite_gate
from slopdr.check import list_files
from tests.helpers import _git, commit_all, make_repo
from tests.test_runners_tools import checks_of, run

PY = {"pyproject.toml": "[project]\nname = \"app\"\nversion = \"1\"\n", "app/__init__.py": "x = 1\n",
      "tests/test_a.py": "def test_a():\n    assert True\n"}
APP = {"name": "app", "stack": "python", "paths": ["**"]}


def wf(on: str, *commands: str, job: str = "j", extra: str = "") -> str:
    steps = "".join(f"      - run: {c}\n" for c in commands)
    return (f"on: {on}\njobs:\n  {job}:\n{extra}    runs-on: ubuntu-latest\n    steps:\n"
            "      - uses: actions/checkout@v4\n" + steps)


PUSH_MAIN = "\n  push:\n    branches: [main]"


def kinds(result, kind):
    return [f for f in result["findings"] if f["kind"] == kind]


class AfterMergeTest(unittest.TestCase):
    """G2.1a: the workflows that lint or test run on a push to main only; another runs on pull requests."""

    FILES: ClassVar[dict] = {**PY, ".github/workflows/ci.yml": wf(PUSH_MAIN, "pytest"),
             ".github/workflows/label.yml": wf("[pull_request]", "echo labelled")}

    def test_checks_only_after_main_is_a_finding(self):
        got = kinds(run(self.FILES, [APP]), "gate_after_merge")
        self.assertEqual(len(got), 1, got)
        self.assertIn("pytest", got[0]["text"])
        self.assertTrue(got[0]["evidence"].startswith(".github/workflows/ci.yml:"))

    def test_an_instruction_to_commit_to_main_is_named(self):
        files = {**self.FILES, "CLAUDE.md": "# Work\n\n- Commit directly to main; there are no pull requests.\n"}
        got = kinds(run(files, [APP]), "gate_after_merge")
        self.assertIn("CLAUDE.md:3 tells agents to commit straight to main", got[0]["text"])
        banned = {**self.FILES, "CLAUDE.md": "- Never commit directly to main.\n"}
        self.assertNotIn("tells agents", kinds(run(banned, [APP]), "gate_after_merge")[0]["text"])

    def test_a_pull_request_gate_or_a_hook_says_nothing(self):
        pr = {**self.FILES, ".github/workflows/label.yml": wf("[pull_request]", "ruff check .")}
        self.assertEqual(kinds(run(pr, [APP]), "gate_after_merge"), [])
        hook = {**self.FILES, ".pre-commit-config.yaml": "repos:\n  - repo: local\n    hooks:\n      - id: pytest\n"}
        self.assertEqual(kinds(run(hook, [APP]), "gate_after_merge"), [])

    def test_no_pull_request_workflow_at_all_keeps_the_old_finding_and_gains_the_note(self):
        files = {**PY, ".github/workflows/ci.yml": wf(PUSH_MAIN, "pytest"),
                 "AGENTS.md": "Push straight to `main` when tests pass.\n"}
        r = run(files, [APP])
        # Straight to main with no hook is the no-pull-request finding, which stands for the old one
        self.assertIn("AGENTS.md:1 tells agents to commit straight to main", kinds(r, "gate_after_merge")[0]["text"])
        self.assertFalse([f for f in kinds(r, "ci_triggers") if "no workflow runs on pull requests" in f["text"]])


class ConditionalGateTest(unittest.TestCase):
    """G2.1b: a check that runs only with a label or only by hand."""

    LABEL = ("    if: contains(github.event.pull_request.labels.*.name, 'lint')\n")

    def test_a_label_only_job_is_named_with_its_check(self):
        ci = wf("[pull_request]", "pytest") + "  lint:\n" + self.LABEL + (
            "    runs-on: ubuntu-latest\n    steps:\n      - run: ruff check .\n")
        got = kinds(run({**PY, ".github/workflows/ci.yml": ci}, [APP]), "gate_conditional")
        self.assertEqual(len(got), 1, got)
        self.assertIn("ruff in ci.yml job `lint` (only with a pull request label)", got[0]["text"])
        self.assertEqual(got[0]["evidence"], ".github/workflows/ci.yml:9")

    def test_the_same_check_unconditionally_elsewhere_says_nothing(self):
        ci = wf("[pull_request]", "pytest", "ruff check .") + "  lint:\n" + self.LABEL + (
            "    runs-on: ubuntu-latest\n    steps:\n      - run: ruff check src\n")
        self.assertEqual(kinds(run({**PY, ".github/workflows/ci.yml": ci}, [APP]), "gate_conditional"), [])

    def test_a_manual_only_workflow(self):
        files = {**PY, ".github/workflows/ci.yml": wf("[pull_request]", "pytest"),
                 ".github/workflows/types.yml": wf("[workflow_dispatch]", "mypy app")}
        got = kinds(run(files, [APP]), "gate_conditional")
        self.assertIn("mypy in types.yml (only when started by hand)", got[0]["text"])


class RecordedOrEmptyTest(unittest.TestCase):
    """G2.1c and d: a pass read from a committed file; a test workflow that runs no test."""

    def test_a_committed_status_compared_and_no_test_run(self):
        files = {**PY, ".ci-status": "PASS\n",
                 ".github/workflows/ci.yml": wf("[pull_request]", "test \"$(cat .ci-status)\" = \"PASS\"")}
        got = kinds(run(files, [APP]), "gate_recorded")
        self.assertEqual(len(got), 1, got)
        self.assertIn(".ci-status", got[0]["text"])
        files[".github/workflows/ci.yml"] = wf("[pull_request]", "pytest", "test \"$(cat .ci-status)\" = \"PASS\"")
        self.assertEqual(kinds(run(files, [APP]), "gate_recorded"), [])

    def test_a_smoke_workflow_of_echo_and_test_f(self):
        files = {**PY, ".github/workflows/smoke-test.yml": wf("[pull_request]", "test -f app/__init__.py",
                                                              "echo ok")}
        got = kinds(run(files, [APP]), "gate_no_test")
        self.assertEqual(len(got), 1, got)
        self.assertIn("runs no test", got[0]["text"])
        files[".github/workflows/smoke-test.yml"] = wf("[pull_request]", "python -m app --selftest")
        self.assertEqual(kinds(run(files, [APP]), "gate_no_test"), [])


class UnpinnedTest(unittest.TestCase):
    """Gate tools fetched at their newest version, images by tag beside secrets, marketplaces with no ref."""

    def unpinned(self, files):
        return kinds(run({**PY, **files}, [APP]), "unpinned_linter")

    def test_uvx_and_npx_without_a_dependency_are_listed(self):
        got = self.unpinned({".github/workflows/ci.yml": wf("[pull_request]", "uvx ruff check .", "npx eslint .",
                                                              "pytest")})
        self.assertEqual(len(got), 1, got)
        self.assertIn("2 gate tools, images or plugin sources", got[0]["text"])
        self.assertIn("`uvx ruff`", got[0]["text"])
        self.assertIn("`npx eslint`", got[0]["text"])

    def test_pinned_or_installed_tools_are_not(self):
        files = {".github/workflows/ci.yml": wf("[pull_request]", "uvx ruff@0.6.9 check .", "npx eslint .", "pytest"),
                 "package.json": json.dumps({"devDependencies": {"eslint": "9.1.0"}})}
        self.assertEqual(self.unpinned(files), [])

    def test_a_container_image_by_tag_beside_secrets(self):
        ci = wf("[pull_request]", "pytest", extra="    container: python:latest\n").replace(
            "      - run: pytest\n", "      - run: pytest\n        env:\n          KEY: ${{ secrets.API_KEY }}\n")
        got = self.unpinned({".github/workflows/ci.yml": ci})
        self.assertIn("image `python:latest`", got[0]["text"])
        self.assertEqual(self.unpinned({".github/workflows/ci.yml": ci.replace("secrets.API_KEY", "env.X")}), [])

    def test_a_marketplace_with_no_ref(self):
        settings = {"extraKnownMarketplaces": {"team": {"source": {"source": "github", "repo": "acme/plugins"}}}}
        files = {".github/workflows/ci.yml": wf("[pull_request]", "pytest"),
                 ".claude/settings.json": json.dumps(settings, indent=2)}
        got = self.unpinned(files)
        self.assertIn("plugin marketplace `team` (no ref)", got[0]["text"])
        settings["extraKnownMarketplaces"]["team"]["source"]["ref"] = "v1.2.0"
        files[".claude/settings.json"] = json.dumps(settings)
        self.assertEqual(self.unpinned(files), [])


class ConfiguredNotRunTest(unittest.TestCase):
    """A detekt config with a baseline, or a .swiftlint.yml, that no CI step runs, whatever the declared
    linter."""

    KT: ClassVar[dict] = {"app/src/A.kt": "class A\n", "config/detekt/detekt.yml": "style:\n  active: true\n",
          "config/detekt/baseline.xml": "<SmellBaseline><CurrentIssues/></SmellBaseline>\n"}
    KOTLIN: ClassVar[dict] = {"name": "android", "stack": "generic", "paths": ["**"]}

    def items(self, files):
        repo = make_repo(files)
        comps = {"android": self.KOTLIN}
        return bite_gate.configs_not_run(repo, list_files(repo), comps, {"components": []})

    def test_detekt_with_a_baseline_and_no_run(self):
        got = self.items({**self.KT, ".github/workflows/ci.yml": wf("[pull_request]", "./gradlew test")})
        self.assertEqual([i[0] for i in got], ["android"])
        self.assertIn("detekt is configured (config/detekt/detekt.yml, baseline config/detekt/baseline.xml)", got[0][1])

    def test_a_gradle_check_runs_detekt(self):
        self.assertEqual(self.items({**self.KT, ".github/workflows/ci.yml": wf("[pull_request]", "./gradlew check")}),
                         [])

    def test_swiftlint_unless_a_build_phase_runs_it(self):
        files = {"App/A.swift": "struct A {}\n", ".swiftlint.yml": "disabled_rules: []\n",
                 ".github/workflows/ci.yml": wf("[pull_request]", "xcodebuild test")}
        self.assertEqual(len(self.items(files)), 1)
        files["App.xcodeproj/project.pbxproj"] = "shellScript = \"swiftlint lint\";\n"
        self.assertEqual(self.items(files), [])

    def test_in_a_full_audit(self):
        r = run({**self.KT, ".github/workflows/ci.yml": wf("[pull_request]", "./gradlew test")}, [self.KOTLIN])
        self.assertTrue(any("detekt" in f["text"] for f in kinds(r, "not_in_ci")), r["findings"])


class TestsUnreachedTest(unittest.TestCase):
    """Test files outside every path CI's pytest names or collects."""

    NESTED: ClassVar[dict] = {"pyproject.toml": "[project]\nname = \"app\"\nversion = \"1\"\n\n[tool.pytest.ini_options]\n"
                                "testpaths = [\"tests\"]\n",
              "app/__init__.py": "x = 1\n", "tests/test_a.py": "def test_a():\n    pass\n",
              "apps/web/main.py": "y = 2\n", "apps/web/tests/test_web.py": "def test_w():\n    pass\n",
              "apps/web/tests/test_more.py": "def test_m():\n    pass\n",
              ".github/workflows/ci.yml": wf("[pull_request]", "pytest")}
    COMPS: ClassVar[list] = [{"name": "app", "stack": "python", "paths": ["app/**", "tests/**", "pyproject.toml"]},
             {"name": "web", "stack": "python", "paths": ["apps/web/**"]}]

    def test_nested_tests_outside_testpaths_are_unknown_not_a_pass(self):
        r = run(self.NESTED, self.COMPS)
        self.assertEqual(checks_of(r, "app")["l3.verify_in_ci"]["result"], "pass")
        got = checks_of(r, "web")["l3.verify_in_ci"]
        self.assertEqual(got["result"], "unknown", got["detail"])
        self.assertIn("testpaths", got["detail"])
        found = kinds(r, "tests_unreached")
        self.assertEqual([f["component"] for f in found], ["web"])
        self.assertIn("none of its 2 test files", found[0]["text"])

    def test_testpaths_holding_the_tests_or_a_run_in_the_app_keeps_the_pass(self):
        files = {**self.NESTED, "pyproject.toml": self.NESTED["pyproject.toml"].replace('"tests"', '"tests", "apps"')}
        self.assertEqual(checks_of(run(files, self.COMPS), "web")["l3.verify_in_ci"]["result"], "pass")
        # a string is split on whitespace, as pytest reads it
        files = {**self.NESTED, "pyproject.toml": self.NESTED["pyproject.toml"].replace('["tests"]', '"tests apps"')}
        self.assertEqual(checks_of(run(files, self.COMPS), "web")["l3.verify_in_ci"]["result"], "pass")
        files = {**self.NESTED, ".github/workflows/ci.yml": wf("[pull_request]", "pytest", "cd apps/web && pytest")}
        self.assertEqual(checks_of(run(files, self.COMPS), "web")["l3.verify_in_ci"]["result"], "pass")

    def test_explicit_paths_that_leave_a_folder_out(self):
        files = {**PY, "tests/unit/test_u.py": "def test_u():\n    pass\n",
                 "tests/integration/test_i.py": "def test_i():\n    pass\n",
                 "tests/integration/test_j.py": "def test_j():\n    pass\n",
                 ".github/workflows/ci.yml": wf("[pull_request]", "pytest tests/unit tests/test_a.py")}
        r = run(files, [APP])
        self.assertEqual(checks_of(r, "app")["l3.verify_in_ci"]["result"], "pass")
        got = kinds(r, "tests_unreached")
        self.assertIn("2 of 4 test files run in CI; not reached: tests/integration/ (2)", got[0]["text"])

    def test_a_path_filtered_partial_run_is_not_never_run(self):
        files = {**PY, "tests/unit/test_u.py": "def test_u():\n    pass\n",
                 ".github/workflows/ci.yml": wf("\n  pull_request:\n    paths: ['tests/unit/**']", "pytest tests/unit")}
        r = run(files, [APP])
        self.assertEqual(checks_of(r, "app")["l3.verify_in_ci"]["result"], "fail")
        text = " ".join(f["text"] for f in kinds(r, "not_in_ci"))
        self.assertIn("1 of 2 test files run in CI", text)
        self.assertNotIn("no CI workflow runs them", text)


class HarnessTest(unittest.TestCase):
    """Instruction files not in the repo, stated versions against the manifest, prose command bans."""

    def test_an_ignored_instruction_file_beside_a_tracked_one(self):
        files = {**PY, "CLAUDE.md": "# Notes\n", ".gitignore": "AGENTS.md\n",
                 ".github/workflows/ci.yml": wf("[pull_request]", "pytest")}
        got = kinds(run(files, [APP]), "agent_harness")
        self.assertIn("AGENTS.md (gitignored)", got[0]["text"])
        self.assertEqual(got[0]["evidence"], ".gitignore:1")

    def test_a_stated_major_the_manifest_contradicts(self):
        files = {**PY, "package.json": json.dumps({"dependencies": {"react": "^19.1.0"}}),
                 "CLAUDE.md": "- Components use React v18 hooks only.\n- Vite 5.x builds it.\n",
                 ".github/workflows/ci.yml": wf("[pull_request]", "pytest")}
        got = kinds(run(files, [APP]), "agent_harness")
        self.assertEqual(len(got), 1, got)
        self.assertIn("React v18 (manifest: react 19)", got[0]["text"])
        self.assertEqual(got[0]["evidence"], "CLAUDE.md:1")
        files["CLAUDE.md"] = "- Components use React v19 hooks only.\n"
        self.assertEqual(kinds(run(files, [APP]), "agent_harness"), [])

    def test_a_banned_command_with_no_deny_rule(self):
        files = {**PY, "CLAUDE.md": "- Never run `git push --force` on shared branches.\n",
                 ".github/workflows/ci.yml": wf("[pull_request]", "pytest")}
        got = kinds(run(files, [APP]), "agent_harness")
        self.assertIn("`git push --force` (CLAUDE.md:1)", got[0]["text"])
        self.assertIn(".claude/settings.json", got[0]["text"])
        files[".claude/settings.json"] = json.dumps({"permissions": {"deny": ["Bash(git push:*)"]}})
        self.assertEqual(kinds(run(files, [APP]), "agent_harness"), [])


class TrackedJunkTest(unittest.TestCase):
    """Tracked logs that .gitignore excludes."""

    def test_a_tracked_ignored_log(self):
        cfg = {"version": 1, "components": [dict(APP, kind="library")]}
        repo = make_repo({**PY, ".slop-dr/config.json": json.dumps(cfg),
                          ".github/workflows/ci.yml": wf("[pull_request]", "pytest")})
        (repo / "logs").mkdir()
        (repo / "logs/run.log").write_text("x\n")
        _git(repo, "add", "logs/run.log")
        (repo / ".gitignore").write_text("*.log\n")
        commit_all(repo, "log")
        got = kinds(audit.run_audit(repo, write=False), "tracked_junk")
        self.assertEqual(len(got), 1, got)
        self.assertIn("1 tracked file", got[0]["text"])
        self.assertEqual(got[0]["evidence"], "logs/run.log")

    def test_an_untracked_ignored_log_says_nothing(self):
        files = {**PY, ".gitignore": "*.log\n", ".github/workflows/ci.yml": wf("[pull_request]", "pytest")}
        self.assertEqual(kinds(run(files, [APP]), "tracked_junk"), [])


if __name__ == "__main__":
    unittest.main()
