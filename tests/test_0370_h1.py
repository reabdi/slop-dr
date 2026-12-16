"""Defects the gate found. Skips that probe the environment, extras a container installs, ruff's own
selector rule and per-file ignores, headline lines that name a check and a file, ranking inside group 1, findings
that survive a reviewed config, one no-pull-request reader, files that hold a test, checker reach by the checker's
own config, Oxlint ignores written as a bound array, source-parsing tests named for their subject, and pytest
selections the reach count cannot follow. Invented repos only."""
import json
import re
import unittest
from typing import ClassVar

from slopdr import audit, findings
from slopdr.bite_suppress import _file_ignored, _ruff_live
from slopdr.check import list_files
from tests.helpers import make_repo
from tests.test_0370_g1 import WF, ci
from tests.test_0370_g1 import findings as found
from tests.test_runners_tools import checks_of, run

NQ = "# " + "noqa"  # spelt apart: this repo's own suppression scan reads the source
TI = "# " + "type: ignore"
PY = {"pyproject.toml": "[project]\nname = \"shop\"\nversion = \"1\"\n", "shop/__init__.py": "x = 1\n",
      "shop/cart.py": "def add(a, b):\n    return a + b\n"}
APP = {"name": "app", "stack": "python", "paths": ["**"]}


def wf(on: str, *commands: str) -> str:
    return (f"on: {on}\njobs:\n  j:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/checkout@v4\n"
            + "".join(f"      - run: {c}\n" for c in commands))


def kinds(result, kind):
    return [f for f in result["findings"] if f["kind"] == kind]


class SkipProbeTest(unittest.TestCase):
    """A skip after a failed call counts only when the call is the project's own code."""

    OWN = ("import pytest\nfrom shop.cart import add\n\n"
           "def test_add():\n    try:\n        add(1, 2)\n    except Exception:\n        pytest.skip('flaky')\n")
    PROBES = ("import shutil\nimport subprocess\nimport pytest\nfrom shop.cart import add\n\n"
              "def test_docker():\n    r = subprocess.run(['docker', 'info'])\n    if r.returncode != 0:\n"
              "        pytest.skip('x')\n    assert add(1, 2) == 3\n\n"
              "def test_which():\n    try:\n        shutil.which('git')\n    except Exception:\n        pytest.skip('x')\n\n"
              "@pytest.fixture\ndef svc():\n    try:\n        add(1, 2)\n    except Exception:\n        pytest.skip('x')\n\n"
              "def test_msg():\n    try:\n        add(1, 2)\n    except Exception:\n"
              "        pytest.skip('service not available')\n")

    def test_environment_probes_say_nothing(self):
        self.assertEqual(found({**PY, "tests/test_p.py": self.PROBES, WF: ci("pytest")}, "cannot_fail"), [])

    def test_own_code_in_one_file_is_no_lead(self):
        got = found({**PY, "tests/test_a.py": self.OWN, WF: ci("pytest")}, "cannot_fail")
        self.assertEqual(len(got), 1, got)
        self.assertEqual(got[0]["evidence"], "tests/test_a.py:8")
        self.assertEqual(findings.group(got[0]), 4)
        three = {f"tests/test_{n}.py": self.OWN for n in "abc"}
        got = found({**PY, **three, WF: ci("pytest")}, "cannot_fail")
        self.assertEqual(findings.group(got[0]), 1)


