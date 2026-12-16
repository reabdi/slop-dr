import json
import unittest
from pathlib import Path

from slopdr import audit
from slopdr.adapters import ADAPTERS_ROOT, load_component_adapters, runs_a_step
from slopdr.check import list_files
from slopdr.config import DECLARABLE, load_config
from tests.helpers import fixture

MEASURED = ".slop-dr/verify/svc/measured.json"
IDS = ["l3.api_contract_present", "l3.api_contract_drift", "l3.api_contract_tests", "l3.api_contract_complete",
       "l3.api_stable", "l3.api_sabotage_caught"]
NEEDS_CONTRACT = ["l3.api_contract_drift", "l3.api_contract_tests", "l3.api_contract_complete"]
INCOMPLETE = """openapi: 3.0.3
paths:
  /pets:
    get:
      responses:
        "200":
          description: no schema
    delete:
      responses:
        "204":
          description: gone
"""


def api_repo() -> Path:
    return fixture("api_repo")


def write(repo: Path, rel: str, text: str) -> None:
    (repo / rel).parent.mkdir(parents=True, exist_ok=True)
    (repo / rel).write_text(text)


def component_of(repo: Path, commands=None, **verify) -> dict:
    component = load_config(repo)["components"][0]
    component["commands"].update(commands or {})
    component["verify"].update(verify)
    return component


def run_checks(repo: Path, component: dict | None = None) -> dict:
    adapter = load_component_adapters()["api"]
    return {c.id: c for c in adapter.module.checks(repo, list_files(repo), component or component_of(repo), "")}


def results(repo: Path, component: dict | None = None) -> dict[str, str]:
    return {cid: c.result for cid, c in run_checks(repo, component).items()}


def no_contract(repo: Path) -> None:
    (repo / "svc/openapi.yaml").unlink()


def write_measured(repo: Path, runs=3, unstable=(), sabotage=None) -> None:
    write(repo, MEASURED, json.dumps({"version": 1, "commit": None,
                                      "stability": {"runs": runs, "unstable": list(unstable)},
                                      "sabotage": sabotage if sabotage is not None
                                      else [{"mutation": "renamed a response field", "caught": True}]}))


class AdapterShapeTest(unittest.TestCase):
    def test_meta_and_hook(self):
        adapter = load_component_adapters()["api"]
        self.assertEqual(adapter.path, ADAPTERS_ROOT / "components" / "api")
        self.assertEqual(adapter.meta["map_headings"],
                         ["Operations", "How to call it", "Driving it", "What usually misleads"])
        self.assertIs(adapter.module.runnable, runs_a_step)

    def test_six_layer_3_checks_with_their_rungs(self):
        got = run_checks(api_repo())
        self.assertEqual(list(got), IDS)
        self.assertEqual([got[i].rung for i in IDS], [2, 2, 2, 3, 3, 3])
        self.assertEqual({c.layer for c in got.values()}, {3})
        self.assertEqual({c.component for c in got.values()}, {"svc"})

    def test_the_audit_runs_the_adapter_and_a_declaration_settles_unknown(self):
        repo = api_repo()
        no_contract(repo)
        write(repo, "svc/server_test.go", "package svc\n// line 2\n")
        cfg = json.loads((repo / ".slop-dr/config.json").read_text())
        cfg["components"][0]["declared"] = {"l3.api_contract_present": {
            "by": "person", "date": "2026-11-23", "result": "fail",
            "evidence": "svc/server_test.go:2 `// line 2` holds no contract"}}
        write(repo, ".slop-dr/config.json", json.dumps(cfg))
        got = {c["id"]: c for c in audit.run_audit(repo, write=False)["components"][0]["checks"]}
        self.assertEqual(got["l3.kind_set"]["result"], "pass")
        self.assertEqual(got["l3.api_contract_present"]["result"], "fail")
        self.assertIn("(declared)", got["l3.api_contract_present"]["detail"])
        self.assertEqual(got["l3.api_contract_tests"]["result"], "unknown")

    def test_every_check_it_reports_unknown_is_declarable(self):
        for cid in ("l3.api_contract_present", "l3.api_contract_tests", "l3.api_contract_complete"):
            self.assertIn(cid, DECLARABLE)


