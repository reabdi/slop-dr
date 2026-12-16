"""ty's scope, nox sessions, banned lists outside Ruff (pygrep hooks, Semgrep), and
drafting around vendored code and nested components."""
import unittest

from slopdr import adapters
from slopdr.check import list_files
from tests.helpers import make_repo
from tests.test_drafting import drafted, many

CI = "on: [push]\njobs:\n  a:\n    runs-on: x\n    steps:\n"


def checks(files, component, stack="python"):
    repo = make_repo(files)
    listed = list_files(repo)
    owned = adapters.owned_files(listed, component)
    f = adapters.load_adapters()[stack].module.facts(repo, listed, component, owned)
    return {c.id: (c.result, c.detail) for c in adapters.standard_checks(
        component, f, adapters.ci_text(repo, listed, component, owned), owned, listed,
        adapters.ci_runs(repo, listed, component, owned))}


def comp(*paths, stack="python"):
    return {"name": "c", "stack": stack, "paths": list(paths)}


class TyScopeTest(unittest.TestCase):
    def test_include_limits_the_components_ty_checks(self):
        files = {"pyproject.toml": '[tool.ty.src]\ninclude = ["pkg", "tests/**"]\n', "pkg/a.py": "x\n",
                 "client/b.py": "x\n", "tests/t.py": "x\n"}
        got = checks(files, comp("client/**"))
        self.assertEqual(got["l2.typechecker_configured"][0], "fail")
        self.assertIn("include pkg, tests/**", got["l2.typechecker_configured"][1])
        self.assertEqual(checks(files, comp("pkg/**"))["l2.typechecker_configured"][0], "pass")
        self.assertEqual(checks(files, comp("tests/**"))["l2.typechecker_configured"][0], "pass")

    def test_ty_toml_src_exclude_covering_the_component_counts_as_no_type_checker(self):
        files = {"ty.toml": '[src]\nexclude = ["gen/", "**/build"]\n', "gen/a.py": "x\n", "app/b.py": "x\n",
                 "app/build/c.py": "x\n"}
        got = checks(files, comp("gen/**"))
        self.assertEqual(got["l2.typechecker_configured"][0], "fail")
        self.assertIn("exclude", got["l2.typechecker_configured"][1])
        self.assertEqual(checks(files, comp("app/build/**"))["l2.typechecker_configured"][0], "fail")
        self.assertEqual(checks(files, comp("app/**"))["l2.typechecker_configured"][0], "pass")

    def test_no_src_table_reaches_everything(self):
        files = {"pyproject.toml": "[tool.ty.rules]\n", "client/b.py": "x\n"}
        self.assertEqual(checks(files, comp("client/**"))["l2.typechecker_configured"][0], "pass")


NOXFILE = '''import nox
nox.options.sessions = ["lint"]

@nox.session
def lint(session):
    session.install("mypy")
    session.run("ruff", "check", ".")

@nox.session(python=["3.11", "3.12"])
def test(session):
    session.run("pytest")

@nox.session(name="type-check")
def typecheck(session):
    cmd = ["mypy", "src"]
    session.run(*cmd)

@nox.session
def docs(session):
    session.run("sphinx-build", "docs", "out")
'''


class NoxSessionTest(unittest.TestCase):
    def run_ci(self, command, noxfile=NOXFILE):
        files = {"pyproject.toml": "[tool.ruff]\n[tool.mypy]\n", "noxfile.py": noxfile, "src/a.py": "x\n",
                 ".github/workflows/ci.yml": CI + f"      - run: {command}\n"}
        got = checks(files, comp("**"))
        return got["l2.linter_in_ci"][0], got["l2.typechecker_in_ci"][0]

    def test_named_sessions_credit_only_the_tools_their_bodies_run(self):
        self.assertEqual(self.run_ci("nox -s docs"), ("fail", "fail"))
        self.assertEqual(self.run_ci("python -m nox -s lint docs"), ("pass", "fail"))  # installing mypy is not running it
        self.assertEqual(self.run_ci("nox --session type-check"), ("fail", "pass"))  # a body building its arguments
        self.assertEqual(self.run_ci("nox -e=lint"), ("pass", "fail"))

    def test_parametrized_and_templated_names_select_their_session(self):
        self.assertEqual(self.run_ci("nox -s test-3.12 -- -x"), ("fail", "fail"))
        self.assertEqual(self.run_ci("nox -s type-check-${{ matrix.python }}"), ("fail", "pass"))

    def test_plain_nox_runs_the_default_sessions(self):
        # nox.options.sessions = ["lint"] is what a plain `nox` runs (type-check is not among them)
        self.assertEqual(self.run_ci("nox"), ("pass", "fail"))
        self.assertEqual(self.run_ci("nox", NOXFILE.replace('nox.options.sessions = ["lint"]\n', "")),
                         ("pass", "pass"))

    def test_an_unparseable_noxfile_credits_any_nox_run_as_before(self):
        self.assertEqual(self.run_ci("nox -s docs", noxfile="def broken(:\n    mypy\n"), ("fail", "pass"))

    def test_evidence_names_the_nox_command(self):
        files = {"pyproject.toml": "[tool.mypy]\n", "noxfile.py": NOXFILE, "src/a.py": "x\n",
                 ".github/workflows/ci.yml": CI + "      - run: nox -s docs\n      - run: nox -s type-check\n"}
        # the session's command, read through nox like a make recipe
        self.assertIn("ci.yml: mypy", checks(files, comp("**"))["l2.typechecker_in_ci"][1])


def pygrep(hooks):
    return ("repos:\n  - repo: https://github.com/pre-commit/pygrep-hooks\n    rev: v1.10.0\n    hooks:\n" + hooks)


