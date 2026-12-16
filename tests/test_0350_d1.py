"""The scope of CI commands."""
import json
import unittest

from tests.test_closed_world import checks, job


def pkg(name, config=None):
    out = {f"packages/{name}/package.json": json.dumps({"name": f"@x/{name}", "scripts": {"test": "vitest run"}}),
           f"packages/{name}/src/index.ts": "export const x = 1;\n",
           f"packages/{name}/src/index.test.ts": "import { x } from './index';\ntest('x', () => expect(x).toBe(1));\n"}
    if config is not None:
        out[f"packages/{name}/vitest.config.ts"] = config
    return out


def named(name):
    return f"export default defineConfig({{ test: {{ name: '{name}', include: ['src/**/*.test.ts'] }} }});\n"


ROOT = {"package.json": json.dumps({"name": "repo", "private": True}),
        "pnpm-workspace.yaml": "packages:\n  - packages/*\n"}
COMPS = [{"name": n, "paths": [f"packages/{n}/**"], "stack": "typescript", "kind": "unclassified"}
         for n in ("alpha", "beta", "gamma", "tools")]
# a root config that builds its project list in code, naming some projects itself
DYNAMIC = ("async function discover() { return globSync('packages/*/vitest.config.ts').map(p => ({ extends: p, "
           "test: { name: `unit:${dirname(p)}` } })); }\n"
           "export default defineConfig(async () => ({ test: { projects: await discover() } }));\n")


DYNAMIC_FILES = {"vitest.config.ts": DYNAMIC, **pkg("alpha", named("unit:packages/alpha")),
                 **pkg("beta", named("e2e:packages/beta")), **pkg("gamma", "export default { test: {} };\n")}


def verify(files, name):
    return checks({**ROOT, **files}, name, COMPS)["l3.verify_in_ci"]["result"]


class VitestProjectFilterTest(unittest.TestCase):
    """`--project <glob>` runs only the projects it names."""

    FILES = DYNAMIC_FILES

    def test_a_matching_name_is_run(self):
        files = {**self.FILES, ".github/workflows/ci.yml": job("pnpm vitest run --project 'unit:*'")}
        self.assertEqual(verify(files, "alpha"), "pass")

    def test_a_project_the_filter_leaves_out_fails(self):
        files = {**self.FILES, ".github/workflows/ci.yml": job("pnpm vitest run --project 'unit:*'")}
        self.assertEqual(verify(files, "beta"), "fail")

    def test_an_unnamed_project_the_root_may_rename_is_unknown(self):
        files = {**self.FILES, ".github/workflows/ci.yml": job("pnpm vitest run --project 'unit:*'")}
        self.assertEqual(verify(files, "gamma"), "unknown")

    def test_a_negated_filter_excludes(self):
        files = {**self.FILES, ".github/workflows/ci.yml": job("pnpm vitest run --project=!e2e:*")}
        self.assertEqual(verify(files, "alpha"), "pass")
        self.assertEqual(verify(files, "beta"), "fail")

    def test_one_project_by_its_package_name(self):
        files = {"vitest.config.ts": "export default { test: { include: ['packages/**/*.test.ts'] } };\n",
                 **pkg("alpha"), ".github/workflows/ci.yml": job("pnpm vitest run --project repo")}
        self.assertEqual(verify(files, "alpha"), "pass")
        files[".github/workflows/ci.yml"] = job("pnpm vitest run --project other")
        self.assertEqual(verify(files, "alpha"), "fail")

    def test_a_listed_project_by_its_default_name(self):
        files = {"vitest.config.ts": "export default { test: { projects: ['packages/*'] } };\n",
                 **pkg("alpha", "export default { test: {} };\n"), **pkg("beta", "export default { test: {} };\n"),
                 ".github/workflows/ci.yml": job("pnpm vitest run --project @x/alpha")}
        self.assertEqual(verify(files, "alpha"), "pass")
        self.assertEqual(verify(files, "beta"), "fail")


