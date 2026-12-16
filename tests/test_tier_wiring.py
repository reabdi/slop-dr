"""Milestone 2 wiring: the tier workflow, vendoring tier.py, the guardrail over the tier workflow, the tier
config, and the review.tier_in_ci audit check."""
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import slopdr
from slopdr import audit, config, vendor
from tests.helpers import commit_all, fixture, make_repo, needs_posix_shell
from tests.test_guardrail_changes import check_head, guard_lines, guard_repo

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "templates" / "slop-dr-tier.yml"
TIER_WF = ".github/workflows/slop-dr-tier.yml"
STUB = "import sys\nprint('{label}', *sys.argv[1:])\n"


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


def tier_step() -> str:
    """The shell script of the template's `run: |` step that runs tier.py."""
    lines = TEMPLATE.read_text().splitlines()
    for i, line in enumerate(lines):
        if line.strip() == "- run: |":
            body = []
            for nxt in lines[i + 1:]:
                if nxt.strip() and not nxt.startswith(" " * 10):
                    break
                body.append(nxt[10:])
            script = "\n".join(body)
            if "tier.py" in script:
                return script
    raise AssertionError("no `run: |` step running tier.py in the template")


def run_step(repo: Path, base_ref: str, head_sha: str) -> subprocess.CompletedProcess:
    temp = Path(tempfile.mkdtemp(prefix="slopdr-runner-"))
    try:
        env = {**os.environ, "BASE_REF": base_ref, "HEAD_SHA": head_sha, "RUNNER_TEMP": str(temp),
               "GITHUB_WORKSPACE": str(repo)}
        return subprocess.run(["bash", "-e", "-c", tier_step()], cwd=repo, env=env, capture_output=True, text=True, check=False)
    finally:
        shutil.rmtree(temp, ignore_errors=True)


class TemplateTest(unittest.TestCase):
    def test_shape(self):
        text = TEMPLATE.read_text()
        self.assertTrue(text.startswith("name: slop-dr-tier\n"))
        self.assertIn("\n  pull_request:\n  pull_request_review:\n    types: [submitted, dismissed]\n", text)
        self.assertIn("\npermissions:\n  contents: read\n  pull-requests: read\n", text)
        self.assertIn("runs-on: __RUNS_ON__", text)
        self.assertIn("fetch-depth: 0", text)
        main = (ROOT / "templates" / "slop-dr.yml").read_text()
        for action in ("actions/checkout@", "actions/setup-python@"):
            used = {line.strip() for t in (text, main) for line in t.splitlines() if action in line}
            self.assertEqual(len(used), 1, used)
        self.assertIn('python-version: "3.11"', text)
        for line in text.splitlines():
            if "run:" in line:
                self.assertNotIn("${{", line)
        self.assertNotIn("${{", tier_step())
        self.assertIn("BASE_REF: origin/${{ github.event.pull_request.base.ref }}", text)
        self.assertIn("HEAD_SHA: ${{ github.event.pull_request.head.sha }}", text)
        self.assertIn("GITHUB_TOKEN: ${{ github.token }}", text)
        self.assertNotIn("github.base_ref", text)  # not set on pull_request_review

    def test_step_names_the_script_for_the_audit(self):
        self.assertIn('python3 .slop-dr/bin/tier.py --base-ref "$BASE_REF" --head-ref "$HEAD_SHA" '
                      '--repo "$GITHUB_WORKSPACE" --github', tier_step())


