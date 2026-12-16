"""CI reading."""
import json
import unittest

from slopdr import adapters, audit, config
from tests.helpers import make_repo
from tests.test_closed_world import PY, checks, job

OFETCH = """name: ci

on: { push: { branches: [main] }, pull_request: { branches: [main] } }

permissions: { contents: read }

jobs:
  ci:
    runs-on: ubuntu-latest
    strategy:
      matrix: { node: [20, 22, 24] }
    steps:
      - uses: actions/checkout@v5
      - uses: actions/setup-node@v6
        with: { node-version: "${{ matrix.node }}", cache: "pnpm" }
      - run: ruff check .
"""


class FlowStyleTest(unittest.TestCase):
    def test_flow_mapping_on_reads_like_the_block_form(self):
        # `on: { push: {...}, pull_request: {...} }`
        wf = adapters.parse_workflow(OFETCH)
        self.assertEqual(set(wf["triggers"]), {"push", "pull_request"})
        self.assertEqual(adapters._triggers(adapters._block_style(OFETCH.splitlines()), "branches"),
                         {"push": ["main"], "pull_request": ["main"]})
        self.assertIn(("ruff check .", None), wf["runs"])
        got = checks({".github/workflows/ci.yml": OFETCH})["l2.linter_in_ci"]
        self.assertEqual(got["result"], "pass", got["detail"])

    def test_flow_paths_filter_and_empty_maps(self):
        wf = adapters.parse_workflow("on: { pull_request: {}, push: { paths: ['src/**', \"a.py\"] } }\n"
                                     "jobs:\n  j:\n    steps:\n      - run: pytest\n")
        self.assertEqual(wf["triggers"], {"pull_request": None, "push": ["src/**", "a.py"]})

    def test_flow_over_several_lines_with_comments(self):
        text = ("on: {  # triggers\n  push: { branches: [main,\n    dev] },\n  pull_request: {}\n}\n"
                "jobs:\n  j:\n    steps:\n      - run: pytest\n")
        lines = adapters._block_style(text.splitlines())
        self.assertEqual(adapters._triggers(lines, "branches"), {"push": ["main", "dev"], "pull_request": None})
        self.assertEqual(adapters.parse_workflow(text)["runs"], [("pytest", None)])

    def test_flow_env_with_and_matrix_include(self):
        text = ("on: push\nenv: { TOX_ENV: lint }\njobs:\n  j:\n    strategy:\n"
                "      matrix: { include: [{ py: '3.12', tox: py312 }, { py: '3.13', tox: py313 }] }\n"
                "    steps:\n      - uses: pre-commit/action@v3\n        with: { extra_args: --all-files x }\n"
                "      - run: tox run -e ${{ matrix.tox }}\n        env: { A: b }\n")
        lines = adapters._block_style(text.splitlines())
        jobs = adapters._jobs(lines)[0]
        self.assertEqual(adapters._matrix(jobs[0][0]), {"py": ["3.12", "3.13"], "tox": ["py312", "py313"]})
        self.assertEqual(adapters._own_env(lines, 0), {"TOX_ENV": "lint"})
        runs = adapters.parse_workflow(text)["runs"]
        self.assertIn(("pre-commit run --all-files x", None), runs)
        self.assertIn(("tox run -e py312,py313", None), runs)

    def test_block_scalars_and_templates_are_left_alone(self):
        text = ("on: push\njobs:\n  j:\n    steps:\n      - run: |\n          cat <<EOF\n"
                "          a: { b: c }\n          EOF\n        env: { X: y }\n      - run: echo ${{ x }}\n")
        lines = adapters._block_style(text.splitlines())
        self.assertIn("          a: { b: c }", lines)
        self.assertIn("        env:", lines)
        self.assertIn("          X: y", lines)
        self.assertIn("      - run: echo ${{ x }}", lines)
        # a value that does not parse as a flow collection stays as written
        self.assertEqual(adapters._block_style(["x: {{ template }}", "y: { a: b"]), ["x: {{ template }}", "y: { a: b"])

    def test_no_event_warning_naming_the_flow_text(self):
        result = audit.run_audit(make_repo({**PY, ".github/workflows/ci.yml": OFETCH}), write=False)
        self.assertFalse([w for w in result.get("warnings", []) if "{" in str(w)], result.get("warnings"))


TS = [{"name": "root", "stack": "typescript", "paths": ["**"]}]
TS_FILES = {"src/a.ts": "export const a = 1\n", "tsconfig.json": '{"compilerOptions": {"strict": true}}'}


def lint_script(script, ci="pnpm run lint"):
    pkg = json.dumps({"name": "x", "scripts": {"lint": script}})
    return checks({**TS_FILES, "package.json": pkg, ".github/workflows/ci.yml": job(ci)}, comps=TS)


