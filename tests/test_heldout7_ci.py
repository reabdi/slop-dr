"""CI reading: the unknown reason names the commands most likely to run the check,
and packaging commands are inert."""
import unittest
from pathlib import Path

from slopdr import adapters
from tests.test_closed_world import checks, job
from tests.test_heldout_h3 import CI, comp
from tests.test_heldout_h3 import checks as cchecks


class PackagingIsInertTest(unittest.TestCase):
    def test_build_and_upload_commands_keep_the_fail(self):
        got = checks({".github/workflows/ci.yml": job(
            "uv build", "uv venv", "uvx twine check --strict dist/*", "twine upload dist/*", "python -m build",
            "pip list", "pip freeze", "python -m pip list", "result=0   # 0 = success so far")})
        for cid in ("l2.linter_in_ci", "l2.typechecker_in_ci", "l3.verify_in_ci"):
            self.assertEqual(got[cid]["result"], "fail", (cid, got[cid]["detail"]))

    def test_a_tox_env_named_by_an_expression_is_opaque(self):
        # the tests job runs tox from the matrix, the build job only builds
        got = checks({"tox.ini": "[tox]\nenvlist = py311\n[testenv]\ncommands = pytest {posargs}\n",
                      "tests/test_a.py": "x\n",
                      ".github/workflows/ci.yml": job("uv build", "uvx twine check --strict dist/*",
                                                      "uv run tox -e ${{ matrix.tox }}")})
        detail = got["l3.verify_in_ci"]["detail"]
        self.assertEqual(got["l3.verify_in_ci"]["result"], "unknown", detail)
        self.assertIn("`uv run tox -e ${{ matrix.tox }}`", detail)
        self.assertNotIn("uv build", detail)

    def test_a_known_tool_run_by_a_package_manager_is_no_opaque_command(self):
        # a mise task runs `pnpm tsc --build`; no package.json script is called tsc, so pnpm runs the binary
        got = checks({"package.json": '{"scripts": {"test": "vitest"}}',
                      ".github/workflows/ci.yml": job("pnpm tsc --build", "pnpm oxlint")})
        self.assertEqual(got["l3.verify_in_ci"]["result"], "fail", got["l3.verify_in_ci"]["detail"])
        # a binary the audit does not know stays opaque
        got = checks({"package.json": "{}", ".github/workflows/ci.yml": job("pnpm frob")})
        self.assertEqual(got["l3.verify_in_ci"]["result"], "unknown")


class ReasonNamesTest(unittest.TestCase):
    def test_check_words_come_first_within_a_rank(self):
        # build steps and smoke imports were named, the test runner hidden in "and N more"
        opaque = [("build.yml", "python -c 'import x'", 0), ("build.yml", "./frob", 0), ("unit.yml", "llama-dev test", 0),
                  ("lint.yml", "scripts/lint", 0), ("far.yml", "scripts/test", 2), ("pub.yml", "scripts/publish", 0),
                  ("pub.yml", "node scripts/build.js", 0)]
        tests = adapters.opaque_reason(opaque, "tests")
        # a command that names the check comes first whatever its rank
        self.assertIn("(unit.yml: `llama-dev test`; far.yml: `scripts/test`; build.yml: `python -c 'import x'`; "
                      "and 2 other steps that name no check)",
                      tests)
        self.assertNotIn("publish", tests)
        self.assertNotIn("build.js", tests)
        self.assertIn("(lint.yml: `scripts/lint`;", adapters.opaque_reason(opaque, "linter"))

    def test_templates_and_build_steps_are_never_named(self):
        opaque = [("smoke.yml", "mise run //ex/{{usage.test}}:test", 0), ("pub.yml", "uv publish", 0)]
        got = adapters.opaque_reason(opaque, "tests")
        self.assertNotIn("{{", got)
        self.assertNotIn("uv publish", got)
        self.assertIn("smoke.yml, pub.yml", got)
        # a ${{ }} expression is a command to read, not a template
        self.assertIn("`tox -e ${{ matrix.tox }}`", adapters.opaque_reason([("ci.yml", "tox -e ${{ matrix.tox }}", 0)],
                                                                         "tests"))

    def test_an_unfollowed_task_named_by_a_template_is_not_quoted(self):
        runs = [("smoke.yml", "mise run //pkgs/core/examples/{{usage.test}}:test", None)]
        got = adapters.unfollowed(Path("/nonexistent"), [], runs)
        self.assertEqual(len(got), 1)
        self.assertNotIn("{{", got[0])
        self.assertIn("smoke.yml", got[0])


class SubshellTest(unittest.TestCase):
    def test_an_echo_in_a_subshell_with_an_expression_is_inert(self):
        # black changelog.yml
        got = checks({".github/workflows/ci.yml": job(
            "grep -q x CHANGES.md || (echo \"add '(#${{ github.event.pull_request.number }})' line\" && exit 1)")})
        self.assertEqual(got["l2.linter_in_ci"]["result"], "fail", got["l2.linter_in_ci"]["detail"])
        got = checks({".github/workflows/ci.yml": job("(cd sub && ruff check .)")})
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass", got["l2.linter_in_ci"]["detail"])


