"""Closed-world CI reading (design 2026-11-23, section 1): command position, and an "in CI" check that fails only
when every command that could reach the component was understood."""
import json
import unittest

from slopdr import adapters, audit
from tests.helpers import make_repo

PY = {"pyproject.toml": "[tool.ruff]\n[tool.mypy]\nstrict = true\n", "a.py": "x = 1\n"}


def job(*commands, extra=""):
    return "on: [push, pull_request]\njobs:\n  j:\n    runs-on: x\n" + extra + "    steps:\n" + "".join(
        f"      - run: {c}\n" for c in commands)


def checks(files, name="root", comps=None):
    files = dict(files)
    if comps:
        files[".slop-dr/config.json"] = json.dumps({"version": 1, "components": comps})
    result = audit.run_audit(make_repo({**PY, **files}), write=False)
    comp = next(c for c in result["components"] if c["name"] == name)
    return {c["id"]: c for c in comp["checks"]}


class SplitTest(unittest.TestCase):
    def test_separators_outside_quotes_and_substitutions(self):
        split = adapters.split_commands
        self.assertEqual(split("a && b || c; d | e\nf"), ["a", "b", "c", "d", "e", "f"])
        self.assertEqual(split("a | b", pipes=False), ["a | b"])
        self.assertEqual(split('sdkmanager "ndk;26" && x'), ['sdkmanager "ndk;26"', "x"])
        self.assertEqual(split("echo $(git diff | wc -l) && mypy ."), ["echo $(git diff | wc -l)", "mypy ."])
        self.assertEqual(split("echo don't\nmypy ."), ["echo don't", "mypy ."])  # an open quote ends with its line
        self.assertEqual(split('echo "a\n- b: c; d"\nmypy .'), ['echo "a\n- b: c; d"', "mypy ."])

    def test_a_here_document_is_data(self):
        self.assertEqual(adapters.split_commands("python - <<'PY'\nimport x; y\nPY\nruff check ."),
                         ["python - <<'PY'", "ruff check ."])

    def test_a_shell_string_is_its_commands(self):
        self.assertEqual(adapters.segments('bash -c "mypy web"'), ["mypy web"])


class CommandPositionTest(unittest.TestCase):
    def test_after_launchers_and_assignments(self):
        for cmd, token in (("uv run --frozen mypy src", "mypy"), ("python3 -m pytest -x", "pytest"),
                           ("FOO=1 npx --yes eslint .", "eslint"), ("cargo test --all", "cargo test"),
                           ("pnpm eslint .", "eslint"), ("$(PYTHON) -m mypy x", "mypy"),
                           ("cd web && npm run lint", "npm run lint"), ("sudo -E env X=1 time ruff check", "ruff"),
                           (".venv/bin/mypy src", "mypy"), ("uvx --from ruff ruff check", "ruff"),
                           ("python3 .slop-dr/bin/check.py check", ".slop-dr/bin/check.py")):
            self.assertTrue(adapters.runs_token(cmd, token), cmd)

    def test_a_tool_in_another_commands_arguments_never_counts(self):
        for cmd, token in (("echo mypy", "mypy"), ("git commit -m 'run ruff'", "ruff"), ("mypy --version", "mypy"),
                           ("pip install mypy", "mypy"), ("npm run lint:fix", "npm run lint")):
            self.assertFalse(adapters.runs_token(cmd, token), cmd)

    def test_an_echoed_tool_is_no_pass(self):
        got = checks({".github/workflows/ci.yml": job("echo ruff check . && echo mypy .")})
        self.assertEqual(got["l2.linter_in_ci"]["result"], "fail")
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "fail")

    def test_an_echoed_test_runner_is_no_gate(self):
        got = checks({".github/workflows/ci.yml": job("echo pytest")})
        self.assertEqual(got["l3.verify_in_ci"]["result"], "fail")


