"""Structural reading bugs."""
import json
import unittest

from slopdr.adapters import parse_buildkite, parse_workflow, yaml_doc
from tests.test_closed_world import checks, job
from tests.test_runners_tools import facts_of


def wf(steps):
    return "on: [push]\njobs:\n  a:\n    runs-on: x\n    steps:\n" + steps


def cmds(steps):
    return [c for c, _ in parse_workflow(wf(steps))["runs"]]


class YamlScalarTest(unittest.TestCase):
    """Every line of a multi-line `run:` scalar is read, as YAML folds it."""

    def test_a_plain_scalar_goes_on_over_its_indented_lines(self):
        steps = ("      - name: check\n        run: cd web && npm run lint &&\n          npm run check\n"
                 "        env:\n          A: 1\n")
        self.assertEqual(cmds(steps), ["npm run lint", "npm run check"])

    def test_a_plain_scalar_on_the_line_after_its_key(self):
        self.assertEqual(cmds("      - run:\n          ruff check .\n"), ["ruff check ."])

    def test_a_nested_mapping_is_no_scalar(self):
        text = ("on: [push]\njobs:\n  a:\n    defaults:\n      run:\n        working-directory: web\n"
                "    steps:\n      - run: eslint .\n")
        self.assertEqual([c for c, _ in parse_workflow(text)["runs"]], ["eslint ."])

    def test_a_comment_line_ends_a_plain_scalar(self):
        self.assertEqual(cmds("      - run: eslint .\n          # tsc -p .\n"), ["eslint ."])

    def test_a_folded_block_folds_lines_and_keeps_paragraphs(self):
        steps = "      - run: >-\n          eslint\n          --max-warnings 0 .\n\n          tsc -p .\n"
        self.assertEqual(cmds(steps), ["eslint --max-warnings 0 .", "tsc -p ."])

    def test_a_folded_block_keeps_more_indented_lines(self):
        steps = "      - run: >\n          eslint .\n            tsc -p .\n"
        self.assertEqual(cmds(steps), ["eslint .", "tsc -p ."])

    def test_a_literal_block_with_an_indentation_indicator(self):
        self.assertEqual(cmds("      - run: |2\n          go vet ./...\n          go test ./...\n"),
                         ["go vet ./...", "go test ./..."])

    def test_a_single_quoted_scalar_over_two_lines(self):
        self.assertEqual(cmds("      - run: 'pytest\n          tests'\n"), ["pytest tests"])

    def test_a_double_quoted_scalar_keeps_a_hash_and_drops_its_comment(self):
        self.assertEqual(cmds('      - run: "mypy src # x\n          lib" # note\n'), ["mypy src # x lib"])

    def test_an_unclosed_quote_is_read_as_written(self):
        self.assertEqual(cmds("      - run: 'pytest\n      - run: eslint .\n"), ["'pytest", "eslint ."])

    def test_a_pipeline_document_folds_scalars(self):
        doc = yaml_doc('a:\n  script: make\n    lint\n  b: >\n    x\n    y\n\n    z\n  c: "q\n    r"\n  d:\n    - e\n')
        self.assertEqual(doc, {"a": {"script": "make lint", "b": "x y\nz", "c": "q r", "d": ["e"]}})

    def test_a_buildkite_command_over_two_lines(self):
        runs = parse_buildkite("steps:\n  - command: make\n      lint\n  - command: >\n      go vet\n      ./...\n")
        self.assertEqual([c for c, _ in runs["runs"]], ["make lint", "go vet ./..."])


def restricted(*patterns, files=("*.ts",)):
    return {"files": list(files), "rules": {"no-restricted-imports": ["error", {"patterns": list(patterns)}]}}


def monorepo(own_overrides, root_rules=None):
    """A legacy-ESLint Nx layout: a root config (lodash ban for every source file) each package extends."""
    root = {"root": True, "overrides": [restricted("lodash", "lodash/*", files=("*.ts", "*.js"))]}
    if root_rules:
        root["overrides"].append(root_rules)
    out = {".eslintrc.json": json.dumps(root),
           "package.json": json.dumps({"name": "root", "private": True, "workspaces": ["packages/*"]})}
    for name in ("core", "server", "web"):
        out[f"packages/{name}/package.json"] = json.dumps({"name": f"@acme/{name}", "scripts": {"lint": "eslint ."}})
        out[f"packages/{name}/src/index.ts"] = "export const x = 1;\n"
        out[f"packages/{name}/src/deep/util.ts"] = "export const y = 1;\n"
        out[f"packages/{name}/.eslintrc.json"] = json.dumps(
            {"extends": ["../../.eslintrc.json"], "overrides": own_overrides if name == "core" else []})
    return out


