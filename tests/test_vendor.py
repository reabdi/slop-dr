import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

import slopdr
from slopdr import audit, vendor
from tests.helpers import fixture, make_repo

SLOPDR = Path(__file__).resolve().parent.parent / "bin" / "slopdr"

WORKFLOW = ".github/workflows/slop-dr.yml"
PR_TEMPLATE = ".github/pull_request_template.md"
ROOT = Path(__file__).resolve().parent.parent
VERIFY = ROOT / "slopdr" / "verify.py"
SECTION = ROOT / "templates" / "pull_request_section.md"


def snapshot(repo):
    return {p.relative_to(repo).as_posix(): p.read_bytes()
            for p in sorted((repo / ".slop-dr/bin").rglob("*")) if p.is_file()} | {WORKFLOW: (repo / WORKFLOW).read_bytes()}


class VendorTest(unittest.TestCase):
    def test_vendor_writes_expected_files(self):
        repo = fixture("mixed_repo")
        audit.run_audit(repo)
        written = vendor.vendor(repo)
        for p in [".slop-dr/bin/check.py", ".slop-dr/bin/VERSION", ".slop-dr/bin/suppressions.json",
                  ".slop-dr/bin/normalizers/eslint.py", ".slop-dr/bin/normalizers/ruff.py",
                  ".slop-dr/bin/normalizers/ast_grep.py", WORKFLOW]:
            self.assertIn(p, written)

    def test_version_has_script_hash(self):
        repo = fixture("mixed_repo")
        audit.run_audit(repo)
        vendor.vendor(repo)
        text = (repo / ".slop-dr/bin/VERSION").read_text()
        self.assertRegex(text, r"\A[^+\s]+\+[0-9a-f]{8}\n\Z")
        self.assertTrue(text.startswith(f"{slopdr.VERSION}+"))
        expected = hashlib.sha256((ROOT / "slopdr/check.py").read_bytes() + VERIFY.read_bytes()
                                  + (ROOT / "slopdr/tier.py").read_bytes()).hexdigest()[:8]
        self.assertEqual(text, f"{slopdr.VERSION}+{expected}\n")

    def test_version_changes_when_a_script_changes(self):
        repo = fixture("mixed_repo")
        audit.run_audit(repo)
        vendor.vendor(repo)
        before = (repo / ".slop-dr/bin/VERSION").read_text()
        package = Path(tempfile.mkdtemp()) / "slopdr"
        shutil.copytree(ROOT / "slopdr", package)
        self.addCleanup(shutil.rmtree, package.parent)
        with (package / "verify.py").open("a") as f:
            f.write("# changed\n")
        with mock.patch.object(vendor, "PACKAGE", package):
            vendor.vendor(repo)
        after = (repo / ".slop-dr/bin/VERSION").read_text()
        self.assertEqual(after.split("+")[0], before.split("+")[0])
        self.assertNotEqual(after, before)

    def test_vendor_keeps_existing_workflow(self):
        repo = fixture("mixed_repo")
        audit.run_audit(repo)
        (repo / WORKFLOW).write_text("name: custom\n")
        written = vendor.vendor(repo)
        self.assertEqual((repo / WORKFLOW).read_text(), "name: custom\n")
        self.assertNotIn(WORKFLOW, written)

    def test_vendor_is_idempotent(self):
        repo = fixture("mixed_repo")
        audit.run_audit(repo)
        vendor.vendor(repo)
        first = snapshot(repo)
        vendor.vendor(repo)
        self.assertEqual(snapshot(repo), first)

    def test_suppressions_json_merges_adapters(self):
        repo = fixture("mixed_repo")
        audit.run_audit(repo)
        vendor.vendor(repo)
        names = [p["name"] for p in json.loads((repo / ".slop-dr/bin/suppressions.json").read_text())]
        for name in ["eslint-disable", "noqa", "ast-grep-ignore"]:
            self.assertIn(name, names)

    def test_workflow_has_read_only_permissions(self):
        repo = fixture("mixed_repo")
        audit.run_audit(repo)
        vendor.vendor(repo)
        text = (repo / WORKFLOW).read_text()
        self.assertIn("permissions:", text)
        self.assertIn("contents: read", text)

    def vendored(self, *git_cmds, git=True):
        repo = fixture("mixed_repo", git=git)
        for cmd in git_cmds:
            subprocess.run(["git", *cmd], cwd=repo, check=True, capture_output=True)
        audit.run_audit(repo)
        vendor.vendor(repo)
        return (repo / WORKFLOW).read_text()

    def test_workflow_runs_on_pull_request_and_push_to_current_branch(self):
        text = self.vendored(["branch", "-m", "trunk"])
        self.assertIn("\n  pull_request:\n", text)
        self.assertIn('\n  push:\n    branches: ["trunk"]\n', text)
        self.assertIn("fetch-depth: 0", text)

    def test_workflow_push_branch_follows_origin_head(self):
        text = self.vendored(["branch", "-m", "trunk"], ["update-ref", "refs/remotes/origin/develop", "HEAD"],
                             ["symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/develop"])
        self.assertIn('branches: ["develop"]', text)

    def test_workflow_push_branch_defaults_to_main(self):
        self.assertIn('branches: ["main"]', self.vendored(git=False))

    def test_workflow_base_ref_goes_through_env(self):
        text = self.vendored()
        for line in text.splitlines():
            if "run:" in line:
                self.assertNotIn("${{", line)
        self.assertIn('check.py check --base-ref "$BASE_REF"', text)
        self.assertIn("format('origin/{0}', github.base_ref)", text)
        self.assertIn("github.event.before", text)
        self.assertIn("      # slop-dr: add this repo's dependency install steps here, so the commands in "
                      ".slop-dr/config.json can run\n", text)

    def test_cli_vendor_without_config_exits_2(self):
        repo = make_repo({"a.py": ""})
        out = subprocess.run([sys.executable, str(SLOPDR), "vendor", "--repo", str(repo)],
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 2)
        self.assertIn(".slop-dr/config.json", out.stderr)


    def test_vendor_writes_verify_script(self):
        repo = fixture("mixed_repo")
        audit.run_audit(repo)
        written = vendor.vendor(repo)
        self.assertIn(".slop-dr/bin/verify.py", written)
        self.assertEqual((repo / ".slop-dr/bin/verify.py").read_bytes(), vendor.marked(VERIFY.read_bytes()))

    def test_workflow_template_runs_verify(self):
        repo = fixture("mixed_repo")
        audit.run_audit(repo)
        vendor.vendor(repo)
        text = (repo / WORKFLOW).read_text()
        self.assertIn("verify.py ci", text)
        self.assertGreater(text.index("verify.py ci"), text.index("check.py check"))

    def test_pr_template_created(self):
        repo = fixture("mixed_repo")
        audit.run_audit(repo)
        written = vendor.vendor(repo, pr_template=True)
        self.assertIn(PR_TEMPLATE, written)
        self.assertIn("## Verification evidence", (repo / PR_TEMPLATE).read_text().splitlines())

    def test_created_pr_template_passes_the_audit_check(self):
        repo = fixture("mixed_repo")
        audit.run_audit(repo)
        vendor.vendor(repo, pr_template=True)
        text = (repo / PR_TEMPLATE).read_text()
        self.assertTrue(text.endswith(SECTION.read_text()))
        rows = {r["id"]: r for r in audit._review_checks(repo, [PR_TEMPLATE], [], {})}
        self.assertEqual(rows["review.pr_template"]["result"], "pass", rows["review.pr_template"]["detail"])

    def test_pr_template_appended_once(self):
        repo = fixture("mixed_repo")
        audit.run_audit(repo)
        (repo / ".github").mkdir(exist_ok=True)
        (repo / PR_TEMPLATE).write_text("## Summary\n\nWhat changed.\n")
        written = vendor.vendor(repo, pr_template=True)
        self.assertIn(PR_TEMPLATE, written)
        text = (repo / PR_TEMPLATE).read_text()
        self.assertEqual(text, "## Summary\n\nWhat changed.\n\n" + SECTION.read_text())
        written = vendor.vendor(repo, pr_template=True)
        self.assertNotIn(PR_TEMPLATE, written)
        self.assertEqual((repo / PR_TEMPLATE).read_text(), text)

    def test_blank_pr_template_gets_the_full_template(self):
        # A blank template holds nothing to keep, so it is treated like a missing one.
        repo = fixture("mixed_repo")
        audit.run_audit(repo)
        (repo / ".github").mkdir(exist_ok=True)
        (repo / PR_TEMPLATE).write_text(" \n\n\t\n")
        vendor.vendor(repo, pr_template=True)
        full = (ROOT / "templates" / "pull_request_template.md").read_text() + SECTION.read_text()
        self.assertEqual((repo / PR_TEMPLATE).read_text(), full)

    def test_existing_upper_case_template_is_used(self):
        repo = fixture("mixed_repo")
        audit.run_audit(repo)
        (repo / ".github").mkdir(exist_ok=True)
        (repo / ".github/PULL_REQUEST_TEMPLATE.md").write_text("## Summary\n")
        written = vendor.vendor(repo, pr_template=True)
        self.assertIn(".github/PULL_REQUEST_TEMPLATE.md", written)
        self.assertNotIn(PR_TEMPLATE, written)
        self.assertIn("## Verification evidence", (repo / ".github/PULL_REQUEST_TEMPLATE.md").read_text())
        self.assertNotIn("pull_request_template.md", [p.name for p in (repo / ".github").iterdir()])

    def test_default_leaves_pr_template_alone(self):
        repo = fixture("mixed_repo")
        audit.run_audit(repo)
        written = vendor.vendor(repo)
        self.assertFalse([p for p in written if "pull_request_template" in p.lower()])
        self.assertNotIn("pull_request_template.md", [p.name for p in (repo / ".github").iterdir()])

    def test_cli_pr_template_flag(self):
        repo = fixture("mixed_repo")
        audit.run_audit(repo)
        out = subprocess.run([sys.executable, str(SLOPDR), "vendor", "--repo", str(repo), "--pr-template"],
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn(PR_TEMPLATE, out.stdout.splitlines())

    def test_note_for_old_workflow(self):
        repo = fixture("mixed_repo")
        audit.run_audit(repo)
        (repo / ".github/workflows").mkdir(parents=True, exist_ok=True)
        (repo / WORKFLOW).write_text("name: slop-dr\nsteps:\n  - run: python3 .slop-dr/bin/check.py check\n")
        self.assertIn("Add this step to .github/workflows/slop-dr.yml: python3 .slop-dr/bin/verify.py ci",
                      vendor.notes(repo))
        out = subprocess.run([sys.executable, str(SLOPDR), "vendor", "--repo", str(repo)],
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("note: Add this step to .github/workflows/slop-dr.yml", out.stderr)

    def test_no_note_when_workflow_has_step(self):
        repo = fixture("mixed_repo")
        audit.run_audit(repo)
        vendor.vendor(repo)
        subprocess.run([sys.executable, ".slop-dr/bin/check.py", "baseline", "--tool", "suppressions"], cwd=repo,
                       check=True, capture_output=True)
        self.assertEqual(vendor.notes(repo), [])

    def with_workflows(self, workflows, *git_cmds):
        repo = self.last_repo = fixture("mixed_repo")
        for name, text in workflows.items():
            (repo / ".github/workflows" / name).write_text(text)
        for cmd in git_cmds:
            subprocess.run(["git", *cmd], cwd=repo, check=True, capture_output=True)
        audit.run_audit(repo)
        vendor.vendor(repo)
        return (repo / WORKFLOW).read_text()

    def test_new_workflow_uses_the_repos_most_common_action_versions(self):
        text = self.with_workflows({
            "a.yml": "jobs:\n  a:\n    steps:\n      - uses: actions/checkout@v5\n"
                     "      - uses: actions/setup-python@v5.1.0  # pinned\n",
            "b.yml": "jobs:\n  b:\n    steps:\n      - uses: actions/checkout@v5\n      - uses: actions/setup-python@v5.1.0\n"
                     "      - uses: actions/cache@v1\n"})
        self.assertIn("uses: actions/checkout@v5\n", text)
        self.assertIn("uses: actions/setup-python@v5.1.0\n", text)
        tier = (self.last_repo / ".github/workflows/slop-dr-tier.yml").read_text()
        self.assertIn("uses: actions/checkout@v5\n", tier)
        self.assertIn("uses: actions/setup-python@v5.1.0\n", tier)

    def test_push_branch_from_existing_workflows(self):
        text = self.with_workflows({
            "a.yml": "on:\n  push:\n    branches: [develop, 'release/*']\n  pull_request:\n",
            "b.yaml": "name: b\n'on':\n  push:\n    branches:\n      - \"develop\"  # trunk\n      - feature/*\n"
                      "jobs:\n  x:\n    branches: [nope]\n",
            "c.yml": "on:\n  pull_request:\n    branches: [other, other2]\n  push:\n    tags: [v1]\n"},
            ["branch", "-m", "trial/x"])
        self.assertIn('branches: ["develop"]', text)

    def test_origin_head_beats_workflows(self):
        text = self.with_workflows({"a.yml": "on:\n  push:\n    branches: [develop]\n"},
                                   ["update-ref", "refs/remotes/origin/trunk", "HEAD"],
                                   ["symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk"])
        self.assertIn('branches: ["trunk"]', text)

    def test_local_main_then_master_beat_current_branch(self):
        text = self.vendored(["branch", "-m", "master"], ["checkout", "-q", "-b", "trial/x"])
        self.assertIn('branches: ["master"]', text)
        text = self.vendored(["branch", "-m", "master"], ["branch", "main"], ["checkout", "-q", "-b", "trial/x"])
        self.assertIn('branches: ["main"]', text)

    def test_runs_on_most_common_scalar_or_flow_list(self):
        text = self.with_workflows({
            "a.yml": "jobs:\n  a:\n    runs-on: [self-hosted, linux]\n  b:\n    runs-on: [self-hosted, linux]  # x\n",
            "b.yml": "jobs:\n  c:\n    runs-on: ${{ matrix.os }}\n  d:\n    runs-on: ${{ matrix.os }}\n"
                     "  e:\n    runs-on: ${{ matrix.os }}\n  f:\n    runs-on:\n      - big\n"})
        self.assertIn("\n    runs-on: [self-hosted, linux]\n", text)
        self.assertEqual(vendor.workflow_choice(fixture("mixed_repo", git=False)), ("main", "ubuntu-latest"))

    def test_runs_on_defaults_to_ubuntu_latest(self):
        text = self.with_workflows({"a.yml": "jobs:\n  a:\n    runs-on:\n      group: big\n  b:\n    runs-on: {group: big}\n"})
        self.assertIn("\n    runs-on: ubuntu-latest\n", text)

    def test_cli_notes_branch_and_runner_when_writing_workflow(self):
        repo = fixture("mixed_repo")
        subprocess.run(["git", "branch", "-m", "trunk"], cwd=repo, check=True, capture_output=True)
        audit.run_audit(repo)
        cmd = [sys.executable, str(SLOPDR), "vendor", "--repo", str(repo)]
        out = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("note: workflow runs on pushes to trunk and on ubuntu-latest; check both\n", out.stderr)
        out = subprocess.run(cmd, capture_output=True, text=True)
        self.assertNotIn("workflow runs on", out.stderr)

if __name__ == "__main__":
    unittest.main()
