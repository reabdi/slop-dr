"""CI reading."""
import json
import unittest

from tests.test_0240_ci import TS_COMPS, ts_pkg
from tests.test_closed_world import checks

ROOT = {"package.json": json.dumps({"name": "repo", "private": True, "scripts": {"test": "vitest"}}),
        "pnpm-workspace.yaml": "packages:\n  - packages/*\n", **ts_pkg("alpha"), **ts_pkg("beta")}


def project_matrix(values, project="@x/${{ matrix.package }}"):
    return ("on: [push, pull_request]\njobs:\n  test:\n    runs-on: x\n    strategy:\n      matrix:\n"
            f"        package: {values}\n    steps:\n      - run: pnpm install\n"
            f"      - run: pnpm test --coverage --project {project}\n")


class MatrixProjectTest(unittest.TestCase):
    """A vitest --project fed from a job output reaches no package for certain."""

    def test_a_project_from_a_job_output_is_unknown(self):
        files = {**ROOT, ".github/workflows/ci.yml": project_matrix("${{ fromJSON(needs.changed.outputs.packages) }}")}
        for name in ("alpha", "beta"):
            self.assertEqual(checks(files, name, TS_COMPS)["l3.verify_in_ci"]["result"], "unknown")

    def test_a_plain_run_still_reaches_every_package(self):
        files = {**ROOT, ".github/workflows/ci.yml": project_matrix("[a]").replace(
            " --project @x/${{ matrix.package }}", "")}
        for name in ("alpha", "beta"):
            self.assertEqual(checks(files, name, TS_COMPS)["l3.verify_in_ci"]["result"], "pass")


TOX_INI = ("[tox]\nenvlist = py, qa\n\n[testenv]\ncommands = pytest {posargs}\n\n"
           "[testenv:qa]\ncommands = pre-commit run --all-files\n")


class ToxScopeTest(unittest.TestCase):
    """`tox -e a,b` runs only the envs it names, also after `--parallel-live`."""

    def setUp(self):
        from slopdr import adapters
        from slopdr.check import list_files
        from tests.helpers import make_repo
        self.adapters = adapters
        self.repo = make_repo({"tox.ini": TOX_INI})
        self.listed = frozenset(list_files(self.repo))

    def test_parallel_live_takes_no_value(self):
        self.assertEqual(self.adapters.task_runs(self.repo, self.listed, "tox --parallel-live -e py", None),
                         [("pytest", None)])

    def test_a_folded_env_value_is_read_whole(self):
        lines = ["    env:", "      TOXENV: >-", "        py${{ matrix.v }}", "      OTHER: x"]
        self.assertEqual(self.adapters._env_map(lines, 0), {"TOXENV": "py${{ matrix.v }}", "OTHER": "x"})


XTASK_MAIN = '''use clap::Parser;
mod lint;

#[derive(Parser)]
enum Command {
    /// Lint the code
    #[command(visible_alias = "l")]
    Lint(Lint),
    Format,
}

fn main() {
    match Command::parse() {
        Command::Lint(task) => task.run(),
        Command::Format => format(),
    }
}

fn format() {
    run_cargo(vec!["fmt", "--all"]);
}

fn run_cargo(args: Vec<&str>) {
    duct::cmd("cargo", args).run().unwrap();
}
'''
XTASK_LINT = '''pub struct Lint;

impl Lint {
    pub fn run(self) {
        let mut command = vec!["clippy"];
        command.extend(vec!["--workspace", "--all-targets"]);
        crate::run_cargo(command);
    }
}
'''
CARGO_REPO = {"Cargo.toml": '[workspace]\nmembers = ["core", "xtask"]\n',
              ".cargo/config.toml": '[alias]\nxtask = "run --package xtask --"\n',
              "core/Cargo.toml": '[package]\nname = "core"\n', "core/src/lib.rs": "pub fn f() {}\n",
              "xtask/Cargo.toml": '[package]\nname = "xtask"\n', "xtask/src/main.rs": XTASK_MAIN,
              "xtask/src/lint.rs": XTASK_LINT}


class CargoAliasTest(unittest.TestCase):
    """A cargo alias is followed; an xtask crate's source is read for what each task runs."""

    def setUp(self):
        from slopdr import adapters
        from slopdr.check import list_files
        from tests.helpers import make_repo
        self.adapters = adapters
        self.repo = make_repo(CARGO_REPO)
        self.listed = frozenset(list_files(self.repo))

    def runs(self, cmd):
        return self.adapters.task_runs(self.repo, self.listed, cmd, None)

    def test_an_xtask_task_runs_what_its_source_runs(self):
        self.assertEqual(self.runs("cargo xtask lint"), [("cargo clippy --workspace --all-targets", None)])
        self.assertEqual(self.runs("cargo xtask l"), [("cargo clippy --workspace --all-targets", None)])
        self.assertEqual(self.runs("cargo xtask format --check"), [("cargo fmt --all", None)])

    def test_an_unknown_task_or_no_alias_is_not_read(self):
        self.assertIsNone(self.runs("cargo xtask release"))
        self.assertIsNone(self.runs("cargo clippy"))

    def test_the_linter_runs_through_the_alias(self):
        comps = [{"name": "core", "paths": ["core/**"], "stack": "generic"}]
        for task, want in (("lint", True), ("format --check", False)):
            files = {**CARGO_REPO, ".github/workflows/ci.yml": "on: [push, pull_request]\njobs:\n  ci:\n"
                     f"    runs-on: x\n    steps:\n      - run: cargo xtask {task}\n"}
            self.assertEqual(checks(files, "core", comps)["l2.linter_in_ci"]["result"] == "pass", want)


