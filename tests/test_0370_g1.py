"""Suppressions and checker reach (slopdr/bite_suppress.py). Invented repos only."""
import json
import unittest

from slopdr import audit
from tests.helpers import make_repo

WF = ".github/workflows/ci.yml"


def ci(*commands):
    return ("on: [pull_request]\njobs:\n  check:\n    runs-on: ubuntu-latest\n    steps:\n"
            + "".join(f"      - run: {c}\n" for c in commands))


def py_repo(files, stack="python"):
    cfg = {"version": 1, "components": [{"name": "app", "stack": stack, "kind": "library", "paths": ["**"]}]}
    return make_repo({".slop-dr/config.json": json.dumps(cfg), **files})


def findings(files, kind=None, stack="python"):
    got = audit.run_audit(py_repo(files, stack), write=False)["findings"]
    return [f for f in got if kind is None or f["kind"] == kind]


PYPROJECT = '[project]\nname = "shop"\nversion = "1"\n\n[tool.ruff.lint]\nselect = ["E", "F"]\n'
NQ = "# " + "noqa"  # spelt apart: this repo's own suppression scan reads the source
NOQA_SRC = (f"import os  {NQ}: F401\n"
            f"try:\n    pass\nexcept Exception:  {NQ}: BLE001\n    pass\n"
            f"x = eval('1')  {NQ}: S307\ny = eval('2')  {NQ}: S307\n")
TI = "# " + "type: ignore"


class DeadNoqaTest(unittest.TestCase):
    def test_codes_of_families_ruff_does_not_select(self):
        got = findings({"pyproject.toml": PYPROJECT, "shop/a.py": NOQA_SRC, WF: ci("ruff check .")}, "dead_suppression")
        self.assertEqual(len(got), 1, got)
        self.assertIn("3 `noqa` comments name 2 rule families nothing runs (S 2, BLE 1)", got[0]["text"])
        self.assertIn("RUF100", got[0]["text"])
        self.assertEqual(got[0]["evidence"], "shop/a.py:4")

    def test_selected_family_is_live(self):
        cfg = PYPROJECT.replace('["E", "F"]', '["E", "F", "S", "BLE"]')
        self.assertEqual(findings({"pyproject.toml": cfg, "shop/a.py": NOQA_SRC, WF: ci("ruff check .")},
                                  "dead_suppression"), [])

    def test_command_line_select_is_live(self):
        self.assertEqual(findings({"pyproject.toml": PYPROJECT, "shop/a.py": NOQA_SRC,
                                   WF: ci("ruff check --extend-select S,BLE .")}, "dead_suppression"), [])

    def test_ignored_code_is_dead(self):
        cfg = PYPROJECT.replace('["E", "F"]', '["E", "F", "S", "BLE"]\nignore = ["S307"]')
        got = findings({"pyproject.toml": cfg, "shop/a.py": NOQA_SRC, WF: ci("ruff check .")}, "dead_suppression")
        self.assertIn("2 `noqa` comments name 1 rule family nothing runs (S 2)", got[0]["text"])

    def test_shorter_ignore_of_another_family_keeps_it_live(self):
        cfg = PYPROJECT.replace('["E", "F"]', '["ALL"]\nignore = ["D", "B"]')
        self.assertEqual(findings({"pyproject.toml": cfg, "shop/a.py": NOQA_SRC, WF: ci("ruff check .")},
                                  "dead_suppression"), [])

    def test_flake8_without_select_says_nothing(self):
        files = {"pyproject.toml": '[project]\nname = "shop"\n', "setup.cfg": "[flake8]\nmax-line-length = 100\n",
                 "shop/a.py": NOQA_SRC, WF: ci("flake8 shop")}
        self.assertEqual(findings(files, "dead_suppression"), [])

    def test_no_linter_at_all(self):
        files = {"pyproject.toml": '[project]\nname = "shop"\n', "shop/a.py": NOQA_SRC, WF: ci("pytest")}
        got = findings(files, "dead_suppression")
        self.assertIn("4 `noqa` comments name 3 rule families", got[0]["text"])

    def test_inherited_ruff_config_is_not_judged(self):
        cfg = '[tool.ruff]\nextend = "../base.toml"\n'
        self.assertEqual(findings({"pyproject.toml": cfg, "shop/a.py": NOQA_SRC, WF: ci("ruff check .")},
                                  "dead_suppression"), [])

    def test_bare_count_is_out_of_the_default_report(self):
        src = "".join(f"v{i} = 1  {TI}\n" for i in range(5))
        repo = py_repo({"pyproject.toml": PYPROJECT, "shop/a.py": src, WF: ci("ruff check .")})
        result = audit.run_audit(repo, write=False)
        self.assertTrue(any(f["kind"] == "suppressions" for f in result["findings"]))
        self.assertNotIn("5 suppression comments", audit.dry_run(repo))
        self.assertIn("5 suppression comments", audit.dry_run(repo, full=True))


