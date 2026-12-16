"""CI reading."""
import json
import unittest

from slopdr import adapters
from slopdr.check import list_files
from tests.helpers import make_repo
from tests.test_closed_world import PY, checks, job

TS = [{"name": "root", "stack": "typescript", "paths": ["**"]}]


class TestRunnersTest(unittest.TestCase):
    def test_tap_through_npm_and_npms_own_node_dot(self):
        # `node . test` is npm running its own `test` script, which is `tap`
        files = {"package.json": json.dumps({"name": "npm", "scripts": {"test": "tap"}}), "lib/a.js": "x\n",
                 "test/a.js": "x\n"}
        for cmd in ("node . test --ignore-scripts", "npm test", "npx tap"):
            got = checks({**files, ".github/workflows/ci.yml": job(cmd)}, comps=TS)["l3.verify_in_ci"]
            self.assertEqual(got["result"], "pass", (cmd, got["detail"]))
        # another package's `node .` runs its main file, not npm
        other = {**files, "package.json": json.dumps({"name": "x", "scripts": {"test": "tap"}})}
        got = checks({**other, ".github/workflows/ci.yml": job("node . test")}, comps=TS)["l3.verify_in_ci"]
        self.assertNotEqual(got["result"], "pass", got["detail"])

    def test_django_test_runner(self):
        # a Django test runner
        files = {"app/manage.py": "x\n", "app/a/tests.py": "x\n"}
        for cmd in ("python app/manage.py test app/", "cd app && python manage.py test", "cd app && ./manage.py test",
                    "cd app && uv run coverage run manage.py test x", "django-admin test", "python -m django test"):
            got = checks({**files, ".github/workflows/ci.yml": job(cmd)})["l3.verify_in_ci"]
            self.assertEqual(got["result"], "pass", (cmd, got["detail"]))
        got = checks({**files, ".github/workflows/ci.yml": job("python app/manage.py check")})["l3.verify_in_ci"]
        self.assertNotEqual(got["result"], "pass", got["detail"])

    def test_poe_tasks_are_followed(self):
        # `poe ci` -> a sequence -> `cover` (a ref to `test` with arguments) -> pytest
        poe = ('[tool.ruff]\n[tool.mypy]\nstrict = true\n[tool.poe.tasks]\ntest.cmd = "pytest -n auto"\n'
               'cover.ref = "test --cov=x"\nlint.sequence = [{ cmd = "ruff check" }, { cmd = "mypy" }]\n'
               'ci.sequence = ["lint", { cmd = "echo hi" }, "cover"]\nsh.shell = "pytest && true"\n'
               'py.script = "x:main"\n')
        files = {"pyproject.toml": poe, "tests/test_a.py": "x\n"}
        for cmd in ("uv run --no-sync poe ci", "poe sh"):
            got = checks({**files, ".github/workflows/ci.yml": job(cmd)})
            self.assertEqual(got["l3.verify_in_ci"]["result"], "pass", (cmd, got["l3.verify_in_ci"]["detail"]))
        got = checks({**files, ".github/workflows/ci.yml": job("poe ci")})
        for cid in ("l2.linter_in_ci", "l2.typechecker_in_ci"):
            self.assertEqual(got[cid]["result"], "pass", (cid, got[cid]["detail"]))
        # a script task is not read: unknown, never pass
        got = checks({**files, ".github/workflows/ci.yml": job("poe py")})["l3.verify_in_ci"]
        self.assertEqual(got["result"], "unknown", got["detail"])


NO_LINTER = {"pyproject.toml": "[tool.mypy]\nstrict = true\n", "a.py": "x = 1\n"}
FLAKE8_HOOK = "repos:\n-   repo: https://github.com/PyCQA/flake8\n    rev: 7.5.0\n    hooks:\n    -   id: flake8\n"


