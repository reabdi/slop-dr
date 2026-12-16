"""Findings (invented repos only)."""
import json
import unittest

from tests.test_0250_findings import not_in_ci
from tests.test_usefulness_a import check, ci, run

RUFF_HOOKS = """repos:
- repo: https://github.com/astral-sh/ruff-pre-commit
  rev: v0.2.1
  hooks:
  - id: ruff-format
  - id: check-yaml
- repo: local
  hooks:
  - id: ruff-check
    entry: uv run ruff check
"""
PY = {"pyproject.toml": '[project]\nname = "x"\n[tool.ruff]\nline-length = 100\n', "x/__init__.py": "",
      ".pre-commit-config.yaml": RUFF_HOOKS,
      ".github/workflows/ci.yml": "on: [pull_request]\njobs:\n  lint:\n    runs-on: x\n    steps:\n"
                                  "      - run: uv run ruff check .\n      - run: ruff format --check .\n"}


class HookSubcommandTest(unittest.TestCase):
    def test_tool_sub_hook_matches_tool_sub_command(self):
        found = not_in_ci(PY, "pre-commit hooks")
        self.assertEqual(len(found), 1, found)
        self.assertIn("pre-commit hooks (check-yaml)", found[0]["text"])

    def test_other_subcommand_does_not_match(self):
        files = {**PY, ".github/workflows/ci.yml": PY[".github/workflows/ci.yml"].replace(
            "      - run: ruff format --check .\n", "")}
        self.assertIn("ruff-format", not_in_ci(files, "pre-commit hooks")[0]["text"])


# mypy through a pre-commit hook limited to one folder, pyright through `-p` a CI config that ignores
# the integrations folder, and `pyright --verifytypes`, which checks the public API's type completeness, not files
MYPY_HOOK = """repos:
- repo: https://github.com/pre-commit/mirrors-mypy
  rev: v1
  hooks:
  - id: mypy
    files: ^src/p/a/
"""
PYRIGHT_CI = json.dumps({"include": ["src/"], "ignore": ["src/integ/", "src/p/c/"]})
PREFECT = {"pyproject.toml": "[project]\nname = 'p'\n[tool.ruff]\n[tool.mypy]\n", ".pre-commit-config.yaml": MYPY_HOOK,
           "pyrightconfig-ci.json": PYRIGHT_CI, "src/p/a/m.py": "x = 1\n",
           **{f"src/p/b/m{i}.py": "x = 1\n" for i in range(2)}, **{f"src/p/c/m{i}.py": "x = 1\n" for i in range(5)},
           **{f"src/integ/m{i}.py": "x = 1\n" for i in range(3)},
           ".github/workflows/ci.yml": ci("pre-commit run --all-files", "pyright --ignoreexternal --verifytypes p",
                                          "pyright -p pyrightconfig-ci.json --level error --outputjson > r.json")}
COMPS = [{"name": "root", "stack": "python", "paths": ["src/p/**", "*.json", "*.toml", "*.yaml"]},
         {"name": "integ", "stack": "python", "paths": ["src/integ/**"]}]


def partial(result, name):
    return [f for f in result["findings"] if f["kind"] == "partial_scope" and f["component"] == name]


