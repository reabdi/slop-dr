import json
import unittest
from pathlib import Path

from slopdr import audit
from slopdr.adapters import ADAPTERS_ROOT, load_component_adapters, runs_a_step
from slopdr.check import list_files
from slopdr.config import DECLARABLE, load_config
from tests.helpers import fixture

MEASURED = ".slop-dr/verify/store/measured.json"
MIGRATION = "store/migrations/0001_initial.py"
TEST = "store/tests/test_roundtrip.py"
IDS = ["l3.dm_schema_found", "l3.dm_drift", "l3.dm_migrations_apply", "l3.dm_property_tests",
       "l3.dm_compat_fixtures", "l3.dm_stable", "l3.dm_sabotage_caught"]
PLAIN_TEST = "def test_ok():\n    assert True\n"


def dm_repo() -> Path:
    return fixture("dm_repo")


def write(repo: Path, rel: str, text: str) -> None:
    (repo / rel).parent.mkdir(parents=True, exist_ok=True)
    (repo / rel).write_text(text)


def component_of(repo: Path, commands=None, **verify) -> dict:
    component = load_config(repo)["components"][0]
    component["commands"].update(commands or {})
    component["verify"].update(verify)
    return component


def run_checks(repo: Path, component: dict | None = None) -> dict:
    adapter = load_component_adapters()["data-model"]
    return {c.id: c for c in adapter.module.checks(repo, list_files(repo), component or component_of(repo), "")}


def results(repo: Path, component: dict | None = None) -> dict[str, str]:
    return {cid: c.result for cid, c in run_checks(repo, component).items()}


def no_schema(repo: Path) -> None:
    (repo / MIGRATION).unlink()


def no_property_tests(repo: Path) -> None:
    write(repo, TEST, PLAIN_TEST)


def unscanned(repo: Path) -> None:
    write(repo, "store/store_test.go", "package store\n")


def write_measured(repo: Path, runs=3, unstable=(), sabotage=None) -> None:
    write(repo, MEASURED, json.dumps({"version": 1, "commit": None,
                                      "stability": {"runs": runs, "unstable": list(unstable)},
                                      "sabotage": sabotage if sabotage is not None
                                      else [{"mutation": "dropped a not-null constraint", "caught": True}]}))


class AdapterShapeTest(unittest.TestCase):
    def test_meta_and_hook(self):
        adapter = load_component_adapters()["data-model"]
        self.assertEqual(adapter.path, ADAPTERS_ROOT / "components" / "data-model")
        self.assertEqual(adapter.meta["map_headings"],
                         ["Entities", "Where it is stored", "Driving it", "What usually misleads"])
        self.assertIs(adapter.module.runnable, runs_a_step)

    def test_runnable_with_only_a_migrate_command(self):
        repo = dm_repo()
        component = component_of(repo, {"migrate": "python3 store/migrate.py"})
        del component["commands"]["verify"]
        self.assertTrue(load_component_adapters()["data-model"].module.runnable(component))

    def test_seven_layer_3_checks_with_their_rungs(self):
        got = run_checks(dm_repo())
        self.assertEqual(list(got), IDS)
        self.assertEqual([got[i].rung for i in IDS], [1, 2, 2, 3, 3, 3, 3])
        self.assertEqual({c.layer for c in got.values()}, {3})
        self.assertEqual({c.component for c in got.values()}, {"store"})

    def test_every_check_it_reports_unknown_is_declarable(self):
        for cid in ("l3.dm_schema_found", "l3.dm_property_tests"):
            self.assertIn(cid, DECLARABLE)

    def test_the_audit_runs_the_adapter_and_a_declaration_settles_unknown(self):
        repo = dm_repo()
        no_schema(repo)
        unscanned(repo)
        cfg = json.loads((repo / ".slop-dr/config.json").read_text())
        cfg["components"][0]["declared"] = {"l3.dm_schema_found": {
            "by": "person", "date": "2026-11-23", "result": "pass",
            "evidence": "store/store_test.go:1 `package store` tests the store"}}
        write(repo, ".slop-dr/config.json", json.dumps(cfg))
        got = {c["id"]: c for c in audit.run_audit(repo, write=False)["components"][0]["checks"]}
        self.assertEqual(got["l3.kind_set"]["result"], "pass")
        self.assertEqual(got["l3.dm_schema_found"]["result"], "pass")
        self.assertIn("(declared)", got["l3.dm_schema_found"]["detail"])

    def test_its_own_suite_in_ci_counts_for_verify_in_ci(self):
        repo = dm_repo()
        write(repo, ".github/workflows/ci.yml", "jobs:\n  t:\n    steps:\n      - run: python3 -m unittest "
                                                "discover -s store/tests\n")
        got = {c["id"]: c for c in audit.run_audit(repo, write=False)["components"][0]["checks"]}
        self.assertEqual(got["l3.verify_in_ci"]["result"], "pass")