class LintersTest(unittest.TestCase):
    def test_ruff_action_runs_ruff(self):
        # the ruff action
        for step in ("      - uses: astral-sh/ruff-action@v3\n",
                     "      - uses: astral-sh/ruff-action@v3\n        with:\n          src: \"./a.py\"\n"):
            wf = "on: [push, pull_request]\njobs:\n  j:\n    runs-on: x\n    steps:\n" + step
            got = checks({".github/workflows/ci.yml": wf})["l2.linter_in_ci"]
            self.assertEqual(got["result"], "pass", (step, got["detail"]))
        # a format check lints nothing
        wf = ("on: [push, pull_request]\njobs:\n  j:\n    runs-on: x\n    steps:\n"
              "      - uses: astral-sh/ruff-action@v3\n        with:\n          args: \"format --check\"\n")
        got = checks({".github/workflows/ci.yml": wf})["l2.linter_in_ci"]
        self.assertEqual(got["result"], "fail", got["detail"])
        self.assertEqual(adapters.parse_workflow(wf.replace("args: \"format --check\"", "src: ./b"))["runs"][-1],
                         ("ruff check ./b", None))

    def test_pre_commit_behind_a_wrapper(self):
        # `sfw uv run pre-commit run --all`
        hook = "repos:\n-   repo: https://github.com/astral-sh/ruff-pre-commit\n    rev: v1\n    hooks:\n    -   id: ruff\n"
        for cmd in ("uv run pre-commit run --all", "sfw uv run pre-commit run --all --show-diff-on-failure"):
            got = checks({".pre-commit-config.yaml": hook, ".github/workflows/ci.yml": job(cmd)})["l2.linter_in_ci"]
            self.assertEqual(got["result"], "pass", (cmd, got["detail"]))

    def test_a_hook_entry_running_a_task_is_followed(self):
        # a local hook's entry is `uv run --no-sync poe lint`, a poe task that runs ruff and mypy
        poe = PY["pyproject.toml"] + '[tool.poe.tasks]\nlint.sequence = [{ cmd = "ruff check" }, { cmd = "mypy" }]\n'
        hook = ("repos:\n-   repo: local\n    hooks:\n    -   id: linter\n        entry: uv run --no-sync poe lint\n"
                "        language: system\n        pass_filenames: false\n")
        got = checks({"pyproject.toml": poe, ".pre-commit-config.yaml": hook,
                      ".github/workflows/ci.yml": job("pre-commit run --all-files")})
        for cid in ("l2.linter_in_ci", "l2.typechecker_in_ci"):
            self.assertEqual(got[cid]["result"], "pass", (cid, got[cid]["detail"]))
        got = checks({"pyproject.toml": poe.replace('{ cmd = "mypy" }', '{ cmd = "echo" }'),
                      ".pre-commit-config.yaml": hook, ".github/workflows/ci.yml": job("pre-commit run --all-files")})
        self.assertNotEqual(got["l2.typechecker_in_ci"]["result"], "pass", got["l2.typechecker_in_ci"]["detail"])

    def test_a_pre_commit_hook_run_in_ci_configures_its_linter(self):
        # pre-commit: flake8 pinned as a hook with its default config, run by pre-commit.ci
        files = {**NO_LINTER, ".pre-commit-config.yaml": FLAKE8_HOOK}
        for ci in ({".github/workflows/ci.yml": job("pre-commit run --all-files")},
                   {"README.md": "[![ci](https://results.pre-commit.ci/badge/x.svg)](https://results.pre-commit.ci/x)\n"}):
            got = checks({**files, **ci})
            for cid in ("l2.linter_configured", "l2.linter_in_ci"):
                self.assertEqual(got[cid]["result"], "pass", (cid, got[cid]["detail"]))
        # no CI runs pre-commit: still no linter configured
        got = checks({**files, ".github/workflows/ci.yml": job("pytest")})
        self.assertEqual(got["l2.linter_configured"]["result"], "fail", got["l2.linter_configured"]["detail"])
        # a `repo: local` hook runs whatever the environment has (fastapi template: another package's ruff config)
        local = ("repos:\n-   repo: local\n    hooks:\n    -   id: ruff\n        entry: uv run ruff check\n"
                 "        language: system\n        types: [python]\n")
        got = checks({**NO_LINTER, ".pre-commit-config.yaml": local,
                      ".github/workflows/ci.yml": job("pre-commit run --all-files")})
        self.assertEqual(got["l2.linter_configured"]["result"], "fail", got["l2.linter_configured"]["detail"])
        # a hook that runs no linter configures none
        other = "repos:\n-   repo: https://github.com/x/y\n    rev: v1\n    hooks:\n    -   id: trailing-whitespace\n"
        got = checks({**NO_LINTER, ".pre-commit-config.yaml": other,
                      ".github/workflows/ci.yml": job("pre-commit run --all-files")})
        self.assertEqual(got["l2.linter_configured"]["result"], "fail", got["l2.linter_configured"]["detail"])


