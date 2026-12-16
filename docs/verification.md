# Verification

Verification is layer 3: the agent runs the software and keeps evidence a reviewer can check.
This page covers what `/slop-dr:verify-init` sets up, what runs in CI, and how each supported
component kind works.

## The shape

Each component gets a project-local skill that any agent can follow, with or without the
plugin:

```text
.claude/skills/verify-<component>/
  SKILL.md              how to verify this component: the driver, the doctor, the proof bar
  control.mjs           the driver (for a ui component)
  control.config.json   the driver's settings (for a ui component)
  references/
    <area>.md           one map file per area
```

The shape follows Lauren Tan's
[`verification-skill-example`](https://github.com/poteto/verification-skill-example).

Two rules hold for every kind:

- **Wrap, never rewrite.** If the component already has an end-to-end suite or an eval suite,
  it is registered and used as it is. A second suite would drift from the first.
- **A partial setup is fine.** Each piece is checked separately by the audit, so you can stop
  and return later.

## Map files

A map file is Markdown with a small frontmatter block and four headings fixed by the
component's kind.

```markdown
---
paths:
  - "web/src/panel/**"
---

## Sub-features

- reveal-message: clicking Reveal shows the hidden message
- copy-link: the Copy button puts the share link on the clipboard

## How to get to it

...

## Driving it

...

## Gotchas

...
```

- `paths` must be a block list (one `- item` per line) of source globs this map covers.
- `unreachable` is an optional block list of `- <entry name>: <reason code>` for behaviours
  that cannot be exercised in the standard setup, such as `- pair-device: needs_hardware`. The
  audit reports the share that can be exercised, and `/slop-dr:prove` records a declared entry
  with its code without attempting it.
- A `#` comment line inside either block list is skipped; the list goes on after it.
- The four headings must all be present and in order. A heading may have extra words after the
  required text.
- Each bullet under the first heading is an **entry**: `- <name>: <sentence>`. The name is how
  `/slop-dr:prove` refers to the behaviour, so keep it short, lowercase, and hyphenated. Name
  behaviours, not functions.
- Text inside fenced code blocks is ignored when headings and entries are read.
- A file named `README.md` in `references/` is not treated as a map.

A map with a missing heading, no `paths`, or no entries is malformed. The audit reports it and
ignores it.

| Kind | Required headings |
|---|---|
| `ui` | Sub-features, How to get to it, Driving it, Gotchas |
| `agent-pipeline` | What it checks, How to trigger it, Driving it, What usually goes wrong |

Write maps for behaviours the standard setup cannot reach too (they need a backend, an
account, data, or hardware), and list them under `unreachable`. `/slop-dr:prove` then reports
them as not exercised with a reason code, instead of the change looking fully covered.

A map can drift from its code. [`slopdr garden`](commands.md#slopdr-garden) lists each map
`paths` glob that matches no file, and each map whose files had commits after the map itself
last changed; `/slop-dr:prove` updates a map a change makes stale, and `/slop-dr:verify-init`
updates one that drifted.

## What runs where

| Where | What | Cost |
|---|---|---|
| CI, every pull request | `verify.py ci`: each component's `verify` command, and any `drift`, `migrate`, snapshot, or scripted-case step it registers; for agent pipelines also the index check, replay, and invariants | No model calls |
| A developer's machine, before a pull request | `/slop-dr:prove`: doctor, the same deterministic verification, and the agent exercising each affected behaviour | Agent time |
| A developer's machine, when prompts, the criteria pack, or model settings change | `verify.py live` and `verify.py measure` | Live model calls |

CI never drives a browser through an agent and never calls a model. Evidence that needs an
agent is produced before the pull request and read by a person.

## Evidence is tied to a tree

A pass counts only for the code it ran on. `slopdr prove plan` records in `plan.json` the git
tree hash of the working tree as it is: tracked files, untracked files git does not ignore,
and uncommitted edits, with `.slop-dr/evidence/` left out. It is computed in a temporary
index, so the real index and `git status` are untouched.

`summary.md` shows `Exercised tree: <first 12 hex>` under the result line. A plan made before
0.6.0 shows ``Exercised tree: not recorded (run `slopdr prove plan` again).``

### The result

`slopdr prove summary` computes the result line from the evidence files; the agent does not
choose it.

- `proven`: every changed component's doctor passed and its deterministic verification ran and
  passed, at least one entry was planned and every planned entry was exercised, no changed file
  is unmapped, and no map is malformed. For a component of any kind with an adapter this
  needs `commands.verify`: the component's own tests must have run.
- `partly proven`, with what holds it back, when all of that holds except one or both of:
  - some planned entries were not exercised, each declared unreachable in its map and recorded
    with the same reason code, and at least one entry was exercised;
  - a component's `verify` step was skipped because it has no `commands.verify`, while another
    of its deterministic steps passed, such as an agent pipeline's replay. The reason is
    `<component>: no commands.verify registered, so its tests did not run`.
- `not proven`, with the reasons: `readiness failed`, `readiness not checked for <components>`,
  `deterministic verification failed`, `deterministic verification not run for <components>`,
  `<n> planned entries not exercised (<counts by reason code>)`, `<n> changed files not
  covered by any map`, `<n> malformed maps`, `no planned entries`, or `<k> triggered
  question(s) unanswered`. A component where no deterministic step passed is `not proven`, not
  `partly proven`, even when its only step was a skipped `verify`.
- `nothing to verify`: the change touches no component, or only components of a kind with no
  verification adapter.

A changed component whose kind has no verification adapter (`library`, `native-app`,
`unclassified`) is listed under `### Not verifiable here` with its kind,
and leaves the result alone. Only the component's source files count as
unmapped, as in the audit's
[`l3.maps_cover_paths`](audit-checks.md#layer-3-verification-all-kinds): a test file, a changed
file whose name the stack's source globs do not match (a `package.json`, a lockfile, a
stylesheet for a TypeScript component; for the `generic` stack, docs, manifests and dotfiles),
or one the owning component's `verify.coverage_exclude` matches, is not counted. The plan lists
it under the component's `uncounted`, and the summary under `### Changed, outside map coverage
(tests, not the stack's source, or in verify.coverage_exclude)`, so a change made only of such
files is not shown as covered; `### Not covered by any map` lists exactly the plan's `unmapped`
and `unowned` files and malformed maps. Changed files the config's [`exclude`](configuration.md#top-level-keys) matches are
left out of the plan, except those under `.slop-dr/` and `.claude/skills/verify-*`.

The summary reads `exercised.json` and `answers.json` only when they are at least as new as
`plan.json` (by modification time). One that is older was written for an earlier plan: it is
treated as absent, and the summary says `Ignored <file>: written before the current plan.` After
re-planning, write both again.

### Stale evidence

When the working tree differs from the plan's tree at summary time, the summary adds
`Warning: the code changed after the plan was made; this evidence is stale.` The result line
is not changed. `slopdr prove status` gives the same answer as one line: `fresh <tree>` (exit
0), `stale <plan tree> -> <current tree>` (exit 1), or `none` (exit 1). The prove skill runs it
before it opens or posts to a pull request, and redoes the evidence from the plan on `stale` or
`none`.

### The commit trailer

`slopdr prove summary` ends with a line offering a trailer for the commit message:

```text
trailer: Slop-Dr-Verified: proven tree=<full tree hash>
```

The result is one of `proven`, `partly-proven`, `not-proven`, or `nothing-to-verify`, the
summary's result with hyphens. The tree is the plan's tree. When the evidence is stale, or the
plan records no tree, the line is `trailer: none (...)` with the reason instead, and there is no
trailer to add. The prove skill offers the `Slop-Dr-Verified: ...` text and adds it only when
you say yes.

The trailer holds for a commit whose tree is the one exercised: when a commit contains exactly
the working tree the plan was made on, `git rev-parse <commit>^{tree}` equals the recorded tree.

**The trailer goes on the head commit, last.** The tier reads only the pull request's head
commit, so commit everything else for the pull request first (its description file, notes),
run `slopdr prove status`, and when it prints `fresh`, add the trailer to the last commit. Any
commit after it makes the trailer stale for the tier. A file written after the plan changes the
tree too; on `stale`, plan again instead of adding the trailer.
The audit's [verified-commits metric](audit-checks.md#metrics) counts recent commits whose
trailer names their own tree. It also counts a `Slop-Dr-Verified: none` line as stamped with
result `none`, though nothing in Slop Doctor writes one.

The trailer is the only evidence CI can see, because the evidence folder is git-ignored. The
[risk tier](commands.md#tierpy) reads the head commit's trailer and counts it only when the
result is `proven` and the tree is the head commit's own tree. Such a fresh trailer removes one
blocker, `no fresh proven trailer`, from the `would be 0` line. It never lowers the tier itself
and never stands in for an approval; a `partly-proven` trailer, or one for another tree, counts
as none. The tier also reads each touched component's layer levels, layer 3 included, from the
base branch's `.slop-dr/levels.json`: a layer below `tier.min_level` (default 2) blocks
`would be 0` as well, so a fresh trailer alone does not clear a component whose verification
setup is incomplete.

### Failing tests and fix rounds

The skills follow two rules:

- **Three rounds, then a person.** When a check or a behaviour still fails after three fix
  rounds, the agent stops and hands the decision to the person, with what it tried in each
  round. This holds in prove, encode, verify-init, and the verification skills that
  verify-init generates.
- **Never hide a failing test.** Never skip, sleep on, or retry a failing or flaky test to get
  a pass. Find the cause, or delete the test and say why (in prove, in the pull request; in
  verify-init, only with the person's agreement, because the existing tests are theirs). This
  holds in prove, verify-init, and the generated verification skills, where for an agent
  pipeline a case counts as a test. The ratchet reports new test skips and retries as
  [observed patterns](commands.md#checkpy).

## Triggered questions

Some corrections need judgement but belong to known paths: "does a transcript saved before this
change still load?" for a change to the storage code. Encode records such a correction as a rung
5 ledger entry with a trigger (globs, and optionally a regular expression an added line must
match) and a question. `slopdr prove plan` lists in `plan.json` under `questions` every entry
whose trigger matches the change, with the files it matched. Selection is deterministic; the
answer is the agent's.

The agent answers each one in `answers.json` in the evidence folder, as `answered` or
`not_applicable`, with the answer or the reason. `summary.md` lists them under `### Triggered
questions`, and any question without an answer makes the result `not proven`. The question is
shown for every component; the answer only as the [`sensitive` flag](#the-sensitive-flag)
allows. The formats are in [commands](commands.md#triggered-questions).

## UI components

A `ui` component is an interface a person uses in a browser.

**The driver.** `control.mjs` is a small Node script that drives Chromium through Playwright.
It keeps one browser running between commands, so an agent can take a step, look, and decide
the next step.

| Command | What it does |
|---|---|
| `launch` | Starts the browser, waiting up to `launchTimeoutMs` (default 60 seconds) for Chromium to answer and connect, then opens `baseUrl`, waiting up to 60 seconds for a slow first build. If the page does not load, the browser stays up so `open` can be retried. |
| `doctor` | Confirms the browser is up, the app is reachable, and, when it has been told how, that the app is fresh. See below. |
| `open <url or path>` | Goes to a page. |
| `click <selector>`, `type <selector> <text>`, `press <key>` | Acts on the page. |
| `wait-settle` | Waits until the page stops changing. |
| `snapshot` | Prints the page's accessibility tree. |
| `eval <expression>` | Evaluates an expression in the page. |
| `screenshot <file>` | Saves a PNG. Only paths under `.slop-dr/evidence/` are accepted. |
| `close` | Stops the browser. |

**Freshness.** Evidence about a build that predates the change is worthless, so the doctor
checks what it can. `control.config.json` takes an optional `freshness` setting:

| Setting | What the doctor does |
|---|---|
| `{"mode": "stamp", "file": "web/dist/index.html", "sources": ["web/src"]}` | Fails with `freshness: STALE` when any file under a `sources` folder was modified after `file`, or `file` is missing. `file` is a build output, or a stamp file the start command touches. |
| `{"mode": "watch"}` | Prints `not checked (declared: the app rebuilds on change)`. The team vouches for it. |
| not set, app opened from a file | Prints `fresh (the page is read from disk)`. |
| not set, app served | Prints `not checked`; restart the app or confirm it rebuilt before driving it. |

A `STALE` doctor is a readiness failure: rebuild or restart, never remove the setting.

`control.config.json` also holds `baseUrl` (a URL, or a repo-relative file path for an app with no
server), `port`, `playwrightFrom` (where to find the `playwright` package when it is installed
in a sub-package), `chromiumArgs`, and `launchTimeoutMs`. See
[`control.config.json`](configuration.md#controlconfigjson).

**Requirements.** Node 18 or newer, and the `playwright` npm package (1.49 or newer) with its
Chromium, installed in the target repo. Each Playwright version wants one specific Chromium
build; `npx playwright install --dry-run chromium` shows which, and `launch` names the missing
path when it is not installed.

**Apps that are not plain web apps.** The driver needs something a browser can open. A React
Native app can be driven through its Expo web target, with limits: native modules do nothing
on the web, so behaviours that need them are recorded as `native_only`. A native mobile or
desktop app with no web target has no adapter; give it the kind `native-app`.

**The `verify` command.** If the component has an end-to-end suite, that is the `verify`
command, and `verify.e2e` is set to `true`. If it has none, the team may register a weaker
deterministic check such as unit tests; `verify.e2e` then stays unset and layer 3 stops at
level 2.

**Limits.** The driver cannot stub network requests, so a screen that depends on a backend
response needs the backend running. The driver always passes `--no-sandbox` to Chromium.

**Running it from an agent.** Inside Claude Code's Bash sandbox, Chromium may never open its
debugging port, and Playwright's own launch fails the same way. `launch` then exits 1 with
`Chromium did not answer within <n> s. A first launch on a cold machine can be slow: run launch
again. A sandboxed agent session can stop Chromium from starting; run the browser outside the
sandbox.`, followed by advice to raise `launchTimeoutMs` on
a slow machine, and last to try `npx playwright install chromium`. Run the browser commands
outside the sandbox when that happens.

## Agent pipeline components

An `agent-pipeline` component is one or more model-driven agents that reason over an input
record against a **pack of criteria** and give an outcome per criterion, citing the fields of
the record that support it.

The existing eval suite is assessed against a rubric and then wrapped. It is not rewritten.

### The three commands

The repo provides three commands, registered in `config.json`. If the existing harness does not
already print these shapes, a small wrapper script translates.

**`index`** prints a JSON description of the cases, never their content. The environment
variable `SLOP_DR_SET` is `committed` or `local` and picks which set to describe.

```json
{
  "version": 1,
  "pack": {"version": "2026.2", "criteria": ["C1", "C2"]},
  "settings": {"models": ["example-model-2026-01-15"]},
  "cases": [
    {"id": "case-001", "level": "pipeline", "agent": null, "judge": "structural",
     "origin": "synthetic", "pack_version": "2026.2", "tags": ["missing_fields"],
     "fields": ["unit.serial", "inspections[0].date"],
     "criteria": ["C1", "C2"],
     "expected": {"C1": "met", "C2": "not_met"},
     "expected_evidence": {"C1": ["inspections[0].date"]}}
  ]
}
```

| Case key | Meaning |
|---|---|
| `id` | A neutral id. It must not contain record values such as names or serial numbers. |
| `level` | `pipeline` for a whole-pipeline case, `agent` for a single agent. |
| `agent` | The agent's name, or `null` for a pipeline case. |
| `judge` | `structural` when there is an expected outcome per criterion; `model` when the case is graded only by a model or by free-text matching. Model-judged cases are reported and never gate. |
| `origin` | `synthetic`, `redacted` (a real record a person has reviewed and stripped), or `real`. Unknown means `real`. |
| `pack_version` | The pack version the case was written against. |
| `tags` | Labels. `missing_fields`, `degraded_input`, and `contradictory` are the bad-input tags the audit looks for by default. |
| `fields` | The paths of the fields present in the input. Paths only, never values. |
| `criteria` | Optional. The criteria this case asks about, when it is not the whole pack. |
| `expected` | The expected outcome per criterion. |
| `expected_evidence` | Optional. The fields each outcome must cite. |

**`run {case}`** runs one case against live models and prints one result:

```json
{"case_id": "case-001",
 "outcomes": {"C1": {"outcome": "met", "evidence": ["inspections[0].date"]}},
 "contract_errors": []}
```

`contract_errors` lists failed validations of the data handed between agents, as the handoff
and the field path, never the validator's message. The command exits 0 whenever it printed a
result, even a wrong one, and non-zero only when the case could not be run. Standard output
must hold only the JSON object.

**`replay {case}`** does the same with every model call served from a saved response and makes
no network call. This is what lets CI check every change at no token cost.

When the pipeline has unit tests of its own, register the command that runs them, without live
model calls, as `commands.verify`, such as `python3 -m pytest tests/unit`. `verify.py ci` runs
it with the replay, and `/slop-dr:prove` cannot reach `proven` for the component without it
(see [the result](#the-result)).

### What is checked for each case

| Failure code | Meaning |
|---|---|
| `mismatch:<criterion>` | The outcome differs from the expected one. |
| `missing_evidence:<criterion>` | The outcome does not cite a field `expected_evidence` requires. |
| `criteria_addressed:<criterion>` | Invariant: a criterion the case asks about has no outcome. |
| `evidence_cited:<criterion>` | Invariant: an outcome cites no fields. |
| `evidence_exists:<criterion>` | Invariant: an outcome cites a field that is not in the input. |
| `contract_errors` | The result reported a failed handoff validation. |
| `unknown_criterion` | The result contains a criterion that is not in the pack. |
| `wrong_case_id` | The result is for a different case. |

No model acts as judge. A criterion id appears in a failure code only when the pack declares
it, so text chosen by a tool's output cannot reach a log.

The replay step passes when the share of passing structural runs is at least
`verify.threshold` (default 1.0). When the pipeline really gets some cases wrong today, the
threshold can be set to the current pass rate so CI stops it getting worse, and raised later.

### The committed set and the local set

- The **committed set** holds synthetic cases and reviewed redacted ones, with their saved
  responses. Its index is committed as `.slop-dr/verify/<component>/cases.json`, and it is all
  CI runs. CI fails when the committed index no longer matches what the `index` command prints.
- The **local set** holds the real cases, in a folder outside git that only the people who may
  see the records can read (`verify.local_cases_dir`). A person runs it on their own machine
  with `verify.py live --set local`. Its index is fetched fresh each time and never written to
  disk.

### Measurements

Three properties of the suite are measured and committed in
`.slop-dr/verify/<component>/measured.json`, for the audit to grade:

- **Stability**: `verify.py measure` runs every committed structural case several times live.
  A case whose outcomes differ between runs is unstable.
- **Replay agreement**: the same command compares each case's replay with its live runs.
  Replay that disagrees with live means CI is checking something the live pipeline no longer
  does.
- **Sabotage**: you break the pipeline on purpose in a scratch git worktree (blank a prompt,
  invert a decision rule) and run the suite. A suite that still passes is not protecting
  anything. Record each result with `verify.py record-sabotage`.

These steps call live models. The agent tells you roughly how many calls before it starts.

### The rubric

`/slop-dr:verify-init` assesses an existing suite against a rubric before it changes anything,
and the audit's [agent-pipeline checks](audit-checks.md#layer-3-agent-pipeline-components) are
the same questions in checkable form: is there a structural gate, does every criterion have a
met and a not-met case, are bad inputs covered, are models pinned, are cases current with the
pack, are single agents and the whole pipeline both covered, is real data separated, is the
suite stable, does replay agree with live, and does sabotage get caught.

Hardening then goes one gap at a time, in the audit's order.

## Steps every kind can register

`verify.py ci` runs a step only when its key is set, for any kind, and leaves no row otherwise.
The `api`, `cli`, and `data-model` adapters score them.

- **`commands.drift`**: the repo's own compare step (contract against code, models against
  migrations). Exit 0 passes.
- **`commands.migrate`**: applies every migration to a scratch database the command creates.
- **`verify.snapshots`**: each entry `{"name", "command", "file"}` runs `command` through the
  shell from the repository root and compares its output, line endings made LF, exactly with the
  committed `file`, which the runner never writes. A mismatch fails with `<n> added, <m>
  removed`; a missing file or a non-zero exit is an error. For a component that is not sensitive
  the step detail also carries the tail of a unified diff, and with `--evidence DIR` the whole
  diff goes to `DIR/snapshots/<name>.diff`. A sensitive component gets only the counts, and
  nothing is written.
- **`verify.cases_dir`** with **`commands.cli`**: the scripted cases; see
  [CLI components](#cli-components).

### Stability and sabotage for every kind

For any kind but `agent-pipeline`, `verify.py measure --component <name>` runs `ci` several times
(`--runs N`, default 3, at least 2) and writes `stability: {runs, unstable}` to
`.slop-dr/verify/<name>/measured.json`; a step whose status changed between runs is unstable, and
each scripted case is counted on its own as `cases:<id>`. The audit needs at least 3 runs.
`verify.py record-sabotage --component <name> --mutation "<what you broke>" --caught` (or
`--missed`) records one deliberate break, made in a scratch git worktree, and whether the suite
caught it. Commit `measured.json` for the audit to grade.

## API components

An `api` component is an HTTP or RPC service. Verified means a committed contract (OpenAPI,
GraphQL SDL, protobuf, or JSON Schema), a check that the contract still matches the code
(`commands.drift`, or a snapshot of the generated contract), tests that validate real responses,
error responses included, against it, and every operation with a success and an error response.
The [audit checks](audit-checks.md#api) list what counts.

The skill holds a stdlib driver, `call.py`, which `/slop-dr:prove` uses to call the running
service: `python3 call.py <request.json> [--evidence DIR]`. A request file gives the `method`,
the `path`, and optionally `id`, `params`, `query`, `headers` (`${NAME}` is read from the
environment), a JSON `body`, the `expect`ed statuses, and a `timeout`; `call.config.json` gives the
component and the `baseUrl`. Each call writes `<DIR>/<component>/exchanges/<id>.json` (`DIR`
defaults to `.slop-dr/evidence`, and a path outside it is refused; a second call with the same
`id` writes `<id>-2.json`, never over the first), with the method, the path
template, the status, the query and header names, and the bodies. Header values are never
recorded, and redirects are not followed. Exit 0 means an expected status, 1 another status, and
2 a bad request file or no response.

For a sensitive component (the default, and also when the config cannot be read), a JSON body is
recorded only as its shape: each key path with its JSON types, never a value. A key that is not
a plain name, and every key of an object with more than 10 keys whose values all share one JSON
type (a map keyed by data, such as user names), is recorded as `*`. Any other body is recorded
as its byte count.

## CLI components

A `cli` component is a command-line program. Verified means its runs are pinned: a golden or
snapshot suite the repo already has, or scripted cases; its interface is snapshotted (a
`verify.snapshots` entry of the `--help` output, or `commands.drift`); and at least one case or
test expects a non-zero exit. The [audit checks](audit-checks.md#cli) list what counts.

Scripted cases are for commands nothing else pins. Each is one JSON file directly in
`verify.cases_dir` (goldens may sit in a subfolder such as `expected/`), run against
`commands.cli`:

```json
{"args": ["init", "--name", "x"],
 "stdin": "", "env": {"K": "v"}, "files": {"in.txt": "a"},
 "exit": 0,
 "stdout": "expected/init.out", "stderr_text": "",
 "stdout_contains": [], "stderr_contains": ["usage:"],
 "creates": ["x/config.toml"],
 "normalize": [["\\d{4}-\\d{2}-\\d{2}", "<date>"]],
 "timeout": 60}
```

Only `args` is required, and unknown keys are invalid. `stdout` and `stderr` name a committed
golden file relative to `cases_dir`; `stdout_text` and `stderr_text` give the exact text inline
(not both for one stream). A stream left out is not compared. `exit` defaults to 0. Line endings
are made LF, and each `normalize` pattern (multi-line regular expression) is applied to both the
expected and the actual output. `files` are created before the run; `creates` lists files the run
must leave. Paths in `files`, `creates`, and the goldens are relative, with no `..`.

Each case runs in a fresh temporary directory: the working directory is seeded from `files`,
`HOME` and the temporary-folder variables point inside it, `TZ=UTC`, `LC_ALL` and `LANG` are
`C.UTF-8`, then the case's `env` applies. Cases run with a minimal environment (`PATH` plus a
temporary home; on Windows also `SYSTEMROOT`, `COMSPEC`, `PATHEXT`, `WINDIR`), so tokens and
credentials in the caller's shell never reach them; set anything else in the case's `env`.
`commands.cli` runs without a shell and must not rely on the working directory: `{repo}` becomes
the repository's absolute path, as in `uv run --project {repo} mytool`,
`node {repo}/bin/mytool.js`, or `cargo run --manifest-path {repo}/Cargo.toml --`. A case that
times out (default 60 seconds) has its process group killed and fails.

The step passes when every case passes. A mismatch or a timeout fails; a program that cannot
start, an invalid case file, `cases_dir` missing, or `commands.cli` unset is an error, and a
folder with no case file fails. For a component that is not sensitive, the detail carries a diff
tail and `--evidence DIR` writes `DIR/cases/<id>.diff`; a sensitive component gets only
`<id>: <parts that differed>`.

## Data-model components

A `data-model` component is a schema and its data. Verified means a committed schema or
migrations, a check that the models still match the migrations (`commands.drift`), migrations
that apply to an empty database (`commands.migrate`), property tests (save then load, serialise
then parse), and committed samples of data in older shapes (`verify.compat_dir`). The
[audit checks](audit-checks.md#data-model) list what counts.

`commands.migrate` must never touch a database anyone uses. The skill holds `scratch_db.py`, a
stdlib wrapper: `python3 scratch_db.py [--engine sqlite|postgres] [--url-var NAME] -- <command>`
makes an empty database, runs the command with its URL in `DATABASE_URL` (or `NAME`) and its parts
in `SCRATCH_DB_ENGINE`, `SCRATCH_DB_NAME`, `SCRATCH_DB_HOST`, `SCRATCH_DB_PORT`, `SCRATCH_DB_USER`,
and `SCRATCH_DB_PASSWORD`, then removes it, and exits with the command's code (2 when the
database could not be made). The default engine is SQLite, a file in a new temporary folder.
With `--engine postgres` it creates `slopdr_scratch_<random>` on the server that
`SLOPDR_SCRATCH_PG` names, such as a throwaway container or a CI job's service, and drops only
that database afterwards; it needs `psql` and refuses any host but `localhost`, `127.0.0.1`, or
`::1`. Never point `SLOPDR_SCRATCH_PG` at a server that holds data anyone uses. The command must
read its database URL from the environment for the wrapper to reach it.

## The `sensitive` flag

Every component starts as `"sensitive": true`. Set it to `false` only for a component with
nothing to protect.

For a sensitive component:

| Surface | What is kept out | What is still shown |
|---|---|---|
| `verify.py` output and CI logs | The output of a failing command | The step, the status, and the command line to re-run locally |
| `check.py` output and CI logs | Tool messages, tool error output, and source lines | The rule id, the path and line, the counts, and the command line to re-run locally |
| Agent pipeline results | Case content, outcomes' text | Case ids, criterion ids declared by the pack, failure codes, counts |
| Snapshot and CLI case results | Diffs and output | Snapshot names, case ids, which parts differed, line counts |
| API exchanges (`call.py`) | Body values, header values | Method, path template, status, query and header names, body shapes |
| The `prove` summary | What the agent observed, free-text reasons, artifact names, answers to triggered questions | Entry names, statuses, reason codes, the commands that ran, triggered questions and their answer status |
| `slopdr harvest` output | Review comment text | Pull request numbers, paths, revert shas |
| Pull requests | Screenshots, recordings, traces | The summary above |
| git | Real cases | Synthetic and reviewed redacted cases |

`check.py` decides per file: a tool's message is shown only for a file owned by a component
marked `"sensitive": false`. The rule's own sentence from the ledger is always shown, which is
why a ledger correction must never contain data. The same holds for a triggered question's
text. Its answer is the agent's words, so the summary shows it only when every file the
question matched is listed and owned by a component marked `"sensitive": false`; unowned files
count as sensitive. Write an answer without record content either way: describe what you
checked, do not quote it.

Screenshots and other artifacts stay in the git-ignored evidence folder on the machine that ran
`/slop-dr:prove`. The audit fails a sensitive pipeline whose committed cases include one of
origin `real`.

The flag limits what Slop Doctor's own scripts print and write. It cannot stop a command you
registered from sending data somewhere itself, and an agent driving a sensitive UI still sees
the page. Treat it as one control among the ones you already have, not as a guarantee.