class PygrepTest(unittest.TestCase):
    def test_a_python_no_hook_is_a_banned_api_list(self):
        files = {".pre-commit-config.yaml": pygrep("      - id: python-no-eval\n      - id: rst-backticks\n"),
                 "src/a.py": "x\n"}
        got = checks(files, comp("**"))
        self.assertEqual(got["l1.banned_api_list"][0], "pass")
        self.assertEqual(got["l2.custom_rules_present"][0], "fail")  # a stock hook is not a project rule

    def test_hooks_that_do_not_ban_a_construct_do_not_count(self):
        files = {".pre-commit-config.yaml": pygrep("      - id: python-use-type-annotations\n"
                                                   "      - id: python-check-blanket-noqa\n"
                                                   "      - id: rst-backticks\n"), "src/a.py": "x\n"}
        self.assertEqual(checks(files, comp("**"))["l1.banned_api_list"][0], "fail")

    def test_a_hook_scoped_away_from_the_component_does_not_count(self):
        files = {".pre-commit-config.yaml": "exclude: '^vendor/'\n" + pygrep(
            "      - id: python-no-log-warn\n        files: ^src/\n"), "src/a.py": "x\n", "tools/b.py": "x\n",
                 "vendor/c.py": "x\n"}
        self.assertEqual(checks(files, comp("src/**"))["l1.banned_api_list"][0], "pass")
        self.assertEqual(checks(files, comp("tools/**"))["l1.banned_api_list"][0], "fail")
        self.assertEqual(checks(files, comp("vendor/**"))["l1.banned_api_list"][0], "fail")

    def test_a_same_named_hook_from_another_repo_does_not_count(self):
        files = {".pre-commit-config.yaml": "repos:\n  - repo: local\n    hooks:\n      - id: python-no-eval\n"
                                            "        entry: echo\n        language: system\n", "src/a.py": "x\n"}
        self.assertEqual(checks(files, comp("**"))["l1.banned_api_list"][0], "fail")


RULES = """rules:
  - id: no-bare-fetch
    languages: [python]
    severity: ERROR
    message: use the safe client
    pattern: httpx.get(...)
    paths:
      include:
        - "/app/net/"
        - "*_utils.py"
      exclude:
        - tests
  - id: shell-rule
    languages:
      - bash
    severity: ERROR
    message: m
    pattern: curl $X
"""


class SemgrepTest(unittest.TestCase):
    def repo_files(self, command, rules_at=".semgrep.yml"):
        return {rules_at: RULES, "app/net/a.py": "x\n", "app/core/b.py": "x\n", "app/core/img_utils.py": "x\n",
                "app/net/tests/t.py": "x\n", "deploy/run.sh": "x\n",
                ".github/workflows/ci.yml": CI + f"      - run: {command}\n"}

    def test_rules_ci_runs_count_where_their_paths_and_languages_reach(self):
        files = self.repo_files("semgrep scan --config .semgrep.yml --error")
        for paths, want in ((["app/net/**"], "pass"), (["app/core/img_utils.py"], "pass"),
                            (["app/core/b.py"], "fail"), (["app/net/tests/**"], "fail")):
            got = checks(files, comp(*paths))
            self.assertEqual((got["l1.banned_api_list"][0], got["l2.custom_rules_present"][0]), (want, want), paths)
        got = checks(files, comp("deploy/**", stack="generic"))
        self.assertEqual((got["l1.banned_api_list"][0], got["l2.custom_rules_present"][0]), ("pass", "pass"))

    def test_rules_ci_does_not_run_do_not_count(self):
        files = self.repo_files("semgrep scan --config p/python")
        self.assertEqual(checks(files, comp("app/net/**"))["l1.banned_api_list"][0], "fail")
        files = self.repo_files("echo semgrep is not run here")
        self.assertEqual(checks(files, comp("app/net/**"))["l1.banned_api_list"][0], "fail")

    def test_a_config_directory_and_the_default_locations(self):
        files = self.repo_files("semgrep ci --config=.semgrep", rules_at=".semgrep/net.yaml")
        self.assertEqual(checks(files, comp("app/net/**"))["l1.banned_api_list"][0], "pass")
        files = self.repo_files("semgrep scan --error", rules_at=".semgrep/net.yml")
        self.assertEqual(checks(files, comp("app/net/**"))["l1.banned_api_list"][0], "pass")
        files = self.repo_files("semgrep -c semgrep.yml", rules_at="semgrep.yml")
        self.assertEqual(checks(files, comp("app/net/**"))["l1.banned_api_list"][0], "pass")


class DraftingH3Test(unittest.TestCase):
    def test_vendored_and_extern_folders_are_excluded(self):
        comps, exclude = drafted({"pyproject.toml": "", **many("src/pkg", ".py"), **many("src/pkg/_vendor/dep", ".py"),
                                  **many("lib/vendored", ".py"), **many("extern/thing", ".py")})
        self.assertEqual(comps, {"root": ("python", ["**"])})
        self.assertEqual(exclude, ["extern/**", "lib/vendored/**", "src/pkg/_vendor/**"])

    def test_a_component_never_contains_another_of_its_stack(self):
        comps, _ = drafted({"pnpm-workspace.yaml": "packages:\n  - 'client/python/gradio_client'\n",
                            "package.json": "{}",
                            "client/python/pyproject.toml": "", **many("client/python/test", ".py"),
                            "client/python/build.py": "x\n",
                            "client/python/gradio_client/package.json": "{}",
                            **many("client/python/gradio_client", ".py"),
                            "app/pyproject.toml": "", **many("app", ".py")})
        self.assertEqual(comps["gradio_client"], ("python", ["client/python/gradio_client/**"]))
        self.assertEqual(comps["client"], ("python", ["client/python/*.py", "client/python/test/**"]))


if __name__ == "__main__":
    unittest.main()
