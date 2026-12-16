"""Unknown reasons and unread runners: cases on invented files."""
import json
import unittest

from slopdr import adapters
from tests.test_closed_world import job
from tests.test_runners_tools import checks_of, run

WEB = {"name": "web", "stack": "typescript", "paths": ["web/**"]}
API = {"name": "api", "stack": "go", "paths": ["*.go", "go.mod"]}
SH = {"name": "sh", "stack": "generic", "paths": ["scripts/**"]}


def web_repo(*commands, **more):
    """A Go module with a TypeScript app in web/ (ESLint and tsc configured, neither run unless a command does)."""
    return {"go.mod": "module example.com/m\n\ngo 1.22\n", "main.go": "package main\n\nfunc main() {}\n",
            "main_test.go": "package main\n", "scripts/build.sh": "#!/bin/sh\necho hi\n",
            "web/package.json": json.dumps({"name": "web", "scripts": {"build": "vite build"}}),
            "web/eslint.config.js": "export default [{rules: {eqeqeq: 'error'}}]\n",
            "web/tsconfig.json": json.dumps({"compilerOptions": {"strict": True}, "include": ["src"]}),
            "web/src/a.ts": "export const a = 1\n",
            ".github/workflows/ci.yml": job("go vet ./...", "go test ./...", *commands), **more}


def web(*commands, **more):
    return checks_of(run(web_repo(*commands, **more), [WEB, API, SH]), "web")


class InertCommandsTest(unittest.TestCase):
    """Setup, install, server-start and checksum commands hold no check, so the check is a plain fail."""

    def assert_fails(self, *commands):
        got = web(*commands)
        for cid in ("l2.linter_in_ci", "l2.typechecker_in_ci"):
            self.assertEqual(got[cid]["result"], "fail", (commands, got[cid]["detail"]))

    def test_installs_and_setup_of_other_ecosystems(self):
        """`gem install`, `bundle config`, `composer install`, `npm audit`."""
        self.assert_fails("gem install rubocop -v 1.86.0", "bundle config set --local path vendor/bundle",
                          "composer install --no-progress", "npm audit --audit-level=moderate", "dotnet restore")

    def test_checksums_and_listings(self):
        """`find dist ... -exec sha256sum {} \\;`, `go list ./...`, `go tool cover`."""
        self.assert_fails(r"find dist -maxdepth 2 -type f -exec sha256sum {} \;", "sha256sum --check --strict sums.txt",
                          "go list ./...", "go tool cover -func=coverage.out")

    def test_a_known_tool_behind_xargs_is_no_unread_command_and_earns_no_credit(self):
        """`go list ./... | xargs -L1 golint -set_exit_status`."""
        got = web("git ls-files 'web/*.ts' | xargs npx eslint", "go list ./... | xargs -L1 golint -set_exit_status")
        self.assertEqual(got["l2.linter_in_ci"]["result"], "fail", got["l2.linter_in_ci"]["detail"])
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "fail", got["l2.typechecker_in_ci"]["detail"])
        got = web("ls | xargs ./bin/checker")
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "unknown")

    def test_find_that_runs_a_program_still_holds(self):
        got = web(r"find web -name '*.ts' -exec ./bin/checker {} \;")
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "unknown")

    def test_a_server_started_in_the_background_holds_nothing(self):
        """`./app server -migrate &`."""
        self.assert_fails("./app server -migrate &")

    def test_a_background_command_the_step_waits_for_still_holds(self):
        got = web("|\n          ./bin/checks web &\n          wait")
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "unknown")
        self.assertIn("./bin/checks web", got["l2.typechecker_in_ci"]["detail"])

    def test_retry_and_timeout_wrappers_run_their_command(self):
        """`kit-retry 3 5 bun install`, `timeout 25m pnpm nx run-many ...`."""
        self.assert_fails("kit-retry 3 5 npm ci", "timeout 10m npm install", "retry npx playwright install chromium")
        got = web("cd web && timeout -k 10s 5m npx tsc --noEmit", "cd web && kit-retry 3 5 npx eslint .")
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass")
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass")

    def test_wrapper_words(self):
        launched = adapters._launched
        self.assertEqual(launched(["timeout", "25m", "pnpm", "nx", "run-many"]), (["pnpm", "nx", "run-many"], "timeout"))
        self.assertEqual(launched(["kit-retry", "3", "5", "bun", "install"]), (["bun", "install"], "kit-retry"))
        self.assertIsNone(launched(["xargs", "-L1", "golint", "-set_exit_status"]))  # read past, never credited
        self.assertEqual(adapters._past_xargs(["xargs", "-n", "1", "golint", "-x"]), ["golint", "-x"])
        self.assertEqual(adapters.tool_at("gotestsum --packages ./a/... -- -run X", "go test"),
                         ["go", "test", "-run", "X", "./a/..."])
        self.assertIsNone(launched(["retry"]))


