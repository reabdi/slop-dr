"""Config and ownership in the stacks and component adapters."""
import unittest

from tests.test_runners_tools import checks_of, ci, facts_of, pkg, run

DOCKER = {"name": "docker", "paths": ["docker/**"]}


class OxlintIgnorePatternsTest(unittest.TestCase):
    """A root Oxlint config's `ignorePatterns` leaves a folder out even when a
    script runs oxlint over the whole repo."""

    def files(self, ignores='"charts/**", "docker/**"'):
        return {"oxlint.config.ts": f'export default defineConfig({{ ignorePatterns: [{ignores}] }});\n',
                "docker/__tests__/a.test.ts": "x\n", "docker/b.mjs": "x\n", "apps/web/a.ts": "x\n",
                "package.json": pkg(lint="oxlint ."), ".github/workflows/ci.yml": ci("pnpm lint")}

    def test_an_ignored_folder_is_not_linted(self):
        files = self.files()
        self.assertIsNone(facts_of("typescript", files, DOCKER)["linter"])
        got = checks_of(run(files, [dict(DOCKER, stack="typescript")]), "docker")
        self.assertNotEqual(got["l2.linter_configured"]["result"], "pass")
        self.assertNotEqual(got["l2.linter_in_ci"]["result"], "pass")

    def test_the_rest_of_the_repo_is_still_linted(self):
        self.assertEqual(facts_of("typescript", self.files(), {"name": "web", "paths": ["apps/web/**"]})["linter"],
                         "oxlint")
        self.assertEqual(facts_of("typescript", self.files('"charts/**"'), DOCKER)["linter"], "oxlint")

    def test_one_root_ignored_by_extension_keeps_the_component_linted(self):
        # `**/*.js` leaves out scripts/*.js, but the component's other root holds linted .ts
        files = {".oxlintrc.json": '{"ignorePatterns": ["**/*.js"]}', "scripts/a.js": "x\n", "support/b.ts": "x\n",
                 "package.json": pkg(lint="oxlint packages")}
        self.assertEqual(facts_of("typescript", files, {"name": "r", "paths": ["scripts/**", "support/**"]})["linter"],
                         "oxlint")


COMPOSE = ('export const jsPlugins = {\n  acme: { name: "acme", specifier: fileURLToPath(new URL("./plugins/acme.mjs", '
           'import.meta.url)) },\n  turbo: { name: "turbo", specifier: resolvePackage("eslint-plugin-turbo") },\n};\n'
           'export function compose(...f) { return {}; }\n')
BASE_MJS = ('import { compose, jsPlugins } from "./compose.mjs";\nexport { compose, jsPlugins } from "./compose.mjs";\n'
            'export const base = compose({ jsPlugins: [jsPlugins.acme], rules: { "acme/no-inline-config": "error" } });\n')
CSP = ('import { jsPlugins } from "./compose.mjs";\nconst banned = [{ selector: "NewExpression[callee.name=\'DOMParser\']" }];\n'
       'export const cspSafe = { jsPlugins: [jsPlugins.acme], overrides: [{ files: ["src/**/*.{ts,tsx}"],\n'
       '  rules: { "acme/restricted-syntax": ["error", ...banned] } }] };\nexport default cspSafe;\n')
UI = {"name": "ui", "paths": ["packages/ui/**"]}


def shared(config):
    """A workspace whose package `ui` composes tiers of a shared Oxlint config package."""
    return {"package.json": '{"workspaces": ["packages/*"]}',
            "packages/config-ox/package.json": '{"name": "@acme/config-ox", "exports": {"./base": "./base.mjs", '
                                               '"./csp-safe": "./csp-safe.mjs"}}',
            "packages/config-ox/base.mjs": BASE_MJS, "packages/config-ox/compose.mjs": COMPOSE,
            "packages/config-ox/csp-safe.mjs": CSP, "packages/config-ox/plugins/acme.mjs": "export default {}\n",
            "packages/ui/package.json": '{"name": "ui", "scripts": {"lint": "oxlint"}}', "packages/ui/src/a.ts": "x\n",
            "packages/ui/oxlint.config.ts": config}