class ExtrasImageTest(unittest.TestCase):
    """An extra a container build file installs is installed; a container CI runs whose build file is not read
    leaves the audit silent."""

    PYPROJECT = ('[project]\nname = "shop"\ndependencies = []\n'
                 '[project.optional-dependencies]\nplot = ["matplotlib>=3"]\n')
    LOCK = 'version = 1\n[[package]]\nname = "shop"\n[package.optional-dependencies]\nplot = [{ name = "matplotlib" }]\n'
    BASE: ClassVar[dict] = {"pyproject.toml": PYPROJECT, "uv.lock": LOCK, "shop/a.py": "x = 1\n",
            "tests/test_plot.py": "import pytest\nplt = pytest.importorskip('matplotlib')\n\ndef test_a():\n    pass\n"}

    def test_the_image_installs_it(self):
        self.assertTrue(found({**self.BASE, WF: ci("pip install -e .", "pytest")}, "cannot_fail"))
        image = {**self.BASE, "Dockerfile": "FROM python:3.12\nRUN uv sync \\\n    --extra plot\n",
                 WF: ci("pip install -e .", "pytest")}
        self.assertEqual(found(image, "cannot_fail"), [])

    def test_an_unread_container_says_nothing(self):
        self.assertEqual(found({**self.BASE, WF: ci("docker build -t x . && docker run x pytest", "pip install -e .",
                                                    "pytest")}, "cannot_fail"), [])


class RuffSelectorTest(unittest.TestCase):
    """A selector selects by ruff's family rule; a code per-file-ignores already ignores is dead too."""

    def test_family_prefixes(self):
        self.assertFalse(_ruff_live("BLE001", ["B"], []))
        self.assertTrue(_ruff_live("B008", ["B"], []))
        self.assertFalse(_ruff_live("EM101", ["E"], []))
        self.assertTrue(_ruff_live("PLC0415", ["PL"], []))
        self.assertTrue(_ruff_live("C901", ["C"], []))
        self.assertFalse(_ruff_live("TD002", ["T"], []))

    def test_per_file_patterns(self):
        self.assertEqual(_file_ignored("tests/a/b.py", {"tests/**": ["E402"]}), ["E402"])
        self.assertEqual(_file_ignored("pkg/__init__.py", {"__init__.py": ["F401"]}), ["F401"])
        self.assertEqual(_file_ignored("src/a.py", {"tests/**": ["E402"]}), [])

    def test_a_noqa_per_file_ignores_covers_is_dead(self):
        cfg = ('[project]\nname = "shop"\n[tool.ruff.lint]\nselect = ["E", "F", "B"]\n'
               '[tool.ruff.lint.per-file-ignores]\n"tests/*" = ["E402"]\n')
        src = f"import os\nimport sys  {NQ}: E402\n"
        live = f"import os\nimport sys  {NQ}: E402\ntry:\n    pass\nexcept Exception:  {NQ}: B902\n    pass\n"
        got = found({"pyproject.toml": cfg, "shop/a.py": live, "tests/test_a.py": src, WF: ci("ruff check .")},
                    "dead_suppression")
        self.assertEqual(len(got), 1, got)
        self.assertIn("1 `noqa` comment names 1 rule family nothing runs (E 1)", got[0]["text"])
        self.assertEqual(got[0]["evidence"], "tests/test_a.py:2")
        bugbear = f"try:\n    pass\nexcept Exception:  {NQ}: BLE001\n    pass\n"
        got = found({"pyproject.toml": cfg, "shop/a.py": bugbear, WF: ci("ruff check .")}, "dead_suppression")
        self.assertIn("(BLE 1)", got[0]["text"])  # `B` selects bugbear, never BLE


HEAD_BAD = re.compile(r": (?:fail|pass|unknown)$|: $")