class OpaqueTest(unittest.TestCase):
    def test_an_opaque_command_makes_a_missing_tool_unknown_naming_it(self):
        got = checks({"scripts/lint.py": "import subprocess\nsubprocess.run(cmd)\n", ".github/workflows/ci.yml": job("ruff check .", "python scripts/lint.py")})
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass")
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "unknown")
        self.assertIn("`python scripts/lint.py`", got["l2.typechecker_in_ci"]["detail"])
        self.assertEqual(got["l3.verify_in_ci"]["result"], "unknown")

    def test_at_most_three_are_named(self):
        got = checks({".github/workflows/ci.yml": job("./a", "./b", "./c", "./d", "./e")})
        detail = got["l2.linter_in_ci"]["detail"]
        self.assertIn("`./c`", detail)
        self.assertNotIn("`./d`", detail)
        self.assertIn("and 2 other steps that name no check", detail)

    def test_inert_commands_keep_the_fail(self):
        got = checks({".github/workflows/ci.yml": job(
            "echo hi", "pip install -e .", "uv sync", "python --version", "git status", "mkdir -p out && cd out",
            "python -m venv .venv", ".venv/bin/pip install x", "if [ -f x ]; then echo y; fi")})
        for cid in ("l2.linter_in_ci", "l2.typechecker_in_ci", "l3.verify_in_ci"):
            self.assertEqual(got[cid]["result"], "fail", (cid, got[cid]["detail"]))

    def test_more_commands_that_cannot_run_a_check_keep_the_fail(self):
        # From the opaque commands most often named across 45 public repositories: none can run a linter, a type
        # checker, or a test suite.
        got = checks({".github/workflows/ci.yml": job(
            "shopt -s nullglob", "awk '{print $1}' x.txt", "sed -i s/a/b/ x.txt", "section() { echo \"$1\"; }",
            "source \"$VENV/bin/activate\"", ". ./venv/bin/activate", "cursor-agent -p 'review this'",
            "claude -p 'review this'", "find . -name '*.py'", "diff a b", "unset X", "local y=1",
            "return 0", "wait", "trap 'echo bye' EXIT", "docker build -t x .",
            "pnpm dedupe --check", "npm pack", "openssl version", "ssh-keygen -t ed25519", "tree", "du -sh .")})
        for cid in ("l2.linter_in_ci", "l2.typechecker_in_ci", "l3.verify_in_ci"):
            self.assertEqual(got[cid]["result"], "fail", (cid, got[cid]["detail"]))

    def test_commands_that_can_run_another_program_stay_opaque(self):
        for cmd in ("xargs -n1 sh run.sh", "find . -name '*.py' -exec sh run.sh {} +", "docker compose run tests"):
            got = checks({".github/workflows/ci.yml": job(cmd)})
            self.assertEqual(got["l2.linter_in_ci"]["result"], "unknown", cmd)

    def test_actions_that_run_no_check_of_ours_keep_the_fail(self):
        steps = "".join(f"      - uses: {a}\n" for a in (
            "codecov/codecov-action@v5", "anthropics/claude-code-action@v1", "autofix-ci/action@v1",
            "docker/build-push-action@v6", "peter-evans/create-pull-request@v7", "github/codeql-action/init@v3",
            "softprops/action-gh-release@v2", "peaceiris/actions-gh-pages@v4", "aws-actions/configure-aws-credentials@v4",
            "google-github-actions/auth@v2", "slackapi/slack-github-action@v2", "CodSpeedHQ/action@v3"))
        got = checks({".github/workflows/ci.yml": "on: push\njobs:\n  j:\n    runs-on: x\n    steps:\n" + steps})
        self.assertEqual(got["l2.linter_in_ci"]["result"], "fail", got["l2.linter_in_ci"]["detail"])

    def test_known_tools_and_github_actions_are_understood(self):
        uses = "on: push\njobs:\n  j:\n    runs-on: x\n    steps:\n      - uses: actions/checkout@v4\n"
        got = checks({".github/workflows/ci.yml": uses + "      - run: pytest\n", "test_a.py": "x = 1\n"})
        self.assertEqual(got["l2.linter_in_ci"]["result"], "fail")
        self.assertEqual(got["l3.verify_in_ci"]["result"], "pass")

    def test_a_third_party_action_is_opaque(self):
        # with a checkout: in a job with none the action reads no file of the repo
        uses = ("on: push\njobs:\n  j:\n    runs-on: x\n    steps:\n      - uses: actions/checkout@v4\n"
                "      - uses: someone/lint-action@v1\n")
        got = checks({".github/workflows/ci.yml": uses})
        self.assertEqual(got["l2.linter_in_ci"]["result"], "unknown")
        self.assertIn("someone/lint-action@v1", got["l2.linter_in_ci"]["detail"])

    def test_a_working_directory_elsewhere_rules_the_component_out(self):
        comps = [{"name": "app", "stack": "python", "paths": ["app/**"]},
                 {"name": "docs", "stack": "python", "paths": ["docs/**"]}]
        files = {"app/a.py": "x\n", "docs/d.py": "x\n", ".github/workflows/ci.yml": job(
            "ruff check .", "./gen", extra="    defaults:\n      run:\n        working-directory: docs\n")}
        self.assertEqual(checks(files, "app", comps)["l2.typechecker_in_ci"]["result"], "fail")
        self.assertEqual(checks(files, "docs", comps)["l2.typechecker_in_ci"]["result"], "unknown")

    def test_a_declared_tool_settles_it(self):
        comps = [{"name": "root", "stack": "python", "paths": ["**"], "tools": {"typechecker": "mypy"}}]
        got = checks({".github/workflows/ci.yml": job("./opaque")}, comps=comps)
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "fail")


