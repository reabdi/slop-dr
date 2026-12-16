"""Stamped workflows: vendor rewrites the managed part, keeps the person's steps, and drafts install steps."""
import hashlib
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from slopdr import vendor
from tests.helpers import make_repo

WORKFLOW = ".github/workflows/slop-dr.yml"
TIER = ".github/workflows/slop-dr-tier.yml"
START = "      # slop-dr: your steps (kept on upgrade)\n"
END = "      # slop-dr: end of your steps\n"
MARK = "  # slop-dr: drafted, check it"


def config(checks=()):
    return json.dumps({"version": 1, "components": [{"name": "app", "stack": "python", "paths": ["**"]}],
                       "checks": [{"tool": t, "format": t, "command": f"{t} .", "cwd": ".", "paths": ["*.py"]}
                                  for t in checks]})


def repo_with(files=None, checks=()):
    return make_repo({".slop-dr/config.json": config(checks), **(files or {})})


def person_part(text):
    return text[text.index(START) + len(START):text.index(END)]


def managed_hash(text):
    lines = text.splitlines(keepends=True)[1:]
    s, e = lines.index(START), lines.index(END)
    managed = re.sub(r"(uses:\s*[^@\s]+)@\S+", r"\1@", "".join(lines[:s + 1] + lines[e:]))  # versions left out
    return hashlib.sha256(managed.encode()).hexdigest()[:12]


