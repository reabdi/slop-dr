"""Usefulness design F (2026-11-24): rules from the repo's own text, never invented."""
import json
import unittest

from slopdr import audit, findings
from tests.helpers import make_repo, vocab


def run(files, comps):
    cfg = {"version": 1, "components": [dict(c, kind="library") for c in comps]}
    return audit.run_audit(make_repo(vocab({".slop-dr/config.json": json.dumps(cfg), **files})), write=False)


def prose(result):
    return [f for f in result["findings"] if f["kind"] == "prose_rule"]


def check(result, name, cid):
    return next(k for c in result["components"] if c["name"] == name for k in c["checks"] if k["id"] == cid)


PY = {"pyproject.toml": "[project]\nname = 'app'\nversion = '1'\n", "app/__init__.py": "", "app/core.py": "x = 1\n"}
PY_COMPS = [{"name": "root", "paths": ["**"], "stack": "python"}]
TS = {"package.json": json.dumps({"name": "web"}), "tsconfig.json": "{}\n", "src/a.ts": "x\n"}
TS_COMPS = [{"name": "root", "paths": ["**"], "stack": "typescript"}]


class ProseSnippetTest(unittest.TestCase):
    def test_python_banned_import_becomes_a_ruff_banned_api_entry(self):
        got = prose(run({**PY, "AGENTS.md": "- Never import `app.dev.*` modules outside tests.\n"}, PY_COMPS))
        self.assertEqual(got[0]["bans"], ["app.dev"])
        self.assertIn('ruff `banned-api` (TID251): `"app.dev".msg = "AGENTS.md:1"`', got[0]["text"])
        # the line exempts tests: the snippet carries the exemption
        self.assertIn('`"**/tests/**" = ["TID251"]` under `[tool.ruff.lint.per-file-ignores]`', got[0]["text"])

    def test_a_scope_the_snippet_cannot_express_gives_no_snippet(self):
        for line in ("- Never import `app.dev` outside tests, or outside non-development logic.\n",
                     "- Never import `app.dev` except in the CLI.\n", "- Never import `app.dev` inside handlers.\n",
                     "- Never import `app.dev` only in scripts.\n"):
            got = prose(run({**PY, "AGENTS.md": line}, PY_COMPS))
            self.assertNotIn("bans", got[0], line)
        # a nested Python instruction file: ruff's banned-api cannot be scoped to its folder
        got = prose(run({**PY, "app/AGENTS.md": "- Never import `app.dev`.\n"}, PY_COMPS))
        self.assertNotIn("bans", got[0])

    def test_a_nested_typescript_rule_is_scoped_to_its_folder_and_tests_exempted(self):
        got = prose(run({**TS, "web/unit/AGENTS.md": "- Do not import from `@playwright/test`.\n",
                         "web/AGENTS.md": "- Never import from `node:fs` outside tests.\n"}, TS_COMPS))
        text = {f["evidence"]: f["text"] for f in got}
        self.assertIn('in a config block with `"files": ["web/unit/**"]`', text["web/unit/AGENTS.md:1"])
        self.assertIn('`"files": ["web/**"]`', text["web/AGENTS.md:1"])
        self.assertIn('`"ignores": ["**/tests/**", "**/*.test.*"]`', text["web/AGENTS.md:1"])

    def test_scaffold_and_example_instruction_files_are_no_rule_of_this_repo(self):
        for path in ("packages/cli/app-template/example/files/AGENTS.md", "templates/x/AGENTS.md",
                     "scaffold/AGENTS.md", "tests/fixtures/AGENTS.md", "vendor/lib/CLAUDE.md", "generated/AGENTS.md"):
            self.assertEqual(prose(run({**TS, path: "- Never import from `x`.\n"}, TS_COMPS)), [], path)

    def test_python_layer_rule_becomes_an_import_linter_contract(self):
        got = prose(run({**PY, "AGENTS.md": "- `app.core` must never import `app.cli`.\n"}, PY_COMPS))
        self.assertIn('import-linter: a `forbidden` contract, source_modules ["app.core"], '
                      'forbidden_modules ["app.cli"]', got[0]["text"])

    def test_typescript_import_list_and_never_from(self):
        got = prose(run({**TS, "AGENTS.md": "- Do not import from `@playwright/test` or `#e2e`.\n"
                         "- Import icons from `ui/icon`, never directly from `@tabler/icons-react`.\n"
                         "- Never `import ... from 'path'`.\n"}, TS_COMPS))
        self.assertEqual([f["bans"] for f in got], [["@playwright/test", "#e2e"], ["@tabler/icons-react"], ["path"]])
        self.assertIn('`no-restricted-imports`: `["error", {"paths": ["@playwright/test", "#e2e"]}]`', got[0]["text"])

    def test_a_wildcard_is_a_pattern_and_a_named_global_a_restricted_global(self):
        got = prose(run({**TS, "AGENTS.md": "- Don't add imports from other `@acme/*` packages.\n"
                         "- Never use the global `window` in src.\n"}, TS_COMPS))
        self.assertIn('{"patterns": ["@acme/*"]}', got[0]["text"])
        self.assertIn('`no-restricted-globals`: `["error", "window"]`', got[1]["text"])

    def test_no_concrete_name_no_snippet(self):
        for line in ("- Never use runtime-specific APIs; prefer web standard APIs.\n",
                     "- Non-GraphQL code must never import from the `graphql` layer.\n",
                     "- Never deep-import from `src/`.\n", "- Never use `instance.save()` in a loop.\n"):
            got = prose(run({**TS, "AGENTS.md": line}, TS_COMPS))
            for f in got:  # a line naming no construct gives no finding at all
                self.assertNotIn("bans", f, line)
                self.assertNotIn("no-restricted", f["text"])

    def test_a_ban_the_lint_config_already_holds_gets_no_snippet(self):
        got = prose(run({**TS, "AGENTS.md": "- Never import from `ivya`.\n",
                         ".oxlintrc.json": json.dumps({"rules": {"no-restricted-imports": ["error", "ivya"]}})},
                        TS_COMPS))
        self.assertEqual(got, [])  # enforced already, so no finding at all

    def test_conduct_lines_are_no_prose_rule(self):
        got = prose(run({**PY, "AGENTS.md": "- Never push to main; open a PR.\n- Always write commit messages in "
                         "English.\n- Avoid explanations unless asked.\n- Never edit a closed issue.\n"
                         "- Never call api0 directly.\n"}, PY_COMPS))
        self.assertEqual([f["evidence"] for f in got], ["AGENTS.md:5"])

    def test_every_rule_is_listed_in_file_order(self):
        rules = "".join(f"- Never call api{i} directly.\n" for i in range(3)) + "- Never import `app.dev`.\n"
        got = prose(run({**PY, "CLAUDE.md": rules}, PY_COMPS))
        self.assertEqual([f["evidence"] for f in got], [f"CLAUDE.md:{n}" for n in range(1, 5)])
        self.assertEqual(got[3]["bans"], ["app.dev"])

    def test_the_finding_shape_is_kept_without_a_snippet(self):
        got = prose(run({**PY, "AGENTS.md": "- Never call api0 directly.\n"}, PY_COMPS))
        self.assertEqual(sorted(got[0]), ["component", "evidence", "headline", "kind", "sources", "text"])


