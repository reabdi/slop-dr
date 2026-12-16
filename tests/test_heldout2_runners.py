"""prek, a continue-on-error step whose failure a later step re-raises, task runners
(mise, tox, nub, make recipes that cd, workspace fan-out) followed to the commands they run, a job's working
directory, the order of opaque commands, components with no test files, and the in-CI remedy."""
import json
import unittest

from slopdr import adapters
from slopdr.check import list_files
from tests.helpers import make_repo
from tests.test_runners_tools import checks_of, pkg, run

PY = {"pyproject.toml": "[tool.ruff]\n[tool.mypy]\nstrict = true\n", "src/a.py": "x = 1\n"}
PYC = {"name": "py", "stack": "python", "paths": ["src/**"], "kind": "unclassified"}
WEB = {"name": "web", "stack": "typescript", "paths": ["web/**"], "kind": "unclassified"}
HOOKS = ("repos:\n  - repo: https://github.com/astral-sh/ruff-pre-commit\n    rev: v0.6.0\n    hooks:\n"
         "      - id: ruff\n")


def wf(steps: str, on: str = "[push]") -> str:
    return f"on: {on}\njobs:\n  check:\n    runs-on: x\n    steps:\n" + steps


def runs_of(files: dict, component: dict) -> list[tuple[str, str, str | None]]:
    repo = make_repo(files, git=False)
    every = list_files(repo)
    return adapters.ci_runs(repo, every, component, adapters.owned_files(every, component))


class PrekTest(unittest.TestCase):
    def test_prek_runs_the_pre_commit_hooks(self):
        for step in ("      - run: uv run prek run --all-files\n", "      - run: uvx prek run --from-ref x --to-ref y\n",
                     "      - uses: j178/prek-action@v1\n"):
            got = checks_of(run({**PY, ".pre-commit-config.yaml": HOOKS, ".github/workflows/ci.yml": wf(step)},
                                [PYC]), "py")
            self.assertEqual(got["l2.linter_in_ci"]["result"], "pass", step)

    def test_prek_action_that_only_installs_runs_nothing(self):
        step = "      - uses: j178/prek-action@v1\n        with:\n          install-only: true\n"
        got = checks_of(run({**PY, ".pre-commit-config.yaml": HOOKS, ".github/workflows/ci.yml": wf(step)}, [PYC]), "py")
        # no workflow runs the hooks: only pre-commit.ci might, which the repository does not show
        self.assertEqual(got["l2.linter_in_ci"]["result"], "unknown")
        self.assertIn("pre-commit.ci", got["l2.linter_in_ci"]["detail"])


class ReraisedTest(unittest.TestCase):
    STEP = "      - id: lint\n        run: ruff check .\n        continue-on-error: true\n"

    def test_a_later_step_failing_on_its_outcome_makes_it_a_gate(self):
        for cond in ("steps.lint.outcome == 'failure'", "${{ steps.lint.outcome != 'success' }}"):
            text = wf(self.STEP + "      - run: echo fixing\n"
                      f"      - name: fail\n        if: {cond}\n        run: exit 1\n")
            parsed = adapters.parse_workflow(text)
            self.assertIn("ruff check .", parsed["commands"], cond)
            self.assertEqual(parsed["continue_on_error"], 0)

    def test_otherwise_it_stays_no_gate(self):
        for later in ("      - if: steps.lint.outcome == 'failure'\n        run: echo it failed\n",  # exits 0
                      "      - if: steps.other.outcome == 'failure'\n        run: exit 1\n",  # another step
                      ""):
            parsed = adapters.parse_workflow(wf(self.STEP + later))
            self.assertNotIn("ruff check .", parsed["commands"], later)
            self.assertEqual(parsed["continue_on_error"], 1)


