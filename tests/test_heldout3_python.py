"""Python: flake8 configured in pyproject or tox.ini, mypy overrides that turn strict
on for the component's modules, and nox sessions whose commands run in helper functions."""
import unittest

from tests.test_heldout_h3 import CI, checks, comp
from tests.test_runners_tools import checks_of, run

FLAGS = ("disallow_any_generics", "disallow_subclassing_any", "disallow_untyped_calls", "disallow_untyped_defs",
         "disallow_incomplete_defs", "check_untyped_defs", "disallow_untyped_decorators", "warn_unused_ignores",
         "warn_return_any", "strict_equality", "extra_checks")  # the per-module ones: warn_redundant_casts is global


class Flake8ConfigTest(unittest.TestCase):
    def test_every_flake8_config_location(self):
        for name, text in (("pyproject.toml", "[tool.flake8]\nmax-line-length = 99\n"),
                           ("tox.ini", "[tox]\n[flake8]\nmax-line-length = 99\n"),
                           ("setup.cfg", "[flake8]\nmax-line-length = 99\n"), (".flake8", "[flake8]\n")):
            got = checks({name: text, "pkg/a.py": "x\n"}, comp("**"))
            self.assertEqual(got["l2.linter_configured"][0], "pass", name)

    def test_tox_ini_without_a_flake8_section_is_no_linter(self):
        got = checks({"tox.ini": "[tox]\nenvlist = py3\n", "pkg/a.py": "x\n"}, comp("**"))
        self.assertEqual(got["l2.linter_configured"][0], "fail")

    def test_flake8p_in_ci_runs_flake8(self):
        files = {"pyproject.toml": "[tool.flake8]\n", "pkg/a.py": "x\n",
                 ".github/workflows/ci.yml": CI + "      - run: flake8p ./pkg/\n"}
        self.assertEqual(checks(files, comp("**"))["l2.linter_in_ci"][0], "pass")


def mypy(*overrides):
    return "[tool.mypy]\nmypy_path = \"./lib/\"\n" + "".join(
        f"[[tool.mypy.overrides]]\nmodule = [{', '.join(repr(m) for m in mods)}]\n{body}\n" for mods, body in overrides)


class StrictOverrideTest(unittest.TestCase):
    def strict(self, pyproject, component=None):
        files = {"pyproject.toml": pyproject, "lib/pkg/__init__.py": "", "lib/pkg/core.py": "x\n", "test/t.py": "x\n"}
        return checks(files, component or comp("lib/**"))["l2.typechecker_strict"]

    def test_override_with_strict_true_covering_the_component(self):
        got = self.strict(mypy((["pkg.*"], "strict = true\nwarn_unused_ignores = true")))
        self.assertEqual(got[0], "pass")
        self.assertIn("pkg.*", got[1])

    def test_override_turning_on_every_per_module_flag(self):
        body = "\n".join(f"{f} = true" for f in FLAGS) + "\nimplicit_reexport = false"
        self.assertEqual(self.strict(mypy((["pkg.*"], body)))[0], "pass")
        missing = "\n".join(f"{f} = true" for f in FLAGS[1:]) + "\nimplicit_reexport = false"
        self.assertEqual(self.strict(mypy((["pkg.*"], missing)))[0], "fail")

    def test_override_not_covering_every_file_is_not_strict(self):
        self.assertEqual(self.strict(mypy((["pkg.core"], "strict = true")))[0], "fail")
        self.assertEqual(self.strict(mypy((["pkg.*"], "strict = true")), comp("**"))[0], "fail")  # test/t.py

    def test_a_more_specific_relaxing_override_still_wins(self):
        got = self.strict(mypy((["pkg.*"], "strict = true"), (["pkg.core"], "disallow_untyped_defs = false")))
        self.assertEqual(got[0], "fail")

    def test_mypy_ini_section(self):
        ini = "[mypy]\n[mypy-pkg.*]\nstrict = True\n"
        files = {"mypy.ini": ini, "setup.py": "", "lib/pkg/__init__.py": "", "lib/pkg/core.py": "x\n"}
        self.assertEqual(checks(files, comp("lib/**"))["l2.typechecker_strict"][0], "pass")


NOXFILE = '''import nox

def _tests(session, db):
    cmd = ["python", "-m", "pytest"]
    cmd.extend(["--db", db])
    session.run(*cmd)

@nox.session(name="github-cext")
def github_cext(session):
    _tests(session, "sqlite")

@nox.session(name="github-nocext")
def github_nocext(session):
    _tests(session, "sqlite")

@nox.session(name="pep8")
def pep8(session):
    for cmd in ["flake8p ./src/", "black --check ./src/"]:
        session.run(*cmd.split())

@nox.session(name="docs")
@nox.parametrize("fmt", ["html", "pdf"])
def docs(session, fmt):
    session.run("sphinx-build", "docs", "out")
'''
PY = {"pyproject.toml": "[tool.flake8]\n[tool.mypy]\n", "noxfile.py": NOXFILE, "src/a.py": "x = 1\n",
      "src/test_a.py": "def test_a():\n    pass\n"}
PYC = {"name": "py", "stack": "python", "paths": ["src/**"], "kind": "unclassified"}


class NoxTest(unittest.TestCase):
    def verify(self, command):
        files = {**PY, ".github/workflows/ci.yml": CI + f"      - run: pip list\n      - run: {command}\n"}
        return checks_of(run(files, [PYC]), "py")["l3.verify_in_ci"]["result"]

    def test_a_session_reaching_pytest_through_a_helper_runs_the_tests(self):
        self.assertEqual(self.verify("nox -v -s github-${{ matrix.build }} -- -x"), "pass")
        self.assertEqual(self.verify("nox -s github-cext"), "pass")

    def test_posargs_after_the_double_dash_scope_the_run(self):
        nox = 'import nox\n@nox.session\ndef test(session):\n    session.run("pytest", *session.posargs)\n'
        files = {**PY, "noxfile.py": nox, "tools/b.py": "x\n",
                 ".github/workflows/ci.yml": CI + "      - run: pip list\n      - run: nox -s test -- src/ -x\n"}
        result = run(files, [PYC, {**PYC, "name": "tools", "paths": ["tools/**"]}])
        self.assertEqual(checks_of(result, "py")["l3.verify_in_ci"]["result"], "pass")
        self.assertNotEqual(checks_of(result, "tools")["l3.verify_in_ci"]["result"], "pass")
        # an `||` inside `${{ }}` cuts the command before its `--`: the posargs are not known
        files[".github/workflows/ci.yml"] = CI + "      - run: pip list\n      - run: nox -s test-${{ a || b }} -- src/\n"
        result = run(files, [PYC, {**PYC, "name": "tools", "paths": ["tools/**"]}])
        self.assertNotEqual(checks_of(result, "tools")["l3.verify_in_ci"]["result"], "pass")

    def test_a_session_not_running_pytest_is_not_the_tests(self):
        # the session is read through nox, and sphinx-build is a command the closed world cannot read
        self.assertEqual(self.verify("nox -s docs"), "unknown")

    def test_a_session_running_flake8p_runs_the_linter(self):
        for command, want in (("nox -s pep8", "pass"), ("nox -s \"docs(fmt='html')\"", "fail")):
            files = {**PY, ".github/workflows/ci.yml": CI + f"      - run: {command}\n"}
            self.assertEqual(checks(files, comp("src/**"))["l2.linter_in_ci"][0], want, command)


if __name__ == "__main__":
    unittest.main()
