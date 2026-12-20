"""0.42.0 TypeScript audit accuracy: strict is judged on the project CI type-checks with (`tsc -p`, `tsc -b`), and
a tsconfig.json outside a root's ancestry whose `include` reaches into it configures tsc there. Invented repos only."""
import json
import unittest

from tests.test_closed_world import job
from tests.test_ts_strict_roots import run

STRICT = json.dumps({"compilerOptions": {"strict": True}, "include": ["src"]})
ROOT = {"name": "root", "paths": ["**"]}


def lax_typecheck(cmd: str) -> dict:
    """A strict tsconfig.json, and a tsconfig.typecheck.json extending it with strict off, which the type check
    `cmd` (CI's, through a package script) may name."""
    return {"tsconfig.json": STRICT,
            "tsconfig.typecheck.json": json.dumps({"extends": "./tsconfig.json", "compilerOptions": {"strict": False},
                                                   "include": ["src/**/*.ts"]}),
            "tsconfig.strict.json": json.dumps({"extends": "./tsconfig.json", "include": ["src/**/*.ts"]}),
            "package.json": json.dumps({"name": "x", "scripts": {"typecheck": cmd}}),
            "src/a.ts": "export const a = 1\n", ".github/workflows/ci.yml": job("npm run typecheck")}


class CiProjectStrictTest(unittest.TestCase):
    def test_strict_off_in_the_project_ci_names_is_not_strict(self):
        for cmd in ("tsc --noEmit -p tsconfig.typecheck.json",
                    "node node_modules/typescript/bin/tsc --project tsconfig.typecheck.json",
                    "tsc -b tsconfig.typecheck.json"):
            with self.subTest(cmd=cmd):
                f = run(lax_typecheck(cmd), ROOT)
                self.assertFalse(f["strict"])
                self.assertIn("tsconfig.typecheck.json, the project CI type-checks with", f["strict_detail"])

    def test_every_project_ci_names_must_be_strict(self):
        f = run(lax_typecheck("tsc -p tsconfig.strict.json && tsc -p tsconfig.typecheck.json"), ROOT)
        self.assertFalse(f["strict"])
        self.assertTrue(run(lax_typecheck("tsc -p tsconfig.strict.json"), ROOT)["strict"])

    def test_a_strict_project_ci_names_wins_over_a_lax_nearest_one(self):
        tree = lax_typecheck("tsc -p tsconfig.ci.json")
        tree["tsconfig.json"] = json.dumps({"include": ["src"]})
        tree["tsconfig.ci.json"] = json.dumps({"extends": "./tsconfig.json", "compilerOptions": {"strict": True}})
        self.assertTrue(run(tree, ROOT)["strict"])

    def test_a_script_ci_never_runs_decides_nothing(self):
        tree = {**lax_typecheck("tsc -p tsconfig.typecheck.json"), ".github/workflows/ci.yml": job("npm test")}
        self.assertTrue(run(tree, ROOT)["strict"])


# a component of shared config files, and an app whose tsconfig includes one of them from two levels down
SIBLING = {"apps/desktop/tsconfig.json": json.dumps({"compilerOptions": {"strict": True},
                                                     "include": ["src", "../../config/app.config.ts"]}),
           "apps/desktop/src/main.ts": "export const m = 1\n",
           "config/app.config.ts": "export default {}\n", "config/version.ts": "export const v = '1'\n"}
CONFIGS = {"name": "config", "paths": ["config/**"]}


class SiblingTsconfigTest(unittest.TestCase):
    def test_a_sibling_tsconfig_including_the_roots_files_configures_tsc(self):
        f = run(SIBLING, CONFIGS)
        self.assertEqual(f["typechecker"], "tsc")
        self.assertIsNone(f["typechecker_miss"])
        self.assertTrue(f["strict"])

    def test_a_sibling_tsconfig_reaching_none_of_them_does_not(self):
        tree = {**SIBLING, "apps/desktop/tsconfig.json": json.dumps({"include": ["src", "../../config/other.ts"]})}
        self.assertIsNone(run(tree, CONFIGS)["typechecker"])

    def test_a_second_root_it_does_not_reach_still_misses(self):
        f = run({**SIBLING, "scripts/s.ts": "export const s = 1\n"}, {**CONFIGS, "paths": CONFIGS["paths"] + ["scripts/**"]})
        self.assertIn("tsc is configured in apps/desktop/tsconfig.json, but no tsconfig.json is at or above scripts",
                      f["typechecker_miss"])


if __name__ == "__main__":
    unittest.main()