class VitestRootTest(unittest.TestCase):
    """A `--config` whose `root:` is its own folder runs only the tests there."""

    def test_a_config_rooted_in_its_folder(self):
        conf = ("import { fileURLToPath } from 'node:url';\nexport default defineConfig({\n"
                "  root: fileURLToPath(new URL('.', import.meta.url)),\n  test: { include: ['**/*.test.ts'] },\n});\n")
        files = {**pkg("alpha"), **pkg("tools"), "packages/tools/vitest.config.ts": conf,
                 ".github/workflows/ci.yml": job("pnpm vitest run --config packages/tools/vitest.config.ts")}
        self.assertEqual(verify(files, "tools"), "pass")
        self.assertEqual(verify(files, "alpha"), "fail")

    def test_a_root_it_cannot_read_is_unknown(self):
        conf = "export default defineConfig({ root: process.env.ROOT, test: {} });\n"
        files = {**pkg("alpha"), "vitest.config.ts": conf, ".github/workflows/ci.yml": job("pnpm vitest run")}
        self.assertEqual(verify(files, "alpha"), "unknown")


class NestedWorkspaceTest(unittest.TestCase):
    """A root turbo run reaches only the packages of the root workspace."""

    def test_a_nested_workspace_is_not_built(self):
        tsconfig = '{"compilerOptions": {"strict": true}, "include": ["src"]}'
        build = lambda n: {f"{n}/package.json": json.dumps({"name": n.replace("/", "-"), "scripts": {"build": "tsc"}}),
                           f"{n}/tsconfig.json": tsconfig, f"{n}/src/index.ts": "export const x = 1;\n"}
        files = {**ROOT, "turbo.json": '{"tasks": {"build": {}}}', **build("packages/alpha"),
                 "examples/demo/pnpm-workspace.yaml": "packages:\n  - svc\n",
                 "examples/demo/package.json": json.dumps({"name": "demo", "private": True}),
                 **build("examples/demo/svc"), ".github/workflows/ci.yml": job("pnpm turbo build")}
        comps = [{"name": "alpha", "paths": ["packages/alpha/**"], "stack": "typescript", "kind": "unclassified"},
                 {"name": "svc", "paths": ["examples/demo/svc/**"], "stack": "typescript", "kind": "unclassified"}]
        self.assertEqual(checks(files, "alpha", comps)["l2.typechecker_in_ci"]["result"], "pass")
        self.assertEqual(checks(files, "svc", comps)["l2.typechecker_in_ci"]["result"], "fail")


class NamedTsconfigTest(unittest.TestCase):
    """A tsconfig `tsc -p` names configures tsc for the files it checks."""

    def test_a_script_tsconfig_counts(self):
        files = {"package.json": json.dumps({"name": "repo", "scripts": {"check": "tsc -p scripts/tsconfig.check.json"}}),
                 "tsconfig.json": '{"compilerOptions": {"strict": true}, "include": ["src"]}',
                 "scripts/tsconfig.check.json": '{"compilerOptions": {"strict": true}, "files": ["check.ts"]}',
                 "scripts/check.ts": "export const x = 1;\n", ".github/workflows/ci.yml": job("pnpm check")}
        comps = [{"name": "root", "paths": ["scripts/*.ts"], "stack": "typescript", "kind": "unclassified"}]
        got = checks(files, "root", comps)
        self.assertEqual([got[c]["result"] for c in ("l2.typechecker_configured", "l2.typechecker_in_ci",
                                                     "l2.typechecker_strict")], ["pass", "pass", "pass"])
        files["package.json"] = json.dumps({"name": "repo", "scripts": {"check": "echo"}})
        self.assertEqual(checks(files, "root", comps)["l2.typechecker_configured"]["result"], "fail")

    def test_allow_js_alone_checks_no_js(self):
        """`allowJs` without `checkJs` transpiles the JS and checks no types."""
        files = {"package.json": json.dumps({"name": "repo", "scripts": {"build": "tsc -p tsconfig.server.json"}}),
                 "tsconfig.server.json": '{"compilerOptions": {"strict": true, "allowJs": true}, "include": ["server"]}',
                 "server/a.js": "exports.a = 1;\n", ".github/workflows/ci.yml": job("npm run build")}
        comps = [{"name": "root", "paths": ["server/**"], "stack": "typescript", "kind": "unclassified"}]
        self.assertNotEqual(checks(files, "root", comps)["l2.typechecker_configured"]["result"], "pass")


