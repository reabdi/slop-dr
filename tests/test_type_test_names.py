"""Which file names count as type tests (their @ts-expect-error lines are assertions, not suppressions)."""
import unittest

from slopdr.audit import TYPE_TEST_FILE


class TypeTestNameTest(unittest.TestCase):
    def test_type_test_names(self):
        for name in ("tests/types.test.tsx", "tests/middlewareTypes.test.tsx", "src/x.test-d.ts",
                     "tests/Types.test.ts", "tests/api-types.test.ts"):
            self.assertRegex(name, TYPE_TEST_FILE)

    def test_a_word_ending_in_type_is_not_one(self):
        for name in ("src/prototype.test.ts", "src/archetype.test.js", "src/genotypes.test.ts"):
            self.assertNotRegex(name, TYPE_TEST_FILE)


if __name__ == "__main__":
    unittest.main()
