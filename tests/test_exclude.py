"""The config's `exclude`: files it matches are out of scope for the audit, prove and garden."""
import contextlib
import io
import json
import subprocess
import unittest

from slopdr import audit, config, prove
from slopdr.__main__ import main
from tests.helpers import commit_all, make_repo

SUPPRESSED = "import os  # no" + "qa\n"  # split so this repo's own suppression scan does not count it


def cfg(**extra):
    return json.dumps({"version": 1, "reviewed": True, "components": [
        {"name": "app", "stack": "python", "paths": ["**"], "sensitive": False}], **extra})


class ConfigTest(unittest.TestCase):
    def test_defaults_to_empty(self):
        repo = make_repo({".slop-dr/config.json": cfg()}, git=False)
        self.assertEqual(config.load_config(repo)["exclude"], [])

    def test_must_be_a_list_of_non_empty_strings(self):
        for bad in ("vendor/**", [""], [1], {"a": 1}):
            repo = make_repo({".slop-dr/config.json": cfg(exclude=bad)}, git=False)
            with self.subTest(bad=bad), self.assertRaises(config.ConfigError) as ctx:
                config.load_config(repo)
            self.assertIn("exclude", str(ctx.exception))


class AuditTest(unittest.TestCase):
    def test_excluded_files_are_not_scanned_or_counted(self):
        repo = make_repo({".slop-dr/config.json": cfg(exclude=["third_party/**", "*_pb2.py"]),
                          "app/a.py": SUPPRESSED, "third_party/b.py": SUPPRESSED, "app/m_pb2.py": SUPPRESSED,
                          "third_party/c.rs": "x\n"})
        result = audit.run_audit(repo)
        self.assertEqual(result["metrics"]["suppressions"], 1)
        self.assertEqual(result["unsupported"], [])


class ProveTest(unittest.TestCase):
    def test_excluded_changed_files_are_dropped(self):
        repo = make_repo({".slop-dr/config.json": cfg(exclude=["data/**"]), "app/a.py": "x\n"})
        subprocess.run(["git", "-C", str(repo), "update-ref", "refs/remotes/origin/main", "HEAD"], check=True)
        subprocess.run(["git", "-C", str(repo), "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main"],
                       check=True)
        (repo / "app/a.py").write_text("y\n")
        (repo / "data").mkdir()
        (repo / "data/big.csv").write_text("1\n")
        commit_all(repo, "change")
        p = prove.plan(repo)
        self.assertEqual([(c["name"], c["changed"]) for c in p["components"]], [("app", ["app/a.py"])])
        self.assertEqual(p["unowned"], [])

    def test_exclude_never_hides_a_workflow_change(self):
        # Workflows run the guardrails, so a change to one is always in the plan, whatever exclude says.
        repo = make_repo({".slop-dr/config.json": cfg(exclude=[".github/**"]), "app/a.py": "x\n",
                          ".github/workflows/ci.yml": "on: [push]\n"})
        subprocess.run(["git", "-C", str(repo), "update-ref", "refs/remotes/origin/main", "HEAD"], check=True)
        subprocess.run(["git", "-C", str(repo), "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main"],
                       check=True)
        (repo / ".github/workflows/ci.yml").write_text("on: [pull_request]\n")
        commit_all(repo, "change")
        p = prove.plan(repo)
        planned = p["tooling"] + p["unowned"] + [f for c in p["components"] for f in c["changed"]]
        self.assertIn(".github/workflows/ci.yml", planned)


class GardenTest(unittest.TestCase):
    def test_excluded_instruction_files_are_not_read(self):
        repo = make_repo({".slop-dr/config.json": cfg(exclude=["vendor/**"]), "CLAUDE.md": "Never guess.\n",
                          "vendor/lib/CLAUDE.md": "Always vendor.\n"})
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            main(["garden", "--repo", str(repo), "--json"])
        ins = json.loads(out.getvalue())["instruction_files"]
        self.assertEqual((ins["files"], [c["file"] for c in ins["candidates"]]), (1, ["CLAUDE.md"]))


if __name__ == "__main__":
    unittest.main()