class SchemaFoundTest(unittest.TestCase):
    def test_pass_on_a_migration_folder(self):
        got = run_checks(dm_repo())["l3.dm_schema_found"]
        self.assertEqual(got.result, "pass")
        self.assertIn(MIGRATION, got.detail)

    def test_pass_on_a_schema_file(self):
        for rel, text in (("store/schema.prisma", "model Order {\n  id Int @id\n}\n"),
                          ("store/order.avsc", '{"type": "record", "name": "Order", "fields": []}\n'),
                          ("store/order.schema.json", '{"type": "object"}\n'),
                          ("store/order.proto", 'syntax = "proto3";\n')):
            with self.subTest(rel):
                repo = dm_repo()
                no_schema(repo)
                write(repo, rel, text)
                self.assertEqual(results(repo)["l3.dm_schema_found"], "pass")

    def test_fail_when_none_found_and_scan_complete(self):
        repo = dm_repo()
        no_schema(repo)
        got = run_checks(repo)["l3.dm_schema_found"]
        self.assertEqual(got.result, "fail")
        self.assertTrue(got.remedy)

    def test_unknown_when_some_test_files_are_unscanned(self):
        repo = dm_repo()
        no_schema(repo)
        unscanned(repo)
        got = run_checks(repo)["l3.dm_schema_found"]
        self.assertEqual(got.result, "unknown")
        self.assertIn("store/store_test.go", got.detail)
        self.assertIn("declared", got.remedy)

    def test_declared_path_listed_passes_and_unlisted_fails(self):
        repo = dm_repo()
        no_schema(repo)
        unscanned(repo)
        write(repo, "schemas/order.sql", "CREATE TABLE orders (id INTEGER PRIMARY KEY);\n")
        got = run_checks(repo, component_of(repo, contract="schemas/order.sql"))["l3.dm_schema_found"]
        self.assertEqual(got.result, "pass")
        self.assertIn("schemas/order.sql", got.detail)
        got = run_checks(repo, component_of(repo, contract="schemas/gone.sql"))["l3.dm_schema_found"]
        self.assertEqual(got.result, "fail")
        self.assertIn("schemas/gone.sql", got.detail)

    def test_a_schema_named_only_in_a_readme_comment_or_lockfile_counts_for_nothing(self):
        repo = dm_repo()
        no_schema(repo)
        write(repo, "store/README.md", "The schema is in schema.prisma and migrations/0001_initial.py.\n")
        write(repo, "store/notes.py", "# see migrations/0001_initial.py and order.avsc\n")
        write(repo, "store/package-lock.json", '{"$schema": "http://json-schema.org/draft-07/schema"}\n')
        self.assertEqual(results(repo)["l3.dm_schema_found"], "fail")

    def test_never_na(self):
        repo = dm_repo()
        no_schema(repo)
        self.assertNotEqual(results(repo)["l3.dm_schema_found"], "na")


class DriftTest(unittest.TestCase):
    def test_fail_with_migrations_and_neither(self):
        got = run_checks(dm_repo())["l3.dm_drift"]
        self.assertEqual(got.result, "fail")
        self.assertTrue(got.remedy)

    def test_pass_with_a_drift_command(self):
        repo = dm_repo()
        got = results(repo, component_of(repo, {"drift": "python3 manage.py makemigrations --check"}))
        self.assertEqual(got["l3.dm_drift"], "pass")

    def test_pass_with_a_snapshot_of_the_generated_schema(self):
        repo = dm_repo()
        write(repo, "store/order.schema.json", '{"type": "object"}\n')
        snap = [{"name": "schema", "command": "python3 store/dump.py", "file": "./store/order.schema.json"}]
        self.assertEqual(results(repo, component_of(repo, snapshots=snap))["l3.dm_drift"], "pass")

    def test_fail_with_a_snapshot_of_something_else(self):
        repo = dm_repo()
        snap = [{"name": "help", "command": "python3 store/dump.py --help", "file": "store/help.txt"}]
        self.assertEqual(results(repo, component_of(repo, snapshots=snap))["l3.dm_drift"], "fail")

    def test_na_with_no_migrations_and_no_generated_schema(self):
        repo = dm_repo()
        no_schema(repo)
        write(repo, "store/order.schema.json", '{"type": "object"}\n')
        self.assertEqual(results(repo)["l3.dm_drift"], "na")

    def test_never_unknown(self):
        repo = dm_repo()
        unscanned(repo)
        self.assertEqual(results(repo)["l3.dm_drift"], "fail")

    def test_not_na_when_the_schema_is_declared_or_the_scan_incomplete(self):
        repo = dm_repo()
        no_schema(repo)
        write(repo, "db/0001_init.sql", "-- +goose Up\nCREATE TABLE t (id INTEGER);\n")
        got = results(repo, component_of(repo, contract="db"))
        self.assertEqual((got["l3.dm_drift"], got["l3.dm_migrations_apply"]), ("fail", "fail"))
        unscanned(repo)
        got = results(repo)
        self.assertEqual(got["l3.dm_schema_found"], "unknown")
        self.assertEqual((got["l3.dm_drift"], got["l3.dm_migrations_apply"]), ("fail", "fail"))


