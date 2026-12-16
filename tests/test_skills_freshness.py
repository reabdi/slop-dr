"""The UI freshness check and the map-level unreachable list, as the skills and scaffolds describe them."""
import unittest
from pathlib import Path

from slopdr.adapters import ADAPTERS_ROOT, load_component_adapters
from slopdr.maps import parse_map

UI = ADAPTERS_ROOT / "components" / "ui"
AP = ADAPTERS_ROOT / "components" / "agent-pipeline"
PROVE = Path("skills/prove/SKILL.md")
VERIFY_INIT = Path("skills/verify-init/SKILL.md")


class FreshnessTextTest(unittest.TestCase):
    def test_stale_doctor_is_a_readiness_failure_everywhere(self):
        for path in [UI / "templates" / "SKILL.md", UI / "scaffold.md", UI / "prove.md", PROVE, VERIFY_INIT]:
            with self.subTest(path=path):
                self.assertIn("freshness: STALE", path.read_text())
        for path in [UI / "templates" / "SKILL.md", UI / "prove.md", PROVE]:
            with self.subTest(path=path):
                text = " ".join(path.read_text().split())
                self.assertTrue("or removing the `freshness` setting" in text or "or remove the `freshness` setting" in text)

    def test_ui_scaffold_chooses_a_freshness_mode(self):
        text = " ".join((UI / "scaffold.md").read_text().split())
        for needle in ['{"mode": "watch"}', '"mode": "stamp"', '"sources": ["web/src"]',
                       "touch .slop-dr/evidence/.app-started && <start command>",
                       "freshness: fresh (the page is read from disk)",
                       "freshness: not checked (declared: the app rebuilds on change)"]:
            self.assertIn(needle, text)


class UnreachableTextTest(unittest.TestCase):
    def test_skill_template_has_no_free_text_unreachable_section(self):
        for path in [UI / "templates" / "SKILL.md", UI / "scaffold.md", UI / "prove.md"]:
            with self.subTest(path=path):
                self.assertNotIn("What cannot be reached", path.read_text())

    def test_scaffolds_declare_unreachable_in_the_map(self):
        for path in [UI / "scaffold.md", AP / "scaffold.md"]:
            with self.subTest(path=path):
                text = " ".join(path.read_text().split())
                for needle in ["unreachable: []", "needs_backend", "driver_limit", "out_of_scope", "other",
                               "Keep the list current", "the share of mapped behaviours that can be"]:
                    self.assertIn(needle, text)

    def test_prove_records_declared_entries_without_driving_and_declares_new_ones(self):
        for path in [UI / "prove.md", AP / "prove.md", PROVE]:
            with self.subTest(path=path):
                text = " ".join(path.read_text().split())
                self.assertIn("under `unreachable`", text)
                self.assertRegex(text, r"without (driving|attempting|trying to exercise) it")
                self.assertIn("unless this machine does have what it needs", text)
                self.assertIn("in the same change", text)


class MapTemplateTest(unittest.TestCase):
    def check(self, kind: str, template: str, entry_placeholder: str):
        headings = load_component_adapters()[kind].meta["map_headings"]
        text = (ADAPTERS_ROOT / "components" / kind / "templates" / template).read_text()
        unused = parse_map(text, template, headings)
        self.assertEqual(unused.errors, ())
        self.assertEqual(unused.unreachable, {})
        filled = text.replace(entry_placeholder, "pair-device").replace(
            "unreachable: []", "unreachable:\n  - pair-device: needs_hardware")
        used = parse_map(filled, template, headings)
        self.assertEqual(used.errors, ())
        self.assertEqual(used.unreachable, {"pair-device": "needs_hardware"})

    def test_ui_map_template(self):
        self.check("ui", "feature-map.md", "{{entry-name}}")

    def test_agent_pipeline_map_template(self):
        self.check("agent-pipeline", "criteria-map.md", "{{criterion id}}")


if __name__ == "__main__":
    unittest.main()
