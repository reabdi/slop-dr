"""A test file named only for dependencies is a boundary check only when it
asserts a forbidden edge over the imports it reads (a driver-dependencies.test.ts that checks metadata)."""
import unittest

from slopdr import audit
from tests.helpers import make_repo
from tests.test_0230_findings import RULE_REPO, RULE_TEST, check

METADATA_TEST = """import { describe, expect, it } from 'vitest';
import { readFileSync, readdirSync } from 'node:fs';
import { declared } from '../console/a';
const files = readdirSync('console');
const found = files.flatMap((f) => [...readFileSync(f, 'utf8').matchAll(/import\\("([^"]+)"/g)].map((m) => m[1]));
describe('console dependencies', () => {
  it('declares what it loads', () => { expect(declared).toMatchObject(found); });
});
"""


def boundaries(name, body):
    files = {k: v for k, v in RULE_REPO.items() if k != "tests/console-imports.test.ts"}
    return check(audit.run_audit(make_repo({**files, name: body}), write=False), "l1.boundaries_declared")


class DependencyNamedTest(unittest.TestCase):
    def test_a_dependency_metadata_test_is_no_boundary(self):
        got = boundaries("tests/console-dependencies.test.ts", METADATA_TEST)
        self.assertEqual(got["result"], "fail", got)

    def test_a_dependency_test_asserting_no_forbidden_import_is_one(self):
        got = boundaries("tests/console-dependencies.test.ts", RULE_TEST)
        self.assertEqual(got["result"], "pass", got)

    def test_an_imports_named_test_keeps_its_rule(self):
        got = boundaries("tests/console-imports.test.ts", METADATA_TEST)
        self.assertEqual(got["result"], "pass", got)


if __name__ == "__main__":
    unittest.main()
