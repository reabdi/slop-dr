# Configuration

All configuration lives in one committed file, `.slop-dr/config.json`. The first
`/slop-dr:audit` drafts it (see [how the config is drafted](audit-checks.md#how-the-config-is-drafted));
a person reviews and corrects it. A UI component's browser driver has its own settings file,
[`control.config.json`](#controlconfigjson).

The file must be **strict JSON**: no comments and no trailing commas. The scripts that run in
CI read it with Python's standard JSON parser.

## A complete example

```json
{
  "version": 1,
  "reviewed": true,
  "guardrail_changes": "observe",
  "revert_window": 200,
  "exclude": ["models/**", "tests/fixtures/**"],
  "tier": {"mode": "observe", "always_person": ["infra/**"], "two_person": ["migrations/**"], "revert_threshold": 0.1, "min_level": 2},
  "garden": {"instruction_line_budget": 200},
  "components": [
    {
      "name": "web",
      "stack": "typescript",
      "paths": ["web/**"],
      "kind": "ui",
      "sensitive": false,
      "commands": {
        "doctor": "node .claude/skills/verify-web/control.mjs doctor",
        "verify": "npm --prefix web run test:e2e"
      },
      "verify": {
        "coverage_exclude": ["web/src/generated/**"]
      }
    },
    {
      "name": "reasoner",
      "stack": "python",
      "paths": ["reasoner/**"],
      "kind": "agent-pipeline",
      "sensitive": true,
      "commands": {
        "doctor": "SLOP_DR_SET=committed python -m reasoner.evals index",
        "index": "python -m reasoner.evals index",
        "run": "python -m reasoner.evals run {case}",
        "replay": "python -m reasoner.evals replay {case}"
      },
      "verify": {
        "local_cases_dir": "/secure/eval-cases"
      }
    }
  ],
  "checks": [
    {"tool": "eslint", "format": "eslint", "command": "npx eslint . --format json", "cwd": "web"},
    {"tool": "ruff", "format": "ruff", "command": "ruff check --output-format json .", "cwd": "reasoner"}
  ]
}
```

The command lines above are illustrations. Yours come from how your repo already runs its
tools.

## Top-level keys

`slopdr` commands reject a key that is not in this table, at the top level or in a component
(`slopdr: .slop-dr/config.json: unknown key "guardrail_change" (did you mean "guardrail_changes"?)`,
exit 2), so a misspelled key cannot silently leave a setting at its default. A component's key
at the top level is named as such: `unknown key "declared" (it belongs inside a component)`. The
keys drafting writes for review (`exclude_reasons`, `folded`, `notes`, and a component's
`proposed_kinds`) are accepted. The `tier` and `garden` blocks, each `checks` entry, and a
component's `commands` and `verify` reject unknown keys the same way (`check 0 (ruff): unknown key
"pahts" (did you mean "paths"?)`, `component 'api': "verify" has unknown key "treshold" (did you
mean "threshold"?)`), and a check entry needs its four strings (`check 0 needs string tool,
format, command and cwd`). The scripts CI runs apply the same rules, in the same words: `check.py`
and `verify.py` exit 2 on such a config, and `tier.py` on such a config in the change, so a
misspelt key cannot pass CI while the audit rejects it. They reject an unknown `kind` too.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `version` | number | required | Must be `1`. |
| `components` | list | `[]` | The components of the repo. See below. |
| `checks` | list | `[]` | The lint and type-check commands the ratchet runs. See below. |
| `exclude` | list of strings | `[]` | [Path globs](#path-globs) for files kept out of scope: model weights, data, vendored or generated code, test fixtures. The audit, the ratchet (`check`, `baseline`, `tighten`, and the suppression scan), `slopdr prove plan`, `slopdr garden`, and vendor's [drafted install steps](commands.md#drafted-install-steps) all skip matching files. `prove plan` still lists changed files under `.slop-dr/` and `.claude/skills/verify-*`. A drafted config carries the folders drafting left out (see [drafting](audit-checks.md#how-the-config-is-drafted)). Widening it is reported as a [guardrail change](commands.md#guardrail-changes), `exclude widened: <globs>`. `slopdr` commands reject anything but a list of non-empty strings. |
| `enforce_patterns` | list of strings | `[]` | Names of [observed suppression patterns](audit-checks.md#observed-suppression-patterns) (`test-skip-py`, `test-xfail-py`, `test-only-js`, ...) that fail the ratchet like any other pattern: a count above the baseline prints `NEW VIOLATIONS suppressions <name>` and exits 1. Record the existing ones first with `python3 .slop-dr/bin/check.py baseline --tool suppressions --rule <name>`. Dropping a name is reported as a [guardrail change](commands.md#guardrail-changes), `enforced pattern dropped: <name>`. The base branch's vendored `check.py` must know the key (an older copy refuses it as unknown), so merge the upgrade's re-vendor first, then add the key. |
| `revert_window` | number | `200` | How many recent commits the audit reads to compute the revert rate and the verified-commits metric, and how many commits on the base ref the risk tier reads for its circuit breaker. `tier.py` requires a positive integer. |
| `guardrail_changes` | string | `"observe"` | What the ratchet does when a change weakens the guardrail itself (a check entry removed or changed, a suppression pattern removed or loosened, a file in `.slop-dr/bin/` or the vendored workflow changed, a custom checker or ast-grep rule under `.slop-dr/checkers/` or `.slop-dr/rules/` changed, or a file a check command names changed). `"observe"` prints each `GUARDRAIL CHANGED` line and a note, and does not change the exit code; `"enforce"` also exits 1, with a closing line on how an intended change lands. See [guardrail changes](commands.md#guardrail-changes). |
| `tier` | object | see below | The risk tier's settings. See [`tier`](#tier). |
| `garden` | object | see below | Settings for `slopdr garden`. See [`garden`](#garden). |
| `exclude_reasons` | object | absent | Written by drafting only: why each generated tree or example project it put in `exclude` is there (`"pkg/_sync/**": "generated: scripts/unasync.py writes it from pkg/_async"`). Nothing reads it; delete it once reviewed. |
| `folded`, `notes` | object | absent | Written by drafting only: a note per component that folds many packages, or that needs a word. Nothing reads them; delete them once reviewed. |
| `reviewed` | boolean | `true` | A drafted config is written with `false`. While it is `false`, every audit ends with a `Config not reviewed` reminder. Set it to `true` once a person has checked the components. |

`guardrail_changes` is read from the config **at the base ref**, not from the change, so a
pull request cannot switch enforcement off for itself. A base with no config, no key, or a
value other than `"enforce"` means `observe`; a change that turns on `enforce` takes effect
from the next change after it lands. `slopdr` commands reject any value other than the two
strings. Drafted configs are written with `"observe"`.

### `tier`

Settings for [`tier.py`](commands.md#tierpy), the risk tier. Every key is optional, and a
config with no `tier` block gets the defaults; drafted configs have none.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `mode` | string | `"observe"` | `"off"` prints only `slop-dr tier: off`. `"observe"` prints the tier, its reasons, and the approvals, writes the job summary, and exits 0. `"enforce"` does the same and exits 1 when the approvals on the head commit are fewer than the tier. |
| `two_person` | list of strings | `[]` | [Path globs](#path-globs). A change touching a matching path needs two people. |
| `always_person` | list of strings | `[]` | Path globs. A change touching a matching path always needs a person; it blocks `would be 0`. |
| `revert_threshold` | number | `0.1` | A number from 0 to 1. A touched component whose revert rate over the last `revert_window` commits is above it raises the tier by one, at most to 2. |
| `min_level` | number | `2` | An integer from 0 to 3. A touched component with a layer whose level in the base ref's [`levels.json`](#other-files-in-slop-dr) is below it blocks `would be 0` (`component below level <n>`). A layer whose level is `null` (no applicable check) is ignored. Levels never change the tier number. |

Like `guardrail_changes`, the tier reads this block, `revert_window`, and the components
from the config **at the base ref**, so a pull request cannot lower its own tier; a change to
them applies from the next change after it lands. Only when the base ref has no
`.slop-dr/config.json` is the change's own config used.

`slopdr` commands reject a `tier` that is not an object, an unknown key in it (`"tier" has unknown
key "<key>"`), a `mode` other than the three strings, a list that holds anything but non-empty
strings, a `revert_threshold` outside [0, 1] or not a number, and a `min_level` that is not an
integer from 0 to 3. `tier.py` exits 2 on a wrong `mode`, a list that is not a list of strings, a
`revert_threshold` outside [0, 1], a `min_level` that is not an integer from 0 to 3, or a
`revert_window` that is not a positive integer, and on an unknown key or `kind` in the change's
own config (the base's, which the change cannot edit, is read as it is). It skips component
entries without a string `name`, and treats every component as sensitive unless its
`sensitive` is `false`.

### `garden`

Settings for [`slopdr garden`](commands.md#slopdr-garden). The block and its key are optional.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `instruction_line_budget` | number | `200` | An integer of at least 1: how many lines the instruction files (`CLAUDE.md`, `AGENTS.md` in any case, `REVIEW.md`, `.github/copilot-instructions.md`, `.cursorrules`, `.windsurfrules`, `.claude/rules/`, and `.cursor/rules/`) may hold together before garden reports them as over budget. |

`slopdr` commands reject a `garden` that is not an object, an unknown key in it (`"garden" has
unknown key "<key>"`), and an `instruction_line_budget` that is not an integer of at least 1.

## Components

Each entry in `components` is an object.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `name` | string | required | A short name. It is used in file paths (`.claude/skills/verify-<name>/`, `.slop-dr/verify/<name>/`), so keep it simple. |
| `stack` | string | required | Which stack adapter applies: `typescript`, `python`, `go`, or `generic`. Any other value is accepted but gets only the core checks, and the audit warns about it. Code in another language belongs in a `generic` component. |
| `paths` | list of strings | required, non-empty | Globs for the files the component owns. See [path globs](#path-globs). |
| `kind` | string | `"unclassified"` | How the component is verified. One of `unclassified`, `ui`, `agent-pipeline`, `api`, `cli`, `data-model`, `native-app`, `library`. `ui` means a web interface driven in a browser, including a React Native app verified through its Expo web target. `ui`, `agent-pipeline`, `api`, `cli`, and `data-model` have a verification adapter; for `native-app` and `library` layer 3 scores `l3.kind_set`, which passes, and `l3.verify_in_ci`, by the component's tests in CI, and its Guardrails cell reads `tests run in CI` or `tests not run in CI`. |
| `sensitive` | boolean | `true` | Whether the component's data must stay off shared surfaces. See [verification](verification.md#the-sensitive-flag). |
| `trust_level` | number | `0` | Reserved. It is written into drafted configs but nothing reads it yet. See the [roadmap](roadmap.md). |
| `tools` | object of strings | `{}` | Tools the audit cannot detect for this component. See [`tools`](#tools). |
| `declared` | object | `{}` | Results for checks the audit could not tell, settled by reading the repository, each with its evidence. See [`declared`](#declared). Drafted configs do not carry it. |
| `commands` | object of strings | `{}` | The commands the verification runner runs. See below. |
| `verify` | object | defaults below | Settings for verification. |

### Path globs

Three forms are understood:

- `**` matches every file in the repo.
- `dir/**` matches every file under `dir/`. When `dir` holds wildcards (`packages/template-*/**`),
  each of its segments is matched as a shell-style pattern against one path segment, so the
  glob matches every file under each folder it names. A real folder whose name holds `[` or `*`
  (`routes/[[version]]/**`) is matched as written first.
- Anything else is matched as a shell-style pattern against the whole path (`*`, `?`, `[...]`).

When a file matches more than one component, the component with the longest matching glob owns
it. A file that matches none is reported as unowned. The audit warns about each `exclude` glob
and component `paths` glob that matches no file in the repository.

The glob-free start of the first `paths` entry is the component's root (`web/**` gives `web`).
Tool configuration is looked for there and in each parent folder up to the repository root.

### `tools`

Some tools cannot be detected from files: a Swift linter, `detekt`, a compiler other
than Rust's. Declare them so the audit can credit them and look for them in CI:

```json
"tools": {"linter": "swiftlint", "typechecker": "swift build", "boundary": "<command>"}
```

Each key is optional and each value is the command, or the distinctive part of it, as it
appears in a CI workflow. A declared tool counts as configured; the "runs in CI" check passes
only when a workflow really runs that command. Declare only what CI runs. A tool the stack
knows (Ruff, mypy, ESLint, tsc, ...) that CI runs on the component's files needs no entry,
even with no config file: the audit counts it as configured (see
[a tool CI runs with no config](audit-checks.md#audit-checks)).

**Settling a check the audit could not tell.** `tools` is also how to settle most checks listed
under `## Could not tell` (see [the unknown result](audit-checks.md#could-not-tell)). The rule
is: try `tools` first, re-run, and [declare](#declared) only what is still unknown.

- When CI runs the linter, type checker, or boundary tool through a command the audit does
  not follow (`nx affected`, `turbo`, `bazel`, `just`, a `make` target whose recipe it cannot
  read, ...), first check what that command really runs for the component. If it runs the
  linter, name the command CI runs it with: `"linter": "nx affected -t lint"`. With the tool
  named, the audit looks for that command in the component's workflows on every run and gives
  a plain pass or fail; it no longer reports the runner. Never name a command that does not
  run the tool: that is a declared fail.
- When the stack found a config it cannot read (a `.swiftlint.yml` in a `generic` component,
  say), declare that linter.
- When configs sit below a component's root, split the component instead, so each configured
  package has its own `paths` and its config is found at its root. Declaring the tool also
  settles it, but the audit then cannot read the config's settings.
- When the repo has another CI system's config, or CI runs a command the audit cannot read
  (an opaque script or action), record what you found with [`declared`](#declared). A tool
  declared in `tools` does not settle a check that another CI system's config makes unknown,
  because the command may run only there.

### `declared`

Some checks the audit cannot settle from the files: CI is configured in `.circleci/`, or a
step runs a script the audit cannot read. A person, or the agent in `/slop-dr:audit`, reads
the repository and records the answer, per check, with its evidence:

```json
"declared": {
  "l2.linter_in_ci": {"result": "pass", "evidence": ".circleci/config.yml:41 runs `npm run lint`",
                      "by": "agent", "date": "2026-11-23"}
}
```

Rules, checked when the config loads (a broken entry is a config error):

- Only a check the audit can report as unknown can be declared: `l1.boundaries_in_ci`,
  `l2.linter_in_ci`, `l2.typechecker_in_ci`, `l3.verify_in_ci`, `l2.linter_configured`,
  `l2.typechecker_configured`, `l2.typechecker_strict`, and the layer 3 checks the `api`, `cli`,
  and `data-model` adapters report unknown when their scan is incomplete:
  `l3.api_contract_present`, `l3.api_contract_tests`, `l3.api_contract_complete`,
  `l3.cli_runs_present`, `l3.cli_error_cases`, `l3.dm_schema_found`, `l3.dm_migrations_apply`, `l3.dm_property_tests`.
- Each entry has exactly the keys `result`, `evidence`, `by`, and `date`.
- `result` is `pass` or `fail`.
- `evidence` starts with `<file>:<line>`, then quotes what that line says in backquotes, such
  as ``.circleci/config.yml:41 runs `npm run lint` ``.
- `evidence` may be a chain of hops, each a `<file>:<line>` with its own backquoted quote,
  joined by ` → ` or ` -> `:
  ``.github/workflows/ci.yml:40 `mise run lint` → mise.toml:12 `eslint .` ``. An arrow inside
  backquotes, or not followed by a `<file>:<line>`, is plain text.
- A quote that holds a backquote goes in double backquotes, as in Markdown:
  ```CLAUDE.md:34 `` No `print()` in `src/` `` ```. A backquote escaped with a backslash is refused
  with that advice, in a declaration and in a hunt entry.
- `by` is `agent` or `person`.
- `date` is a real date, `YYYY-MM-DD`.

On every run the audit re-checks the evidence, hop by hop, each against its own file. The file
must be in the repo's file list (before `exclude` is applied) and readable, the line must
exist, and each backquoted snippet of that hop must appear within 3 lines of it. For an in-CI
check (`l1.boundaries_in_ci`, `l2.linter_in_ci`, `l2.typechecker_in_ci`, `l3.verify_in_ci`)
the first hop must be in a CI config: a `.yml` or `.yaml` file directly in `.github/workflows/`,
or another CI system's config. A configured or strict check may cite the config line directly. When one of these
fails, the declaration is stale: the check stays `unknown`, and its detail starts
`declaration stale: <why>`.

A declared fail cites the job or step that reaches the component and quotes what it runs, such
as ``.github/workflows/ci.yml:31 the only test step runs `pytest tests/unit` ``. Backquote only text within 3 lines of the cited line.

A declaration applies only while the audit computes `unknown` for that check. Then the result
is shown as `pass (declared)` or `fail (declared)` and counts toward the level like any other.
A declared fail is a gap, with the remedy to make CI run the check and update the declaration.
When the audit can compute the result itself, its own result wins, and the report says the
declaration is no longer needed. Every declaration, applied or not, is listed in the
[`## Declared`](audit-checks.md#declared) section of `audit.md`.

Declare `pass` only from a line that runs the tool on this component's files. Never declare
from what a tool usually does.

### `commands`

Commands run through the shell from the repository root.

| Key | Used by | Meaning |
|---|---|---|
| `doctor` | every kind | Confirms the thing under test is ready to run and reachable. Exit 0 means ready. The UI driver's doctor also checks freshness when its config says how; see [verification](verification.md#ui-components). |
| `verify` | every kind | The component's deterministic verification, usually its existing end-to-end or test suite. Runs in CI. A component of a kind with an adapter needs it for `/slop-dr:prove` to give `proven`; see [the result](verification.md#the-result). |
| `drift` | every kind (scored for `api`, `cli`, `data-model`) | A check that fails when a generated artefact no longer matches its source: the contract against the code, the models against the migrations. Runs in CI. |
| `migrate` | every kind (scored for `data-model`) | Applies every migration, in order, to a scratch database it creates. Runs in CI. |
| `cli` | `cli` | How to run the program for the scripted cases in `verify.cases_dir`. It is split like a shell command line but runs without a shell, in a temporary directory, so it must not rely on the working directory: `{repo}` is replaced with the repository's absolute path, as in `uv run --project {repo} mytool`, `node {repo}/bin/mytool.js`, or `cargo run --manifest-path {repo}/Cargo.toml --`. A relative program path with a `/` (`bin/mytool`) is resolved against the repository. |
| `index` | `agent-pipeline` | Prints a JSON description of the cases. Reads the environment variable `SLOP_DR_SET` (`committed` or `local`). |
| `run` | `agent-pipeline` | Runs one case against live models. `{case}` is replaced with the case id. |
| `replay` | `agent-pipeline` | Runs one case with every model call served from a saved response. `{case}` is replaced with the case id. Runs in CI. |

The output formats for `index`, `run`, and `replay` are in
[verification](verification.md#the-three-commands).

### `verify`

Keys you leave out take their defaults, so a config normally lists only what it changes.

| Key | Default | Meaning |
|---|---|---|
| `e2e` | `false` | UI components: set `true` only when `commands.verify` is an end-to-end suite that drives the app. Layer 3 reaches level 3 only then. |
| `coverage_exclude` | `[]` | Path globs for source files no map needs to cover, such as generated code. The audit states how many files were excluded, and `/slop-dr:prove` does not count a changed file they match as unmapped. |
| `threshold` | `1.0` | Agent pipelines: the share of replay runs that must pass in CI. A number above 0 and at most 1. |
| `live_threshold` | `0.9` | Agent pipelines: the share of live runs that must pass. |
| `live_runs` | `3` | Agent pipelines: how many times `verify.py live` runs each case. |
| `local_cases_dir` | `null` | Agent pipelines: where the local case set lives. Use a folder outside the repository, or one inside it that is git-ignored. The audit fails a sensitive component whose local folder holds files git can see. Leave it `null` when there is no local set. |
| `invariants` | `["criteria_addressed", "evidence_cited", "evidence_exists"]` | Agent pipelines: the built-in checks applied to every case result. |
| `required_tags` | `["missing_fields", "degraded_input", "contradictory"]` | Agent pipelines: bad-input tags that each need at least one structural case. |
| `not_met_outcomes` | `["not_met"]` | Agent pipelines: which outcome strings count as "not met" when the audit checks that every criterion has both a met and a not-met case. |
| `snapshots` | `[]` | Any kind: committed outputs `verify.py ci` compares exactly, each `{"name", "command", "file"}`. The command runs through the shell from the repository root; its output, with line endings made LF, must equal `file`, which is never written. See [verification](verification.md#steps-every-kind-can-register). |
| `contract` | unset | APIs: the committed contract's path (a file or a folder). Data models: the schema's path. Set it when the audit cannot find it, or to pick one of several. |
| `contract_tests` | unset | APIs: the paths (files or folders) of the tests that validate responses against the contract, when the audit cannot find them. |
| `property_tests` | unset | Data models: the paths of the property tests, when the audit cannot find them. |
| `cases_dir` | unset | CLIs: the folder of scripted cases, one JSON file per case directly in it, run against `commands.cli`. See [verification](verification.md#cli-components). |
| `compat_dir` | unset | Data models: a folder of committed samples of data in older shapes, which the repo's tests load. |

Checked when the config loads (a broken value is a config error): `contract`, `cases_dir`, and
`compat_dir` must each be a non-empty path inside the repository (relative, with no `..`);
`contract_tests` and `property_tests` must be lists of such paths; `snapshots` must be a list
whose entries each have a string `name`, `command`, and `file`, with a `name` that is unique and
made of letters, digits, `.`, `_`, or `-` (starting with a letter or digit), and a `file` inside the
repository. A path does not have to exist for the config to load; the audit checks that git lists
it.

## Checks

Each entry in `checks` tells the ratchet how to run one tool. The first four keys are required
strings.

| Key | Meaning |
|---|---|
| `tool` | A name for the tool. Baseline files are named after it. |
| `format` | Which normalizer reads the tool's output: `eslint`, `tsc`, `ruff`, `mypy`, `pyright`, `ast_grep`, `golangci`, or `generic`. `slopdr` commands reject any other value, since the ratchet could not run the entry; for another tool (clippy, shellcheck), use `generic` with a wrapper. |
| `command` | The command line, run through the shell. It must print the tool's machine-readable output to standard output. |
| `cwd` | The directory to run in, relative to the repository root. It must contain every file the tool has to read: a component's root when the component is one folder, else `.`. The audit uses it to decide which component an entry covers. |
| `paths` | Optional list of globs for the files the tool examines. The audit then credits the entry only to components that own a matching file. Required for a tool no stack adapter knows, such as a custom checker script; without it such an entry is credited to no component. The ratchet itself ignores this key. |

With `"format": "generic"` the command itself must print a JSON list of objects with the keys
`rule`, `path`, `line`, and `message`. This lets you ratchet any tool with a few lines of
wrapper script, and it is how structural rules are enforced ("every module has a test file"):
a small checker script committed in the repo, registered as a check entry with `paths`.

Add one entry per tool and working directory, not one per rule. `/slop-dr:encode` adds entries
for you.

## Other files in `.slop-dr/`

| Path | Committed | What it is |
|---|---|---|
| `config.json` | yes | This file. |
| `judgement.md` | yes | Design findings that need judgement. Copied into every audit report; never affects the levels. |
| `hunt.json` | yes | The gap hunt's entries (step 4 of `/slop-dr:audit`): gates that do not bite, each with file:line evidence the audit re-checks on every run (see [the gap hunt](commands.md#the-gap-hunt)). Ranked with the findings; never affects the levels. |
| `baseline/<tool>--<rule>.json` | yes | Known existing violations for one rule: a total and a count per path. |
| `ledger/<date>-<slug>.json` | yes | One file per correction that became a check. The ratchet prints an entry's `correction` sentence under a new violation of its rule, so it is written as an instruction and holds no data. An entry whose `source_ref` is `<path>:<line>` also carries `source_hash`, the cited line's text hashed when it was recorded, so the audit and `slopdr garden` find the line after it moves (`null` otherwise; entries from before 0.41.0 have no such key and keep the line as written). A rung 5 entry may also carry `trigger`, `{"paths": [<globs>], "added": <regex>}` with `added` optional, and `question`, a question `slopdr prove plan` asks when a change matches the trigger; both are `null` otherwise, and the question too holds no data (see [triggered questions](commands.md#triggered-questions)). An entry whose `source_ref` names a revert commit, or the commit it reverted, by a 7 to 40 hex prefix answers that revert (see [the metric](audit-checks.md#metrics)). |
| `rules/` | yes | ast-grep rules and their bad and good fixtures, when used. |
| `bin/` | yes | The vendored ratchet (`check.py`), its normalizers, the suppression patterns (`suppressions.json`; a pattern with `"observed": true` is reported and never fails the check), the verification runner (`verify.py`), the risk tier (`tier.py`), and a `VERSION` stamp. The vendored workflows run the ratchet and the tier from the base branch's copy of this folder; see [the CI workflow](commands.md#the-ci-workflow) and [the tier workflow](commands.md#the-tier-workflow). |
| `levels.json` | yes | The levels the last audit found, written by every audit and only when they changed, so it is byte-identical otherwise. The tier reads it from the base ref (see [`tier.min_level`](#tier)); `slopdr garden` compares a fresh audit with the copy committed at `HEAD`. Its shape is below. |
| `verify/<component>/cases.json` | yes | An agent pipeline's committed case index. |
| `verify/<component>/measured.json` | yes | An agent pipeline's stability, replay-agreement, and sabotage results. |
| `audit.md`, `audit.json`, `audit.prev.json` | no | The last audit, for people and for machines, and the last one that differed, for the "Since the last audit" section. |
| `evidence/` | no | Plans, results, answers to triggered questions (`answers.json`), screenshots, and summaries from `/slop-dr:prove`. `plan.json` records `tree`, the git tree the evidence is for. |

The audit maintains `.slop-dr/.gitignore` so the last two rows stay out of git; `levels.json`
is never in it.

`levels.json` holds, per component, the level and the passing and applicable check counts of
each layer, the same numbers as `levels` and `progress` in `audit.json` (observed checks are
left out there too). It has no timestamps and no details, and is written with sorted keys and
two-space indents:

```json
{"version": 1, "components": {"web": {"levels": {"1": 1, "2": 2, "3": null},
                                      "progress": {"1": [3, 3], "2": [5, 5], "3": [0, 0]}}}}
```

`progress` is `[passing, applicable]`; a level is `null` when the layer has no applicable check.
Commit it after each audit that changes it, so the next pull request's tier reads current levels.

## `control.config.json`

A `ui` component's browser driver, `.claude/skills/verify-<component>/control.mjs`, reads its
settings from `control.config.json` beside it. `/slop-dr:verify-init` writes it. It is strict
JSON; a wrong value makes the driver exit 2 and name the key.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `baseUrl` | string | required | The URL `launch` opens, or for an app with no server a file path relative to the repository root. |
| `port` | integer | required | Chromium's remote debugging port. `launch` refuses a port already in use, and says to set the environment variable `SLOPDR_UI_PORT`, which replaces `port` when set (for a second checkout on the same machine), or to change `port`. |
| `playwrightFrom` | string | the repository root | A directory, relative to the repository root, whose `node_modules` has the `playwright` package, for when a sub-package depends on it. |
| `chromiumArgs` | list of strings | `[]` | Extra Chromium arguments added at launch. |
| `launchTimeoutMs` | integer | `60000` | A positive number of milliseconds: how long `launch` waits for Chromium to answer and then to connect. Raise it on a slow machine. Other commands keep a 10-second connect timeout, so a stuck browser still fails fast. |
| `freshness` | object | not set | How `doctor` tells whether the app is current: `{"mode": "watch"}` or `{"mode": "stamp", "file": ..., "sources": [...]}`. See [UI components](verification.md#ui-components). |
