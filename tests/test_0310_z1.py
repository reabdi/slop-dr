"""CI reading. Commands that cannot check make nothing unknown, shell
case arms, `node --run`, pnpm's quiet flag, a continue-on-error step a summary step re-raises, turbo and
a component outside the workspace, Docker builds followed into their Dockerfile, an unreadable
command scoped to the package it names, and inline Python."""
import unittest
from typing import ClassVar

from slopdr import adapters
from slopdr.check import list_files
from tests.helpers import make_repo
from tests.test_closed_world import checks
from tests.test_runners_tools import checks_of, run


def typing(workflow: str) -> str:
    """l2.typechecker_in_ci of a Python repo with mypy configured, under this workflow."""
    return checks({".github/workflows/ci.yml": workflow})["l2.typechecker_in_ci"]["result"]


def wf(steps: str, on: str = "pull_request", checkout: bool = True) -> str:
    head = "      - uses: actions/checkout@v4\n" if checkout else ""
    return f"on: {on}\njobs:\n  j:\n    runs-on: ubuntu-latest\n    steps:\n{head}{steps}"


def runs(*commands: str) -> str:
    return "".join(f"      - run: {c}\n" for c in commands)


class PlumbingTest(unittest.TestCase):
    """Installs, file ops, container plumbing and a CLA bot cannot lint: the check is a plain fail."""

    def test_plumbing_commands_are_no_unknown(self):
        steps = runs("sudo apt update", "rimraf dist", "docker swarm init", "docker network create x",
                     "docker compose -f ci.yml up -d", "corepack enable pnpm", "go install example.com/tool@latest",
                     "sudo systemctl restart docker", "addlicense -check -f COPYRIGHT.txt .")
        self.assertEqual(typing(wf(steps)), "fail")

    def test_compose_waiting_for_an_exit_code_may_run_the_check(self):
        self.assertEqual(typing(wf(runs("docker compose up --exit-code-from lint"))), "unknown")

    def test_an_action_in_a_job_with_no_checkout_reaches_nothing(self):
        self.assertEqual(typing(wf("      - uses: someone/cla-bot@v2\n", checkout=False)), "fail")
        self.assertEqual(typing(wf("      - uses: someone/lint-action@v2\n")), "unknown")
        # a called workflow has no steps here but checks the repo out itself
        called = "on: pull_request\njobs:\n  ci:\n    uses: someone/workflows/.github/workflows/ci.yml@v1\n"
        self.assertEqual(typing(called), "unknown")


class ShellTest(unittest.TestCase):
    def test_case_arm_pattern_is_no_command(self):
        text = 'case "$S" in\n  a) x=(yarn test) ;;\n  b|c) make lint ;;\n  *) echo no ;;\nesac'
        cmds = adapters.split_commands(text, pipes=False)
        self.assertIn("make lint", [c.strip() for c in cmds])
        self.assertFalse([c for c in cmds if c.strip().startswith(("a)", "b|c)", "*)"))])

    def test_a_closing_subshell_in_a_case_is_kept(self):
        cmds = [c.strip() for c in adapters.split_commands('case "$S" in\n  a) (cd x && make lint) ;;\nesac')]
        self.assertIn("make lint", cmds)

    def test_pnpm_quiet_flag_before_exec(self):
        self.assertIsNotNone(adapters.tool_at("pnpm -s exec vitest run", "vitest"))
        self.assertIsNone(adapters.tool_at("pnpm --filter web exec vitest", "vitest"))  # a filter stays unread

    def test_test_fragment_and_array_element_are_inert(self):
        self.assertEqual(typing(wf(
            "      - run: |\n          if [[ -z \"$a\" || -z \"$b\" ]]; then exit 1; fi\n"
            "          declare -A m=(\n            [\"x y\"]=\"z\"\n          )\n")), "fail")


class NodeRunTest(unittest.TestCase):
    def test_node_run_follows_the_package_script(self):
        repo = make_repo({"package.json": '{"scripts": {"lint": "eslint ."}}'}, git=False)
        self.assertEqual(adapters.task_runs(repo, {"package.json"}, "node --run lint", None), [("eslint .", None)])


class ReraisedTest(unittest.TestCase):
    """A continue-on-error step whose outcome a later step hands to its script and fails on still gates."""
    STEP: ClassVar[str] = ("      - id: eslint\n        continue-on-error: true\n        run: eslint .\n"
            "      - if: always()\n        env:\n          ESLINT_OUTCOME: ${{ steps.eslint.outcome }}\n"
            "        run: |\n          if [ \"$ESLINT_OUTCOME\" = \"failure\" ]; then\n            exit 1\n          fi\n")

    def test_summary_step_gates(self):
        got = adapters.parse_workflow(wf(self.STEP))
        self.assertEqual(got["continue_on_error"], 0)
        self.assertIn(("eslint .", None), got["runs"])

    def test_a_step_that_never_reads_it_does_not(self):
        step = self.STEP.replace("$ESLINT_OUTCOME", "$OTHER")
        self.assertEqual(adapters.parse_workflow(wf(step))["continue_on_error"], 1)


class TurboTest(unittest.TestCase):
    def test_turbo_reaches_no_component_outside_the_workspace(self):
        files = {"package.json": '{"workspaces": ["web"]}', "turbo.json": '{"tasks": {"lint": {}}}',
                 "web/package.json": '{"name": "web", "scripts": {"lint": "eslint ."}}', "web/a.ts": "",
                 "api/app.py": "x = 1\n"}
        repo = make_repo(files, git=False)
        every = list_files(repo)
        r = [("ci.yml", "pnpm turbo run lint", None)]
        self.assertEqual(adapters.unfollowed(repo, every, r, owned=["api/app.py"]), [])
        self.assertTrue(adapters.unfollowed(repo, every, r, owned=["web/a.ts"]))


