"""l3.verify_in_ci for a component with no test files, and the remedy when the audit cannot tell."""
import json
import unittest

from slopdr import audit
from tests.helpers import make_repo

WF = "on: [push, pull_request]\njobs:\n  t:\n    runs-on: x\n    steps:\n      - run: ./build.sh\n"


def verify(files, kind="library"):
    cfg = {"version": 1, "reviewed": True,
           "components": [{"name": "web", "stack": "typescript", "paths": ["**"], "kind": kind}]}
    result = audit.run_audit(make_repo({**files, ".slop-dr/config.json": json.dumps(cfg)}), write=False)
    return next(k for k in result["components"][0]["checks"] if k["id"] == "l3.verify_in_ci")


class NoTestFilesTest(unittest.TestCase):
    def test_a_typescript_component_with_no_test_files_is_na(self):
        k = verify({"package.json": "{}", "src/a.ts": "export const a = 1\n",
                    ".github/workflows/ci.yml": WF.replace("./build.sh", "npx tsc")}, kind="unclassified")
        self.assertEqual((k["result"], k["detail"]), ("na", "the component has no test files"))

    def test_a_component_with_test_files_is_still_judged(self):
        k = verify({"package.json": "{}", "src/a.ts": "export const a = 1\n", "src/a.test.ts": "x\n",
                    ".github/workflows/ci.yml": WF.replace("./build.sh", "npx tsc")}, kind="unclassified")
        self.assertNotEqual(k["result"], "na")

    def test_an_unknown_verify_points_to_a_declaration(self):
        k = verify({"package.json": "{}", "src/a.ts": "export const a = 1\n", "src/a.test.ts": "x\n",
                    "build.sh": "#!/bin/sh\nsome-tool run\n", ".github/workflows/ci.yml": WF}, kind="unclassified")
        self.assertEqual(k["result"], "unknown", k)
        self.assertIn("\"declared\"", k["remedy"])



class AdapterKindTest(unittest.TestCase):
    def test_a_kind_with_a_verification_adapter_is_never_unknown_for_unread_ci(self):
        # for ui (and agent-pipeline) l3.verify_in_ci asks whether CI runs verify.py, which the audit always reads
        k = verify({"package.json": "{}", "src/a.ts": "export const a = 1\n", "src/a.test.ts": "x\n",
                    "build.sh": "#!/bin/sh\nsome-tool run\n", ".github/workflows/ci.yml": WF}, kind="ui")
        self.assertEqual(k["result"], "fail", k)



class HonestNoTestsTest(unittest.TestCase):
    def test_an_honest_kind_with_nothing_to_test_has_no_layer_3_level(self):
        # l3.kind_set alone must not read as a full layer 3 for a component with no tests at all
        cfg = {"version": 1, "reviewed": True,
               "components": [{"name": "web", "stack": "typescript", "paths": ["**"], "kind": "library"}]}
        repo = make_repo({"package.json": "{}", "src/a.ts": "export const a = 1\n",
                          ".github/workflows/ci.yml": WF.replace("./build.sh", "npx tsc"),
                          ".slop-dr/config.json": json.dumps(cfg)})
        comp = audit.run_audit(repo, write=False)["components"][0]
        k = {c["id"]: c for c in comp["checks"]}
        self.assertEqual(k["l3.verify_in_ci"]["result"], "na")
        self.assertEqual(k["l3.kind_set"]["result"], "na")
        self.assertIsNone(comp["levels"]["3"])


if __name__ == "__main__":
    unittest.main()
