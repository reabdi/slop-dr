"""facts["config_unknown"] makes a config check unknown, never a pass."""
import json
import unittest

from tests.test_runners_tools import checks_of, ci, run

CONVENTIONS = ("export const conventions = defineConventions([\n"
               "  { name: 'no-bare-zod', mustNot: { importValuesFrom: 'zod' } },\n])\n")


class KonsistentCheckTest(unittest.TestCase):
    def check(self, workflow):
        files = {"package.json": json.dumps({"name": "root", "scripts": {
                     "konsistent:check": "konsistent --config-path .github/konsistent.json"}}),
                 ".github/konsistent.json": json.dumps({"conventionSources": {"acme": "acme-conventions"},
                                                        "conventions": [{"name": "c", "paths": ["packages/*/src/**"],
                                                                         "must": [{"use": "acme/no-bare-zod"}]}]}),
                 "tools/conventions/package.json": json.dumps({"name": "acme-conventions"}),
                 "tools/conventions/src/index.ts": CONVENTIONS, "packages/p/src/a.ts": "x\n",
                 ".github/workflows/ci.yml": ci(workflow)}
        got = run(files, [{"name": "p", "paths": ["packages/p/**"], "stack": "typescript"}])
        return checks_of(got, "p")["l1.banned_api_list"]["result"]

    def test_run_in_ci_passes(self):
        self.assertEqual(self.check("pnpm konsistent:check"), "pass")

    def test_not_run_in_ci_is_unknown(self):
        self.assertEqual(self.check("pnpm test"), "unknown")


if __name__ == "__main__":
    unittest.main()