BASE_RULE = {"overrides": [{"files": ["src/**/*.ts"], "rules": {"@typescript-eslint/no-restricted-imports": [
    "error", {"patterns": [{"group": ["@acme/app"], "message": "must be independent"}]}]}}]}
EXTENDS = json.dumps({"extends": ["../eslintrc.base.json"]})
MONO = {"package.json": json.dumps({"name": "mono", "workspaces": ["packages/*"]}), "tsconfig.json": "{}\n",
        "packages/eslintrc.base.json": json.dumps(BASE_RULE, indent=2) + "\n",
        **{f"packages/{p}/package.json": json.dumps({"name": f"@acme/{p}"}) for p in ("app", "common", "math", "utils")},
        **{f"packages/{p}/src/i.ts": "x\n" for p in ("app", "common", "math", "utils")},
        "packages/common/.eslintrc.json": EXTENDS}
MONO_COMPS = [{"name": p, "paths": [f"packages/{p}/**"], "stack": "typescript"} for p in ("app", "common", "math", "utils")]


class ExtendRuleTest(unittest.TestCase):
    def test_siblings_without_the_shared_rule_are_told_to_extend_it(self):
        result = run(MONO, MONO_COMPS)
        want = ("Extend `@typescript-eslint/no-restricted-imports` at `packages/eslintrc.base.json:8` to "
                "packages/math, packages/utils, as packages/common/.eslintrc.json does.")
        for name in ("math", "utils"):
            got = check(result, name, "l1.boundaries_declared")
            if got["result"] == "fail":
                self.assertEqual(got["remedy"], want)
        self.assertTrue(any(g["remedy"] == want for g in result["gaps"]), result["gaps"])
        # the package the rule protects is named in the rule's own text: never told to extend it
        self.assertNotIn("Extend", check(result, "app", "l1.boundaries_declared")["remedy"])

    def test_no_shared_rule_no_extend(self):
        files = {k: v for k, v in MONO.items() if k != "packages/common/.eslintrc.json"}
        self.assertFalse(any("Extend" in g["remedy"] for g in run(files, MONO_COMPS)["gaps"]))


class GenericRemedyTest(unittest.TestCase):
    def test_the_stack_native_tool_first_then_encode(self):
        py = check(run(PY, PY_COMPS), "root", "l1.banned_api_list")["remedy"]
        self.assertTrue(py.startswith("Add a ruff `banned-api` (TID251) table"), py)
        self.assertTrue(py.endswith("or write one with /slop-dr:encode."), py)
        ts = check(run(TS, TS_COMPS), "root", "l1.banned_api_list")["remedy"]
        self.assertIn("`no-restricted-imports`", ts)
        self.assertLess(ts.index("no-restricted"), ts.index("/slop-dr:encode"))
        self.assertIn("import-linter", check(run(PY, PY_COMPS), "root", "l1.boundaries_declared")["remedy"])

    def test_a_generic_stack_keeps_the_plugin_remedy(self):
        got = check(run({"README.md": "x\n"}, [{"name": "root", "paths": ["**"], "stack": "generic"}]),
                    "root", "l1.banned_api_list")
        self.assertIn(got["remedy"], ("", "Add a banned-API list for this component with /slop-dr:encode."))


class ExtractTest(unittest.TestCase):
    def test_bans_reads_only_names_after_the_ban(self):
        self.assertEqual(findings.prose_bans("- Use `pathe`; never import from `path`.")[0], ["path"])
        self.assertEqual(findings.prose_bans("- Always import from `x`.")[0], [])
        # a negation before "exported from" names no banned import
        self.assertEqual(findings.prose_bans("- A definition not exported from `src/index.ts` is never loaded.")[0], [])


if __name__ == "__main__":
    unittest.main()