class UnlintedPackageTest(unittest.TestCase):
    """A package no lint run reaches earns no rule credit from the root config."""

    def test_a_package_without_a_lint_script(self):
        config = {"rules": {"no-restricted-globals": ["error", "event"]}}
        lint = lambda n, s: {f"packages/{n}/package.json": json.dumps({"name": n, "scripts": s}),
                             f"packages/{n}/src/a.ts": "export const a = 1;\n"}
        files = {"package.json": json.dumps({"name": "repo", "private": True, "scripts": {"lint": "turbo run lint"}}),
                 "pnpm-workspace.yaml": "packages:\n  - packages/*\n", "turbo.json": '{"tasks": {"lint": {}}}',
                 ".oxlintrc.json": json.dumps(config), **lint("alpha", {"lint": "oxlint ."}), **lint("beta", {}),
                 ".github/workflows/ci.yml": job("pnpm install", "pnpm lint")}
        comps = [{"name": n, "paths": [f"packages/{n}/**"], "stack": "typescript", "kind": "unclassified"}
                 for n in ("alpha", "beta")]
        alpha, beta = checks(files, "alpha", comps), checks(files, "beta", comps)
        self.assertEqual(alpha["l1.banned_api_list"]["result"], "pass")
        self.assertNotEqual(beta["l1.banned_api_list"]["result"], "pass")
        self.assertIn("no run of the linter", beta["l1.banned_api_list"]["detail"])
        self.assertEqual(beta["l2.linter_configured"]["result"], "pass")


class SubstitutedFilterTest(unittest.TestCase):
    """A command substitution (`pnpm turbo build $(jq ...)`) makes only the filter unknown."""

    def run_(self, *steps):
        tsconfig = '{"compilerOptions": {"strict": true}, "include": ["src"]}'
        pk = lambda n, s: {f"packages/{n}/package.json": json.dumps({"name": n, "scripts": s}),
                           f"packages/{n}/tsconfig.json": tsconfig, f"packages/{n}/src/a.ts": "export const a = 1;\n"}
        files = {**ROOT, "turbo.json": '{"tasks": {"build": {}}}', **pk("alpha", {"build": "tsc"}), **pk("beta", {}),
                 ".github/workflows/ci.yml": job(*steps)}
        comps = [{"name": n, "paths": [f"packages/{n}/**"], "stack": "typescript", "kind": "unclassified"}
                 for n in ("alpha", "beta")]
        return [checks(files, n, comps)["l2.typechecker_in_ci"] for n in ("alpha", "beta")]

    def test_only_packages_with_the_task_are_unknown(self):
        alpha, beta = self.run_("""pnpm turbo build $(jq -r 'map("--filter " + .) | join(" ")' <<< "$X")""")
        self.assertEqual(alpha["result"], "unknown")
        self.assertIn("command substitution", alpha["detail"])
        self.assertNotIn("$(jq is no package.json script", alpha["detail"])
        self.assertEqual(beta["result"], "fail")

    def test_a_plain_run_settles_it(self):
        alpha, _ = self.run_("pnpm turbo build", "pnpm turbo build $(cat filters.txt)")
        self.assertEqual(alpha["result"], "pass")


