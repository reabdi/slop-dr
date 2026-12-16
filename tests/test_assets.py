import unittest

from slopdr import assets
from tests.helpers import make_repo


def scan(files: dict[str, str], asset: str) -> list[str]:
    return assets.scan(make_repo(files, git=False), sorted(files), asset)


class SignalTests(unittest.TestCase):
    def test_openapi_by_name_and_top_level_key(self):
        files = {"api/openapi.yaml": "x: 1\n", "spec/pets.openapi.json": "{}", "swagger.yml": "a: 1\n",
                 "docs/contract.yaml": "openapi: 3.1.0\npaths: {}\n", "s.json": '{"swagger": "2.0"}',
                 "other.yaml": "info:\n  openapi: 3\n", "swagger.ts": "export {}"}
        self.assertEqual(scan(files, "openapi"), ["api/openapi.yaml", "docs/contract.yaml", "s.json",
                                                  "spec/pets.openapi.json", "swagger.yml"])

    def test_openapi_not_in_readme_or_lockfile(self):
        files = {"README.md": "openapi: 3.0.0\n", "pnpm-lock.yaml": "openapi: 3.0.0\n",
                 "notes.txt": "see openapi.yaml"}
        self.assertEqual(scan(files, "openapi"), [])

    def test_other_contracts(self):
        files = {"schema.graphql": "# a comment\ntype Query { a: Int }\n", "q.graphql": "query A { a }\n",
                 "api.proto": "syntax = 'proto3';", "user.schema.json": "{}",
                 "body.json": '{"$schema": "https://json-schema.org/draft/2020-12/schema"}',
                 "tsconfig.json": '{"$schema": "https://json.schemastore.org/tsconfig"}'}
        self.assertEqual(scan(files, "contract"), ["api.proto", "body.json", "schema.graphql", "user.schema.json"])

    def test_data_schema(self):
        self.assertEqual(scan({"prisma/schema.prisma": "", "a.avsc": "{}", "a.py": ""}, "data_schema"),
                         ["a.avsc", "prisma/schema.prisma"])

    def test_contract_tests_python_imports_and_calls(self):
        files = {"tests/test_a.py": "import schemathesis\n", "tests/test_b.py": "from openapi_core import x\n",
                 "tests/test_c.py": "import jsonschema\n\ndef test_x():\n    jsonschema.validate({}, {})\n",
                 "tests/test_d.py": "from jsonschema import validate\n", "tests/test_e.py": "import pact.v3\n",
                 "tests/test_f.py": "import jsonschema\n",  # imported but validate never called
                 "tests/test_g.py": "# import schemathesis\n'''import schemathesis'''\n",
                 "src/app.py": "import schemathesis\n"}  # not a test file
        self.assertEqual(scan(files, "contract_tests"), ["tests/test_a.py", "tests/test_b.py", "tests/test_c.py",
                                                         "tests/test_d.py", "tests/test_e.py"])

    def test_contract_tests_js(self):
        files = {"test/a.test.ts": "import Ajv from 'ajv';\n", "b.spec.js": "const p = require('@pact-foundation/pact')\n",
                 "c.test.js": "// import Ajv from 'ajv'\n/* require('dredd') */\nconst s = \"require('ajv')\"\n",
                 "d.test.js": "import jestOpenAPI from 'jest-openapi/dist/x'\n",
                 "README.md": "import Ajv from 'ajv'", "package-lock.json": '{"ajv": "8"}'}
        self.assertEqual(scan(files, "contract_tests"), ["b.spec.js", "d.test.js", "test/a.test.ts"])

    def test_snapshot(self):
        files = {"tests/__snapshots__/a.ambr": "", "x.snap": "", "cmd/a.trycmd": "", "t/a.bats": "",
                 "tests/test_a.py": "from click.testing import CliRunner\n",
                 "tests/test_b.py": "def test_x(data_regression):\n    pass\n",
                 "tests/test_c.py": "def test_x(snapshot):\n    assert 1 == snapshot\n",
                 "requirements-dev.txt": "syrupy==4.0\npytest-regressions\n",
                 "tests/test_d.py": "# toMatchSnapshot syrupy\n",
                 "a.test.js": "expect(x).toMatchSnapshot()\n", "b.test.js": "// expect(x).toMatchSnapshot()\n",
                 "c.test.js": "const s = 'toMatchInlineSnapshot('\n", "README.md": "toMatchSnapshot()"}
        self.assertEqual(scan(files, "snapshot"), ["a.test.js", "cmd/a.trycmd", "t/a.bats", "tests/__snapshots__/a.ambr",
                                                   "tests/test_a.py", "tests/test_b.py", "tests/test_c.py", "x.snap"])

    def test_snapshot_fixture_needs_its_library_declared(self):
        tests = {"pkg/tests/test_b.py": "def test_x(data_regression):\n    pass\n",
                 "pkg/tests/test_c.py": "def test_x(snapshot):\n    assert 1 == snapshot\n"}
        for manifests, want in [
            ({}, []),
            ({"requirements.txt": "# syrupy\npytest-regressionsx\nmy-syrupy\n"}, []),  # comments, other names
            ({"pyproject.toml": "[dependency-groups]\ndev = [\"syrupy>=4\"]\n"}, ["pkg/tests/test_c.py"]),
            ({"pkg/setup.cfg": "[options.extras_require]\ntest = pytest_regressions\n"}, ["pkg/tests/test_b.py"]),
            ({"requirements/test.txt": "pytest-snapshot\n"}, ["pkg/tests/test_c.py"]),
            ({"other/pyproject.toml": "syrupy\n"}, []),  # not an ancestor of the test file
        ]:
            with self.subTest(manifests=manifests):
                self.assertEqual(scan({**tests, **manifests}, "snapshot"), want)

    def test_property_tests(self):
        files = {"tests/test_a.py": "from hypothesis import given, strategies as st\n\n@given(st.integers())\n"
                                    "def test_x(n):\n    pass\n",
                 "tests/test_b.py": "import hypothesis\n",  # import without @given
                 "tests/test_c.py": "# from hypothesis import given\n# @given\n",
                 "a.test.ts": "import fc from 'fast-check';\nfc.assert(fc.property(fc.nat(), n => true))\n",
                 "b.test.ts": "import fc from 'fast-check';\n",
                 "c.test.ts": "import { test } from '@fast-check/vitest';\n",
                 "d.test.ts": "// import fc from 'fast-check'; fc.assert(x)\n"}
        self.assertEqual(scan(files, "property_tests"), ["a.test.ts", "c.test.ts", "tests/test_a.py"])

    def test_migrations(self):
        files = {"alembic.ini": "", "db/versions/abc_init.py": "", "app/migrations/0001_initial.py": "",
                 "app/migrations/__init__.py": "", "prisma/migrations/2024_init/migration.sql": "",
                 "drizzle.config.ts": "export default { out: './drizzle/out' }", "drizzle/out/0000_a.sql": "",
                 "src/migrations/1680000000000-Init.ts": "", "src/migrations/helpers.ts": "",
                 "sql/V1__init.sql": "", "m/001.up.sql": "", "m/001.down.sql": "", "m/002.up.sql": "",
                 "db/migrate/20240101_create_users.rb": "", "README.md": "db/migrate/"}
        self.assertEqual(scan(files, "migrations"), [
            "alembic.ini", "app/migrations/0001_initial.py", "db/migrate/20240101_create_users.rb",
            "db/versions/abc_init.py", "drizzle/out/0000_a.sql", "m/001.up.sql",
            "prisma/migrations/2024_init/migration.sql", "sql/V1__init.sql", "src/migrations/1680000000000-Init.ts"])

    def test_alembic_versions_need_alembic_ini(self):
        self.assertEqual(scan({"pkg/versions/a.py": ""}, "migrations"), [])

    def test_error_exit(self):
        files = {"tests/test_a.py": "def test_x(r):\n    assert r.exit_code != 0\n",
                 "tests/test_b.py": "def test_x(p):\n    assert p.returncode == 2\n",
                 "tests/test_c.py": "def test_x(p):\n    assert p.returncode == 0\n",
                 "tests/test_d.py": "import pytest\n\ndef test_x():\n    with pytest.raises(SystemExit):\n        pass\n",
                 "tests/test_e.py": "# assert r.exit_code != 0\n",
                 "a.test.js": "expect(result.exitCode).toBe(1)\n", "b.test.js": "expect(result.exitCode).toBe(0)\n"}
        self.assertEqual(scan(files, "error_exit"), ["a.test.js", "tests/test_a.py", "tests/test_b.py",
                                                     "tests/test_d.py"])

    def test_unparsable_python_falls_back_to_lines(self):
        files = {"tests/test_a.py": "print 'py2'\nimport schemathesis\n# import pact\n"}
        self.assertEqual(scan(files, "contract_tests"), ["tests/test_a.py"])

    def test_unknown_asset_raises(self):
        with self.assertRaises(KeyError):
            scan({}, "nope")


