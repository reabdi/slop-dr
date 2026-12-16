import json
import unittest

from slopdr import audit
from tests.helpers import make_repo
from tests.test_runners_tools import checks_of

SHARED = ("import { defineConfig } from 'eslint/config';\nexport default defineConfig({\n  rules: {\n"
          "    'no-restricted-syntax': ['error', { selector: 'CallExpression', message: 'use parseThing()' }]\n"
          "  }\n});\n")


SHARED_FILES = {
    "package.json": json.dumps({"name": "root", "private": True, "devDependencies": {"eslint": "9.0.0"}}),
    "pnpm-workspace.yaml": "packages:\n  - packages/*\n  - common/*\n",
    "common/eslint-config/package.json": json.dumps(
        {"name": "@acme/eslint-config", "main": "eslint.config.mjs", "exports": {".": "./eslint.config.mjs"}}),
    "common/eslint-config/eslint.config.mjs": SHARED,
    "packages/app/package.json": json.dumps({"name": "@acme/app", "scripts": {"lint": "eslint src/"},
                                             "devDependencies": {"eslint": "9.0.0"}}),
    "packages/app/eslint.config.mjs": "import base from '@acme/eslint-config';\n\nexport default [...base];\n",
    "packages/app/src/a.ts": "export const a = 1;\n",
}


def audited(files, exclude=()):
    cfg = {"version": 1, "exclude": list(exclude),
           "components": [{"name": "app", "stack": "typescript", "kind": "library", "paths": ["packages/app/**"]}]}
    return checks_of(audit.run_audit(make_repo({".slop-dr/config.json": json.dumps(cfg), **files})), "app")


class SharedEslintPackageTest(unittest.TestCase):
    """A workspace ESLint config package a package's eslint.config imports is read, also
    when `exclude` leaves the config package out of every component."""

    def test_shared_config_rules_count(self):
        got = audited(SHARED_FILES)
        self.assertEqual(got["l2.custom_rules_present"]["result"], "pass")

    def test_excluded_shared_config_still_read(self):
        got = audited(SHARED_FILES, exclude=["common/eslint-config/**"])
        self.assertEqual(got["l2.custom_rules_present"]["result"], "pass")

    def test_package_not_in_repo_is_not_read(self):
        files = {k: v for k, v in SHARED_FILES.items() if not k.startswith("common/")}
        got = audited(files)
        self.assertNotEqual(got["l2.custom_rules_present"]["result"], "pass")


GOLANGCI = 'version: "2"\nlinters:\n  enable:\n    - gosec\n    - wrapcheck\n'
GO_SRC = ("package shop\n\nfunc A() {} //nolint:mnd\nfunc B() {} //nolint:mnd // magic\n"
          "func C() {} //nolint:wrapcheck\nfunc D() {} //nolint:gosec,mnd\n")


def go_suppressions(cfg):
    files = {"go.mod": "module example.test/shop\n\ngo 1.23\n", "shop.go": GO_SRC,
             ".slop-dr/config.json": json.dumps({"version": 1, "components": [
                 {"name": "shop", "stack": "go", "kind": "library", "paths": ["**"]}]})}
    if cfg is not None:
        files[".golangci.yml"] = cfg
    # A nolint that silences nothing is a weakened gate of its own, out of the suppression count's line
    found = [f for f in audit.run_audit(make_repo(files), write=False)["findings"]
             if f["kind"] in ("suppressions", "weakened_gate")]
    return " ".join(f["text"] for f in found)


class StaleNolintTest(unittest.TestCase):
    """A nolint naming only linters the golangci-lint config does not enable silences nothing."""

    def test_disabled_linter_is_stale(self):
        self.assertIn("2 nolint comments name only linters .golangci.yml does not enable (mnd)",
                      go_suppressions(GOLANGCI))

    def test_enable_all_leaves_none_stale(self):
        self.assertNotIn("does not enable", go_suppressions('version: "2"\nlinters:\n  default: all\n'))

    def test_no_config_says_nothing(self):
        self.assertNotIn("does not enable", go_suppressions(None))


class CoverageIgnoreTest(unittest.TestCase):
    """Coverage-ignore pragmas are suppressions where a coverage gate is configured."""

    def rules(self, stack, files):
        from slopdr import adapters, check
        repo = make_repo(files, git=False)
        patterns = adapters.load_adapters()[stack].meta["suppressions"]
        return {h["rule"] for h in check.scan_suppressions(repo, patterns, sorted(files))}

    JS = (("lib/a.js", "/* c8 ignore next */\nif (x) y()\n// istanbul ignore else\n"),)
    PY = (("app/a.py", "if x:  # pragma: no cover\n    pass\n"),)

    def test_js_gate(self):
        gate = {"package.json": json.dumps({"scripts": {"test": "borp --coverage --check-coverage --lines 100"}})}
        self.assertIn("coverage-ignore-js", self.rules("typescript", {**dict(self.JS), **gate}))

    def test_js_without_gate(self):
        plain = {"package.json": json.dumps({"scripts": {"test": "c8 --reporter html borp"}})}
        self.assertNotIn("coverage-ignore-js", self.rules("typescript", {**dict(self.JS), **plain}))

    def test_py_gate(self):
        gate = {"pyproject.toml": "[tool.coverage.report]\nfail_under = 100\n"}
        self.assertIn("no-cover-py", self.rules("python", {**dict(self.PY), **gate}))

    def test_py_without_gate(self):
        self.assertNotIn("no-cover-py", self.rules("python", {**dict(self.PY), "pyproject.toml": "[tool.coverage.run]\n"}))


if __name__ == "__main__":
    unittest.main()