class MigrationsApplyTest(unittest.TestCase):
    def test_pass_with_a_migrate_command(self):
        repo = dm_repo()
        got = results(repo, component_of(repo, {"migrate": "python3 store/migrate.py --scratch"}))
        self.assertEqual(got["l3.dm_migrations_apply"], "pass")

    def test_fail_with_migrations_and_no_migrate_command(self):
        got = run_checks(dm_repo())["l3.dm_migrations_apply"]
        self.assertEqual(got.result, "fail")
        self.assertTrue(got.remedy)

    def test_na_with_no_migrations(self):
        repo = dm_repo()
        no_schema(repo)
        write(repo, "store/schema.prisma", "model Order {\n  id Int @id\n}\n")
        self.assertEqual(results(repo)["l3.dm_migrations_apply"], "na")

    def test_never_unknown(self):
        repo = dm_repo()
        unscanned(repo)
        self.assertEqual(results(repo)["l3.dm_migrations_apply"], "fail")


class PropertyTestsTest(unittest.TestCase):
    def test_pass_on_a_hypothesis_test(self):
        got = run_checks(dm_repo())["l3.dm_property_tests"]
        self.assertEqual(got.result, "pass")
        self.assertIn(TEST, got.detail)

    def test_pass_on_a_fast_check_test(self):
        repo = dm_repo()
        no_property_tests(repo)
        write(repo, "store/order.test.ts", "import fc from 'fast-check';\n"
                                           "fc.assert(fc.property(fc.integer(), (n) => n === n));\n")
        self.assertEqual(results(repo)["l3.dm_property_tests"], "pass")

    def test_fail_when_none_and_scan_complete(self):
        repo = dm_repo()
        no_property_tests(repo)
        got = run_checks(repo)["l3.dm_property_tests"]
        self.assertEqual(got.result, "fail")
        self.assertTrue(got.remedy)

    def test_unknown_when_scan_incomplete(self):
        repo = dm_repo()
        no_property_tests(repo)
        unscanned(repo)
        got = run_checks(repo)["l3.dm_property_tests"]
        self.assertEqual(got.result, "unknown")
        self.assertIn("store/store_test.go", got.detail)

    def test_declared_paths_pass_when_listed_and_fail_when_not(self):
        repo = dm_repo()
        no_property_tests(repo)
        unscanned(repo)
        self.assertEqual(results(repo, component_of(repo, property_tests=["store/store_test.go"]))
                         ["l3.dm_property_tests"], "pass")
        got = run_checks(repo, component_of(repo, property_tests=["store/store_test.go", "store/gone_test.go"]))
        self.assertEqual(got["l3.dm_property_tests"].result, "fail")
        self.assertIn("store/gone_test.go", got["l3.dm_property_tests"].detail)

    def test_a_signal_in_a_comment_readme_lockfile_or_string_counts_for_nothing(self):
        repo = dm_repo()
        write(repo, TEST, '# from hypothesis import given\nNOTE = "@given"\n\n' + PLAIN_TEST)
        write(repo, "store/README.md", "We use `from hypothesis import given` and fast-check.\n")
        write(repo, "store/package-lock.json", '{"packages": {"node_modules/fast-check": {}}}\n')
        self.assertEqual(results(repo)["l3.dm_property_tests"], "fail")

    def test_an_import_outside_a_test_file_counts_for_nothing(self):
        repo = dm_repo()
        no_property_tests(repo)
        write(repo, "store/gen.py", "from hypothesis import given\n\n@given()\ndef f():\n    pass\n")
        self.assertEqual(results(repo)["l3.dm_property_tests"], "fail")

    def test_never_na(self):
        repo = dm_repo()
        no_schema(repo)
        no_property_tests(repo)
        self.assertNotEqual(results(repo)["l3.dm_property_tests"], "na")