class HeadlineRenderTest(unittest.TestCase):
    """No headline line is a bare result; a declared result names the check and the file its evidence cites."""

    def result(self):
        r = run({**PY, ".github/workflows/ci.yml": wf("[pull_request]", "pytest")}, [APP])
        evidence = (".github/workflows/ci.yml:6 `pytest` " + "the only lint step runs a syntax check; " * 6).strip()
        r["gaps"].insert(0, {"component": "app, web", "components": ["app", "web"], "id": "l2.linter_in_ci",
                             "layer": 2, "rung": 2, "priority": 8, "remedy": "x", "adoption": False,
                             "detail": f"fail (declared): {evidence} (by agent, 2026-11-28)"})
        r["gaps"].insert(1, {"component": "app", "id": "l2.custom_rules_present", "layer": 2, "rung": 2,
                             "priority": 8, "remedy": "x", "adoption": False, "detail": ""})
        return r

    def test_no_line_is_a_bare_result(self):
        lines = audit._headline(self.result(), None)
        self.assertFalse([ln for ln in lines if HEAD_BAD.search(ln.rstrip())], lines)
        said = "\n".join(lines)
        self.assertIn("app, web: linter in CI fails (declared) (.github/workflows/ci.yml:6)", said)

    def test_a_declared_detail_is_no_tool_name(self):
        repo = make_repo({**PY, ".github/workflows/ci.yml": wf("[pull_request]", "pytest")})
        r = audit.run_audit(repo, write=False)
        checks = {k["id"]: k for c in r["components"] for k in c["checks"]}
        name = r["components"][0]["name"]
        comps = {name: {**APP, "name": name}}
        checks["l2.linter_configured"].update(result="pass", detail="pass (declared): ci.yml:6 `id: ruff` the hooks run")
        r["gaps"] = [{"component": name, "id": "l2.linter_in_ci", "detail": "fail (declared): ci.yml:6 no step lints",
                      "remedy": "x", "layer": 2, "rung": 2, "priority": 8, "adoption": False}]
        got = [f for f in findings._not_in_ci(repo, list_files(repo), comps, r, {}) if "configured" in f["text"]]
        self.assertTrue(got[0]["text"].startswith(f"{name}: ruff is configured but not run in CI (declared: ci.yml:6"),
                        got)
        checks["l2.linter_configured"].update(result="fail")  # nothing configured: the configured gap says it
        self.assertFalse([f for f in findings._not_in_ci(repo, list_files(repo), comps, r, {})
                          if "configured but not run" in f["text"]])


class RankInsideGroupOneTest(unittest.TestCase):
    """Most of a suite never running leads group 1; formatting hooks are group 4; the remedy names a command."""

    def test_reach_outranks_a_repo_wide_hook_item(self):
        hook = {"kind": "not_in_ci", "component": None, "components": [], "headline": "pre-commit hooks run in no CI "
                "workflow", "text": "t", "evidence": ".pre-commit-config.yaml"}
        reach = {"kind": "tests_unreached", "component": "app", "components": ["app"],
                 "headline": "app: 14 of 1240 test files run in CI", "text": "t", "evidence": "tests/a.py"}
        self.assertEqual(findings.rank([hook, reach], {"app": 50, "b": 50})[0], reach)
        few = {**reach, "headline": "app: 30 of 40 test files run in CI"}
        # the code a finding covers first (the hook item is repo-wide), then its count: counts are no one unit
        self.assertEqual(findings.rank([hook, few], {"app": 50, "b": 50})[0], hook)

    def test_formatting_hooks_are_group_five(self):
        hooks = ("repos:\n  - repo: https://github.com/pre-commit/pre-commit-hooks\n    rev: v4.0.0\n    hooks:\n"
                 "      - id: trailing-whitespace\n      - id: end-of-file-fixer\n")
        r = run({**PY, ".pre-commit-config.yaml": hooks, ".github/workflows/ci.yml": wf("[pull_request]", "pytest")},
                [APP])
        got = [f for f in r["findings"] if "pre-commit" in f["headline"]]
        self.assertEqual(len(got), 1, r["findings"])
        self.assertEqual(findings.group(got[0]), 5)  # never a lead (first-user round)

    def test_the_reach_remedy_names_the_command(self):
        files = {**PY, "tests/unit/test_u.py": "def test_u():\n    pass\n",
                 "tests/integration/test_i.py": "def test_i():\n    pass\n",
                 "tests/integration/test_j.py": "def test_j():\n    pass\n",
                 ".github/workflows/ci.yml": wf("[pull_request]", "pytest tests/unit")}
        got = kinds(run(files, [APP]), "tests_unreached")
        self.assertIn("CI runs only `pytest tests/unit` (ci.yml); add a CI step running `pytest tests/integration`",
                      got[0]["text"])


