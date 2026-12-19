# Writing adapters

Slop Doctor's core knows nothing about any language or any kind of software. Adapters carry
that knowledge. Adding one means adding a folder; the core needs no change.

| Adapter | Folder | Teaches Slop Doctor |
|---|---|---|
| Stack | `adapters/stacks/<name>/` | A language's tools: how to detect them, what strict looks like, how to read their output, how to add a rule |
| Component | `adapters/components/<kind>/` | How one kind of software is verified: its map files, its harness, how to drive it |

Before you start, read an existing adapter of the same type. `adapters/stacks/python/` and
`adapters/components/ui/` are the shortest complete examples. The stacks are `python`,
`typescript`, `go`, `rust`, and `generic`; a language's compiler-as-type-checker (Go, Rust) is
shown in `go/` and `rust/`.

## Three rules for every adapter

1. **Audit code reads files and never runs a tool.** The audit must be static and give the same
   result for the same repo state. `detect`, `facts`, and `checks` may open files; they may not
   start a process.
2. **Anything copied into a target repo uses only the Python standard library.** Normalizers
   are vendored into `.slop-dr/bin/`, where nothing can be assumed to be installed.
3. **Details never carry content.** A check's detail may name file paths, tool names, ids, and
   counts. It must not quote source lines, tool output, or anything from a case or record,
   because details are printed in reports and CI.

## A stack adapter

```text
adapters/stacks/<name>/
  adapter.json
  adapter.py
  normalizers/<format>.py     one per tool output format
  scaffold.md
```

### `adapter.json`

```json
{
  "kind": "stack",
  "name": "python",
  "source_globs": ["*.py", "*.pyi"],
  "suppressions": [
    {"name": "noqa", "regex": "#\\s*noqa", "globs": ["*.py", "*.pyi"]}
  ],
  "tools": ["ruff", "flake8", "pylint", "mypy", "pyright"]
}
```

| Key | Meaning |
|---|---|
| `name` | The stack name people write in `config.json`. |
| `kind` | Always `"stack"`. |
| `source_globs` | File-name patterns that count as source for this stack. Map coverage only counts matching files. |
| `suppressions` | Inline disable comments to count and ratchet. Each has a `name`, a `regex` matched against each line, and the file-name `globs` it applies to. With `"observed": true` (the test skip, focus, and retry patterns) its hits are reported but never fail the ratchet, and the audit does not count them. |
| `tools` | The tools the adapter knows about. Informational. |

### `adapter.py`

Two functions.

```python
def detect(repo: Path, files: list[str]) -> list[dict]:
    """Where this stack is present, to draft config.json."""
    # returns [{"root": "<dir>", "stack": "<name>"}, ...]

def facts(repo: Path, files: list[str], component: dict, owned: list[str] | None = None) -> dict:
    """What tooling this component already has."""
```

`files` is every file git lists in the repo, as repo-relative POSIX paths. `owned` is the
subset this component owns (when it is `None`, use `slopdr.adapters.owned_files`). Look for a
tool's config in the component's root and then in each parent, with
`slopdr.adapters.ancestors`, because that is where the tools themselves look. Credit ast-grep
rules through `slopdr.adapters.ast_grep_rules`, which counts only rules that can see the
component's files, and `banned_api_rules` for the ones marked as a banned-API list. `facts` returns:

| Key | Type | Meaning |
|---|---|---|
| `linter` | string or `None` | The configured linter's name. |
| `typechecker` | string or `None` | The configured type checker's name. |
| `strict` | bool | The type checker's strict mode is on. |
| `boundaries` | string or `False` | The name of the import-boundary tool that is configured, or `False`. A banned-API list does not count. |
| `banned_api` | bool | A banned-API list is configured. |
| `custom_rules` | bool | Project-specific rules exist. |
| `ci_tokens` | dict | `{"linter": [...], "typechecker": [...], "boundary": [...]}`: the strings whose presence in a workflow file shows the tool runs in CI. Include indirect ones, such as `make lint` when the Makefile's `lint` target runs the linter. |

| `scopes` | dict, optional | Per tool, where its config was found and the scope that config states (paths or package names). The core uses it to credit the tool only to components the scope reaches. See the Python adapter. |
| `unknown` | list, optional | Which of `"typechecker"` and `"boundaries"` this stack cannot detect at all. Those checks are then not applicable unless the tool is declared in the component's `tools`. |
| `idle_ci` | dict, optional | Per `"linter"` or `"typechecker"`, why no gating CI runs it when a workflow that gates no change (tags, manual, schedule) would: the in-CI fail detail. See the Rust adapter. |

The core turns these facts into the [layer 1 and 2 checks](audit-checks.md). You do not write
checks for a stack.

### `normalizers/<format>.py`

One function that turns a tool's standard output into a list of violations:

```python
def normalize(stdout: str) -> list[dict]:
    # each item: {"rule": str, "path": str, "line": int, "message": str}
```

Paths may be absolute or relative to the directory the tool ran in; the ratchet resolves them.
Raise an exception on output you cannot parse. The ratchet reports that as a tool failure,
which is correct: unreadable output must never look like zero violations.

The file name is the `format` people put in a `checks` entry, so it may contain only letters,
digits, and underscores.

### `scaffold.md`

Instructions that `/slop-dr:encode` follows to add a rule with this stack's tools. Cover:

