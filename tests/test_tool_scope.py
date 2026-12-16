"""A tool config or CI command found at or above a component counts only for the components it reaches."""
import json
import unittest

from slopdr import adapters, audit
from tests.helpers import make_repo


def checks_of(result, name):
    comp = next(c for c in result["components"] if c["name"] == name)
    return {c["id"]: c for c in comp["checks"]}


def run(files, components):
    cfg = {"version": 1, "components": [dict(c, kind=c.get("kind", "library")) for c in components]}
    return audit.run_audit(make_repo({".slop-dr/config.json": json.dumps(cfg), **files}))


def ci(*commands, extra=""):
    steps = "".join(f"      - run: {c}\n" for c in commands)
    return "on: [push]\njobs:\n  check:\n" + extra + "    steps:\n" + steps


# An invented repository in the trial's shape: a root pyproject whose mypy and import-linter configs name
# packages that only one component holds, and a CI that type-checks src only.
TRIAL = {
    "pyproject.toml": "[project]\nname = 'shop'\n\n[tool.ruff]\nline-length = 100\n\n"
                      "[tool.mypy]\nstrict = true\npackages = [\"kernel\", \"perf\"]\n\n"
                      "[tool.importlinter]\nroot_package = \"kernel\"\n\n"
                      "[[tool.importlinter.contracts]]\nname = \"c\"\ntype = \"forbidden\"\n"
                      "source_modules = [\"kernel.router\"]\nforbidden_modules = [\"kernel.drivers\"]\n",
    "src/kernel/__init__.py": "", "src/kernel/router.py": "x = 1\n", "src/perf/run.py": "x = 1\n",
    "services/gateway/main.py": "x = 1\n", "notebooks/fit.py": "x = 1\n",
    ".github/workflows/ci.yml": ci("ruff check .", "mypy src", "lint-imports"),
}
TRIAL_COMPONENTS = [{"name": "core", "stack": "python", "paths": ["src/**"]},
                    {"name": "gateway", "stack": "python", "paths": ["services/gateway/**"]},
                    {"name": "notebooks", "stack": "python", "paths": ["notebooks/**"]}]


class TrialShapeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = run(TRIAL, TRIAL_COMPONENTS)

    def test_component_inside_the_scope_passes(self):
        got = checks_of(self.result, "core")
        for cid in ("l2.typechecker_configured", "l2.typechecker_in_ci", "l2.typechecker_strict",
                    "l1.boundaries_declared", "l1.boundaries_in_ci", "l2.linter_configured", "l2.linter_in_ci"):
            self.assertEqual(got[cid]["result"], "pass", cid)

    def test_components_outside_the_config_scope_fail(self):
        for name in ("gateway", "notebooks"):
            got = checks_of(self.result, name)
            self.assertEqual(got["l2.typechecker_configured"]["result"], "fail", name)
            self.assertEqual(got["l2.typechecker_configured"]["detail"],
                             "mypy is configured in pyproject.toml for packages kernel, perf, which does not include "
                             "this component's files")
            self.assertEqual(got["l1.boundaries_declared"]["result"], "fail", name)
            self.assertEqual(got["l1.boundaries_declared"]["detail"],
                             "import-linter is configured in pyproject.toml for root_package kernel, which does not "
                             "include this component's files")
            for cid in ("l2.typechecker_in_ci", "l2.typechecker_strict", "l1.boundaries_in_ci"):
                self.assertEqual(got[cid]["result"], "na", (name, cid))
            # an unscoped linter config and `ruff check .` still reach everything
            self.assertEqual(got["l2.linter_configured"]["result"], "pass")
            self.assertEqual(got["l2.linter_in_ci"]["result"], "pass")


