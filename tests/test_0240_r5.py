"""R5: drafting at scale. Published packages that share stack and tooling under one parent fold when the draft is too
big; vendored crates fold into one; openapi-generator output and a manual-testing sandbox are excluded."""
import json
import unittest

from slopdr import audit, check
from tests.helpers import make_repo


def draft(files):
    repo = make_repo(files)
    return audit.draft(repo, check.list_files(repo), audit.load_adapters())


def pkg(name, **more):
    return json.dumps({"name": name, "version": "1.0.0", **more})


def workspace(n, **extra):
    """n published packages under packages/*, each extending the shared tsconfig and tested with vitest."""
    files = {"package.json": json.dumps({"name": "root", "private": True, "workspaces": ["packages/*"]}),
             "tsconfig.base.json": json.dumps({"compilerOptions": {"strict": True}})}
    for i in range(n):
        files[f"packages/p{i}/package.json"] = pkg(f"@x/p{i}")
        files[f"packages/p{i}/tsconfig.json"] = json.dumps(
            {"extends": "../../tsconfig.base.json", "compilerOptions": {"outDir": "dist"}})
        files[f"packages/p{i}/vitest.config.ts"] = "export default {}\n"
        files[f"packages/p{i}/src/index.ts"] = "export const x = 1\n"
    return {**files, **extra}


class FoldTest(unittest.TestCase):
    def test_shared_tooling_folds_into_the_parent_and_says_how_to_split(self):
        files = workspace(30)
        files["packages/p0/eslint.config.js"] = "export default [{rules: {eqeqeq: 2}}]\n"  # its own linter config
        files["packages/p1/tsconfig.json"] = json.dumps({"compilerOptions": {"strict": False}})  # its own chain
        files["packages/p2/playwright.config.ts"] = "export default {}\n"  # another test runner
        got = draft(files)
        comps = {c["name"]: c for c in got["components"]}
        self.assertEqual(sorted(comps), ["p0", "p1", "p2", "packages"])
        self.assertEqual(comps["packages"]["paths"], sorted(f"packages/p{i}/**" for i in range(3, 30)))
        note = got["folded"]["packages"]
        self.assertIn("folded 27 published packages under `packages/`", note)
        self.assertIn("To split one back out", note)

    def test_a_small_draft_keeps_each_published_package(self):
        got = draft(workspace(12))
        self.assertEqual(len(got["components"]), 12)
        self.assertNotIn("folded", got)

    def test_vendored_crates_are_one_component(self):
        files = {"Cargo.toml": "[workspace]\nmembers = ['crates/*', 'external-crates/*']\n"}
        for d in ("crates/core", "external-crates/a", "external-crates/b", "external-crates/c"):
            files[f"{d}/Cargo.toml"] = f"[package]\nname = '{d.split('/')[1]}'\n"
            files.update({f"{d}/src/f{i}.rs": "fn x() {}\n" for i in range(3)})
        comps = {c["name"]: c for c in draft(files)["components"]}
        self.assertEqual(comps["external-crates"]["paths"],
                         ["external-crates/a/**", "external-crates/b/**", "external-crates/c/**"])
        self.assertNotIn("a", comps)

    def test_openapi_generator_output_is_excluded(self):
        files = {"package.json": pkg("app"), "src/a.ts": "x\n",
                 "sdk/ts/api/.openapi-generator/VERSION": "7.0.0\n", "sdk/ts/api/package.json": pkg("sdk"),
                 **{f"sdk/ts/api/src/m{i}.ts": "x\n" for i in range(3)}}
        got = draft(files)
        self.assertIn("sdk/ts/api/**", got["exclude"])
        self.assertIn("openapi-generator", got["exclude_reasons"]["sdk/ts/api/**"])
        self.assertEqual([c["name"] for c in got["components"]], ["root"])

    def test_manual_testing_sandbox_is_excluded(self):
        files = {"package.json": pkg("app"), "src/a.ts": "x\n", "manual-testing-sandbox/a.py": "x\n",
                 "manual-testing-sandbox/nested/package.json": pkg("n"), "manual-testing-sandbox/nested/b.ts": "x\n",
                 **{f"manual-testing-sandbox/k{i}.kt": "x\n" for i in range(6)}}
        got = draft(files)
        self.assertIn("manual-testing-sandbox/**", got["exclude"])
        self.assertEqual([c["name"] for c in got["components"]], ["root"])


if __name__ == "__main__":
    unittest.main()
