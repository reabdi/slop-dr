# API component: setting up verification

Use this for each component with `"kind": "api"` in `.slop-dr/config.json`: a network interface
other code calls, over HTTP, GraphQL, or gRPC. Below, `<component>` is the component's `name` in
the config. Every command runs from the repository root.

Verified means three things. The contract is written down. The code matches it. A test fails
when they part. You will assess what the repo already has, wrap it as it is, and add only what
is missing, one gap at a time. The audit's `l3.api_*` checks grade the result from committed
files only.

## What holds throughout

**Existing assets stay as they are.** The committed contract, the contract tests, any snapshot
or golden files, and the drift check are the team's work. Never edit, regenerate, or reformat
them on your own: you register them and add files next to them. When something looks wrong,
report it to the person. A harden step below may regenerate the contract only with the person's
agreement, as a reviewed change.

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

**Response data stays where it is.** Every component starts sensitive (`"sensitive"` is true
unless set to false). For a sensitive component:

- Name operations by method and path template only, such as `POST /pets/{id}`. Never quote a
  request or response body in your replies, commits, or the files you write.
- Request files hold invented values only. A real record with a few values changed is still a
  real record.
- Credentials come from environment variables. Never write a token into any file.
- When you run the server or its tests directly, send the output to `/dev/null` or to
  `.slop-dr/evidence/` (git ignores it). Read the exit code and counts.

## A partial setup is fine

Some steps may not be possible today. Register what works, leave the rest unset, and tell the
person which audit check stays a gap and why. The audit shows what remains.