class ConfigScopeTest(unittest.TestCase):
    def result_for(self, files, paths, name="app"):
        return checks_of(run(files, [{"name": name, "stack": "python", "paths": paths}]), name)

    def test_unscoped_root_config_reaches_a_nested_component(self):  # the earlier fix
        got = self.result_for({"pyproject.toml": "[tool.mypy]\nstrict = true\n", "src/app/main.py": "x = 1\n",
                               ".github/workflows/ci.yml": ci("mypy .")}, ["src/app/**"])
        self.assertEqual(got["l2.typechecker_configured"]["result"], "pass")
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass")
        self.assertEqual(got["l2.typechecker_strict"]["result"], "pass")

    def test_mypy_files_scope_relative_to_config(self):
        files = {"mypy.ini": "[mypy]\nfiles = lib, tools/gen.py\n", "setup.py": "",
                 "lib/a.py": "x = 1\n", "app/b.py": "x = 1\n"}
        self.assertEqual(self.result_for(files, ["lib/**"])["l2.typechecker_configured"]["result"], "pass")
        got = self.result_for(files, ["app/**"])["l2.typechecker_configured"]
        self.assertEqual(got["detail"], "mypy is configured in mypy.ini for files lib, tools/gen.py, which does not "
                                        "include this component's files")

    def test_mypy_module_names_a_file(self):
        files = {"setup.cfg": "[mypy]\nmodules = pkg.cli\n", "src/pkg/cli.py": "x = 1\n", "other/c.py": "x = 1\n"}
        self.assertEqual(self.result_for(files, ["src/**"])["l2.typechecker_configured"]["result"], "pass")
        self.assertEqual(self.result_for(files, ["other/**"])["l2.typechecker_configured"]["result"], "fail")

    def test_pyright_include(self):
        files = {"pyrightconfig.json": '{"include": ["web/src"]}', "web/src/a.py": "x = 1\n", "jobs/b.py": "x = 1\n",
                 "pyproject.toml": "[project]\nname = 'x'\n"}
        self.assertEqual(self.result_for(files, ["web/**"])["l2.typechecker_configured"]["result"], "pass")
        self.assertEqual(self.result_for(files, ["jobs/**"])["l2.typechecker_configured"]["detail"],
                         "pyright is configured in pyrightconfig.json for include web/src, which does not include "
                         "this component's files")

    def test_importlinter_file_root_packages(self):
        files = {".importlinter": "[importlinter]\nroot_packages =\n    alpha\n    beta\n", "setup.py": "",
                 "alpha/a.py": "x = 1\n", "gamma/g.py": "x = 1\n"}
        self.assertEqual(self.result_for(files, ["alpha/**"])["l1.boundaries_declared"]["result"], "pass")
        self.assertEqual(self.result_for(files, ["gamma/**"])["l1.boundaries_declared"]["detail"],
                         "import-linter is configured in .importlinter for root_packages alpha, beta, which does not "
                         "include this component's files")

    def test_declared_tool_still_counts(self):
        cfg = [{"name": "app", "stack": "python", "paths": ["app/**"], "tools": {"typechecker": "mypy"}}]
        got = checks_of(run({"pyproject.toml": "[tool.mypy]\npackages = ['other']\n", "app/a.py": "x = 1\n"}, cfg),
                        "app")
        self.assertEqual(got["l2.typechecker_configured"]["result"], "pass")


class TypeScriptScopeTest(unittest.TestCase):
    def result_for(self, tsconfig, paths):
        files = {"tsconfig.json": tsconfig, "src/a.ts": "let a = 1\n", "scripts/b.ts": "let b = 1\n",
                 ".github/workflows/ci.yml": ci("npx tsc --noEmit")}
        return checks_of(run(files, [{"name": "app", "stack": "typescript", "paths": paths}]), "app")

    def test_include_reaches_only_its_paths(self):
        tsconfig = '{"include": ["src/**/*"]}'
        self.assertEqual(self.result_for(tsconfig, ["src/**"])["l2.typechecker_configured"]["result"], "pass")
        self.assertIn("tsc is configured in tsconfig.json, but its project (files, include and exclude after "
                      "extends; .js files only with allowJs or checkJs) checks none of the files under scripts",
                      self.result_for(tsconfig, ["scripts/**"])["l2.typechecker_configured"]["detail"])

    def test_files_list(self):
        got = self.result_for('{"files": ["src/a.ts"]}', ["scripts/**"])
        self.assertEqual(got["l2.typechecker_configured"]["result"], "fail")

    def test_no_include_or_references_covers_the_directory(self):
        for tsconfig in ("{}", '{"files": [], "references": [{"path": "./scripts"}]}'):
            got = self.result_for(tsconfig, ["scripts/**"])
            self.assertEqual(got["l2.typechecker_configured"]["result"], "pass", tsconfig)


