"""A gate credits only what it really covers: path-filtered and partial test runs, `|| true`, install hooks,
forwarding scripts, linters that need no config, commands that cannot type-check."""
import unittest

from slopdr import adapters
from slopdr.check import list_files
from tests.helpers import make_repo

DEV = {"tool/pyproject.toml": "[project]\nname = 't'\n", "tool/src/t/a.py": "x = 1\n",
       **{f"tool/tests/test_{n}.py": "def test_x(): pass\n" for n in "abcde"}}


def gate(files, paths=("tool/**",)):
    repo = make_repo(files)
    listed = list_files(repo)
    comp = {"name": "c", "stack": "python", "paths": list(paths)}
    owned = adapters.owned_files(listed, comp)
    return adapters.test_gate(adapters.ci_runs(repo, listed, comp, owned), owned, listed)


def wf(cmd, on="on: [push, pull_request]\n"):
    return {".github/workflows/ci.yml": on + f"jobs:\n  a:\n    runs-on: x\n    steps:\n      - run: {cmd}\n"}


FILTERED = "on:\n  pull_request:\n    paths:\n      - 'tool/src/**'\n      - 'tool/tests/test_a.py'\n"


class TestFileListScopeTest(unittest.TestCase):
    def test_path_filtered_one_file_is_no_suite(self):
        # a path-filtered guard workflow runs 1 of the component's 5 test files
        self.assertIsNone(gate({**DEV, **wf("uv run pytest tool/tests/test_a.py -n 0", FILTERED)}))

    def test_path_filtered_whole_suite_counts(self):
        self.assertIsNotNone(gate({**DEV, **wf("uv run pytest tool/tests", FILTERED)}))

    def test_unfiltered_file_list_is_partial(self):
        # an explicit list on every push runs, but only part of the suite: said, not hidden
        got = gate({**DEV, **wf("python -m pytest tool/tests/test_a.py tool/tests/test_b.py -q")})
        self.assertIsNotNone(got)
        self.assertIn("2 of 5 test files", got)

    def test_a_path_the_file_list_lacks_still_narrows(self):
        got = gate({**DEV, **wf("python -m pytest tool/tests/test_a.py tool/tests/gone/test_z.py -q")})
        self.assertIn("1 of 5 test files", got)

    def test_whole_suite_says_nothing_more(self):
        got = gate({**DEV, **wf("pytest")})
        self.assertNotIn("test files", got)



class NeverFailsTest(unittest.TestCase):
    """A step whose and-or list ends in `|| true` exits 0 whatever runs before it: no gate."""
    def lint(self, cmd):
        from tests.test_heldout_h3 import CI, checks, comp
        return checks({"pyproject.toml": "[tool.ruff]\n", "pkg/a.py": "x = 1\n",
                       ".github/workflows/ci.yml": CI + f"      - run: {cmd}\n"}, comp("pkg/**"))["l2.linter_in_ci"][0]

    def test_or_true_is_no_gate(self):
        self.assertNotEqual(self.lint("ruff check . || true"), "pass")
        self.assertNotEqual(self.lint("ruff check . || echo lint failed"), "pass")

    def test_a_real_fallback_still_fails(self):
        self.assertEqual(self.lint("ruff check . || (echo lint failed && exit 1)"), "pass")
        self.assertEqual(self.lint("ruff check . || { echo lint failed; exit 1; }"), "pass")

    def test_only_the_same_list(self):
        self.assertEqual(self.lint("'ruff check .; cp a b || true'"), "pass")

    def test_precedence_bug_drops_the_guard(self):
        # `grep || true | cut > f`: when grep matches, its output never reaches the file the next line tests
        self.assertEqual(adapters.split_commands("git diff | grep '^M' || true | cut -f2 > f", pipes=False),
                         ["true # git diff | grep '^M'", "true | cut -f2 > f"])