class FormattersTest(unittest.TestCase):
    def test_a_lint_script_that_only_formats_is_no_linter(self):
        # `"lint": "oxfmt --check"`, CI runs `pnpm run lint`
        for script in ("oxfmt --check", "prettier --check . && dprint check", "biome format ."):
            got = lint_script(script)["l2.linter_configured"]
            self.assertEqual(got["result"], "fail", (script, got["detail"]))
            self.assertIn("only a formatter", got["detail"], script)
        # a lint script running a linter the stack does not read stays unknown
        got = lint_script("oxfmt --check && standard")["l2.linter_configured"]
        self.assertEqual(got["result"], "unknown", got["detail"])

    def test_a_formatter_run_credits_no_linter_in_ci(self):
        files = {**TS_FILES, "biome.json": "{}", "package.json": json.dumps({"name": "x"})}
        got = checks({**files, ".github/workflows/ci.yml": job("npx biome format .")}, comps=TS)["l2.linter_in_ci"]
        self.assertEqual(got["result"], "fail", got["detail"])
        got = checks({**files, ".github/workflows/ci.yml": job("npx biome check .")}, comps=TS)["l2.linter_in_ci"]
        self.assertEqual(got["result"], "pass", got["detail"])
        for cmd in ("dprint check", "oxfmt --check"):
            got = checks({**TS_FILES, ".github/workflows/ci.yml": job(cmd)}, comps=TS)["l2.linter_configured"]
            self.assertEqual(got["result"], "fail", (cmd, got["detail"]))

    def test_tools_linter_naming_a_formatter_is_refused(self):
        for fmt in ("oxfmt --check", "prettier --check .", "npx biome format .", "dprint fmt", "ruff format --check",
                    "uv run black --check .", "isort ."):
            comp = {**TS[0], "tools": {"linter": fmt}}
            repo = make_repo({".slop-dr/config.json": json.dumps({"version": 1, "components": [comp]})}, git=False)
            with self.assertRaises(config.ConfigError) as ctx:
                config.load_config(repo)
            self.assertIn("formatter", str(ctx.exception), fmt)
        comp = {**TS[0], "tools": {"linter": "biome check"}}
        repo = make_repo({".slop-dr/config.json": json.dumps({"version": 1, "components": [comp]})}, git=False)
        self.assertEqual(config.load_config(repo)["components"][0]["tools"], {"linter": "biome check"})

    def test_unknown_linter_remedy_never_suggests_a_formatter(self):
        got = lint_script("standard")["l2.linter_configured"]
        self.assertEqual(got["result"], "unknown", got["detail"])
        self.assertIn("not a formatter", got["remedy"])


HATCH = ('[envs.types.scripts]\ncheck = "mypy --install-types {args:src tests}"\n'
         '[envs.default.scripts]\nlint = ["ruff check .", "- echo done"]\nall = ["lint", "pytest"]\n'
         '[envs.coverage]\ndetached = true\n[envs.coverage.scripts]\ncombine = "coverage combine {args}"\n')


def hatch_runs(cmd, files=None):
    from slopdr.check import list_files
    repo = make_repo({**PY, "hatch.toml": HATCH, **(files or {})}, git=False)
    return adapters.task_runs(repo, adapters._listed(list_files(repo)), cmd, None)


class HatchTest(unittest.TestCase):
    def test_hatch_commands_resolve(self):
        self.assertEqual(hatch_runs("hatch run types:check"), [("mypy --install-types src tests", None)])
        self.assertEqual(hatch_runs("hatch -v run types:check a.py"), [("mypy --install-types a.py", None)])
        self.assertEqual(hatch_runs("hatch run all"), [("ruff check .", None), ("pytest", None)])
        self.assertEqual(hatch_runs("hatch run coverage:combine"), [("coverage combine", None)])
        self.assertEqual(hatch_runs("hatch run mypy src"), [("mypy src", None)])  # no such script: the command
        self.assertIsNone(hatch_runs("hatch run nope:check"))
        self.assertEqual(hatch_runs("hatch fmt --check"), [("ruff check", None), ("ruff format --check --diff", None)])
        self.assertEqual(hatch_runs("hatch fmt --check --linter src"), [("ruff check src", None)])
        self.assertEqual(hatch_runs("hatch fmt"), [])  # an autofix: credits nothing
        self.assertEqual(hatch_runs("hatch test --python 3.12 --cover-quiet --retries 5 -- -k x"),
                         [("pytest -k x", None)])
        # hatch fmt runs the static-analysis env's own scripts when it sets them
        sa = '[tool.hatch.envs.hatch-static-analysis.scripts]\nlint-check = "flake8 {args}"\n'
        self.assertEqual(hatch_runs("hatch fmt --check", {"pyproject.toml": PY["pyproject.toml"] + sa}),
                         [("flake8", None), ("ruff format --check --diff", None)])

    def test_hatch_in_ci_credits(self):
        files = {"hatch.toml": HATCH, "src/b.py": "x = 1\n", "tests/test_a.py": "def test(): pass\n"}
        got = checks({**files, ".github/workflows/ci.yml": job("hatch fmt --check", "hatch run types:check",
                                                               "hatch test --python 3.12")})
        for cid in ("l2.linter_in_ci", "l2.typechecker_in_ci", "l3.verify_in_ci"):
            self.assertEqual(got[cid]["result"], "pass", (cid, got[cid]["detail"]))
        got = checks({**files, ".github/workflows/ci.yml": job("hatch fmt")})["l2.linter_in_ci"]
        self.assertEqual(got["result"], "fail", got["detail"])


