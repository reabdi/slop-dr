import json
import subprocess
import unittest

from slopdr import config
from slopdr.audit import run_audit
from tests.helpers import commit_all, fixture
from tests.test_tier import CONFIG, base_repo, change, git, line, run, stamp

LEVELS = ".slop-dr/levels.json"


def levels(**comps) -> str:
    """A levels.json body: each component's levels per layer (progress is not read by the tier)."""
    return json.dumps({"version": 1, "components": {
        name: {"levels": dict(zip("123", lv, strict=True)), "progress": {n: [0, 0] for n in "123"}}
        for name, lv in comps.items()}})


class LevelsFileTest(unittest.TestCase):
    def test_written_with_audit_levels_and_progress(self):
        repo = fixture("py_repo")
        result = run_audit(repo)
        text = (repo / LEVELS).read_text()
        want = {"version": 1, "components": {c["name"]: {"levels": c["levels"], "progress": c["progress"]}
                                             for c in result["components"]}}
        self.assertEqual(text, json.dumps(want, sort_keys=True, indent=2) + "\n")

    def test_unchanged_content_is_not_rewritten(self):
        repo = fixture("py_repo")
        run_audit(repo)
        path = repo / LEVELS
        before = path.stat().st_mtime_ns
        path.chmod(0o444)  # a rewrite would now fail
        try:
            run_audit(repo)
        finally:
            path.chmod(0o644)
        self.assertEqual(path.stat().st_mtime_ns, before)

    def test_not_git_ignored_and_status_clean_after_commit(self):
        repo = fixture("py_repo")
        run_audit(repo)
        self.assertNotIn("levels.json", (repo / ".slop-dr/.gitignore").read_text())
        p = subprocess.run(["git", "check-ignore", "-q", LEVELS], cwd=repo, check=False)
        self.assertEqual(p.returncode, 1)
        commit_all(repo, "audit")
        run_audit(repo)
        self.assertEqual(git(repo, "status", "--porcelain"), "")


class TierLevelsTest(unittest.TestCase):
    def judge(self, base_levels, tier=None, touch="core/a.py", head_levels=None):
        files = {"README": "x\n"}
        if base_levels is not None:
            files[LEVELS] = base_levels
        comps = [{"name": "core", "paths": ["core/**"], "sensitive": False},
                 {"name": "web", "paths": ["web/**"], "sensitive": False}]
        repo = base_repo(files, components=comps, **({"tier": tier} if tier else {}))
        change(repo, {touch: "1\n", **({LEVELS: head_levels} if head_levels else {})})
        stamp(repo)
        return run(repo)

    def test_good_levels_would_be_zero(self):
        p = self.judge(levels(core=[2, 3, 2]))
        self.assertEqual(line(p.stdout, "would be 0"), "would be 0: yes")

    def test_layer_below_min_level_blocks(self):
        p = self.judge(levels(core=[2, 1, 2]))
        self.assertEqual(line(p.stdout, "would be 0"), "would be 0: no (component below level 2 (core))")
        self.assertEqual(line(p.stdout, "slop-dr tier"), "slop-dr tier: 1 (observe)")

    def test_min_level_from_base_config(self):
        p = self.judge(levels(core=[1, 1, 1]), tier={"min_level": 1})
        self.assertEqual(line(p.stdout, "would be 0"), "would be 0: yes")
        p = self.judge(levels(core=[2, 2, 2]), tier={"min_level": 3})
        self.assertEqual(line(p.stdout, "would be 0"), "would be 0: no (component below level 3 (core))")

    def test_null_layer_is_ignored(self):
        p = self.judge(levels(core=[2, 2, None]))
        self.assertEqual(line(p.stdout, "would be 0"), "would be 0: yes")

    def test_missing_file_is_unknown(self):
        p = self.judge(None)
        self.assertEqual(line(p.stdout, "would be 0"), "would be 0: no (levels unknown (core))")

    def test_missing_component_is_unknown(self):
        p = self.judge(levels(web=[3, 3, 3]))
        self.assertEqual(line(p.stdout, "would be 0"), "would be 0: no (levels unknown (core))")

    def test_untouched_component_levels_do_not_matter(self):
        p = self.judge(levels(core=[2, 2, 2], web=[0, 0, 0]))
        self.assertEqual(line(p.stdout, "would be 0"), "would be 0: yes")

    def test_read_from_base_not_head(self):
        p = self.judge(levels(core=[0, 0, 0]), head_levels=levels(core=[3, 3, 3]))
        self.assertIn("component below level 2", line(p.stdout, "would be 0"))
        p = self.judge(None, head_levels=levels(core=[3, 3, 3]))
        self.assertIn("levels unknown", line(p.stdout, "would be 0"))

    def test_bad_levels_file_is_unknown(self):
        for bad in ("{", "[]", json.dumps({"components": {"core": {"levels": [2]}}})):
            p = self.judge(bad)
            self.assertEqual(line(p.stdout, "would be 0"), "would be 0: no (levels unknown (core))", bad)

    def test_bad_min_level_is_an_error(self):
        for bad in (-1, 4, 1.5, True, "2"):
            repo = base_repo(tier={"min_level": bad})
            change(repo, {"a.py": "1\n"})
            p = run(repo)
            self.assertEqual(p.returncode, 2, bad)
            self.assertIn("min_level", p.stderr)


class ConfigTest(unittest.TestCase):
    def load(self, **extra):
        repo = base_repo()
        (repo / CONFIG).parent.mkdir(parents=True, exist_ok=True)
        (repo / CONFIG).write_text(json.dumps({"version": 1, "components": [], **extra}))
        return config.load_config(repo)

    def test_defaults(self):
        cfg = self.load()
        self.assertEqual(cfg["tier"]["min_level"], 2)
        self.assertEqual(cfg["garden"], {"instruction_line_budget": 200})

    def test_values_kept(self):
        cfg = self.load(tier={"min_level": 0}, garden={"instruction_line_budget": 50})
        self.assertEqual((cfg["tier"]["min_level"], cfg["garden"]["instruction_line_budget"]), (0, 50))

    def test_bad_min_level(self):
        for bad in (-1, 4, 2.0, True, None):
            with self.assertRaisesRegex(config.ConfigError, "tier.min_level"):
                self.load(tier={"min_level": bad})

    def test_bad_garden(self):
        for bad in ([], {"instruction_line_budget": 0}, {"instruction_line_budget": True},
                    {"instruction_line_budget": "9"}):
            with self.assertRaisesRegex(config.ConfigError, "garden"):
                self.load(garden=bad)

    def test_unknown_garden_key_is_named(self):
        with self.assertRaisesRegex(config.ConfigError, '"budget"'):
            self.load(garden={"budget": 3})

    def test_drafted_config_has_no_garden_block(self):
        self.assertNotIn("garden", config.draft_config([]))


if __name__ == "__main__":
    unittest.main()
