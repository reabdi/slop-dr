"""CI reading: cases on invented files."""
import json
import unittest

from slopdr import adapters
from tests.helpers import make_repo
from tests.test_closed_world import checks, job

JUSTFILE = """py := ""
cleanup := "true"

# comment
sync version="":
    uv sync {{ if py != '' { '-p ' + py } else { '' } }}

lint: sync
\tuv run ruff check src/ tests
\t@uv run mypy src

cov *args="-x tests":
    uv run {{ if py != '' { '-p ' + py } else { '' } }} coverage run -m pytest {{args}}
    {{ if cleanup == "true" { "uv run coverage combine" } else { "" } }}

odd:
    {{ some_function() }} mypy src
"""


class JustTest(unittest.TestCase):
    def runs(self, cmd, files=None):
        repo = make_repo({"Justfile": JUSTFILE, **(files or {})}, git=False)
        return adapters.task_runs(repo, {"Justfile", *(files or {})}, cmd, None)

    def test_recipe_and_its_dependency(self):
        got = [c for c, _ in self.runs("just lint")]
        self.assertIn("uv run ruff check src/ tests", got)
        self.assertIn("uv run mypy src", got)
        self.assertTrue(any(c.startswith("uv sync") for c in got), got)

    def test_parameters_and_cli_values(self):
        got = [c for c, _ in self.runs('just py=${{ matrix.python }} cleanup="false" cov')]
        self.assertEqual(got, ["uv run  coverage run -m pytest -x tests"])
        got = [c for c, _ in self.runs("just cov tests/a.py")]
        self.assertEqual(got, ["uv run  coverage run -m pytest tests/a.py", "uv run coverage combine"])

    def test_unreadable_is_none(self):
        self.assertIsNone(self.runs("just odd"))  # an expression the audit cannot fill in
        self.assertIsNone(self.runs("just nope"))

    def test_ci_just_credits_the_recipe_tools(self):
        got = checks({"Justfile": JUSTFILE, ".github/workflows/ci.yml": job("just lint", "just cov")})
        for cid in ("l2.linter_in_ci", "l2.typechecker_in_ci", "l3.verify_in_ci"):
            self.assertEqual(got[cid]["result"], "pass", (cid, got[cid]["detail"]))

    def test_unreadable_recipe_stays_unknown(self):
        got = checks({"Justfile": JUSTFILE, ".github/workflows/ci.yml": job("just odd")})
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "unknown", got["l2.typechecker_in_ci"]["detail"])


TS = {"package.json": '{"name": "x", "private": true}', "tsconfig.json": '{"compilerOptions": {"strict": true}}',
      "src/a.ts": "export const a = 1\n", "src/a.test.ts": "import './a'\n"}
TS_COMP = [{"name": "root", "stack": "typescript", "paths": ["**"]}]


def ts_checks(cmds, scripts=None, extra=None):
    pkg = json.dumps({"name": "x", "private": True, "scripts": scripts or {}})
    return checks({**TS, "package.json": pkg, ".github/workflows/ci.yml": job(*cmds), **(extra or {})}, comps=TS_COMP)


class TestRunnersTest(unittest.TestCase):
    def test_bun_node_and_playwright_runners(self):
        for cmds, scripts in ((("bun test",), None), (("bun run test",), {"test": "bun test --parallel"}),
                              (("npm run unit",), {"unit": "c8 --merge-async node --test --test-timeout=240000"}),
                              (("npx nyc --reporter lcov node --test",), None),
                              (("npx playwright test",), None), (("yarn playwright test --project=chromium",), None)):
            got = ts_checks(cmds, scripts)["l3.verify_in_ci"]
            self.assertEqual(got["result"], "pass", (cmds, got["detail"]))

    def test_c8_report_is_no_test_run(self):
        self.assertNotEqual(ts_checks(["npx c8 report"])["l3.verify_in_ci"]["result"], "pass")


