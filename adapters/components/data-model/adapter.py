"""Data-model component: a schema, a drift check, migrations that apply, property tests, compat fixtures, stability,
sabotage.

Reads the component's config, its owned files (through slopdr.assets: file names, file heads, and imports or calls
in test files), the files listed under verify.compat_dir, and .slop-dr/verify/<name>/measured.json. Starts no process.
A declared schema path is verify.contract, as for the api adapter.
"""
import posixpath
import re
from pathlib import Path

from slopdr import assets
from slopdr.adapters import (
    Check,
    ci_evidence,
    diff_gate,
    id_list,
    layer3_checks,
    listed_json,
    measured_sabotage,
    measured_stability,
    owned_files,
    runs_a_step,
)

runnable = runs_a_step  # any step verify.py ci runs (verify, drift, migrate, a snapshot) counts for l3.verify_in_ci

VERIFY_INIT = "/slop-dr:verify-init"
SCAFFOLD = "the data-model adapter's scaffold.md"


def _ids(items) -> str:
    return id_list(items, sort=False)


def _norm(p: str) -> str:
    return posixpath.normpath(p.strip("/"))


# CI evidence (ci_evidence): a check that fails when the models and the migrations differ
DRIFT_CHECKS = [r"\bmakemigrations\b(?=.*\s--check\b)", r"\balembic\s+(?:-\S+\s+\S+\s+)*check\b",
                r"\bprisma\s+migrate\s+diff\b(?=.*\s--exit-code\b)", r"\b(?:flask|superset)\s+db\s+check\b",
                r"\bdrizzle-kit\s+check\b"]
# or a migration generator, then a diff that fails on what it wrote, in one job
GENERATE_THEN_DIFF = [(r"\bmakemigrations\b(?!.*\s--check\b)|\balembic\s+revision\b.*\s--autogenerate\b"
                      r"|\bmigrat\w*:generate\b|\bdrizzle-kit\s+generate\b"), diff_gate()]
# a command that applies the migrations, counted only in a job with a database (services:, or containers)
MIGRATE = [r"\bmanage(?:\.py)?\s+migrate\b(?!.*\s--(?:check|plan)\b)", r"\bdjango-admin\s+migrate\b",
           r"\balembic\s+(?:-\S+\s+\S+\s+)*upgrade\b", r"\b(?:flask|superset)\s+db\s+upgrade\b",
           r"\bprisma\s+migrate\s+(?:deploy|dev|reset)\b", r"\bmigration:run\b", r"\bknex\s+migrate:latest\b",
           r"\bsequelize(?:-cli)?\s+db:migrate\b", r"\bdrizzle-kit\s+migrate\b"]


# a migration tool whose migrations are .sql files it writes and applies itself (Prisma, Drizzle): not plain SQL
SQL_TOOLS = re.compile(r"(?:^|/)(?:schema\.prisma|drizzle\.config\.\w+)$")
PLAIN_DRIFT = ("Pin the schema the migrations build: a verify.snapshots entry whose file is a dump of the schema "
               "after every migration is applied to a scratch database, as {} describes.")


def _plain_sql(files: list[str], migrations: list[str]) -> bool:
    """Hand-written .sql migrations with no migration tool in the repo: no ORM's drift check exists for them, and
    whatever applies them (a test, a script) is the repo's own."""
    return bool(migrations) and all(m.endswith(".sql") for m in migrations) and not any(
        SQL_TOOLS.search(f) for f in files)


def _schemas(repo: Path, files: list[str], owned: list[str], declared) -> tuple[str, list[str]]:
    """(status, paths): "pass" with the schema files (migrations included), "fail" with the declared path git does
    not list (or []), "unknown" with the test files the scan could not read."""
    if declared:
        status, paths = assets.result(repo, owned, "data_schema", [declared], listed=files)
        p = _norm(declared)
        return (status, paths) if status != "pass" else ("pass", [p] + [f for f in files if f.startswith(p + "/")])
    found = sorted(set(assets.scan(repo, owned, "migrations") + assets.scan(repo, owned, "data_schema")
                       + assets.scan(repo, owned, "contract")))
    if found:
        return "pass", found
    rest = assets.unscanned(owned)
    return ("unknown", rest) if rest else ("fail", [])