class CiReachTest(unittest.TestCase):
    def in_ci(self, workflow, paths, extra_files=None, name="app"):
        files = {"pyproject.toml": "[tool.mypy]\nstrict = true\n[tool.ruff]\n", "src/core/a.py": "x = 1\n",
                 "training/t.py": "x = 1\n", "web/api/s.py": "x = 1\n", ".github/workflows/ci.yml": workflow,
                 **(extra_files or {})}
        return checks_of(run(files, [{"name": name, "stack": "python", "paths": paths}]), name)

    def test_path_argument_limits_reach(self):
        wf = ci("uv run mypy --config-file pyproject.toml src")
        self.assertEqual(self.in_ci(wf, ["src/**"])["l2.typechecker_in_ci"]["result"], "pass")
        got = self.in_ci(wf, ["training/**"])["l2.typechecker_in_ci"]
        self.assertEqual(got["result"], "fail")
        self.assertEqual(got["detail"], "CI runs mypy (ci.yml: uv run mypy --config-file pyproject.toml src), which "
                                        "does not reach this component's files")

    def test_ruff_subcommand_and_value_flags_are_not_paths(self):
        wf = ci("ruff check --output-format github training")
        self.assertEqual(self.in_ci(wf, ["training/**"])["l2.linter_in_ci"]["result"], "pass")
        self.assertEqual(self.in_ci(wf, ["src/**"])["l2.linter_in_ci"]["result"], "fail")

    def test_words_that_are_not_paths_are_ignored(self):
        wf = ci("mypy --strict nothing-here")
        self.assertEqual(self.in_ci(wf, ["training/**"])["l2.typechecker_in_ci"]["result"], "pass")

    def test_step_working_directory(self):
        wf = ("on: [push]\njobs:\n  check:\n    steps:\n      - name: types\n        working-directory: web\n"
              "        run: mypy api\n")
        self.assertEqual(self.in_ci(wf, ["web/**"])["l2.typechecker_in_ci"]["result"], "pass")
        self.assertEqual(self.in_ci(wf, ["src/**"])["l2.typechecker_in_ci"]["result"], "fail")

    def test_job_default_working_directory_without_paths(self):
        wf = ci("mypy", extra="    defaults:\n      run:\n        working-directory: training\n")
        self.assertEqual(self.in_ci(wf, ["training/**"])["l2.typechecker_in_ci"]["result"], "pass")
        self.assertEqual(self.in_ci(wf, ["src/**"])["l2.typechecker_in_ci"]["result"], "fail")

    def test_a_make_recipe_is_read_for_its_reach(self):
        wf = ci("make types")
        got = self.in_ci(wf, ["training/**"], {"Makefile": "types:\n\tmypy src\n"})
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "fail")
        got = self.in_ci(wf, ["training/**"], {"Makefile": "types:\n\tmypy training\n"})
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass")

    def test_one_reaching_command_is_enough(self):
        wf = ci("mypy src", "mypy training")
        self.assertEqual(self.in_ci(wf, ["training/**"])["l2.typechecker_in_ci"]["result"], "pass")

    def test_expression_in_arguments_is_credited_unscoped(self):
        wf = ci("mypy ${{ matrix.dir }}")
        self.assertEqual(self.in_ci(wf, ["training/**"])["l2.typechecker_in_ci"]["result"], "pass")


class CommandReachUnitTest(unittest.TestCase):
    FILES = ["src/a.py", "web/x.ts", "web/tsconfig.json", "tsconfig.build.json"]

    def reaches(self, cmd, owned, token, cwd="."):
        return adapters.command_reaches(cmd, cwd, token, owned, self.FILES)

    def test_tsc_project_file_reaches_its_directory(self):
        self.assertTrue(self.reaches("tsc -p tsconfig.build.json", ["src/a.py"], "tsc"))
        self.assertTrue(self.reaches("tsc -p web", ["web/x.ts"], "tsc"))
        self.assertFalse(self.reaches("tsc -p web", ["src/a.py"], "tsc"))

    def test_a_shell_string_is_read_as_its_commands(self):
        # closed world: `bash -c` runs the commands of its string, read like any other
        self.assertFalse(self.reaches('bash -c "mypy web"', ["src/a.py"], "mypy"))
        self.assertTrue(self.reaches('bash -c "mypy web"', ["web/a.py"], "mypy"))
        self.assertFalse(self.reaches('echo mypy web', ["web/a.py"], "mypy"))  # mypy is no command there


class EveryPathRootTest(unittest.TestCase):  # L2
    COMP = [{"name": "tools", "stack": "python", "paths": ["training/**", "scripts/**"]}]

    def test_config_under_a_later_path_is_found(self):
        got = checks_of(run({"training/t.py": "x = 1\n", "scripts/pyproject.toml": "[tool.ruff]\n",
                             "scripts/s.py": "x = 1\n"}, self.COMP), "tools")
        self.assertEqual(got["l2.linter_configured"]["result"], "pass")

    def test_typescript_config_must_be_at_or_above_every_path(self):
        comp = [{"name": "web", "stack": "typescript", "paths": ["docs/**", "web/**"]}]
        got = checks_of(run({"docs/a.ts": "let a = 1\n", "web/tsconfig.json": "{}", "web/b.ts": "let b = 1\n"},
                            comp), "web")
        self.assertEqual(got["l2.typechecker_configured"]["result"], "fail")
        self.assertIn("no tsconfig.json is at or above docs", got["l2.typechecker_configured"]["detail"])
        got = checks_of(run({"docs/a.ts": "let a = 1\n", "web/tsconfig.json": "{}", "web/b.ts": "let b = 1\n",
                             "tsconfig.json": "{}"}, comp), "web")
        self.assertEqual(got["l2.typechecker_configured"]["result"], "pass")

    def test_detail_names_every_root_tried(self):
        got = checks_of(run({"training/t.py": "x = 1\n", "scripts/s.py": "x = 1\n", "setup.py": ""},
                            self.COMP), "tools")
        self.assertEqual(got["l2.linter_configured"]["detail"], "no linter config found at or above training, scripts")
        self.assertEqual(got["l2.typechecker_configured"]["detail"],
                         "no type checker config found at or above training, scripts")


