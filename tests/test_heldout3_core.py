"""Core rules and CI reading."""
import json
import unittest

from slopdr import adapters, audit, config
from tests.helpers import make_repo


def job(*commands, extra=""):
    return "on: [push, pull_request]\njobs:\n  j:\n    runs-on: x\n" + extra + "    steps:\n" + "".join(
        f"      - run: {c}\n" for c in commands)


def checks(files, name="root", comps=None):
    files = dict(files)
    if comps:
        files[".slop-dr/config.json"] = json.dumps({"version": 1, "components": comps})
    result = audit.run_audit(make_repo(files), write=False)
    comp = next(c for c in result["components"] if c["name"] == name)
    return {c["id"]: c for c in comp["checks"]}


class LinterRunInCiTest(unittest.TestCase):
    """A1: a known linter or type checker CI runs on the component's files counts as configured."""

    def test_a_linter_and_type_checker_ci_runs_count_as_configured(self):
        got = checks({"pyproject.toml": "[project]\nname = 'a'\n", "a.py": "x = 1\n",
                      ".github/workflows/ci.yml": job("ruff check .", "mypy a.py")})
        self.assertEqual(got["l2.linter_configured"]["result"], "pass")
        self.assertEqual(got["l2.linter_configured"]["detail"],
                         "ruff runs in CI on this component's files (ci.yml); no config file found")
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass")
        self.assertEqual(got["l2.typechecker_configured"]["result"], "pass")
        self.assertIn("mypy runs in CI on this component's files (ci.yml)", got["l2.typechecker_configured"]["detail"])
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass")
        # strict needs config
        self.assertEqual(got["l2.typechecker_strict"]["result"], "fail")

    def test_the_stack_adapters_config_wins(self):
        got = checks({"pyproject.toml": "[tool.ruff]\n", "a.py": "x = 1\n",
                      ".github/workflows/ci.yml": job("flake8 .")})
        self.assertEqual(got["l2.linter_configured"]["result"], "pass")
        self.assertNotIn("no config file found", got["l2.linter_configured"]["detail"])

    def test_a_run_that_does_not_reach_the_component_does_not_count(self):
        comps = [{"name": "a", "paths": ["a/**"], "stack": "python", "kind": "unclassified"},
                 {"name": "b", "paths": ["b/**"], "stack": "python", "kind": "unclassified"}]
        files = {"a/x.py": "x = 1\n", "b/y.py": "y = 1\n", ".github/workflows/ci.yml": job("ruff check b")}
        self.assertEqual(checks(files, "a", comps)["l2.linter_configured"]["result"], "fail")
        self.assertEqual(checks(files, "b", comps)["l2.linter_configured"]["result"], "pass")

    def test_wrappers_echoes_and_formatters_do_not_count(self):
        for cmd in ("echo ruff check .", "ruff --version", "ruff format --check .", "pip install ruff mypy"):
            got = checks({"pyproject.toml": "[project]\nname = 'a'\n", "a.py": "x = 1\n",
                          ".github/workflows/ci.yml": job(cmd)})
            self.assertEqual(got["l2.linter_configured"]["result"], "fail", cmd)
            self.assertEqual(got["l2.typechecker_configured"]["result"], "fail", cmd)

    def test_a_tool_config_the_stack_did_not_credit_wins(self):
        # Biome's own config leaves the package out: biome running in CI does not lint it
        files = {"package.json": "{}", "biome.json": '{"files": {"ignore": ["pkg/**"]}}',
                 "pkg/a.ts": "export const a = 1\n", "src/b.ts": "export const b = 1\n",
                 ".github/workflows/ci.yml": job("npx biome check .")}
        comps = [{"name": "pkg", "paths": ["pkg/**"], "stack": "typescript", "kind": "unclassified"},
                 {"name": "root", "paths": ["src/**"], "stack": "typescript", "kind": "unclassified"}]
        self.assertEqual(checks(files, "pkg", comps)["l2.linter_configured"]["result"], "fail")
        self.assertEqual(checks(files, "root", comps)["l2.linter_configured"]["result"], "pass")

    def test_a_workflow_that_never_gates_does_not_count(self):
        got = checks({"pyproject.toml": "[project]\nname = 'a'\n", "a.py": "x = 1\n",
                      ".github/workflows/ci.yml": job("ruff check .").replace("[push, pull_request]",
                                                                              "workflow_dispatch")})
        self.assertEqual(got["l2.linter_configured"]["result"], "fail")


PY = {"pyproject.toml": "[tool.ruff]\n[tool.mypy]\nstrict = true\n", "a.py": "x = 1\n"}
CALLEE = "on:\n  workflow_call:\n    inputs:\n      x:\n        type: string\njobs:\n  m:\n    runs-on: x\n" \
         "    steps:\n      - uses: {prefix}.github/actions/setup\n      - run: poetry run mypy\n"