class TypeCheckersTest(unittest.TestCase):
    def test_astro_check_and_nuxt_typecheck_run_tsc(self):
        # `pnpm typecheck` is `astro check`; `nuxt typecheck docs` checks the docs app only
        base = {"tsconfig.json": '{"compilerOptions": {"strict": true}}', "src/a.ts": "x\n", "docs/b.ts": "x\n",
                "src/a.test.ts": "x\n"}
        comps = [{"name": "src", "stack": "typescript", "paths": ["src/**"]},
                 {"name": "docs", "stack": "typescript", "paths": ["docs/**"]}]
        for script, hit in (("astro check --minimumSeverity warning --noSync", {"src", "docs"}),
                            ("nuxt typecheck docs", {"docs"}), ("nuxi typecheck --cwd src", {"src"})):
            files = {**base, "package.json": json.dumps({"scripts": {"typecheck": script}}),
                     ".github/workflows/ci.yml": job("pnpm typecheck")}
            for name in ("src", "docs"):
                got = checks(files, name=name, comps=comps)["l2.typechecker_in_ci"]
                self.assertEqual(got["result"], "pass" if name in hit else "fail", (script, name, got["detail"]))


class DeclaredScriptTest(unittest.TestCase):
    def test_a_tools_entry_naming_a_script_counts_only_where_it_reaches(self):
        # `"tools": {"typechecker": "pnpm run typecheck"}` credited any type checker in the script's chain
        # (already closed by the read-through scoping; kept as a case)
        base = {"tsconfig.json": '{"compilerOptions": {"strict": true}, "include": ["src"]}', "src/a.ts": "x\n",
                "docs/b.ts": "x\n", "docs/tsconfig.json": '{"compilerOptions": {"strict": true}}',
                ".github/workflows/ci.yml": job("pnpm run typecheck")}
        comps = [{"name": n, "stack": "typescript", "paths": [f"{n}/**"],
                  "tools": {"typechecker": "pnpm run typecheck"}} for n in ("src", "docs")]
        for script, want in (("nuxt typecheck src", {"src": "pass", "docs": "fail"}),
                             ("vue-tsc --noEmit", {"src": "pass", "docs": "fail"}),
                             ("vue-tsc --noEmit && nuxt typecheck docs", {"src": "pass", "docs": "pass"})):
            files = {**base, "package.json": json.dumps({"scripts": {"typecheck": script}})}
            for name in ("src", "docs"):
                got = checks(files, name=name, comps=comps)["l2.typechecker_in_ci"]
                self.assertEqual(got["result"], want[name], (script, name, got["detail"]))


class QuotedArgumentTest(unittest.TestCase):
    def test_an_expression_in_a_quoted_last_argument_keeps_the_script_followed(self):
        # fastapi template: tests-start.sh -> test.sh -> pytest
        files = {"scripts/tests-start.sh": "set -e\nbash scripts/test.sh \"$@\"\n",
                 "scripts/test.sh": "set -e\npytest\n", "tests/test_a.py": "x\n",
                 ".github/workflows/ci.yml": job('uv run bash scripts/tests-start.sh "Coverage for ${{ github.sha }}"')}
        got = checks(files)["l3.verify_in_ci"]
        self.assertEqual(got["result"], "pass", got["detail"])
        wf = adapters.parse_workflow(job("\"pytest -k 'a b'\""))
        self.assertEqual(wf["runs"], [("pytest -k 'a b'", None)])