class ContractPresentTest(unittest.TestCase):
    def test_pass_on_a_committed_openapi_file(self):
        got = run_checks(api_repo())["l3.api_contract_present"]
        self.assertEqual(got.result, "pass")
        self.assertIn("svc/openapi.yaml", got.detail)

    def test_pass_on_graphql_proto_and_json_schema(self):
        for rel, text in (("svc/schema.graphql", "type Query {\n  pets: [String]\n}\n"),
                          ("svc/pets.proto", 'syntax = "proto3";\nservice Pets {\n}\n')):
            with self.subTest(rel):
                repo = api_repo()
                no_contract(repo)
                write(repo, rel, text)
                self.assertEqual(results(repo)["l3.api_contract_present"], "pass")

    def test_a_data_schema_is_no_contract(self):
        # A JSON Schema of data, or a protobuf file of messages only, names no operation
        for rel, text in (("svc/pets.proto", 'syntax = "proto3";\nmessage Pet {\n}\n'),
                          ("svc/pet.schema.json", '{"type": "object"}\n')):
            with self.subTest(rel):
                repo = api_repo()
                no_contract(repo)
                write(repo, rel, text)
                self.assertNotEqual(results(repo)["l3.api_contract_present"], "pass")

    def test_fail_when_none_found_and_scan_complete(self):
        repo = api_repo()
        no_contract(repo)
        got = run_checks(repo)["l3.api_contract_present"]
        self.assertEqual(got.result, "fail")
        self.assertTrue(got.remedy)

    def test_unknown_when_some_test_files_are_unscanned(self):
        repo = api_repo()
        no_contract(repo)
        write(repo, "svc/server_test.go", "package svc\n")
        got = run_checks(repo)["l3.api_contract_present"]
        self.assertEqual(got.result, "unknown")
        self.assertIn("svc/server_test.go", got.detail)

    def test_declared_contract_listed_passes_and_unlisted_fails(self):
        repo = api_repo()
        no_contract(repo)
        write(repo, "svc/api/pets.json", '{"openapi": "3.0.0", "paths": {}}')
        self.assertEqual(results(repo, component_of(repo, contract="svc/api/pets.json"))["l3.api_contract_present"],
                         "pass")
        got = run_checks(repo, component_of(repo, contract="svc/missing.yaml"))["l3.api_contract_present"]
        self.assertEqual(got.result, "fail")
        self.assertIn("svc/missing.yaml", got.detail)

    def test_a_declared_contract_outside_the_component_paths_counts_when_listed(self):
        repo = api_repo()
        no_contract(repo)
        write(repo, "contracts/openapi.yaml", (api_repo() / "svc/openapi.yaml").read_text())
        got = results(repo, component_of(repo, contract="contracts/openapi.yaml"))
        self.assertEqual(got["l3.api_contract_present"], "pass")
        self.assertEqual(got["l3.api_contract_complete"], "pass")

    def test_a_contract_named_only_in_a_readme_comment_or_lockfile_counts_for_nothing(self):
        repo = api_repo()
        no_contract(repo)
        write(repo, "svc/README.md", "Our contract is openapi.yaml.\nopenapi: 3.0.0\n")
        write(repo, "svc/settings.yaml", "# openapi: 3.0.0\nport: 80\n")
        write(repo, "svc/app_notes.py", "# see openapi.yaml and swagger.json\n")
        write(repo, "svc/package-lock.json", '{"openapi": "3.0.0", "$schema": "http://json-schema.org/x"}\n')
        self.assertEqual(results(repo)["l3.api_contract_present"], "fail")

    def test_never_na(self):
        repo = api_repo()
        no_contract(repo)
        self.assertNotEqual(results(repo)["l3.api_contract_present"], "na")


class NoContractTest(unittest.TestCase):
    def test_contract_dependent_checks_are_never_na_without_a_contract(self):
        # a scan miss hid three true fails as na; the kind is set by a person
        for unscanned, want in ((False, "fail"), (True, "unknown")):
            with self.subTest(unscanned=unscanned):
                repo = api_repo()
                no_contract(repo)
                if unscanned:
                    write(repo, "svc/server_test.go", "package svc\n")
                got = run_checks(repo)
                for cid in NEEDS_CONTRACT:
                    self.assertEqual(got[cid].result, "fail" if cid == "l3.api_contract_drift" else want, cid)
                    self.assertIn("verify.contract", got[cid].remedy)

    def test_contract_dependent_checks_fail_with_an_unlisted_declared_contract(self):
        repo = api_repo()
        got = results(repo, component_of(repo, contract="svc/missing.yaml"))
        for cid in NEEDS_CONTRACT:
            self.assertEqual(got[cid], "fail", cid)


