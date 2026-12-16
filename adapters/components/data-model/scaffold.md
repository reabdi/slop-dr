# Data-model component: setting up verification

Use this for each component with `"kind": "data-model"` in `.slop-dr/config.json`: the shape of data the system
stores or exchanges, as ORM models and their migrations, or a schema file (Prisma, JSON Schema, Avro, protobuf)
that code reads and writes. Code that other code only imports, with no stored data, is `library`, not `data-model`.
Below, `<component>` is the component's `name` in the config. Every command runs from the repository root.

Verified means three things. The rules live in the schema. Every copy of the schema agrees: the models, the
migrations, any generated schema. The rules hold for any valid value, not only hand-picked ones. You will assess
what the repo already has, wrap it as it is, and add only what is missing, one gap at a time. The audit's `l3.dm_*`
checks grade the result from committed files only.

## What holds throughout

**Never point a migration at a real database.** Every command you register or run that applies migrations or opens
a database gets a scratch database made for it, empty, and removed afterwards. Not the database in the app's
settings, not the one in `.env`, not a shared development server, not one a person says is "only staging". When you
cannot tell where a command connects, do not run it: read its settings first. The wrapper `templates/scratch_db.py`
(step 3) makes the scratch database and hands its URL to the command; on Postgres it only creates and drops a
database with a fresh name, on a server on this machine.

**Existing assets stay as they are.** Migrations, models, schema files, property tests, fixtures and the drift check
are the team's work. Never edit, squash, regenerate, renumber or reformat a migration, and never change a property
test's strategy or settings. You register them and add files next to them. An old migration edited in place, or a
rule that lives only in application code, is a finding to report, not something to fix.

**A drift command writes no tracked file.** It generates into a temporary folder (`mktemp -d`)
and compares that with the committed file, failing on a difference. A step that regenerates in
place, then diffs, rewrites the team's files on every `verify.py ci` run. Four seen in real repos:
pipx's `tox -e man` rewrites `docs/man/pipx.1.rst`; authentik's `make gen-build` rewrites
`schema.yml` and writes a database; medusa's `medusa-oas` writes the committed specs; twenty's
migration generator writes a new migration and edits a constant. Read the command and what it
calls before you register it; when it writes tracked files, wrap it so it writes to the temporary
folder, or register nothing and tell the person. In CI the same step is fine (the checkout is
thrown away), and the audit credits a CI job that regenerates and runs `git diff --exit-code` on
the result in the same job.

**Edits to existing files wait for consent.** A harden step that changes a file the team already
has (a dependency manifest, a lockfile, route annotations, a regenerated client or contract) says
which files it changes and waits for the person's yes before it touches them.

**Stored data stays where it is.** Every component starts sensitive (`"sensitive"` is true unless set to false).
For a sensitive component:

- Name tables, entities and fields only. Never quote a row, a fixture value from real data, or a failing example a
  test printed, in your replies, commits, or the files you write.
- Fixtures and test data hold invented values only. A real record with a few values changed is still a real record.
- Database credentials come from environment variables. Never write a password into any file.
- When you run the tests or a migration directly, send the output to `/dev/null` or to `.slop-dr/evidence/` (git
  ignores it). Read the exit code and counts.

## A partial setup is fine

Some steps may not be possible today. Register what works, leave the rest unset, and tell the person which audit
check stays a gap and why. The audit shows what remains.

| What you could not do | What to register | Gaps that remain |
|---|---|---|
| A scratch database (the migrations need Postgres or MySQL and no local server or container is available) | `commands.verify`, `commands.doctor`, a drift check that needs no database | `l3.dm_migrations_apply`; on Django, Alembic and Prisma also `l3.dm_drift` |
| A drift check (the tool has none, and no generated schema can be printed) | the rest | `l3.dm_drift` |
| A wrapped command the canary rejects (`scratch_db.py --canary` exits 3: it reads its database from somewhere other than the variables it was given) | the rest; never that command | `l3.dm_migrations_apply` or `l3.dm_drift`, whichever it was for |
| A property test (the repo has no property-test library and the person declines adding one) | the rest | `l3.dm_property_tests` |
| Compat fixtures (no one can say which older shapes are still stored) | the rest | `l3.dm_compat_fixtures` |
| Run the tests on this machine (they need a service you lack) | `commands.drift`, `commands.migrate` | `commands.verify` stays unset; CI must run it |

