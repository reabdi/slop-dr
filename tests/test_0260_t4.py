"""T4: drafting. Vendored trees with a pin manifest are excluded whole; a root of config files only is no component;
nested Go modules CI does not build are excluded, built ones drafted; the root takes the name of the repo's verify
skill; a client library's OpenAPI file and a test fixture's routes propose no `api`."""
import json
import unittest

from slopdr import audit, check
from tests.helpers import make_repo


def draft(files):
    repo = make_repo(files)
    return audit.draft(repo, check.list_files(repo), audit.load_adapters())


PY = {"pyproject.toml": "[project]\nname = 'tool'\nversion = '1'\n", **{f"tool/m{i}.py": "x = 1\n" for i in range(3)}}


class VendoredTreeTest(unittest.TestCase):
    def test_a_folder_with_a_pin_manifest_naming_its_packages_is_excluded_whole(self):
        files = {**PY, "tool/patched/__init__.py": "", "tool/patched/patched.txt": "pip==26.3\n",
                 "tool/patched/pip/__init__.py": "x = 1\n", "tool/patched/pip/_vendor/rich/a.py": "x = 1\n",
                 "docs/requirements.txt": "sphinx==7.0\n", "docs/conf.py": "html_theme = 'x'\n"}
        got = draft(files)
        self.assertIn("tool/patched/**", got["exclude"])
        self.assertNotIn("tool/patched/pip/_vendor/**", got["exclude"])
        self.assertIn("vendored", got["exclude_reasons"]["tool/patched/**"])

    def test_a_requirements_file_naming_no_folder_beside_it_is_not_a_vendor_manifest(self):
        files = {**PY, "tool/sub/requirements.txt": "# tools\nrequests==2.0\n-e .\n", "tool/sub/a.py": "x = 1\n"}
        self.assertNotIn("tool/sub/**", draft(files)["exclude"])


TS = {"package.json": json.dumps({"name": "mono", "private": True, "workspaces": ["cli", "www"]}),
      **{f"{d}/package.json": json.dumps({"name": d, "version": "1"}) for d in ("cli", "www")},
      **{f"{d}/src/a{i}.ts": "export const a = 1\n" for d in ("cli", "www") for i in range(3)}}


class ConfigOnlyRootTest(unittest.TestCase):
    def test_a_root_holding_only_config_files_is_no_component(self):
        got = draft({**TS, "prettier.config.mjs": "export default {}\n", "reset.d.ts": "import 'x'\n"})
        self.assertEqual(sorted(c["name"] for c in got["components"]), ["cli", "www"])
        self.assertIn("prettier.config.mjs", got["exclude"])
        self.assertIn("reset.d.ts", got["exclude"])

    def test_a_root_with_code_keeps_its_component(self):
        got = draft({**TS, "prettier.config.mjs": "export default {}\n", "main.ts": "export const m = 1\n"})
        self.assertIn("root", [c["name"] for c in got["components"]])


def go(d, n=3):
    return {f"{d}/go.mod": f"module example.com/{d or 'm'}\n", **{f"{d}/f{i}.go".lstrip("/"): "package m\n"
                                                                  for i in range(n)}}


class NestedGoModuleTest(unittest.TestCase):
    def test_a_nested_module_ci_builds_is_drafted_and_one_it_does_not_is_excluded(self):
        files = {"go.mod": "module example.com/m\n", **{f"f{i}.go": "package m\n" for i in range(3)},
                 **go("examples"), **go("tutorials"),
                 ".github/workflows/build.yml": "jobs:\n  b:\n    uses: org/meta/.github/workflows/build.yml@main\n"
                                                "    with:\n      working-directory: ./examples\n",
                 ".github/workflows/tidy.yml": "jobs:\n  t:\n    steps:\n      - run: (cd ./tutorials && go mod tidy)\n"}
        got = draft(files)
        self.assertEqual(sorted(c["name"] for c in got["components"]), ["examples", "root"])
        self.assertIn("tutorials/**", got["exclude"])
        self.assertIn("Go module", got["exclude_reasons"]["tutorials/**"])
        self.assertNotIn("examples/**", got["exclude"])

    def test_a_cd_into_a_module_then_go_test_builds_it(self):
        files = {"go.mod": "module example.com/m\n", **{f"f{i}.go": "package m\n" for i in range(3)},
                 **go("tools"), ".github/workflows/t.yml": "jobs:\n  t:\n    steps:\n      - run: cd tools && go test ./...\n"}
        got = draft(files)
        self.assertIn("tools", [c["name"] for c in got["components"]])
        self.assertNotIn("tools/**", got["exclude"])


class VerifySkillNameTest(unittest.TestCase):
    def test_the_root_takes_the_name_of_the_repos_verify_skill(self):
        files = {"package.json": json.dumps({"name": "notes", "private": True}),
                 **{f"src/a{i}.ts": "export const a = 1\n" for i in range(3)},
                 ".claude/skills/verify-notes/SKILL.md": "# verify\n"}
        self.assertEqual([c["name"] for c in draft(files)["components"]], ["notes"])

    def test_a_verify_skill_for_another_name_leaves_the_root(self):
        files = {"package.json": json.dumps({"name": "notes", "private": True}),
                 **{f"src/a{i}.ts": "export const a = 1\n" for i in range(3)},
                 ".claude/skills/verify-billing/SKILL.md": "# verify\n"}
        self.assertEqual([c["name"] for c in draft(files)["components"]], ["root"])


SPEC = "openapi: 3.1.0\ninfo:\n  title: x\n"


class ApiKindTest(unittest.TestCase):
    def test_a_client_library_shipping_an_openapi_file_is_not_proposed_api(self):
        files = {"pyproject.toml": "[project]\nname = 'sdk'\nversion = '1'\ndependencies = ['httpx>=0.27']\n",
                 **{f"src/sdk/m{i}.py": "x = 1\n" for i in range(3)}, "api_reference/openapi.yml": SPEC, "package.json": "{\"private\": true}"}
        self.assertNotIn("api", draft(files)["components"][0].get("proposed_kinds", {}))

    def test_a_server_shipping_an_openapi_file_is_proposed_api(self):
        files = {"pyproject.toml": "[project]\nname = 'srv'\nversion = '1'\n"
                                   "dependencies = ['httpx>=0.27', 'fastapi>=0.1']\n",
                 **{f"src/srv/m{i}.py": "x = 1\n" for i in range(3)}, "openapi.yml": SPEC}
        self.assertIn("api", draft(files)["components"][0].get("proposed_kinds", {}))

    def test_routes_in_a_test_fixture_app_propose_no_api(self):
        files = {"pyproject.toml": "[project]\nname = 'lib'\nversion = '1'\n",
                 **{f"lib/m{i}.py": "x = 1\n" for i in range(3)},
                 "tests/integrations/django/myapp/views.py": "from rest_framework import views\n"}
        self.assertNotIn("api", draft(files)["components"][0].get("proposed_kinds", {}))


if __name__ == "__main__":
    unittest.main()