@needs_posix_shell
class TierStepTest(unittest.TestCase):
    def repo(self) -> tuple[Path, str]:
        repo = make_repo({".slop-dr/bin/tier.py": STUB.format(label="base")})
        return repo, git(repo, "rev-parse", "HEAD")

    def test_base_copy_runs_with_head_sha(self):
        repo, base = self.repo()
        (repo / ".slop-dr/bin/tier.py").write_text(STUB.format(label="head"))
        commit_all(repo, "loosen")
        head = git(repo, "rev-parse", "HEAD")
        out = run_step(repo, base, head)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual(out.stdout.strip(),
                         f"base --base-ref {base} --head-ref {head} --repo {repo} --github")

    def test_first_adoption_runs_the_working_copy(self):
        repo = make_repo({"README.md": "x\n"})
        base = git(repo, "rev-parse", "HEAD")
        (repo / ".slop-dr/bin").mkdir(parents=True)
        (repo / ".slop-dr/bin/tier.py").write_text(STUB.format(label="head"))
        commit_all(repo, "adopt")
        out = run_step(repo, base, git(repo, "rev-parse", "HEAD"))
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertTrue(out.stdout.startswith("head --base-ref "), out.stdout)

    def test_head_commit_missing_locally_is_fetched(self):
        origin, base = self.repo()
        clone = Path(tempfile.mkdtemp(prefix="slopdr-clone-"))
        self.addCleanup(shutil.rmtree, clone, ignore_errors=True)
        subprocess.run(["git", "clone", "-q", str(origin), str(clone)], check=True, capture_output=True)
        git(origin, "checkout", "-q", "-b", "pr")
        (origin / "a.txt").write_text("a\n")
        commit_all(origin, "pr head")
        head = git(origin, "rev-parse", "HEAD")
        out = run_step(clone, base, head)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual(git(clone, "cat-file", "-t", head), "commit")
        self.assertIn(f"--head-ref {head}", out.stdout)


class VendorTierTest(unittest.TestCase):
    def setUp(self):
        stub = Path(tempfile.mkdtemp(prefix="slopdr-tier-")) / "tier.py"
        self.addCleanup(shutil.rmtree, stub.parent, ignore_errors=True)
        stub.write_text("# stub tier\n")
        patcher = mock.patch.object(vendor, "TIER", stub)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.stub = stub
        self.repo = fixture("mixed_repo")
        audit.run_audit(self.repo)

    def test_writes_tier_script_and_workflow(self):
        written = vendor.vendor(self.repo)
        self.assertIn(".slop-dr/bin/tier.py", written)
        self.assertIn(TIER_WF, written)
        self.assertEqual((self.repo / ".slop-dr/bin/tier.py").read_bytes(), vendor.marked(b"# stub tier\n"))
        text = (self.repo / TIER_WF).read_text()
        self.assertIn("\n    runs-on: ubuntu-latest\n", text)
        self.assertNotIn("__", text)

    def test_keeps_existing_tier_workflow(self):
        (self.repo / TIER_WF).write_text("name: mine\n")
        written = vendor.vendor(self.repo)
        self.assertNotIn(TIER_WF, written)
        self.assertEqual((self.repo / TIER_WF).read_text(), "name: mine\n")

    def test_version_hash_covers_tier(self):
        vendor.vendor(self.repo)
        scripts = (ROOT / "slopdr/check.py").read_bytes() + (ROOT / "slopdr/verify.py").read_bytes()
        expected = hashlib.sha256(scripts + self.stub.read_bytes()).hexdigest()[:8]
        self.assertEqual((self.repo / ".slop-dr/bin/VERSION").read_text(), f"{slopdr.VERSION}+{expected}\n")

    def test_missing_tier_script_fails_loudly(self):
        with mock.patch.object(vendor, "TIER", self.stub.parent / "absent.py"), self.assertRaises(FileNotFoundError):
            vendor.vendor(self.repo)
        self.assertFalse((self.repo / ".slop-dr/bin/check.py").exists())


class GuardrailTierWorkflowTest(unittest.TestCase):
    def test_tier_workflow_changed_and_removed(self):
        repo = guard_repo(files={TIER_WF: "on: pull_request\n"})
        (repo / TIER_WF).write_text("on: workflow_dispatch\n")
        self.assertEqual(guard_lines(check_head(repo)), [f"GUARDRAIL CHANGED workflow changed: {TIER_WF}"])
        (repo / TIER_WF).unlink()
        self.assertEqual(guard_lines(check_head(repo)), [f"GUARDRAIL CHANGED workflow removed: {TIER_WF}"])

    def test_both_workflows_sorted_and_added_prints_nothing(self):
        main = ".github/workflows/slop-dr.yml"
        repo = guard_repo(files={main: "on: push\n"})
        (repo / TIER_WF).write_text("on: pull_request\n")
        self.assertEqual(guard_lines(check_head(repo)), [])
        commit_all(repo, "add tier")
        (repo / main).write_text("on: workflow_dispatch\n")
        (repo / TIER_WF).unlink()
        self.assertEqual(guard_lines(check_head(repo)), [f"GUARDRAIL CHANGED workflow changed: {main}",
                                                          f"GUARDRAIL CHANGED workflow removed: {TIER_WF}"])


