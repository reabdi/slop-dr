"""Findings (invented repos only)."""
import json
import unittest

from slopdr import audit
from tests.helpers import make_repo

EXPECT_ERROR = "// @ts-" + "expect-error"  # built, so the repo's own suppression scan does not count them
DISABLE = "// eslint-" + "disable-next-line"


def suppressions(files):
    found = [f for f in audit.run_audit(make_repo(files), write=False)["findings"] if f["kind"] == "suppressions"]
    return found[0]["text"] if found else None


def ci(*runs):
    return "on: [pull_request]\njobs:\n  t:\n    runs-on: x\n    steps:\n" + "".join(f"      - run: {r}\n" for r in runs)


ERRORS = "".join(f"{EXPECT_ERROR}\nconst b{i}: number = 'x';\n" for i in range(3))
TS = {"package.json": json.dumps({"name": "x", "scripts": {"type": "tsc --noEmit"}}),
      "tsconfig.json": json.dumps({"compilerOptions": {"strict": True}, "include": ["src"]}),
      "src/a.ts": ERRORS, "other/b.ts": ERRORS, ".github/workflows/ci.yml": ci("npx tsc --noEmit")}


class StaleTsExpectErrorNoteTest(unittest.TestCase):
    def test_note_holds_for_checked_files(self):
        text = suppressions({**TS, "other/b.ts": "export const b = 1;\n"})
        self.assertIn("stale ts-expect-error comments already fail CI (tsc)", text)
        self.assertNotIn("except", text)

    def test_note_names_the_files_no_tsc_run_checks(self):
        self.assertIn("already fail CI (tsc) except in other/b.ts, which no CI tsc run checks", suppressions(TS))

    def test_no_note_when_ci_runs_no_tsc(self):
        # tsdown --dts is the type gate CI runs; it is no tsc run over the test files
        files = {**TS, "other/b.ts": "export const b = 1;\n", ".github/workflows/ci.yml": ci(
            "npx tsdown src/index.ts --dts")}
        text = suppressions(files)
        self.assertNotIn("already fail CI (tsc)", text)
        self.assertIn("no CI tsc run checks src/a.ts", text)

    def test_runner_never_counts_as_checking(self):
        # `lerna run` may run tsc, which this scan cannot follow: no claim either way
        files = {**TS, "src/a.ts": "export const a = 1;\n",
                 ".github/workflows/ci.yml": ci("npx tsc --noEmit", "npx lerna run test")}
        self.assertNotIn("ts-expect-error", suppressions(files))
        files = {**files, "src/a.ts": ERRORS}
        self.assertIn("already fail CI (tsc) except in other/b.ts, where the audit sees no CI tsc run",
                      suppressions(files))

    def test_no_note_without_ts_expect_error_comments(self):
        # its hot spot holds other comments only
        files = {**TS, "src/a.ts": "".join(f"{DISABLE}\nconst a{i} = 1;\n" for i in range(3)),
                 "other/b.ts": "export const b = 1;\n"}
        self.assertNotIn("ts-expect-error", suppressions(files))


NOCHECK, BARE = "// @ts-" + "nocheck", "/* eslint-" + "disable */"


WIDE = {"package.json": json.dumps({"name": "x"}), "src/many.ts": ERRORS + ERRORS,
        "src/page.tsx": f"{BARE}\n{NOCHECK}\nexport const p = 1;\n"}


class WholeFileDisableTest(unittest.TestCase):  # calcom starter kit

    def test_whole_file_disable_leads(self):
        found = [f for f in audit.run_audit(make_repo(WIDE), write=False)["findings"] if f["kind"] == "suppressions"]
        self.assertEqual(found[0]["evidence"], "src/page.tsx")
        self.assertIn("whole-file disables in src/page.tsx (@ts-nocheck, eslint-disable); most in src/many.ts (6)",
                      found[0]["text"])
        self.assertIn("a whole-file disable in this file", found[0]["headline"])

    def test_one_whole_file_disable_is_a_finding(self):
        self.assertIn("whole-file disables in src/page.tsx (@ts-nocheck)",
                      suppressions({"package.json": "{}", "src/page.tsx": f"{NOCHECK}\nexport const p = 1;\n"}))

    def test_disable_naming_a_rule_or_generated_file_does_not_lead(self):
        files = {**WIDE, "src/page.tsx": "/* eslint-" + "disable no-console */\nexport const p = 1;\n",
                 "src/__generated/sdk.ts": f"{NOCHECK} generated file\nexport const s = 1;\n"}
        self.assertNotIn("whole-file", suppressions(files))


class GoBannedApiTextTest(unittest.TestCase):
    def test_go_texts_name_forbidigo_and_depguard(self):
        result = audit.run_audit(make_repo({"go.mod": "module x\n", "main.go": "package main\n"}), write=False)
        checks = {k["id"]: k for k in result["components"][0]["checks"]}
        self.assertIn("forbidigo `forbid` or depguard `deny`", checks["l1.banned_api_list"]["detail"])
        self.assertIn("forbidigo `forbid` or depguard `deny`", checks["l1.banned_api_list"]["remedy"])
        boundary = checks["l1.boundaries_declared"]
        self.assertEqual(boundary["result"], "na")
        self.assertIn("only as a depguard `deny` of the module's own packages", boundary["detail"])
        self.assertNotIn("cannot detect", boundary["detail"])


class DryRunNextStepsOnceTest(unittest.TestCase):
    def test_next_steps_printed_once(self):
        md = audit.dry_run(make_repo({"go.mod": "module x\n", "main.go": "package main\n"}), full=True)
        self.assertEqual(md.count("Next steps"), 1, md)
        self.assertIn(f"## {audit.LEVEL_STEPS}\n\n- root layer 1 -> level 1: l1.banned_api_list", md)


def lib(exports=True, **extra):
    core = {"name": "@x/core", **({"exports": {".": "./src/index.ts"}} if exports else {})}
    return {"package.json": json.dumps({"name": "root", "private": True, "workspaces": ["packages/*"]}),
            "packages/core/package.json": json.dumps(core), "packages/core/src/index.ts": "export const c = 1;\n",
            "packages/next/package.json": json.dumps({"name": "@x/next", "dependencies": {"@x/core": "workspace:*"}}),
            "packages/next/src/index.ts": "import { c } from '@x/core';\nexport const n = c;\n", **extra}


class BoundedLibraryTest(unittest.TestCase):
    def finding(self, files):
        result = audit.run_audit(make_repo(files), write=False)
        found = [f for f in result["findings"] if f["kind"] == "no_boundaries"]
        return found[0], [f for _, f in audit._ranked(result)]

    def test_exports_maps_follow_the_gaps(self):
        f, ranked = self.finding(lib())
        self.assertTrue(f.get("informational"))
        self.assertIn("list their entry points in `exports` maps", f["text"])
        self.assertIsNot(ranked[0], f)

    def test_no_exports_map_or_hoisted_still_leads(self):
        self.assertFalse(self.finding(lib(exports=False))[0].get("informational"))
        # a hoisted node_modules lets a package import what it never declares
        self.assertFalse(self.finding(lib(**{".npmrc": "node-linker=hoisted\n"}))[0].get("informational"))
        # a larger workspace's reviewer acts on it
        more = {f"packages/p{i}/{n}": json.dumps({"name": f"@x/p{i}"}) if n == "package.json" else "export const p = 1;\n"
                for i in range(3) for n in ("package.json", "src/index.ts")}
        self.assertFalse(self.finding(lib(**more))[0].get("informational"))


if __name__ == "__main__":
    unittest.main()