class OtherLanguageToolsTest(unittest.TestCase):
    """An unread command of another language's toolchain cannot lint or type-check this component; for the
    tests it is named last."""

    def test_a_go_linter_action_and_go_commands_do_not_hold_typescript_checks(self):
        """`golangci/golangci-lint-action@v7` named for the frontend's type checker."""
        files = web_repo("govulncheck ./...", "xargs -L1 golint -set_exit_status")
        files[".github/workflows/ci.yml"] += "      - uses: golangci/golangci-lint-action@v7\n"
        got = checks_of(run(files, [WEB, API, SH]), "web")
        for cid in ("l2.linter_in_ci", "l2.typechecker_in_ci"):
            self.assertEqual(got[cid]["result"], "fail")
            self.assertIn("no CI step reaches this component", got[cid]["detail"])
            self.assertIn("govulncheck", got[cid]["detail"])

    def test_a_subcommand_that_runs_any_program_still_holds(self):
        got = web("go run ./tools/checkall")
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "unknown")

    def test_a_component_with_a_file_of_that_language_is_still_held(self):
        got = web("govulncheck ./...", **{"web/tools/gen.go": "package main\n"})
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "unknown")

    def test_for_the_tests_it_stays_unknown_and_is_named_last(self):
        """Go tests run the shell scripts, so a Go command may still be the component's test run."""
        got = checks_of(run(web_repo("govulncheck ./...", "./bin/selftest scripts"), [WEB, API, SH]), "sh")
        detail = got["l3.verify_in_ci"]["detail"]
        self.assertEqual(got["l3.verify_in_ci"]["result"], "unknown")
        self.assertLess(detail.index("./bin/selftest"), detail.index("govulncheck"))

    def test_bound_away(self):
        away = adapters._bound_away
        self.assertTrue(away("go build ./...", ["web/a.ts"]))
        self.assertTrue(away("cargo deny check", ["web/a.ts"]))
        self.assertFalse(away("cargo xtask lint", ["web/a.ts"]))
        self.assertFalse(away("go build ./...", ["web/a.ts", "x/main.go"]))
        self.assertFalse(away("./bin/tool", ["web/a.ts"]))
        self.assertTrue(away("xargs -L1 golint -set_exit_status", ["web/a.ts"]))
        # a build that may run the frontend's npm scripts, and `go tool`, which runs any module tool
        for cmd in ("./mvnw verify", "gradle build", "dotnet publish", "go tool task lint", "cargo tauri build"):
            self.assertFalse(away(cmd, ["web/a.ts"]), cmd)


class FixtureRuleTestTest(unittest.TestCase):
    """An import-rule test that builds
    its subject in a temporary directory tests a tool on fixtures, not this component's imports."""

    def test_a_rule_test_over_a_temp_dir_declares_no_boundary(self):
        from slopdr import audit
        from tests.helpers import make_repo
        from tests.test_0230_findings import RULE_REPO, RULE_TEST, check
        fixture = "import { mkdtempSync } from 'node:fs';\nconst root = mkdtempSync('x-');\n" + RULE_TEST
        got = audit.run_audit(make_repo({**RULE_REPO, "tests/console-imports.test.ts": fixture}), write=False)
        self.assertEqual(check(got, "l1.boundaries_declared")["result"], "fail")
        got = audit.run_audit(make_repo(RULE_REPO), write=False)
        self.assertEqual(check(got, "l1.boundaries_declared")["result"], "pass")