class ClosedWorldTests(unittest.TestCase):
    def test_unscanned(self):
        self.assertEqual(assets.unscanned(["tests/test_a.py", "a.test.ts", "tests/data.json", "README.md",
                                           "main.go"]), [])
        self.assertEqual(assets.unscanned(["tests/test_a.py", "pkg/a_test.go", "spec/a_spec.rb", "src/lib.rs",
                                           "src/test/java/ATest.java"]),
                         ["pkg/a_test.go", "spec/a_spec.rb", "src/lib.rs", "src/test/java/ATest.java"])

    def result(self, files, asset, declared=None, listed=None):
        return assets.result(make_repo(files, git=False), sorted(files), asset, declared, listed)

    def test_pass_fail_unknown(self):
        self.assertEqual(self.result({"openapi.yaml": ""}, "openapi"), ("pass", ["openapi.yaml"]))
        self.assertEqual(self.result({"tests/test_a.py": ""}, "openapi"), ("fail", []))
        self.assertEqual(self.result({"tests/test_a.py": "", "x_test.go": ""}, "openapi"), ("unknown", ["x_test.go"]))

    def test_declared(self):
        files = {"tests/contract/test_a.py": "", "x_test.go": ""}
        listed = sorted(files)
        self.assertEqual(self.result(files, "contract_tests", ["tests/contract"], listed),
                         ("pass", ["tests/contract"]))
        self.assertEqual(self.result(files, "contract_tests", ["tests/contract/", "tests/gone.py"], listed),
                         ("fail", ["tests/gone.py"]))
        self.assertEqual(self.result(files, "contract_tests", [], listed), ("unknown", ["x_test.go"]))