TSCONFIG = '{"compilerOptions": {"strict": true}, "include": ["src"]}'
LIFECYCLE = {"package.json": '{"name": "root", "private": true}', "pnpm-workspace.yaml": "packages:\n  - 'packages/*'\n",
             "packages/data/package.json": '{"name": "@x/data", "scripts": {"prepare": "pnpm run build:decl", '
                                           '"build:decl": "tsc --project tsconfig.decl.json"}}',
             "packages/data/tsconfig.json": TSCONFIG, "packages/data/tsconfig.decl.json": TSCONFIG,
             "packages/data/src/a.ts": "export const a = 1;\n"}


class InstallLifecycleTest(unittest.TestCase):
    """`pnpm install` runs each workspace package's prepare/postinstall, which may run tsc."""
    def typecheck(self, cmd, files=LIFECYCLE):
        from tests.test_heldout_h3 import CI, checks, comp
        return checks({**files, ".github/workflows/ci.yml": CI + f"      - run: {cmd}\n"},
                      comp("packages/data/**", stack="typescript"), stack="typescript")["l2.typechecker_in_ci"][0]

    def test_prepare_runs_tsc(self):
        self.assertEqual(self.typecheck("pnpm install --frozen-lockfile"), "pass")
        self.assertEqual(self.typecheck("pnpm i"), "pass")

    def test_postinstall_too(self):
        files = {**LIFECYCLE, "packages/data/package.json": '{"name": "@x/data", "scripts": {"postinstall": '
                                                            '"vite build && tsc --emitDeclarationOnly"}}'}
        self.assertEqual(self.typecheck("pnpm install", files), "pass")

    def test_allow_js_alone_type_checks_no_javascript(self):
        # codemirror-lang-graphql: plain JS with allowJs and no checkJs: tsc reports no type error in it
        js = '{"compilerOptions": {"strict": true, "allowJs": true}, "include": ["src"]}'
        files = {**{k: v for k, v in LIFECYCLE.items() if not k.endswith(".ts")}, "packages/data/src/a.js": "x\n",
                 "packages/data/tsconfig.decl.json": js, "packages/data/tsconfig.json": js}
        self.assertNotEqual(self.typecheck("pnpm install", files), "pass")
        checked = js.replace('"allowJs"', '"checkJs"')
        files = {**files, "packages/data/tsconfig.decl.json": checked, "packages/data/tsconfig.json": checked}
        self.assertEqual(self.typecheck("pnpm install", files), "pass")

    def test_ignore_scripts_runs_none(self):
        self.assertNotEqual(self.typecheck("pnpm install --ignore-scripts"), "pass")

    def test_adding_a_package_is_no_install_run(self):
        self.assertNotEqual(self.typecheck("pnpm add left-pad"), "pass")



FORWARDER = """import { spawnSync } from "node:child_process";
export function runner() {
  const ua = /^pnpm\\/(\\d+)/u.exec(process.env.npm_config_user_agent ?? "");
  return { command: "pnpm", args: [] };
}
const r = runner();
const result = spawnSync(r.command, [...r.args, ...process.argv.slice(2)], { stdio: "inherit" });
process.exitCode = result.status ?? 1;
"""
WRAPPED = {"package.json": '{"name": "root", "private": true, "scripts": {"lint": "node ./scripts/run.mjs -r run lint"}}',
           "pnpm-workspace.yaml": "packages:\n  - 'packages/*'\n", "scripts/run.mjs": FORWARDER,
           "packages/web/package.json": '{"name": "web", "scripts": {"lint": "eslint . && tsc --noEmit"}}',
           "packages/web/eslint.config.js": "export default [{rules: {eqeqeq: 2}}];\n", "packages/web/tsconfig.json": TSCONFIG,
           "packages/web/src/a.ts": "export const a = 1;\n"}


