"""CI reading and evidence: autofix and benchmark jobs are no gates, `tox -f`, native
TOML tox, more test runners, unknown linters, and evidence that names the gating workflow."""
import unittest

from tests.test_closed_world import checks, job

TESTS = {"tests/test_a.py": "def test_a():\n    pass\n"}


def wf(*steps, on="[push, pull_request]"):
    """A one-job workflow; each step is its YAML lines (without the `- ` and the indent)."""
    body = ""
    for step in steps:
        lines = step.splitlines()
        body += f"      - {lines[0]}\n" + "".join(f"        {line}\n" for line in lines[1:])
    return f"on: {on}\njobs:\n  j:\n    runs-on: x\n    steps:\n" + body


class AutofixJobTest(unittest.TestCase):
    def test_a_fix_run_that_an_autofix_action_commits_credits_nothing(self):
        # h3: autofix.yml runs `pnpm fmt` (oxlint --fix) and autofix-ci/action commits the result
        got = checks({".github/workflows/autofix.yml": wf("run: ruff check --fix .",
                                                          "uses: autofix-ci/action@abc # v1")})
        self.assertNotEqual(got["l2.linter_in_ci"]["result"], "pass", got["l2.linter_in_ci"]["detail"])

    def test_a_fix_run_followed_by_git_push_credits_nothing(self):
        got = checks({".github/workflows/fix.yml": job("ruff check --fix .", "git commit -am fix", "git push")})
        self.assertNotEqual(got["l2.linter_in_ci"]["result"], "pass", got["l2.linter_in_ci"]["detail"])

    def test_a_fix_run_inside_a_script_is_seen(self):
        got = checks({"scripts/fmt": "#!/bin/sh\nruff check --fix .\n",
                      ".github/workflows/fix.yml": wf("run: scripts/fmt", "uses: stefanzweifel/git-auto-commit-action@v5")})
        self.assertNotEqual(got["l2.linter_in_ci"]["result"], "pass", got["l2.linter_in_ci"]["detail"])

    def test_a_fix_run_that_is_not_committed_still_gates(self):
        got = checks({".github/workflows/ci.yml": job("ruff check --fix .", "git diff --exit-code")})
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass", got["l2.linter_in_ci"]["detail"])

    def test_a_committing_job_without_a_fix_run_still_gates(self):
        got = checks({".github/workflows/ci.yml": job("ruff check .", "git push")})
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass", got["l2.linter_in_ci"]["detail"])

    def test_an_autofix_job_that_fails_on_any_fix_still_gates(self):
        # the merge queue cannot take autofix commits, so `git diff --exit-code` fails the job on any fix
        got = checks({".github/workflows/lint.yml": wf("run: ruff check --fix .", "uses: autofix-ci/action@abc",
                                                       "if: github.event_name != 'pull_request'\nrun: git diff --exit-code")})
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass", got["l2.linter_in_ci"]["detail"])

    def test_the_gating_job_beside_an_autofix_job_is_named(self):
        got = checks({".github/workflows/autofix.yml": wf("run: ruff check --fix .", "uses: autofix-ci/action@abc"),
                      ".github/workflows/ci.yml": job("ruff check .")})
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass")
        self.assertIn("ci.yml: ruff", got["l2.linter_in_ci"]["detail"])
        self.assertNotIn("autofix", got["l2.linter_in_ci"]["detail"])


class BenchmarkJobTest(unittest.TestCase):
    def test_a_codspeed_action_run_is_no_test_suite(self):
        # benchmark.yml runs pytest only for CodSpeed
        got = checks({**TESTS, ".github/workflows/benchmark.yml": wf(
            "name: Run the benchmarks\nuses: CodSpeedHQ/action@abc # v5\nwith:\n  run: uv run pytest tests/ -n 0")})
        self.assertNotEqual(got["l3.verify_in_ci"]["result"], "pass", got["l3.verify_in_ci"]["detail"])

    def test_benchmark_flags_are_no_test_suite(self):
        for cmd in ("uv run pytest tests/ --codspeed", "pytest --benchmark-only"):
            got = checks({**TESTS, ".github/workflows/bench.yml": job(cmd)})
            self.assertNotEqual(got["l3.verify_in_ci"]["result"], "pass", (cmd, got["l3.verify_in_ci"]["detail"]))

    def test_the_real_test_run_beside_a_benchmark_is_named(self):
        got = checks({**TESTS, ".github/workflows/a-bench.yml": job("pytest --codspeed"),
                      ".github/workflows/main.yml": job("pytest")})
        self.assertEqual(got["l3.verify_in_ci"]["result"], "pass")
        self.assertIn("main.yml: pytest", got["l3.verify_in_ci"]["detail"])


