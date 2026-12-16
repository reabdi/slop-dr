"""CI the audit cannot read: other CI systems, in-repo scripts CI runs, runner names with `:`, and Top gaps grouped
per check."""
import unittest

from slopdr import adapters, audit
from tests.helpers import make_repo

PY = {"pyproject.toml": "[tool.ruff]\n[tool.mypy]\nstrict = true\n", "a.py": "x = 1\n"}
IN_CI = ("l2.linter_in_ci", "l2.typechecker_in_ci", "l3.verify_in_ci")


def job(*commands):
    return "on: [push, pull_request]\njobs:\n  j:\n    runs-on: x\n    steps:\n" + "".join(
        f"      - run: {c}\n" for c in commands)


def checks(files, name="root"):
    result = audit.run_audit(make_repo({**PY, **files}))
    comp = next(c for c in result["components"] if c["name"] == name)
    return {c["id"]: c for c in comp["checks"]}


class OtherCiTest(unittest.TestCase):
    def test_another_ci_system_makes_failing_in_ci_checks_unknown(self):
        for name in (".circleci/other.yml", ".gitlab-ci.yml", "Jenkinsfile", ".buildkite/pipeline.yml"):
            got = checks({name: "x: 1\n"})
            for cid in IN_CI:
                self.assertEqual(got[cid]["result"], "unknown", (name, cid))
                self.assertIn(f"{name} defines CI the audit does not read", got[cid]["detail"])

    def test_a_pass_from_github_actions_stays_a_pass(self):
        got = checks({".travis.yml": "x: 1\n", ".github/workflows/ci.yml": job("ruff check .")})
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass")
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "unknown")

    def test_a_declared_tool_is_still_unknown(self):
        # declaring the tool tells the audit its command, but the audit still cannot read the other CI
        got = adapters.standard_checks(
            {"name": "app", "stack": "python", "paths": ["**"], "tools": {"linter": "ruff"}},
            {"linter": "ruff", "typechecker": "mypy", "strict": True, "boundaries": False, "banned_api": False,
             "custom_rules": False, "other_ci": ".gitlab-ci.yml defines CI the audit does not read",
             "ci_tokens": {"linter": ["ruff"], "typechecker": ["mypy"], "boundary": ["lint-imports"]}}, "")
        self.assertEqual({c.id: c.result for c in got}["l2.linter_in_ci"], "unknown")

    def test_no_other_ci_no_unknown(self):
        self.assertEqual(checks({})["l2.linter_in_ci"]["result"], "fail")


class ScriptTest(unittest.TestCase):
    def test_a_script_ci_runs_contributes_its_commands(self):
        script = '#!/bin/bash -eu\n\ncd "$(dirname ${0})/.."\n# mypy is not run here\nruff check .\n'
        for cmd in ("./scripts/lint.sh", "bash scripts/lint.sh", "sh -e scripts/lint.sh", "scripts/lint.sh"):
            got = checks({"scripts/lint.sh": script, ".github/workflows/ci.yml": job(cmd)})
            self.assertEqual(got["l2.linter_in_ci"]["result"], "pass", cmd)
            self.assertEqual(got["l2.typechecker_in_ci"]["result"], "fail", cmd)  # a comment is not a command

    def test_scripts_are_followed_five_levels(self):
        files = {"a.sh": "bash b.sh\n", "b.sh": "./c.sh\n", "c.sh": "./d.sh\n", "d.sh": "./e.sh\n",
                 "e.sh": "ruff check .\n./f.sh\n", "f.sh": "mypy .\n", ".github/workflows/ci.yml": job("./a.sh")}
        got = checks(files)
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass")
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "fail")  # f.sh is a sixth level

    def test_working_directories(self):
        # a script runs where its caller ran it, as bash does; `cd "$(dirname "$0")"` moves to its own directory
        repo = make_repo({"pkg/lint.sh": 'ruff check .\ncd "$(dirname "$0")"\nmypy .\ncd ..\nlint-imports\n'
                                         'cd "$OTHER"\npylint x\n'}, git=False)
        self.assertEqual(adapters.follow_scripts(repo, [("./lint.sh", "pkg")]),
                         [("./lint.sh", "pkg"), ("ruff check .", "pkg"), ("mypy .", "pkg"), ("lint-imports", None),
                          ("pylint x", "$")])
        self.assertEqual(adapters.follow_scripts(repo, [("./pkg/lint.sh", None)])[1:3],
                         [("ruff check .", None), ("mypy .", "pkg")])
        # under $GITHUB_WORKSPACE the path is from the repo root, whatever the step's working directory
        self.assertEqual(adapters.follow_scripts(repo, [('"$GITHUB_WORKSPACE/pkg/lint.sh" x', "web")])[1],
                         ("ruff check .", "web"))

    def test_an_unreadable_script_is_unknown_naming_it(self):
        for files, named in (({}, "scripts/gone.sh"), ({"scripts/gone.sh": "x\0y\n"}, "scripts/gone.sh"),
                             ({"scripts/gone.sh": "true\n" * 2001}, "scripts/gone.sh")):
            got = checks({**files, ".github/workflows/ci.yml": job("./scripts/gone.sh")})
            for cid in IN_CI:
                self.assertEqual(got[cid]["result"], "unknown", (files.keys(), cid))
                self.assertIn(named, got[cid]["detail"])

    def test_not_a_repo_script(self):
        self.assertIsNone(adapters.script_path("bash -c 'ruff check .'"))
        self.assertIsNone(adapters.script_path("curl -s x | bash"))
        self.assertIsNone(adapters.script_path("python scripts/x.py"))
        self.assertIsNone(adapters.script_path("/usr/bin/x.sh"))
        self.assertEqual(adapters.script_path("CI=1 bash -o pipefail x.sh arg"), "x.sh")


class RunnerWordTest(unittest.TestCase):
    def test_a_colon_ends_no_runner_name(self):
        for cmd, token in (("pnpm test:browser", "pnpm test"), ("npm run test:x", "npm run test"),
                           ("yarn test:unit", "yarn test"), ("ruff:check", "ruff")):
            self.assertFalse(adapters._found(cmd, token), cmd)
        self.assertTrue(adapters._found("pnpm test --run", "pnpm test"))

    def test_test_gate_skips_a_colon_script(self):
        self.assertIsNone(adapters.test_gate([("ci.yml", "pnpm test:browser", None)], ["a.ts"], ["a.ts"]))
        self.assertEqual(adapters.test_gate([("ci.yml", "pnpm test", None)], ["a.test.ts"], ["a.test.ts"]), "ci.yml: pnpm test")


class TopGapsTest(unittest.TestCase):
    def test_one_line_per_check_and_remedy(self):
        gaps = [{"component": c, "id": "l1.banned_api_list", "remedy": "Add a list.", "detail": "none"}
                for c in ("a", "b", "c")] + [{"component": "a", "id": "l2.linter_configured", "remedy": "Add one.",
                                              "detail": "no linter"}]
        lines = audit._top_gaps(gaps)
        self.assertEqual(lines, ["1. **a**, **b**, **c** `l1.banned_api_list`: Add a list. (none)",
                                 "2. **a** `l2.linter_configured`: Add one. (no linter)"])

    def test_different_details_are_left_out(self):
        gaps = [{"component": c, "id": "x", "remedy": "Do.", "detail": f"at {c}"} for c in ("a", "b")]
        self.assertEqual(audit._top_gaps(gaps), ["1. **a**, **b** `x`: Do."])


if __name__ == "__main__":
    unittest.main()
