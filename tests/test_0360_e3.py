"""Findings (weakened gates, prose-rule precision, specific rule advice, what the repo already enforces).
Invented repos only."""
import os
import unittest

from tests.helpers import make_repo, vocab
from tests.test_runners_tools import run

PY_ROOT = [{"name": "root", "stack": "python", "paths": ["**"]}]


def kinds(result, kind):
    return [f for f in result["findings"] if f["kind"] == kind]


class ProseRuleTest(unittest.TestCase):
    """Whole sentences, no process lines, no rule whose item names its enforcement, symlinks read once."""

    def prose(self, agents, extra=None):
        return kinds(run(vocab({"AGENTS.md": agents, "a.py": "x = 1\n", **(extra or {})}), PY_ROOT), "prose_rule")

    def test_a_wrapped_sentence_is_quoted_whole(self):
        got = self.prose("Columns are mapped once, and\nevery column must map to the same `ExportKind`\n"
                         "on both databases.\n")
        self.assertEqual(len(got), 1, got)
        self.assertIn('"Columns are mapped once, and every column must map to the same `ExportKind` on both '
                      'databases."', got[0]["text"])

    def test_process_lines_are_dropped(self):
        got = self.prose("- **Commit gate.** Run the tests. Fix hook failures, never `--no-verify`.\n"
                         "- Never make out-of-task changes to `core.py`.\n"
                         "- After making code changes, always run `make check`.\n"
                         "- Do not run `black` on files you do not change.\n"
                         "- **Never bulk-`fallow fix`.** The allowlists are baselines.\n")
        self.assertEqual(got, [])

    def test_a_rule_whose_item_names_its_test_is_dropped(self):
        got = self.prose("- Every table carries `tenant_id`, never a global row. `tests/test_tenant.py` fails on a "
                         "table without it.\n- Never call `date.today()` in services.\n",
                         {"tests/test_tenant.py": "def test(): pass\n"})
        self.assertEqual([f["evidence"] for f in got], ["AGENTS.md:2"])

    def test_a_named_lint_rule_the_config_sets_is_enforced(self):
        got = self.prose("- Never import `fs` in the UI (`no-restricted-imports`).\n",
                         {"eslint.config.js": "export default [{rules: {'no-restricted-imports': 'error'}}];\n"})
        self.assertEqual(got, [])

    def test_a_go_idiom_an_enabled_linter_enforces_is_dropped(self):
        go = [{"name": "root", "stack": "go", "paths": ["**"]}]
        files = {"AGENTS.md": "- Concurrent tests must call `t.Parallel()` and use unique names.\n",
                 "go.mod": "module x\n", "a.go": "package a\n",
                 ".golangci.yml": "version: \"2\"\nlinters:\n  enable:\n    - paralleltest\n"}
        self.assertEqual(kinds(run(vocab(files), go), "prose_rule"), [])
        files[".golangci.yml"] = "version: \"2\"\nlinters:\n  enable:\n    - errcheck\n"
        self.assertEqual(len(kinds(run(vocab(files), go), "prose_rule")), 1)

    def test_a_symlinked_instruction_file_is_read_once(self):
        repo_files = {"AGENTS.md": "- Never call `os.system` from handlers.\n", "a.py": "x = 1\n"}
        import json

        from slopdr import audit
        cfg = {"version": 1, "components": [dict(PY_ROOT[0], kind="library")]}
        repo = make_repo({".slop-dr/config.json": json.dumps(cfg), **repo_files}, git=False)
        os.symlink("AGENTS.md", repo / ".cursorrules")
        from tests.helpers import _init
        _init(repo)
        got = kinds(audit.run_audit(repo), "prose_rule")
        self.assertEqual([f["evidence"] for f in got], ["AGENTS.md:1"])

    def test_table_rows_and_abbreviations(self):
        got = self.prose("| Case | Fix |\n|---|---|\n| Race | never use `time.sleep()` |\n\n"
                         "- Don't write inline versions of sibling packages (e.g. `pkg@1.2`) in docs.\n")
        self.assertEqual([f["evidence"] for f in got], ["AGENTS.md:5"], got)
        self.assertIn("(e.g. `pkg@1.2`) in docs.", got[0]["text"])

    def test_a_go_component_gets_no_eslint_snippet(self):
        comps = [{"name": "root", "stack": "go", "paths": ["**"]},
                 {"name": "web", "stack": "typescript", "paths": ["web/**"]}]
        files = {"AGENTS.md": "- Do not import `log` or `logrus`; use zerolog.\n", "go.mod": "module x\n",
                 "a.go": "package a\n", "web/a.ts": "export const a = 1;\n"}
        got = kinds(run(vocab(files), comps), "prose_rule")
        self.assertEqual(len(got), 1, got)
        self.assertNotIn("no-restricted-imports", got[0]["text"])

    def test_a_rule_naming_an_api_outranks_a_vaguer_one(self):
        got = self.prose("- Always keep handlers short.\n- Avoid global state in workers.\n"
                         "- Always use `getServiceForUser()` for cluster calls.\n")
        self.assertEqual(got[0]["evidence"], "AGENTS.md:3")