class CompatFixturesTest(unittest.TestCase):
    def test_pass_when_the_dir_holds_a_listed_file(self):
        repo = dm_repo()
        write(repo, "store/tests/compat/order_v1.json", '{"id": 1, "total": 5}\n')
        got = run_checks(repo, component_of(repo, compat_dir="store/tests/compat/"))["l3.dm_compat_fixtures"]
        self.assertEqual(got.result, "pass")
        self.assertIn("store/tests/compat", got.detail)

    def test_fail_when_unset(self):
        got = run_checks(dm_repo())["l3.dm_compat_fixtures"]
        self.assertEqual(got.result, "fail")
        self.assertTrue(got.remedy)

    def test_fail_when_empty_or_missing(self):
        repo = dm_repo()
        (repo / "store/tests/compat").mkdir()
        write(repo, "store/tests/compat_notes.txt", "not in the dir\n")
        for d in ("store/tests/compat", "store/gone"):
            with self.subTest(d):
                self.assertEqual(results(repo, component_of(repo, compat_dir=d))["l3.dm_compat_fixtures"], "fail")

    def test_never_na_or_unknown(self):
        repo = dm_repo()
        no_schema(repo)
        unscanned(repo)
        self.assertEqual(results(repo)["l3.dm_compat_fixtures"], "fail")


class StableTest(unittest.TestCase):
    def test_fail_without_measurements(self):
        got = run_checks(dm_repo())["l3.dm_stable"]
        self.assertEqual(got.result, "fail")
        self.assertIn("measure", got.detail)

    def test_pass_with_three_runs_and_no_unstable_step(self):
        repo = dm_repo()
        write_measured(repo, runs=3)
        self.assertEqual(results(repo)["l3.dm_stable"], "pass")

    def test_fail_with_unstable_steps_or_fewer_runs(self):
        for runs, unstable in ((3, ["migrate"]), (2, [])):
            with self.subTest(runs=runs, unstable=unstable):
                repo = dm_repo()
                write_measured(repo, runs=runs, unstable=unstable)
                got = run_checks(repo)["l3.dm_stable"]
                self.assertEqual(got.result, "fail")
                if unstable:
                    self.assertIn("migrate", got.detail)

    def test_fail_on_malformed_measurements(self):
        repo = dm_repo()
        write(repo, MEASURED, '{"stability": {"runs": "3", "unstable": []}}')
        self.assertEqual(results(repo)["l3.dm_stable"], "fail")

    def test_never_na_or_unknown(self):
        repo = dm_repo()
        no_schema(repo)
        unscanned(repo)
        self.assertEqual(results(repo)["l3.dm_stable"], "fail")


class SabotageTest(unittest.TestCase):
    def test_pass_when_every_mutation_caught(self):
        repo = dm_repo()
        write_measured(repo)
        self.assertEqual(results(repo)["l3.dm_sabotage_caught"], "pass")

    def test_fail_when_one_missed_or_none_recorded(self):
        for sabotage in ([{"mutation": "dropped a unique constraint", "caught": True},
                          {"mutation": "edited an old migration", "caught": False}], []):
            with self.subTest(sabotage=sabotage):
                repo = dm_repo()
                write_measured(repo, sabotage=sabotage)
                got = run_checks(repo)["l3.dm_sabotage_caught"]
                self.assertEqual(got.result, "fail")
                if sabotage:
                    self.assertIn("edited an old migration", got.detail)

    def test_fail_without_measurements(self):
        self.assertEqual(results(dm_repo())["l3.dm_sabotage_caught"], "fail")

    def test_never_na_or_unknown(self):
        repo = dm_repo()
        no_schema(repo)
        unscanned(repo)
        self.assertEqual(results(repo)["l3.dm_sabotage_caught"], "fail")


def ci_job(*steps: str, services: bool = False) -> str:
    svc = "    services:\n      postgres:\n        image: postgres\n" if services else ""
    return ("on: [pull_request]\njobs:\n  db:\n    runs-on: x\n" + svc + "    steps:\n"
            + "".join(f"      - run: {s}\n" for s in steps))