class SurvivesReviewTest(unittest.TestCase):
    """A configured checker no CI step runs, and tests CI never runs, whatever the `tools` entry names; never
    cut by the cap."""

    FILES: ClassVar[dict] = {**PY, "mypy.ini": "[mypy]\nstrict = true\n", ".swiftlint.yml": "disabled_rules: []\n",
             "tests/test_a.py": "def test_a():\n    pass\n", ".github/workflows/ci.yml": wf("[pull_request]", "ruff check .")}

    def heads(self, comp):
        return sorted(f["headline"] for f in run(self.FILES, [comp])["findings"] if f["kind"] == "not_in_ci")

    def test_with_and_without_tools(self):
        plain = self.heads(APP)
        self.assertTrue(any("swiftlint configured but not run in CI" in h for h in plain), plain)
        self.assertTrue(any("never run in CI" in h for h in plain), plain)
        reviewed = self.heads({**APP, "tools": {"linter": "ruff", "typechecker": "pyright"}})
        for head in ("swiftlint configured but not run in CI", "never run in CI"):
            self.assertTrue(any(head in h for h in reviewed), (head, reviewed))

    def test_group_one_is_never_capped(self):
        comps = [{"name": n, "stack": "python", "paths": [f"{n}/**"]} for n in "abcde"]
        files = {".github/workflows/ci.yml": wf("[pull_request]", "ruff check .")}
        for n in "abcde":
            files.update({f"{n}/pyproject.toml": f"[project]\nname = \"{n}\"\n", f"{n}/{n}/__init__.py": "x = 1\n",
                          f"{n}/tests/test_a.py": "def test_a():\n    pass\n"})
        got = [f for f in run(files, comps)["findings"] if "never run in CI" in f["headline"]]
        # One gap across the five components is one line, never cut
        self.assertEqual([(f["components"], findings.count(f)) for f in got], [(list("abcde"), 5)])


class NoPullRequestReaderTest(unittest.TestCase):
    """One reader for the review checks' team shape and gate_after_merge."""

    # Checks on pull_request would say the team uses them; push only here
    FILES: ClassVar[dict] = {**PY, ".github/workflows/ci.yml": wf("[push]", "pytest")}

    def both(self, prose):
        r = run({**self.FILES, "AGENTS.md": prose}, [APP])
        return all(k["result"] == "na" for k in r["review_process"]), bool(kinds(r, "gate_after_merge"))

    def test_forms_agree(self):
        for prose in ("- **Skip the PR workflow** - commit and merge directly to `main`.\n",
                      "Push directly to master when the tests pass.\n", "We work solo: no PRs.\n",
                      "Skip the pull request workflow for docs.\n"):
            self.assertEqual(self.both(prose), (True, True), prose)
        for prose in ("No PRs without a test.\n", "- Never commit directly to main.\n",
                      "Open a pull request for each change.\n"):
            self.assertEqual(self.both(prose), (False, False), prose)


class HoldsTestTest(unittest.TestCase):
    """A file named `test_*.py` that holds no test is no test file."""

    def test_a_script_named_for_a_test(self):
        files = {**PY, "tests/test_a.py": "def test_a():\n    pass\n",
                 "scripts/test_model.py": "import torch\nprint(torch.cuda.is_available())\n",
                 ".github/workflows/ci.yml": wf("[pull_request]", "ruff check .")}
        got = [f for f in run(files, [APP])["findings"] if "never run in CI" in f["headline"]]
        self.assertIn("1 test file,", got[0]["headline"])