ACTION = "name: setup\nruns:\n  using: composite\n  steps:\n    - run: pip install poetry\n      shell: bash\n" \
         "    - run: poetry install\n      shell: bash\n"


def caller(prefix):
    return ("on: [push, pull_request]\njobs:\n  t:\n    uses: " + prefix + ".github/workflows/.matrix.yaml\n"
            "    with:\n      x: y\n")


class ReusableWorkflowTest(unittest.TestCase):
    """A2, A3: a local reusable workflow runs with its caller's triggers; local composite actions are read."""

    def test_a_called_workflow_counts_with_either_spelling(self):
        for prefix in ("./", "$/"):
            files = {**PY, ".github/workflows/tests.yaml": caller(prefix),
                     ".github/workflows/.matrix.yaml": CALLEE.format(prefix=prefix),
                     ".github/actions/setup/action.yml": ACTION}
            result = audit.run_audit(make_repo(files), write=False)
            got = {c["id"]: c for c in result["components"][0]["checks"]}
            self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass", prefix)
            self.assertIn(".matrix.yaml", got["l2.typechecker_in_ci"]["detail"], prefix)
            # the composite action is read: nothing is left that the audit cannot read
            self.assertEqual(got["l2.linter_in_ci"]["result"], "fail", prefix)
            self.assertFalse(any("manual or scheduled" in w for w in result["warnings"]), prefix)

    def test_an_uncalled_reusable_workflow_is_not_called_manual(self):
        files = {**PY, ".github/workflows/.matrix.yaml": CALLEE.format(prefix="./"),
                 ".github/actions/setup/action.yml": ACTION}
        result = audit.run_audit(make_repo(files), write=False)
        self.assertFalse(any("manual or scheduled" in w for w in result["warnings"]))
        got = {c["id"]: c for c in result["components"][0]["checks"]}
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "fail")


class ClosedWorldClosesTest(unittest.TestCase):
    """A4: commands that cannot run a check leave the closed world closed, so a missing tool fails."""

    def result(self, *commands, **files):
        got = checks({**PY, **{k.replace("__", "/").replace("_dot_", "."): v for k, v in files.items()},
                      ".github/workflows/ci.yml": job(*commands)})
        return got["l2.typechecker_in_ci"]

    def test_harmless_commands_fail_not_unknown(self):
        heredoc = "|\n          python3 - <<'PY'\n          import os\n          print(os.environ['X'])\n          PY"
        got = self.result("ruff check .", "platform=${{ matrix.platform.arch }}", "flags=(--a --b)",
                          "docker buildx imagetools inspect x", "uv pip compile r.txt -o r.lock", "pip list",
                          "npx prettier --write .", "python -m build .", "node scripts/a.mjs", "npx vite build",
                          heredoc, scripts__a_dot_mjs="import { readFileSync } from 'node:fs';\n", package_dot_json="{}")
        self.assertEqual(got["result"], "fail", got["detail"])

    def test_a_script_that_can_start_a_program_stays_unknown(self):
        for cmd, files in (("node a.mjs", {"a_dot_mjs": "import { execSync } from 'node:child_process';\n"}),
                           ("node a.mjs", {"a_dot_mjs": "import x from './lib.mjs';\n"}),
                           ("python a.py", {"a_dot_py": "import subprocess\nsubprocess.run(cmd)\n"}),
                           ("python a.py", {"a_dot_py": "import mylib\n", "mylib_dot_py": "x = 1\n"}),
                           ("node missing.mjs", {}),
                           ("|\n          python3 - <<'EOF'\n          import subprocess\n          subprocess.run(cmd)\n          EOF", {}),
                           ("npx vite build", {"package_dot_json": '{"devDependencies": {"vite-plugin-checker": "1"}}'})):
            self.assertEqual(self.result(cmd, **files)["result"], "unknown", cmd)