class OnSuccessTscTest(unittest.TestCase):
    """tsc run by a tsdown `onSuccess` hook type-checks the package."""

    HELPER = ("import { spawn } from 'node:child_process';\nexport async function makeTypes(dir) {\n"
              "  const p = spawn(process.execPath, [tscBin, '-p', 'tsconfig.build.json'], { cwd: dir });\n"
              "  await new Promise((resolve, reject) => p.on('close', code => code !== 0 ? reject(code) : resolve()));\n}\n")

    def typecheck(self, hook, spec="@x/types"):
        conf = (f"import {{ makeTypes }} from '{spec}';\nimport {{ defineConfig }} from 'tsdown';\n"
                f"export default defineConfig({{ entry: ['src/a.ts'], dts: false, onSuccess: {hook} }});\n")
        types = {"name": "@x/types", "exports": {".": "./src/index.js", "./other": "./src/other.js"}}
        files = {**ROOT, "packages/types/package.json": json.dumps(types),
                 "packages/types/src/index.js": self.HELPER,
                 "packages/types/src/other.js": "export function makeTypes() {}\n",
                 "packages/alpha/package.json": json.dumps({"name": "alpha", "scripts": {"build": "tsdown"}}),
                 "packages/alpha/tsdown.config.ts": conf, "packages/alpha/src/a.ts": "export const a = 1;\n",
                 "packages/alpha/tsconfig.json": '{"compilerOptions": {"strict": true}, "include": ["src"]}',
                 ".github/workflows/ci.yml": job("pnpm -r build")}
        comps = [{"name": "alpha", "paths": ["packages/alpha/**"], "stack": "typescript", "kind": "unclassified"}]
        return checks(files, "alpha", comps)["l2.typechecker_in_ci"]["result"]

    def test_a_helper_that_spawns_tsc(self):
        self.assertEqual(self.typecheck("async () => { await makeTypes(process.cwd()); }"), "pass")

    def test_a_string_hook(self):
        self.assertEqual(self.typecheck("'tsc --noEmit'"), "pass")

    def test_another_hook_is_no_type_check(self):
        self.assertNotEqual(self.typecheck("'echo done'"), "pass")

    def test_another_module_of_the_package_is_not_it(self):
        self.assertNotEqual(self.typecheck("async () => { await makeTypes(process.cwd()); }", "@x/types/other"),
                            "pass")


class PrePostScriptTest(unittest.TestCase):
    """Yarn classic runs `pre<name>` scripts; Berry and pnpm (by default) do not."""

    def typecheck(self, extra, cmd="yarn build"):
        files = {"ui/package.json": json.dumps({"name": "ui", "scripts": {"prebuild": "tsc", "build": "vite build"}}),
                 "ui/tsconfig.json": '{"compilerOptions": {"strict": true}, "include": ["src"]}',
                 "ui/src/a.ts": "export const a = 1;\n", ".github/workflows/ci.yml": job(f"cd ui && {cmd}"), **extra}
        comps = [{"name": "ui", "paths": ["ui/**"], "stack": "typescript", "kind": "unclassified"}]
        return checks(files, "ui", comps)["l2.typechecker_in_ci"]["result"]

    def test_yarn_classic(self):
        self.assertEqual(self.typecheck({"ui/yarn.lock": "# THIS IS AN AUTOGENERATED FILE.\n# yarn lockfile v1\n"}),
                         "pass")

    def test_yarn_berry_and_pnpm(self):
        self.assertNotEqual(self.typecheck({"ui/yarn.lock": "# yarn lockfile v1\n", "ui/.yarnrc.yml": "nodeLinker: x\n"}),
                            "pass")
        self.assertNotEqual(self.typecheck({}, "pnpm build"), "pass")
        self.assertEqual(self.typecheck({"ui/.npmrc": "enable-pre-post-scripts=true\n"}, "pnpm build"), "pass")


