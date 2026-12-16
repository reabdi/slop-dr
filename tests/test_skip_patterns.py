"""Test skips, expected failures, focused tests and retries as observed suppression patterns.
Each pattern is checked both per line (str) and as the scanner's whole-file bytes pre-check."""
import fnmatch
import json
import re
import unittest

from slopdr import adapters
from slopdr.check import scan_suppressions
from tests.helpers import make_repo

ALL = {p["name"]: p for a in adapters.load_adapters().values() for p in a.meta.get("suppressions", [])}
NEW = ["test-only-js", "test-retry-js", "test-retry-js-config", "test-retry-py", "test-retry-py-config",
       "test-skip-go", "test-skip-js", "test-skip-py", "test-skip-rs", "test-xfail-py"]

# name -> (file base name the strings sit in, lines that must match, lines that must not)
CASES = {
    "test-skip-py": ("test_a.py", [
        '@pytest.mark.skip(reason="x")', '@pytest.mark.skipif(sys.platform == "win32", reason="x")',
        'pytestmark = pytest.mark.skip', '    pytest.skip("no db", allow_module_level=True)',
        '@unittest.skip("x")', '@unittest.skipIf(True, "x")', '@unittest.skipUnless(HAS_X, "x")',
        '@skipIf(True, "x")', '        self.skipTest("x")', '    raise unittest.SkipTest("x")',
        '# pytest.skip("x") is a comment but still counts',
    ], [
        'skip = True', 'def skip_if_needed(): pass', 'pytest.mark.skip_slow', 'self.skip_test_data()',
        '@pytest.mark.skipped', 'unittest.skipper', 'skipTest = 1', 'from unittest import skip',
    ]),
    "test-xfail-py": ("test_a.py", [
        '@pytest.mark.xfail', '@pytest.mark.xfail(strict=True)', '    pytest.xfail("x")',
        '@unittest.expectedFailure', '@expectedFailure',
    ], [
        'xfail = 1', 'pytest.mark.xfailing', 'expectedFailures = []', 'def expectedFailure_helper(): pass',
    ]),
    "test-retry-py": ("test_a.py", [
        '@pytest.mark.flaky(reruns=2)', '@flaky(max_runs=3)', '@flaky', 'session.run("pytest", "--reruns", "2")',
    ], [
        'flaky = False', 'def flaky_network(): pass', '@flakyish', 'reruns = 3', '--rerunsx',
    ]),
    "test-retry-py-config": ("pyproject.toml", [
        'addopts = "--reruns 2"', 'addopts = --reruns=2 -q', 'reruns = 2', '  reruns=1',
    ], [
        'rerunsx = 2', 'no_reruns = 2', '# about retries', 'addopts = "-q"',
    ]),
    "test-skip-js": ("a.test.ts", [
        "it.skip('x', () => {})", "test.skip('x', async () => {})", "describe.skip('x', () => {})",
        "test.describe.skip('x', () => {})", "  test.skip(browserName === 'webkit', 'x')",
        "it.skipIf(isCI)('x', () => {})", "xit('x', () => {})", "xdescribe('x', () => {})",
        "xtest('x', () => {})", "test.fixme('x', async () => {})", "context.skip('x', () => {})",
    ], [
        "it.todo('x')", "const skip = 1", "audit.skip()", "maxit(1)", "obj.xit()", "it('skips', () => {})",
        "testskip(1)", "list.skip(2)",
    ]),
    "test-only-js": ("a.spec.js", [
        "it.only('x', () => {})", "test.only('x', () => {})", "describe.only('x', () => {})",
        "test.describe.only('x', () => {})", "fit('x', () => {})", "fdescribe('x', () => {})",
    ], [
        "filterOnly(x)", "Object.only(x)", "model.fit(x)", "outfit(x)", "readonly x: number", "const only = 1",
    ]),
    "test-retry-js": ("a.test.mts", [
        "jest.retryTimes(3)", "  this.retries(2)", "test.describe.configure({ retries: 2 })",
        "test.describe.configure({ mode: 'serial', retries: 1 })",
    ], [
        "const retries = 3", "fetch(url, { retries: 3 })", "retryTimes(3)", "self.retries(2)",
    ]),
    "test-retry-js-config": ("playwright.config.ts", [
        "  retries: process.env.CI ? 2 : 0,", "retry: 2", "    retries : 1",
    ], [
        "const maxRetries = 2", "// no retrying", "retryDelay: 100", "retriesLeft: 1",
    ]),
    "test-skip-rs": ("lib.rs", [
        "#[ignore]", '#[ignore = "slow"]', "    #[ignore]",
    ], [
        "#[ignored]", "// ignore this", "let ignore = 1;", "#[allow(dead_code)]",
    ]),
    "test-skip-go": ("a_test.go", [
        '\tt.Skip("x")', "\tt.SkipNow()", '\tb.Skip("x")', '\tt.Skipf("x %d", 1)', '\ttb.Skip("x")',
    ], [
        "\tt.Skipped()", "\tlist.Skip(1)", "\tst.Skip(1)", "// skip this", "\tt.Run(\"x\", f)",
    ]),
}