class CoverageTest(unittest.TestCase):
    def test_names_the_checker_covering_most_and_reads_a_pyright_project(self):
        result = run(PREFECT, COMPS)
        got = partial(result, "root")
        self.assertEqual([f["text"] for f in got], ["root: pyright and mypy in CI cover 3 of 8 source files"], got)
        self.assertIn("pyright -p pyrightconfig-ci.json", got[0]["evidence"])

    def test_a_pass_covering_no_file_is_a_fail(self):
        result = run(PREFECT, COMPS)
        k = check(result, "integ", "l2.typechecker_in_ci")
        self.assertEqual(k["result"], "fail", k["detail"])
        self.assertIn("covers 0 of 3 source files", k["detail"])
        comp = next(c for c in result["components"] if c["name"] == "integ")
        self.assertEqual(comp["progress"]["2"][0], sum(x["layer"] == 2 and x["result"] == "pass" and not x["observed"]
                                                       for x in comp["checks"]))
        self.assertEqual(comp["levels"]["2"], 1)  # rung 1 holds, rung 2 now fails
        self.assertIn(("integ", "l2.typechecker_in_ci"), [(g["component"], g["id"]) for g in result["gaps"]])
        self.assertEqual(check(result, "root", "l2.typechecker_in_ci")["result"], "pass")

    def test_an_unread_checker_keeps_the_pass(self):
        wf = PREFECT[".github/workflows/ci.yml"] + "      - run: mypy $DIRS\n"
        k = check(run({**PREFECT, ".github/workflows/ci.yml": wf}, COMPS), "integ", "l2.typechecker_in_ci")
        self.assertEqual(k["result"], "pass", k["detail"])

    def test_an_unread_type_check_script_keeps_the_pass(self):
        # the repo-wide pyright runs inside scripts/typecheck_changed.py, which the audit does not read
        wf = PREFECT[".github/workflows/ci.yml"] + "      - run: uv run python scripts/typecheck_changed.py\n"
        result = run({**PREFECT, ".github/workflows/ci.yml": wf, "scripts/typecheck_changed.py": "import subprocess\nsubprocess.run(CMD)\n"}, COMPS)
        k = check(result, "integ", "l2.typechecker_in_ci")
        self.assertEqual(k["result"], "pass", k["detail"])
        self.assertIn("scope not read", k["detail"])
        self.assertEqual(partial(result, "integ"), [])

    def test_covered_tests_keep_the_pass(self):
        # root owns test helpers, and ty's include covers test/
        hook = MYPY_HOOK.replace("^src/p/a/", "^(src/p/a/|src/integ/tests/)")
        files = {**PREFECT, ".pre-commit-config.yaml": hook, "src/integ/tests/test_m.py": "x = 1\n"}
        k = check(run(files, COMPS), "integ", "l2.typechecker_in_ci")
        self.assertEqual(k["result"], "pass", k["detail"])

    def test_a_glob_in_the_config_scope_counts_its_folder(self):
        # [tool.ty.src] include = ["gradio/**/*.py"]
        files = {"pyproject.toml": "[project]\nname = 'p'\n[tool.ruff]\n[tool.ty.src]\ninclude = ['src/**/*.py']\n",
                 "src/p/m.py": "x = 1\n", "src/p/n.py": "x = 1\n", ".github/workflows/ci.yml": ci("ty check")}
        result = run(files, [{"name": "root", "stack": "python", "paths": ["**"]}])
        k = check(result, "root", "l2.typechecker_in_ci")
        self.assertEqual(k["result"], "pass", k["detail"])
        self.assertIn("covers 2 of 2", k["detail"])


class ToolingLeakTest(unittest.TestCase):
    def test_a_script_importing_across_a_package_root_is_no_leak(self):
        from slopdr import audit
        from tests.helpers import make_repo
        from tests.test_0230_findings import PNPM
        from tests.test_findings import kinds
        files = {k: v for k, v in PNPM.items() if not k.startswith("packages/email/src/")}
        files["packages/email/src/a.ts"] = "export {};\n"
        files["packages/email/vite.config.shared.mts"] = "import { p } from '../../plugins/vite/p';\n"
        files["packages/email/scripts/deploy.ts"] = "import { run } from '../../../scripts/deploy/run';\n"
        files["packages/email/deploy/up.ts"] = "import { T } from '../../../apps/web/lib/types';\n"
        files["scripts/deploy/run.ts"] = "export const run = 1;\n"
        files["scripts/x.ts"] = "import { x } from '../packages/ui/src/b';\n"
        found = kinds(audit.run_audit(make_repo(files), write=False))["no_boundaries"][0]
        self.assertNotIn("by relative path", found["headline"])


class LinterDirectiveTest(unittest.TestCase):  # outline: oxlint-disable comments were not counted
    def test_oxlint_and_biome_directives_are_suppressions(self):
        import json as _json

        from tests.test_0250_findings import suppressions
        ox, bio = "// oxlint-" + "disable-next-line no-console\n", "// biome-" + "ignore lint/x: why\n"
        files = {"package.json": _json.dumps({"name": "x"}), "src/a.ts": (ox + "console.log(1);\n") * 3
                 + bio + "let y: any;\n", "src/b.ts": bio + "let z: any;\n"}
        self.assertIn("5 suppression comments", suppressions(files) or "")


if __name__ == "__main__":
    unittest.main()
