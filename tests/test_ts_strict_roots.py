"""TypeScript strict mode through project references, relaxed strict-family flags, and every path root."""
import json
import unittest

from slopdr import adapters
from tests.helpers import make_repo
from tests.test_typescript_adapter import facts

STRICT = json.dumps({"compilerOptions": {"strict": True}})
LAX = json.dumps({"compilerOptions": {"target": "ES2022"}})
PACKAGES = {"name": "packages", "paths": ["packages/**"]}
TOOLS = {"name": "tools", "paths": ["tools/a/**", "tools/b/**"]}


def run(tree: dict, component: dict) -> dict:
    return facts(make_repo(tree, git=False), sorted(tree), component)


def solution(b_config: str) -> dict:
    """packages/tsconfig.json lists only references: one to a file that extends a strict base, one to a folder."""
    return {
        "packages/tsconfig.json": json.dumps({"files": [], "references": [
            {"path": "./a/tsconfig.build.json"}, {"path": "./b"}]}),
        "packages/tsconfig.base.json": STRICT,
        "packages/a/tsconfig.build.json": json.dumps({"extends": "../tsconfig.base.json", "include": ["src"]}),
        "packages/a/src/x.ts": "export const x = 1\n",
        "packages/b/tsconfig.json": b_config,
        "packages/b/y.ts": "export const y = 1\n",
    }


class ReferencesTest(unittest.TestCase):
    def test_every_referenced_project_strict(self):
        f = run(solution(STRICT), PACKAGES)
        self.assertTrue(f["strict"])

    def test_one_referenced_project_not_strict_is_named(self):
        f = run(solution(LAX), PACKAGES)
        self.assertFalse(f["strict"])
        self.assertIn("packages/b/tsconfig.json", f["strict_detail"])
        self.assertIn("packages/tsconfig.json", f["strict_detail"])

    def test_referenced_project_without_the_components_files_does_not_count(self):
        tree = solution(LAX)
        del tree["packages/b/y.ts"]
        self.assertTrue(run(tree, PACKAGES)["strict"])

    def test_references_beside_strict_decide_nothing_new(self):
        tree = solution(LAX)
        tree["packages/tsconfig.json"] = json.dumps({"compilerOptions": {"strict": True}, "references": [{"path": "./b"}]})
        self.assertTrue(run(tree, PACKAGES)["strict"])


class RelaxedFlagsTest(unittest.TestCase):
    def test_family_flag_false_in_base_turns_strict_off(self):
        for flag in ("noImplicitAny", "strictNullChecks", "strictPropertyInitialization", "useUnknownInCatchVariables"):
            with self.subTest(flag=flag):
                f = run({"tsconfig.base.json": json.dumps({"compilerOptions": {flag: False}}),
                         "tsconfig.json": json.dumps({"extends": "./tsconfig.base", "compilerOptions": {"strict": True}})},
                        {"name": "root", "paths": ["**"]})
                self.assertFalse(f["strict"])
                self.assertIn(f"{flag}: false", f["strict_detail"])
                self.assertIn("tsconfig.base.json", f["strict_detail"])

    def test_child_turning_the_flag_back_on_keeps_strict(self):
        f = run({"tsconfig.base.json": json.dumps({"compilerOptions": {"strict": True, "noImplicitAny": False}}),
                 "tsconfig.json": json.dumps({"extends": "./tsconfig.base.json", "compilerOptions": {"noImplicitAny": True}})},
                {"name": "root", "paths": ["**"]})
        self.assertTrue(f["strict"])

    def test_unrelated_flag_false_keeps_strict(self):
        f = run({"tsconfig.json": json.dumps({"compilerOptions": {"strict": True, "noUnusedLocals": False}})},
                {"name": "root", "paths": ["**"]})
        self.assertTrue(f["strict"])

    def test_extends_array_later_entry_wins(self):
        tree = {"a.json": json.dumps({"compilerOptions": {"strict": False}}), "b.json": STRICT,
                "tsconfig.json": json.dumps({"extends": ["./a.json", "./b.json"]})}
        self.assertTrue(run(tree, {"name": "root", "paths": ["**"]})["strict"])
        tree["tsconfig.json"] = json.dumps({"extends": ["./b.json", "./a.json"]})
        self.assertFalse(run(tree, {"name": "root", "paths": ["**"]})["strict"])

    def test_relaxed_flag_reaches_the_check_detail(self):
        f = run({"tsconfig.json": json.dumps({"compilerOptions": {"strict": True, "noImplicitAny": False}})},
                {"name": "root", "paths": ["**"]})
        got = {c.id: c for c in adapters.standard_checks({"name": "root", "paths": ["**"]}, f, "")}
        self.assertEqual(got["l2.typechecker_strict"].result, "fail")
        self.assertIn("noImplicitAny: false", got["l2.typechecker_strict"].detail)


class EveryRootTest(unittest.TestCase):
    TOOLS = TOOLS

    def test_strict_needs_every_root(self):
        for order in (["tools/a/**", "tools/b/**"], ["tools/b/**", "tools/a/**"]):
            with self.subTest(order=order):
                f = run({"tools/a/tsconfig.json": STRICT, "tools/b/tsconfig.json": LAX, "tools/a/x.ts": "",
                         "tools/b/y.ts": ""}, {"name": "tools", "paths": order})
                self.assertFalse(f["strict"])
                self.assertIn("tools/b/tsconfig.json", f["strict_detail"])

    def test_strict_at_every_root_passes(self):
        f = run({"tools/a/tsconfig.json": STRICT, "tools/b/tsconfig.json": STRICT, "tools/a/x.ts": "",
                 "tools/b/y.ts": ""}, self.TOOLS)
        self.assertTrue(f["strict"])

    def test_linter_and_typechecker_need_every_root(self):
        f = run({"tools/a/tsconfig.json": STRICT, "tools/a/eslint.config.js": "export default [{rules: {eqeqeq: 2}}]\n",
                 "tools/a/x.ts": "", "tools/b/y.ts": ""}, self.TOOLS)
        self.assertIsNone(f["linter"])
        self.assertFalse(f["strict"])
        got = {c.id: c for c in adapters.standard_checks(self.TOOLS, f, "")}
        self.assertEqual(got["l2.typechecker_configured"].result, "fail")
        self.assertIn("no tsconfig.json is at or above tools/b", got["l2.typechecker_configured"].detail)

    def test_shared_parent_config_covers_every_root(self):
        f = run({"tools/tsconfig.json": STRICT, "tools/biome.json": "{}", "tools/a/x.ts": "", "tools/b/y.ts": ""},
                self.TOOLS)
        self.assertEqual((f["linter"], f["typechecker"], f["strict"]), ("biome", "tsc", True))


if __name__ == "__main__":
    unittest.main()