class TscWrappersTest(unittest.TestCase):
    def test_ember_tsc_glint_tsrx_tsc_run_tsc(self):
        # `"test:types": "ember-tsc --noEmit"`, `"tsrx-tsc --noEmit"`
        for tool in ("ember-tsc", "tsrx-tsc", "glint", "vue-tsc"):
            pkg = json.dumps({"name": "x", "scripts": {"test:types": f"{tool} --noEmit"}})
            got = checks({**TS_FILES, "package.json": pkg, ".github/workflows/ci.yml": job("pnpm run test:types")},
                         comps=TS)["l2.typechecker_in_ci"]
            self.assertEqual(got["result"], "pass", (tool, got["detail"]))
            # the project named does not reach the component's files
            files = {**TS_FILES, "other/tsconfig.json": '{"include": ["x.ts"]}', "other/x.ts": "x\n",
                     ".github/workflows/ci.yml": job(f"npx {tool} -p other/tsconfig.json --noEmit")}
            got = checks(files, comps=[{"name": "root", "stack": "typescript", "paths": ["src/**"]}])
            self.assertNotEqual(got["l2.typechecker_in_ci"]["result"], "pass", (tool, got["l2.typechecker_in_ci"]))


WERKZEUG = """on: [push, pull_request]
jobs:
  tests:
    strategy:
      matrix:
        include:
          - {python: '3.13'}
          - {name: Mac, python: '3.12', os: macos-latest}
          - {name: PyPy, python: 'pypy-3.11', tox: pypy3.11}
    steps:
      - run: uv run tox run
        env:
          TOX_ENV: ${{ matrix.tox || format('py{0}', matrix.python) }}
"""


class MatrixExpressionTest(unittest.TestCase):
    def test_every_row_resolves_the_expression(self):
        # TOX_ENV from `matrix.tox || format('py{0}', matrix.python)`
        runs = adapters.parse_workflow(WERKZEUG)["runs"]
        self.assertEqual(runs, [("uv run tox run -e py3.13,py3.12,pypy3.11", None)])
        # a product of keys, with include rows merged into it
        wf = ("on: push\njobs:\n  j:\n    strategy:\n      matrix:\n        py: ['3.12', '3.13']\n        include:\n"
              "          - py: '3.13'\n            env: lint\n    steps:\n      - run: tox -e ${{ matrix.env || matrix.py }}\n")
        self.assertEqual(adapters.parse_workflow(wf)["runs"], [("tox -e 3.12,lint", None)])

    def test_a_row_that_does_not_resolve_leaves_it_unresolved(self):
        for change in (("format('py{0}', matrix.python)", "matrix.python2"), ("||", "&&"),
                       # `exclude:` entries are read; one given by an expression is still not read
                       ("          - {python: '3.13'}\n", ("          - {python: '3.13'}\n        exclude:"
                                                          " ${{ fromJSON(vars.SKIP) }}\n"))):
            runs = adapters.parse_workflow(WERKZEUG.replace(*change))["runs"]
            self.assertIn("${{", runs[0][0], change)

    def test_verify_in_ci_passes(self):
        tox = "[tox]\nenv_list = py3{12,13}\n[testenv]\ncommands = pytest {posargs}\n"
        got = checks({"tox.ini": tox, "tests/test_a.py": "def test(): pass\n",
                      ".github/workflows/ci.yml": WERKZEUG})["l3.verify_in_ci"]
        self.assertEqual(got["result"], "pass", got["detail"])


class ReasonsQuoteTheStepTest(unittest.TestCase):
    def test_a_selection_from_env_is_quoted_as_written_and_inferred_apart(self):
        # the reason showed `tox run -e ${{ ... }}`, a command no file holds
        wf = WERKZEUG.replace("format('py{0}', matrix.python)", "matrix.python2")
        tox = "[tox]\nenv_list = py313\n[testenv]\ncommands = pytest\n"
        got = checks({"tox.ini": tox, "tests/test_a.py": "x\n", ".github/workflows/ci.yml": wf})["l3.verify_in_ci"]
        self.assertEqual(got["result"], "unknown", got["detail"])
        self.assertIn("`uv run tox run`", got["detail"])
        self.assertIn("TOX_ENV from env:", got["detail"])
        self.assertNotIn("`uv run tox run -e", got["detail"])
        # a resolved one: the step's text, then what the matrix gave
        runs = adapters.parse_workflow(WERKZEUG)["runs"]
        self.assertEqual(adapters.shown(runs[0][0]), "`uv run tox run` (TOX_ENV from env: selects "
                         "`matrix.tox || format('py{0}', matrix.python)`, which the job's matrix gives as "
                         "py3.13,py3.12,pypy3.11)")
        self.assertEqual(adapters.shown("pytest"), "`pytest`")


if __name__ == "__main__":
    unittest.main()