class ShellWordsTest(unittest.TestCase):
    """A case pattern's `|` is no pipe; a same-repo workflow called by full ref is followed."""

    def test_a_case_pattern_is_no_command(self):
        from slopdr.adapters import split_commands
        got = split_commands('case "$P" in auto|standard) ;; *) echo bad; exit 1 ;; esac; echo a | grep b')
        self.assertNotIn("standard", " ".join(got[1:]))
        self.assertIn("grep b", got)
        self.assertIn("eslint .", split_commands("case $x in\n  a|b) eslint . ;;\nesac"))

    def test_a_full_ref_to_this_repo_is_local(self):
        from slopdr import audit
        from tests.helpers import make_repo
        caller = ("on: [pull_request]\njobs:\n  call:\n    uses: Acme/App/.github/workflows/test.yml@main\n")
        callee = "on: [workflow_call]\njobs:\n  t:\n    runs-on: x\n    steps:\n      - run: pytest\n"
        files = {"pyproject.toml": "[project]\nname = 'a'\n", "a/__init__.py": "", "tests/test_a.py":
                 "def test_a():\n    assert 1\n", ".github/workflows/pr.yml": caller, ".github/workflows/test.yml": callee,
                 ".slop-dr/config.json": json.dumps({"version": 1, "components": [
                     {"name": "root", "paths": ["**"], "stack": "python", "kind": "unclassified"}]})}
        got = {}
        for remote in ("acme/app", "other/app"):
            repo = make_repo(files)
            with open(repo / ".git" / "config", "a") as f:
                f.write(f'[remote "origin"]\n\turl = https://github.com/{remote}.git\n')
            comp = audit.run_audit(repo, write=False)["components"][0]
            got[remote] = next(c["result"] for c in comp["checks"] if c["id"] == "l3.verify_in_ci")
        self.assertEqual(got["acme/app"], "pass")
        self.assertNotEqual(got["other/app"], "pass")


class GoBoundaryTestTest(unittest.TestCase):
    """A Go test that fails on a forbidden import is a boundary, run by `go test`."""

    TEST = ('package disc\n\nimport (\n\t"go/parser"\n\t"go/token"\n\t"testing"\n)\n\n'
            'func TestNoAppImports(t *testing.T) {\n\tf, _ := parser.ParseFile(token.NewFileSet(), "disc.go", nil, '
            'parser.ImportsOnly)\n\tfor _, s := range f.Imports {\n\t\tif s.Path.Value == `"x/app"` {\n'
            '\t\t\tt.Errorf("forbidden import %s", s.Path.Value)\n\t\t}\n\t}\n}\n')

    def boundary(self, name):
        files = {"go.mod": "module x\n\ngo 1.22\n", "pkg/disc/disc.go": "package disc\n",
                 f"pkg/disc/{name}": self.TEST, ".github/workflows/ci.yml": job("go test ./...")}
        got = checks(files, "root", [{"name": "root", "paths": ["**"], "stack": "go", "kind": "unclassified"}])
        return got["l1.boundaries_declared"]["result"], got["l1.boundaries_in_ci"]["result"]

    def test_an_import_rule_test(self):
        self.assertEqual(self.boundary("dependency_boundary_test.go"), ("pass", "pass"))

    def test_a_third_party_ban_is_not_one(self):
        third = ('package disc\n\nfunc TestDeps(t *testing.T) {\n\tout, _ := exec.Command("go", "list", "-deps", ".")'
                 '.Output()\n\tassert.NotContains(t, string(out), "example.com/term")\n}\n')
        files = {"go.mod": "module example.org/app\n\ngo 1.22\n", "pkg/disc/disc.go": "package disc\n",
                 "pkg/disc/imports_test.go": third, ".github/workflows/ci.yml": job("go test ./...")}
        got = checks(files, "root", [{"name": "root", "paths": ["**"], "stack": "go", "kind": "unclassified"}])
        self.assertNotEqual(got["l1.boundaries_declared"]["result"], "pass")

    def test_another_test_is_not_one(self):
        self.assertNotEqual(self.boundary("disc_test.go")[0], "pass")


if __name__ == "__main__":
    unittest.main()