TS_ROOT = [{"name": "app", "stack": "typescript", "paths": ["**"]}]
ESLINT = "export default [{rules: {'no-console': 'error'}}];\n"
SRC = {f"src/m{i}.ts": "export const a = 1;\n" for i in range(4)}
TESTS = {f"tests/m{i}.test.ts": "import { a } from '../src/m0';\n" for i in range(3)}


def wf(*runs):
    return "on: [pull_request]\njobs:\n  ci:\n    runs-on: ubuntu-latest\n    steps:\n" + "".join(
        f"      - run: {r}\n" for r in runs)


def pkg(**scripts):
    import json
    return json.dumps({"name": "app", "scripts": scripts, "devDependencies": {"eslint": "9", "typescript": "5"}})


class WeakenedGateTest(unittest.TestCase):
    """Weakened gates, each citing a file and line."""

    def gates(self, files, comps=TS_ROOT):
        return [f for f in run(files, comps)["findings"] if f["kind"] == "weakened_gate"]

    def test_a_lint_run_narrower_than_its_component_names_the_folder(self):
        files = {"eslint.config.js": ESLINT, **SRC, **TESTS, "package.json": pkg(lint="eslint src/"),
                 ".github/workflows/ci.yml": wf("npm run lint")}
        got = self.gates(files)
        self.assertEqual(len(got), 1, got)
        self.assertIn("does not reach tests/ (3 source files)", got[0]["text"])
        self.assertEqual(got[0]["evidence"], "package.json:1")
        files["package.json"] = pkg(lint="eslint .")
        self.assertEqual(self.gates(files), [])

    def test_a_hook_or_unread_lint_step_gives_no_scope_claim(self):
        files = {"eslint.config.js": ESLINT, **SRC, **TESTS, "package.json": pkg(lint="eslint src/"),
                 ".github/workflows/ci.yml": wf("npm run lint", "npx lint-staged")}
        self.assertEqual(self.gates(files), [])

    def test_rules_at_warn_never_fail_without_max_warnings(self):
        cfg = "export default [{rules: {'no-console': 'warn', 'eqeqeq': ['warn', 'always']}}];\n"
        files = {"eslint.config.js": cfg, **SRC, ".github/workflows/ci.yml": wf("npx eslint .")}
        got = self.gates(files)
        self.assertEqual(len(got), 1, got)
        self.assertIn("without `--max-warnings 0`, and 2 rules are at warn in eslint.config.js", got[0]["text"])
        self.assertEqual(got[0]["evidence"], "eslint.config.js:1")
        files[".github/workflows/ci.yml"] = wf("npx eslint . --max-warnings 0")
        self.assertEqual(self.gates(files), [])

    def test_a_sibling_that_fails_on_warnings_sets_the_bar(self):
        comps = [{"name": "client", "stack": "typescript", "paths": ["client/**"]},
                 {"name": "server", "stack": "typescript", "paths": ["server/**"]}]
        files = {"client/eslint.config.js": ESLINT, "server/eslint.config.js": ESLINT,
                 "client/src/a.ts": "export const a = 1;\n", "server/a.ts": "export const a = 1;\n",
                 ".github/workflows/ci.yml": wf("cd server && npx eslint . --max-warnings=0", "cd client && npx eslint src")}
        got = self.gates(files, comps)
        self.assertEqual([f["component"] for f in got], ["client"], got)
        self.assertIn("while server's run fails on warnings", got[0]["text"])

    def test_a_commented_out_check_in_a_script_ci_runs(self):
        script = ("#!/bin/sh\n# shellcheck disable=SC2086\nset -e\n# npm test\nout=$(gofmt -l .)\n"
                  "# if [ -n \"$out\" ]; then\n#   exit 1\n# fi\nnpm run lint\n")
        files = {"eslint.config.js": ESLINT, **SRC, "ci.sh": script, "package.json": pkg(lint="eslint ."),
                 ".github/workflows/ci.yml": wf("sh ci.sh")}
        got = {f["evidence"]: f["text"] for f in self.gates(files)}
        self.assertEqual(sorted(got), ["ci.sh:4", "ci.sh:6"], got)
        self.assertIn("(`npm test`): it no longer runs", got["ci.sh:4"])
        self.assertIn("the gofmt check in ci.sh is commented out", got["ci.sh:6"])
        # a commented variant of a command CI still runs is an alternative, not a removed gate
        files["ci.sh"] = "#!/bin/sh\n# npm run lint -- --fix\nnpm run lint\n"
        self.assertEqual(self.gates(files), [])

    def test_unused_rules_off(self):
        py = [{"name": "api", "stack": "python", "paths": ["**"]}]
        pyproject = '[project]\nname = "api"\n\n[tool.ruff.lint]\nignore = ["E501", "F401", "F841"]\n'
        files = {"pyproject.toml": pyproject, "a.py": "x = 1\n", ".github/workflows/ci.yml": wf("ruff check .")}
        got = self.gates(files, py)
        self.assertEqual([f["evidence"] for f in got], ["pyproject.toml:5"], got)
        self.assertIn("ruff ignores F401 and F841", got[0]["text"])
        files["pyproject.toml"] = ('[project]\nname = "api"\n\n[tool.ruff.lint.per-file-ignores]\n'
                                   '"__init__.py" = ["F401"]\n')
        self.assertEqual(self.gates(files, py), [])
        # an ESLint block for tests alone, or the base rule off beside the TypeScript one on, flags nothing
        tests_only = ("export default [{rules: {'no-console': 'error'}}, {files: ['**/*.test.ts'], "
                      "rules: {'@typescript-eslint/no-unused-vars': 'off'}}];\n")
        swapped = "export default [{rules: {'no-unused-vars': 'off', '@typescript-eslint/no-unused-vars': 'error'}}];\n"
        for cfg in (tests_only, swapped):
            self.assertEqual(self.gates({"eslint.config.js": cfg, **SRC, ".github/workflows/ci.yml": wf("npx eslint .")}),
                             [], cfg)
        off = "export default [{files: ['**/*.ts'], rules: {'@typescript-eslint/no-unused-vars': 'off'}}];\n"
        got = self.gates({"eslint.config.js": off, **SRC, ".github/workflows/ci.yml": wf("npx eslint .")})
        self.assertEqual(len(got), 1, got)

    def test_source_outside_the_tsconfig_ci_uses(self):
        files = {"eslint.config.js": ESLINT, **SRC, **TESTS,
                 **{f"scripts/s{i}.ts": "export const b = 1;\n" for i in range(3)},
                 "tsconfig.json": '{"compilerOptions": {"strict": true}, "include": ["src"]}',
                 ".github/workflows/ci.yml": wf("npx eslint .", "npx tsc -p tsconfig.json")}
        got = self.gates(files)
        self.assertEqual(len(got), 1, got)
        self.assertIn("3 source files outside every tsconfig its CI tsc run uses are never type-checked: scripts/ (3)",
                      got[0]["text"])
        files["tsconfig.json"] = '{"compilerOptions": {"strict": true}, "include": ["src", "scripts"]}'
        self.assertEqual(self.gates(files), [])


