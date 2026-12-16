"""For W4 (findings.py): a uv workspace root with `[tool.uv] package = false` is no package for no_boundaries.
Copy into tests/ and apply W4-findings-uv-package-false.patch."""
import unittest

from slopdr import audit
from tests.helpers import make_repo
from tests.test_findings import kinds

ROOT = "[project]\nname = 'dev'\nversion = '0'\n[tool.uv.workspace]\nmembers = ['a', 'b']\n"
MEMBER = {f"{d}/pyproject.toml": f"[project]\nname = '{d}'\nversion = '0'\n" for d in ("a", "b")}
CODE = {f"{d}/{d}/m{i}.py": "x = 1\n" for d in ("a", "b") for i in range(3)} | {"tests/t.py": "x = 1\n"}


class UvPackageFalseTest(unittest.TestCase):
    def found(self, root):
        got = kinds(audit.run_audit(make_repo({"pyproject.toml": root, **MEMBER, **CODE}), write=False))
        return got.get("no_boundaries", [{}])[0].get("text", "")

    def test_a_package_false_root_is_not_named(self):
        self.assertNotIn("the root package", self.found(ROOT + "[tool.uv]\npackage = false\n"))

    def test_a_built_root_still_is(self):
        self.assertIn("the root package", self.found(ROOT))


if __name__ == "__main__":
    unittest.main()