def nx_repo(ci, **more):
    """An Nx workspace of two project.json projects (no package.json scripts): web and api."""
    def project(name, cwd):
        return json.dumps({"name": name, "targets": {
            "lint": {"executor": "@nx/eslint:lint"}, "test": {"executor": "@nx/jest:jest"},
            "typecheck": {"executor": "nx:run-commands", "options": {"command": "tsc --noEmit", **cwd}},
            "e2e": {"executor": "@nx/playwright:playwright"}}})
    files = {"package.json": json.dumps({"name": "ws", "devDependencies": {"nx": "20", "eslint": "9"}}), "nx.json": "{}",
             "eslint.config.js": "export default [{rules: {eqeqeq: 'error'}}]\n",
             ".github/workflows/ci.yml": job("npm ci", ci)}
    for name in ("web", "api"):
        files |= {f"apps/{name}/project.json": project(name, {"cwd": "{projectRoot}"} if name == "web" else {}),
                  f"apps/{name}/tsconfig.json": json.dumps({"compilerOptions": {"strict": True}}),
                  f"apps/{name}/src/a.ts": "export const a = 1\n", f"apps/{name}/src/a.test.ts": "test('a', () => {})\n"}
    got = run({**files, **more}, [{"name": n, "stack": "typescript", "paths": [f"apps/{n}/**"]} for n in ("web", "api")])
    return checks_of(got, "web"), checks_of(got, "api")


class NxProjectJsonTest(unittest.TestCase):
    """`nx run-many -t` / `nx affected -t` with targets a project.json defines."""

    def test_run_many_runs_the_project_json_targets(self):
        web, api = nx_repo("npx nx run-many -t lint test typecheck")
        for got in (web, api):
            self.assertEqual(got["l2.linter_in_ci"]["result"], "pass", got["l2.linter_in_ci"]["detail"])
            self.assertEqual(got["l3.verify_in_ci"]["result"], "pass", got["l3.verify_in_ci"]["detail"])
        self.assertEqual(web["l2.typechecker_in_ci"]["result"], "pass", web["l2.typechecker_in_ci"]["detail"])
        # api's run-commands sets no cwd: it runs from the workspace root, which is not read as api's type check
        self.assertNotEqual(api["l2.typechecker_in_ci"]["result"], "pass")

    def test_affected_and_timeout(self):
        web, _ = nx_repo("timeout 20m npx nx affected -t lint")
        self.assertEqual(web["l2.linter_in_ci"]["result"], "pass")
        self.assertNotEqual(web["l3.verify_in_ci"]["result"], "pass")

    def test_projects_named_by_project_json_are_respected(self):
        web, api = nx_repo("npx nx run-many -t lint -p api")
        self.assertEqual(api["l2.linter_in_ci"]["result"], "pass")
        self.assertNotEqual(web["l2.linter_in_ci"]["result"], "pass")
        web, api = nx_repo("npx nx run web:lint")
        self.assertEqual(web["l2.linter_in_ci"]["result"], "pass")
        self.assertNotEqual(api["l2.linter_in_ci"]["result"], "pass")

    def test_an_executor_the_audit_does_not_read_stays_unknown(self):
        web, _ = nx_repo("npx nx run-many -t e2e")
        self.assertEqual(web["l3.verify_in_ci"]["result"], "unknown")
        self.assertIn("e2e", web["l3.verify_in_ci"]["detail"])

    def test_nx_commands_that_run_no_target_are_inert(self):
        """`pnpm nx start-ci-run` and `nx show projects` named as the unread step."""
        web, _ = nx_repo("npx nx start-ci-run", **{".github/workflows/x.yml": job(
            "PROJECTS=$(npx nx show projects --affected --json)", "npx nx report")})
        for cid in ("l2.linter_in_ci", "l2.typechecker_in_ci", "l3.verify_in_ci"):
            self.assertEqual(web[cid]["result"], "fail", web[cid]["detail"])