def load_tier(tier) -> dict:
    cfg = {"version": 1, "components": []}
    if tier is not None:
        cfg["tier"] = tier
    repo = make_repo({".slop-dr/config.json": json.dumps(cfg)}, git=False)
    return config.load_config(repo)["tier"]


class TierConfigTest(unittest.TestCase):
    def test_defaults(self):
        expected = {"mode": "observe", "always_person": [], "two_person": [], "revert_threshold": 0.1,
                    "min_level": 2}
        self.assertEqual(load_tier(None), expected)
        self.assertEqual(load_tier({}), expected)
        self.assertEqual(load_tier({"mode": "enforce", "two_person": ["db/**"], "revert_threshold": 1}),
                         {**expected, "mode": "enforce", "two_person": ["db/**"], "revert_threshold": 1})

    def test_invalid(self):
        cases = [([], '"tier" must be an object'),
                 ({"mode": "on"}, '"tier.mode"'),
                 ({"always_person": "a/**"}, '"tier.always_person"'),
                 ({"two_person": ["", 1]}, '"tier.two_person"'),
                 ({"revert_threshold": 1.5}, '"tier.revert_threshold"'),
                 ({"revert_threshold": True}, '"tier.revert_threshold"'),
                 ({"revert_threshold": "0.1"}, '"tier.revert_threshold"'),
                 ({"mode": "off", "trusted": []}, 'unknown key "trusted"')]
        for tier, needle in cases:
            with self.assertRaises(config.ConfigError, msg=tier) as ctx:
                load_tier(tier)
            self.assertIn(needle, str(ctx.exception), tier)

    def test_draft_has_no_tier_block(self):
        self.assertNotIn("tier", config.draft_config([{"root": ".", "stack": "python"}]))


CFG = {"version": 1, "components": [{"name": "app", "stack": "python", "paths": ["src/**"], "sensitive": False}]}
RUN = "python3 .slop-dr/bin/tier.py --base-ref x --github"


def tier_check(workflows: dict[str, str]) -> dict:
    repo = make_repo({".slop-dr/config.json": json.dumps(CFG), "src/a.py": "",
                      **{f".github/workflows/{n}": t for n, t in workflows.items()}})
    return next(r for r in audit.run_audit(repo)["review_process"] if r["id"] == "review.tier_in_ci")


def workflow(on: str, run: str = RUN) -> str:
    return f"on:\n  {on}:\njobs:\n  t:\n    runs-on: x\n    steps:\n      - run: {run}\n"


class TierInCiTest(unittest.TestCase):
    def test_pass_on_pull_request(self):
        got = tier_check({"t.yml": workflow("pull_request")})
        self.assertEqual((got["result"], got["remedy"]), ("pass", ""))
        self.assertTrue(got["observed"])
        self.assertIn("t.yml", got["detail"])

    def test_pass_through_a_called_workflow(self):
        caller = "on:\n  pull_request:\njobs:\n  t:\n    uses: ./.github/workflows/inner.yml\n"
        got = tier_check({"a.yml": caller, "inner.yml": workflow("workflow_call")})
        self.assertEqual(got["result"], "pass", got)

    def test_fail(self):
        for wfs in ({}, {"t.yml": workflow("push")}, {"t.yml": workflow("pull_request", "python3 check.py")}):
            got = tier_check(wfs)
            self.assertEqual(got["result"], "fail", wfs)
            self.assertEqual(got["detail"], "no CI workflow runs .slop-dr/bin/tier.py on pull requests")
            self.assertIn("slopdr vendor", got["remedy"])


if __name__ == "__main__":
    unittest.main()
