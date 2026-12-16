"""Drafting (families, excluded folders that hold real modules, empty globs) and speed."""
import json
import unittest

from slopdr import audit, check
from tests.helpers import make_repo


def draft(files):
    repo = make_repo(files)
    return audit.draft(repo, check.list_files(repo), audit.load_adapters())


def piece(files, d, lint='"lint": "eslint src"', runner=True, rule="lodash"):
    """A published package with its own .eslintrc.json and tsconfig (pieces/community/*)."""
    name = d.rsplit("/", 1)[-1]
    files[f"{d}/package.json"] = json.dumps({"name": f"@x/piece-{name}", "version": "0.1.0",
                                             "scripts": json.loads("{" + lint + ', "build": "tsc"}')})
    files[f"{d}/.eslintrc.json"] = json.dumps({"extends": ["../../../.eslintrc.json"], "rules": {
        "no-restricted-imports": ["error", {"patterns": [rule]}]}, "parserOptions": {"project": [f"{d}/tsconfig.json"]}})
    files[f"{d}/tsconfig.json"] = json.dumps({"extends": "../../../tsconfig.base.json",
                                              "compilerOptions": {"strict": True}})
    if runner:
        files[f"{d}/vitest.config.ts"] = "export default {}\n"
    files[f"{d}/src/index.ts"] = "export const x = 1\n"


def pieces(n, **kw):
    files = {"package.json": json.dumps({"name": "root", "private": True, "workspaces": ["packages/pieces/*/*"]}),
             "tsconfig.base.json": json.dumps({"compilerOptions": {"strict": True}}), ".eslintrc.json": "{}"}
    for i in range(n):
        piece(files, f"packages/pieces/community/p{i:02}", **kw)
    return files


class FamilyTest(unittest.TestCase):
    def test_a_family_of_packages_with_identical_configs_is_one_component(self):
        """749 pieces with their own (identical) configs drafted as 749 components."""
        files = pieces(30)
        for i in range(30, 56):  # a second family: no test runner
            piece(files, f"packages/pieces/community/p{i:02}", runner=False)
        piece(files, "packages/pieces/community/odd", rule="axios")  # its rule differs: its own component
        got = draft(files)
        comps = {c["name"]: c for c in got["components"]}
        self.assertEqual(sorted(comps), ["community", "community-2", "odd"])
        self.assertEqual(comps["community"]["paths"], [f"packages/pieces/community/p{i:02}/**" for i in range(30)])
        self.assertEqual(comps["community-2"]["paths"],
                         [f"packages/pieces/community/p{i:02}/**" for i in range(30, 56)])
        self.assertIn("folded 30 published packages under `packages/pieces/community/`", got["folded"]["community"])
        self.assertIn("folded 26 published", got["folded"]["community-2"])

    def test_a_family_below_the_threshold_stays_split(self):
        files = pieces(26)
        for i in range(26, 51):  # 25 with other scripts: too few for a family of their own
            piece(files, f"packages/pieces/community/p{i:02}", lint='"check": "eslint src"')
        got = draft(files)
        self.assertEqual(len(got["components"]), 26)
        self.assertEqual(len(got["folded"]), 1)


GO_MOD = "module example.com/x\n\ngo 1.22\n"


def go_pkg(files, d, n=3):
    for i in range(n):
        files[f"{d}/f{i}.go"] = "package p\n"
    files[f"{d}/f_test.go"] = "package p\n"