class StampTest(unittest.TestCase):
    def changed_templates(self):
        """Copies of both templates with one extra managed comment line, patched in for vendor."""
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        patches = []
        for attr in ("TEMPLATE", "TIER_TEMPLATE"):
            path = folder / getattr(vendor, attr).name
            path.write_text(getattr(vendor, attr).read_text().replace("jobs:\n", "# upgraded\njobs:\n"))
            patches.append(mock.patch.object(vendor, attr, path))
        return patches

    def test_new_workflows_carry_a_stamp_of_their_managed_part(self):
        repo = repo_with()
        vendor.vendor(repo)
        for rel in (WORKFLOW, TIER):
            text = (repo / rel).read_text()
            first = text.splitlines()[0]
            self.assertRegex(first, r"\A# slop-dr: managed [0-9a-f]{12}\Z")
            self.assertEqual(first.split()[-1], managed_hash(text))

    def test_second_vendor_lists_nothing(self):
        repo = repo_with()
        vendor.vendor(repo)
        before = (repo / WORKFLOW).read_bytes()
        self.assertEqual(vendor.vendor(repo), [])
        self.assertEqual((repo / WORKFLOW).read_bytes(), before)
        self.assertEqual(vendor.notes(repo), [])

    def test_upgrade_rewrites_managed_part_and_keeps_your_steps(self):
        repo = repo_with()
        vendor.vendor(repo)
        text = (repo / WORKFLOW).read_text()
        mine = "      - run: make deps\n"
        (repo / WORKFLOW).write_text(text.replace(START, START + mine))
        patches = self.changed_templates()
        for p in patches:
            p.start()
        try:
            written = vendor.vendor(repo)
            notes = vendor.notes(repo)
        finally:
            for p in patches:
                p.stop()
        self.assertEqual(written, [TIER, WORKFLOW])
        self.assertEqual(notes, [])
        new = (repo / WORKFLOW).read_text()
        self.assertIn("# upgraded\n", new)
        self.assertTrue(person_part(new).startswith(mine))
        self.assertEqual(person_part(new), mine + person_part(text))
        self.assertEqual(new.splitlines()[0].split()[-1], managed_hash(new))

    def test_upgrade_keeps_the_push_branch_and_runner(self):
        # The branch and runner were chosen when the workflow was first written; an upgrade must not move them,
        # even when the repo's default branch is now different.
        import subprocess
        repo = repo_with()
        vendor.vendor(repo)
        text = (repo / WORKFLOW).read_text()
        # git's default first branch depends on the machine (main or master); whatever was written must stay
        branch_line = next(ln for ln in text.splitlines() if "branches:" in ln)
        self.assertNotIn("trunk", branch_line)
        subprocess.run(["git", "branch", "-m", "trunk"], cwd=repo, check=True, capture_output=True)
        patches = self.changed_templates()
        for p in patches:
            p.start()
        try:
            vendor.vendor(repo)
        finally:
            for p in patches:
                p.stop()
        new = (repo / WORKFLOW).read_text()
        self.assertIn("# upgraded\n", new)
        self.assertIn(branch_line + "\n", new)
        self.assertEqual([ln for ln in new.splitlines() if "runs-on:" in ln],
                         [ln for ln in text.splitlines() if "runs-on:" in ln])

    def test_a_bumped_action_version_is_not_an_edit_and_is_kept(self):
        # Dependabot bumps `uses:` versions in workflows; that must not block upgrades, and an upgrade keeps the
        # newer version rather than reverting it.
        repo = repo_with()
        vendor.vendor(repo)
        text = (repo / WORKFLOW).read_text()
        bumped = text.replace("actions/checkout@v7", "actions/checkout@v9")
        self.assertNotEqual(bumped, text)
        (repo / WORKFLOW).write_text(bumped)
        patches = self.changed_templates()
        for p in patches:
            p.start()
        try:
            written = vendor.vendor(repo)
            notes = vendor.notes(repo)
        finally:
            for p in patches:
                p.stop()
        self.assertIn(WORKFLOW, written)
        self.assertEqual(notes, [])
        new = (repo / WORKFLOW).read_text()
        self.assertIn("# upgraded\n", new)
        self.assertIn("actions/checkout@v9", new)

    def test_edit_outside_your_steps_is_left_with_a_note(self):
        repo = repo_with()
        vendor.vendor(repo)
        edited = (repo / WORKFLOW).read_text().replace("contents: read", "contents: write")
        (repo / WORKFLOW).write_text(edited)
        patches = self.changed_templates()
        for p in patches:
            p.start()
        try:
            written = vendor.vendor(repo)
            notes = vendor.notes(repo)
        finally:
            for p in patches:
                p.stop()
        self.assertEqual(written, [TIER])
        self.assertEqual((repo / WORKFLOW).read_text(), edited)
        self.assertIn(f'{WORKFLOW} was edited outside its "your steps" block, so vendor left it alone, and this '
                      f"version's template for it has changed; to take the change, copy out the lines you added or "
                      f"changed, delete {WORKFLOW}, run `slopdr vendor` again, and put them back", notes)

    def test_unstamped_workflow_is_left_with_a_note(self):
        repo = repo_with({WORKFLOW: "name: custom\njobs: {}\n"})
        self.assertNotIn(WORKFLOW, vendor.vendor(repo))
        self.assertEqual((repo / WORKFLOW).read_text(), "name: custom\njobs: {}\n")
        self.assertTrue(any(n.startswith(f'{WORKFLOW} has no "# slop-dr: managed" line, so vendor never upgrades it')
                            for n in vendor.notes(repo)))

    def test_ratchet_and_tier_command_lines_stay(self):
        repo = repo_with()
        vendor.vendor(repo)
        self.assertIn('python3 .slop-dr/bin/check.py check --base-ref "$BASE_REF"', (repo / WORKFLOW).read_text())
        self.assertIn("python3 .slop-dr/bin/tier.py --base-ref", (repo / TIER).read_text())