class VitePlusTest(unittest.TestCase):
    """`vp -C <dir> run <script>`, `vp run <script>`, `vp check` with typeCheck."""

    def repo(self, *commands, type_check="true", script="vp check src"):
        vite = "import { defineConfig } from 'vite-plus'\nexport default defineConfig({lint: {options: {typeCheck: %s}}})\n"
        return {"package.json": json.dumps({"name": "ws", "workspaces": ["web"]}),
                "web/package.json": json.dumps({"name": "web", "scripts": {
                    "check": script, "types": "tsc --noEmit", "test": "vp test run"}}),
                "web/vite.config.ts": vite % type_check, "web/.oxlintrc.json": json.dumps({"rules": {"eqeqeq": "error"}}),
                "web/tsconfig.json": json.dumps({"compilerOptions": {"strict": True}, "include": ["src"]}),
                "web/src/a.ts": "export const a = 1\n", "web/src/a.test.ts": "test('a', () => {})\n",
                ".github/workflows/ci.yml": job(*commands)}

    def web(self, *commands, **kw):
        return checks_of(run(self.repo(*commands, **kw), [WEB]), "web")

    def test_dash_c_runs_the_package_script_of_that_folder(self):
        got = self.web("vp install", "vp -C web run types", "vp -C web run test")
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass", got["l2.typechecker_in_ci"]["detail"])
        self.assertEqual(got["l3.verify_in_ci"]["result"], "pass", got["l3.verify_in_ci"]["detail"])
        self.assertEqual(got["l2.linter_in_ci"]["result"], "fail", got["l2.linter_in_ci"]["detail"])

    def test_vp_check_type_checks_when_the_config_says_so(self):
        got = self.web("cd web && vp run check")
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass", got["l2.linter_in_ci"]["detail"])
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass", got["l2.typechecker_in_ci"]["detail"])
        got = self.web("cd web && vp run check", type_check="false")
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass")
        self.assertNotEqual(got["l2.typechecker_in_ci"]["result"], "pass")

    def test_setup_commands_are_inert(self):
        got = self.web("vp install --frozen-lockfile", "vp -C web exec playwright install --with-deps chromium",
                       "vp fmt --check", "vp pm pack", "vp config", "cd web && vp build")
        for cid in ("l2.linter_in_ci", "l2.typechecker_in_ci", "l3.verify_in_ci"):
            self.assertEqual(got[cid]["result"], "fail", got[cid]["detail"])

    def test_words(self):
        def first(cmd):
            return adapters.stages(cmd)[0][0]
        self.assertEqual(first("vp -C web run check"), ["pnpm", "-C", "web", "run", "check"])
        self.assertEqual(first("vp test run --coverage"), ["vitest", "run", "--coverage"])
        self.assertEqual(first("vp check src"), ["vp", "check", "src"])


GO_FILES = {"go.mod": "module example.com/m\n\ngo 1.22\n", "main.go": "package main\n\nfunc main() {}\n",
            "main_test.go": "package main\n", ".custom-gcl.yml": "version: v2.1.0\nplugins: []\n",
            ".golangci.yml": "version: '2'\nlinters:\n  enable: [errcheck]\n"}


class GoRunnersTest(unittest.TestCase):
    """gotestsum is `go test`; `./custom-gcl run` is golangci-lint."""

    def api(self, *commands):
        return checks_of(run({**GO_FILES, ".github/workflows/ci.yml": job(*commands)}, [API]), "api")

    def test_gotestsum_runs_the_tests(self):
        for cmd in ("gotestsum --format testname -- -race -p 1 ./...", "go tool gotestsum --format pkgname",
                    "gotestsum"):
            got = self.api("go install gotest.tools/gotestsum@latest", cmd)
            self.assertEqual(got["l3.verify_in_ci"]["result"], "pass", (cmd, got["l3.verify_in_ci"]["detail"]))
            self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass", cmd)

    def test_a_raw_command_is_not_read_as_go_test(self):
        got = self.api("gotestsum --raw-command -- ./scripts/run.sh")
        self.assertNotEqual(got["l3.verify_in_ci"]["result"], "pass")
        self.assertIsNone(adapters.tool_at("gotestsum --version", "go test"))

    def test_packages_named_elsewhere_do_not_reach(self):
        files = {**GO_FILES, "tools/x/go.mod": "module example.com/x\n\ngo 1.22\n", "tools/x/x.go": "package x\n",
                 "tools/x/x_test.go": "package x\n", ".github/workflows/ci.yml": job("gotestsum -- ./...")}
        got = run(files, [API, {"name": "x", "stack": "go", "paths": ["tools/x/**"]}])
        self.assertEqual(checks_of(got, "api")["l3.verify_in_ci"]["result"], "pass")
        self.assertNotEqual(checks_of(got, "x")["l3.verify_in_ci"]["result"], "pass")

    def test_custom_gcl_is_golangci_lint(self):
        got = self.api("golangci-lint custom", "./custom-gcl config verify", "./custom-gcl run ./...")
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass", got["l2.linter_in_ci"]["detail"])
        got = self.api("./custom-gcl config verify")
        self.assertNotEqual(got["l2.linter_in_ci"]["result"], "pass")


