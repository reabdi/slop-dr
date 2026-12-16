# Agent pipeline component: proving a change

Use this for each changed component with `"kind": "agent-pipeline"` in `plan.json`. The plan gives
the evidence directory (`evidence_dir`), the component's changed files, and the criteria map files
that match them, with the criterion ids in each. Read `.claude/skills/verify-<component>/SKILL.md`
first; it lists the pipeline's commands and how to read a failure. Run every command from the
repository root. Below, `<evidence dir>` is the plan's `evidence_dir`.

The component is sensitive unless the plan says `"sensitive": false`. For a sensitive component,
everything you write or say about this run names only case ids, criterion ids, failure codes, and
counts: no record content, no pipeline reasoning, no model output.

## 1. Check the criteria map still describes the change

For each criterion in the plan's `maps`, read its entry in the criteria map and the change, and
decide whether the change alters what the entry says the pipeline does (a criterion added, removed,
or judged differently; a prompt or pack file renamed). When it does, update the map entry to the new
behaviour in the same change, tell the person which entries you updated, and check the new
behaviour: a map that describes the old behaviour sends the next agent to check the wrong thing.
When the change adds a criterion no entry describes, add an entry for it.

## 2. Decide whether a live run is needed

A live run is needed when the change touches prompts, the criteria pack, or model settings. Check
the plan's `changed` list against the prompt files and pack named in the matching criteria maps
and against the eval config that sets the models. When in doubt, it is needed: the replay in step
4 serves saved responses, so it cannot show how a new prompt behaves.

## 3. Live run, when needed

```bash
python3 .slop-dr/bin/verify.py live --component <component> --set committed --evidence <evidence dir>
```

This calls the live models for every committed case, `verify.live_runs` times each. It writes
`<evidence dir>/verify-live.json` beside `verify.json`, and the summary lists its results. Note the
result line (`pass` or `fail`, and `<n>/<total> structural cases passed`) and any failing case ids
with their codes; you will report them in step 6. A `fail` or `error` on the `live` line saying the
committed index is stale or invalid means no case was run: fix the index as step 4 describes first.

Run `--set local`, over the real cases, only when the person asks, and only on their machine. Its
results go into your reply as counts and case ids, never into the repository or the pull request.

## 4. Deterministic verification

```bash
python3 .slop-dr/bin/verify.py ci --component <component> --evidence <evidence dir>
```

This checks the committed index is current, replays every committed case, and checks outcomes and
invariants. It writes `<evidence dir>/verify.json`, which the summary reads. It must exit 0.

- `fail <component> index` saying the index is stale: the change altered the cases, pack, or model
  settings. Regenerate the index as the skill's "When the case index changes" section shows, commit
  it, and run this step again.
- `error <component> replay` after a prompt or model change: saved responses no longer match the
  new requests. Re-record the committed set as the skill's "When prompts change" section shows,
  commit the recordings, and run this step again.
- `fail <component> replay` with case ids: the change broke those cases, or the cases need updating
  for an intended change. Tell the person which, by case id and failure code. Change an expected
  outcome only when the person confirms the new outcome is the intended one.

## 5. Record what was exercised

Write `<evidence dir>/exercised.json`: one object per criterion listed under the plan's `maps` for
this component, where `entry` is the criterion id.

```json
[{"component": "<component>", "map": "inspection-dates.md", "entry": "C2",
  "status": "exercised", "observed": "replay: 6/6 cases covering C2 passed; live: 6/6",
  "artifacts": [], "reason": ""}]
```

A criterion is `exercised` when at least one committed case covering it ran in step 4 (or step 3).
A case covers a criterion when the criterion is in the case's `criteria`, or the case has no
`criteria` list, in `.slop-dr/verify/<component>/cases.json`. Mark it `skipped`, with a reason such
as "no committed case covers C2" and `"reason_code": "needs_data"`, when none does: that is a gap
worth naming in the pull request. `observed` holds counts and case ids only.

When the criteria map's frontmatter lists a criterion under `unreachable`, record it as
`unreachable` with that reason code without trying to exercise it, unless this machine does have
what it needs; then exercise it as usual. When a criterion turns out to be unreachable and its map
does not list it, add it to the map's `unreachable` list, with the same reason code, in the same
change.

`reason_code` is required for `skipped` and `unreachable` records and is one of: `needs_backend`
(a service the pipeline calls is not available here), `needs_account` (no credentials for it
here), `needs_data` (no committed case covers the criterion), `needs_hardware`, `native_only`
(it exists only in a native build), `driver_limit` (the runner cannot exercise it),
`out_of_scope` (the change cannot affect the criterion), or `other`. The summary shows the code for every component and the `reason` text only for a component
that is not sensitive, so the code must be the true one.

If you edited the criteria map in step 1 or in this step, commit the edit and run `slopdr prove plan` again before
you write this file: the plan was made before the edit, so its entries and its list of Slop Doctor
files changed are out of date.

## 6. Report

Tell the person: whether the live run was needed and its result, the result of `verify.py ci`,
failing case ids with codes, and any criterion with no covering case.

The summary opens with a result line, `**Result: proven.**`, `**Result: partly proven.**` (the
only criteria not exercised are ones the map declares unreachable, recorded with the declared code),
or `**Result: not proven.**` with its reasons; the `verify` line shows the command that ran. Quote the result line, and never call a
`not proven` result proven.
