"""TypeScript stack: `turbo run <task>` credits a package by
its own script, the root's only as a `//#<task>` root task; a package script running tsgo type-checks."""
import json
import unittest

from tests.test_runners_tools import checks_of, ci, run


def files(turbo, root_lint="oxlint .", member_scripts=None):
    return {"package.json": json.dumps({"name": "root", "scripts": {"lint": root_lint}}),
            "pnpm-workspace.yaml": "packages:\n  - 'packages/*'\n",
            "turbo.json": turbo, ".oxlintrc.json": "{}\n",
            "packages/a/package.json": json.dumps({"name": "a", "scripts": member_scripts or {}}),
            "packages/a/src/a.ts": "x\n",
            ".github/workflows/ci.yml": ci("pnpm turbo run lint")}


COMPS = [{"name": "a", "paths": ["packages/a/**"], "stack": "typescript"},
         {"name": "root", "paths": ["**"], "stack": "typescript"}]


class TurboPerPackageTest(unittest.TestCase):
    def result(self, *args, **kw):
        got = run(files(*args, **kw), COMPS)
        return [checks_of(got, n)["l2.linter_in_ci"]["result"] for n in ("a", "root")]

    def test_root_script_without_root_task_runs_nowhere(self):
        self.assertNotIn("pass", self.result('{"tasks": {"lint": {}}}'))

    def test_registered_root_task_runs_the_root_script(self):
        self.assertEqual(self.result('{"tasks": {"//#lint": {}}}'), ["pass", "pass"])

    def test_package_with_its_own_script_is_linted(self):
        self.assertEqual(self.result('{"tasks": {"lint": {}}}', member_scripts={"lint": "oxlint src"})[0], "pass")


class TsgoScriptTest(unittest.TestCase):
    def test_a_script_running_tsgo_type_checks(self):
        got = run({"package.json": json.dumps({"name": "x", "scripts": {"typecheck": "tsgo --noEmit"}}),
                   "tsconfig.json": '{"compilerOptions": {"strict": true}}', "src/a.ts": "x\n",
                   ".github/workflows/ci.yml": ci("npm run typecheck")},
                  [{"name": "root", "paths": ["**"], "stack": "typescript"}])
        self.assertEqual(checks_of(got, "root")["l2.typechecker_in_ci"]["result"], "pass")


if __name__ == "__main__":
    unittest.main()