ADVISORY = """on: [push, pull_request]
jobs:
  typing:
    runs-on: x
    steps:
      - run: pytest
      - run: python manage.py collectstatic
      - name: Check typing
        continue-on-error: true
        run: |
          uv run mypy \\
            src/ | uv run mypy-baseline filter
"""


class AdvisoryTypeCheckTest(unittest.TestCase):
    def test_continue_on_error_type_check_is_a_decided_fail(self):
        got = checks({".github/workflows/ci.yml": ADVISORY})["l2.typechecker_in_ci"]
        self.assertEqual(got["result"], "fail", got["detail"])
        self.assertIn("continue-on-error", got["detail"])
        self.assertIn("ci.yml", got["detail"])

    def test_a_gating_run_elsewhere_still_passes(self):
        got = checks({".github/workflows/ci.yml": ADVISORY, ".github/workflows/b.yml": job("mypy src")})
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass")

    def test_without_the_advisory_step_it_stays_unknown(self):
        got = checks({".github/workflows/ci.yml": job("pytest", "python manage.py collectstatic")})
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "unknown", got["l2.typechecker_in_ci"]["detail"])


NEXT_CFG = "const config = {\n  typescript: {\n    ignoreBuildErrors: true,\n  },\n}\nexport default config\n"


def next_checks(cfg, next_version="16.1.0", cmds=("npm run build",), extra=None):
    pkg = json.dumps({"name": "x", "private": True, "scripts": {"build": "node scripts/x.mjs && next build"},
                      "dependencies": {"next": next_version}})
    files = {**TS, "package.json": pkg, "next.config.ts": cfg, "scripts/x.mjs": "import './y.mjs'\n",
             ".github/workflows/ci.yml": job(*cmds), **(extra or {})}
    return checks(files, comps=TS_COMP)


class NextBuildTest(unittest.TestCase):
    def test_ignore_build_errors_checks_nothing(self):
        got = next_checks(NEXT_CFG)["l2.typechecker_in_ci"]
        self.assertEqual(got["result"], "fail", got["detail"])
        self.assertIn("ignoreBuildErrors", got["detail"])

    def test_next_build_that_type_checks_passes(self):
        # `next build` runs tsc on its app unless next.config sets typescript.ignoreBuildErrors
        got = next_checks("export default {}\n")["l2.typechecker_in_ci"]
        self.assertEqual(got["result"], "pass", got["detail"])

    def test_a_step_of_its_own_the_audit_cannot_read_holds_it(self):
        got = next_checks(NEXT_CFG, cmds=("npm run build", "node scripts/x.mjs"))["l2.typechecker_in_ci"]
        self.assertEqual(got["result"], "unknown", got["detail"])

    def test_a_tsc_run_still_passes(self):
        got = next_checks(NEXT_CFG, cmds=("npm run build", "npx tsc --noEmit"))["l2.typechecker_in_ci"]
        self.assertEqual(got["result"], "pass", got["detail"])

    def test_inert_only_when_it_also_lints_nothing(self):
        repo = make_repo({"package.json": json.dumps({"dependencies": {"next": "^15.2.0"}}),
                          "next.config.mjs": NEXT_CFG}, git=False)
        listed = {"package.json", "next.config.mjs"}
        self.assertEqual(adapters._next_build(repo, listed, ["next", "build"], None), (False, True))
        cfg = NEXT_CFG.replace("typescript:", "eslint: { ignoreDuringBuilds: true },\n  typescript:")
        (repo / "next.config.mjs").write_text(cfg)
        self.assertEqual(adapters._next_build(repo, listed, ["next", "build"], None), (False, False))
        self.assertIsNone(adapters._next_build(repo, listed, ["next", "dev"], None))