class MiseTest(unittest.TestCase):
    MISE = ('[tasks.lint]\nrun = "ruff check src"\n\n[tasks.types]\nrun = "mypy --strict src"\ndepends = ["lint"]\n\n'
            '[tasks.ci]\nrun = [{ task = ":types" }, "pytest"]\n')

    def test_tasks_are_followed_to_their_commands(self):
        files = {**PY, "mise.toml": self.MISE, ".github/workflows/ci.yml": wf("      - run: mise run ci\n")}
        cmds = [cmd for _, cmd, _ in runs_of(files, PYC)]
        for want in ("ruff check src", "mypy --strict src", "pytest"):
            self.assertIn(want, cmds)
        got = checks_of(run(files, [PYC]), "py")
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass")
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass")

    def test_a_task_runs_in_its_config_directory(self):
        files = {"ml/pyproject.toml": PY["pyproject.toml"], "ml/a.py": "x = 1\n", "web/a.py": "x = 1\n",
                 "ml/mise.toml": '[tasks.lint]\nrun = "ruff check ."\n',
                 ".github/workflows/ci.yml": wf("      - run: mise //ml:lint\n")}
        self.assertIn(("ci.yml", "ruff check .", "ml"), runs_of(files, {"name": "ml", "paths": ["ml/**"]}))
        files[".github/workflows/ci.yml"] = wf("      - run: mise run lint\n        working-directory: ml\n")
        self.assertIn(("ci.yml", "ruff check .", "ml"), runs_of(files, {"name": "ml", "paths": ["ml/**"]}))

    def test_file_tasks_and_dir(self):
        files = {**PY, "mise-tasks/lint": "#!/bin/bash\nruff check src\n",
                 ".mise.toml": '[tasks.t]\nrun = "pytest"\ndir = "src"\n',
                 ".github/workflows/ci.yml": wf("      - run: mise lint && mise run t\n")}
        got = runs_of(files, PYC)
        self.assertIn(("ci.yml", "ruff check src", None), got)
        self.assertIn(("ci.yml", "pytest", "src"), got)

    def test_a_task_the_audit_cannot_read_stays_unknown_and_names_mise(self):
        files = {**PY, ".github/workflows/ci.yml": wf("      - run: mise run lint\n")}
        got = checks_of(run(files, [PYC]), "py")["l2.linter_in_ci"]
        self.assertEqual(got["result"], "unknown")
        self.assertIn("mise", got["detail"])

    def test_mise_installing_tools_is_inert(self):
        files = {**PY, ".github/workflows/ci.yml": wf("      - run: mise install\n      - run: mise trust\n")}
        self.assertEqual(checks_of(run(files, [PYC]), "py")["l2.linter_in_ci"]["result"], "fail")


class ToxTest(unittest.TestCase):
    INI = ("[tox]\nenvlist = py{311,312}-unit, lint\n\n[testenv]\ncommands =\n    unit: coverage run -m pytest {posargs}\n"
           "    - python -c 'ignored'\n\n[testenv:lint]\ncommands = flake8 src\n")

    def test_plain_tox_runs_the_env_list(self):
        files = {**PY, "src/test_a.py": "x\n", "tox.ini": self.INI, ".github/workflows/ci.yml": wf("      - run: tox\n")}
        cmds = [cmd for _, cmd, _ in runs_of(files, PYC)]
        self.assertIn("coverage run -m pytest", cmds)
        self.assertIn("flake8 src", cmds)
        self.assertNotIn("python -c 'ignored'", cmds)  # its exit code is ignored
        got = checks_of(run(files, [PYC]), "py")
        self.assertEqual(got["l3.verify_in_ci"]["result"], "pass")

    def test_selected_envs_only(self):
        files = {**PY, "tox.ini": self.INI, ".github/workflows/ci.yml": wf("      - run: uv run tox -e lint\n")}
        cmds = [cmd for _, cmd, _ in runs_of(files, PYC)]
        self.assertIn("flake8 src", cmds)
        self.assertNotIn("coverage run -m pytest", cmds)

    def test_pyproject_native_and_legacy(self):
        native = PY["pyproject.toml"] + '[tool.tox]\nenv_list = ["t"]\n[tool.tox.env.t]\ncommands = [["pytest", "-x"]]\n'
        legacy = PY["pyproject.toml"] + '[tool.tox]\nlegacy_tox_ini = """\n[tox]\nenvlist = t\n[testenv]\ncommands = pytest\n"""\n'
        for text, want in ((native, "pytest -x"), (legacy, "pytest")):
            files = {**PY, "pyproject.toml": text, ".github/workflows/ci.yml": wf("      - run: tox\n")}
            self.assertIn(want, [cmd for _, cmd, _ in runs_of(files, PYC)])