| What you could not do | What to register | Gaps that remain |
|---|---|---|
| Commit a contract (the framework cannot generate one, or the person declines) | `commands.verify`, `commands.doctor` | `l3.api_contract_present`, and the three checks that need a contract fail with it |
| Commit a contract for a server on the standard library (`http.server`, Node's `http`): no framework generates one | `commands.verify`, `commands.doctor` | none: the audit reports the four contract checks as not applicable |
| A drift check (no way to print the contract the code would produce) | the rest | `l3.api_contract_drift` |
| Contract tests (the person declines adding one) | the rest | `l3.api_contract_tests` |
| Start a server on this machine (it needs a database or a service you lack) | `commands.verify`, the drift check | no live exchanges; `prove` records operations as `unreachable` with `needs_backend` |
| A complete contract (adding error responses needs a decision you cannot make) | the rest | `l3.api_contract_complete` |

## 1. Assess what exists

Find out what the repo has. Change nothing in this step.

Run the audit with the CLI path the verify-init skill gives, and read the `l3.api_*` rows for
this component:

```bash
slopdr audit --repo .
```

Then look for yourself, because the scan reads only Python, JavaScript, and TypeScript tests:

- **The contract.** `openapi.{json,yaml,yml}`, `swagger.*`, `*.openapi.*`, `*.graphql`, `*.proto`,
  `*.schema.json`, anywhere in the repo: the audit looks outside the component too, and credits a
  contract there only when its paths match the component's route folders; otherwise set
  `verify.contract`. When an OpenAPI document exists, a JSON Schema beside it is not the API's
  contract. Note whether it is generated from the code or written by hand. Look for the
  command that generates it: a Makefile target, a `package.json` script, `manage.py spectacular`,
  a FastAPI `app.openapi()` dump, `nest`'s Swagger module, `graphql-codegen`, `buf generate`.
- **A drift check.** A CI step that regenerates the contract and runs `git diff --exit-code`, an
  `oasdiff` or `buf breaking` step, or a test that compares the generated document with the file.
- **Contract tests.** `schemathesis`, `openapi-core`, `openapi-spec-validator`,
  `jsonschema.validate`, `ajv`, `jest-openapi`, `chai-openapi-response-validator`, Dredd, Pact.
  Note whether they check error responses too.
- **The test suite.** The exact command the team runs, and what it needs (a database, a cache,
  a running server). Check the workflows in `.github/workflows/` for how CI provides those.
- **How the server starts.** The start command, the URL it serves, and what it prints when
  ready. A health route, such as `/health` or `/healthz`.
- **How clients authenticate.** A token, a session cookie, an API key. Which environment variable
  holds a test credential, if any.

Answer each question as **met**, **not met**, or **unknown**, with the file you based it on.

| # | Question | Met when |
|---|---|---|
| 1 | Is a contract committed? | a contract file is tracked by git |
| 2 | Does a check fail when the code and contract part? | a drift check runs in CI and fails the build |
| 3 | Do tests validate real responses against the contract? | a contract test runs in the suite, error responses included |
| 4 | Is the contract complete? | every operation has a success schema and an error or `default` response |
| 5 | Does the suite run in CI and fail the build? | a workflow runs it and a failure fails the job |
| 6 | Is there a cheap check that the server is up? | a health route, or one read-only operation |
| 7 | Does the same suite give the same result every run? | usually unknown now; measured in step 7 |
| 8 | Does a deliberately broken change make the suite fail? | usually unknown now; measured in step 7 |

Report the table to the person before you change anything. When the scan found several contract
files, ask which one is current. Old copies are common.

## 2. Wrap what exists

Register the repo's commands as they are, in the component's entry in `.slop-dr/config.json`:

```json
{
  "kind": "api",
  "commands": {
    "verify": "python3 -m pytest tests",
    "doctor": "python3 .claude/skills/verify-<component>/call.py .claude/skills/verify-<component>/requests/health.json",
    "drift": "make openapi-check"
  },
  "verify": {
    "contract": "api/openapi.yaml"
  }
}
```

- **`commands.verify`** is the team's own test command. When contract tests exist, they must run
  inside it. Add nothing beside them.
- **`commands.doctor`** succeeds only when the server is up and current. Use the repo's own
  health check when it has one. Otherwise use the driver with a request file for the health route
  or one read-only operation, with `"expect": 200` (step 4 installs the driver). Every component
  needs a doctor command; the audit checks for it (`l3.doctor_command`).
- **`commands.drift`** is the repo's existing compare step when it writes no tracked file
  (see above): `oasdiff`, `buf breaking`, a script that generates into a temporary folder and
  diffs. A CI job that regenerates the contract and runs `git diff --exit-code` on it already
  passes `l3.api_contract_drift`; do not copy it into `commands.drift`, because it regenerates in
  place. A compare script no CI runs (netbox's `scripts/verify-openapi.sh`) is a finding: tell the
  person. The command must name something that exists; a missing script fails the check. When
  there is none, step 3 adds one.
- **`verify.contract`** names the contract when the scan finds more than one, or finds none
  because it has an unusual name. A declared path git does not list fails the check.
- **`verify.contract_tests`** lists the contract tests' paths when they are in a language the
  scan cannot read, such as Go or Java. Otherwise leave it out.

Keep `.slop-dr/config.json` strict JSON, because the CI script reads it with a plain JSON parser.

Then run `python3 .slop-dr/bin/verify.py ci --component <component>`. It must exit 0. It prints
one line per step: `pass <component> verify`, `pass <component> drift`. Exit 1 means a step
failed. Exit 2 means a command could not run.

When a step fails on the code as it is today, that is a finding. Tell the person which step
failed. Do not change the tests or the contract to make it pass.

## 3. Harden: add only what is missing

Close one gap per reviewable change, in this order. Each needs the person's agreement.

**No contract.** Propose generating one from the framework, as a reviewed change. Write it with
sorted keys so the output is stable. Run the dump from the component's root, where its imports
resolve, with the environment pinned: the variables that switch routes on or off (such as
`ENVIRONMENT` in the full-stack FastAPI template, which adds a private router) set to the value
the deployed API runs with. Examples:

- FastAPI, for a component in `backend/`: `cd backend && ENVIRONMENT=production python3 -c 'import json; from app.main import app; print(json.dumps(app.openapi(), indent=2, sort_keys=True))' > openapi.json`
  (the repo's own client script may move or overwrite an `openapi.json` at the root: write the
  contract where nothing else writes)
- Django REST Framework with drf-spectacular: `python3 manage.py spectacular --file openapi.yaml`
- NestJS, Express, and others: the project's Swagger module or a small dump script.

Never write a contract by hand from reading the code. The generated one is what the code does.

**No drift check.** Add a `verify.snapshots` entry. Its `command` prints the contract the code would
generate today, and its `file` is the committed contract:

```json
"verify": {
  "snapshots": [
    {"name": "openapi", "command": "python3 scripts/dump_openapi.py", "file": "openapi.json"}
  ]
}
```

The command must print the committed file byte for byte; only line endings are normalised. It
prints to stdout and writes nothing: a generator that only writes files writes into a temporary
folder that the command then prints (`d="$(mktemp -d)" && gen --out "$d" && cat "$d/openapi.json"`).
Reuse the command that generated the file. Write a dump script (such as
`scripts/dump_openapi.py`) only when no such command exists. `verify.py` never writes `file`.
When the snapshot fails on the first run, the committed contract has already drifted. Tell the
person. Updating the file is their reviewed change, not yours.

When the contract is written by hand and code is generated from it, the drift check is
different. Register a command that runs the generator into a temporary folder and diffs it
against the generated directory (`diff -r "$tmp" <generated dir>`) as `commands.drift`, never the
generator in place followed by `git diff`.

**No contract tests.** Propose one test, in the repo's own test framework, that sends real
requests and validates each response against the contract, error responses included. Use the
validator the repo already depends on. When it has none, ask the person before you add a
dependency (`schemathesis` for Python, `jest-openapi` for JavaScript): adding one edits the
dependency manifest and the lockfile, so name both and wait for their yes. Slop Doctor ships no
validator. The test runs inside `commands.verify`, and it loads this component's contract (its
path, or the app's own schema, as schemathesis' `from_asgi` does): a validator called with another
schema does not count.

**An incomplete contract.** The audit names up to 10 operations missing a success schema or an
error response. When the contract is generated, fix the code's annotations (a response model, a
declared error response) and regenerate. That edits route files and the committed contract, and
any client generated from it: name them and wait for the person's yes. When it is written by hand, ask the person what each
operation returns on error. Never invent a response the code does not give.