- which tools the adapter supports and where their rules live;
- how to build each of the five rungs with them;
- the `checks` entry to add to `config.json` for each tool, with a command that prints
  machine-readable output;
- how to write a rule message that tells the reader how to fix the cause;
- what to add to CI.

Write it for an agent that has never seen the stack's tooling conventions in this repo.

## A component adapter

```text
adapters/components/<kind>/
  adapter.json
  adapter.py
  scaffold.md
  prove.md
  templates/
```

`<kind>` must be one of the kinds the config accepts (`KINDS` in `slopdr/config.py`). The kinds
with an adapter are `ui`, `agent-pipeline`, `api`, `cli`, and `data-model`; `native-app` and
`library` are accepted and have none yet.

### `adapter.json`

```json
{
  "kind": "component",
  "name": "ui",
  "map_headings": ["Sub-features", "How to get to it", "Driving it", "Gotchas"]
}
```

`map_headings` are the four H2 headings every map file for this kind has, in order. Bullets
under the first heading are the map's entries, so the first heading should be the list of
behaviours.

### `adapter.py`

One function that returns the kind's own layer 3 checks:

```python
from slopdr.adapters import Check, layer3_checks

def checks(repo: Path, files: list[str], component: dict, ci: str) -> list[Check]:
    rows = [
        # (id, rung, passed, not_applicable, detail, remedy)
        ("l3.ui_proof_bar", 1, has_proof_bar, False,
         "the skill's SKILL.md has a \"## Proof bar\" section",
         "Add a \"## Proof bar\" section to the skill's SKILL.md with /slop-dr:verify-init."),
    ]
    return layer3_checks(component, rows)
```

`ci` is the commands CI runs for this component: the `run:` and `uses:` steps of the workflows
that run for its files. The core already provides the checks every kind
shares (kind set, skill present, doctor command, maps well-formed, verify in CI, maps cover
paths); add only what is specific to your kind. Prefix ids with `l3.` and a short tag for the
kind, and give every failing check a remedy that says what to do next.

A row may carry two more fields, an unknown reason and its remedy:
`(id, rung, passed, not_applicable, detail, remedy, unknown_reason, unknown_remedy)`. When the row
neither passes nor is not applicable and the reason is non-empty, the check is `unknown`, with
the reason as its detail and the remedy `adapters.L3_UNKNOWN_REMEDY` when none is given. Report
`unknown` only when the audit could not read what decides the check, such as test files in a
language the scan cannot read, and add the check's id to `DECLARABLE` in `slopdr/config.py` so a
`declared` entry can settle it.

`slopdr.adapters` (the package in `slopdr/adapters/`) has helpers the component adapters share: `owned_files` (the component's
files), `listed_json` (a JSON file git lists, or `None`), `id_list` (at most 10 ids, then `and
<n> more`), and `measured_stability` and `measured_sabotage`, which grade the `stability` and
`sabotage` sections of `measured.json`. `slopdr/assets.py` scans owned files for contracts,
schemas, migrations, snapshot, contract and property tests, and exit-code assertions.

An adapter may also export `runnable(component)`: whether `verify.py ci` has a step to run for
the component, which `l3.verify_in_ci` needs as well as `verify.py` in CI. Without it, only
`commands.verify` counts (and, for an agent pipeline, `commands.index` with `commands.replay`).
The `api` and `data-model` adapters export `runnable = runs_a_step` from `slopdr.adapters`
(`commands.verify`, `commands.drift`, `commands.migrate`, or a `verify.snapshots` entry); the
`cli` adapter adds `verify.cases_dir` with `commands.cli`.

Place each check on the rung that matches its meaning: rung 1 for "exists", rung 2 for
"enforced in CI", rung 3 for "strict or measured". A component cannot reach a level until every
check at that rung and below passes, so an over-strict rung 1 check blocks everything.

### `scaffold.md`

Instructions that `/slop-dr:verify-init` follows. The order that has worked:

1. Assess what already exists, before changing anything.
2. Wrap the existing harness. Never rewrite it.
3. Scaffold only what is missing, from `templates/`.
4. Write the skill and the map files.
5. Prove the harness works by using it once.

Say what to do when the component is sensitive, and say plainly what your approach cannot do.

### `prove.md`

Instructions that `/slop-dr:prove` follows to exercise one planned map entry and record the
result in `exercised.json`. Each record has a `component`, `map`, `entry`, and `status`
(`exercised`, `unreachable`, or `skipped`); anything not exercised needs a `reason` and a
`reason_code` from the fixed list.

### `templates/`

The skill and map skeletons, and any driver, that `scaffold.md` copies into the target repo.
Placeholders are written `{{name}}`.

## Testing an adapter

- Add a fixture repo under `tests/fixtures/` that is as small as it can be while showing the
  cases that matter: tool present, tool absent, strict on, strict off.
- Test `detect` and `facts` (or `checks`) against it, and test each normalizer against a
  captured sample of real tool output.
- Run the audit end to end on the fixture and check the levels are what you expect.
- Fixtures must be invented. Never copy code, configuration, or data from a private repo.

Then follow the adapter's `scaffold.md` yourself, or have an agent follow it, on a scratch copy
of a real repo. Instructions that read well often fail in the first five minutes of real use,
and that is the test that matters most. See [CONTRIBUTING](../CONTRIBUTING.md).