class TypeIgnoreUnderPyrightTest(unittest.TestCase):
    SRC = f"a: int = 'x'  {TI}[assignment]\nb: int = 'y'  {TI}[assignment]\n"

    def test_pyright_only(self):
        got = findings({"pyproject.toml": '[project]\nname = "shop"\n[tool.pyright]\n', "shop/a.py": self.SRC,
                        WF: ci("pyright")}, "dead_suppression")
        self.assertEqual(len(got), 1, got)
        self.assertIn("2 `type: ignore[...]` comments name a code", got[0]["text"])

    def test_mypy_also_runs(self):
        self.assertEqual(findings({"pyproject.toml": '[project]\nname = "shop"\n', "shop/a.py": self.SRC,
                                   WF: ci("pyright", "mypy shop")}, "dead_suppression"), [])

    def test_type_ignore_comments_off(self):
        self.assertEqual(findings({"pyrightconfig.json": '{"enableTypeIgnoreComments": false}', "shop/a.py": self.SRC,
                                   "pyproject.toml": '[project]\nname = "shop"\n', WF: ci("pyright")},
                                  "dead_suppression"), [])


class DeadEslintDisableTest(unittest.TestCase):
    def files(self, rc):
        return {"package.json": json.dumps({"name": "web", "scripts": {"lint": "eslint ."},
                                            "devDependencies": {"eslint": "8"}}),
                ".eslintrc.json": rc, "src/a.ts": "// eslint-disable-next-line no-console\nconsole.log(1)\n",
                WF: ci("npm run lint")}

    def test_rule_not_on(self):
        got = findings(self.files('{"rules": {"eqeqeq": "error"}}'), "dead_suppression", "typescript")
        self.assertEqual(len(got), 1, got)
        self.assertIn("1 `eslint-disable` comment name only rules", got[0]["text"])

    def test_extends_is_not_read(self):
        self.assertEqual(findings(self.files('{"extends": ["eslint:recommended"]}'), "dead_suppression",
                                  "typescript"), [])

    def test_rule_on(self):
        self.assertEqual(findings(self.files('{"rules": {"no-console": ["warn"]}}'), "dead_suppression",
                                  "typescript"), [])


class CheckerReachTest(unittest.TestCase):
    def files(self, cmd):
        return {"pyproject.toml": '[project]\nname = "shop"\n', **{f"shop/m{i}.py": "x = 1\n" for i in range(4)},
                "shop/sub/n.py": "x = 1\n", **{f"tests/test_{i}.py": "def test_a():\n    pass\n" for i in range(3)},
                "scripts/run.py": "x = 1\n", WF: ci(cmd, "pytest")}

    def test_folders_left_out(self):
        got = findings(self.files("mypy shop"), "checker_reach")
        self.assertEqual(len(got), 1, got)
        # scripts/ holds one file: too small to name
        self.assertIn("mypy in CI checks 1 of 2 Python folders; unchecked: tests/ (3 files)", got[0]["text"])

    def test_everything_reached(self):
        self.assertEqual(findings(self.files("mypy ."), "checker_reach"), [])


class RunnerStrictnessTest(unittest.TestCase):
    def test_pytest_loose_xfail(self):
        files = {"pyproject.toml": '[project]\nname = "shop"\n[tool.pytest.ini_options]\naddopts = "-ra"\n',
                 "shop/a.py": "x = 1\n",
                 "tests/test_a.py": "import pytest\n\n@pytest.mark.xfail\ndef test_a():\n    assert 0\n",
                 WF: ci("pytest")}
        got = findings(files, "runner_strictness")
        self.assertEqual(len(got), 1, got)
        self.assertIn("1 pytest `xfail` mark stays green", got[0]["text"])
        self.assertEqual(got[0]["evidence"], "tests/test_a.py:3")

    def test_pytest_strict(self):
        files = {"pyproject.toml": '[project]\nname = "shop"\n[tool.pytest.ini_options]\nxfail_strict = true\n'
                                   'addopts = "--strict-markers"\n', "shop/a.py": "x = 1\n",
                 "tests/test_a.py": "import pytest\n\n@pytest.mark.xfail\n@pytest.mark.slow\ndef test_a():\n"
                                    "    assert 0\n\n@pytest.mark.xfail(\n    reason='x', strict=False)\n"
                                    "def test_b():\n    assert 0\n", WF: ci("pytest")}
        self.assertEqual(findings(files, "runner_strictness"), [])
        files["pyproject.toml"] = '[project]\nname = "shop"\n'
        got = findings(files, "runner_strictness")
        self.assertIn("1 pytest `xfail` mark", got[0]["text"])  # the one saying strict=False is meant

    def js(self, scripts, extra=None):
        return {"package.json": json.dumps({"name": "web", "scripts": scripts,
                                            "devDependencies": {"jest": "29", "@playwright/test": "1"}}),
                "src/a.ts": "export const a = 1\n", "src/a.test.ts": "test('a', () => {})\n",
                WF: ci("npm test"), **(extra or {})}

    def test_pass_with_no_tests(self):
        got = findings(self.js({"test": "jest --passWithNoTests"}), "runner_strictness", "typescript")
        self.assertTrue(any("--passWithNoTests" in f["text"] for f in got), got)

    def test_misspelt_jest_key(self):
        cfg = "module.exports = {\n  testEnvironment: 'node',\n  setupFilesAfterEach: ['./s.ts'],\n" \
              "  coverageThreshold: { global: { lines: 80 } },\n}\n"
        got = findings(self.js({"test": "jest"}, {"jest.config.js": cfg}), "runner_strictness", "typescript")
        self.assertEqual(len(got), 1, got)
        self.assertIn("`setupFilesAfterEach` (did you mean `setupFilesAfterEnv`?)", got[0]["text"])
        self.assertEqual(got[0]["evidence"], "jest.config.js:3")

    def test_playwright_without_forbid_only(self):
        cfg = "export default { testDir: 'e2e' }\n"
        got = findings(self.js({"test": "playwright test"}, {"playwright.config.ts": cfg}), "runner_strictness",
                       "typescript")
        self.assertTrue(any("forbidOnly" in f["text"] for f in got), got)
        cfg = "export default { testDir: 'e2e', forbidOnly: !!process.env.CI }\n"
        self.assertEqual(findings(self.js({"test": "playwright test"}, {"playwright.config.ts": cfg}),
                                  "runner_strictness", "typescript"), [])