PIPELINE = """\
common:
  - &setup ./ci/setup.sh
  - &lint 'section ":mag: lint" npx eslint .'
steps:
  - label: ":mag: Lint"
    key: lint
    command:
      - *setup
      - cd web && npx eslint .
  - label: "Types"
    command: "cd web && npx tsc --noEmit"
  - group: "Tests"
    steps:
      - label: "unit"
        commands: |
          cd web
          npx vitest run
  - label: "Deploy"
    if: build.branch == pipeline.default_branch
    command: ./ci/deploy.sh
  - wait
  - label: "Go"
    command: go test ./...
"""


class BuildkiteTest(unittest.TestCase):
    """`.buildkite/pipeline.yml` steps are CI; `cache.yml` is never named as unread CI."""

    def files(self, pipeline=PIPELINE, **more):
        files = web_repo()
        del files[".github/workflows/ci.yml"]
        files["web/src/a.test.ts"] = "test('a', () => {})\n"
        return {**files, ".buildkite/pipeline.yml": pipeline, ".buildkite/cache.yml": "caches:\n  - name: x\n",
                ".buildkite/scripts/x.sh": "echo hi\n", "ci/setup.sh": "npm ci\n", "ci/deploy.sh": "npx eslint .\n",
                **more}

    def test_steps_are_read_as_commands(self):
        runs = adapters.parse_buildkite(PIPELINE)["runs"]  # the `if:` step is left out
        self.assertEqual(runs, [("./ci/setup.sh", None), ("npx eslint .", "web"), ("npx tsc --noEmit", "web"),
                                ("npx vitest run", "web"), ("go test ./...", None)])

    def test_the_pipeline_gates_the_components(self):
        from unittest import mock

        from slopdr import audit
        from tests.helpers import make_repo
        cfg = {"version": 1, "components": [dict(c, kind="library") for c in (WEB, API)]}
        repo = make_repo({".slop-dr/config.json": json.dumps(cfg), **self.files()})
        real = adapters.other_ci
        # the audit passes the repo to other_ci (the controller's one-line patch); stand in for it until it lands
        with mock.patch.object(audit, "other_ci", lambda files, _repo=None: real(files, repo)):
            got = audit.run_audit(repo, write=False)
        web, api = checks_of(got, "web"), checks_of(got, "api")
        for cid in ("l2.linter_in_ci", "l2.typechecker_in_ci", "l3.verify_in_ci"):
            self.assertEqual(web[cid]["result"], "pass", (cid, web[cid]["detail"]))
        self.assertEqual(api["l3.verify_in_ci"]["result"], "pass", api["l3.verify_in_ci"]["detail"])
        self.assertIn(".buildkite/pipeline.yml", web["l2.linter_in_ci"]["detail"])

    def test_cache_yml_is_never_unread_ci(self):
        from tests.helpers import make_repo
        repo = make_repo(self.files(), git=False)
        self.assertIsNone(adapters.other_ci(sorted(self.files()), repo))
        # a second pipeline file is still CI the audit does not read, and it is the one named
        more = self.files(**{".buildkite/nightly.yml": "steps:\n  - command: make nightly\n"})
        self.assertEqual(adapters.other_ci(sorted(more), make_repo(more, git=False)),
                         ".buildkite/nightly.yml defines CI the audit does not read")
        # so is a pipeline.yml with no command step the audit can find
        bare = self.files(pipeline="x: 1\n")
        self.assertEqual(adapters.other_ci(sorted(bare), make_repo(bare, git=False)),
                         ".buildkite/pipeline.yml defines CI the audit does not read")
        only_cache = {k: v for k, v in self.files().items() if k != ".buildkite/pipeline.yml"}
        self.assertIsNone(adapters.other_ci(sorted(only_cache), make_repo(only_cache, git=False)))