PY_API = [{"name": "api", "stack": "python", "paths": ["api/**"]}]
PY_SRC = {f"api/m{i}.py": "x = 1\n" for i in range(20)}
PY_CFG = '[project]\nname = "api"\n\n[tool.ruff]\n'


def rule_gaps(result):
    return {(g["component"], g["id"]): bool(g.get("generic")) for g in result["gaps"]
            if g["id"] in ("l1.banned_api_list", "l1.boundaries_declared", "l2.custom_rules_present")}


class RuleAdviceTest(unittest.TestCase):
    """A rule gap is a step only with a concrete candidate, never on a small
    component; the check itself is unchanged."""

    def test_no_candidate_marks_the_gap_generic(self):
        r = run({"api/pyproject.toml": PY_CFG, **PY_SRC, ".github/workflows/ci.yml": wf("ruff check api")}, PY_API)
        got = rule_gaps(r)
        self.assertTrue(got, r["gaps"])
        self.assertTrue(all(got.values()), got)
        k = {k["id"]: k["result"] for c in r["components"] for k in c["checks"]}
        self.assertEqual(k["l1.banned_api_list"], "fail")  # the check stays

    def test_a_prose_ban_is_a_concrete_candidate(self):
        files = {"api/pyproject.toml": PY_CFG, **PY_SRC, "api/AGENTS.md": "- Never call `time.sleep()` in handlers.\n",
                 ".github/workflows/ci.yml": wf("ruff check api")}
        got = rule_gaps(run(vocab(files), PY_API))
        self.assertFalse(got[("api", "l1.banned_api_list")], got)
        self.assertTrue(got[("api", "l1.boundaries_declared")], got)

    def test_a_small_component_never_gets_rule_advice(self):
        files = {"api/pyproject.toml": PY_CFG, "api/m.py": "x = 1\n",
                 "api/AGENTS.md": "- Never call `time.sleep()` in handlers.\n", ".github/workflows/ci.yml": wf("ruff check api")}
        self.assertTrue(all(rule_gaps(run(files, PY_API)).values()))


