# Data-model component: proving a change

Use this for each changed component with `"kind": "data-model"` in `plan.json`. The plan gives the evidence
directory (`evidence_dir`), and for each component the map files that match its changed files, with the entities in
each. Read `.claude/skills/verify-<component>/SKILL.md` first: its commands and its "When the schema changes on
purpose" steps are the standard this evidence must meet. Run every command from the repository root. Below,
`<evidence dir>` is the plan's `evidence_dir` and `scratch_db` is
`python3 .claude/skills/verify-<component>/scratch_db.py`.

The audit grades the setup from committed files (`l3.dm_schema_found`, `l3.dm_drift`, `l3.dm_migrations_apply`,
`l3.dm_property_tests`, `l3.dm_compat_fixtures`, `l3.dm_stable`, `l3.dm_sabotage_caught`); this evidence grades the
change. When a step below needs something one of those checks says is missing, record the gap and point the person
at the scaffold's harden table.

**Never point a migration or a test at a real database.** Every command here that needs a database runs through
`scratch_db` or the test runner's own test database. Do not run a migrate command by hand against the database in
the app's settings or `.env`. When you cannot tell where a command connects, do not run it.

## What may leave the evidence folder

The component is sensitive unless the plan says `"sensitive": false`. Tests may seed from real data, so for a
sensitive component:

- Failing examples, test output and migration output stay in `<evidence dir>`, which git ignores.
- Your replies, commits, maps, and `exercised.json` may name tests, entities, fields, migrations, step statuses and
  counts. Nothing else. Never quote a failing example, a row, a fixture value or a database error message that
  holds a value. Describe what you saw in words, such as "the round trip fails for an order whose note is empty".
- New fixtures and test data hold invented values only.

For a component that is not sensitive, you may quote a failing example and test output, a few lines at a time.

## 1. Check the map still describes the change

For each entity in the plan's `maps`, read its entry in the map and the change. Decide whether the change alters
what the entry says: a field added, removed or renamed, a rule added or relaxed, a new entity, a new migration.
When it does, update the entry in the same change, tell the person, and check the new behaviour. When the change
adds an entity no entry describes, add an entry.

## 2. Deterministic checks

```bash
python3 .slop-dr/bin/verify.py ci --component <component> --evidence <evidence dir>
```

It runs the tests, the drift check and every migration on a scratch database, and writes
`<evidence dir>/verify.json`, which the summary reads. It must exit 0.

- `fail <component> drift`: the models and the migrations no longer agree. When the change meant to alter the
  schema, generate the migration with the skill's make-migration command, read it, and commit it in this change.
  When it did not, the change altered a model by mistake: tell the person.
- `fail <component> migrate`: a migration does not apply from empty. Fix the migration this change added. Never
  edit, squash or regenerate a migration already committed on the main branch; when the change edited one, that is
  a finding: tell the person, and propose a new migration instead.
- `fail <component> snapshot:<name>`: the generated schema differs from the committed one. Regenerate it only when
  the change meant to alter the schema, and commit it in this change.
- `fail <component> verify`: a test failed. When it is a property test, save its failing example (step 3) before
  anything else. Change a test's expectation only when the person confirms the new behaviour is intended.

## 3. Exercise each planned entity

For every entity in the plan's `maps` for this component, open its map file. When the map's frontmatter lists the
entity under `unreachable`, record it as `unreachable` with that reason code without running it (step 4), unless
this machine does have what it needs. Run every other entity's tests as its "Driving it" section says, and check:

- **The rule holds.** For a rule the change added or relaxed, a test writes a value that breaks it and expects the
  database (not only the code) to refuse it, and one that keeps it and expects it saved.
- **The round trip holds.** The entity's property test covers every field the change added; extend its strategy
  when it does not, drawing values at the edge of the new rule.
- **Old shapes still load.** When the change alters a shape already stored, a compat fixture in
  `verify.compat_dir` holds the old shape, with invented values, and the compat test passes.
- **The migration applies.** `pass <component> migrate` in step 2 covers it. When the migration moves data (a
  rename, a backfill), also run it through `scratch_db` on a scratch database seeded with a few invented rows in
  the old shape, and check them afterwards.

**Failing examples.** When a property test fails, run it alone with the repo's own runner and save what it
prints, for example:

```bash
mkdir -p <evidence dir>/<component>/examples
python3 -m pytest store/tests/test_order_roundtrip.py > <evidence dir>/<component>/examples/test_order_roundtrip.txt 2>&1
```

The file holds the shrunk example (Hypothesis "Falsifying example", fast-check "Counterexample"). Its path, relative
to the evidence directory, is the artifact: `<component>/examples/test_order_roundtrip.txt`. Read it to find the
cause; for a sensitive component, quote none of it.

When the change also touches files the plan lists under `unmapped`, run the tests those files affect if you can
find them, and tell the person what you ran. The summary lists those files under "Not covered by any map" either way.

## 4. Record what was exercised

Write `<evidence dir>/exercised.json`: one object per planned entity.

```json
[{"component": "store", "map": "orders.md", "entry": "order",
  "status": "exercised", "observed": "new migration 0007 applies from empty; drift passes; a duplicate Order.email is refused by the database; round trip over the new note field passes; compat/orders-v1.json loads",
  "artifacts": ["verify.json"], "reason": ""}]
```

- `map` is the map file's basename. `entry` is the entity as the map names it. `artifacts` are paths inside the
  evidence directory, such as `verify.json` and `<component>/examples/<test>.txt`.
- `status` is `exercised` when you ran its tests and checked the result, `unreachable` when you could not run
  them here, or `skipped` when you chose not to. The last two need a `reason` and a `reason_code`. So does every
  check you left out of an exercised entry: say so in `observed`, such as "rule and round trip checked; the
  backfill needs Postgres and none is running here".
- `reason_code` is one of: `needs_backend` (a database engine or service the scratch wrapper cannot make here),
  `needs_account`, `needs_data` (stored data that cannot be invented safely), `needs_hardware`, `native_only`,
  `driver_limit`, `out_of_scope` (the change cannot affect it), or `other`. The summary shows the code for every
  component and the `reason` text only for a component that is not sensitive, so the code must be the true one.
- When an entity did not behave as the map says, record it as exercised, say what happened, and tell the person.
  That is a finding.

When you find an entity unreachable that its map does not list under `unreachable`, add it to the list, with the
same reason code, in the same change. If you edited a map in step 1 or 3, commit the edit and run
`slopdr prove plan` again before you write this file. The plan was made before the edit, so it is out of date.

Record every planned entity, including ones you could not run. An entity with no record shows up in the summary as
`no record`, which tells the reviewer nothing.

## 5. Report

Tell the person the result of `verify.py ci` (each step), which entities you exercised and how, any migration that
failed or was edited in place, any failing example (named by test and entity only, for a sensitive component), and
any entity you could not run, with its code.

The summary opens with a result line. `**Result: proven.**` only when every planned entity was exercised and the
deterministic checks passed. `**Result: partly proven.**` when the only entities not exercised are ones the map
declares unreachable, recorded with the declared code, and at least one was exercised. Otherwise
`**Result: not proven.**` with its reasons. Quote it in your report, and never call a `not proven` result proven.

## 6. Clean up

No scratch database may be left: on Postgres,
`psql "$SLOPDR_SCRATCH_PG" -Atc "select datname from pg_database where datname like 'slopdr_scratch_%'"` prints
nothing. Leave the failing examples in the evidence directory. `git status --short` must show only the changes you
meant to make.