class NoCheckTest(unittest.TestCase):
    def test_no_check_emit_is_no_tsc_run(self):
        self.assertFalse(adapters.runs_token("tsc -p tsconfig.build.json --noCheck", "tsc"))
        self.assertTrue(adapters.runs_token("tsc -p tsconfig.json --noEmit", "tsc"))
        got = ts_checks(["npm run build"], {"build": "tsc -p tsconfig.json --noCheck"})["l2.typechecker_in_ci"]
        self.assertEqual(got["result"], "fail", got["detail"])  # read, and inert: no unknown either

    def test_evidence_names_the_checking_run(self):
        got = ts_checks(["npm run build"], {"build": "tsc --noCheck"},
                        extra={".github/workflows/b.yml": job("npx tsc --noEmit")})["l2.typechecker_in_ci"]
        self.assertEqual(got["result"], "pass")
        self.assertIn("b.yml", got["detail"])
        self.assertNotIn("ci.yml", got["detail"])


TSUP = "import { defineConfig } from 'tsup'\n\nexport default defineConfig({\n  entry: {index: 'src/index.ts', cli: 'src/cli.ts'},\n  {dts}\n  format: ['esm'],\n})\n"


def tsup_checks(dts, cmds=("npm run build",), build="tsup"):
    return ts_checks(cmds, {"build": build}, extra={"tsup.config.ts": TSUP.replace("{dts}", dts), "src/cli.ts": "x\n"})


class TsupDtsTest(unittest.TestCase):
    def test_reading_the_config(self):
        repo = make_repo({"tsup.config.ts": TSUP.replace("{dts}", "dts: { entry: { index: 'src/index.ts' } },")},
                         git=False)
        listed = {"tsup.config.ts"}
        self.assertEqual(adapters._tsup(repo, listed, ["tsup"], None), ("partial", ["src/cli.ts"]))
        self.assertEqual(adapters._tsup(repo, listed, ["tsup", "--dts"], None), ("full", []))
        (repo / "tsup.config.ts").write_text(TSUP.replace("{dts}", "dts: true,"))
        self.assertEqual(adapters._tsup(repo, listed, ["tsup"], None), ("full", []))
        (repo / "tsup.config.ts").write_text(TSUP.replace("{dts}", ""))
        self.assertEqual(adapters._tsup(repo, listed, ["tsup"], None), ("none", []))
        # tsc in an onSuccess hook type-checks the package
        (repo / "tsup.config.ts").write_text(TSUP.replace("{dts}", "dts: true, onSuccess: 'tsc --noEmit',"))
        self.assertEqual(adapters._tsup(repo, listed, ["tsup"], None), ("full", []))
        (repo / "tsup.config.ts").write_text(TSUP.replace("{dts}", "dts: true, onSuccess: 'node scripts/copy.js',"))
        self.assertIsNone(adapters._tsup(repo, listed, ["tsup"], None))
        self.assertIsNone(adapters._tsup(repo, set(), ["tsup"], None))  # no config it can read

    def test_full_dts_build_type_checks(self):
        got = tsup_checks("dts: true,")["l2.typechecker_in_ci"]
        self.assertEqual(got["result"], "pass", got["detail"])
        self.assertIn("tsup", got["detail"])

    def test_narrow_dts_entry_is_partial(self):
        got = tsup_checks("dts: { entry: { index: 'src/index.ts' } },")["l2.typechecker_in_ci"]
        self.assertEqual(got["result"], "fail", got["detail"])
        self.assertIn("src/cli.ts", got["detail"])

    def test_no_dts_checks_nothing(self):
        got = tsup_checks("")["l2.typechecker_in_ci"]
        self.assertEqual(got["result"], "fail", got["detail"])