BASE_ONLY = 'import { compose } from "@acme/config-ox/base";\nexport default compose();\n'


class SharedOxlintPackageTest(unittest.TestCase):
    """A shared Oxlint config package's repo-local JS plugin and its restricted-syntax
    lists are read through named imports and the modules they import."""

    def test_a_named_import_of_the_base_reaches_the_local_plugin(self):
        got = facts_of("typescript", shared(BASE_ONLY), UI)
        self.assertTrue(got["custom_rules"])
        self.assertFalse(got["banned_api"])

    def test_a_restricted_syntax_port_is_a_banned_list(self):
        got = facts_of("typescript", shared('import { compose } from "@acme/config-ox/base";\n'
                                            'import cspSafe from "@acme/config-ox/csp-safe";\n'
                                            'export default compose(cspSafe);\n'), UI)
        self.assertTrue(got["banned_api"])
        self.assertTrue(got["custom_rules"])

    def test_a_relative_reexport_is_followed(self):
        files = shared('export { default } from "../../tools/oxlint.config.ts";\n')
        files["tools/oxlint.config.ts"] = BASE_ONLY
        self.assertTrue(facts_of("typescript", files, UI)["custom_rules"])

    def test_a_plugin_from_node_modules_is_not_local(self):
        files = shared(BASE_ONLY)
        files["packages/config-ox/compose.mjs"] = COMPOSE.replace('new URL("./plugins/acme.mjs", import.meta.url)',
                                                                  'resolvePackage("eslint-plugin-acme")')
        self.assertFalse(facts_of("typescript", files, UI)["custom_rules"])


class ContractOwnerTest(unittest.TestCase):
    """A contract inside another component's paths is that component's only."""

    def test_another_components_contract_is_not_credited(self):
        from slopdr.adapters import load_component_adapters
        from slopdr.check import list_files
        from tests.test_api_adapter import api_repo, component_of, no_contract, write
        repo = api_repo()
        no_contract(repo)
        write(repo, "svc/api/admin/products/route.ts", "export const GET = () => 1\n")
        write(repo, "go/api/openapi.yaml", "openapi: 3.0.0\npaths:\n  /admin/products:\n    get:\n      responses:\n"
                                           "        '200':\n          description: ok\n")
        mine, go = component_of(repo), {"name": "go", "kind": "api", "paths": ["go/**"]}
        api = load_component_adapters()["api"].module

        def present(components):
            return {c.id: c for c in api.checks(repo, list_files(repo), mine, "", components)}["l3.api_contract_present"]
        self.assertEqual(present(None).result, "pass")  # no component list: a spec elsewhere still serves
        got = present([mine, go])
        self.assertEqual(got.result, "fail")
        self.assertNotIn("go/api/openapi.yaml", got.detail + got.remedy)
        self.assertEqual(present([mine]).result, "pass")
        # a docs component (not an api) holding the API's spec still serves it
        self.assertEqual(present([mine, dict(go, kind="unclassified")]).result, "pass")


class TyIncludeTest(unittest.TestCase):
    """ty's `[tool.ty.src].include` is the scope a bare `ty check` runs."""

    def test_ty_src_include_is_the_scope(self):
        from tests.test_usefulness_a import SRC, check
        from tests.test_usefulness_a import run as run_a
        pyproject = ("[project]\nname = 'p'\n[tool.ruff]\n[tool.ty.src]\ninclude = [\n  'src/p/m0.py',\n]\n")
        result = run_a({"pyproject.toml": pyproject, "src/p/a.py": "x = 1\n", **SRC,
                        ".github/workflows/ci.yml": ci("ruff check .", "ty check")},
                       [{"name": "root", "stack": "python", "paths": ["**"]}])
        got = [f for f in result["findings"] if f["kind"] == "partial_scope"]
        self.assertEqual([f["text"] for f in got], ["root: ty in CI covers 1 of 5 source files"], got)
        self.assertEqual(got[0]["evidence"], "pyproject.toml:5")
        self.assertIn("covers 1 of 5", check(result, "root", "l2.typechecker_in_ci")["detail"])