## 4. Install the driver and write the skill

1. Create `.claude/skills/verify-<component>/`. Copy `templates/call.py` and
   `templates/call.config.json` into it, as they are: `call.py`'s first lines (`# ruff: noqa`,
   `# fmt: off`, and the like) keep the team's Python linters and formatters off it.
2. In `call.config.json`, set `component` to `<component>` and `baseUrl` to the URL from step 1,
   such as `http://localhost:8000`.
3. Check it loads: `python3 .claude/skills/verify-<component>/call.py --help` exits 0.
4. Write one request file per path you will check, in
   `.claude/skills/verify-<component>/requests/<operation>-<case>.json`. Use invented values only.
   Put credentials in environment variables and write them as `${NAME}` in a header value.
5. Copy `templates/SKILL.md` to `.claude/skills/verify-<component>/SKILL.md` and fill in the
   values in double braces: `{{component}}`, `{{paths}}`, `{{start command}}`,
   `{{ready signal}}`, `{{base url}}`, `{{doctor command}}`, `{{contract command}}`. The
   template has two notes in double braces, about sensitive data and about an API with no
   committed contract; follow each, then delete it. With no contract, `{{contract command}}` goes
   with the text that note replaces.
   Text in angle brackets stays as it is. Check nothing is left; this must print nothing:

   ```bash
   grep -n '{{' .claude/skills/verify-<component>/SKILL.md .claude/skills/verify-<component>/call.config.json
   ```

The driver uses only the Python standard library. It needs no install.

## 5. Write the operation maps

Write one map file per resource or operation group at
`.claude/skills/verify-<component>/references/<group>.md`, from `templates/operation-map.md`. A
group is whatever the contract already groups: an OpenAPI tag, a path prefix, a GraphQL type, a
protobuf service.

- `paths` lists globs for the code that serves the group: its routes, handlers, and schemas.
- "Operations" has one list item per operation, named like `create-pet`.
- "Driving it" names the request files for each operation's success and error paths.
- Keep the four headings in their order. The audit ignores a map with a missing or misordered
  heading.

Declare each operation the standard setup cannot exercise in the map's frontmatter, under
`unreachable`. That is one that needs a service, an account, or data the standard setup lacks,
or one the driver cannot call (a streaming or WebSocket route, a gRPC method). Replace
`unreachable: []` with one item per operation, as `<operation>: <reason code>`, with the code one
of `needs_backend`, `needs_account`, `needs_data`, `needs_hardware`, `native_only`,
`driver_limit`, `out_of_scope`, or `other`:

```yaml
unreachable:
  - charge-card: needs_account
```

Each name must be an operation under "Operations", or the audit reports the map as malformed.
Leave `unreachable: []` when every operation can be exercised. Keep the list current as
operations change: it is the only place that says what cannot be exercised, `prove` records these
operations without calling them, and the audit reports the share of mapped behaviours that can be
exercised.

## 6. Prove the harness works

Run this once, end to end, before you call the setup done.