PETS = """\
openapi: 3.0.0
info:
  title: Pets  # a comment
  description: |
    paths:
      /fake:
        get: {}
paths:
  /pets:
    parameters:
    - name: x
      in: query
    get:
      tags: [pets]
      responses:
        '200':
          description: ok
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/Pet'
        default:
          $ref: '#/components/responses/Error'
    post:
      responses:
        "201":
          description: created
  "/pets/{id}":
    delete:
      responses:
        204:
          description: gone
        404:
          description: missing
components:
  schemas:
    Pet:
      type: object
  responses:
    Error:
      description: error
"""


class ContractTests(unittest.TestCase):
    def read(self, name, text):
        return assets.read_contract(make_repo({name: text}, git=False), name)

    def test_yaml_block_style(self):
        self.assertEqual(self.read("openapi.yaml", PETS), [
            {"operation": "GET /pets", "success": True, "error": True},
            {"operation": "POST /pets", "success": False, "error": False},
            {"operation": "DELETE /pets/{id}", "success": True, "error": True}])

    def test_swagger2_json(self):
        doc = ('{"swagger": "2.0", "paths": {"/a": {"get": {"responses": {"200": {"schema": {"type": "string"}},'
               ' "500": {"description": "x"}}}, "parameters": []}}}')
        self.assertEqual(self.read("swagger.json", doc), [{"operation": "GET /a", "success": True, "error": True}])

    def test_unreadable(self):
        flow = "openapi: 3.0.0\npaths:\n  /a: {get: {responses: {}}}\n"
        anchor = "openapi: 3.0.0\npaths:\n  /a:\n    get: &op\n      responses: {}\n  /b:\n    get: *op\n"
        external = "openapi: 3.0.0\npaths:\n  /a:\n    $ref: './paths/a.yaml'\n"
        external_json = '{"openapi": "3.0.0", "paths": {"/a": {"get": {"responses": {"200": {"$ref": "r.json"}}}}}}'
        dangling = "openapi: 3.0.0\npaths:\n  /a:\n    $ref: '#/components/pathItems/A'\n"
        self.assertIsNone(self.read("a.yaml", flow))
        self.assertIsNone(self.read("a.yaml", anchor))
        self.assertIsNone(self.read("a.yaml", external))
        self.assertIsNone(self.read("a.json", external_json))
        self.assertIsNone(self.read("a.yaml", dangling))
        self.assertIsNone(self.read("a.json", "{not json"))
        self.assertIsNone(self.read("a.yaml", "{openapi: 3.0.0}\n"))
        self.assertIsNone(self.read("a.yaml", "title: not a contract\n"))
        self.assertIsNone(self.read("schema.graphql", "type Query { a: Int }\n"))
        self.assertIsNone(assets.read_contract(make_repo({}, git=False), "missing.yaml"))

    def test_no_paths_is_no_operations(self):
        self.assertEqual(self.read("a.yaml", "openapi: 3.1.0\nwebhooks:\n  x:\n    post: {}\n"), [])


if __name__ == "__main__":
    unittest.main()
