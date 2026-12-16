---
name: verify-{{component}}
description: Runs the {{component}} data model's checks (its tests and property tests, the models-against-migrations drift check, every migration applied to a scratch database, and the compat fixtures) to check that a change keeps the schema, the migrations and the stored shapes in agreement. Use after changing anything under {{paths}}, before calling the change done or opening a pull request.
---

# Verify {{component}}

This skill checks the {{component}} data model: the shape of the data the system stores. Its rules live in the
schema ({{schema files}}), the migrations ({{migrations dir}}) must build that schema from empty, and the rules must
hold for any valid value, not only hand-picked ones.

Run every command from the repository root.

**Never point a migration or a test at a real database.** Every command below that needs a database makes its own
scratch one through `.claude/skills/verify-{{component}}/scratch_db.py` and removes it afterwards. Do not run
`{{migrate tool}}` by hand against the database in the app's settings or `.env`: that database may be a shared or
production one.

## Commands

| Command | What it does |
|---|---|
| `python3 .slop-dr/bin/verify.py doctor --component {{component}}` | checks the schema loads: `{{doctor command}}` |
| `python3 .slop-dr/bin/verify.py ci --component {{component}}` | runs the tests (`{{verify command}}`), the drift check (`{{drift command}}`), and every migration on a scratch database (`{{migrate command}}`) |
| `python3 .slop-dr/bin/verify.py measure --component {{component}}` | runs `ci` three times and records which steps changed between runs in `.slop-dr/verify/{{component}}/measured.json` |

Each prints one line per step, `<status> {{component}} <step>`, with the status `pass`, `fail`, `error`, or
`skipped`. Exit 0 is a pass, 1 a failure, 2 an error (a command could not start), which never counts as a pass.
{{Delete any row or step name above that this component does not have, and this note. Make the `description:`
line at the top name only the checks this component has: with no property tests, no drift command and no compat
fixtures it reads "Runs the <component> data model's checks (its tests, and every migration applied to a scratch
database) to check that a change keeps the schema and the migrations in agreement. ...", the rest as it is.}}
{{If this component has no drift command (hand-written SQL migrations and no models), delete the drift item under
"Reading a failure", start step 2 of "When the schema changes on purpose" with "Write the next numbered migration by
hand in the migrations folder, and read it" in place of generating one, and when a schema snapshot is registered,
add this item to "Reading a failure", with the component and snapshot names filled in: "`fail <component>
snapshot:<name>`: the schema the migrations build is not the committed one. When the change meant to alter the
schema, show the person the diff and let them update the committed schema file; when it did not, fix the migration
this change added." Then delete this note.}}

## Reading a failure

- `fail {{component}} drift`: the models and the migrations no longer agree. When the change meant to alter the
  schema, generate a new migration with `{{make migration command}}`, read it, and commit it with the change. When it
  did not, the change altered a model by mistake: fix the model.
- `fail {{component}} migrate`: a migration does not apply to an empty database in order. Fix the newest migration,
  the one this change added. Never edit, squash or regenerate a migration that is already committed on the main
  branch: databases that already ran it will not run it again. If an old one is wrong, add a new migration that
  corrects it, and tell the person.
- `fail {{component}} verify`: a test failed. A property test prints the smallest failing value it found
  (Hypothesis "Falsifying example", fast-check "Counterexample"); read it before changing code. A compat fixture
  failing means data already stored in that shape would no longer load.

The entity maps under `references/` have one file per entity group: what each entity is, where its rules live,
which tests and fixtures cover it, and what usually misleads. Open the file for the failing entity before changing
a model, a test, or a fixture.

Never skip, sleep on, or retry a failing or flaky test to get a pass, never narrow a property test's strategy so the
failing value is no longer drawn, and never change a compat fixture's `loads_as` to match what the code now gives;
find the cause, or delete the test and record why in the pull request. When three fix rounds have not made it pass,
stop and hand the decision to the person, with what you tried in each round and what it showed.

## When the schema changes on purpose

1. Change the model or schema file.
2. Generate the migration with `{{make migration command}}` and read it: a dropped column or a new not-null column
   without a default loses or rejects data that is already stored.
3. Run `python3 .slop-dr/bin/verify.py ci --component {{component}}`.
4. When the change alters a shape already stored, add a compat fixture to `{{compat dir}}` with the old shape and
   what it must load as, with invented values.
5. When it adds a rule (a new unique field, a new bound), extend the property test's strategy to draw values at
   the edge of the rule.

{{If this component is sensitive, keep this paragraph: tests may seed from real data, so name only the test and the
entity in a commit, a pull request or your reply, and quote no value a test printed, a failing example included.
Otherwise delete it, with this note.}}