## 1. Assess what exists

Find out what the repo has. Change nothing in this step.

Run the audit with the CLI path the verify-init skill gives, and read the `l3.dm_*` rows for this component:

```bash
slopdr audit --repo .
```

Then look for yourself, because the scan reads only Python, JavaScript, and TypeScript tests, and knows only common
migration layouts:

- **The schema and migrations.** Django `migrations/0*.py`, `alembic.ini` with `versions/`, `prisma/schema.prisma`
  with `prisma/migrations/`, a drizzle config and its output folder, knex, TypeORM (`MigrationInterface`
  classes) or Sequelize migration folders, `.sql` files under a `migrations/` folder, Flyway `V*__*.sql`,
  `*.up.sql` with `*.down.sql`, Rails `db/migrate/`, goose or plain numbered `.sql` files. When the audit finds
  none, `l3.dm_drift` and `l3.dm_migrations_apply` fail too, until `verify.contract` names the schema.
  Schema files: `*.prisma`, `*.avsc`, `*.proto`, `*.schema.json`.
- **Where the rules live.** For each entity, whether not-null, unique, foreign keys and checks are declared in the
  schema or only in application code (a `clean()` method, a form, a validator).
- **A drift check.** `makemigrations --check`, `alembic check`, `prisma migrate diff --exit-code`,
  `drizzle-kit check`, or a CI step that regenerates a schema and runs `git diff --exit-code`. Look in
  `.github/workflows/`, the Makefile, `package.json` scripts, and pre-commit hooks. The audit credits
  such a check when a CI job runs it, or runs a migration generator and then `git diff --quiet` in the
  same job (twenty). It does not read one that only a pre-commit hook runs: tell the person.
- **How migrations are applied.** The exact command, and which database it reaches. The audit
  credits a CI job that applies them (`manage.py migrate`, `alembic upgrade`, `prisma migrate deploy`,
  `superset db upgrade`) when the job has a database of its own: `services:`, or containers it starts. Read the settings, `env.py`,
  `.env`, `prisma.config.ts` or `datasource` block: which environment variable holds the URL, and its default when
  unset. A default that names a real host is a hazard to report.
- **Property tests.** Hypothesis (`@given`) or fast-check (`fc.assert`, `fc.property`), and which entities they
  cover. Whether the repo depends on either library.
- **Compat fixtures.** Committed samples of data in older shapes that a test loads: JSON or YAML in a fixtures
  folder, serialised messages, a dump of an old database.
- **The test suite.** The exact command the team runs, and what database it uses. Django and many pytest setups
  create their own test database; check that is so before you trust it.
- **Migration history.** `git log --follow` on a few old migrations. A migration changed after it was first
  committed is a finding.

Answer each question as **met**, **not met**, or **unknown**, with the file you based it on.

| # | Question | Met when |
|---|---|---|
| 1 | Are the schema or migrations committed? | a migration folder or schema file is tracked by git |
| 2 | Do the rules live in the schema? | not-null, unique, foreign keys and checks are declared there, not only in code |
| 3 | Does a check fail when the models and migrations part? | a drift check runs in CI and fails the build |
| 4 | Do the migrations apply from empty, on a scratch database? | a command applies them in order to a database it creates |
| 5 | Do tests try generated values, not only hand-picked ones? | a property test covers a round trip or an invariant |
| 6 | Must older stored shapes still load? | compat fixtures are committed and a test loads them |
| 7 | Does the same suite give the same result every run? | usually unknown now; measured in step 7 |
| 8 | Does a deliberately broken change make the suite fail? | usually unknown now; measured in step 7 |

Report the table to the person before you change anything, with every hazard you found: a migrate command or test
setup that reaches a real database, a default URL that names a real host, an old migration edited in place.

## 2. Wrap what exists

Register the repo's commands as they are, in the component's entry in `.slop-dr/config.json`. A Django example
(`templates/stacks/django.json` is the whole entry after step 3; `alembic.json`, `prisma.json` and
`flask-migrate.json` are the same for those stacks):