class CatchAllMakeRuleTest(unittest.TestCase):
    """A `%:` or `.DEFAULT:` rule runs for a target with no rule of its own."""

    def runs(self, makefile, cmd):
        from slopdr import adapters
        from slopdr.check import list_files
        from tests.helpers import make_repo
        repo = make_repo({"Makefile": makefile})
        return adapters.task_runs(repo, frozenset(list_files(repo)), cmd, None)

    def test_a_match_anything_rule_gets_the_whole_name_as_stem(self):
        mk = "RUN := go run build.go\n\ndocs:\n\tmkdocs build\n\n%:\n\t$(RUN) $* --x\n"
        self.assertEqual(self.runs(mk, "make vet"), [("go run build.go vet --x", None)])
        self.assertEqual(self.runs(mk, "make docs"), [("mkdocs build", None)])
        self.assertEqual(self.runs(mk, "make"), [("mkdocs build", None)])

    def test_a_default_rule_runs_with_the_target_name(self):
        mk = ".DEFAULT:\n\t./run.sh $@\n"
        self.assertEqual(self.runs(mk, "make lint"), [("./run.sh lint", None)])


class TestRunnersTest(unittest.TestCase):
    """ava, virtue, cargo llvm-cov, vitest typecheck, cargo fmt."""

    def gate(self, files, cmd, paths=("**",)):
        from slopdr import adapters
        from slopdr.check import list_files
        from tests.helpers import make_repo
        from tests.test_0220_run_scope import wf
        repo = make_repo({**files, **wf(cmd)})
        listed = list_files(repo)
        comp = {"name": "c", "stack": "generic", "paths": list(paths)}
        owned = adapters.owned_files(listed, comp)
        return adapters.test_gate(adapters.ci_runs(repo, listed, comp, owned), owned, listed)

    def test_ava_and_virtue_run_tests(self):
        js = {"package.json": "{}", "src/a.js": "export const a = 1;\n", "test/a.js": "test('x', t => t.pass());\n"}
        self.assertEqual(self.gate(js, "npx ava 'test/**'"), "ci.yml: ava")
        py = {"pkg/__init__.py": "", "pkg/tests/test_a.py": "import unittest\n"}
        self.assertEqual(self.gate(py, "virtue pkg"), "ci.yml: virtue")
        self.assertEqual(self.gate(py, "coverage run -m virtue pkg"), "ci.yml: virtue")

    def test_cargo_llvm_cov_runs_tests_but_not_its_report(self):
        rs = {"Cargo.toml": '[package]\nname = "a"\n', "src/lib.rs": "#[test]\nfn t() {}\n"}
        self.assertEqual(self.gate(rs, "cargo llvm-cov --workspace --no-report"), "ci.yml: cargo llvm-cov")
        self.assertIsNone(self.gate(rs, "cargo llvm-cov report --lcov"))

    def test_a_vitest_typecheck_project_type_checks(self):
        from slopdr import adapters
        from tests.helpers import make_repo
        conf = ("export default defineConfig({ test: { projects: [\n  { test: { name: 'unit' } },\n"
                "  { test: { name: 'types', typecheck: { enabled: true, checker: 'tsc' } } },\n] } })\n")
        repo = make_repo({"vitest.config.ts": conf})
        listed = frozenset(["vitest.config.ts"])
        tc = adapters._vitest_typechecks
        self.assertTrue(tc(repo, listed, ["vitest"], None))
        self.assertTrue(tc(repo, listed, ["vitest", "--project=types"], None))
        self.assertFalse(tc(repo, listed, ["vitest", "--project", "unit"], None))
        self.assertFalse(tc(make_repo({"vitest.config.ts": "export default {}\n"}), listed, ["vitest"], None))
        self.assertTrue(tc(repo, frozenset(), ["vitest", "--typecheck"], None))
        # with `projects`, the root's own typecheck option reaches no project (zod)
        root = "export default { test: { projects: ['packages/*'], typecheck: { enabled: true } } }\n"
        self.assertFalse(tc(make_repo({"vitest.config.ts": root}), listed, ["vitest"], None))

    def test_cargo_fmt_runs_no_check(self):
        from slopdr import adapters
        self.assertTrue(adapters._inert(["cargo", "fmt", "--", "--check"]))


class GolangciTypeCheckTest(unittest.TestCase):
    """golangci-lint type-checks the Go packages it lints."""

    def test_a_golangci_lint_run_is_a_type_check(self):
        go = {"go.mod": "module x\n\ngo 1.22\n", "a.go": "package x\n", "a_test.go": "package x\n"}
        comps = [{"name": "root", "paths": ["**"], "stack": "go"}]
        for step, want in (("uses: golangci/golangci-lint-action@v9", True), ("run: echo hi", False)):
            files = {**go, ".github/workflows/ci.yml": "on: [push, pull_request]\njobs:\n  a:\n    runs-on: x\n"
                     f"    steps:\n      - {step}\n"}
            got = checks(files, "root", comps)["l2.typechecker_in_ci"]["result"]
            self.assertEqual(got == "pass", want, got)


if __name__ == "__main__":
    unittest.main()