class DockerTest(unittest.TestCase):
    """An image build is followed into its Dockerfile; its RUN lines count where the event runs them."""
    FILES: ClassVar[dict[str, str]] = {"apps/mon/go.mod": "module mon\n\ngo 1.22\n", "apps/mon/main.go": "package main\n\nfunc main() {}\n",
             "Dockerfile.mon": "FROM golang:1.22 AS b\nWORKDIR /app\nCOPY . .\nWORKDIR /app/apps/mon\n"
                               "RUN apk add --no-cache gcc\nRUN ./unreadable.sh\n"
                               "RUN CGO_ENABLED=1 go build -o main .\nFROM alpine\nCOPY --from=b /app/apps/mon/main .\n"}
    GO: ClassVar[list[dict]] = [{"name": "mon", "stack": "go", "paths": ["apps/mon/**"]}]

    def test_run_lines_in_the_copied_directory(self):
        repo = make_repo(self.FILES, git=False)
        got = adapters.task_runs(repo, set(list_files(repo)), "docker build -f Dockerfile.mon .", None)
        self.assertIn(("CGO_ENABLED=1 go build -o main .", "apps/mon"), got)
        self.assertFalse([d for c, d in got if d != "apps/mon"])

    def test_build_push_action_type_checks_on_push(self):
        step = "      - uses: docker/build-push-action@v6\n        with:\n          context: .\n" \
               "          file: ./Dockerfile.mon\n          push: true\n"
        got = checks_of(run({**self.FILES, ".github/workflows/img.yml": wf(step, on="push")}, self.GO), "mon")
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass")
        self.assertEqual(got["l3.verify_in_ci"]["result"], "fail")  # its unreadable RUN makes nothing unknown

    def test_no_build_no_credit(self):
        got = checks_of(run({**self.FILES, ".github/workflows/img.yml": wf(runs("echo hi"), on="push")}, self.GO),
                        "mon")
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "fail")


class ScopeTest(unittest.TestCase):
    """A command the audit cannot read, run in one named workspace package, reaches only that package."""
    FILES: ClassVar[dict[str, str]] = {"package.json": '{"workspaces": ["web", "lib"]}', "web/package.json": '{"name": "@x/web"}',
             "lib/package.json": '{"name": "@x/lib"}', "web/a.ts": "", "lib/b.ts": ""}

    def opaque(self, cmd: str, owned: list[str]) -> list:
        repo = make_repo(self.FILES, git=False)
        return adapters.opaque_commands(repo, list_files(repo), [("ci.yml", cmd, None)], owned, [])

    def test_yarn_workspace_scopes_the_command(self):
        self.assertEqual(self.opaque("yarn workspace @x/web weird-tool", ["lib/b.ts"]), [])
        self.assertTrue(self.opaque("yarn workspace @x/web weird-tool", ["web/a.ts"]))
        self.assertTrue(self.opaque("weird-tool", ["lib/b.ts"]))

    def test_a_script_that_runs_the_command_after_dashes(self):
        script = ('import { execFileSync, spawnSync } from "node:child_process";\n'
                  'const [, ...command] = process.argv.slice(2);\n'
                  'const files = execFileSync("git", ["ls-files"]);\n'
                  'spawnSync(command[0], [...command.slice(1), files]);\n')
        repo = make_repo({**self.FILES, "pick.mjs": script}, git=False)
        listed = set(list_files(repo))
        self.assertEqual(adapters.task_runs(repo, listed, "node pick.mjs unit -- yarn vitest run", None),
                         [("yarn vitest run", None)])
        bad = script.replace('"git"', '"eslint"')
        repo = make_repo({**self.FILES, "pick.mjs": bad}, git=False)
        self.assertIsNone(adapters.task_runs(repo, set(list_files(repo)), "node pick.mjs unit -- yarn vitest", None))


class AnchorTest(unittest.TestCase):
    def test_paths_alias_is_the_anchored_list(self):
        text = ("on:\n  push:\n    paths: &p\n      - 'src/**'\n      - bench.yml\n"
                "  pull_request:\n    paths: *p\njobs: {}\n")
        got = adapters.parse_workflow(text)["triggers"]
        self.assertEqual(got["push"], ["src/**", "bench.yml"])
        self.assertEqual(got["pull_request"], ["src/**", "bench.yml"])
        self.assertIsNone(adapters.parse_workflow(text.replace("&p", ""))["triggers"]["pull_request"])


class InlinePythonTest(unittest.TestCase):
    """A `shell: python` step's script and `python -c` code are read as Python, not as shell commands."""

    def test_python_shell_step(self):
        step = ("      - shell: python3 {0}\n        run: |\n          import os\n          if not os.path.isfile('x'):\n"
                "              print(f\"::warning::no report\")\n")
        self.assertEqual(typing(wf(step)), "fail")

    def test_python_dash_c(self):
        self.assertEqual(typing(wf(runs("python -c \"import sys; print(sys.argv)\""))), "fail")
        self.assertEqual(typing(wf(runs("python -c \"import subprocess; subprocess.run(['mypy', '.'])\""))),
                         "unknown")


if __name__ == "__main__":
    unittest.main()
