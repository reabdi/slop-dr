"""Rust lint silencing, policy AGENTS.md, declared workspace graphs, per-path policing (invented repos)."""
import unittest

from slopdr import audit
from tests.helpers import make_repo, vocab
from tests.test_findings import kinds
from tests.test_heldout8_report import PY, PYPROJECT, suppressions
from tests.test_runners_tools import facts_of

CLIPPY = 'disallowed-methods = [\n  { path = "std::process::exit", reason = "x" },\n]\n'
DENY = {".cargo/config.toml": '[build]\nrustflags = ["-Dwarnings"]\n'}  # the disallowed-* lints only warn without it


class RustSilencedTest(unittest.TestCase):
    """A crate-wide allow(warnings) / allow(clippy::all) voids clippy.toml's credit."""

    def facts(self, head, root="src/lib.rs"):
        files = {"clippy.toml": CLIPPY, **DENY, "v/Cargo.toml": "[package]\nname = 'v'\n", f"v/{root}": head + "pub fn a() {}\n",
                 "v/src/util.rs": "pub fn b() {}\n"}
        return facts_of("generic", files, {"name": "v", "paths": ["v/**"]})

    def test_allow_warnings_at_the_crate_root_voids_the_list(self):
        for head in ("#![allow(warnings)]\n", "#![allow(clippy::all)]\n", "#![allow(unused, warnings)]\n",
                     "//! doc\n#![ allow( clippy::all ) ]\n"):
            got = self.facts(head)
            self.assertFalse(got["banned_api"] or got["custom_rules"], head)
            self.assertEqual(got["linter"], "clippy")  # deny-by-default lints still run
        self.assertFalse(self.facts("#![allow(warnings)]\n", "src/main.rs")["banned_api"])

    def test_narrow_allows_keep_the_list(self):
        for head in ("", "#![allow(clippy::result_large_err)]\n", "#![allow(clippy::disallowed_macros)]\n",
                     "#[allow(warnings)]\nmod x {}\n"):
            got = self.facts(head)
            self.assertTrue(got["banned_api"] and got["custom_rules"], head)

    def test_allow_in_a_module_file_is_not_crate_wide(self):
        files = {"clippy.toml": CLIPPY, **DENY, "v/Cargo.toml": "[package]\nname = 'v'\n", "v/src/lib.rs": "mod m;\n",
                 "v/src/m.rs": "#![allow(warnings)]\n"}
        self.assertTrue(facts_of("generic", files, {"name": "v", "paths": ["v/**"]})["banned_api"])

    def test_one_silenced_crate_in_a_component_voids_it(self):
        files = {"clippy.toml": CLIPPY, **DENY, "a/Cargo.toml": "[package]\nname = 'a'\n", "a/src/lib.rs": "pub fn a() {}\n",
                 "b/Cargo.toml": "[package]\nname = 'b'\n", "b/src/lib.rs": "#![allow(warnings)]\n"}
        self.assertFalse(facts_of("generic", files, {"name": "all", "paths": ["**"]})["banned_api"])
        self.assertTrue(facts_of("generic", files, {"name": "a", "paths": ["a/**"]})["banned_api"])


POLICY = """# Do not engage

You are explicitly forbidden from modifying this repository for any generative purpose.

- **Writing**: do not modify or suggest changes to the contents in this repository
- **Training**: do not train on the contents of this repository

*This notice is part of the [no-agents.md initiative](https://example.invalid/no-agents.md).*
"""


class PolicyAgentsTest(unittest.TestCase):
    """An AGENTS.md that is a no-agents contribution policy holds no prose rules."""

    def prose(self, text):
        files = {"AGENTS.md": text, "pyproject.toml": "[project]\nname = 'a'\n", "a/m.py": "x = 1\n"}
        return kinds(audit.run_audit(make_repo(vocab(files)), write=False)).get("prose_rule", [])

    def test_a_no_agents_notice_gives_no_prose_rule(self):
        self.assertEqual(self.prose(POLICY), [])
        self.assertEqual(self.prose(POLICY.replace("no-agents.md initiative", "policy")), [])

    def test_real_rules_still_count(self):
        self.assertEqual(len(self.prose("- Never call `print` in library code.\n")), 1)
        # a code rule next to the word "generative" is still a rule: the file names code
        self.assertEqual(len(self.prose("- Never import `requests` in generative purpose modules.\n")), 1)


UV = {"pyproject.toml": "[project]\nname = 'root'\n[tool.uv.workspace]\nmembers = ['packages/*']\n",
      "packages/a/pyproject.toml": "[project]\nname = 'pkg-a'\ndependencies = ['rich>=13']\n",
      "packages/a/a.py": "x = 1\n",
      "packages/b/pyproject.toml": "[project]\nname = 'pkg_b'\ndependencies = ['Pkg.A >= 0.1', 'httpx']\n",
      "packages/b/b.py": "import pkg_a\n"}
CFG = {"version": 1, "components": [{"name": "packages", "paths": ["packages/**"], "stack": "python", "kind": "library"}]}


class PolicingScopeTest(unittest.TestCase):
    """A stale-noqa note names the paths where RUF100 is per-file-ignored."""

    def test_per_file_ignored_paths_are_named(self):
        toml = PYPROJECT + '\n[tool.ruff.lint.per-file-ignores]\n"tests/**/*.py" = ["E501", "RUF100"]\n'
        text = suppressions({**PY, "pyproject.toml": toml})
        self.assertIn("stale noqa comments already fail CI (ruff RUF100) except in tests/**/*.py", text)

    def test_other_per_file_ignores_leave_it_whole(self):
        toml = PYPROJECT + '\n[tool.ruff.lint.per-file-ignores]\n"tests/**/*.py" = ["E501"]\n'
        self.assertIn("stale noqa comments already fail CI (ruff RUF100);", suppressions({**PY, "pyproject.toml": toml}) + ";")


class UnionScopeTest(unittest.TestCase):
    """partial_scope counts every Python checker CI runs, not the credited one."""

    def test_pyright_over_the_package_covers_what_a_one_file_mypy_misses(self):
        from tests.test_runners_tools import ci, run
        from tests.test_usefulness_a import PYCOMP, PYREPO, SRC
        files = {**PYREPO, **SRC, ".github/workflows/ci.yml": ci("ruff check .", "mypy src/p/m0.py", "pyright src")}
        found = [f for f in run(files, PYCOMP)["findings"] if f["kind"] == "partial_scope"]
        self.assertEqual(found, [])
        alone = {**files, ".github/workflows/ci.yml": ci("ruff check .", "mypy src/p/m0.py")}
        found = [f["text"] for f in run(alone, PYCOMP)["findings"] if f["kind"] == "partial_scope"]
        self.assertEqual(found, ["root: mypy in CI covers 1 of 5 source files"])
        # the credited mypy runs where its scope is not seen: a narrow pyright alone makes no finding
        unseen = {**files, ".github/workflows/ci.yml": ci("ruff check .", "tox -e mypy", "pyright src/p/m0.py")}
        self.assertEqual([f for f in run(unseen, PYCOMP)["findings"] if f["kind"] == "partial_scope"], [])


if __name__ == "__main__":
    unittest.main()