def checks(repo: Path, files: list[str], component: dict, ci: str, components: list[dict] | None = None) -> list[Check]:
    name = component["name"]
    commands, verify = component["commands"], component["verify"]
    owned = owned_files(files, component)
    status, schemas = _schemas(repo, files, owned, verify.get("contract"))
    migrations = assets.scan(repo, owned, "migrations")
    # na only when a schema was found and has no migrations: a declared schema, or a scan that could not read
    # every test file, may hide migrations in a layout the scan does not know (goose, plain numbered .sql), and a
    # kind a person set with no schema found at all is a scan miss, so those fail instead
    none = not migrations and not verify.get("contract") and status == "pass"
    plain = _plain_sql(files, migrations)
    rows = [("l3.dm_schema_found", 1, status == "pass", False,
             f"the schema: {_ids(schemas)}" if status == "pass"
             else f"the declared schema is not listed by git: {_ids(schemas)}" if schemas and status == "fail"
             else "no migration folder or schema file (Prisma, Avro, JSON Schema, protobuf) among the component's files",
             (f"Commit the data model's schema or migrations, or set verify.contract to the schema's path, as "
              f"{SCAFFOLD} describes."),
             status == "unknown" and f"no schema or migration found, but these test files are in a language the scan "
                                     f"cannot read: {_ids(schemas)}",
             ("Set verify.contract to the schema's path, or settle this check with a \"declared\" entry "
              "(see /slop-dr:audit)."))]

    drift = commands.get("drift")
    # with hand-written SQL the pinned schema is a dump the scaffold has the person commit, not a file the scan
    # finds: a committed .sql file, or a snapshot whose command applies the migrations through the scratch wrapper
    snaps = [s["name"] for s in verify.get("snapshots") or [] if _norm(s["file"]) in schemas or plain and (
        _norm(s["file"]) in files and (s["file"].endswith(".sql") or "scratch_db" in str(s.get("command"))))]
    configured = bool(drift or snaps)
    in_ci = None if configured or none else (ci_evidence(repo, files, component, DRIFT_CHECKS)
                                             or ci_evidence(repo, files, component, GENERATE_THEN_DIFF, same_job=True))
    drifted = configured or bool(in_ci)
    lost = "" if status == "pass" else "; no schema or migrations were found, so set verify.contract to the schema"
    rows.append(("l3.dm_drift", 2, drifted, not drifted and none,
                 "not checked: no migrations and no snapshot of a generated schema" if not drifted and none
                 else "commands.drift is set" if drift
                 else f"the verify.snapshots entry {_ids(snaps)} pins the schema file" if snaps
                 else f"CI checks the models against the migrations: {in_ci}" if in_ci
                 else "neither commands.drift nor a verify.snapshots entry whose file is the schema (hand-written "
                      "SQL migrations have no models to check them against)" if plain
                 else "neither commands.drift, a verify.snapshots entry whose file is the schema, nor a CI job that "
                      "checks the models against the migrations" + lost,
                 (PLAIN_DRIFT.format(SCAFFOLD) if plain else
                  f"Register the repo's existing models-against-migrations check (makemigrations --check, alembic "
                  f"check, prisma migrate diff --exit-code, drizzle-kit check) as commands.drift, as {SCAFFOLD} "
                  "describes." + (" If the schema lives outside the component's paths, set verify.contract to it."
                                  if lost else ""))))

    migrate = commands.get("migrate")
    applied = None if migrate or none else ci_evidence(repo, files, component, MIGRATE, service_db=True)
    rows.append(("l3.dm_migrations_apply", 2, bool(migrate or applied), not migrate and none,
                 "commands.migrate is set" if migrate else "not checked: no migrations found" if none
                 else f"CI applies the migrations to a service database: {applied}" if applied
                 else f"migrations found ({_ids(migrations)}) but commands.migrate is not set, and no CI job applies "
                      f"them to a service database" if migrations
                 else "commands.migrate is not set" + (lost or ", and the schema is declared or the scan is incomplete"),
                 (f"Register a command that applies every migration, in order, to a scratch database it creates as "
                  f"commands.migrate, as {SCAFFOLD} describes."
                  + (" If the schema lives outside the component's paths, set verify.contract to it." if lost else "")),
                 # hand-written SQL is applied by the repo's own code (a test, a script): the audit cannot see whether
                 # CI does it, so it does not say CI never does
                 plain and not migrate and not applied and (
                     f"migrations found ({_ids(migrations)}) are hand-written SQL with no migration tool, and the "
                     f"audit cannot see how they are applied: a test or script CI runs may apply them "
                     f"(commands.migrate is not set)"),
                 ("Set commands.migrate to the command that applies every migration, in order, to a scratch "
                  "database (the repo's own runner, or the test that does it), with /slop-dr:verify-init; or, where a "
                  "test CI runs already applies them, declare this check with that line as evidence.")))

    p_status, p_paths = assets.result(repo, owned, "property_tests", verify.get("property_tests"), listed=files)
    if p_status != "pass" and not verify.get("property_tests"):
        # tests often live outside the models' folders (<app>/tests/): the repo's property tests that
        # import one of the component's files count too
        mine = set(owned)
        tests = [f for f in files if f not in mine and assets._test_file(f) and f.endswith(assets.PY + assets.JS)]
        elsewhere = [f for f in assets.scan(repo, tests, "property_tests") if assets.imports_owned(repo, f, owned)]
        if elsewhere:
            p_status, p_paths = "pass", elsewhere
    rows.append(("l3.dm_property_tests", 3, p_status == "pass", False,
                 f"property tests: {_ids(p_paths)}" if p_status == "pass"
                 else f"declared property tests not listed by git: {_ids(p_paths)}" if p_paths
                 else "no test file uses Hypothesis (@given) or fast-check (fc.assert, fc.property)",
                 (f"Add a property test (save then load, serialise then parse) with a tool the repo already depends "
                  f"on, and run it in commands.verify, as {SCAFFOLD} describes."),
                 p_status == "unknown" and f"no property test found, but these test files are in a language the scan "
                                           f"cannot read: {_ids(p_paths)}",
                 ("Set verify.property_tests to the property tests' paths, or settle this check with a \"declared\" "
                  "entry (see /slop-dr:audit).")))

    compat_dir = verify.get("compat_dir")
    held = [f for f in files if f.startswith(_norm(compat_dir) + "/")] if compat_dir else []
    rows.append(("l3.dm_compat_fixtures", 3, bool(held), False,
                 f"{len(held)} compat fixtures in {_norm(compat_dir)}" if held
                 else f"{compat_dir} holds no file listed by git" if compat_dir else "verify.compat_dir is not set",
                 (f"Commit samples of data in older shapes to a folder, set it as verify.compat_dir, and load them in "
                  f"the repo's tests, as {SCAFFOLD} describes.")))

    measured = listed_json(repo, files, f".slop-dr/verify/{name}/measured.json")
    hint = (f".slop-dr/verify/{name}/measured.json is missing or malformed; run the measure step: "
            f"python3 .slop-dr/bin/verify.py measure --component {name}")
    stable, stable_detail = measured_stability(measured, hint)
    rows.append(("l3.dm_stable", 3, stable, False, stable_detail,
                 f"Run the measure step in {SCAFFOLD} with {VERIFY_INIT}, then fix what it reports."))
    caught, sabotage_detail = measured_sabotage(measured, hint, sort=False)
    rows.append(("l3.dm_sabotage_caught", 3, caught, False, sabotage_detail,
                 (f"Run the sabotage test in {SCAFFOLD} (drop a not-null or unique constraint, widen a field's type, "
                  f"edit an old migration in place) and harden the suite until every mutation fails it.")))
    return layer3_checks(component, rows)