CORE = {"name": "core", "stack": "typescript", "paths": ["packages/core/**"]}


class RestrictedImportsTest(unittest.TestCase):
    """A ban of workspace packages only is a boundary, and the nearest config's rule
    replaces the inherited one for the files it matches."""

    def facts(self, own, root_rules=None):
        return facts_of("typescript", monorepo(own, root_rules), CORE)

    def test_a_package_ban_of_siblings_replaces_the_root_lodash_ban(self):
        got = self.facts([restricted("@acme/server", "@acme/web*")])
        self.assertEqual(got["boundaries"], "eslint")
        self.assertFalse(got["banned_api"])

    def test_without_its_own_rule_the_root_ban_applies(self):
        got = self.facts([])
        self.assertTrue(got["banned_api"])
        self.assertFalse(got["boundaries"])

    def test_a_third_party_name_among_the_siblings_is_a_banned_api(self):
        got = self.facts([restricted("@acme/server", "moment")])
        self.assertTrue(got["banned_api"])

    def test_an_override_for_some_files_leaves_the_root_ban_on_the_others(self):
        own = [restricted("@acme/server", files=("src/deep/*.ts",))]
        self.assertTrue(self.facts(own)["banned_api"])

    def test_a_nearer_off_switches_the_inherited_ban_off(self):
        own = [{"files": ["*.ts"], "rules": {"no-restricted-imports": "off"}}]
        self.assertFalse(self.facts(own)["banned_api"])

    def test_a_root_ban_of_a_package_extended_by_the_package_is_no_boundary(self):
        root = {"files": ["*.ts"], "rules": {"no-restricted-imports": ["error", {"patterns": ["@acme/server"]}]}}
        files = monorepo([])
        files[".eslintrc.json"] = json.dumps({"root": True, "overrides": [root]})
        self.assertFalse(facts_of("typescript", files, CORE)["boundaries"])

    def test_a_ban_of_the_own_package_only_is_no_boundary(self):
        self.assertFalse(self.facts([restricted("@acme/core")])["boundaries"])

    def test_group_patterns_of_sibling_packages(self):
        own = [{"files": ["*.ts"], "rules": {"no-restricted-imports": [
            "error", {"patterns": [{"group": ["@acme/server", "@acme/web/**"], "message": "no"}]}]}}]
        self.assertEqual(self.facts(own)["boundaries"], "eslint")

    def test_an_exact_paths_entry_or_a_subpath_is_an_api_surface(self):
        exact = [{"files": ["*.ts"], "rules": {"no-restricted-imports": [
            "error", {"paths": [{"name": "@acme/server", "message": "import a subpath"}]}]}}]
        self.assertFalse(self.facts(exact)["boundaries"])
        self.assertFalse(self.facts([restricted("@acme/server/testing")])["boundaries"])



GOLANGCI = ('version: "2"\nlinters:\n  enable:\n    - depguard\n    - forbidigo\n  settings:\n    forbidigo:\n'
            '      forbid:\n        - pattern: ^print$\n    depguard:\n      rules:\n        main:\n          deny:\n'
            '            - pkg: io/ioutil\n              desc: old\n')


def go_repo(workflow):
    return {"go.mod": "module example.com/x\n\ngo 1.22\n", "main.go": "package main\n\nfunc main() {}\n",
            "ext/go.mod": "module example.com/x/ext\n\ngo 1.22\n", "ext/ext.go": "package ext\n",
            ".golangci.yml": GOLANGCI, **({".github/workflows/ci.yml": workflow} if workflow else {})}


GO_COMPS = [{"name": "root", "stack": "go", "paths": ["**"]}, {"name": "ext", "stack": "go", "paths": ["ext/**"]}]


class GolangciReachTest(unittest.TestCase):
    """golangci-lint rule credit only for a Go module (a nested `ext` one) a golangci-lint run reaches."""

    def facts(self, workflow, name):
        return facts_of("go", go_repo(workflow), next(c for c in GO_COMPS if c["name"] == name))

    def test_a_root_run_stops_at_the_nested_module(self):
        got = self.facts(wf("      - run: golangci-lint run ./...\n"), "ext")
        self.assertFalse(got["banned_api"])
        self.assertFalse(got["custom_rules"])
        self.assertEqual(got["linter"], "golangci-lint")

    def test_the_unreached_rules_are_unknown_not_failed(self):
        files = go_repo(wf("      - run: golangci-lint run ./...\n"))
        got = checks(files, "ext", GO_COMPS)
        self.assertEqual(got["l1.banned_api_list"]["result"], "unknown")
        self.assertIn("nested go.mod", got["l1.banned_api_list"]["detail"])

    def test_the_root_module_keeps_its_credit(self):
        self.assertTrue(self.facts(wf("      - run: golangci-lint run ./...\n"), "root")["banned_api"])

    def test_a_run_in_the_nested_module_reaches_it(self):
        steps = "      - run: golangci-lint run ./...\n        working-directory: ext\n"
        self.assertTrue(self.facts(wf(steps), "ext")["banned_api"])

    def test_the_action_at_the_root_stops_at_the_nested_module(self):
        steps = "      - uses: golangci/golangci-lint-action@v8\n"
        self.assertFalse(self.facts(wf(steps), "ext")["banned_api"])

    def test_no_ci_read_keeps_the_credit(self):
        self.assertTrue(self.facts(None, "ext")["banned_api"])