class DriftTest(unittest.TestCase):
    def test_fail_with_neither_drift_command_nor_snapshot(self):
        got = run_checks(api_repo())["l3.api_contract_drift"]
        self.assertEqual(got.result, "fail")
        self.assertTrue(got.remedy)

    def test_pass_with_a_drift_command(self):
        repo = api_repo()
        self.assertEqual(results(repo, component_of(repo, {"drift": "oasdiff breaking a b"}))["l3.api_contract_drift"],
                         "pass")

    def test_pass_with_a_snapshot_of_the_contract(self):
        repo = api_repo()
        snap = [{"name": "openapi", "command": "python3 svc/app.py --dump", "file": "./svc/openapi.yaml"}]
        self.assertEqual(results(repo, component_of(repo, snapshots=snap))["l3.api_contract_drift"], "pass")

    def test_fail_with_a_snapshot_of_something_else(self):
        repo = api_repo()
        snap = [{"name": "help", "command": "python3 svc/app.py --help", "file": "svc/help.txt"}]
        self.assertEqual(results(repo, component_of(repo, snapshots=snap))["l3.api_contract_drift"], "fail")

    def test_never_unknown(self):
        repo = api_repo()
        write(repo, "svc/server_test.go", "package svc\n")
        self.assertEqual(results(repo)["l3.api_contract_drift"], "fail")


class ContractTestsTest(unittest.TestCase):
    def test_pass_on_a_contract_test_import(self):
        got = run_checks(api_repo())["l3.api_contract_tests"]
        self.assertEqual(got.result, "pass")
        self.assertIn("svc/tests/test_contract.py", got.detail)

    def test_pass_on_a_js_contract_test(self):
        repo = api_repo()
        (repo / "svc/tests/test_contract.py").unlink()
        write(repo, "svc/api.test.js", "const jestOpenAPI = require('jest-openapi');\njestOpenAPI(path.join(__dirname, 'openapi.yaml'));\n")
        self.assertEqual(results(repo)["l3.api_contract_tests"], "pass")

    def test_fail_when_none_and_scan_complete(self):
        repo = api_repo()
        write(repo, "svc/tests/test_contract.py", "def test_ok():\n    assert True\n")
        got = run_checks(repo)["l3.api_contract_tests"]
        self.assertEqual(got.result, "fail")
        self.assertTrue(got.remedy)

    def test_unknown_when_scan_incomplete(self):
        repo = api_repo()
        write(repo, "svc/tests/test_contract.py", "def test_ok():\n    assert True\n")
        write(repo, "svc/server_test.go", "package svc\n")
        self.assertEqual(results(repo)["l3.api_contract_tests"], "unknown")

    def test_declared_paths_pass_when_listed_and_fail_when_not(self):
        repo = api_repo()
        write(repo, "svc/tests/test_contract.py", "def test_ok():\n    assert True\n")
        write(repo, "svc/server_test.go", "package svc\n")
        self.assertEqual(results(repo, component_of(repo, contract_tests=["svc/server_test.go"]))
                         ["l3.api_contract_tests"], "pass")
        got = run_checks(repo, component_of(repo, contract_tests=["svc/server_test.go", "svc/gone_test.go"]))
        self.assertEqual(got["l3.api_contract_tests"].result, "fail")
        self.assertIn("svc/gone_test.go", got["l3.api_contract_tests"].detail)

    def test_a_signal_in_a_comment_readme_lockfile_or_string_counts_for_nothing(self):
        repo = api_repo()
        write(repo, "svc/tests/test_contract.py",
              '# import schemathesis\nNOTE = "import schemathesis"\n\ndef test_ok():\n    assert True\n')
        write(repo, "svc/README.md", "Run `import schemathesis` and dredd.\n")
        write(repo, "svc/package-lock.json", '{"packages": {"node_modules/jest-openapi": {}, "dredd": {}}}\n')
        write(repo, "svc/uv.lock", 'name = "schemathesis"\n')
        self.assertEqual(results(repo)["l3.api_contract_tests"], "fail")

    def test_an_import_outside_a_test_file_counts_for_nothing(self):
        repo = api_repo()
        write(repo, "svc/tests/test_contract.py", "def test_ok():\n    assert True\n")
        write(repo, "svc/validate.py", "import schemathesis\n")
        self.assertEqual(results(repo)["l3.api_contract_tests"], "fail")


