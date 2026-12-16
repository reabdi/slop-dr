---
name: verify-{{component}}
description: Runs the {{component}} agent pipeline's eval cases (recorded replay, live runs, and invariant checks) to check that a change still reaches the right outcome for every criterion. Use after changing anything under {{paths}}, especially prompts, the criteria pack, or model settings, before calling the change done or opening a pull request.
---

# Verify {{component}}

This skill checks the {{component}} pipeline against its eval cases. Each case is an input record
with a known outcome per criterion; a run passes when the pipeline gives those outcomes, cites
the record fields it relied on, and addresses every criterion it was asked about. No model judges
the answer in the gate: outcomes are compared structurally.

Run every command from the repository root.

## Handling record data

This component is marked sensitive in `.slop-dr/config.json`. Its records may be confidential, so:

- Talk about cases only by case id, criterion id, and counts. Never paste a case's input, the
  pipeline's reasoning, or a model response into a commit, a pull request, an issue, or your reply.
- The committed set (synthetic or redacted cases) lives in the repository. The local set (real
  cases) lives in `{{local cases dir}}`, outside git. Never copy a local case, or text from one, into
  the repository, including as a "new synthetic case". {{If this component has no local case set,
  replace the two sentences before this one with: "This component has no local case set; every
  case is in the committed set." Delete this note either way.}}
- `verify.py` already withholds command output for this component. When you run the pipeline's own
  commands directly to debug, keep their output in your terminal or in `.slop-dr/evidence/`, which
  git ignores.

## Commands

| Command | What it does | Cost |
|---|---|---|
| `python3 .slop-dr/bin/verify.py ci --component {{component}}` | checks the committed index is current, then replays every committed case from saved responses and checks outcomes and invariants | no model calls |
| `python3 .slop-dr/bin/verify.py live --component {{component}} --set committed` | runs every committed case against the live models, `verify.live_runs` times each | model tokens |
| `python3 .slop-dr/bin/verify.py live --component {{component}} --set local` | the same over the local set of real cases; only on a machine that has them, and only when the person asks | model tokens |
| `python3 .slop-dr/bin/verify.py measure --component {{component}}` | re-measures stability and replay agreement into `.slop-dr/verify/{{component}}/measured.json` | model tokens |

Each prints one line per step (`pass`, `fail`, `error`, or `skipped`) followed by the failing case
ids and their failure codes. Exit 0 is a pass, 1 a failure, 2 an error (a command could not run or
printed something unreadable), which never counts as a pass.

The pipeline's own commands, which the above call:

- index: `{{index command}}` (prints the case index; `SLOP_DR_SET=committed` or `local` picks the set)
- run: `{{run command}}`
- replay: `{{replay command}}`

## Reading a failure

| Code | Meaning |
|---|---|
| `mismatch:<criterion>` | the outcome for that criterion differs from the expected one |
| `missing_evidence:<criterion>` | the result did not cite a field the case expects |
| `criteria_addressed:<criterion>` | the pipeline gave no outcome for a criterion it was asked about |
| `evidence_cited:<criterion>` | an outcome cites no field at all |
| `evidence_exists:<criterion>` | an outcome cites a field the input does not have |
| `contract_errors` | a handoff between agents failed its typed contract |

The criteria map under `references/` has one file per criterion group: what each criterion checks,
which inputs trigger it, which agents decide it, and what usually goes wrong. Open the file for the
failing criterion before changing a prompt.

## When the case index changes

After adding, removing, or editing a committed case, or changing the pack version or model
settings, regenerate the committed index and commit it with the change:

```bash
SLOP_DR_SET=committed {{index command}} | python3 -c 'import json,sys; print(json.dumps(json.load(sys.stdin), indent=2, sort_keys=True))' > .slop-dr/verify/{{component}}/cases.json
```

`verify.py ci` fails with "stale" until you do.

## When prompts change

Replay serves saved model responses, matched to each request. After changing a prompt, the model
settings, or anything else that alters what the agents send, the saved responses no longer match
and `verify.py ci` reports `error {{component}} replay`. Re-record the committed set (this calls the
live models once per committed case) and commit the new recordings with the change:

```bash
{{record command}}
```

Recordings of local cases stay under `{{local cases dir}}`, never in the repository.

{{If replay needs no recordings here (the decisions are deterministic code, or every model
response is already cached in the repository), there is no record command: replace this section,
from "Replay serves saved model responses" to here, with a sentence saying replay needs no
recordings and why, and that a prompt or model change still needs a live run of the committed set
(`python3 .slop-dr/bin/verify.py live --component {{component}} --set committed`). Delete this
note either way.}}