BIOME = json.dumps({"linter": {"enabled": True, "rules": {"style": {"noRestrictedImports": {
    "level": "error", "options": {"paths": {"lodash": "use lodash-es"}}}}}}})


def biome_repo(docs_scripts, ci_command):
    return {"biome.json": BIOME, "package.json": json.dumps({"name": "root", "private": True}),
            "site/package.json": json.dumps({"name": "site", "scripts": {"lint": "biome lint ."}}),
            "site/src/a.ts": "export const a = 1;\n",
            "docs/package.json": json.dumps({"name": "docs", "scripts": docs_scripts}),
            "docs/src/b.ts": "export const b = 1;\n", ".github/workflows/ci.yml": wf(f"      - run: {ci_command}\n")}


DOCS = {"name": "docs", "stack": "typescript", "paths": ["docs/**"]}


class BiomeLintRunTest(unittest.TestCase):
    """Biome's rules count only where a Biome lint run reaches."""

    def test_format_only_earns_no_ban(self):
        files = biome_repo({"fmt": "biome format ."}, "cd docs && npm run fmt")
        self.assertFalse(facts_of("typescript", files, DOCS)["banned_api"])

    def test_a_check_run_that_reaches_keeps_the_ban(self):
        files = biome_repo({"fmt": "biome format .", "check": "biome check ."}, "cd docs && npm run check")
        self.assertTrue(facts_of("typescript", files, DOCS)["banned_api"])

    def test_another_folders_lint_run_does_not_reach(self):
        files = biome_repo({"fmt": "biome format ."}, "cd site && npm run lint")
        self.assertFalse(facts_of("typescript", files, DOCS)["banned_api"])

    def test_no_biome_run_read_keeps_the_ban(self):
        files = biome_repo({"build": "tsc"}, "cd docs && npm run build")
        files["site/package.json"] = json.dumps({"name": "site"})
        self.assertTrue(facts_of("typescript", files, DOCS)["banned_api"])



TS_COMPS = [{"name": n, "paths": [f"{n}/**"], "stack": "typescript", "kind": "library"} for n in ("app", "tools")]


def ts_tests(command, extra=None):
    files = {"package.json": json.dumps({"name": "root", "private": True}),
             "app/package.json": json.dumps({"name": "app"}), "app/src/a.ts": "export const a = 1;\n",
             "app/src/a.test.ts": "test('a', () => {});\n", "tools/x.ts": "export const x = 1;\n",
             "tools/x.test.ts": "test('x', () => {});\n", ".github/workflows/ci.yml": job(command), **(extra or {})}
    return {n: checks(files, n, TS_COMPS)["l3.verify_in_ci"]["result"] for n in ("app", "tools")}


class NamedTestPathTest(unittest.TestCase):
    """A test run naming paths runs the tests there."""

    def test_bun_test_of_one_file(self):
        self.assertEqual(ts_tests("bun test tools/x.test.ts"), {"app": "fail", "tools": "pass"})

    def test_bun_test_of_a_folder(self):
        self.assertEqual(ts_tests("bun test ./tools"), {"app": "fail", "tools": "pass"})

    def test_bun_test_with_no_path_runs_everything(self):
        self.assertEqual(ts_tests("bun test"), {"app": "pass", "tools": "pass"})

    def test_vitest_run_of_a_folder(self):
        self.assertEqual(ts_tests("npx vitest run app"), {"app": "pass", "tools": "fail"})

    def test_a_vitest_filter_naming_no_path_narrows_nothing(self):
        self.assertEqual(ts_tests("npx vitest run --reporter verbose a"), {"app": "pass", "tools": "pass"})

    def test_vitest_on_another_folders_config_is_not_credited(self):
        got = ts_tests("cd app && npx vitest run --config ../tools/vitest.config.ts",
                       {"tools/vitest.config.ts": "export default { test: { include: ['x.test.ts'] } };\n"})
        self.assertNotEqual(got["app"], "pass")