class CheckerReachConfigTest(unittest.TestCase):
    """Only files the checker's config reads count."""

    def test_type_ignores_in_excluded_files(self):
        src = "".join(f"x{i} = 1  {TI}[assignment]\n" for i in range(3))
        files = {**PY, "pyrightconfig.json": json.dumps({"exclude": ["legacy"]}), "legacy/old.py": src,
                 "shop/a.py": f"y = 1  {TI}[assignment]\n", WF: ci("pyright")}
        got = [f for f in found(files, "dead_suppression") if "type: ignore" in f["text"]]
        self.assertEqual(len(got), 1, got)
        self.assertIn("1 `type: ignore[...]` comment name", got[0]["text"])
        self.assertIn("3 more sit in files pyright's config leaves out", got[0]["text"])
        self.assertEqual(got[0]["evidence"], "shop/a.py:1")

    def test_folders_the_config_excludes_are_not_named(self):
        helpers = {f"{d}/m{i}.py": "x = 1\n" for d in ("tools", "scripts") for i in range(3)}
        files = {**PY, **helpers, **{f"shop/m{i}.py": "x = 1\n" for i in range(6)},
                 "pyproject.toml": PY["pyproject.toml"] + '[tool.mypy]\nexclude = ["^scripts/"]\n',
                 WF: ci("mypy shop")}
        got = [f for f in found(files) if f["kind"] == "checker_reach"]
        self.assertTrue(got)
        self.assertIn("unchecked: tools/ (3 files)", got[0]["text"])
        self.assertNotIn("scripts/", got[0]["text"])


class OxlintBoundIgnoresTest(unittest.TestCase):
    """A vite-plus `lint` block whose ignorePatterns is a bound array; a `!` pattern takes a folder back."""

    VITE = ('import { defineConfig } from "vite-plus";\nconst ignorePatterns = ["/*", "!/app/"];\n'
            'export default defineConfig({ lint: { ignorePatterns, rules: { "no-console": "error" } } });\n')

    def test_ignored_component_is_not_configured(self):
        files = {"package.json": json.dumps({"name": "w", "devDependencies": {"vite-plus": "1"}}),
                 "vite.config.ts": self.VITE, "app/a.ts": "export const a = 1\n", "tools/b.mjs": "export const b = 1\n",
                 ".github/workflows/ci.yml": wf("[pull_request]", "vp lint")}
        comps = [{"name": "app", "stack": "typescript", "paths": ["app/**", "*"]},
                 {"name": "tools", "stack": "typescript", "paths": ["tools/**"]}]
        r = run(files, comps)
        self.assertEqual(checks_of(r, "app")["l2.linter_configured"]["result"], "pass")
        self.assertNotEqual(checks_of(r, "tools")["l2.linter_configured"]["result"], "pass")
        self.assertFalse([f for f in r["findings"] if f["headline"].startswith("tools: oxlint configured")])


class NamedForSubjectRuleTest(unittest.TestCase):
    """A test named for its subject that walks the source's AST and asserts a construct never occurs."""

    BODY = ("import ast\nfrom pathlib import Path\n\n\ndef test_no_print_calls():\n    found = []\n"
            "    for path in Path('shop').rglob('*.py'):\n        for node in ast.walk(ast.parse(path.read_text())):\n"
            "            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'print':\n"
            "                found.append(path)\n    assert not found\n")

    def custom(self, body):
        files = {**PY, "tests/test_logging.py": body, ".github/workflows/ci.yml": wf("[pull_request]", "pytest")}
        return checks_of(run(files, [APP]), "app")["l2.custom_rules_present"]["result"]

    def test_credited(self):
        self.assertEqual(self.custom(self.BODY), "pass")

    def test_a_parser_test_without_a_ban_is_not(self):
        self.assertNotEqual(self.custom(self.BODY.replace("    assert not found\n", "    assert found\n")), "pass")
        self.assertNotEqual(self.custom(self.BODY.replace("Path('shop')", "Path('fixtures')")), "pass")


class SelectionTest(unittest.TestCase):
    """A marker or keyword selection the count cannot follow: no "N of M" line."""

    def test_marker_selection_says_nothing(self):
        files = {**PY, "tests/unit/test_u.py": "def test_u():\n    pass\n",
                 "tests/integration/test_i.py": "def test_i():\n    pass\n",
                 ".github/workflows/ci.yml": wf("[pull_request]", "pytest tests/unit -m 'not slow'")}
        self.assertEqual(kinds(run(files, [APP]), "tests_unreached"), [])


if __name__ == "__main__":
    unittest.main()