class PackageScriptTest(unittest.TestCase):
    TS = WEB

    def test_nub_run_is_a_package_script_run(self):
        files = {"package.json": json.dumps({"packageManager": "nub@0.8.3", "scripts": {"lint": "nub exec --node biome lint ."}}),
                 "biome.json": "{}\n", "web/a.ts": "x\n", ".github/workflows/ci.yml": wf("      - run: nub run lint\n")}
        self.assertIn(("ci.yml", "nub exec --node biome lint .", None), runs_of(files, self.TS))
        self.assertEqual(checks_of(run(files, [self.TS]), "web")["l2.linter_in_ci"]["result"], "pass")

    def test_a_make_recipe_that_cds(self):
        for recipe in ("\tcd web; npm run lint\n", "\tcd web && npm run lint\n"):
            files = {"Makefile": "lint:\n" + recipe, "web/package.json": pkg(lint="eslint src"),
                     "web/eslint.config.js": "export default [{rules: {eqeqeq: 2}}]\n", "web/src/a.ts": "x\n",
                     ".github/workflows/ci.yml": wf("      - run: make lint\n")}
            got = runs_of(files, self.TS)
            self.assertIn(("ci.yml", "npm run lint", "web"), got, recipe)
            self.assertIn(("ci.yml", "eslint src", "web"), got, recipe)
            self.assertEqual(checks_of(run(files, [self.TS]), "web")["l2.linter_in_ci"]["result"], "pass")

    def test_a_cd_in_a_step(self):
        files = {"web/package.json": pkg(lint="eslint src"), "web/src/a.ts": "x\n",
                 ".github/workflows/ci.yml": wf("      - run: cd web && npm run lint\n")}
        self.assertIn(("ci.yml", "eslint src", "web"), runs_of(files, self.TS))

    def test_workspace_fan_out_runs_each_members_script_in_its_directory(self):
        base = {"packages/a/package.json": pkg(name="a", lint="eslint a-src"),
                "packages/b/package.json": pkg(name="b", lint="eslint b-src"),
                "fixtures/c/package.json": pkg(name="c", lint="eslint c-src"),  # not a member
                "packages/a/x.ts": "x\n"}
        layouts = {
            "pnpm -r run lint": {"package.json": pkg(), "pnpm-workspace.yaml": "packages:\n  - 'packages/*'\n"},
            "pnpm --recursive lint": {"package.json": pkg(), "pnpm-workspace.yaml": "packages:\n  - packages/*\n"},
            "npm run lint --workspaces": {"package.json": json.dumps({"workspaces": ["packages/*"]})},
            "npm run lint -ws": {"package.json": json.dumps({"workspaces": ["packages/*"]})},
            "yarn workspaces foreach --all --parallel run lint": {
                "package.json": json.dumps({"workspaces": {"packages": ["packages/*"]}})},
            "lerna run lint --stream": {"package.json": pkg(), "lerna.json": json.dumps({"packages": ["packages/*"]})},
        }
        for cmd, extra in layouts.items():
            got = runs_of({**base, **extra, ".github/workflows/ci.yml": wf(f"      - run: {cmd}\n")},
                          {"name": "a", "paths": ["packages/**"]})
            self.assertIn(("ci.yml", "eslint a-src", "packages/a"), got, cmd)
            self.assertIn(("ci.yml", "eslint b-src", "packages/b"), got, cmd)
            self.assertNotIn(("ci.yml", "eslint c-src", "fixtures/c"), got, cmd)

    def test_a_filter_selects_members(self):
        files = {"package.json": pkg(), "pnpm-workspace.yaml": "packages:\n  - packages/*\n",
                 "packages/a/package.json": pkg(name="@s/a", lint="eslint a-src"),
                 "packages/b/package.json": pkg(name="@s/b", lint="eslint b-src"), "packages/a/x.ts": "x\n",
                 ".github/workflows/ci.yml": wf("      - run: pnpm --filter @s/a run lint\n")}
        cmds = [cmd for _, cmd, _ in runs_of(files, {"name": "a", "paths": ["packages/**"]})]
        self.assertIn("eslint a-src", cmds)
        self.assertNotIn("eslint b-src", cmds)


class WorkingDirectoryTest(unittest.TestCase):
    def test_a_command_in_a_working_directory_reaches_only_that_package(self):
        files = {"package.json": pkg(), "a/package.json": pkg(check="tsc --noEmit"), "a/tsconfig.json": "{}\n",
                 "a/x.ts": "x\n", "b/package.json": pkg(check="tsc --noEmit"), "b/tsconfig.json": "{}\n",
                 "b/x.ts": "x\n",
                 ".github/workflows/ci.yml": wf("      - run: npm run check\n        working-directory: a\n")}
        comps = [{"name": n, "stack": "typescript", "paths": [f"{n}/**"], "kind": "unclassified"} for n in "ab"]
        result = run(files, comps)
        self.assertEqual(checks_of(result, "a")["l2.typechecker_in_ci"]["result"], "pass")
        self.assertEqual(checks_of(result, "b")["l2.typechecker_in_ci"]["result"], "fail")

    def test_reach_of_a_wrapper(self):
        self.assertTrue(adapters.command_reaches("npm run check", "a", "npm run check", ["a/x.ts"], ["a/x.ts"]))
        self.assertFalse(adapters.command_reaches("npm run check", "a", "npm run check", ["b/x.ts"], ["b/x.ts"]))
        self.assertTrue(adapters.command_reaches("pre-commit run", "a", "pre-commit", ["b/x.py"], ["b/x.py"]))


