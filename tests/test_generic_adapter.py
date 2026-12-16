import json
import unittest

from slopdr import adapters
from slopdr.check import list_files, load_normalizer, scan_suppressions
from tests.helpers import make_repo

GENERIC = adapters.ADAPTERS_ROOT / "stacks" / "generic"


class GenericAdapterTest(unittest.TestCase):
    def test_ast_grep_normalizer(self):
        norm = load_normalizer("ast_grep", GENERIC / "normalizers")
        out = json.dumps([{"ruleId": "no-timer", "file": "src/a.ts", "range": {"start": {"line": 4}}, "message": "m"}])
        self.assertEqual(norm(out), [{"rule": "no-timer", "path": "src/a.ts", "line": 5, "message": "m"}])

    def test_generic_facts_with_rules_dir(self):
        repo = make_repo({"sgconfig.yml": "ruleDirs:\n  - .slop-dr/rules\n", ".slop-dr/rules/x.yml": "id: x\nlanguage: typescript\n", "src/a.ts": "let a = 1\n"})
        generic = adapters.load_adapters()["generic"]
        facts = generic.module.facts(repo, list_files(repo), {"name": "app", "paths": ["**"]})
        self.assertEqual(facts["linter"], "ast-grep")
        self.assertTrue(facts["custom_rules"])
        self.assertEqual(facts["unknown"], ["typechecker", "boundaries"])

    def test_rule_for_another_language_credits_nothing(self):
        repo = make_repo({"sgconfig.yml": "ruleDirs:\n  - .slop-dr/rules\n", ".slop-dr/rules/x.yml": "id: x\nlanguage: python\n", "ios/A.swift": "let a = 1\n"})
        generic = adapters.load_adapters()["generic"]
        facts = generic.module.facts(repo, list_files(repo), {"name": "ios", "paths": ["ios/**"]})
        self.assertEqual((facts["linter"], facts["banned_api"], facts["custom_rules"]), (None, False, False))

    def test_generic_suppressions_cover_other_languages(self):
        patterns = adapters.load_adapters()["generic"].meta["suppressions"]
        files = {"a.kt": '@Suppress("UNUSED")\n', "b.kts": '@Suppress("X")\n',
                 "C.java": '@SuppressWarnings("unchecked")\n', "d.rs": "#[allow(dead_code)]\n#![allow(unused)]\n",
                 "e.swift": "// swiftlint:disable force_cast\n", "f.go": "x := 1 //nolint:errcheck\n",
                 "g.ts": "// ast-grep-ignore\n", "h.txt": "@Suppress( #[allow( //nolint\n"}
        repo = make_repo(files, git=False)
        found = scan_suppressions(repo, patterns, sorted(files))
        self.assertEqual(sorted((s["path"], s["rule"]) for s in found), [
            ("C.java", "suppress"), ("a.kt", "suppress"), ("b.kts", "suppress"), ("d.rs", "allow"), ("d.rs", "allow"),
            ("e.swift", "swiftlint-disable"), ("f.go", "nolint"), ("g.ts", "ast-grep-ignore")])


if __name__ == "__main__":
    unittest.main()
