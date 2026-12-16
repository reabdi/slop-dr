"""Core rules (honest kinds keep the test check, symlinked manifests, type tests)."""
import json
import os
import unittest

from slopdr import audit, config
from tests.helpers import make_repo

PY = {"pyproject.toml": "[project]\nname = 'a'\n", "lib/a.py": "x = 1\n", "tests/test_a.py": "def test(): pass\n"}
CI = "on: [push, pull_request]\njobs:\n  j:\n    runs-on: x\n    steps:\n      - run: {}\n"


def comp_checks(files, kind):
    files = {**files, ".slop-dr/config.json": json.dumps({"version": 1, "components": [
        {"name": "lib", "kind": kind, "stack": "python", "paths": ["**"]}]})}
    comp = audit.run_audit(make_repo(files), write=False)["components"][0]
    return {c["id"]: c for c in comp["checks"]}, comp


class HonestKindTest(unittest.TestCase):
    """C1: an honest kind with no verification adapter keeps l3.verify_in_ci, judged by the test gate."""

    def test_tests_run_in_ci_pass_for_every_honest_kind(self):
        for kind in ("library", "native-app"):
            ids, comp = comp_checks({**PY, ".github/workflows/ci.yml": CI.format("pytest")}, kind)
            self.assertEqual(ids["l3.verify_in_ci"]["result"], "pass", kind)
            self.assertIn("existing test suite", ids["l3.verify_in_ci"]["detail"])
            self.assertEqual(ids["l3.kind_set"]["result"], "pass", kind)
            for cid in ("l3.doctor_command", "l3.verify_skill_present", "l3.maps_wellformed",
                        "l3.maps_cover_paths"):
                self.assertEqual((ids[cid]["result"], ids[cid]["detail"]),
                                 ("na", f"no verification adapter for kind '{kind}' yet"), (kind, cid))
            # the one scored check passes, so the layer reaches its top level (as any layer whose other rungs are na)
            self.assertEqual(comp["levels"]["3"], 3)

    def test_no_tests_in_ci_fail_like_unclassified_with_a_test_remedy(self):
        ids, _ = comp_checks({**PY, ".github/workflows/ci.yml": CI.format("echo hi")}, "library")
        self.assertEqual(ids["l3.verify_in_ci"]["result"], "fail")
        self.assertEqual(ids["l3.verify_in_ci"]["detail"], "no CI workflow for this component runs its test suite")
        self.assertEqual(ids["l3.verify_in_ci"]["remedy"], "Run this component's test suite in a CI workflow.")
        unclassified, _ = comp_checks({**PY, ".github/workflows/ci.yml": CI.format("echo hi")}, "unclassified")
        self.assertEqual(unclassified["l3.verify_in_ci"]["result"], "fail")


class SymlinkedManifestTest(unittest.TestCase):
    @unittest.skipIf(os.name == "nt", "symlinks")
    def test_a_symlinked_manifest_seeds_no_component(self):
        repo = make_repo({"pyproject.toml": "[project]\nname = 'a'\n", **{f"app/f{i}.py": "x\n" for i in range(5)},
                          "requirements/base.txt": "x\n", "requirements/tools.py": "x\n"})
        (repo / "requirements/pyproject.toml").symlink_to("../pyproject.toml")
        audit.run_audit(repo)
        comps = {c["name"] for c in config.load_config(repo)["components"]}
        self.assertEqual(comps, {"root"})


class TypeTestSuppressionsTest(unittest.TestCase):
    """C3: `@ts-expect-error` in a type test is the test's assertion, not a suppression."""

    def test_type_test_files_are_not_counted(self):
        e = "// @ts-expect-error\nconst x: number = 'a'\n"
        files = {"package.json": "{}", "src/a.ts": e, "src/a.test-d.ts": e, "src/b.test-d.tsx": e,
                 "packages-private/dts-test/x.ts": e,
                 "src/__tests__/types.ts": "import { expectTypeOf } from 'vitest'\n" + e,
                 "src/__tests__/a.spec.ts": "test('a', () => {\n" + e + "})\n"}
        r = audit.run_audit(make_repo(files), write=False)
        # counted: the source file and the runtime test
        self.assertEqual(r["metrics"]["suppressions"], 2)
        self.assertTrue(audit.type_test("x/y.test-d.mts", ""))
        self.assertFalse(audit.type_test("src/__tests__/a.ts", "it('x', () => { expectTypeOf(1) })"))


if __name__ == "__main__":
    unittest.main()