TOX = ("[tox]\nenv_list = lint-ruff, typing-mypy, py311-tests\n[testenv]\ncommands = pytest {posargs}\n"
       "[testenv:lint-ruff]\ncommands = ruff check .\n[testenv:typing-mypy]\ncommands = mypy .\n"
       "[testenv:docs]\ncommands = sphinx-build docs out\n")


class ToxFactorTest(unittest.TestCase):
    def test_a_factor_selects_only_the_envs_that_have_it(self):
        # `tox run -f lint` was read as every env, so it ran the type checker and the tests too
        got = checks({**TESTS, "tox.ini": TOX, ".github/workflows/ci.yml": job("uv run --only-group tox tox run -f lint")})
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass", got["l2.linter_in_ci"]["detail"])
        for cid in ("l2.typechecker_in_ci", "l3.verify_in_ci"):
            self.assertNotEqual(got[cid]["result"], "pass", (cid, got[cid]["detail"]))

    def test_several_factors_after_one_flag_must_all_match(self):
        got = checks({**TESTS, "tox.ini": TOX, ".github/workflows/ci.yml": job("tox -f typing ruff")})
        self.assertNotEqual(got["l2.typechecker_in_ci"]["result"], "pass", got["l2.typechecker_in_ci"]["detail"])
        self.assertNotEqual(got["l2.linter_in_ci"]["result"], "pass", got["l2.linter_in_ci"]["detail"])

    def test_each_flag_adds_envs(self):
        got = checks({**TESTS, "tox.ini": TOX, ".github/workflows/ci.yml": job("tox r -f typing -f py311 --parallel")})
        self.assertNotEqual(got["l2.linter_in_ci"]["result"], "pass", got["l2.linter_in_ci"]["detail"])
        for cid in ("l2.typechecker_in_ci", "l3.verify_in_ci"):
            self.assertEqual(got[cid]["result"], "pass", (cid, got[cid]["detail"]))


class TestRunnerTest(unittest.TestCase):
    def test_coverage_run_with_its_debug_flag_runs_pytest(self):
        # scripts/test runs `uv run coverage run --debug config -m pytest "$@"`
        got = checks({**TESTS, "scripts/test": '#!/bin/sh\nset -ex\nuv run coverage run --debug config -m pytest "$@"\n',
                      ".github/workflows/main.yml": job("scripts/test")})
        self.assertEqual(got["l3.verify_in_ci"]["result"], "pass", got["l3.verify_in_ci"]["detail"])

    def test_node_test_runs_the_tests(self):
        # got: `npm run test` runs `node --test 'test/*.ts'`, Node's own test runner
        web = [{"name": "web", "stack": "typescript", "paths": ["web/**"]}]
        files = {"web/package.json": '{"scripts": {"test": "NODE_OPTIONS=--import=tsx/esm node --test '
                                     "--test-timeout=60000 'test/*.ts'\"}}",
                 "web/src/a.ts": "export const a = 1\n", "web/test/a.ts": "import test from 'node:test'\n",
                 ".github/workflows/ci.yml": job("npm run test", extra="    defaults:\n      run:\n"
                                                 "        working-directory: web\n")}
        got = checks(files, "web", web)
        self.assertEqual(got["l3.verify_in_ci"]["result"], "pass", got["l3.verify_in_ci"]["detail"])


NATIVE = ('[tool.ruff]\n[tool.mypy]\nstrict = true\n[tool.tox]\nenv_list = ["py3.12", "docs"]\n'
          '[tool.tox.env_run_base]\ncommands = [["pytest", "-v", "--tb=short", {replace = "posargs", default = [], extend = true}]]\n'
          '[tool.tox.env.docs]\ncommands = [["sphinx-build", "docs", "out"]]\n'
          '[tool.tox.env.typing]\ncommands = [["mypy"]]\n')


