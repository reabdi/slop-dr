"""A headline line always exists, even when the core checks are unknown (invented results)."""
import unittest

from slopdr import audit
from tests.test_0220_p3 import RUN, _result


class HeadlineLineTest(unittest.TestCase):
    def test_unknown_core_checks_are_what_to_settle_first(self):
        unknown = {**RUN, "l2.linter_in_ci": "unknown", "l2.typechecker_in_ci": "unknown", "l3.verify_in_ci": "unknown"}
        lines = audit._headline(_result(unknown), None)
        # The settle line leads Could not tell; the headline says what the audit could read
        self.assertIn(audit.NOTHING_READ.format(n=3, s="s", are="are"), lines)
        self.assertEqual(audit._settle_line(_result(unknown)["components"]),
                         "Settle first: 3 lint, type or test checks the audit could not read.")
        self.assertNotIn(audit.WELL_GUARDED, lines)

    def test_no_pick_and_no_unknown_still_has_a_line(self):
        lines = audit._headline(_result({**RUN, "l2.linter_configured": "fail", "l2.linter_in_ci": "na"}), None)
        self.assertEqual(lines[2], audit.NO_FIRST)

    def test_existing_lines_unchanged(self):
        self.assertEqual(audit._headline(_result(RUN), None)[2], audit.WELL_GUARDED)
        lines = audit._headline(_result({**RUN, "l3.verify_in_ci": "unknown"}, ci=False), None)
        self.assertEqual(lines[2], audit.NO_CI)
        self.assertNotIn(audit.NO_FIRST, lines)


if __name__ == "__main__":
    unittest.main()
