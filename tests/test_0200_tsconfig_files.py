"""tsconfig `files` entries are paths, never globs; tsc expands only `include`."""
import json
import unittest

from tests.test_runners_tools import facts_of

PG = {"name": "pg", "paths": ["packages/pg/**"]}
ROOT = json.dumps({"include": ["packages/*/src/**/*.ts"], "exclude": ["packages/pg"],
                   "compilerOptions": {"strict": True}})


def tree(files):
    return {"tsconfig.json": ROOT, "packages/pg/src/a.ts": "x\n", "packages/pg/package.json": "{}",
            "packages/pg/tsconfig.json": json.dumps({"extends": "../../tsconfig.json", "files": files})}


class TsconfigFilesTest(unittest.TestCase):
    def test_a_glob_in_files_names_no_file(self):
        self.assertIn("checks none of", facts_of("typescript", tree(["src/**/*.ts"]), PG)["typechecker_miss"])

    def test_a_listed_path_is_checked_though_excluded(self):
        self.assertIsNone(facts_of("typescript", tree(["src/a.ts"]), PG)["typechecker_miss"])


if __name__ == "__main__":
    unittest.main()