class HeldOut9DataModelTest(unittest.TestCase):
    """The adapters' check on public-repo shapes."""

    def test_typeorm_and_sql_migrations_are_found(self):
        # legacy-typeorm-migrations-*/ classes, ClickHouse .sql files under migrations/
        repo = dm_repo()
        no_schema(repo)
        write(repo, "store/typeorm/legacy-typeorm-migrations-x/1700-add.ts",
              "export class Add1700 implements MigrationInterface {\n  async up() {}\n  async down() {}\n}\n")
        write(repo, "store/clickhouse/migrations/001-create.sql", "CREATE TABLE t (id Int32);\n")
        write(repo, "store/migrations/1-init.ts", "export async function up() {}\nexport async function down() {}\n")
        write(repo, "store/workspace-migration/util.ts", "export const up = () => 1\n")  # not a migration
        got = run_checks(repo)["l3.dm_schema_found"]
        self.assertEqual(got.result, "pass")
        for f in ("1700-add.ts", "001-create.sql", "migrations/1-init.ts"):
            self.assertIn(f, got.detail)
        self.assertNotIn("util.ts", got.detail)

    def test_no_schema_found_makes_drift_and_migrate_fail_never_na(self):
        repo = dm_repo()
        no_schema(repo)
        got = run_checks(repo)
        self.assertEqual(got["l3.dm_schema_found"].result, "fail")
        for cid in ("l3.dm_drift", "l3.dm_migrations_apply"):
            self.assertEqual(got[cid].result, "fail", cid)
            self.assertIn("verify.contract", got[cid].remedy)

    def test_ci_drift_checks_count(self):
        for wf in (ci_job("python manage.py makemigrations --check --dry-run"),
                   ci_job("alembic check"), ci_job("npx prisma migrate diff --from-migrations m --exit-code"),
                   ci_job("npx nx database:migrate:generate server -- --name x || true",
                          "if ! git diff --quiet; then exit 1; fi")):
            with self.subTest(wf):
                repo = dm_repo()
                write(repo, ".github/workflows/ci.yml", wf)
                got = run_checks(repo)["l3.dm_drift"]
                self.assertEqual(got.result, "pass", got.detail)
                self.assertIn("ci.yml: ", got.detail)
        for wf in (ci_job("python manage.py makemigrations"),  # writes, fails on nothing
                   ci_job("npx prisma migrate diff --from-migrations m"),
                   ci_job("npx nx database:migrate:generate server") + "  other:\n    runs-on: x\n    steps:\n"
                   "      - run: git diff --quiet\n"):
            with self.subTest(wf):
                repo = dm_repo()
                write(repo, ".github/workflows/ci.yml", wf)
                self.assertEqual(results(repo)["l3.dm_drift"], "fail")

    def test_ci_applying_migrations_counts_only_against_a_service_database(self):
        for cmd in ("uv run python manage.py migrate", "superset db upgrade", "alembic upgrade head",
                    "npx prisma migrate deploy"):
            with self.subTest(cmd):
                repo = dm_repo()
                write(repo, ".github/workflows/ci.yml", ci_job(cmd, services=True))
                got = run_checks(repo)["l3.dm_migrations_apply"]
                self.assertEqual(got.result, "pass", got.detail)
                self.assertIn(f"ci.yml: {cmd}", got.detail)
                # a deploy job with no database of its own may migrate a real one
                write(repo, ".github/workflows/ci.yml", ci_job(cmd))
                self.assertEqual(results(repo)["l3.dm_migrations_apply"], "fail")
        repo = dm_repo()
        write(repo, ".github/workflows/ci.yml", ci_job("docker compose up -d", "python manage.py migrate"))
        self.assertEqual(results(repo)["l3.dm_migrations_apply"], "pass")
        write(repo, ".github/workflows/ci.yml", ci_job("python manage.py migrate --check", services=True))
        self.assertEqual(results(repo)["l3.dm_migrations_apply"], "fail")

    def test_property_tests_elsewhere_that_import_the_models_count(self):
        # the models are the component, their tests live in <app>/tests/
        repo = dm_repo()
        no_property_tests(repo)
        prop = "from hypothesis import given, strategies as st\n{}\n\n@given(st.integers())\ndef test_x(i):\n    pass\n"
        write(repo, "tests/test_other.py", prop.format("import json"))
        self.assertEqual(results(repo)["l3.dm_property_tests"], "fail")
        write(repo, "tests/test_orders.py", prop.format("from store.models import Order"))
        got = run_checks(repo)["l3.dm_property_tests"]
        self.assertEqual(got.result, "pass")
        self.assertIn("tests/test_orders.py", got.detail)
        self.assertNotIn("test_other", got.detail)


if __name__ == "__main__":
    unittest.main()
