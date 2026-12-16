"""Findings (invented repos): type-check wrappers, removed gates, dead paths filters, no pull request CI,
the per-kind rank, the settle line, pre-commit hook entries."""
import json
import unittest
from typing import ClassVar

from slopdr import audit
from tests.helpers import make_repo
from tests.test_0220_p3 import RUN, _result
from tests.test_0270_v3 import ci
from tests.test_0290_x4 import TS, _with_detail, ts_tests


def found(files, kind):
    return [f for f in audit.run_audit(make_repo(files), write=False)["findings"] if f["kind"] == kind]


def wf(on, *runs):
    return f"on:\n{on}jobs:\n  t:\n    runs-on: x\n    steps:\n" + "".join(f"      - run: {r}\n" for r in runs)


PKG = {"package.json": json.dumps({"name": "x", "workspaces": ["packages/*"]}),
       "packages/p/src/a.ts": "export const a = 1;\n", "packages/p/test/a.test.ts": "import {a} from '../src/a';\n",
       "packages/p/tsconfig.json": json.dumps({"compilerOptions": {"strict": True}, "include": ["src"]})}


class TypecheckWrapperTest(unittest.TestCase):
    """An unread type-check wrapper makes no claim for the paths under where it runs."""

    def test_a_wrapper_script_makes_no_claim(self):
        files = {**TS, "scripts/typecheck.mjs": "// runs tsc on each project\n",
                 ".github/workflows/ci.yml": ci("npx tsc --noEmit", "node scripts/typecheck.mjs")}
        self.assertEqual(ts_tests(files), [])

    def test_a_package_script_into_a_wrapper(self):
        pkg = json.dumps({"name": "p", "scripts": {"typecheck": "node ../../scripts/typecheck.mjs"}})
        files = {**PKG, "packages/p/package.json": pkg, "scripts/typecheck.mjs": "// tsc\n",
                 ".github/workflows/ci.yml": ci("npx tsc --noEmit -p packages/p/tsconfig.json",
                                                "cd packages/p && npm run typecheck")}
        self.assertEqual(ts_tests(files), [])

    def test_a_wrapper_elsewhere_or_a_neutral_name_still_claims(self):
        pkg = json.dumps({"name": "p", "scripts": {"typecheck": "node ../../scripts/typecheck.mjs"}})
        files = {**PKG, "packages/p/package.json": pkg, "packages/q/package.json": json.dumps({"name": "q"}),
                 "scripts/typecheck.mjs": "// tsc\n", "scripts/release.mjs": "// publish\n",
                 ".github/workflows/ci.yml": ci("npx tsc --noEmit -p packages/p/tsconfig.json",
                                                "cd packages/q && node ../../scripts/typecheck.mjs",
                                                "node scripts/release.mjs")}
        self.assertEqual(len(ts_tests(files)), 1)

    def test_bun_check_reads_as_tsc_on_its_project(self):
        # Bun's type checker: the project it names covers src only, so the tests stay unchecked
        files = {**PKG, "packages/p/package.json": json.dumps({"name": "p"}),
                 "packages/p/tsconfig.build.json": json.dumps({"extends": "./tsconfig.json", "include": ["src"]}),
                 ".github/workflows/ci.yml": ci("npx tsc -p packages/p/tsconfig.build.json",
                                                "bun check -p packages/p/tsconfig.json")}
        self.assertIn("packages/p/test/a.test.ts", " ".join(ts_tests(files)))
        wide = {**files, "packages/p/tsconfig.json": json.dumps({"compilerOptions": {"strict": True},
                                                                "include": ["src", "test"]})}
        self.assertEqual(ts_tests(wide), [])


