"""Findings and headline (invented repos only)."""
import json
import unittest

from slopdr import audit
from tests.helpers import make_repo
from tests.test_findings import kinds

TSCONFIG = json.dumps({"compilerOptions": {"strict": True}, "include": ["src"]})
KNIP_WF = """on: [pull_request]
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - run: npx tsc --noEmit
      - run: npx vitest run
  knip:
    runs-on: ubuntu-latest
    steps:
      - name: Run knip
        continue-on-error: true
        run: npx knip
"""
WEB = {"package.json": json.dumps({"name": "web", "devDependencies": {"knip": "1", "vitest": "1"}}),
       "tsconfig.json": TSCONFIG, "knip.json": "{}", "src/a.ts": "export const a = 1;\n",
       "src/a.test.ts": "import { a } from './a';\n", ".github/workflows/ci.yml": KNIP_WF}


class InformationalTest(unittest.TestCase):
    def test_a_tool_run_in_a_step_that_cannot_fail_is_not_missing_from_ci(self):
        result = audit.run_audit(make_repo(WEB), write=False)
        found = [f for f in kinds(result).get("not_in_ci", []) if "knip" in f["text"]]
        self.assertEqual(len(found), 1, found)
        self.assertIn("runs in CI but cannot fail", found[0]["text"])
        self.assertIn("ci.yml", found[0]["text"])
        self.assertNotIn("not run in CI", found[0]["headline"])
        self.assertTrue(found[0].get("informational"))
        pick = audit._first(result)
        self.assertFalse(pick and "knip" in pick["text"])

    def test_a_tool_no_job_runs_is_still_not_in_ci(self):
        repo = make_repo({**WEB, ".github/workflows/ci.yml": KNIP_WF.split("  knip:")[0]})
        found = [f for f in kinds(audit.run_audit(repo, write=False)).get("not_in_ci", []) if "knip" in f["text"]]
        self.assertEqual(len(found), 1, found)
        self.assertIn("no CI workflow runs it", found[0]["text"])
        self.assertFalse(found[0].get("informational"))


CARGO = {"Cargo.toml": '[workspace]\nmembers = ["a", "b"]\n',
         "a/Cargo.toml": '[package]\nname = "a"\n', "a/src/lib.rs": "pub fn a() {}\n",
         "b/Cargo.toml": '[package]\nname = "b"\n[dependencies]\na = { path = "../a" }\n',
         "b/src/lib.rs": "pub fn b() {}\n",
         ".github/workflows/ci.yml": "on: [pull_request]\njobs:\n  t:\n    runs-on: x\n    steps:\n"
                                     "      - run: cargo test\n"}


class RustTest(unittest.TestCase):
    def test_a_cargo_workspace_is_a_declared_boundary(self):
        self.assertNotIn("no_boundaries", kinds(audit.run_audit(make_repo(CARGO), write=False)))

    def test_a_workspace_in_a_test_folder_is_a_fixture(self):
        fixture = {"test/eco/ws/pyproject.toml": "[project]\nname = 'ws'\n[tool.uv.workspace]\nmembers = ['a']\n",
                   "test/eco/ws/a/pyproject.toml": "[project]\nname = 'a'\n", "test/eco/ws/a/a.py": "x = 1\n"}
        self.assertNotIn("no_boundaries", kinds(audit.run_audit(make_repo({**CARGO, **fixture}), write=False)))


PNPM = {"pnpm-workspace.yaml": "packages:\n  - apps/*\n  - packages/*\n",
        "package.json": json.dumps({"name": "mono", "private": True}),
        "apps/web/package.json": json.dumps({"name": "web"}), "apps/web/lib/types.ts": "export type T = 1;\n",
        "apps/web/page.ts": "import { T } from './lib/types';\n",
        "packages/email/package.json": json.dumps({"name": "email"}),
        "packages/email/src/z.ts": "import { x } from '../../ui/src/b';\n",
        "packages/email/src/t/links.tsx": "import React from 'react';\nimport { T } from '../../../../apps/web/lib/types';\n",
        "packages/ui/package.json": json.dumps({"name": "ui"}), "packages/ui/src/b.ts": "export const x = 1;\n"}


