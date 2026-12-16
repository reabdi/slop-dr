"""S4: drafting. Example projects under a package's folder are excluded with a reason; internal crates fold into the
crate over them; below the fold threshold each named Python package is its own component."""
import json
import unittest

from slopdr import audit, check
from tests.helpers import make_repo


def draft(files):
    repo = make_repo(files)
    return audit.draft(repo, check.list_files(repo), audit.load_adapters())


def py(d, name, n=3):
    return {f"{d}/pyproject.toml": f"[project]\nname = '{name}'\nversion = '1.0'\n",
            **{f"{d}/src/{name}/m{i}.py": "x = 1\n" for i in range(n)}}


def crate(d, publish="publish.workspace = true"):
    return {f"{d}/Cargo.toml": f"[package]\nname = '{d.rsplit('/', 1)[-1]}'\n{publish}\n",
            **{f"{d}/src/f{i}.rs": "fn x() {}\n" for i in range(3)}}


class ExampleUnderPackageTest(unittest.TestCase):
    def test_example_projects_under_a_package_are_excluded_with_a_reason(self):
        files = {**py("libs/cli", "cli"), **py("libs/core", "core"),
                 **py("libs/cli/python-monorepo-example/apps/agent", "agent"),
                 "libs/cli/python-monorepo-example/pyproject.toml":
                     "[project]\nname = 'ex'\n[tool.uv.workspace]\nmembers = ['apps/*']\n",
                 "libs/cli/js-monorepo-example/package.json": json.dumps({"name": "m", "private": True}),
                 "libs/cli/js-monorepo-example/apps/agent/package.json": json.dumps({"name": "a", "version": "1"}),
                 "libs/cli/js-monorepo-example/apps/agent/src/a.ts": "x\n",
                 **py("libs/cli/uv-examples/monorepo/libs/shared", "shared"),
                 "libs/cli/uv-examples/monorepo/pyproject.toml":
                     "[project]\nname = 'mono'\n[tool.uv.workspace]\nmembers = ['libs/shared']\n",
                 **py("packages/demo-utils", "demo_utils")}  # not under another package: product code
        got = draft(files)
        self.assertEqual(sorted(c["name"] for c in got["components"]), ["cli", "core", "demo-utils"])
        for d in ("libs/cli/js-monorepo-example", "libs/cli/python-monorepo-example", "libs/cli/uv-examples"):
            self.assertIn(f"{d}/**", got["exclude"])
            self.assertIn("libs/cli", got["exclude_reasons"][f"{d}/**"])


class InternalCratesTest(unittest.TestCase):
    def test_unpublished_crates_fold_into_the_crate_over_them(self):
        files = {"Cargo.toml": "[workspace]\nmembers = ['src/rust', 'src/rust/a', 'src/rust/b', 'src/rust/c']\n"
                               "[workspace.package]\npublish = false\n",
                 **crate("src/rust"), **crate("src/rust/a"), **crate("src/rust/b"),
                 **crate("src/rust/c", "publish = false")}
        got = draft(files)
        self.assertEqual([(c["name"], c["paths"]) for c in got["components"]], [("rust", ["src/rust/**"])])
        self.assertIn("internal crates", got["folded"]["rust"])

    def test_unpublished_crates_under_a_plain_folder_are_left_to_the_sibling_rules(self):
        files = {"Cargo.toml": "[workspace]\nmembers = ['crates/*']\n",
                 **crate("crates/a", "publish = false"), **crate("crates/b", "publish = false"),
                 **crate("crates/pub", "")}
        got = draft(files)
        self.assertEqual(sorted(c["name"] for c in got["components"]), ["a", "b", "pub"])
        self.assertNotIn("folded", got)

    def test_published_crates_stay_apart(self):
        files = {"Cargo.toml": "[workspace]\nmembers = ['crates/*']\n",
                 **crate("crates/a", ""), **crate("crates/b", "")}
        self.assertEqual(sorted(c["name"] for c in draft(files)["components"]), ["a", "b"])


class NamedPackagesTest(unittest.TestCase):
    def test_each_named_python_package_is_its_own_component(self):
        files = {**py("packages/a", "a"), **py("packages/b", "b"), **py("packages/c", "c")}
        got = draft(files)
        self.assertEqual(sorted((c["name"], tuple(c["paths"])) for c in got["components"]),
                         [(n, (f"packages/{n}/**",)) for n in "abc"])

    def test_requirements_only_roots_still_fold_over_their_parent(self):
        files = {f"services/{n}/requirements.txt": "x\n" for n in "ab"}
        files.update({f"services/{n}/m{i}.py": "x = 1\n" for n in "ab" for i in range(3)})
        self.assertEqual([c["paths"] for c in draft(files)["components"]], [["services/**"]])


if __name__ == "__main__":
    unittest.main()