class RemovedGateTest(unittest.TestCase):
    """A commented-out CI step that ran a check is a removed gate, at its file:line."""

    STEPS = ("on: [pull_request]\njobs:\n  t:\n    runs-on: x\n    steps:\n"
             "      - name: Core tests\n        working-directory: packages/core\n        run: npm test\n"
             "      # - name: Plugin tests\n      #   working-directory: packages/plugins\n      #   run: npm test\n")
    FILES: ClassVar[dict[str, str]] = {"package.json": json.dumps({"name": "x", "workspaces": ["packages/*"]}),
             "packages/core/package.json": json.dumps({"name": "c", "scripts": {"test": "vitest run"}}),
             "packages/core/src/a.ts": "export const a = 1;\n",
             "packages/plugins/package.json": json.dumps({"name": "p", "scripts": {"test": "vitest run"}}),
             "packages/plugins/src/a.ts": "export const a = 1;\n"}

    def test_commented_test_step(self):
        got = [(f["evidence"], f["text"]) for f in found({**self.FILES, ".github/workflows/ci.yml": self.STEPS},
                                                         "not_in_ci") if "commented out" in f["text"]]
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0][0], ".github/workflows/ci.yml:11")
        self.assertIn("`npm test` in packages/plugins is commented out", got[0][1])

    def test_moved_step_or_no_check_is_no_finding(self):
        moved = self.STEPS + "      - run: npm test\n        working-directory: packages/plugins\n"
        deploy = self.STEPS.replace("#   run: npm test", "#   run: ./deploy.sh")
        for text in (moved, deploy):
            self.assertEqual([f for f in found({**self.FILES, ".github/workflows/ci.yml": text}, "not_in_ci")
                              if "commented out" in f["text"]], [])


class CommentedVariantTest(unittest.TestCase):
    """A commented variant of a live step's command is no removed gate."""

    def test_commented_variant_beside_the_live_step(self):
        wf = ("on: [pull_request]\njobs:\n  t:\n    runs-on: x\n    steps:\n      - name: lint\n"
              "        run: npx eslint --max-warnings 0 .\n        # the following lints only changed files\n"
              "        # run: npx eslint --cache .\n")
        self.assertEqual([f for f in found({**RemovedGateTest.FILES, ".github/workflows/ci.yml": wf}, "not_in_ci")
                          if "commented out" in f["text"]], [])

    def test_another_script_of_the_same_runner_is_still_removed(self):
        wf = ("on: [pull_request]\njobs:\n  t:\n    runs-on: x\n    steps:\n      - run: pnpm run lint\n"
              "      # - run: pnpm run test\n")
        got = [f for f in found({**RemovedGateTest.FILES, ".github/workflows/ci.yml": wf}, "not_in_ci")
               if "commented out" in f["text"]]
        self.assertEqual(len(got), 1)


class PathsFilterTest(unittest.TestCase):
    """A paths filter entry naming a path not in the repo."""

    def test_typo_in_a_paths_filter(self):
        on = "  pull_request:\n    paths:\n      - src/**\n      - .pre-commit-config.yml\n"
        got = found({"src/a.py": "x = 1\n", ".pre-commit-config.yaml": "repos: []\n",
                     ".github/workflows/ci.yml": wf(on, "pytest")}, "ci_triggers")
        self.assertEqual([(f["evidence"], f["text"]) for f in got], [(
            ".github/workflows/ci.yml:5", ("ci.yml's paths filter names `.pre-commit-config.yml`, which is not in "
                                          "the repo: a change there never triggers the workflow"))])

    def test_existing_paths_folders_and_bare_globs_pass(self):
        on = ("  pull_request:\n    paths:\n      - src/**\n      - src\n      - '**/*.yaml'\n      - '!docs/**'\n"
              "      - 'src/{a,b}.py'\n      - ./src/a.py\n      - /src/**\n")
        self.assertEqual(found({"src/a.py": "x = 1\n", "src/b.py": "y = 1\n",
                                ".github/workflows/ci.yml": wf(on, "pytest")}, "ci_triggers"), [])
        # a YAML anchor and its alias name no path
        anchored = "  push:\n    paths: &p\n      - src/**\n  pull_request:\n    paths: *p\n"
        self.assertEqual(found({"src/a.py": "x = 1\n", ".github/workflows/ci.yml": wf(anchored, "pytest")},
                               "ci_triggers"), [])