class OutsideWorkdirTest(unittest.TestCase):
    def test_a_step_run_outside_the_checkout_reaches_nothing(self):
        # `working-directory: /tmp/base-worktree` made the linter unknown
        for wd in ("/tmp/base-worktree", "~/x", "${{ runner.temp }}/x"):
            wf = ("on: [push, pull_request]\njobs:\n  j:\n    runs-on: x\n    steps:\n      - run: ruff check .\n"
                  f"      - working-directory: {wd}\n        run: ./scripts/frob.sh\n")
            got = checks({".github/workflows/ci.yml": wf})
            self.assertEqual(got["l3.verify_in_ci"]["result"], "fail", (wd, got["l3.verify_in_ci"]["detail"]))
            self.assertEqual(adapters.parse_workflow(wf)["runs"], [("ruff check .", None)])


class ForeignCheckoutTest(unittest.TestCase):
    STEPS = ("    - uses: actions/checkout@v4\n      with:\n        repository: aio-libs/aiohttp\n{}"
             "    - uses: actions/checkout@v4\n      with:\n        path: vendor/yarl\n"
             "    - run: python -m pytest --numprocesses=auto\n")

    def wf(self, extra=""):
        return "on: [push, pull_request]\njobs:\n  j:\n    runs-on: x\n    steps:\n" + self.STEPS.format(extra)

    def test_a_job_on_another_repositorys_checkout_credits_nothing(self):
        # aiohttp.yml runs aiohttp's tests against yarl
        got = checks({"tests/test_a.py": "x\n", ".github/workflows/aiohttp.yml": self.wf()})["l3.verify_in_ci"]
        self.assertEqual(got["result"], "fail", got["detail"])
        # checked out into a folder of its own, or this repository again: the job runs here
        for extra in ("        path: other\n",):
            got = checks({"tests/test_a.py": "x\n", ".github/workflows/x.yml": self.wf(extra)})["l3.verify_in_ci"]
            self.assertEqual(got["result"], "pass", got["detail"])
        wf = self.wf().replace("aio-libs/aiohttp", "${{ github.repository }}")
        got = checks({"tests/test_a.py": "x\n", ".github/workflows/x.yml": wf})["l3.verify_in_ci"]
        self.assertEqual(got["result"], "pass", got["detail"])

    def test_python_flag_cluster_before_m(self):
        # the repo's own test job: `python -Im pytest`
        got = checks({"tests/test_a.py": "x\n", ".github/workflows/ci.yml": job("python -Im pytest -v --cov-report xml")})
        self.assertEqual(got["l3.verify_in_ci"]["result"], "pass", got["l3.verify_in_ci"]["detail"])
        self.assertEqual(adapters.tool_at("python -I -m pytest", "pytest"), ["pytest"])


class RunnerLanguageTest(unittest.TestCase):
    def test_go_test_needs_go_tests_in_the_component(self):
        # `go test ./...` once passed a Python component through one stray .go file
        ci = {".github/workflows/ci.yml": job("go test ./...")}
        got = checks({**ci, "lib/config.go": "package lib\n"})["l3.verify_in_ci"]
        self.assertEqual(got["result"], "fail", got["detail"])
        got = checks({**ci, "lib/config.go": "package lib\n", "lib/config_test.go": "package lib\n"})["l3.verify_in_ci"]
        self.assertEqual(got["result"], "pass", got["detail"])