1. Start the server with the start command from step 1.
2. `python3 .slop-dr/bin/verify.py doctor --component <component>` must exit 0.
3. `python3 .slop-dr/bin/verify.py ci --component <component>` must exit 0.
4. Run one map entry's request files exactly as its "Driving it" section says, with
   `--evidence .slop-dr/evidence/verify-init`.
5. Check the exchange files exist under
   `.slop-dr/evidence/verify-init/<component>/exchanges/`. For a sensitive component, check each
   body is a `shape`, with no values.
6. Stop the server.

If a step fails, fix the skill, the map, a request file, or `call.config.json`, and run it again.
After three fix rounds that do not make it pass, stop and hand the decision to the person, with
what you tried in each round.

Commit the setup: the config, the skill folder, and any harden change, each gap its own commit.

## 7. Measure

**Stability.** Run:

```bash
python3 .slop-dr/bin/verify.py measure --component <component>
```

It runs `ci` three times and writes `.slop-dr/verify/<component>/measured.json`. It prints
`stability: <n> unstable of <total>`, with the unstable steps. An unstable step is a finding.
Find why (test order, time, shared state) and report it. Do not add retries.

**Sabotage.** A suite that passes a deliberately broken change protects nothing. Make each break
in a scratch `git worktree`, never in the working tree, so nothing broken can be committed. The
worktree holds only committed files, so commit the setup first. For each mutation:

```bash
scratch="$(mktemp -d)/sabotage"
git worktree add --detach "$scratch" HEAD
# make one deliberate break inside "$scratch", for example:
#   rename one field in a response model or serializer, or
#   change one operation's success status (201 to 200), or
#   drop the validation of one required request field
(cd "$scratch" && python3 .slop-dr/bin/verify.py ci --component <component>)
echo "exit $?"
git worktree remove --force "$scratch"
```

Make all three kinds of break. A non-zero exit that the break causes counts as caught. Exit 0
means it was missed. When the exit is 2 because of the worktree setup (a missing dependency or
service), the break was not tested yet: fix the setup and run it again.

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

Record each result from the main working tree, without any response content:

```bash
python3 .slop-dr/bin/verify.py record-sabotage --component <component> --mutation "renamed Pet.name in the response" --caught
python3 .slop-dr/bin/verify.py record-sabotage --component <component> --mutation "POST /pets returns 200, not 201" --missed
```

Run `git worktree list` at the end to confirm no scratch worktree is left. Commit
`measured.json` as its own commit after the setup commit. It records the commit `measure` ran on,
which is the one before it; that is expected.

## 8. Harden, one gap at a time

Run the audit again and read the `l3.api_*` rows. Close them in rung order, one gap per change:

1. Rung 2: `l3.api_contract_present`, `l3.api_contract_drift`, `l3.api_contract_tests`.
2. Rung 3: `l3.api_contract_complete`, `l3.api_stable`, `l3.api_sabotage_caught`.

| Gap | How to close it |
|---|---|
| `l3.api_contract_present` fails | generate the contract from the framework, as step 3 says |
| `l3.api_contract_present` unknown | set `verify.contract` to the contract's path, or settle it with a `declared` entry |
| `l3.api_contract_drift` | register the existing compare step as `commands.drift`, or add a snapshot entry |
| `l3.api_contract_tests` fails | add one contract test inside `commands.verify`, as step 3 says |
| `l3.api_contract_tests` unknown | set `verify.contract_tests` to the tests' paths |
| `l3.api_contract_complete` | give each named operation a success schema and an error response, in the code or the contract |
| `l3.api_stable` | find why each named step varies and report it; do not add retries |
| `l3.api_sabotage_caught` | add a test that fails under the missed mutation, then re-run that mutation |

The workflow `.github/workflows/slop-dr.yml` runs `verify.py ci`. If the repo's CI does not run
`python3 .slop-dr/bin/verify.py ci`, tell the person: `l3.verify_in_ci` stays a gap until it does.

## What this approach cannot do

- It does not check for breaking changes against the base branch. Wrap `oasdiff` or
  `buf breaking` as `commands.drift` if the repo runs one.
- It does not validate responses itself. The repo's contract tests do that.
- It does not start databases or servers. The repo's tests and start command own that.
- The driver sends plain HTTP requests with JSON bodies. It cannot drive streaming, WebSocket,
  or gRPC calls. Declare those operations `driver_limit`.