class NoPullRequestTest(unittest.TestCase):
    """No workflow runs before the merge."""

    def test_push_to_main_only(self):
        got = found({"src/a.py": "x = 1\n", ".github/workflows/release.yml": wf(
            "  push:\n    branches: [main]\n  workflow_dispatch:\n", "pytest")}, "ci_triggers")
        self.assertEqual([f["evidence"] for f in got], [".github/workflows/release.yml:1"])
        self.assertIn("no workflow runs on pull requests", got[0]["text"])

    def test_any_pre_merge_run_is_no_finding(self):
        for on in ("  pull_request:\n", "  push:\n", "  push:\n    branches: ['**']\n",
                   "  push:\n    branches-ignore: [main]\n"):
            self.assertEqual(found({"src/a.py": "x = 1\n", ".github/workflows/ci.yml": wf(on, "pytest")},
                                   "ci_triggers"), [], on)
        # another CI system may run on pull requests
        self.assertEqual(found({"src/a.py": "x = 1\n", ".gitlab-ci.yml": "t:\n  script: pytest\n",
                                ".github/workflows/r.yml": wf("  push:\n    branches: [main]\n", "pytest")},
                               "ci_triggers"), [])


class RankByFilesTest(unittest.TestCase):
    """The partial-scope findings with the most files go first, before the cap."""

    def test_largest_first(self):
        files = {"package.json": json.dumps({"name": "x", "workspaces": ["packages/*"]})}
        for name, n in (("a", 1), ("b", 2), ("c", 3), ("d", 9)):
            files |= {f"packages/{name}/package.json": json.dumps({"name": name}),
                      f"packages/{name}/src/x.ts": "export const x = 1;\n",
                      f"packages/{name}/tsconfig.json": json.dumps({"compilerOptions": {"strict": True},
                                                                   "include": ["src"]}),
                      **{f"packages/{name}/test/t{i}.test.ts": "export {};\n" for i in range(n)}}
        files[".github/workflows/ci.yml"] = ci(*(f"npx tsc -p packages/{p}/tsconfig.json" for p in "abcd"))
        got = [f["text"].split(":")[0] for f in found(files, "partial_scope")]
        self.assertEqual(got, ["d", "c", "b"])


class SettleOnceTest(unittest.TestCase):
    """Checks waiting on the same unread commands name them once, as one question."""

    def test_same_commands_in_another_order(self):
        result = _result({**RUN, "l2.linter_in_ci": "unknown", "l2.typechecker_in_ci": "unknown"})
        result = _with_detail(result, {
            "l2.linter_in_ci": "CI runs commands the audit cannot read (ci.yml: `node --run lint`; ci.yml: `node x.mjs`)",
            "l2.typechecker_in_ci": "CI runs commands the audit cannot read (ci.yml: `node x.mjs`; ci.yml: `node --run lint`)"})
        # The line leads Could not tell
        self.assertTrue(audit._settle_line(result["components"]).endswith(
            "could not read, all on `node --run lint` in ci.yml."))

    def test_different_commands_keep_such_as(self):
        result = _result({**RUN, "l2.linter_in_ci": "unknown", "l2.typechecker_in_ci": "unknown"})
        result = _with_detail(result, {"l2.linter_in_ci": "CI runs make (ci.yml: make lint), unread",
                                       "l2.typechecker_in_ci": "CI runs make (ci.yml: make vet), unread"})
        self.assertIn("could not read, such as `make lint` in ci.yml", audit._settle_line(result["components"]))


class HookEntryTest(unittest.TestCase):
    """A hook whose entry command CI runs is in CI."""

    HOOKS = ("repos:\n  - repo: local\n    hooks:\n      - id: bare-names\n        name: names\n"
             "        entry: python scripts/check_names.py\n        language: system\n"
             "      - id: no-secrets\n        entry: python scripts/secrets.py\n        language: system\n"
             "      - id: inline\n        entry: python -c \"import sys\"\n        language: system\n")

    def test_entry_run_in_ci(self):
        got = found({"src/a.py": "x = 1\n", "scripts/check_names.py": "", "scripts/secrets.py": "",
                     ".pre-commit-config.yaml": self.HOOKS,
                     ".github/workflows/ci.yml": ci("pytest", "python3 scripts/check_names.py")}, "not_in_ci")
        text = " ".join(f["text"] for f in got if "pre-commit hooks" in f["text"])
        self.assertIn("(no-secrets, inline)", text)
        self.assertNotIn("bare-names", text)


if __name__ == "__main__":
    unittest.main()