class OpaqueOrderTest(unittest.TestCase):
    def test_commands_that_reach_the_component_come_first(self):
        files = {"web/a.ts": "x\n", "other/b.ts": "x\n",
                 ".github/workflows/a.yml": wf("      - run: frobnicate\n"),
                 ".github/workflows/b.yml": wf("      - run: whatsit other\n      - run: zork web/a.ts\n"
                                               "      - run: blip\n        working-directory: web\n")}
        repo = make_repo(files, git=False)
        every = list_files(repo)
        comp = {"name": "web", "paths": ["web/**"]}
        runs = adapters.ci_runs(repo, every, comp, adapters.owned_files(every, comp))
        got = adapters.opaque_commands(repo, every, runs, adapters.owned_files(every, comp), [])
        self.assertEqual(got[:2], [("b.yml", "zork web/a.ts", 0), ("b.yml", "blip", 0)])
        self.assertEqual(got[-1], ("a.yml", "frobnicate", 2))  # a workflow that touches nothing of it comes last

    def test_shell_noise_is_not_opaque(self):
        steps = ("      - run: |\n          > out.txt\n          for f in *; do [ -s $f ] || continue; done\n"
                 "          curl -fsS https://example.com/install | bash\n          base64 -d > k.jks\n"
                 "          f() { echo hi; }\n          f x\n          pnpm --filter x install --frozen-lockfile\n")
        files = {**PY, ".github/workflows/ci.yml": wf(steps)}
        self.assertEqual(checks_of(run(files, [PYC]), "py")["l2.linter_in_ci"]["result"], "fail")


class TestFilesTest(unittest.TestCase):
    def test_test_files(self):
        self.assertFalse(adapters.test_files(["scripts/release.ts", "scripts/x.mjs"]))
        for f in ("src/a.test.ts", "src/__tests__/a.ts", "test/a.js", "e2e/a.spec.tsx"):
            self.assertTrue(adapters.test_files(["src/a.ts", f]), f)
        self.assertIsNone(adapters.test_files(["a.py", "b.rs"]))  # Python tests often live outside the package

    def test_a_component_with_no_test_files_has_no_suite_in_ci(self):
        files = {"package.json": pkg(test="vitest run"), "scripts/a.ts": "x\n", "src/a.ts": "x\n",
                 "src/a.test.ts": "x\n", ".github/workflows/ci.yml": wf("      - run: npm test\n")}
        comps = [{"name": n, "stack": "typescript", "paths": [f"{n}/**"], "kind": "unclassified"}
                 for n in ("scripts", "src")]
        result = run(files, comps)
        self.assertEqual(checks_of(result, "src")["l3.verify_in_ci"]["result"], "pass")
        self.assertNotEqual(checks_of(result, "scripts")["l3.verify_in_ci"]["result"], "pass")

    def test_vitest_projects_limit_the_run(self):
        files = {"package.json": pkg(test="vitest run"),
                 "vitest.config.ts": 'export default { test: { projects: ["*/vite.config.ts"] } }\n',
                 "a/vite.config.ts": "x\n", "a/x.test.ts": "x\n", "b/vitest.config.ts": "x\n", "b/y.test.ts": "x\n",
                 ".github/workflows/ci.yml": wf("      - run: npm test\n")}
        comps = [{"name": n, "stack": "typescript", "paths": [f"{n}/**"], "kind": "unclassified"} for n in "ab"]
        result = run(files, comps)
        self.assertEqual(checks_of(result, "a")["l3.verify_in_ci"]["result"], "pass")
        self.assertNotEqual(checks_of(result, "b")["l3.verify_in_ci"]["result"], "pass")


ABSENT = {"linter": "ruff", "typechecker": "mypy", "strict": True, "boundaries": False, "banned_api": False,
          "custom_rules": False, "ci_tokens": {"linter": ["ruff"], "typechecker": ["mypy"], "boundary": []}}


class RemedyAndDetailTest(unittest.TestCase):
    def test_an_in_ci_unknown_names_both_routes(self):
        facts = {**ABSENT, "opaque_ci": [("ci.yml", "frob", 0)]}
        got = {c.id: c for c in adapters.standard_checks({"name": "w", "paths": ["**"]}, facts, "")}
        self.assertEqual(got["l2.linter_in_ci"].result, "unknown")
        self.assertEqual(got["l2.linter_in_ci"].remedy, adapters.FOLLOW_REMEDY)
        self.assertIn('"tools"', adapters.FOLLOW_REMEDY)
        self.assertIn('"declared"', adapters.FOLLOW_REMEDY)

    def test_strict_source_names_where_strict_comes_from(self):
        facts = {**ABSENT, "strict_source": "ci.yml: mypy --strict"}
        got = {c.id: c for c in adapters.standard_checks({"name": "w", "paths": ["**"]}, facts, "")}
        self.assertEqual(got["l2.typechecker_strict"].detail, "the type checker runs in strict mode (ci.yml: mypy --strict)")
        got = {c.id: c for c in adapters.standard_checks({"name": "w", "paths": ["**"]}, ABSENT, "")}
        self.assertEqual(got["l2.typechecker_strict"].detail, "the type checker runs in strict mode")


if __name__ == "__main__":
    unittest.main()
