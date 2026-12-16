"""Tool configs: cases on invented files."""
import json
import unittest

from tests.test_closed_world import checks, job
from tests.test_runners_tools import facts_of

TS_COMP = [{"name": "root", "stack": "typescript", "paths": ["**"]}]


class NamesTest(unittest.TestCase):
    """A `next build <dir>` whose folders are outside the lookup dirs gives no KeyError."""

    def test_next_build_in_unindexed_folder(self):
        pkg = {"name": "r", "scripts": {"build": "next build site/app"}, "dependencies": {"next": "15.0.0"}}
        got = checks({"package.json": json.dumps(pkg), "tsconfig.json": '{"compilerOptions": {"strict": true}}',
                      "site/app/src/page.tsx": "x\n", ".github/workflows/ci.yml": job("npm run build")},
                     comps=TS_COMP)
        self.assertIn(got["l2.typechecker_in_ci"]["result"], ("pass", "fail", "unknown"))


def dts_repo(tsconfig):
    return {"package.json": json.dumps({"name": "lib", "scripts": {"build": "tsdown --dts"}}),
            "tsconfig.json": json.dumps(tsconfig), "src/index.ts": "export const a = 1\n",
            ".github/workflows/ci.yml": job("npm run build")}


class DtsTest(unittest.TestCase):
    """A tsdown/tsup dts build under isolatedDeclarations (set, or maybe set by an unread base) is no type
    check."""

    def test_unread_base_is_undecided(self):
        got = facts_of("typescript", dts_repo({"extends": "@acme/tsconfig/shared"}), TS_COMP[0])
        self.assertIs(got["dts_unchecked"][1], False)

    def test_isolated_declarations_decided(self):
        got = facts_of("typescript", dts_repo({"compilerOptions": {"isolatedDeclarations": True}}), TS_COMP[0])
        self.assertIs(got["dts_unchecked"][1], True)

    def test_plain_config_credited(self):
        got = facts_of("typescript", dts_repo({"compilerOptions": {"strict": True}}), TS_COMP[0])
        self.assertIsNone(got["dts_unchecked"])



ESLINT = """
const shared = [
  { group: ['**/*/core/**'], message: 'use the package' },
  { regex: '^@acme/data/(?!public).+', message: 'entry points only' },
];
export default [
  { rules: { 'no-restricted-imports': ['error', { patterns: shared }] } },
  { files: ['packages/app/src/ui/**/*.ts'], rules: { 'no-restricted-imports': ['error', { patterns: shared }] } },
];
"""


def eslint_repo():
    files = {"package.json": json.dumps({"name": "r", "workspaces": ["packages/*"], "scripts": {"lint": "eslint ."},
                                         "devDependencies": {"eslint": "^9"}}),
             "eslint.config.mjs": ESLINT, ".github/workflows/ci.yml": job("npm run lint")}
    for p in ("app", "core", "data", "util"):
        files[f"packages/{p}/package.json"] = json.dumps({"name": f"@acme/{p}"})
        files[f"packages/{p}/src/ui/a.ts"] = "export const a = 1\n"
    comps = [{"name": p, "stack": "typescript", "paths": [f"packages/{p}/**"]} for p in ("app", "util")]
    return files, comps


class ConstPatternsTest(unittest.TestCase):
    """Restricted-import patterns read through a same-file const: a scoped block reaching another package is a
    boundary; an unscoped subpath ban is a banned-API list."""

    def test_scoped_block_is_boundary(self):
        files, comps = eslint_repo()
        got = checks(files, name="app", comps=comps)
        self.assertEqual(got["l1.boundaries_declared"]["result"], "pass", got["l1.boundaries_declared"]["detail"])
        self.assertEqual(got["l1.boundaries_in_ci"]["result"], "pass")

    def test_unscoped_subpath_ban_is_banned_api(self):
        files, comps = eslint_repo()
        got = checks(files, name="util", comps=comps)
        self.assertEqual(got["l1.banned_api_list"]["result"], "pass", got["l1.banned_api_list"]["detail"])
        self.assertNotEqual(got["l1.boundaries_declared"]["result"], "pass")