class LeakTest(unittest.TestCase):
    def test_the_boundary_finding_names_a_relative_import_across_package_roots(self):
        found = kinds(audit.run_audit(make_repo(PNPM), write=False))["no_boundaries"][0]
        self.assertIn("packages/email/src/t/links.tsx:2", found["evidence"])
        self.assertIn("../../../../apps/web/lib/types", found["text"])
        self.assertIn("packages/email imports apps/web by relative path", found["headline"])
        self.assertIn("(1 more such imports)", found["text"])

    def test_no_leak_keeps_the_workspace_file_as_evidence(self):
        files = {k: v for k, v in PNPM.items() if not k.startswith("packages/email/src/")}
        found = kinds(audit.run_audit(make_repo({**files, "packages/email/src/a.ts": "export {};\n"}),
                                      write=False))["no_boundaries"][0]
        self.assertEqual(found["evidence"], "pnpm-workspace.yaml")


RULE_TEST = """import { describe, expect, it } from 'vitest';
import { readdirSync, readFileSync } from 'node:fs';
const files = readdirSync('console');
const imports = files.flatMap((f) => [...readFileSync(f, 'utf8').matchAll(/^import .* from '([^']+)'/gm)]);
describe('console', () => {
  it('imports nothing from core', () => { expect(imports.filter((m) => m[1].includes('core'))).toEqual([]); });
});
"""
RULE_REPO = {"package.json": json.dumps({"name": "app", "scripts": {"test": "vitest run"},
                                         "devDependencies": {"vitest": "1"}}),
             "tsconfig.json": json.dumps({"compilerOptions": {"strict": True}}), "console/a.ts": "export {};\n",
             "tests/console-imports.test.ts": RULE_TEST,
             ".github/workflows/ci.yml": "on: [pull_request]\njobs:\n  t:\n    runs-on: x\n    steps:\n"
                                         "      - run: npx tsc --noEmit\n      - run: pnpm run test\n"}


def check(result, cid):
    return next(k for c in result["components"] for k in c["checks"] if k["id"] == cid)


class RuleTestTest(unittest.TestCase):
    def test_a_test_asserting_import_rules_run_in_ci_is_a_boundary_check(self):
        result = audit.run_audit(make_repo(RULE_REPO), write=False)
        declared = check(result, "l1.boundaries_declared")
        self.assertEqual(declared["result"], "pass", declared)
        self.assertIn("tests/console-imports.test.ts", declared["detail"])
        self.assertEqual(check(result, "l1.boundaries_in_ci")["result"], "pass")

    def test_not_run_in_ci(self):
        repo = make_repo({**RULE_REPO, ".github/workflows/ci.yml": RULE_REPO[".github/workflows/ci.yml"].replace(
            "      - run: pnpm run test\n", "")})
        result = audit.run_audit(repo, write=False)
        # a rule test CI never runs declares nothing
        self.assertEqual(check(result, "l1.boundaries_declared")["result"], "fail")

    def test_a_test_that_only_imports_is_no_rule(self):
        repo = make_repo({**RULE_REPO, "tests/console-imports.test.ts": "import { a } from '../console/a';\n"
                                                                         "it('loads', () => expect(a).toBeDefined());\n"})
        self.assertEqual(check(audit.run_audit(repo, write=False), "l1.boundaries_declared")["result"], "fail")

    def test_python_ast_import_rule(self):
        body = ("import ast, pathlib\n\ndef test_layers():\n    for p in pathlib.Path('app').rglob('*.py'):\n"
                "        for n in ast.walk(ast.parse(p.read_text())):\n"
                "            if isinstance(n, ast.ImportFrom):\n                assert not (n.module or '').startswith('web')\n")
        repo = make_repo({"pyproject.toml": "[project]\nname = 'app'\nversion = '1'\n[tool.ruff]\n",
                          "app/__init__.py": "", "tests/test_import_rules.py": body,
                          ".github/workflows/ci.yml": "on: [pull_request]\njobs:\n  t:\n    runs-on: x\n    steps:\n"
                                                      "      - run: pytest\n"})
        # A CI-run pytest AST import rule is a boundary
        self.assertEqual(check(audit.run_audit(repo, write=False), "l1.boundaries_declared")["result"], "pass")

    def test_a_fence_over_a_corner_is_no_boundary(self):
        repo = make_repo({**RULE_REPO, **{f"lib/m{i}.ts": "export {};\n" for i in range(3)}})
        self.assertEqual(check(audit.run_audit(repo, write=False), "l1.boundaries_declared")["result"], "fail")