class NamedFolderTest(unittest.TestCase):
    def test_a_go_module_in_docs_that_a_ci_script_tests_is_a_component(self):
        """docs/self-hosted/agent-substrate, a Go module scripts/validate.sh tests in a subshell."""
        files = {"go.mod": GO_MOD, ".github/workflows/ci.yml": "on: [push]\njobs:\n  a:\n    steps:\n"
                 "      - run: ./scripts/validate.sh\n",
                 "scripts/validate.sh": "go test ./...\n(\n  cd docs/self/sub\n  go vet ./...\n  go test ./...\n)\n",
                 "docs/self/sub/go.mod": "module example.com/sub\n", "docs/site/a.js": "x\n", "docs/b.py": "x\n"}
        go_pkg(files, "cmd")
        go_pkg(files, "docs/self/sub")
        got = draft(files)
        owner = audit.config.component_for("docs/self/sub/f0.go", got["components"])
        self.assertEqual((owner["stack"], owner["paths"]), ("go", ["docs/self/sub/**"]))  # never folded over docs/self
        self.assertIn("docs/site/**", got["exclude"])
        self.assertIn("docs/b.py", got["exclude"])
        self.assertNotIn("docs/**", got["exclude"])

    def test_a_go_module_in_docs_no_ci_builds_stays_excluded(self):
        files = {"go.mod": GO_MOD, ".github/workflows/ci.yml": "on: [push]\njobs:\n  a:\n    steps:\n"
                 "      - run: go test ./...\n", "docs/self/sub/go.mod": "module example.com/sub\n"}
        go_pkg(files, "cmd")
        go_pkg(files, "docs/self/sub")
        got = draft(files)
        self.assertIn("docs/**", got["exclude"])
        self.assertEqual([c["paths"] for c in got["components"]], [["**"]])

    def test_published_members_in_a_templates_folder_are_components(self):
        """packages/templates/app-template-*, published workspace packages, excluded as samples."""
        files = {"package.json": json.dumps({"name": "root", "private": True, "workspaces": ["packages/*/*"]})}
        for d, more in (("packages/templates/app-a", {"version": "1.0.0"}),
                        ("packages/templates/sample", {"private": True}),
                        ("packages/examples/ex", {"version": "1.0.0"})):  # published, but an example
            files[f"{d}/package.json"] = json.dumps({"name": d.rsplit("/", 1)[-1], **more})
            for i in range(6):
                files[f"{d}/src/f{i}.ts"] = "export const x = 1\n"
        for i in range(6):
            files[f"packages/core/lib/src/f{i}.ts"] = "export const x = 1\n"
        files["packages/core/lib/package.json"] = json.dumps({"name": "lib", "version": "1.0.0"})
        got = draft(files)
        self.assertIn(["packages/templates/app-a/**"], [c["paths"] for c in got["components"]])
        self.assertIn("packages/templates/sample/**", got["exclude"])
        self.assertIn("example", got["exclude_reasons"]["packages/templates/sample/**"])
        self.assertNotIn("packages/templates/**", got["exclude"])
        self.assertIn("packages/examples/**", got["exclude"])
        self.assertNotIn("packages/templates/**", got["exclude_reasons"])

    def test_a_tested_go_package_in_a_templates_folder_is_module_code(self):
        """internal/templates holds a tested Go package of the root module and a TypeScript project."""
        files = {"go.mod": GO_MOD, "internal/templates/src/package.json": json.dumps({"name": "emails", "private": True})}
        go_pkg(files, "cmd")
        go_pkg(files, "internal/templates")
        for i in range(6):
            files[f"internal/templates/src/f{i}.tsx"] = "export const x = 1\n"
        got = draft(files)
        comps = {c["name"]: c["paths"] for c in got["components"]}
        self.assertEqual(comps.get("src"), ["internal/templates/src/**"])
        self.assertNotIn("internal/templates/**", got["exclude"])
        self.assertEqual(audit.config.component_for("internal/templates/f0.go", got["components"])["stack"], "go")

    def test_examples_without_tests_stay_excluded(self):
        files = {"go.mod": GO_MOD, "internal/templates/src/package.json": json.dumps({"name": "emails"})}
        go_pkg(files, "cmd")
        files["internal/templates/a.go"] = files["internal/templates/b.go"] = "package t\n"
        for i in range(6):
            files[f"internal/templates/src/f{i}.tsx"] = "export const x = 1\n"
        self.assertIn("internal/templates/**", draft(files)["exclude"])


class CiScriptTest(unittest.TestCase):
    def test_scripts_ci_runs_are_owned(self):
        """.buildkite scripts a pipeline generator names; .github/scripts/*.mjs."""
        files = {"go.mod": GO_MOD, ".buildkite/pipeline.yml": "steps:\n  - command: .buildkite/pipeline.sh | upload\n",
                 ".buildkite/pipeline.sh": "cat <<EOF\n  - command: .buildkite/steps/lint.sh\nEOF\n",
                 ".buildkite/steps/lint.sh": "golangci-lint run\n",
                 ".github/workflows/ci.yml": "on: [push]\njobs:\n  a:\n    steps:\n      - run: node .github/scripts/a.mjs\n",
                 ".github/scripts/a.mjs": "x\n", ".github/scripts/a.test.mjs": "x\n", ".github/other/b.sh": "x\n",
                 "web/package.json": json.dumps({"name": "web", "private": True})}
        go_pkg(files, "cmd")
        for i in range(6):
            files[f"web/src/f{i}.ts"] = "export const x = 1\n"
        got = draft(files)
        comps = {c["name"]: c for c in got["components"]}
        self.assertEqual(comps["shell"]["paths"], [".buildkite/*.sh"])  # `*` crosses `/`: steps/lint.sh too
        self.assertIs(audit.config.component_for(".buildkite/steps/lint.sh", got["components"]), comps["shell"])
        self.assertEqual((comps["typescript"]["stack"], comps["typescript"]["paths"]),
                         ("typescript", [".github/scripts/*.mjs"]))
        self.assertIsNone(audit.config.component_for(".github/other/b.sh", got["components"]))  # CI runs it not


class SpeedTest(unittest.TestCase):
    def test_sizes_match_the_glob_count(self):
        files = ["a/x.ts", "a/b/y.ts", "ab/z.ts", "c/d/e.ts", "top.ts", "c.ts"]
        comps = [{"name": n, "paths": p} for n, p in (
            ("one", ["a/**"]), ("two", ["a/**", "c/**"]), ("nested", ["a/**", "a/b/**"]), ("wild", ["*.ts"]),
            ("all", ["**"]), ("twice", ["c/**", "c/**"]), ("deep", ["c/d/**", "ab/**"]))]
        want = {c["name"]: sum(audit.config.path_matches(f, c["paths"]) for f in files) for c in comps}
        self.assertEqual(audit._sizes(files, comps), want)
        self.assertEqual(want["two"], 3)


if __name__ == "__main__":
    unittest.main()