class NodeForwarderTest(unittest.TestCase):
    """`node ./scripts/pnpm-runner.mjs <script>` only forwards its arguments to pnpm."""
    def got(self, cmd, files=WRAPPED):
        from tests.test_heldout_h3 import CI, checks, comp
        got = checks({**files, ".github/workflows/ci.yml": CI + f"      - run: {cmd}\n"},
                     comp("packages/web/**", stack="typescript"), stack="typescript")
        return got["l2.linter_in_ci"][0], got["l2.typechecker_in_ci"][0]

    def test_forwarder_reads_as_pnpm(self):
        self.assertEqual(self.got("node ./scripts/run.mjs lint"), ("pass", "pass"))

    def test_a_script_that_runs_more_is_not_read(self):
        files = {**WRAPPED, "scripts/run.mjs": FORWARDER + 'spawnSync("rm", ["-rf", "x"]);\n'}
        self.assertNotEqual(self.got("node ./scripts/run.mjs lint", files), ("pass", "pass"))

    def test_a_script_for_another_program_is_not_read(self):
        files = {**WRAPPED, "scripts/run.mjs": FORWARDER.replace('"pnpm"', '"yarn"')}
        self.assertNotEqual(self.got("node ./scripts/run.mjs lint", files), ("pass", "pass"))



GO = {"tests/go.mod": "module x\n", "tests/a.go": "package x\n", "tests/a_test.go": "package x\n",
      "tests/Makefile": "lint:\n\tgo vet ./...\n\tgo tool staticcheck ./...\n", "app/b.py": "x = 1\n"}
STEP = "      - run: make lint\n        working-directory: tests\n"


class ConfigFreeLintersTest(unittest.TestCase):
    """`go vet` and staticcheck (through `make lint`), and `ct lint` / `helm lint`, need no config file."""
    def lint(self, files, paths, step=STEP, stack="generic"):
        from tests.test_heldout_h3 import CI, checks, comp
        got = checks({**files, ".github/workflows/ci.yml": CI + step}, comp(paths, stack=stack), stack=stack)
        return got["l2.linter_configured"][0], got["l2.linter_in_ci"][0]

    def test_go_vet_through_make(self):
        self.assertEqual(self.lint(GO, "tests/**"), ("pass", "pass"))

    def test_not_for_a_component_without_go(self):
        self.assertNotEqual(self.lint(GO, "app/**", "      - run: go vet ./...\n", stack="python")[0], "pass")

    def test_chart_linters(self):
        charts = {"charts/a/Chart.yaml": "name: a\n", "charts/a/values.yaml": "x: 1\n", "ct.yaml": "x: 1\n"}
        for step in ("      - run: ct lint --config ct.yaml --charts charts/a\n", "      - run: helm lint charts/a\n"):
            self.assertEqual(self.lint(charts, "charts/**", step), ("pass", "pass"), step)



class NoTypeCheckTest(unittest.TestCase):
    """Commands that cannot type-check do not hold the type check at unknown."""
    def typecheck(self, steps):
        from slopdr import audit
        from tests.test_heldout_h3 import CI
        files = {"pyproject.toml": "[project]\nname = 'p'\n[tool.mypy]\nstrict = true\n", "pkg/a.py": "x = 1\n",
                 "README.md": "x\n", ".github/workflows/ci.yml": CI + steps}
        got = audit.run_audit(make_repo(files), write=False)["components"]
        return next(k["result"] for c in got for k in c["checks"] if k["id"] == "l2.typechecker_in_ci")

    def test_makemigrations_and_coverage_reports_are_decided(self):
        self.assertEqual(self.typecheck("      - run: uv run ./manage.py makemigrations --check --dry-run\n"
                                        "      - run: uv run coverage lcov\n"), "fail")

    def test_coverage_run_is_still_unread(self):
        self.assertEqual(self.typecheck("      - run: coverage run ./tool.py\n"), "unknown")

    def test_markdown_only_super_linter(self):
        step = "      - uses: super-linter/super-linter@v9\n        env:\n          VALIDATE_MARKDOWN: true\n"
        self.assertEqual(self.typecheck(step), "fail")
        self.assertEqual(self.typecheck(step + "          VALIDATE_PYTHON_MYPY: true\n"), "pass")  # super-linter runs mypy
        # a job with no checkout reads no file: the action is opaque only beside a checkout
        self.assertEqual(self.typecheck("      - uses: actions/checkout@v4\n      - uses: super-linter/super-linter@v9\n"),
                         "unknown")


if __name__ == "__main__":
    unittest.main()