class DraftedInstallsTest(unittest.TestCase):
    def drafted(self, files, checks=()):
        repo = repo_with(files, checks)
        vendor.vendor(repo)
        return person_part((repo / WORKFLOW).read_text())

    def test_nothing_found_keeps_the_placeholder(self):
        self.assertEqual(self.drafted({"a.py": ""}),
                         "      # slop-dr: add this repo's dependency install steps here, so the commands in "
                         ".slop-dr/config.json can run\n")

    def test_uv_lock(self):
        self.assertEqual(self.drafted({"uv.lock": "", "pyproject.toml": ""}),
                         f"      - run: pip install uv{MARK}\n      - run: uv sync --frozen{MARK}\n")

    def test_poetry_lock(self):
        self.assertEqual(self.drafted({"poetry.lock": ""}),
                         f"      - run: pipx install poetry{MARK}\n      - run: poetry install{MARK}\n")

    def test_each_requirements_file(self):
        self.assertEqual(self.drafted({"requirements.txt": "", "requirements-dev.txt": ""}),
                         f"      - run: pip install -r requirements-dev.txt{MARK}\n"
                         f"      - run: pip install -r requirements.txt{MARK}\n")

    def test_pyproject_dev_extra_without_lock(self):
        pyproject = '[project]\nname = "x"\n[project.optional-dependencies]\ndev = ["pytest"]\n'
        self.assertEqual(self.drafted({"pyproject.toml": pyproject}), f'      - run: pip install -e ".[dev]"{MARK}\n')
        self.assertNotIn(".[dev]", self.drafted({"pyproject.toml": pyproject, "uv.lock": ""}))
        self.assertIn("add this repo's", self.drafted({"pyproject.toml": "[project]\n"}))

    def test_node_lockfiles_in_subdirectories(self):
        cfg = json.dumps({"version": 1, "components": [{"name": "app", "stack": "python", "paths": ["**"],
                                                        "commands": {"verify": "npm test"}}]})
        text = self.drafted({"web/package-lock.json": "{}", "app/pnpm-lock.yaml": "", "site/yarn.lock": "",
                             ".slop-dr/config.json": cfg})
        self.assertEqual(text,
                         f"      - uses: actions/setup-node@v4{MARK}\n"
                         f"        with:{MARK}\n"
                         f"          node-version: lts/*{MARK}\n"
                         f"      - run: corepack enable{MARK}\n"
                         f'        working-directory: "app"{MARK}\n'
                         f"      - run: pnpm install --frozen-lockfile{MARK}\n"
                         f'        working-directory: "app"{MARK}\n'
                         f"      - run: corepack enable{MARK}\n"
                         f'        working-directory: "site"{MARK}\n'
                         f"      - run: yarn install --immutable{MARK}\n"
                         f'        working-directory: "site"{MARK}\n'
                         f"      - run: npm ci{MARK}\n"
                         f'        working-directory: "web"{MARK}\n')

    def test_check_tools_installed_unless_named(self):
        with mock.patch.object(vendor, "_local_version", {"mypy": "1.2", "ruff": "0.9.1"}.get):
            self.assertEqual(self.drafted({"a.py": ""}, checks=["ruff", "mypy"]),
                             f"      - run: pip install mypy==1.2{MARK}\n      - run: pip install ruff==0.9.1{MARK}\n")
            self.assertEqual(self.drafted({"requirements.txt": "ruff==1.0\n"}, checks=["ruff", "pyright"]),
                             f"      - run: pip install -r requirements.txt{MARK}\n"
                             "      # slop-dr: TODO install pyright at the version the baseline was made with: "
                             "pip install pyright==<version>\n")
        self.assertNotIn("pip install ruff", self.drafted({"uv.lock": '[[package]]\nname = "ruff"\n'}, checks=["ruff"]))

    def test_vendored_and_fixture_lockfiles_are_ignored(self):
        self.assertIn("add this repo's", self.drafted({"node_modules/x/package-lock.json": "{}",
                                                       "tests/fixtures/r/uv.lock": ""}))

    def test_existing_workflow_gets_no_drafted_steps(self):
        repo = repo_with()
        vendor.vendor(repo)
        before = (repo / WORKFLOW).read_text()
        (repo / "uv.lock").write_text("")
        vendor.vendor(repo)
        self.assertEqual((repo / WORKFLOW).read_text(), before)


if __name__ == "__main__":
    unittest.main()