class NativeToxTest(unittest.TestCase):
    def test_a_posargs_replacement_keeps_the_other_words(self):
        # `{replace = "posargs"}` dropped the whole command, so pytest was hidden
        got = checks({**TESTS, "pyproject.toml": NATIVE, ".github/workflows/ci.yml": job("tox run")})
        self.assertEqual(got["l3.verify_in_ci"]["result"], "pass", got["l3.verify_in_ci"]["detail"])

    def test_tox_env_from_the_step_env_selects_the_env(self):
        step = "run: uv run tox run\nenv:\n  TOX_ENV: typing"
        got = checks({**TESTS, "pyproject.toml": NATIVE, ".github/workflows/ci.yml": wf(step)})
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass", got["l2.typechecker_in_ci"]["detail"])
        self.assertNotEqual(got["l3.verify_in_ci"]["result"], "pass", got["l3.verify_in_ci"]["detail"])

    def test_toxenv_from_the_job_env_selects_the_env(self):
        text = job("tox", extra="    env:\n      TOXENV: docs\n")
        got = checks({**TESTS, "pyproject.toml": NATIVE, ".github/workflows/ci.yml": text})
        self.assertNotEqual(got["l3.verify_in_ci"]["result"], "pass", got["l3.verify_in_ci"]["detail"])

    def test_a_matrix_tox_env_is_expanded(self):
        text = job("tox run", extra="    strategy:\n      matrix:\n        tox: [typing]\n"
                                     "    env:\n      TOX_ENV: ${{ matrix.tox }}\n")
        got = checks({**TESTS, "pyproject.toml": NATIVE, ".github/workflows/ci.yml": text})
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass", got["l2.typechecker_in_ci"]["detail"])
        self.assertNotEqual(got["l3.verify_in_ci"]["result"], "pass", got["l3.verify_in_ci"]["detail"])


class SelectedEnvReasonTest(unittest.TestCase):
    def test_a_workflow_env_selects_the_tox_env(self):
        text = "env:\n  TOX_ENV: typing\n" + job("tox run")
        got = checks({**TESTS, "pyproject.toml": NATIVE, ".github/workflows/ci.yml": text})
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass", got["l2.typechecker_in_ci"]["detail"])
        self.assertNotEqual(got["l3.verify_in_ci"]["result"], "pass", got["l3.verify_in_ci"]["detail"])

    def test_an_env_ci_does_not_select_is_never_named(self):
        # TOX_ENV comes from an expression; the reason named the docs env's sphinx-build
        text = job("tox run", extra="    env:\n      TOX_ENV: ${{ matrix.tox || format('py{0}', matrix.python) }}\n")
        got = checks({**TESTS, "pyproject.toml": NATIVE, ".github/workflows/ci.yml": text})
        detail = got["l3.verify_in_ci"]["detail"]
        self.assertEqual(got["l3.verify_in_ci"]["result"], "unknown", detail)
        self.assertNotIn("sphinx-build", detail)
        self.assertIn("`tox run` (TOX_ENV from env: selects", detail)  # the step's text, then the inference

    def test_noxsession_selects_the_session(self):
        nox = ("import nox\n@nox.session\ndef tests(session):\n    session.run('pytest')\n"
               "@nox.session\ndef lint(session):\n    session.run('ruff', 'check', '.')\n")
        got = checks({**TESTS, "noxfile.py": nox, ".github/workflows/ci.yml": job(
            "nox", extra="    env:\n      NOXSESSION: lint\n")})
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass", got["l2.linter_in_ci"]["detail"])
        self.assertNotEqual(got["l3.verify_in_ci"]["result"], "pass", got["l3.verify_in_ci"]["detail"])


MISE = ('[tasks."test/smoke"]\ndepends = "//pkgs/core/examples/{{usage.test}}:test"\n')


class TemplatedTaskReachTest(unittest.TestCase):
    def comps(self):
        return [{"name": n, "stack": "python", "paths": [f"pkgs/{n}/**"]} for n in ("core", "tz")]

    def files(self):
        return {**TESTS, "mise.toml": "", "pkgs/core/mise.toml": MISE, "pkgs/core/a.py": "x\n",
                "pkgs/core/examples/e/b.py": "x\n", "pkgs/tz/c.py": "x\n", "pkgs/tz/tests/test_c.py": "x\n",
                ".github/workflows/smoke.yml": job("mise //pkgs/core:test/smoke")}

    def test_a_templated_task_under_another_package_leaves_the_fail(self):
        # core's smoke task depends on `//pkgs/core/examples/{{usage.test}}:test`; tz stayed unknown
        got = checks(self.files(), "tz", self.comps())
        self.assertEqual(got["l3.verify_in_ci"]["result"], "fail", got["l3.verify_in_ci"]["detail"])

    def test_the_package_it_could_reach_stays_unknown(self):
        got = checks(self.files(), "core", self.comps())
        self.assertEqual(got["l3.verify_in_ci"]["result"], "unknown", got["l3.verify_in_ci"]["detail"])
        self.assertIn("template", got["l3.verify_in_ci"]["detail"])


BARE = {"pyproject.toml": "[project]\nname = 'a'\n", "a.py": "x = 1\n"}