class ReusableWorkflowTest(unittest.TestCase):  # L3
    REUSABLE = "on:\n  workflow_call:\njobs:\n  t:\n    steps:\n      - run: mypy .\n"
    NESTED = "on: [workflow_call]\njobs:\n  inner:\n    uses: ./.github/workflows/types.yml\n"

    def audit(self, caller, extra=None, paths=("src/**",)):
        files = {"pyproject.toml": "[tool.mypy]\n", "src/a.py": "x = 1\n", "web/b.py": "x = 1\n",
                 ".github/workflows/ci.yml": caller, ".github/workflows/types.yml": self.REUSABLE, **(extra or {})}
        return run(files, [{"name": "app", "stack": "python", "paths": list(paths)}])

    def test_called_workflow_counts(self):
        result = self.audit("on: [push]\njobs:\n  call:\n    uses: ./.github/workflows/types.yml\n")
        self.assertEqual(checks_of(result, "app")["l2.typechecker_in_ci"]["result"], "pass")
        self.assertFalse(any("manual or scheduled" in w for w in result["warnings"]))

    def test_called_transitively(self):
        result = self.audit("on: [push]\njobs:\n  call:\n    uses: ./.github/workflows/mid.yml\n",
                            {".github/workflows/mid.yml": self.NESTED})
        self.assertEqual(checks_of(result, "app")["l2.typechecker_in_ci"]["result"], "pass")
        self.assertFalse(any("manual or scheduled" in w for w in result["warnings"]))

    def test_not_called_from_a_counted_job(self):
        for caller in ("on: [push]\njobs:\n  call:\n    if: false\n    uses: ./.github/workflows/types.yml\n",
                       "on: [workflow_dispatch]\njobs:\n  call:\n    uses: ./.github/workflows/types.yml\n"):
            result = self.audit(caller)
            self.assertEqual(checks_of(result, "app")["l2.typechecker_in_ci"]["result"], "fail", caller)
            # a reusable workflow runs when called: it is not manual or scheduled
            self.assertFalse(any("manual or scheduled" in w and "types.yml" in w for w in result["warnings"]))

    def test_counts_for_the_callers_components_only(self):
        caller = ("on:\n  push:\n    paths: ['web/**']\njobs:\n  call:\n"
                  "    uses: ./.github/workflows/types.yml\n")
        self.assertEqual(checks_of(self.audit(caller), "app")["l2.typechecker_in_ci"]["result"], "fail")
        self.assertEqual(checks_of(self.audit(caller, paths=("web/**",)), "app")["l2.typechecker_in_ci"]["result"],
                         "pass")


if __name__ == "__main__":
    unittest.main()


class WorkflowParseCacheTest(unittest.TestCase):
    def test_each_workflow_is_parsed_once_per_content(self):
        files = {f"pkg{i}/a.py": "x = 1\n" for i in range(6)}
        files[".github/workflows/ci.yml"] = ci("ruff check .", "mypy .")
        files["pyproject.toml"] = "[tool.ruff]\n[tool.mypy]\n"
        comps = [{"name": f"p{i}", "stack": "python", "paths": [f"pkg{i}/**"]} for i in range(6)]
        real = adapters.parse_workflow
        calls = []

        def counting(text):
            calls.append(text)
            return real(text)
        adapters._PARSED.clear()
        from unittest import mock
        with mock.patch("slopdr.adapters.ci_files.parse_workflow", counting):
            run(files, comps)
        self.assertEqual(len(calls), 1)