def npm_repo(workflow):
    return {"package.json": json.dumps({"name": "root", "private": True, "workspaces": ["packages/*"],
                                        "scripts": {"lint": "npm run lint -w packages/a"}}),
            "packages/a/package.json": json.dumps({"name": "a-lib", "scripts": {"lint": "eslint src"}}),
            "packages/a/eslint.config.js": "export default [{ rules: { 'no-console': 'error' } }];\n",
            "packages/a/src/index.ts": "export const a = 1;\n", ".github/workflows/ci.yml": workflow}


A_COMP = [{"name": "a", "paths": ["packages/a/**"], "stack": "typescript", "kind": "library"}]


class NpmWorkspaceTest(unittest.TestCase):
    """`npm -w <dir>` runs the script in that workspace; registry queries are inert; a
    deploy-only job gates nothing."""

    def result(self, workflow, check="l2.linter_in_ci"):
        return checks(npm_repo(workflow), "a", A_COMP)[check]["result"]

    def test_workspace_by_directory(self):
        self.assertEqual(self.result(job("npm run lint")), "pass")

    def test_workspace_flag_forms(self):
        self.assertEqual(self.result(job("npm run lint --workspace=packages/a")), "pass")
        self.assertEqual(self.result(job("npm run lint --workspaces")), "pass")

    def test_registry_query_is_inert(self):
        self.assertEqual(self.result(job("npm view a-lib version", "./tools/check.sh lint")), "unknown")
        self.assertEqual(self.result(job("npm view a-lib version")), "fail")

    def test_a_deploy_only_job_holds_nothing_unknown(self):
        text = ("on: [push, pull_request]\njobs:\n  publish:\n    runs-on: x\n    if: >-\n"
                "      github.event_name == 'workflow_dispatch' ||\n"
                "      contains(github.event.head_commit.message, '[deploy]')\n    steps:\n"
                "      - run: ./tools/release.sh\n")
        self.assertEqual(self.result(text), "fail")

    def test_deploy_terms(self):
        from slopdr.adapters import _deploy_only

        def deploy(cond):
            return _deploy_only(["  j:", "    runs-on: x", f"    if: {cond}", "    steps:"])
        self.assertTrue(deploy("startsWith(github.ref, 'refs/tags/')"))
        self.assertTrue(deploy("(github.event_name == 'release' || github.ref_type == 'tag') && github.repository == 'a/b'"))
        self.assertFalse(deploy("github.event_name == 'release' || github.event_name == 'pull_request'"))
        self.assertFalse(deploy("!contains(github.event.head_commit.message, '[skip ci]')"))
        self.assertFalse(deploy("github.repository == 'a/b'"))



GO_ROOT = [{"name": "root", "stack": "go", "paths": ["**"]}]
GO_SRC = {"go.mod": "module example.com/x\n\ngo 1.22\n", "main.go": "package main\n\nfunc main() {}\n"}


class FetchedConfigTest(unittest.TestCase):
    """A golangci-lint config CI downloads is a linter whose rules are unknown;
    `go run <module>/staticcheck@v` is staticcheck."""

    def test_downloaded_config_is_configured_and_its_rules_unknown(self):
        files = {**GO_SRC, ".github/workflows/ci.yml": job(
            "curl -fsSL https://example.com/shared/.golangci.yml -o .golangci.yml", "golangci-lint run ./...")}
        got = checks(files, "root", GO_ROOT)
        self.assertEqual(got["l2.linter_configured"]["result"], "pass")
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass")
        for cid in ("l1.banned_api_list", "l2.custom_rules_present"):
            self.assertEqual(got[cid]["result"], "unknown", cid)

    def test_a_make_recipe_downloading_the_config(self):
        files = {**GO_SRC, "Makefile": "URL := https://raw.example.com/ci/.golangci.yml\nlint:\n"
                                       "\tcurl -fsSL $(URL) -o build/lint.yml\n\tgolangci-lint run -c build/lint.yml\n",
                 ".github/workflows/ci.yml": job("make lint")}
        got = checks(files, "root", GO_ROOT)
        self.assertEqual(got["l2.linter_configured"]["result"], "pass")
        self.assertEqual(got["l1.banned_api_list"]["result"], "unknown")

    def test_no_download_keeps_no_linter(self):
        files = {**GO_SRC, ".github/workflows/ci.yml": job("curl -fsSL https://example.com/x.sh -o x.sh")}
        self.assertNotEqual(checks(files, "root", GO_ROOT)["l1.banned_api_list"]["result"], "unknown")

    def test_staticcheck_by_go_run(self):
        from slopdr.adapters import tool_at
        self.assertEqual(tool_at("go run honnef.co/go/tools/cmd/staticcheck@v0.7.0 ./...", "staticcheck"),
                         ["staticcheck", "./..."])
        self.assertIsNone(tool_at("go run ./tools/staticcheck", "staticcheck"))