class VacuousTest(unittest.TestCase):
    def test_a_format_check_after_its_fix_step_is_a_finding(self):
        wf = ("on: [pull_request]\njobs:\n  fmt:\n    runs-on: x\n    steps:\n      - run: npx prettier --write .\n"
              "      - run: npx prettier --check .\n")
        result = audit.run_audit(make_repo({**WEB, ".github/workflows/prettier.yml": wf}), write=False)
        found = [f for f in result["findings"] if f.get("vacuous")]
        self.assertEqual(len(found), 1, result["findings"])
        self.assertEqual(found[0]["evidence"], ".github/workflows/prettier.yml:7")
        self.assertIn("can never fail", found[0]["text"])
        self.assertIsNot(audit._first(result), found[0])


class WrapTest(unittest.TestCase):
    def test_a_long_pick_keeps_its_text(self):
        repo = make_repo({"pyproject.toml": "[project]\nname = 'app'\nversion = '1'\n[tool.ruff]\n[tool.mypy]\n"
                                            "strict = true\nwarn_return_any = false\ndisallow_any_generics = false\n"
                                            "no_implicit_reexport = false\nwarn_unused_ignores = false\n",
                          "a_rather_long_package_name/__init__.py": "x = 1\n",
                          ".github/workflows/ci.yml": "on: [pull_request]\njobs:\n  t:\n    runs-on: x\n    steps:\n"
                                                      "      - run: ruff check . && mypy a_rather_long_package_name\n"})
        lines = audit._headline(audit.run_audit(repo, write=False), None)
        first = next(i for i, line in enumerate(lines) if line.startswith("Worth doing first"))
        self.assertIn("mypy strict", lines[first] + lines[first + 1])
        self.assertTrue(lines[first + 1].startswith("  ") and not lines[first + 1].startswith("   "), lines)


if __name__ == "__main__":
    unittest.main()


class GeneratedImportTest(unittest.TestCase):
    """An import written inside a template literal is text a generator emits, not an import."""

    def test_an_import_inside_a_template_literal_is_no_leak(self):
        files = {k: v for k, v in PNPM.items() if not k.startswith("packages/email/src/")}
        gen = ("export const out = () => `// generated\nimport { c } from '../../../apps/web/lib/types'\n`\n")
        found = kinds(audit.run_audit(make_repo({**files, "packages/email/src/gen.config.ts": gen}),
                                      write=False))["no_boundaries"][0]
        self.assertNotIn("by relative path", found["headline"])


class ConfigReexportTest(unittest.TestCase):
    """A package's eslint.config.js re-exporting the shared root config is no leak."""

    def test_a_tooling_config_importing_a_shared_config_is_no_leak(self):
        files = {k: v for k, v in PNPM.items() if not k.startswith("packages/email/src/")}
        files["packages/email/src/a.ts"] = "export {};\n"
        files["packages/email/eslint.config.js"] = "import root from '../../eslint.config.js'\nexport default [...root]\n"
        files["packages/email/vitest.config.ts"] = "export { default } from '../../vitest.shared.ts'\n"
        found = kinds(audit.run_audit(make_repo(files), write=False))["no_boundaries"][0]
        self.assertNotIn("by relative path", found["headline"])