class UnselectedRuleTest(unittest.TestCase):
    """A flake8-tidy-imports table for a rule ruff does not select bans nothing."""

    def facts(self, select):
        pyproject = (f"[project]\nname = 'p'\n[tool.ruff.lint]\n{select}\n"
                     "[tool.ruff.lint.flake8-tidy-imports.banned-api]\n'requests'.msg = 'use the client'\n")
        return facts_of("python", {"pyproject.toml": pyproject, "p/a.py": "x = 1\n"}, {"name": "p", "paths": ["**"]})

    def test_an_unselected_banned_api_table_is_inert(self):
        for select in ('select = ["E", "F"]', ""):
            got = self.facts(select)
            self.assertFalse(got["banned_api"], select)
            self.assertFalse(got["custom_rules"], select)

    def test_a_selected_one_counts(self):
        for select in ('extend-select = ["TID"]', 'select = ["ALL"]', 'select = ["TID251"]'):
            self.assertTrue(self.facts(select)["banned_api"], select)


class DraftingTest(unittest.TestCase):
    """Drafting."""

    def test_a_lint_preset_package_is_no_component(self):
        # packages/eslint-config holds the turborepo starter's ESLint presets
        from tests.test_0200_stacks import comps, drafted, pkg, workspace
        presets = {f"packages/eslint-config/{n}.js": "module.exports = { extends: ['turbo'] };\n"
                   for n in ("library", "next", "react-internal")}
        ws = workspace(**{"packages/eslint-config/package.json": pkg(name="@repo/eslint-config", private=True),
                          **presets})
        cfg = drafted(ws)
        self.assertNotIn("eslint-config", comps(cfg))
        self.assertIn("packages/eslint-config/**", cfg["exclude"])
        self.assertFalse(any("eslint-config" in g for c in cfg["components"] for g in c["paths"]))
        ws["packages/eslint-config/package.json"] = pkg(name="@acme/eslint-config", version="1.0.0")
        self.assertIn("eslint-config", comps(drafted(ws)))  # a published preset is a product

    def test_a_module_named_setup_py_inside_a_package_is_no_manifest(self):
        # a cli/setup.py inside a package is a `setup` subcommand module, not a manifest
        from tests.test_0200_stacks import comps, drafted, many
        files = {"pyproject.toml": "[project]\nname = 'arnold'\n", **many("arnold/megaplan"),
                 "arnold/__init__.py": "", "arnold/megaplan/__init__.py": "", "arnold/megaplan/cli/__init__.py": "",
                 "arnold/megaplan/cli/setup.py": "def run(args):\n    return 0\n", **many("arnold/megaplan/cli")}
        self.assertEqual(list(comps(drafted(files))), ["root"])

    def test_a_glob_matching_no_file_is_dropped(self):
        # shell drafted `apps/*.sh` though no .sh file sits directly in apps/
        from slopdr import audit, config
        from slopdr.adapters import load_adapters
        files = ["apps/web/package.json", "apps/web/scripts/a.ts", *(f"apps/web/scripts/s{i}.sh" for i in range(5)),
                 *(f"charts/tests/t{i}.sh" for i in range(5))]
        got = audit._draft_languages(files, [{"name": "web", "stack": "typescript", "paths": ["apps/web/**"]}],
                                     load_adapters())
        self.assertEqual([c["paths"] for c in got], [["charts/**"]])
        self.assertTrue(all(config.path_matches(f, [g]) for c in got for g in c["paths"] for f in files
                            if f.startswith("charts/")))


if __name__ == "__main__":
    unittest.main()