class OxlintExtendsTest(unittest.TestCase):
    """oxlint `extends` is followed; a jsPlugin by relative path there is the repo's own rules."""

    def test_extends_local_plugin(self):
        files = {"package.json": json.dumps({"name": "a", "scripts": {"lint": "oxlint"}}),
                 "src/a.ts": "x\n", ".oxlintrc.json": '{"extends": ["./config/base.json"], "rules": {}}',
                 "config/base.json": '{"jsPlugins": [{"name": "own", "specifier": "./plugin/index.js"}],'
                                     ' "rules": {"own/rule": "error"}}',
                 "config/plugin/index.js": "export default {}\n", ".github/workflows/ci.yml": job("npm run lint")}
        # the shared config alone sets the plugin's rules: they may be ports of generic ones, so unknown
        self.assertEqual(checks(files, comps=TS_COMP)["l2.custom_rules_present"]["result"], "unknown")
        # the component's own config sets one: the repo's own rule
        files[".oxlintrc.json"] = '{"extends": ["./config/base.json"], "rules": {"own/other": "error"}}'
        self.assertEqual(checks(files, comps=TS_COMP)["l2.custom_rules_present"]["result"], "pass")

    def test_no_extends_no_credit(self):
        files = {"package.json": json.dumps({"name": "a", "scripts": {"lint": "oxlint"}}),
                 "src/a.ts": "x\n", ".oxlintrc.json": '{"rules": {}}', ".github/workflows/ci.yml": job("npm run lint")}
        self.assertNotEqual(checks(files, comps=TS_COMP)["l2.custom_rules_present"]["result"], "pass")


class GolangciConfigFlagTest(unittest.TestCase):
    """A golangci config named by `-c` (no leading dot) is read."""

    def test_make_recipe_config(self):
        files = {"go.mod": "module example.com/m\n\ngo 1.22\n", "main.go": "package main\n",
                 "golangci.yml": "version: \"2\"\nlinters:\n  enable:\n    - govet\n",
                 "Makefile": "lint:\n\tgolangci-lint run -c ./golangci.yml ./...\n",
                 ".github/workflows/ci.yml": job("make lint", "go test ./...")}
        got = checks(files, comps=[{"name": "root", "stack": "go", "paths": ["**"]}])
        self.assertEqual(got["l2.linter_configured"]["result"], "pass", got["l2.linter_configured"]["detail"])


class StrictTest(unittest.TestCase):
    """A config with references that checks its own files is judged itself (TS 6 strict default);
    typescript-strict-plugin run by tsc-strict credits strict when no file opts out."""

    def ts6(self, extra=None, tsconfig=None, script="tsc -b"):
        files = {"package.json": json.dumps({"name": "a", "scripts": {"typecheck": script},
                                             "devDependencies": {"typescript": "^6.0.0"}}),
                 "tsconfig.json": json.dumps(tsconfig or {"references": [{"path": "./lib"}], "include": ["src"]}),
                 "lib/tsconfig.json": '{"compilerOptions": {"strict": false}, "include": ["."]}', "lib/x.ts": "x\n",
                 "src/a.ts": "x\n", ".github/workflows/ci.yml": job("npm run typecheck"), **(extra or {})}
        return checks(files, comps=[{"name": "root", "stack": "typescript", "paths": ["src/**", "*.json"]}])

    def test_references_and_include_default_strict(self):
        self.assertEqual(self.ts6()["l2.typechecker_strict"]["result"], "pass")

    def plugin(self, hole=False):
        cfg = {"compilerOptions": {"strict": False, "plugins": [{"name": "typescript-strict-plugin", "paths": ["."]}]},
               "include": ["src"]}
        return self.ts6({"src/b.ts": "// @ts-strict-ignore\nx\n"} if hole else None, cfg, "tsc -b && tsc-strict")

    def test_strict_plugin_credits_strict(self):
        got = self.plugin()["l2.typechecker_strict"]
        self.assertEqual(got["result"], "pass", got["detail"])

    def test_strict_plugin_hole_fails(self):
        got = self.plugin(hole=True)["l2.typechecker_strict"]
        self.assertEqual(got["result"], "fail")
        self.assertIn("@ts-strict-ignore", got["detail"])


class LogtoTest(unittest.TestCase):
    """A git-ignored generated tsconfig leaves strict unknown."""

    def test_gitignored_tsconfig_strict_unknown(self):
        files = {"pkgs/.gitignore": "/*/tsconfig.*\n", "pkgs/c1/package.json": json.dumps({"name": "c1"}),
                 "pkgs/c1/src/a.ts": "x\n", ".github/workflows/ci.yml": job("cd pkgs/c1 && tsc --noEmit")}
        got = checks(files, name="c", comps=[{"name": "c", "stack": "typescript", "paths": ["pkgs/c1/**"]}])
        self.assertEqual(got["l2.typechecker_strict"]["result"], "unknown", got["l2.typechecker_strict"]["detail"])


class RuffBracesTest(unittest.TestCase):
    """A ruff per-file-ignores pattern's `{a,b}` alternatives are read, so a `!` pattern does not exempt
    the files it names."""

    def test_negated_braces(self):
        from slopdr.adapters import load_adapters
        mod = load_adapters()["python"].module
        table = {"lint": {"per-file-ignores": {"!backend/{app,core}/**": ["TID251"]}}}
        self.assertFalse(mod._ruff_exempt(table, ".", ["backend/app/x.py"]))
        self.assertTrue(mod._ruff_exempt(table, ".", ["backend/tests/x.py"]))


if __name__ == "__main__":
    unittest.main()