class CannotFailTest(unittest.TestCase):
    def test_skip_on_failure_branch(self):
        # The guarded call is the project's own code (an import from `shop`, its `shop` script)
        test = ("import subprocess\nimport pytest\nfrom shop import run\n"
                "def test_a():\n    try:\n        run()\n    except Exception:\n        pytest.skip('broken')\n\n"
                "def test_b():\n    r = subprocess.run(['shop'])\n    if r.returncode != 0:\n        pytest.skip('x')\n\n"
                "def test_c():\n    try:\n        import numpy\n    except Exception:\n        pytest.skip('no numpy')\n\n"
                "def test_d(p):\n    try:\n        p.symlink_to('x')\n    except OSError:\n        pytest.skip('no links')\n")
        got = findings({"pyproject.toml": '[project]\nname = "shop"\n[project.scripts]\nshop = "shop.a:main"\n', "shop/a.py": "x = 1\n",
                        "tests/test_a.py": test, WF: ci("pytest")}, "cannot_fail")
        self.assertEqual(len(got), 1, got)
        self.assertIn("2 test skips run where the code under test failed", got[0]["text"])
        self.assertEqual(got[0]["evidence"], "tests/test_a.py:8")

    PYPROJECT = ('[project]\nname = "shop"\ndependencies = ["requests"]\n'
                 '[project.optional-dependencies]\nplot = ["matplotlib>=3"]\ntest = ["pytest"]\n')
    TEST = "import pytest\nplt = pytest.importorskip('matplotlib.pyplot')\n\ndef test_a():\n    pass\n"

    LOCK = ('version = 1\n[[package]]\nname = "shop"\ndependencies = [{ name = "requests" }]\n'
            '[package.optional-dependencies]\nplot = [{ name = "matplotlib" }]\n'
            '[[package]]\nname = "requests"\ndependencies = [{ name = "urllib3" }]\n')

    def test_extra_never_installed(self):
        files = {"pyproject.toml": self.PYPROJECT, "shop/a.py": "x = 1\n", "tests/test_plot.py": self.TEST,
                 WF: ci("pip install -e .[test]", "pytest")}
        self.assertEqual(findings(files, "cannot_fail"), [])  # no lock: what the dependencies pull in is unknown
        got = findings({**files, "uv.lock": self.LOCK}, "cannot_fail")
        self.assertEqual(len(got), 1, got)
        self.assertIn("1 test file skip in CI because the `plot` extra is never installed", got[0]["text"])
        pulled = self.LOCK.replace('[{ name = "urllib3" }]', '[{ name = "urllib3" }, { name = "matplotlib" }]')
        self.assertEqual(findings({**files, "uv.lock": pulled}, "cannot_fail"), [])  # requests pulls it in

    def test_extra_installed(self):
        for line in ("pip install -e .[test,plot]", "uv sync --extra plot", "uv sync --all-extras"):
            self.assertEqual(findings({"pyproject.toml": self.PYPROJECT, "shop/a.py": "x = 1\n",
                                       "tests/test_plot.py": self.TEST, "uv.lock": self.LOCK,
                                       WF: ci(line, "pytest")}, "cannot_fail"), [],
                             line)


if __name__ == "__main__":
    unittest.main()