class CompleteTest(unittest.TestCase):
    def test_pass_when_every_operation_has_success_and_error(self):
        self.assertEqual(results(api_repo())["l3.api_contract_complete"], "pass")

    def test_fail_names_operations_missing_one(self):
        repo = api_repo()
        write(repo, "svc/openapi.yaml", INCOMPLETE)
        got = run_checks(repo)["l3.api_contract_complete"]
        self.assertEqual(got.result, "fail")
        self.assertIn("GET /pets", got.detail)
        self.assertIn("DELETE /pets", got.detail)
        self.assertTrue(got.remedy)

    def test_fail_names_at_most_ten(self):
        repo = api_repo()
        write(repo, "svc/openapi.json", json.dumps({"openapi": "3.0.0", "paths": {
            f"/r{i}": {"get": {"responses": {"200": {"description": "x"}}}} for i in range(12)}}))
        no_contract(repo)
        got = run_checks(repo)["l3.api_contract_complete"]
        self.assertEqual(got.result, "fail")
        self.assertIn("GET /r9", got.detail)
        self.assertNotIn("GET /r10", got.detail)
        self.assertIn("2 more", got.detail)

    def test_fail_when_the_contract_declares_no_operations(self):
        repo = api_repo()
        no_contract(repo)
        write(repo, "svc/openapi.json", '{"openapi": "3.0.3", "paths": {}}')
        self.assertEqual(results(repo)["l3.api_contract_complete"], "fail")

    def test_unknown_when_not_readable(self):
        for text in ("openapi: 3.0.3\npaths: {\"/pets\": {}}\n",
                     ("openapi: 3.0.3\npaths:\n  /pets:\n    get:\n      responses:\n        \"200\":\n"
                     "          $ref: \"other.yaml#/x\"\n")):
            with self.subTest(text=text):
                repo = api_repo()
                write(repo, "svc/openapi.yaml", text)
                got = run_checks(repo)["l3.api_contract_complete"]
                self.assertEqual(got.result, "unknown")
                self.assertIn("svc/openapi.yaml", got.detail)

    def test_a_json_schema_only_is_no_contract_to_complete(self):
        repo = api_repo()
        no_contract(repo)
        write(repo, "svc/pet.schema.json", '{"type": "object"}\n')
        self.assertNotEqual(results(repo)["l3.api_contract_complete"], "pass")  # no contract at all

    def test_a_readable_gap_fails_even_beside_an_unreadable_contract(self):
        repo = api_repo()
        write(repo, "svc/openapi.yaml", INCOMPLETE)
        write(repo, "svc/pet.schema.json", '{"type": "object"}\n')
        self.assertEqual(results(repo)["l3.api_contract_complete"], "fail")

    def test_na_for_graphql_or_protobuf(self):
        for rel, text in (("svc/schema.graphql", "type Query {\n  pets: [String]\n}\n"),
                          ("svc/pets.proto", 'syntax = "proto3";\nservice Pets {\n}\n')):
            with self.subTest(rel):
                repo = api_repo()
                no_contract(repo)
                write(repo, rel, text)
                self.assertEqual(results(repo)["l3.api_contract_complete"], "na")

    def test_declared_contract_picks_the_one_read(self):
        repo = api_repo()
        write(repo, "svc/old/openapi.yaml", INCOMPLETE)
        self.assertEqual(results(repo)["l3.api_contract_complete"], "fail")
        self.assertEqual(results(repo, component_of(repo, contract="svc/openapi.yaml"))["l3.api_contract_complete"],
                         "pass")