class FollowedTest(unittest.TestCase):
    def test_a_make_recipe_is_read(self):
        files = {"Makefile": "lint: fmt\n\t@ruff check .\nfmt:\n\t./tools/fmt\n",
                 ".github/workflows/ci.yml": job("make lint")}
        got = checks(files)
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "unknown")  # ./tools/fmt, a prerequisite's recipe
        self.assertIn("`./tools/fmt`", got["l2.typechecker_in_ci"]["detail"])
        got = checks({"Makefile": "lint:\n\truff check .\n", ".github/workflows/ci.yml": job("make lint")})
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "fail")

    def test_a_make_variable_launcher_is_read(self):
        # `$(UV_RUN_LINT) ruff check` runs ruff
        files = {"Makefile": "UV_RUN = uv run --group lint\nlint:\n\t$(UV_RUN) ruff check .\n",
                 ".github/workflows/ci.yml": job("make lint")}
        self.assertEqual(checks(files)["l2.linter_in_ci"]["result"], "pass")

    def test_assignments_and_setup_actions_are_inert(self):
        uses = ("on: push\njobs:\n  j:\n    runs-on: x\n    steps:\n      - uses: astral-sh/setup-uv@v6\n"
                "      - uses: pnpm/action-setup@v4\n"
                '      - run: v=$(cat "a b") && source .venv/bin/activate\n')
        got = checks({".github/workflows/ci.yml": uses})
        self.assertEqual(got["l2.linter_in_ci"]["result"], "fail", got["l2.linter_in_ci"]["detail"])

    def test_a_package_script_is_read(self):
        pkg = json.dumps({"scripts": {"build": "webpack", "fmt": "prettier --check ."}})
        got = checks({"package.json": pkg, ".github/workflows/ci.yml": job("npm run build")})
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "unknown")
        self.assertIn("`webpack`", got["l2.typechecker_in_ci"]["detail"])
        got = checks({"package.json": pkg, ".github/workflows/ci.yml": job("npm run missing")})
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "fail")  # npm errors out: nothing runs

    def test_a_local_composite_action_is_followed(self):
        action = "runs:\n  using: composite\n  steps:\n    - run: mypy .\n      shell: bash\n"
        uses = "on: push\njobs:\n  j:\n    runs-on: x\n    steps:\n      - uses: ./.github/actions/check\n"
        got = checks({".github/actions/check/action.yml": action, ".github/workflows/ci.yml": uses})
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass")
        self.assertEqual(got["l2.linter_in_ci"]["result"], "fail")


if __name__ == "__main__":
    unittest.main()