# name -> (base names it applies to, base names it must not apply to)
GLOBS = {
    "test-skip-py": (["test_a.py", "conftest.py"], ["a.ts", "pyproject.toml"]),
    "test-xfail-py": (["test_a.py"], ["a.ts"]),
    "test-retry-py": (["test_a.py", "noxfile.py"], ["pyproject.toml", "a.ts"]),
    "test-retry-py-config": (["pytest.ini", "pyproject.toml", "setup.cfg", "tox.ini"], ["a.py", "a.toml"]),
    "test-skip-js": (["a.ts", "a.tsx", "a.js", "a.jsx", "a.mjs", "a.cjs", "a.mts", "a.cts"], ["a.py", "a.json"]),
    "test-only-js": (["a.ts", "a.cts"], ["a.py"]),
    "test-retry-js": (["a.ts", "a.mjs"], ["a.py"]),
    "test-retry-js-config": (["playwright.config.ts", "vitest.config.mts", "jest.config.js", "cypress.config.ts"],
                             ["a.ts", "config.ts", "vite.config.ts"]),
    "test-skip-rs": (["lib.rs"], ["a.py"]),
    "test-skip-go": (["a_test.go"], ["a.go"]),
}


def matches(pattern, line):
    """Both the per-line str search and the whole-file bytes pre-check the scanner runs."""
    text = re.search(pattern["regex"], line) is not None
    raw = re.compile(pattern["regex"].encode("ascii"), re.MULTILINE).search(line.encode()) is not None
    if text != raw:
        raise AssertionError(f"{pattern['name']}: str and bytes disagree on {line!r}")
    return text


class SkipPatternsTest(unittest.TestCase):
    def test_all_present_observed_and_unique(self):
        # a name two stacks share (generic's and go's nolint) is the same pattern, scanned once
        pats = [p for a in adapters.load_adapters().values() for p in a.meta.get("suppressions", [])]
        self.assertEqual(len({p["name"] for p in pats}), len({json.dumps(p, sort_keys=True) for p in pats}))
        for name in NEW:
            self.assertIn(name, ALL)
            self.assertIs(ALL[name].get("observed"), True, name)
            self.assertTrue(ALL[name]["regex"].isascii(), name)
        self.assertEqual(sorted(CASES), sorted(NEW))
        # the long-standing patterns stay enforced
        for name in ["noqa", "eslint-disable", "nolint"]:
            self.assertNotIn("observed", ALL[name])

    def test_lines(self):
        for name, (_, hits, misses) in CASES.items():
            self.assertGreaterEqual(len(hits), 2, name)
            self.assertGreaterEqual(len(misses), 2, name)
            for line in hits:
                self.assertTrue(matches(ALL[name], line), f"{name} should match {line!r}")
            for line in misses:
                self.assertFalse(matches(ALL[name], line), f"{name} should not match {line!r}")

    def test_globs(self):
        for name, (yes, no) in GLOBS.items():
            globs = ALL[name]["globs"]
            for base in yes:
                self.assertTrue(any(fnmatch.fnmatchcase(base, g) for g in globs), f"{name} on {base}")
            for base in no:
                self.assertFalse(any(fnmatch.fnmatchcase(base, g) for g in globs), f"{name} on {base}")

    def test_scanner_finds_them_in_files(self):
        # several cases share a base name; each sits in a folder named after its pattern
        files = {f"{name}/{base}": "\n".join(hits + misses) + "\n" for name, (base, hits, misses) in CASES.items()}
        repo = make_repo(files, git=False)
        found = scan_suppressions(repo, [ALL[n] for n in NEW], sorted(files))
        got = {}
        for f in found:
            if f["path"].split("/")[0] == f["rule"]:
                got[f["rule"]] = got.get(f["rule"], 0) + 1
        self.assertEqual(got, {name: len(hits) for name, (_, hits, _) in CASES.items()})
        for f in found:
            self.assertEqual(f["message"], f["rule"])  # never the source line


if __name__ == "__main__":
    unittest.main()