class UnknownLinterTest(unittest.TestCase):
    def test_a_linter_the_audit_does_not_read_makes_configured_unknown(self):
        # got: xo was not known, so linter_configured failed though CI ran it
        for cmd in ("npx standard",):  # `dprint check` only formats: no linter, tests/test_heldout10_ci.py
            got = checks({**BARE, ".github/workflows/ci.yml": job(cmd)})
            self.assertEqual(got["l2.linter_configured"]["result"], "unknown", (cmd, got["l2.linter_configured"]))
            self.assertIn(cmd, got["l2.linter_configured"]["detail"])

    def test_a_lint_package_script_makes_configured_unknown(self):
        got = checks({**BARE, "package.json": '{"scripts": {"lint": "frob ."}}', "b.js": "x\n",
                      ".github/workflows/ci.yml": job("npm run lint")})
        self.assertEqual(got["l2.linter_configured"]["result"], "unknown", got["l2.linter_configured"])

    def test_a_lint_script_running_a_known_tool_was_judged(self):
        # svelte: root `pnpm lint` runs eslint, which does not reach benchmarking: its fail stands
        got = checks({**BARE, "package.json": '{"scripts": {"lint": "eslint src"}}', "b.js": "x\n",
                      "src/c.js": "x\n", ".github/workflows/ci.yml": job("pnpm lint")},
                     "bench", [{"name": "bench", "stack": "python", "paths": ["*.py", "*.js"]}])
        self.assertEqual(got["l2.linter_configured"]["result"], "fail", got["l2.linter_configured"])

    def test_without_such_a_command_it_still_fails(self):
        got = checks({**BARE, ".github/workflows/ci.yml": job("npm run build", "standard-version")})
        self.assertEqual(got["l2.linter_configured"]["result"], "fail", got["l2.linter_configured"])

    def test_a_command_in_another_package_does_not_count(self):
        comps = [{"name": "api", "stack": "python", "paths": ["api/**"]},
                 {"name": "web", "stack": "python", "paths": ["web/**"]}]
        got = checks({**BARE, "api/a.js": "x\n", "web/b.js": "x\n", ".github/workflows/ci.yml": job(
            "npm run lint", extra="    defaults:\n      run:\n        working-directory: web\n")}, "api", comps)
        self.assertEqual(got["l2.linter_configured"]["result"], "fail", got["l2.linter_configured"])


TAGS = "\n  push:\n    tags: ['*']\n  workflow_dispatch:\n"


class GatingEvidenceTest(unittest.TestCase):
    def test_a_pull_request_workflow_beats_a_tag_only_one(self):
        # the tag-only docset workflow was cited, not ci.yml
        got = checks({".github/workflows/a-docset.yml": job("ruff check .").replace("[push, pull_request]", TAGS),
                      ".github/workflows/ci.yml": job("ruff check .")})
        self.assertIn("(ci.yml: ruff)", got["l2.linter_in_ci"]["detail"])  # the tag-only one gates nothing

    def test_a_push_only_workflow_beats_a_tag_only_one(self):
        got = checks({".github/workflows/a-docset.yml": job("mypy .").replace("[push, pull_request]", TAGS),
                      ".github/workflows/main.yml": job("mypy .").replace("[push, pull_request]", "[push]")})
        self.assertIn("(main.yml: mypy)", got["l2.typechecker_in_ci"]["detail"])

    def test_the_workflow_running_more_beats_a_compat_one(self):
        # the React 17 workflow was cited, not the main test workflow that runs every check
        got = checks({**TESTS, ".github/workflows/a-legacy.yml": job("pytest", "ruff check ."),
                      ".github/workflows/test.yml": job("pytest", "ruff check .", "mypy .", "ruff format --check")})
        self.assertIn("(test.yml: pytest; +1 more)", got["l3.verify_in_ci"]["detail"])
        self.assertIn("(test.yml: ruff; +1 more)", got["l2.linter_in_ci"]["detail"])

    def test_a_release_workflow_ranks_below_the_ci_one(self):
        got = checks({**TESTS, ".github/workflows/a-publish.yml": job("pytest", "ruff check .", "mypy .",
                                                                      "uv build", "uv publish"),
                      ".github/workflows/ci.yml": job("pytest")})
        self.assertIn("(ci.yml: pytest; +1 more)", got["l3.verify_in_ci"]["detail"])

    def test_a_path_filtered_workflow_ranks_below_an_unfiltered_one(self):
        filtered = "\n  pull_request:\n    paths: ['a.py']\n"
        got = checks({".github/workflows/a.yml": job("ruff check .", "mypy .").replace("[push, pull_request]", filtered),
                      ".github/workflows/b.yml": job("ruff check .")})
        self.assertIn("(b.yml: ruff; +1 more)", got["l2.linter_in_ci"]["detail"])

    def test_one_workflow_has_no_count(self):
        got = checks({".github/workflows/ci.yml": job("ruff check .")})
        self.assertIn("(ci.yml: ruff)", got["l2.linter_in_ci"]["detail"])


if __name__ == "__main__":
    unittest.main()