class PreCommitCiTest(unittest.TestCase):
    """pre-commit.ci runs the hooks on every pull request as a GitHub App, not a workflow; its `ci:` section in
    .pre-commit-config.yaml is the sign the repo uses it."""

    CONFIG = ("repos:\n  - repo: https://github.com/astral-sh/ruff-pre-commit\n    hooks:\n"
              "      - id: ruff-check\n")

    def linter_in_ci(self, precommit):
        files = {"pyproject.toml": "[tool.ruff]\n", "app/a.py": "x = 1\n", ".pre-commit-config.yaml": precommit}
        return checks_of(run(files, [{"name": "app", "stack": "python", "paths": ["**"]}]), "app")["l2.linter_in_ci"]

    def test_ci_section_means_pre_commit_ci_runs_the_hooks(self):
        got = self.linter_in_ci("ci:\n  autofix_prs: false\n" + self.CONFIG)
        self.assertEqual(got["result"], "pass")
        self.assertIn("pre-commit.ci", got["detail"])

    def test_without_a_ci_section_the_hooks_may_still_run_there(self):
        self.assertEqual(self.linter_in_ci(self.CONFIG)["result"], "unknown")


class TscBuildModeTest(unittest.TestCase):
    def test_tsc_build_of_one_project_does_not_reach_another(self):
        files = {"a/tsconfig.json": '{"compilerOptions": {"strict": true}}', "a/src/x.ts": "export const x = 1\n",
                 "b/tsconfig.json": '{"compilerOptions": {"strict": true}}', "b/src/y.ts": "export const y = 1\n",
                 ".github/workflows/ci.yml": ci("npx tsc -b a/tsconfig.json")}
        comps = [{"name": "a", "stack": "typescript", "paths": ["a/**"]},
                 {"name": "b", "stack": "typescript", "paths": ["b/**"]}]
        result = run(files, comps)
        self.assertEqual(checks_of(result, "a")["l2.typechecker_in_ci"]["result"], "pass")
        self.assertEqual(checks_of(result, "b")["l2.typechecker_in_ci"]["result"], "fail")


class StrictDetailTest(unittest.TestCase):
    def test_strict_fail_says_which_override_relaxed_it(self):
        files = {"pyproject.toml": "[tool.mypy]\nstrict = true\n\n[[tool.mypy.overrides]]\nmodule = \"app.*\"\n"
                                   "disallow_untyped_defs = false\n",
                 "app/__init__.py": "", "app/a.py": "x = 1\n", ".github/workflows/ci.yml": ci("mypy app")}
        got = checks_of(run(files, [{"name": "app", "stack": "python", "paths": ["app/**"]}]), "app")
        self.assertEqual(got["l2.typechecker_strict"]["result"], "fail")
        self.assertIn("app.*", got["l2.typechecker_strict"]["detail"])


class NestedConfigTest(unittest.TestCase):
    """A hand-written component over several packages, each with its own config below the component's root."""

    def test_configs_below_the_root_make_it_unknown_not_fail(self):
        files = {f"libs/partners/{p}/pyproject.toml": "[tool.ruff]\n[tool.mypy]\nstrict = true\n" for p in "ab"}
        files.update({f"libs/partners/{p}/{p}/x.py": "x = 1\n" for p in "ab"})
        files[".github/workflows/ci.yml"] = ci("ruff check .")
        got = checks_of(run(files, [{"name": "partners", "stack": "python", "paths": ["libs/partners/**"]}]),
                        "partners")
        self.assertEqual(got["l2.typechecker_configured"]["result"], "unknown")
        self.assertIn("libs/partners/a", got["l2.typechecker_configured"]["detail"])
        # ruff runs in CI on the component's files, each package's config read by ruff itself
        self.assertEqual(got["l2.linter_configured"]["result"], "pass")

    def test_no_config_anywhere_still_fails(self):
        files = {"libs/x/x.py": "x = 1\n", ".github/workflows/ci.yml": ci("echo hi")}
        got = checks_of(run(files, [{"name": "x", "stack": "python", "paths": ["libs/**"]}]), "x")
        self.assertEqual(got["l2.linter_configured"]["result"], "fail")

    def test_typescript_configs_below_the_root_are_unknown(self):
        files = {f"packages/{p}/tsconfig.json": '{"compilerOptions": {"strict": true}}' for p in "ab"}
        files.update({f"packages/{p}/eslint.config.js": "export default [{rules: {eqeqeq: 2}}]\n" for p in "ab"})
        files.update({f"packages/{p}/src/x.ts": "export const x = 1\n" for p in "ab"})
        files[".github/workflows/ci.yml"] = ci("echo hi")
        got = checks_of(run(files, [{"name": "pk", "stack": "typescript", "paths": ["packages/**"]}]), "pk")
        self.assertEqual(got["l2.linter_configured"]["result"], "unknown")
        self.assertEqual(got["l2.typechecker_configured"]["result"], "unknown")