class ReachTest(unittest.TestCase):
    """A workflow expression is one word; pytest and tsc projects reach only what they name."""

    def test_an_expression_or_is_not_the_shells(self):
        self.assertEqual(adapters.split_commands("nox -s t-${{ a.key || a }} -- tests/unit"),
                         ["nox -s t-${{ a.key || a }} -- tests/unit"])

    def test_pytest_reaches_its_path_arguments(self):
        comps = [{"name": n, "paths": [f"{n}/**"], "stack": "python", "kind": "unclassified"} for n in ("a", "b")]
        files = {**PY, "a/test_x.py": "def test(): pass\n", "b/test_y.py": "def test(): pass\n"}
        for cmd, a, b in (("pytest a", "pass", "fail"), ("python -m pytest -k x a/test_x.py::test", "pass", "fail"),
                          ("pytest", "pass", "pass"), ("pytest --cov b a", "pass", "fail")):
            f = {**files, ".github/workflows/ci.yml": job(cmd)}
            self.assertEqual(checks(f, "a", comps)["l3.verify_in_ci"]["result"], a, cmd)
            self.assertEqual(checks(f, "b", comps)["l3.verify_in_ci"]["result"], b, cmd)

    def test_a_tsc_project_reaches_its_include(self):
        comps = [{"name": n, "paths": [f"{n}/**"], "stack": "typescript", "kind": "unclassified"} for n in ("app", "docs")]
        files = {"package.json": "{}", "tsconfig.base.json": '{"compilerOptions": {"strict": true}, "include": ["app"]}',
                 "tsconfig.json": '{"extends": "./tsconfig.base.json"}',
                 "app/a.ts": "export const a = 1\n", "docs/b.ts": "export const b = 1\n"}
        for cmd in ("tsc --noEmit", "tsc -p .", "tsc -p tsconfig.json"):
            f = {**files, ".github/workflows/ci.yml": job(cmd)}
            self.assertEqual(checks(f, "app", comps)["l2.typechecker_in_ci"]["result"], "pass", cmd)
            self.assertNotEqual(checks(f, "docs", comps)["l2.typechecker_in_ci"]["result"], "pass", cmd)


class DraftingDocsAndFixturesTest(unittest.TestCase):
    """A6: a Sphinx tree is docs; a package's own `fixtures` module is source."""

    @staticmethod
    def drafted(files):
        repo = make_repo(files)
        audit.run_audit(repo)
        cfg = config.load_config(repo)
        return {c["name"]: c["paths"] for c in cfg["components"]}, cfg["exclude"]

    def test_a_sphinx_tree_is_never_a_component(self):
        files = {"pyproject.toml": "", **{f"lib/pkg/m{i}.py": "x\n" for i in range(5)}, "lib/pkg/__init__.py": "",
                 "doc/build/conf.py": "extensions = ['sphinx.ext.autodoc']\n", "doc/build/index.rst": "Hi\n",
                 "doc/build/orm/a.rst": "A\n", "doc/build/Makefile": "x:\n"}
        comps, exclude = self.drafted(files)
        self.assertFalse(any(g.startswith("doc") for paths in comps.values() for g in paths), comps)
        self.assertIn("doc/**", exclude)

    def test_a_conf_py_beside_other_code_stays_code(self):
        files = {"pyproject.toml": "", "tools/conf.py": "sphinx = 1\n", "tools/run.py": "x\n", "tools/a.rst": "A\n",
                 **{f"pkg/m{i}.py": "x\n" for i in range(5)}}
        self.assertNotIn("tools/**", self.drafted(files)[1])

    def test_fixtures_in_a_package_are_source_but_test_fixtures_are_not(self):
        files = {"pyproject.toml": "", "lib/pkg/__init__.py": "", "lib/pkg/testing/__init__.py": "",
                 "lib/pkg/testing/fixtures/__init__.py": "", "lib/pkg/testing/fixtures/orm.py": "x\n",
                 **{f"lib/pkg/m{i}.py": "x\n" for i in range(5)},
                 "tests/__init__.py": "", "tests/fixtures/__init__.py": "", "tests/fixtures/data.py": "x\n"}
        exclude = self.drafted(files)[1]
        self.assertNotIn("lib/pkg/testing/fixtures/**", exclude)
        self.assertIn("tests/fixtures/**", exclude)




class CiOnlyStrictTest(unittest.TestCase):
    def strict(self, cmd):
        import json

        from slopdr import audit
        from tests.helpers import make_repo
        wf = f"on: [push, pull_request]\njobs:\n  t:\n    runs-on: x\n    steps:\n      - run: {cmd}\n"
        repo = make_repo({"pyproject.toml": "[project]\nname = 'x'\n", "src/a.py": "x = 1\n",
                          ".github/workflows/ci.yml": wf, ".slop-dr/config.json": json.dumps(
                              {"version": 1, "reviewed": True,
                               "components": [{"name": "root", "stack": "python", "paths": ["**"]}]})})
        checks = audit.run_audit(repo, write=False)["components"][0]["checks"]
        return next(k for k in checks if k["id"] == "l2.typechecker_strict")

    def test_a_ci_only_type_checker_run_with_strict_is_strict(self):
        k = self.strict("mypy --strict src")
        self.assertEqual(k["result"], "pass", k)
        self.assertIn("--strict", k["detail"])

    def test_without_the_flag_it_is_not(self):
        self.assertEqual(self.strict("mypy src")["result"], "fail")

    def test_the_flag_after_a_double_dash_is_not_mypys(self):
        self.assertEqual(self.strict("mypy src -- --strict")["result"], "fail")


if __name__ == "__main__":
    unittest.main()
