---
paths:
  - "{{component root}}/{{path to the models, schema and migrations for this entity group}}/**"
# Entities the standard setup cannot exercise, as "  - <entity>: <reason code>" lines under "unreachable:"; [] for none.
unreachable: []
---
# {{Entity group name}}

## Entities
- {{entity}}: {{what one record is, in one sentence, and the rules the schema holds for it: required fields, unique fields, foreign keys, checks}}

## Where it is stored
{{The model or schema file, the migrations folder, and the table or collection names. Say which rules live in the
schema (not null, unique, foreign keys, checks) and which only in application code; a rule only in code is a gap to
report. Name the property tests and compat fixtures that cover each entity, for example "test_order_roundtrip
(dump then load), compat/orders-v1.json (the qty shape)". An entity with neither is a gap; say so here.}}

## Driving it
{{The commands that exercise this group, from the repository root:}}

```bash
python3 .slop-dr/bin/verify.py ci --component {{component}}
```

{{Then the test command that runs only this group's tests, such as `python3 manage.py test store.tests.test_orders`
or `npx vitest run test/orders`, and what a correct run shows. Every command that touches a database runs through
the scratch wrapper, never against the application's database.}}

## What usually misleads
{{What makes a run look right or wrong when it is not: a property test whose strategy draws only easy values
(short strings, small numbers, never null), so it passes and proves little; a test database that SQLite runs while
production runs Postgres, so an engine-specific constraint is never tried; a drift check that passes because the
models were not imported; a migration that applies to an empty database but not to one holding older rows; time
zones and float precision in a round trip. Say how each one shows in the verify output and how to tell it apart.}}
