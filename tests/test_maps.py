import unittest

from slopdr import maps
from tests.helpers import make_repo

HEADINGS = ["Sub-features", "How to get to it", "Driving it", "Gotchas"]
GOOD = '---\npaths:\n  - "web/src/sessions/**"\n---\n# Sessions\n\n## Sub-features\n- session-rename: rename it\n- session-pin\n\n## How to get to it (user POV)\nx\n\n## Driving it with control\nx\n\n## Gotchas\nx\n'


class TestMaps(unittest.TestCase):
    def test_parse_good_map(self):
        m = maps.parse_map(GOOD, "a.md", HEADINGS)
        self.assertEqual(m.errors, ())
        self.assertEqual(m.paths, ("web/src/sessions/**",))
        self.assertEqual(m.entries, ("session-rename", "session-pin"))

    def test_comment_line_inside_paths_keeps_the_list_going(self):
        text = GOOD.replace('  - "web/src/sessions/**"\n',
                            '  - "web/src/sessions/**"\n  # the pin flow lives elsewhere\n# top-level too\n  - "web/src/pins/**"\n')
        m = maps.parse_map(text, "a.md", HEADINGS)
        self.assertEqual(m.errors, ())
        self.assertEqual(m.paths, ("web/src/sessions/**", "web/src/pins/**"))

    def test_missing_heading_is_named(self):
        m = maps.parse_map(GOOD.replace("## Gotchas\nx\n", ""), "a.md", HEADINGS)
        self.assertEqual(len(m.errors), 1)
        self.assertIn("Gotchas", m.errors[0])

    def test_headings_out_of_order(self):
        text = GOOD.replace("## How to get to it (user POV)\nx\n\n## Driving it with control\nx\n",
                            "## Driving it with control\nx\n\n## How to get to it (user POV)\nx\n")
        m = maps.parse_map(text, "a.md", HEADINGS)
        self.assertTrue(any("order" in e for e in m.errors), m.errors)

    def test_no_frontmatter(self):
        m = maps.parse_map(GOOD.split("---\n", 2)[2], "a.md", HEADINGS)
        self.assertTrue(any("frontmatter" in e for e in m.errors), m.errors)

    def test_empty_paths(self):
        m = maps.parse_map(GOOD.replace('  - "web/src/sessions/**"\n', ""), "a.md", HEADINGS)
        self.assertTrue(any("paths" in e for e in m.errors), m.errors)

    def test_no_entries(self):
        text = GOOD.replace("- session-rename: rename it\n- session-pin\n", "nothing listed\n")
        m = maps.parse_map(text, "a.md", HEADINGS)
        self.assertTrue(any("entries" in e for e in m.errors), m.errors)

    def test_fenced_block_is_ignored(self):
        fence = "```\n## Not a heading\n- not-an-entry\n```\n"
        m = maps.parse_map(GOOD.replace("## Driving it with control\nx\n", "## Driving it with control\n" + fence),
                           "a.md", HEADINGS)
        self.assertEqual(m.errors, ())
        self.assertNotIn("Not a heading", m.headings)
        self.assertEqual(m.entries, ("session-rename", "session-pin"))
        tilde = "~~~\n- not-an-entry\n~~~\n"
        m = maps.parse_map(GOOD.replace("- session-pin\n", "- session-pin\n" + tilde), "a.md", HEADINGS)
        self.assertEqual(m.entries, ("session-rename", "session-pin"))

    def test_unreachable_block(self):
        text = GOOD.replace("---\n#", "unreachable:\n  - session-pin: needs_hardware\n  - \"session-rename\": other\n---\n#")
        m = maps.parse_map(text, "a.md", HEADINGS)
        self.assertEqual(m.errors, ())
        self.assertEqual(m.paths, ("web/src/sessions/**",))
        self.assertEqual(m.unreachable, {"session-pin": "needs_hardware", "session-rename": "other"})
        self.assertEqual(maps.parse_map(GOOD, "a.md", HEADINGS).unreachable, {})
        for empty in ("unreachable:\n", "unreachable: []\n"):
            m = maps.parse_map(GOOD.replace("---\n#", empty + "---\n#"), "a.md", HEADINGS)
            self.assertEqual((m.errors, m.unreachable), ((), {}))
        # before paths, too
        m = maps.parse_map(GOOD.replace("---\npaths:", "---\nunreachable:\n  - session-pin: driver_limit\npaths:", 1),
                           "a.md", HEADINGS)
        self.assertEqual((m.errors, m.paths, m.unreachable),
                         ((), ("web/src/sessions/**",), {"session-pin": "driver_limit"}))

    def test_unreachable_errors(self):
        for item, needle in (("nowhere: needs_backend", '"nowhere" is not an entry'),
                             ("session-pin: broken", 'unknown reason code "broken"'),
                             ("session-pin", "<entry name>: <reason code>")):
            m = maps.parse_map(GOOD.replace("---\n#", f"unreachable:\n  - {item}\n---\n#"), "a.md", HEADINGS)
            self.assertEqual(len(m.errors), 1, m.errors)
            self.assertIn(needle, m.errors[0])

    def test_load_maps_skips_readme(self):
        refs = ".claude/skills/verify-web/references"
        files = [f"{refs}/README.md", f"{refs}/a.md"]
        repo = make_repo({f: GOOD for f in files}, git=False)
        got = maps.load_maps(repo, files, {"name": "web", "paths": ["web/**"]}, HEADINGS)
        self.assertEqual([m.file for m in got], [f"{refs}/a.md"])

    def test_coverage(self):
        files = ["web/src/sessions/list.ts", "web/src/sessions/item.ts", "web/README.md", "web/src/sessions/x.css"]
        comp = {"name": "web", "paths": ["web/**"]}
        m = maps.parse_map(GOOD, "a.md", HEADINGS)
        self.assertEqual(maps.coverage(files, comp, ["*.ts"], [m]),
                         {"files": 2, "matched": 2, "uncovered_files": [], "excluded": 0})

    def test_coverage_is_per_file_not_per_area(self):
        # the trial's shape: a flat folder of 27 source files, maps matching 6 of them
        files = [f"web/src/f{i:02}.ts" for i in range(27)]
        six = "".join(f'  - "{f}"\n' for f in files[:6])
        m = maps.parse_map(GOOD.replace('  - "web/src/sessions/**"\n', six), "a.md", HEADINGS)
        self.assertEqual(m.errors, ())
        got = maps.coverage(list(reversed(files)), {"name": "web", "paths": ["web/**"]}, ["*.ts"], [m])
        self.assertEqual(got, {"files": 27, "matched": 6, "uncovered_files": files[6:], "excluded": 0})

    def test_coverage_dir_glob_covers_all(self):
        files = [f"web/src/f{i:02}.ts" for i in range(27)]
        m = maps.parse_map(GOOD.replace('"web/src/sessions/**"', '"web/src/**"'), "a.md", HEADINGS)
        got = maps.coverage(files, {"name": "web", "paths": ["web/**"]}, ["*.ts"], [m])
        self.assertEqual(got, {"files": 27, "matched": 27, "uncovered_files": [], "excluded": 0})

    def test_coverage_exclude_not_counted(self):
        files = ["web/src/sessions/list.ts", "web/server/api.ts", "web/server/db.ts", "web/README.md"]
        comp = {"name": "web", "paths": ["web/**"]}
        m = maps.parse_map(GOOD, "a.md", HEADINGS)
        got = maps.coverage(files, comp, ["*.ts"], [m], exclude=["web/server/**"])
        self.assertEqual(got, {"files": 1, "matched": 1, "uncovered_files": [], "excluded": 2})

    def test_malformed_map_covers_nothing(self):
        files = ["web/src/sessions/list.ts"]
        comp = {"name": "web", "paths": ["web/**"]}
        m = maps.parse_map(GOOD.replace("## Gotchas\nx\n", ""), "a.md", HEADINGS)
        self.assertNotEqual(m.errors, ())
        self.assertEqual(maps.coverage(files, comp, ["*.ts"], [m]),
                         {"files": 1, "matched": 0, "uncovered_files": ["web/src/sessions/list.ts"], "excluded": 0})

    def test_maps_for_reports_unmapped(self):
        got = maps.maps_for(["web/src/sessions/list.ts", "web/src/other/z.ts"], [maps.parse_map(GOOD, "a.md", HEADINGS)])
        self.assertEqual(got, {"matched": {"a.md": ["web/src/sessions/list.ts"]}, "unmapped": ["web/src/other/z.ts"]})


if __name__ == "__main__":
    unittest.main()