class StableTest(unittest.TestCase):
    def test_fail_without_measurements(self):
        got = run_checks(api_repo())["l3.api_stable"]
        self.assertEqual(got.result, "fail")
        self.assertIn("measure", got.detail)

    def test_pass_with_three_runs_and_no_unstable_step(self):
        repo = api_repo()
        write_measured(repo, runs=3)
        self.assertEqual(results(repo)["l3.api_stable"], "pass")

    def test_fail_with_unstable_steps_or_fewer_runs(self):
        for runs, unstable in ((3, ["verify"]), (2, [])):
            with self.subTest(runs=runs, unstable=unstable):
                repo = api_repo()
                write_measured(repo, runs=runs, unstable=unstable)
                got = run_checks(repo)["l3.api_stable"]
                self.assertEqual(got.result, "fail")
                if unstable:
                    self.assertIn("verify", got.detail)

    def test_fail_on_malformed_measurements(self):
        repo = api_repo()
        write(repo, MEASURED, '{"stability": {"runs": "3", "unstable": []}}')
        self.assertEqual(results(repo)["l3.api_stable"], "fail")

    def test_never_na_or_unknown(self):
        repo = api_repo()
        no_contract(repo)
        write(repo, "svc/server_test.go", "package svc\n")
        self.assertEqual(results(repo)["l3.api_stable"], "fail")


class SabotageTest(unittest.TestCase):
    def test_pass_when_every_mutation_caught(self):
        repo = api_repo()
        write_measured(repo)
        self.assertEqual(results(repo)["l3.api_sabotage_caught"], "pass")

    def test_fail_when_one_missed_or_none_recorded(self):
        for sabotage in ([{"mutation": "renamed a field", "caught": True},
                          {"mutation": "changed a success status", "caught": False}], []):
            with self.subTest(sabotage=sabotage):
                repo = api_repo()
                write_measured(repo, sabotage=sabotage)
                got = run_checks(repo)["l3.api_sabotage_caught"]
                self.assertEqual(got.result, "fail")
                if sabotage:
                    self.assertIn("changed a success status", got.detail)

    def test_fail_without_measurements(self):
        self.assertEqual(results(api_repo())["l3.api_sabotage_caught"], "fail")

    def test_never_na_or_unknown(self):
        repo = api_repo()
        no_contract(repo)
        write(repo, "svc/server_test.go", "package svc\n")
        self.assertEqual(results(repo)["l3.api_sabotage_caught"], "fail")


class HeldOut9ApiTest(unittest.TestCase):
    """The adapters' check on public-repo shapes."""

    def test_a_validator_counts_only_against_this_components_contract(self):
        # SCIM tests validate outbound requests against vendored RFC schemas, not schema.yml
        repo = api_repo()
        write(repo, "svc/tests/test_contract.py",
              'from jsonschema import validate\n\ndef test_x():\n'
              '    validate({}, open("schemas/scim-user.schema.json").read())\n')
        got = run_checks(repo)["l3.api_contract_tests"]
        self.assertEqual(got.result, "fail")
        self.assertIn("svc/tests/test_contract.py", got.detail)
        # the contract named, or a schema taken from the app, counts
        (repo / "svc/tests/test_contract.py").unlink()
        # (a new file name each time: the scan reads each file once per process)
        for n, body in enumerate(('import openapi_core\nSPEC = "svc/openapi.yaml"\n',
                                  "import schemathesis\nschema = schemathesis.openapi.from_asgi('/openapi.json', app)\n")):
            write(repo, f"svc/tests/test_c{n}.py", body)
            self.assertEqual(results(repo)["l3.api_contract_tests"], "pass", body)
            (repo / f"svc/tests/test_c{n}.py").unlink()
        # a longer file name that only ends the same way is another file
        write(repo, "svc/tests/test_c9.py", 'import openapi_core\nSPEC = "old-openapi.yaml"\n')
        self.assertEqual(results(repo)["l3.api_contract_tests"], "fail")

    def test_json_schemas_are_not_the_contract_next_to_an_openapi_document(self):
        repo = api_repo()
        write(repo, "svc/scim-user.schema.json", '{"$schema": "http://json-schema.org/draft-07/schema#"}\n')
        write(repo, "svc/api.proto", 'syntax = "proto3";\nservice Api {\n}\n')
        got = run_checks(repo)["l3.api_contract_present"]
        self.assertIn("svc/openapi.yaml", got.detail)
        self.assertIn("svc/api.proto", got.detail)
        self.assertNotIn("scim-user", got.detail)

    def test_a_contract_elsewhere_counts_when_its_paths_match_the_route_folders(self):
        # a file-based route (src/api/admin/products/route.ts), its spec under www/.../specs/admin/openapi.yaml
        repo = api_repo()
        no_contract(repo)
        spec = ("openapi: 3.0.0\npaths:\n  /admin/products:\n    get:\n      responses:\n        '200':\n"
                "          description: ok\n  /admin/products/{id}:\n    get:\n      responses:\n"
                "        '200':\n          description: ok\n")
        write(repo, "www/specs/admin/openapi.yaml", spec)
        got = run_checks(repo)["l3.api_contract_present"]
        self.assertEqual(got.result, "fail")
        self.assertIn("www/specs/admin/openapi.yaml", got.detail)
        self.assertIn("verify.contract", got.remedy)
        write(repo, "svc/api/admin/products/route.ts", "export const GET = () => 1\n")
        got = run_checks(repo)
        self.assertEqual(got["l3.api_contract_present"].result, "pass")
        self.assertIn("outside the component", got["l3.api_contract_present"].detail)
        self.assertNotEqual(got["l3.api_contract_complete"].result, "na")