WORKSPACE = {"package.json": json.dumps({"name": "root", "private": True, "scripts": {"lint": "turbo run lint"}}),
             "pnpm-workspace.yaml": "packages:\n  - 'packages/*'\n", "turbo.json": '{"tasks": {"lint": {}}}',
             "packages/a/package.json": json.dumps({"name": "a", "scripts": {"lint": "oxlint --max-warnings 0"}}),
             "packages/a/.oxlintrc.json": "{}", "packages/a/tsconfig.json": "{}", "packages/a/src/x.ts": "x\n",
             "packages/b/package.json": json.dumps({"name": "b"}), "packages/b/src/y.ts": "y\n"}
WS_COMPS = [{"name": "a", "stack": "typescript", "paths": ["packages/a/**"]},
            {"name": "root", "stack": "typescript", "paths": ["**"]}]


class TurboTest(unittest.TestCase):
    def test_pnpm_turbo_with_turbo_flags_follows_each_package(self):
        cmd = "pnpm turbo run lint --filter=!b --concurrency=3 -- --threads=4"
        got = checks({**WORKSPACE, ".github/workflows/ci.yml": job(cmd)}, name="a", comps=WS_COMPS)["l2.linter_in_ci"]
        self.assertEqual(got["result"], "pass", got["detail"])

    def test_a_dry_run_is_inert_and_never_the_reason(self):
        dry = 'hash="$(pnpm exec turbo run build --dry=json | jq -r .x)"'
        files = {**WORKSPACE, ".github/workflows/warm.yml": job(dry), ".github/workflows/ci.yml": job("npx vitest")}
        got = checks(files, name="a", comps=WS_COMPS)["l2.linter_in_ci"]
        self.assertEqual(got["result"], "fail", got["detail"])
        self.assertNotIn("warm.yml", got["detail"])


class InstallOnlyTest(unittest.TestCase):
    def test_pre_commit_install_runs_no_hook(self):
        for cmd in ("uv run pre-commit install", "pre-commit install-hooks", "prek install", "pre-commit autoupdate"):
            self.assertFalse(adapters.runs_token(cmd, "pre-commit"), cmd)
        self.assertTrue(adapters.runs_token("uv run pre-commit run --all-files", "pre-commit"))
        self.assertTrue(adapters._inert(["playwright", "install", "--with-deps"]))

    def test_evidence_names_the_step_that_runs_the_hooks(self):
        hooks = "repos:\n  - repo: https://github.com/astral-sh/ruff-pre-commit\n    rev: v0.6.0\n    hooks:\n      - id: ruff\n"
        got = checks({".pre-commit-config.yaml": hooks, ".github/workflows/a.yml": job("uv run pre-commit install"),
                      ".github/workflows/b.yml": job("pre-commit run --all-files")})["l2.linter_in_ci"]
        self.assertEqual(got["result"], "pass", got["detail"])
        self.assertNotIn("a.yml", got["detail"])


if __name__ == "__main__":
    unittest.main()


class PlaywrightTestDirTest(unittest.TestCase):
    """A root `playwright test` runs the tests under its config's testDir, so it is no
    test suite for a component outside that folder."""

    def verify(self, path, config):
        from tests.test_runners_tools import checks_of, run
        files = {"package.json": '{"scripts": {}}', "e2e/a.e2e.ts": "test()\n", "tools/x/a.test.mjs": "test()\n",
                 "tools/x/b.mjs": "x\n",
                 ".github/workflows/ci.yml": "on: [pull_request]\njobs:\n  a:\n    runs-on: x\n    steps:\n"
                                             "      - run: npx playwright test\n"}
        if config is not None:
            files["playwright.config.ts"] = config
        got = checks_of(run(files, [{"name": "c", "paths": [path], "stack": "generic"}]), "c")["l3.verify_in_ci"]
        return got["result"], got["detail"]

    def test_a_component_outside_test_dir_is_not_credited(self):
        self.assertNotEqual(self.verify("tools/**", 'export default { testDir: "./e2e" }\n')[0], "pass")

    def test_the_component_holding_test_dir_is_credited(self):
        self.assertEqual(self.verify("e2e/**", 'export default { testDir: "./e2e" }\n')[0], "pass")