class ByteOrderMarkTest(unittest.TestCase):
    """A JSON config starting with a UTF-8 BOM is read."""

    def test_a_tsconfig_with_a_bom_is_strict(self):
        files = {"tsconfig.json": "\ufeff" + json.dumps({"compilerOptions": {"strict": True}}),
                 "package.json": "\ufeff" + json.dumps({"name": "app", "scripts": {"typecheck": "tsc --noEmit"}}),
                 "src/a.ts": "export const a = 1;\n", ".github/workflows/ci.yml": job("npm run typecheck")}
        got = checks(files, "app", [{"name": "app", "paths": ["**"], "stack": "typescript", "kind": "library"}])
        self.assertEqual(got["l2.typechecker_strict"]["result"], "pass")
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass")



def depguard(files):
    return ('version: "2"\nlinters:\n  enable:\n    - depguard\n  settings:\n    depguard:\n      rules:\n'
            '        isolation:\n          list-mode: lax\n          files:\n' + "".join(
                f"            - {f}\n" for f in files) + '          deny:\n            - pkg: example.com/x\n'
            '              desc:\n                core must not import the app;\n                keep it apart\n')


class DepguardScopeTest(unittest.TestCase):
    """A depguard deny of the module's own packages is a boundary where its `files` globs reach the folder."""

    def boundaries(self, globs):
        files = {**GO_SRC, "core/core.go": "package core\n", ".golangci.yml": depguard(globs),
                 ".github/workflows/ci.yml": job("golangci-lint run ./...")}
        return facts_of("go", files, GO_ROOT[0])["boundaries"]

    def test_relative_globs_match_nothing(self):
        # depguard matches `files` on the absolute path: golangci-lint 2.16 reports nothing with `core/*.go`
        self.assertFalse(self.boundaries(["core/*.go", "core/**/*.go"]))

    def test_base_path_globs_reach_the_folder(self):
        self.assertEqual(self.boundaries(["${base-path}/core/*.go"]), "depguard")

    def test_absolute_style_globs_still_read(self):
        self.assertEqual(self.boundaries(["**/core/*.go"]), "depguard")

    def test_a_glob_matching_no_file_is_no_boundary(self):
        self.assertFalse(self.boundaries(["other/*.go"]))



class ShellWordsTest(unittest.TestCase):
    """`(( ))` and `[[ ]]` are one test, case alternatives no command."""

    def test_arithmetic_and_tests_are_not_split(self):
        from slopdr.adapters import split_commands
        text = ('if (( DOW >= 1 && DOW <= 5 )) && (( H < 19 )); then\n  echo yes\nfi\n'
                '[[ -n "$A" && "$B" == x ]] && npm test\nx=$((a && b)) && make')
        self.assertEqual(split_commands(text, pipes=False), [
            "if (( DOW >= 1 && DOW <= 5 ))", "(( H < 19 ))", "then", "echo yes", "fi", '[[ -n "$A" && "$B" == x ]]',
            "npm test", "x=$((a && b))", "make"])

    def test_case_alternatives_with_spaces_are_a_pattern(self):
        from slopdr.adapters import split_commands
        text = 'case "$A:$B" in\n  ok:true | ok:false) ;;\n  *) echo bad; exit 1 ;;\nesac'
        for pipes in (False, True):
            self.assertEqual(split_commands(text, pipes=pipes), ['case "$A:$B" in', "echo bad", "exit 1", "esac"])

    def test_they_hold_no_check_unknown(self):
        steps = ('if (( DOW >= 1 && DOW <= 5 )); then echo ok; fi\n'
                 'case "$A:$B" in\n  ok:true | ok:false) ;;\n  *) exit 1 ;;\nesac')
        files = {**GO_SRC, "main_test.go": "package main\n\nimport \"testing\"\n\nfunc TestA(t *testing.T) {}\n",
                 ".github/workflows/ci.yml": "on: [push]\njobs:\n  a:\n    runs-on: x\n    steps:\n"
                 "      - run: |\n" + "".join(f"          {line}\n" for line in steps.splitlines())}
        self.assertEqual(checks(files, "root", GO_ROOT)["l3.verify_in_ci"]["result"], "fail")


if __name__ == "__main__":
    unittest.main()