def gen_job(*steps: str) -> str:
    return "on: [pull_request]\njobs:\n  gen:\n    runs-on: x\n    steps:\n" + "".join(
        f"      - run: {s}\n" for s in steps)


class HeldOut9DriftTest(unittest.TestCase):
    """l3.api_contract_drift reads CI and a drift command must exist."""

    def test_ci_regenerating_then_diffing_the_contract_in_one_job_passes(self):
        repo = api_repo()
        write(repo, "Makefile", "gen-build:\n\tpython -m manage build_schema\n")
        write(repo, ".github/workflows/ci.yml",
              gen_job("make gen-build", "git diff --exit-code -- svc/openapi.yaml blueprints/"))
        got = run_checks(repo)["l3.api_contract_drift"]
        self.assertEqual(got.result, "pass", got.detail)
        self.assertIn("ci.yml: make gen-build then git diff --exit-code -- svc/openapi.yaml", got.detail)

    def test_no_credit_without_both_steps_in_one_job(self):
        for wf in (gen_job("git diff --exit-code -- svc/openapi.yaml"),  # nothing regenerates it
                   gen_job("make gen-build", "git diff --exit-code -- other/openapi.yaml"),  # another file
                   gen_job("make gen-build", "git diff -- svc/openapi.yaml"),  # never fails
                   gen_job("make gen-build") + "  diff:\n    runs-on: x\n    steps:\n"
                   "      - run: git diff --exit-code -- svc/openapi.yaml\n"):  # two jobs
            with self.subTest(wf):
                repo = api_repo()
                write(repo, "Makefile", "gen-build:\n\tpython -m manage build_schema\n")
                write(repo, ".github/workflows/ci.yml", wf)
                self.assertEqual(results(repo)["l3.api_contract_drift"], "fail")

    def test_a_compare_script_no_ci_runs_is_named(self):
        # scripts/verify-openapi.sh, which ci.yml never runs
        repo = api_repo()
        write(repo, "scripts/verify-openapi.sh", "#!/bin/sh\ndiff a b\n")
        got = run_checks(repo)["l3.api_contract_drift"]
        self.assertEqual(got.result, "fail")
        self.assertIn("no CI job runs it: scripts/verify-openapi.sh", got.detail)
        self.assertIn("Register scripts/verify-openapi.sh as commands.drift", got.remedy)

    def test_a_drift_command_must_name_something_that_exists(self):
        repo = api_repo()
        write(repo, "package.json", '{"scripts": {"oas:check": "oasdiff breaking a b"}}')
        write(repo, "scripts/drift.sh", "#!/bin/sh\n")
        for cmd, ok in (("bash scripts/drift.sh", True), ("bash scripts/gone.sh", False),
                        ("python3 svc/app.py --dump | diff - svc/openapi.yaml", True),
                        ("python3 svc/dump.py", False), ("npm run oas:check", True), ("npm run oas:gone", False),
                        ("oasdiff breaking a b", True)):
            with self.subTest(cmd):
                got = run_checks(repo, component_of(repo, {"drift": cmd}))["l3.api_contract_drift"]
                self.assertEqual(got.result, "pass" if ok else "fail", got.detail)
                if not ok:
                    self.assertIn("does not exist", got.detail)


if __name__ == "__main__":
    unittest.main()