class TyPathScopeTest(unittest.TestCase):
    def test_ty_check_on_paths_reaches_only_those(self):
        # fastapi docs-src, scripts
        files = {"pyproject.toml": "[tool.ty]\n", "fastapi/a.py": "x\n", "docs_src/b.py": "x\n",
                 ".github/workflows/ci.yml": CI + "      - run: uv run ty check fastapi --python-version 3.12\n"}
        self.assertEqual(cchecks(files, comp("fastapi/**"))["l2.typechecker_in_ci"][0], "pass")
        self.assertEqual(cchecks(files, comp("docs_src/**"))["l2.typechecker_in_ci"][0], "fail")
        files[".github/workflows/ci.yml"] = CI + "      - run: uv run ty check --project docs_src\n"
        self.assertEqual(cchecks(files, comp("docs_src/**"))["l2.typechecker_in_ci"][0], "pass")
        self.assertEqual(cchecks(files, comp("fastapi/**"))["l2.typechecker_in_ci"][0], "fail")


class MatrixFlowMappingTest(unittest.TestCase):
    def test_include_flow_mappings_resolve_tox(self):
        # a build-release.yml
        text = ("on: push\njobs:\n  tests:\n    runs-on: ubuntu-latest\n    strategy:\n      matrix:\n"
                "        include:\n          - { name: \"3.11\", tox: py311 }\n          - { name: \"mypy\", tox: mypy }\n"
                "    steps:\n      - run: uv run tox -e ${{ matrix.tox }}\n")
        self.assertEqual(adapters._matrix(text.splitlines()), {"name": ["3.11", "mypy"], "tox": ["py311", "mypy"]})
        got = checks({"tox.ini": "[tox]\nenvlist = py311\n[testenv]\ncommands = pytest {posargs}\n",
                      "tests/test_a.py": "x\n", ".github/workflows/ci.yml": text})
        self.assertEqual(got["l3.verify_in_ci"]["result"], "pass", got["l3.verify_in_ci"]["detail"])


class PathFilterNoteTest(unittest.TestCase):
    def test_a_path_filtered_workflow_keeps_its_credit_and_says_so(self):
        # httpie
        w = ("on:\n  push:\n    paths:\n      - \"src/**\"\n  pull_request:\n    paths:\n      - pyproject.toml\n"
             "jobs:\n  t:\n    runs-on: x\n    steps:\n      - run: ruff check .\n")
        got = checks({".github/workflows/ci.yml": w, "src/a.py": "x\n"})["l2.linter_in_ci"]
        self.assertEqual(got["result"], "pass")
        self.assertEqual(got["detail"], "the linter runs in CI (ci.yml: ruff) (runs only when src/**, pyproject.toml "
                                        "change)")
        w = ("on:\n  pull_request:\n    paths-ignore:\n      - docs/**\n"
             "jobs:\n  t:\n    runs-on: x\n    steps:\n      - run: ruff check .\n")
        got = checks({".github/workflows/ci.yml": w, "src/a.py": "x\n"})["l2.linter_in_ci"]
        self.assertTrue(got["detail"].endswith("(runs only when files outside docs/** change)"), got["detail"])
        # an unfiltered trigger: no note
        got = checks({".github/workflows/ci.yml": w.replace("on:\n", "on:\n  push:\n"), "src/a.py": "x\n"})
        self.assertEqual(got["l2.linter_in_ci"]["detail"], "the linter runs in CI (ci.yml: ruff)")


class CreditedLinterNamedTest(unittest.TestCase):
    def test_the_detail_names_the_configured_linter(self):
        # ruff configured and run by pre-commit, pylint run by tox; the detail named pylint
        got = checks({".github/workflows/ci.yml": job("pylint scrapy", "ruff check .")})["l2.linter_in_ci"]
        self.assertEqual(got["detail"], "the linter runs in CI (ci.yml: ruff)")


class MonorepoTypecheckScopeTest(unittest.TestCase):
    def test_a_job_that_type_checks_one_package_credits_only_it(self):
        # `working-directory: llama-index-core`, `uv run -- mypy llama_index`
        base = {"pyproject.toml": "[tool.mypy]\nstrict = true\n[tool.pyright]\n", "core/llama_index/a.py": "x\n",
                "utils/b.py": "x\n"}
        for step in ("      - working-directory: core\n        run: uv run -- mypy llama_index\n",
                     "      - run: cd core && uv run mypy llama_index\n", "      - run: uv run mypy core\n",
                     "      - run: pyright core\n", "      - run: uv run ty check core\n"):
            files = dict(base, **{".github/workflows/ci.yml": CI + step})
            self.assertEqual(cchecks(files, comp("core/**"))["l2.typechecker_in_ci"][0], "pass", step)
            self.assertEqual(cchecks(files, comp("utils/**"))["l2.typechecker_in_ci"][0], "fail", step)


class JsTestFileNamesTest(unittest.TestCase):
    def test_plural_and_bare_tests_files(self):
        # pkgs/docs/src/data/tests.ts
        for f in ("pkgs/docs/src/data/tests.ts", "tests.js", "src/a.tests.ts", "src/a.tests.mjs"):
            self.assertTrue(adapters.JS_TEST_FILE.search(f), f)
        for f in ("src/contests.ts", "src/latests.js", "src/tests.json"):
            self.assertFalse(adapters.JS_TEST_FILE.search(f), f)


if __name__ == "__main__":
    unittest.main()