class CiEvidenceTest(unittest.TestCase):
    """adapters.ci_evidence, for the adapters' drift and migrate checks."""
    SERVICE = ("on: [push, pull_request]\njobs:\n  db:\n    runs-on: x\n    services:\n      postgres:\n"
               "        image: postgres\n    steps:\n      - run: python app/manage.py migrate --no-input\n"
               "  plain:\n    runs-on: x\n    steps:\n      - run: make check\n")

    def evidence(self, files, patterns, comp=None, **kw):
        repo = make_repo(files)
        comp = comp or {"name": "app", "stack": "python", "paths": ["app/**"]}
        return adapters.ci_evidence(repo, list_files(repo), comp, patterns, **kw)

    def test_finds_a_command_followed_through_make_with_its_workflow(self):
        files = {"app/manage.py": "x\n", "Makefile": "check:\n\tpython app/manage.py makemigrations --check\n",
                 ".github/workflows/ci.yml": self.SERVICE}
        self.assertEqual(self.evidence(files, [r"makemigrations\b.*--check"]),
                         "ci.yml: python app/manage.py makemigrations --check")
        self.assertIsNone(self.evidence(files, [r"alembic\s+check"]))

    def test_service_db_counts_only_jobs_with_services(self):
        files = {"app/manage.py": "x\n", "Makefile": "check:\n\tpython app/manage.py migrate\n",
                 ".github/workflows/ci.yml": self.SERVICE}
        self.assertEqual(self.evidence(files, [r"manage\.py migrate"], service_db=True),
                         "ci.yml: python app/manage.py migrate --no-input")
        only_make = self.SERVICE.replace("python app/manage.py migrate --no-input", "echo hi")
        self.assertIsNone(self.evidence({**files, ".github/workflows/ci.yml": only_make}, [r"manage\.py migrate"],
                                        service_db=True))
        self.assertEqual(self.evidence({**files, ".github/workflows/ci.yml": only_make}, [r"manage\.py migrate"]),
                         "ci.yml: python app/manage.py migrate")

    def test_conditional_jobs_are_marked_and_path_filters_respected(self):
        wf = ("on:\n  pull_request:\n    paths: ['{}/**']\njobs:\n  j:\n    if: github.actor != 'bot'\n    runs-on: x\n"
              "    steps:\n      - run: git diff --exit-code -- app/openapi.json\n")
        files = {"app/a.py": "x\n", "other/b.py": "x\n"}
        self.assertEqual(self.evidence({**files, ".github/workflows/ci.yml": wf.format("app")}, [r"git diff --exit-code"]),
                         "ci.yml: git diff --exit-code -- app/openapi.json (in a conditional job)")
        self.assertIsNone(self.evidence({**files, ".github/workflows/ci.yml": wf.format("other")},
                                        [r"git diff --exit-code"]))


    def test_same_job_needs_every_pattern_in_order_in_one_job(self):
        # `make gen-build` then `git diff --exit-code -- schema.yml` in job test-gen
        two = ("on: [pull_request]\njobs:\n  gen:\n    runs-on: x\n    steps:\n      - run: make gen\n"
               "  diff:\n    runs-on: x\n    steps:\n      - run: git diff --exit-code -- app/schema.yml\n")
        one = two.replace("\n  diff:\n    runs-on: x\n    steps:\n", "\n")
        files = {"app/a.py": "x\n", "app/schema.yml": "x\n", "Makefile": "gen:\n\tpython -m app.gen_schema\n"}
        pats = [r"gen_schema", r"git diff\b.*--exit-code"]
        self.assertIsNone(self.evidence({**files, ".github/workflows/ci.yml": two}, pats, same_job=True))
        self.assertEqual(self.evidence({**files, ".github/workflows/ci.yml": one}, pats, same_job=True),
                         "ci.yml: python -m app.gen_schema then git diff --exit-code -- app/schema.yml")
        # in order: a diff before the regenerate step proves nothing
        rev = one.replace("make gen", "git diff --exit-code -- app/schema.yml && make gen", 1).replace(
            "      - run: git diff --exit-code -- app/schema.yml\n", "", 1)
        self.assertIsNone(self.evidence({**files, ".github/workflows/ci.yml": rev}, pats, same_job=True))

    def test_a_diff_credits_only_when_a_difference_fails_the_job(self):
        # a diff inside an `if` or before `||` gates only when the failing branch exits non-zero
        files = {"app/a.py": "x\n", "app/schema.yml": "x\n"}
        gate = adapters.diff_gate(["app/schema.yml"])

        def ev(run, extra_files=None):
            wf = "on: [pull_request]\njobs:\n  j:\n    runs-on: x\n    steps:\n      - run: |\n" + "".join(
                f"          {line}\n" for line in run.split("\n"))
            return self.evidence({**files, **(extra_files or {}), ".github/workflows/ci.yml": wf},
                                 [r"^gen$", gate], same_job=True)
        credited = ("gen\ngit diff --exit-code -- app/schema.yml",
                    "gen\ngit diff --quiet -- app/schema.yml",
                    "gen\nif ! git diff --quiet -- app/schema.yml; then\n  echo changed\n  exit 1\nfi",
                    "gen\nif ! git diff --quiet -- app/schema.yml; then echo changed; false; fi",
                    "gen\nif git diff --quiet -- app/schema.yml; then\n  echo ok\nelse\n  exit 2\nfi",
                    "gen\ngit diff --quiet -- app/schema.yml || exit 1",
                    "gen\ngit diff --quiet -- app/schema.yml || { echo changed; exit 1; }")
        for run in credited:
            with self.subTest(run):
                self.assertIsNotNone(ev(run))
        for run in ("gen\nif ! git diff --quiet -- app/schema.yml; then\n  echo changed\nfi",
                    "gen\nif git diff --quiet -- app/schema.yml; then\n  echo ok\nelse\n  echo changed\nfi",
                    "gen\nif git diff --quiet -- app/schema.yml; then\n  exit 1\nfi",
                    "gen\ngit diff --quiet -- app/schema.yml || true",
                    "gen\ngit diff --quiet -- app/schema.yml || echo changed",
                    "gen\n! git diff --quiet -- app/schema.yml"):
            with self.subTest(run):
                self.assertIsNone(ev(run))
        # the same read in a script the job runs
        script = {"check.sh": "#!/bin/sh\ngit diff --quiet -- app/schema.yml || true\n"}
        self.assertIsNone(ev("gen\nbash check.sh", script))
        script = {"check.sh": "#!/bin/sh\ngit diff --exit-code -- app/schema.yml\n"}
        self.assertIsNotNone(ev("gen\nbash check.sh", script))

    def test_service_db_counts_a_job_that_starts_containers(self):
        # `npm run dx:up` (docker compose up), then `npm run prisma:migrate-dev`, whose script runs
        # `npm run with:env -- npm run prisma:migrate-dev -w @app/prisma`
        root = {"name": "r", "workspaces": ["packages/*"], "scripts": {
            "dx:up": "docker compose -f docker/compose.yml up -d", "with:env": "dotenv -e .env --",
            "prisma:migrate-dev": "npm run with:env -- npm run prisma:migrate-dev -w @documenso/prisma"}}
        pkg = {"name": "@documenso/prisma", "scripts": {"prisma:migrate-dev": "prisma migrate dev --skip-seed"}}
        wf = ("on: [pull_request]\njobs:\n  e2e:\n    runs-on: x\n    steps:\n      - run: npm run dx:up\n"
              "      - run: npm run prisma:migrate-dev\n")
        files = {"package.json": json.dumps(root), "packages/prisma/package.json": json.dumps(pkg),
                 "packages/prisma/schema.prisma": "x\n", ".github/workflows/e2e.yml": wf}
        comp = {"name": "prisma", "stack": "typescript", "paths": ["packages/prisma/**"]}
        self.assertEqual(self.evidence(files, [r"\bprisma\s+migrate\s+(?:deploy|dev|reset)\b"], comp, service_db=True),
                         "e2e.yml: prisma migrate dev --skip-seed")
        no_up = {**files, ".github/workflows/e2e.yml": wf.replace("npm run dx:up", "echo hi")}
        self.assertIsNone(self.evidence(no_up, [r"\bprisma\s+migrate\s+(?:deploy|dev|reset)\b"], comp, service_db=True))


class FormattersTest(unittest.TestCase):
    def test_a_formatter_in_check_mode_credits_nothing_and_is_not_opaque(self):
        # `black --check src` hid that mypy never runs in CI
        for cmd in ("black --check src", "uv run black --check .", "ruff format --check .", "prettier --check .",
                    "isort --check-only ."):
            got = checks({".github/workflows/ci.yml": job(cmd)})
            for cid in ("l2.linter_in_ci", "l2.typechecker_in_ci", "l3.verify_in_ci"):
                self.assertEqual(got[cid]["result"], "fail", (cmd, cid, got[cid]["detail"]))
        # `ruff check` still lints
        got = checks({".github/workflows/ci.yml": job("ruff format --check . && ruff check .")})
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass", got["l2.linter_in_ci"]["detail"])


if __name__ == "__main__":
    unittest.main()