class BuildWrapperTest(unittest.TestCase):
    """`./gradlew` and `./mvnw` are the build tool: the task is read, never the wrapper's text."""

    WRAPPER = "#!/bin/sh\n# Gradle start up script\ncase $link in\n  /*) app_path=$link ;;\nesac\nexec java \"$@\"\n"

    def java(self, *commands, build="build.gradle.kts"):
        files = {f"lib/{build}": "plugins { java }\n", "lib/gradlew": self.WRAPPER, "lib/mvnw": self.WRAPPER,
                 "lib/src/main/java/A.java": "class A {}\n", "lib/src/test/java/ATest.java": "class ATest {}\n",
                 ".github/workflows/ci.yml": job(*commands)}
        return checks_of(run(files, [{"name": "lib", "stack": "generic", "paths": ["lib/**"]}]), "lib")

    def test_a_lifecycle_task_runs_the_tests(self):
        for cmd in ("cd lib && ./gradlew check jar --no-daemon", "cd lib && ./gradlew :app:build",
                    "cd lib && ./mvnw -B verify", "cd lib && gradle test"):
            got = self.java(cmd)
            self.assertEqual(got["l3.verify_in_ci"]["result"], "pass", (cmd, got["l3.verify_in_ci"]["detail"]))

    def test_a_task_that_runs_no_test_is_not_credited_and_the_wrapper_is_not_read(self):
        for cmd in ("cd lib && ./gradlew jar", "cd lib && ./gradlew build -x test", "cd lib && ./mvnw package -DskipTests"):
            got = self.java(cmd)
            self.assertNotEqual(got["l3.verify_in_ci"]["result"], "pass", cmd)
            self.assertNotIn("app_path", got["l3.verify_in_ci"]["detail"])
            self.assertNotIn("exec java", got["l3.verify_in_ci"]["detail"])

    def test_words(self):
        self.assertIsNone(adapters.script_path("./gradlew check"))
        self.assertIsNone(adapters.script_path("bash ./mvnw verify"))
        self.assertEqual(adapters.script_path("./scripts/build.sh"), "./scripts/build.sh")
        self.assertEqual(adapters.tool_at("./gradlew check jar --no-daemon", "gradlew test"), ["gradlew", "test"])
        self.assertEqual(adapters.tool_at("./mvnw -B verify", "mvn test"), ["mvn", "test"])
        self.assertIsNone(adapters.tool_at("mvn verify -DskipTests", "mvn test"))
        self.assertIsNone(adapters.tool_at("npm run build", "mvn test"))


class TurboDeclarationBuildTest(unittest.TestCase):
    """A tsup build with `dts: true` that
    turbo runs as `^build` of the filtered app type-checks the package it runs in."""

    def repo(self, tsup="export default {entry: ['src/index.ts'], dts: true}\n", **more):
        return {"package.json": json.dumps({"name": "ws", "workspaces": ["apps/*", "packages/*"],
                                            "scripts": {"build": "turbo build"}}),
                "turbo.json": json.dumps({"tasks": {"build": {"dependsOn": ["^build"]}}}),
                "apps/web/package.json": json.dumps({"name": "web", "scripts": {"build": "vite build"},
                                                     "dependencies": {"@x/ui": "workspace:*"}}),
                "apps/web/src/a.ts": "export const a = 1\n",
                "packages/ui/package.json": json.dumps({"name": "@x/ui", "scripts": {"build": "tsup"}}),
                "packages/ui/tsup.config.ts": tsup, "packages/ui/src/index.ts": "export const b = 1\n",
                "packages/ui/tsconfig.json": json.dumps({"compilerOptions": {"strict": True}}),
                "packages/other/package.json": json.dumps({"name": "@x/other", "scripts": {"build": "tsup"}}),
                "packages/other/tsup.config.ts": tsup, "packages/other/src/index.ts": "export const c = 1\n",
                "packages/other/tsconfig.json": json.dumps({"compilerOptions": {"strict": True}}),
                ".github/workflows/ci.yml": job("pnpm install", "docker run -d --name db postgres:16",
                                                "pnpm turbo build --filter=web"), **more}

    def both(self, **kw):
        comps = [{"name": n, "stack": "typescript", "paths": [f"packages/{n}/**"]} for n in ("ui", "other")]
        got = run(self.repo(**kw), comps)
        return checks_of(got, "ui")["l2.typechecker_in_ci"], checks_of(got, "other")["l2.typechecker_in_ci"]

    def test_the_dependency_is_type_checked_and_the_package_outside_the_filter_is_not(self):
        ui, other = self.both()
        self.assertEqual(ui["result"], "pass", ui["detail"])
        self.assertEqual(other["result"], "fail", other["detail"])

    def test_a_build_without_declarations_checks_nothing(self):
        ui, _ = self.both(tsup="export default {entry: ['src/index.ts']}\n")
        self.assertEqual(ui["result"], "fail", ui["detail"])


if __name__ == "__main__":
    unittest.main()