WS = {"pnpm-workspace.yaml": "packages:\n  - packages/*\n",
      "packages/a/package.json": '{"name": "a"}', "packages/a/index.ts": "export const a = 1;\n",
      "packages/b/package.json": '{"name": "b"}', "packages/b/index.ts": "export const b = 1;\n"}
WS_COMPS = [{"name": "a", "stack": "typescript", "paths": ["packages/a/**"]},
            {"name": "b", "stack": "typescript", "paths": ["packages/b/**"]}]


class EnforcedHereTest(unittest.TestCase):
    """The repo's own guardrails are listed, and one that checks imports holds
    the no-import-boundary finding."""

    def test_a_boundary_package_script_holds_no_boundaries(self):
        import json
        root = {"name": "root", "scripts": {"deps:check": "node scripts/check-cross-package-paths.mjs"}}
        base = {**WS, "package.json": json.dumps(root)}
        r = run(dict(base), WS_COMPS)
        self.assertEqual(kinds(r, "no_boundaries"), [])
        self.assertEqual([e["text"] for e in r["enforced"]], ["package script `deps:check`"])
        self.assertEqual(r["enforced"][0]["evidence"], "package.json:1")
        r = run({**base, "package.json": json.dumps({"name": "root"})}, WS_COMPS)
        self.assertEqual(len(kinds(r, "no_boundaries")), 1)
        self.assertEqual(r["enforced"], [])

    def test_ci_run_architecture_script_and_go_import_test(self):
        go = [{"name": "root", "stack": "go", "paths": ["**"]}]
        test = ('package core\n\nimport (\n\t"go/parser"\n\t"testing"\n)\n\nfunc TestNoUI(t *testing.T) {\n'
                '\tf, _ := parser.ParseFile(nil, "x.go", nil, parser.ImportsOnly)\n\t_ = f.Imports\n}\n')
        files = {"go.mod": "module x\n", **{f"p{i}/a.go": f"package p{i}\n" for i in range(10)},
                 "core/import_boundary_test.go": test, "scripts/check_architecture.sh": "#!/bin/sh\ntrue\n",
                 ".golangci.yml": 'version: "2"\nlinters:\n  enable:\n    - nolintlint\n',
                 ".github/workflows/ci.yml": wf("go test ./...", "./scripts/check_architecture.sh",
                                                "golangci-lint run ./...")}
        r = run(files, go)
        texts = [e["text"] for e in r["enforced"]]
        self.assertIn("`scripts/check_architecture.sh`", texts)
        self.assertIn("an import-boundary test (`core/import_boundary_test.go`)", texts)
        self.assertIn("nolintlint (.golangci.yml)", texts)
        self.assertEqual(kinds(r, "no_boundaries"), [])


if __name__ == "__main__":
    unittest.main()