```json
{
  "kind": "data-model",
  "commands": {
    "verify": "python3 manage.py test store",
    "doctor": "python3 manage.py check"
  },
  "verify": {
    "compat_dir": "store/tests/compat"
  }
}
```

- **`commands.verify`** is the team's own test command, property tests included, settings untouched. Confirm it
  uses a test database the framework creates (Django's test runner, a pytest fixture that creates one). If it runs
  against the database the app is configured with, do not run it: report it, and register it only through the
  wrapper in step 3.
- **`commands.doctor`** succeeds only when the schema loads: `manage.py check`, `alembic heads`,
  `npx prisma validate`, or importing the models module. It must not connect to a database. Every component needs
  one; the audit checks for it (`l3.doctor_command`).
- **`commands.drift`** is the repo's existing drift check, as it stands, when it needs no database and writes
  no tracked file (see above): `drizzle-kit check`, a generator writing into a temporary folder and a diff. A check that opens a database (Django's
  `makemigrations --check`, `alembic check`, `prisma migrate diff --from-migrations`) waits for step 3.
- **`verify.contract`** names the schema file when the scan finds none because of its name or layout (goose,
  plain numbered `.sql`, an unusual folder). A declared path git does not list fails the check.
- **`verify.property_tests`** lists the property tests' paths when they are in a language the scan cannot read,
  such as Go (`rapid`, `gopter`), Rust (`proptest`), or Java (`jqwik`). Otherwise leave it out.

Keep `.slop-dr/config.json` strict JSON, because the CI script reads it with a plain JSON parser.

Then run `python3 .slop-dr/bin/verify.py ci --component <component>`. It must exit 0. It prints one line per step:
`pass <component> verify`, `pass <component> drift`. Exit 1 means a step failed. Exit 2 means a command could not
run.

When a step fails on the code as it is today, that is a finding. Tell the person which step failed. Do not change
the tests, the models or the migrations to make it pass.

## 3. Give migrations a scratch database

`commands.migrate` applies every migration, in order, to an empty database that the command itself creates. It
never names the app's database, a shared server, or a URL from `.env`. Install the wrapper once:

1. Create `.claude/skills/verify-<component>/` and copy `templates/scratch_db.py` into it, as it is: its first
   lines (`# ruff: noqa`, `# fmt: off`, and the like) keep the team's Python linters and formatters off it.
2. Check it runs: `python3 .claude/skills/verify-<component>/scratch_db.py -- true` exits 0.

`scratch_db.py -- <command>` makes an empty database, runs the command with its URL in `DATABASE_URL` (or the name
`--url-var` gives) and its parts in `SCRATCH_DB_ENGINE`, `SCRATCH_DB_NAME`, `SCRATCH_DB_HOST`, `SCRATCH_DB_PORT`,
`SCRATCH_DB_USER`, `SCRATCH_DB_PASSWORD`, then removes it. The default engine is SQLite, a file in a new
temporary folder. With `--engine postgres` it creates a database named `slopdr_scratch_<random>` on the server
`SLOPDR_SCRATCH_PG` names and drops it afterwards; that server must be on this machine (localhost, 127.0.0.1 or
::1), and it needs `psql`. It refuses any other host.

Use SQLite only when the migrations are plain enough to run on it. Migrations with engine-specific SQL
(`RunSQL`, `op.execute`, Postgres arrays, JSONB, enums, extensions) need the same engine as production. Then the
person starts a throwaway server, such as
`docker run --rm -d -p 5432:5432 -e POSTGRES_PASSWORD=scratch postgres:16`, and sets
`SLOPDR_SCRATCH_PG=postgresql://postgres:scratch@localhost:5432/postgres`. In CI, a job's `services:` Postgres
container is the same thing. Never set `SLOPDR_SCRATCH_PG` to a server that holds data anyone uses.

The command must read its database URL from the environment for the wrapper to reach it. Check that before you
register it; when it does not, the stack notes below say what to add. Never edit `env.py`, the settings, or the
schema's datasource to make this work without the person's agreement.

**Prove it with the canary before you register it.** Reading the settings is not enough: an app can read a
variable you did not expect and fall back to a real file when it is unset (Superset reads
`SUPERSET__SQLALCHEMY_DATABASE_URI` and otherwise uses `~/.superset/superset.db`). Before you register any
`commands.migrate` or `commands.drift` that goes through the wrapper, run it once with `--canary` added right after
`scratch_db.py`, with the same options and command:
`python3 .claude/skills/verify-<component>/scratch_db.py --canary [--engine ...] [--url-var ...] [--prisma-schema ...] -- <command>`.
It points every variable the wrapper would set at a database that cannot exist and runs the command once, for at
most 60 seconds, creating nothing.

- Exit 0: the command failed there and its output shows it tried that database, so it reads those variables.
  Register it.
- Exit 3: the command succeeded without the database it was given, so it would reach another one. Never register
  it. Report it in the "what you could not do" table with the reason, and tell the person which variable or
  settings file the command reads instead, if you found it.
- Exit 4: the command failed, but its output does not show the database it was given (a broken import, a
  missing app setting). Nothing is proven. Fix or report the other failure; do not register it.
- Exit 2 or 127: the options were refused, the command was not found, or it hung. Nothing is proven; do not
  register it until a canary run exits 0.

The canary runs the command for real once. Run it only after reading the settings, as above, and never when you
already know the command falls back to a database that holds data.

| Stack | `commands.migrate` | `commands.drift` |
|---|---|---|
| Django | `PYTHONPATH=.claude/skills/verify-<component> python3 .claude/skills/verify-<component>/scratch_db.py -- python3 manage.py migrate --noinput --settings=scratch_settings` | `PYTHONPATH=.claude/skills/verify-<component> python3 .claude/skills/verify-<component>/scratch_db.py -- python3 manage.py makemigrations --check --dry-run --settings=scratch_settings` |
| Alembic | `python3 .claude/skills/verify-<component>/scratch_db.py -- alembic upgrade head` | `python3 .claude/skills/verify-<component>/scratch_db.py -- sh -c 'alembic upgrade head && alembic check'` |
| Prisma | `python3 .claude/skills/verify-<component>/scratch_db.py --engine postgres --prisma-schema <schema> -- npx prisma migrate deploy --schema <schema>` | `python3 .claude/skills/verify-<component>/scratch_db.py --engine postgres --prisma-schema <schema> --url-var SHADOW_DATABASE_URL -- sh -c 'npx prisma migrate diff --from-migrations <schema folder>/migrations --to-schema-datamodel <schema> --shadow-database-url "$SHADOW_DATABASE_URL" --exit-code'` |
| Flask-Migrate | `python3 .claude/skills/verify-<component>/scratch_db.py --url-var <URL variable> -- flask db upgrade` | `python3 .claude/skills/verify-<component>/scratch_db.py --url-var <URL variable> -- sh -c 'flask db upgrade && flask db check'` |

- **Django.** Copy `templates/stacks/scratch_settings.py` into `.claude/skills/verify-<component>/` and replace
  `{{settings module}}` with the project's settings module, such as `mysite.settings`. It loads those settings and
  points every alias in `DATABASES` (`default`, `replica`, any other) at the one scratch database, so no alias keeps
  a real URL; `DATABASE_ROUTERS` stay, since any alias they pick is the scratch database. Outside the wrapper it
  stops with a `KeyError` rather than fall back to the real one. `makemigrations --check --dry-run` writes no files,
  but it opens every configured database to check the migration history, so the drift check runs through the
  wrapper with these settings too. Give it the same `--engine` as `commands.migrate`.
- **Alembic.** `alembic check` (Alembic 1.9 and later) compares the models with a database at head, so the drift
  check upgrades a scratch database first. It works only when `env.py` reads the URL from `DATABASE_URL` (or
  another variable: pass its name with `--url-var`). When `env.py` reads only `sqlalchemy.url` from `alembic.ini`,
  tell the person: the change that makes it read the environment is theirs to approve. On older Alembic, there is
  no `check`; leave drift unset and say so.
- **Prisma.** Find the real schema first: it is not always `prisma/schema.prisma` (a monorepo may keep it in
  `packages/prisma/schema.prisma`; `package.json` `"prisma": {"schema": ...}` or `prisma.config.ts` can name it).
  Replace `<schema>` with that path from the repository root and `<schema folder>` with its folder, here and in
  `templates/stacks/prisma.json`'s `paths` and `commands`. `migrate deploy` applies the committed migrations and
  creates none. The datasource can read several URLs, `url`, `directUrl` and `shadowDatabaseUrl`, each from its own
  variable, and Migrate uses `directUrl` when it is set. `--prisma-schema <schema>` makes the wrapper read the
  datasource block and give every one of those variables the scratch URL, so none can come from `.env` or the
  shell (a variable set in the environment wins over `.env`). The wrapper refuses, running nothing, when one of
  them is a literal URL instead of `env("NAME")`, or the schema has no datasource block; when the URL lives only
  in `prisma.config.ts`, pass the variable it reads with `--url-var` as well. `migrate diff --from-migrations` needs
  a shadow database, which the wrapper provides. Newer Prisma versions rename `--to-schema-datamodel` to
  `--to-schema`; check `npx prisma migrate diff --help`. Never run `prisma migrate dev`, `db push` or
  `migrate reset` here: they write migrations or reset a database.
- **Flask-Migrate.** Use `templates/stacks/flask-migrate.json`. There may be no root `alembic.ini`: Flask-Migrate
  keeps it with `env.py` in `migrations/` (or the folder `Migrate(app, db, directory=...)` names), and `env.py`
  takes the engine from the Flask app, so it runs only inside the app context, through `flask db` or the app's own
  CLI (`superset db upgrade`). The URL comes from the app's `SQLALCHEMY_DATABASE_URI`, which each app fills its own
  way: read its config (`config.py`, `create_app`, `app.config.from_prefixed_env()`, a settings module) to find the
  variable it reads, and replace `<URL variable>` with it here and in the stack entry. When the config reads no
  variable, or falls back to a file or a server when it is unset, tell the person. `flask` must find the app:
  keep the repo's own `FLASK_APP` or `--app`, or use the app's CLI in place of `flask` (`superset db upgrade`).
  The canary is mandatory here, every time. `flask db check` exists from Flask-Migrate 4.0 on; on older versions
  there is no built-in drift command, so leave drift unset and say so.
- **Other tools.** The same shape: the tool's apply command through the wrapper as `commands.migrate`, and its
  drift check (`drizzle-kit check`, `atlas migrate diff`, a schema dump into a temporary folder and a diff) as
  `commands.drift`. A command that rewrites a tracked file as it runs (Rails `db:migrate` rewrites
  `db/schema.rb`) must not run in the working tree; ask the person how they check it today.
- **Hand-written SQL, no ORM** (numbered `.sql` files the repo applies with its own script or function, often on
  SQLite). `commands.migrate` is that runner through the wrapper. The wrapper puts the SQLite file's path in
  `SCRATCH_DB_NAME` and a `sqlite:///<path>` URL in `DATABASE_URL`; the runner must read one of them, or take the
  path as an argument: `python3 .claude/skills/verify-<component>/scratch_db.py -- sh -c '<runner> "$SCRATCH_DB_NAME"'`.
  The canary applies as for any command. When the only runner is a test that applies every migration to a fresh
  database it makes itself, that test already checks question 4 under `commands.verify`; leave `commands.migrate`
  unset rather than wrap a command that ignores the wrapper's database, and say so in the report.
  There are no models, so there is nothing for a drift check to compare: leave `commands.drift` unset. Pin the
  schema the migrations build instead, with a `verify.snapshots` entry (step 4) whose command applies them to a
  scratch database and prints the schema, for example
  `python3 .claude/skills/verify-<component>/scratch_db.py -- sh -c '<runner> "$SCRATCH_DB_NAME" && python3 -c "import os, sqlite3; print(*(r[0] for r in sqlite3.connect(os.environ[\"SCRATCH_DB_NAME\"]).execute(\"select sql from sqlite_master where sql is not null order by name\")), sep=\"\\n\")"'`,
  with `file` a committed schema file the person agrees to add (a `.sql` path: the audit counts that snapshot for
  `l3.dm_drift`; there is no need to set `verify.contract`). In the skill (step 5), follow the template's note
  for a component with no drift command.
- **TypeORM.** `commands.migrate`: the data source's apply command through the wrapper, such as
  `python3 .claude/skills/verify-<component>/scratch_db.py --engine postgres --url-var <URL variable> -- npx typeorm migration:run -d <data source file>`,
  after checking that the data source reads its URL from that variable (the canary proves it). Drift:
  `typeorm migration:generate` writes a new migration file (twenty's wrapper also edits a constant listing them),
  so never run it in the working tree. Register a command that copies the repo to a temporary folder
  (`git worktree add --detach "$tmp" HEAD`), runs the generator there against the scratch database with
  `--dryrun` or `--check` when the TypeORM version has them (`--check` exits 1 when a migration would be
  generated), and removes the folder; or leave drift unset and say so.

Run `python3 .slop-dr/bin/verify.py ci --component <component>` again: `pass <component> migrate`. A migration
that fails on an empty database is a finding to report. Do not fix a committed migration.

## 4. Harden: add only what is missing

Close one gap per reviewable change, in this order. Each needs the person's agreement.

**No drift check, and the tool has one.** Register it as step 3's table says. This is the cheapest gap to close.

**No drift check, and the schema is generated.** When a schema file is generated from code (a JSON Schema from
pydantic, an Avro schema from a class, a SQL dump), add a `verify.snapshots` entry. Its `command` prints the schema
the code would generate today, and its `file` is the committed schema:

```json
"verify": {
  "snapshots": [
    {"name": "schema", "command": "python3 scripts/dump_schema.py", "file": "schema/order.schema.json"}
  ]
}
```

The command must print the committed file byte for byte; only line endings are normalised. Reuse the command that
generated the file. `verify.py` never writes `file`. When the snapshot fails on the first run, the committed schema
has already drifted: tell the person. Updating the file is their reviewed change, not yours.

**No property test.** Rank this high, though the audit counts it at rung 3. Propose one round trip first: save then
load, or serialise then parse, for the entity the person names as most important. Start from
`templates/property/test_order_roundtrip.py` (Hypothesis) or `templates/property/order.property.test.ts`
(fast-check). Use a library the repo already depends on; when it has neither, propose adding one and wait for the
person. Write the test in the repo's test framework and folder so `commands.verify` runs it. Adding a library is
an edit to existing files: fast-check (or a test runner) goes into `package.json` and the lockfile
(`package-lock.json`, `pnpm-lock.yaml` or `yarn.lock`), Hypothesis into the requirements or `pyproject.toml`. Name
those files when you ask; like moving a rule into `schema.prisma`, it waits for the person's consent.

- The strategy draws every value the schema allows: the same bounds, the same nullability, empty and maximum-length
  strings, unicode. A strategy that only draws easy values passes and proves little.
- For a model saved to the test database, use the framework's support: `hypothesis.extra.django`'s `TestCase` and
  `from_model` for Django, a session fixture for SQLAlchemy.
- Leave the library's settings at their defaults. Do not lower `max_examples` or add `deadline=None` to make it
  pass; a slow or failing example is a finding.
- When the first run fails, read the falsifying example. It is a bug in the code or a rule missing from the
  schema. Tell the person; do not narrow the strategy to avoid it.

**No compat fixtures.** Ask the person which older shapes of the data are still stored or still arrive: rows written
before a column was renamed, messages from an older client, exported files. For each, commit one fixture in a new
folder (`templates/compat/orders-v1.json` shows the shape: `shape`, `stored`, `loads_as`) with invented values, and a
test that loads every file in it (`templates/compat/test_compat_fixtures.py`). Set the folder as
`verify.compat_dir`. Never copy a real record into a fixture. When no one can say which shapes are stored, leave it
unset and record it in the "what you could not do" table.

**Rules only in application code.** A rule the code enforces but the schema does not (uniqueness checked in a form,
a required field the column allows to be null) is a finding. Propose moving it into the schema as a new migration;
the person decides, because existing rows may break it. Never add it to an old migration.

## 5. Write the skill and the entity maps

1. Copy `templates/SKILL.md` to `.claude/skills/verify-<component>/SKILL.md` and fill in the values in double braces:
   `{{component}}`, `{{paths}}`, `{{schema files}}`, `{{migrations dir}}`, `{{migrate tool}}`,
   `{{doctor command}}`, `{{verify command}}`, `{{drift command}}`, `{{migrate command}}`,
   `{{make migration command}}`, `{{compat dir}}`. The template has three notes in double braces; follow each, then
   delete it. With no drift command, `{{drift command}}` and `{{make migration command}}` go with the text the
   note about that has you delete or replace. Text in angle brackets stays as it is.
2. Write one map file per entity group at `.claude/skills/verify-<component>/references/<group>.md`, from
   `templates/entity-map.md`. A group is whatever the code already groups: a Django app, a models module, a Prisma
   schema section, a protobuf package.
   - `paths` lists globs for the group's models, schema files and migrations.
   - "Entities" has one list item per entity, named like `order`.
   - "Where it is stored" says which rules live in the schema and which only in code, and names the property tests
     and compat fixtures that cover each entity.
   - Keep the four headings in their order. The audit ignores a map with a missing or misordered heading.
3. Declare each entity the standard setup cannot exercise in the map's frontmatter, under `unreachable`: one that
   lives in a store the scratch wrapper cannot make (a search index, a warehouse, a third-party API). Replace
   `unreachable: []` with one item per entity, as `<entity>: <reason code>`, with the code one of `needs_backend`,
   `needs_account`, `needs_data`, `needs_hardware`, `native_only`, `driver_limit`, `out_of_scope`, or `other`.
   Each name must be an entity under "Entities", or the audit reports the map as malformed.
4. Check nothing is left; this must print nothing:

   ```bash
   grep -rn '{{' .claude/skills/verify-<component>/
   ```

## 6. Prove the harness works

Run this once, end to end, before you call the setup done.

1. `python3 .slop-dr/bin/verify.py doctor --component <component>` must exit 0.
2. `python3 .slop-dr/bin/verify.py ci --component <component>` must exit 0, with `pass` for `verify`, `drift` and
   `migrate` (each one you registered).
3. Run one map entry's commands exactly as its "Driving it" section says.
4. Check no scratch database is left: on SQLite, no `slopdr-scratch-*` folder in the temporary directory; on
   Postgres, `psql "$SLOPDR_SCRATCH_PG" -Atc "select datname from pg_database where datname like 'slopdr_scratch_%'"`
   prints nothing.
5. `git status --short` shows only the files you meant to add.

If a step fails, fix the skill, the map, the wrapper's command line, or the config, and run it again. After three fix
rounds that do not make it pass, stop and hand the decision to the person, with what you tried in each round.

Commit the setup: the config, the skill folder, and each harden change as its own commit.

## 7. Measure

**Stability.** Run:

```bash
python3 .slop-dr/bin/verify.py measure --component <component>
```

It runs `ci` three times and writes `.slop-dr/verify/<component>/measured.json`. It prints
`stability: <n> unstable of <total>`, with the unstable steps. An unstable step is a finding. Find why (a property
test that draws a rare failing value, test order, time zones, a scratch database left behind) and report it. Do not
add retries, and do not pin Hypothesis's seed to hide it.

**Sabotage.** A suite that passes a deliberately broken change protects nothing. Make each break in a scratch
`git worktree`, never in the working tree, so nothing broken can be committed. The worktree holds only committed
files, so commit the setup first. For each mutation:

```bash
scratch="$(mktemp -d)/sabotage"
git worktree add --detach "$scratch" HEAD
# make one deliberate break inside "$scratch", for example:
#   drop a not-null or unique constraint from one model field (null=True, unique removed), or
#   widen one field's type (a max length raised, an integer column made a string), or
#   edit an old, committed migration in place (change a column's type or default in it)
(cd "$scratch" && python3 .slop-dr/bin/verify.py ci --component <component>)
echo "exit $?"
git worktree remove --force "$scratch"
```

Make all three kinds of break. A non-zero exit that the break causes counts as caught; the drift check usually
catches the first two, and the third only when a test or the drift check reads the old migration. Exit 0 means it
was missed. When the exit is 2 because of the worktree setup (a missing dependency, no scratch server), the break
was not tested yet: fix the setup and run it again. The scratch run uses the same wrapper, so it never touches a real
database either.

**Before you record a miss, check that the run tested the scratch copy.** An environment from the
main tree can load the main tree's code instead of the worktree's: an editable install
(`pip install -e`, `uv sync`, `poetry install`) puts the main checkout's source on the import
path, and npm, pnpm, and Yarn workspaces link their packages to it. Inside `"$scratch"`, with the
interpreter the registered commands use, print where the code under test loads from, for example
`python3 -c 'import <package>; print(<package>.__file__)'` or
`node -p "require.resolve('<workspace package>')"`. The path must be under `"$scratch"`. When it is
under the main tree, the miss is not real: run the break again with the worktree's code first,
`PYTHONPATH="$scratch/src"` (the folder that holds the package) before the command, or an
environment installed inside the worktree (`python3 -m venv "$scratch/.venv"` and the repo's
install command, or the repo's `npm ci`), and record that result.

Record each result from the main working tree, without any data values:

```bash
python3 .slop-dr/bin/verify.py record-sabotage --component <component> --mutation "dropped unique on Order.email" --caught
python3 .slop-dr/bin/verify.py record-sabotage --component <component> --mutation "edited 0002 in place" --missed
```

Run `git worktree list` at the end to confirm no scratch worktree is left. Commit `measured.json` as its own commit
after the setup commit. It records the commit `measure` ran on, which is the one before it; that is expected.

## 8. Harden, one gap at a time

Run the audit again and read the `l3.dm_*` rows. Close them in rung order, one gap per change:

1. Rung 1: `l3.dm_schema_found`.
2. Rung 2: `l3.dm_drift`, `l3.dm_migrations_apply`.
3. Rung 3: `l3.dm_property_tests`, `l3.dm_compat_fixtures`, `l3.dm_stable`, `l3.dm_sabotage_caught`.

| Gap | How to close it |
|---|---|
| `l3.dm_schema_found` fails | commit the schema or migrations; when they are committed under a name the scan does not know, set `verify.contract` to the schema's path |
| `l3.dm_schema_found` unknown | set `verify.contract` to the schema's path, or settle it with a `declared` entry |
| `l3.dm_drift` | register the tool's drift check as `commands.drift`, as step 3 says, or add a snapshot entry of the generated schema |
| `l3.dm_migrations_apply` | register `commands.migrate` through the scratch wrapper, as step 3 says |
| `l3.dm_property_tests` fails | add one round-trip property test inside `commands.verify`, as step 4 says |
| `l3.dm_property_tests` unknown | set `verify.property_tests` to the property tests' paths, or settle it with a `declared` entry |
| `l3.dm_compat_fixtures` | commit fixtures of older shapes, load them in a test, and set `verify.compat_dir`, as step 4 says |
| `l3.dm_stable` | find why each named step varies and report it; do not add retries |
| `l3.dm_sabotage_caught` | add a test that fails under the missed mutation (a test that writes a duplicate and expects the unique error, a test that the migration history is unchanged), then re-run that mutation |

The workflow `.github/workflows/slop-dr.yml` runs `verify.py ci`. If the repo's CI does not run
`python3 .slop-dr/bin/verify.py ci`, tell the person: `l3.verify_in_ci` stays a gap until it does. A step that
needs a Postgres scratch server needs a `services:` container in that job and `SLOPDR_SCRATCH_PG` pointing at it.

## What this approach cannot do

- It does not start databases. The scratch wrapper makes a database on SQLite, or on a Postgres server the person
  starts on this machine; anything else the repo's own commands own.
- It does not check a migration against data already stored. A migration that applies to an empty database can
  still fail on real rows; compat fixtures cover only the shapes someone named.
- It does not read models to see which rules live in the schema. That is the assess step's judgement, not a check.
- It does not judge whether a property test's strategy is wide enough. Sabotage shows only what it misses.
