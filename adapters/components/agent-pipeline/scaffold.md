# Agent pipeline component: setting up verification

Use this for each component with `"kind": "agent-pipeline"` in `.slop-dr/config.json`: a system of
one or more model-driven agents that reasons over an input record against a pack of criteria and
gives an outcome per criterion. Below, `<component>` is the component's `name` in the config, and
every command runs from the repository root.

The goal is to make the repo's existing evals checkable by Slop Doctor without rewriting them.
You will assess the suite as it stands, wrap it in three thin commands, commit a description of
its cases, and then measure and harden it one gap at a time. The audit's `l3.ap_*` checks grade
the result from committed files only.

## Two things that hold throughout

**The existing suite stays as it is.** Its cases, expectations, and harness are the team's work and
encode decisions you cannot see. You add code next to it (the wrapper, a recording layer, new
synthetic cases) and leave the existing files unchanged. When something in the suite looks wrong,
report it to the person rather than fixing it, unless a harden step below is closing exactly that
gap with their agreement.

**Record content stays where it is.** The records may be confidential. Talk about cases only by
case id, criterion id, field path, and counts, in your replies, commits, and the files you write.
In practice:

- To learn a case file's structure, print its keys rather than opening it:
  `python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(sorted(d))' <case file>`.
  Open a case in full only when you know it is synthetic.
- When you run the repo's own harness or pipeline directly, send its output to `/dev/null` or to
  `.slop-dr/evidence/` (git ignores it) and read only the exit code and counts. Pipelines often
  log the record they are processing.
- New cases you write are invented from scratch. A real record with a few values changed is a
  redacted case, which needs the person's review before it can be committed; do not produce one
  yourself.

Whether the component is sensitive is its `sensitive` flag in the config (true by default). Treat
it as sensitive unless the flag is false.

## A partial setup is fine

Some steps may not be possible today: the repo has no way to record model responses, the
expected outcomes are free text, or real and synthetic cases are mixed in one folder and nobody
knows which is which. When a step cannot be completed, register what does work, leave the rest
unset, and tell the person which audit check stays a gap and why. A partly wrapped suite is a valid
stopping point; the audit shows what remains.

| What you could not do | What to register | Gaps that remain |
|---|---|---|
| Replay (no recording mechanism and no safe place to add one yet) | `index` and `run` | `l3.ap_replay_command`, `l3.ap_replay_agrees`, `l3.ap_stable` (`measure` needs both `run` and `replay`); `verify.py ci` checks only the index |
| Structured expected outcomes for some cases | those cases as `"judge": "model"` | they do not gate; `l3.ap_criteria_covered` and others may fail |
| Tell which cases are real | only the cases known to be synthetic in the committed set | `l3.ap_criteria_covered`, `l3.ap_bad_input_cases`, `l3.ap_levels` if too few remain |
| An index of any kind | nothing | `l3.ap_index_present`; the ten checks that read the index show as not applicable |

## 1. Assess the existing suite

Find out how the evals work and grade them, changing nothing. Do not run the suite in this step:
live runs cost tokens, and step 7 measures what needs running.

Find the suite. Look for directories such as `evals/`, `tests/evals/`, `golden/`, or `fixtures/`;
for eval frameworks in the dependencies (pytest with eval markers, promptfoo, deepeval, ragas,
inspect, an in-house runner); for scripts in the Makefile, `package.json`, or `pyproject.toml`;
and for eval steps in `.github/workflows/`. Then work out:

- where cases are stored, in what format, and how many there are (`find <dir> -type f | wc -l`);
- how one case is run, and what produces its result;
- how the result is graded: compared field by field, matched as text, or judged by a model;
- where the criteria pack lives and whether it has a version;
- where model names and settings are set;
- which file is the model client layer: the place every agent's model call goes through.

Grade the suite against these twelve questions. Answer each as **met**, **not met**, or
**unknown**, with the file you based it on.

| # | Question | Met when |
|---|---|---|
| 1 | Is there a gate that needs no model to judge the answer? | some cases are graded by comparing structured outcomes; model-graded evals are advisory only |
| 2 | Are expected outcomes structured? | expectations are an outcome per criterion, ideally with the cited fields, not free-text matches |
| 3 | Does every criterion in the pack have cases, including ones where it is not met? | each criterion id appears with both a met and a not-met expectation |
| 4 | Are there cases for bad input? | cases with missing fields, degraded input such as poor OCR, and contradictory records |
| 5 | Are model names and settings pinned in the eval config? | exact model versions, no `latest` aliases, settings such as temperature fixed |
| 6 | Do the evals run in CI with a threshold that fails the build? | a workflow runs them and a failure fails the job |
| 7 | Are cases tied to a version of the criteria pack? | each case records the pack version it was written against |
| 8 | Are there evals for single agents as well as the whole pipeline? | some cases run one agent alone |
| 9 | Is real record data separated from committed cases? | committed cases are synthetic or redacted; real ones live outside git |
| 10 | Does the same case give the same outcome on repeated runs? | usually unknown now; measured in step 7 |
| 11 | Does a replay command exist and agree with the live run? | usually unknown now; measured in step 7 |
| 12 | Does a deliberately broken change make the suite fail? | usually unknown now; measured in step 7 |

The audit checks only that model names are pinned (`l3.ap_models_pinned`); it does not check other
settings such as temperature. Report any unpinned setting to the person in this assessment.

Report the table to the person, with the case counts (total, structurally graded, model graded)
and anything you could not determine. If you find real records committed to the repo, say so
plainly: they are already in git history, and whether to move them out and rewrite history is the
person's decision.

## 2. Look for typed contracts between agents

A malformed handoff between agents should fail at once, not three agents later. Trace the data
from one agent to the next and note, for each handoff, whether it passes through a schema class
(a Pydantic model, a dataclass or TypedDict that is validated, a JSON Schema, a zod schema) or as
an untyped dict or string.

Report the untyped handoffs to the person as candidates for `/slop-dr:encode`, which can add a
schema at each one. Leave them as they are here.

## 3. Wrap the suite in three commands

The runner needs three commands, defined below, which you register in the config. If the existing
harness already has commands that take and print exactly the shapes required here, register those
directly. A wrapper is only for translating, so write one only when some of the shapes differ:
one small program inside the repo, next to the existing harness (for example
`evals/slop_dr_wrapper.py`), that calls the harness and translates its input and output.

**`index`** prints a JSON description of the cases, never their content. The environment variable
`SLOP_DR_SET` is `committed` or `local` and picks which set to describe (step 4 defines the sets).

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

How to fill each case entry from what the suite already has:

- `id`: the suite's own case id, when it does not identify a record. If ids or file names contain
  names, serial numbers, or other record values, use a neutral id instead (for example the first
  12 hex digits of the SHA-256 of the case's path) and resolve it back inside the wrapper.
- `level`: `pipeline` when the case runs the whole pipeline, `agent` when it runs one agent;
  `agent` names that agent, or is `null` for a pipeline case.
- `judge`: `structural` when the suite has an expected outcome per criterion; `model` when the case
  is graded only by a model or by free-text matching. Model-judged cases are reported but never
  gate.
- `origin`: `synthetic` (invented), `redacted` (a real record that a person has reviewed and
  stripped), or `real`. When you do not know, it is `real`.
- `pack_version`: the pack version the case was written against. If the suite does not record one,
  use `"unversioned"`; the audit will name those cases until someone confirms each against the
  current pack in step 8.
- `tags`: `missing_fields`, `degraded_input` (including low-quality OCR), or `contradictory` when
  the case really is one of these, plus any of the suite's own labels. Tag what is true of the case,
  not what would satisfy a check.
- `fields`: the paths of the fields present in the case's input, in the same notation the pipeline
  uses when it cites evidence, because the `evidence_exists` invariant compares the two. Paths only,
  never values. If the input has keys that are themselves data (a mapping keyed by serial number),
  write positions instead, as for list items.
- `criteria`: the criteria this case asks about, when it is not the whole pack.
- `expected`: the suite's expected outcome per criterion. If the suite's vocabulary for "not met"
  differs (for example `fail` or `insufficient`), keep its words and set `verify.not_met_outcomes`
  to them.
- `expected_evidence`: the fields each outcome must cite, when the suite records them.

`pack` and `settings` come from the suite's criteria pack and eval config. List in
`settings.models` exactly what the eval config sets.

**`run {case}`** runs one case through the existing harness, live, and prints a result on stdout:

```json
{"case_id": "case-001",
 "outcomes": {"C1": {"outcome": "met", "evidence": ["inspections[0].date"]}},
 "contract_errors": []}
```

`contract_errors` lists failed handoff validations. Write each as the handoff and the field path
(`"extractor->assessor: inspections[0].date"`), never the validator's message, because schema
libraries often quote the offending value. Exit 0 whenever a result was printed, even one with
wrong outcomes; exit non-zero only when the case could not be run. Stdout must hold only the JSON
object, so send everything else, including the harness's own prints, to stderr.

**`replay {case}`** does the same with every model call served from a saved response, and makes no
network call. This is what lets CI check every change at no token cost.

Here is a sketch of such a wrapper in Python. It is a sketch to adapt to the repo's own harness:
the imported names, how cases are found, and how results are read will all differ.

```python
"""Slop Doctor wrapper around the existing eval harness. Sketch: adapt to this repo."""
import contextlib
import json
import os
import sys
from pathlib import Path

from evals import harness  # the existing harness, used as it is

REPO = Path(__file__).resolve().parent.parent
COMMITTED_DIR = REPO / "evals" / "cases"


def local_dir() -> Path | None:
    config = json.loads((REPO / ".slop-dr" / "config.json").read_text())
    component = next(c for c in config["components"] if c["name"] == "<component>")
    where = component.get("verify", {}).get("local_cases_dir")
    return Path(where).expanduser() if where else None


def field_paths(value, prefix=""):
    """Paths of the leaves of a record, never their values."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield from field_paths(item, f"{prefix}.{key}" if prefix else key)
    elif isinstance(value, list):
        for i, item in enumerate(value):
            yield from field_paths(item, f"{prefix}[{i}]")
    else:
        yield prefix


def index() -> int:
    case_set = os.environ["SLOP_DR_SET"]
    folder = COMMITTED_DIR if case_set == "committed" else local_dir()
    entries = []
    for case in harness.load_cases(folder):
        entries.append({
            "id": case.id, "level": "agent" if case.agent else "pipeline", "agent": case.agent,
            "judge": "structural" if case.expected_outcomes else "model",
            "origin": case.meta.get("origin", "real"),
            "pack_version": case.meta.get("pack_version", "unversioned"),
            "tags": sorted(case.meta.get("tags", [])),
            "fields": sorted(field_paths(case.record)),
            "expected": case.expected_outcomes or {},
        })
    print(json.dumps({
        "version": 1,
        "pack": {"version": harness.PACK.version, "criteria": sorted(harness.PACK.criterion_ids)},
        "settings": {"models": sorted(harness.MODEL_SETTINGS.models)},
        "cases": sorted(entries, key=lambda e: e["id"]),
    }, indent=2, sort_keys=True))
    return 0


def result(case_id: str, mode: str) -> int:
    os.environ["EVAL_MODEL_MODE"] = mode  # read by the model client layer: live or replay
    case = harness.find_case(case_id, [COMMITTED_DIR, local_dir()])
    with contextlib.redirect_stdout(sys.stderr):  # keep stray prints out of the result
        outcome = harness.run_case(case)
    print(json.dumps({
        "case_id": case_id,
        "outcomes": {c: {"outcome": o.outcome, "evidence": sorted(o.cited_fields)}
                     for c, o in outcome.per_criterion.items()},
        "contract_errors": [f"{e.handoff}: {e.field_path}" for e in outcome.contract_errors],
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    command, *rest = sys.argv[1:]
    if command == "index":
        sys.exit(index())
    sys.exit(result(rest[0], "live" if command == "run" else "replay"))
```

### Recording model responses for replay

Replay needs no recording layer when the pipeline already gives the same output without calling a
model: its decisions are deterministic code, or every model response is already cached in the
repo and served from the cache. Then `replay` runs the same path as `run`, there is no record
command, and the generated skill says so (see step 6). Skip the rest of this section, and confirm
no network call is made as the last paragraph of this section describes.

If the repo already records and replays model responses (a cassette library, a fake client, a
response cache), use it. If it has none, add one in the repo's model client layer, the single
function or class every agent calls, so the agents themselves do not change. A sketch, to adapt in
the same way:

```python
import hashlib, json, os
from pathlib import Path


class RecordingMissing(Exception):
    pass


def complete(**request):
    mode = os.environ.get("EVAL_MODEL_MODE", "live")  # live, record, or replay
    folder = Path(os.environ.get("EVAL_RECORDINGS_DIR", "evals/recordings"))
    key = hashlib.sha256(json.dumps(request, sort_keys=True, default=str).encode()).hexdigest()
    path = folder / f"{key}.json"
    if mode == "replay":
        if not path.exists():
            raise RecordingMissing(key)  # a miss is an error, never a live call
        return json.loads(path.read_text())
    response = _live_complete(**request)  # the existing call
    if mode == "record":
        folder.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(response, sort_keys=True))
    return response
```

Recordings hold model output about a record, so they belong with the case set they came from:
recordings of committed cases go in the repo; recordings of local cases go under
`verify.local_cases_dir`. Have the wrapper set `EVAL_RECORDINGS_DIR` from the case's set. Record
the committed set once with the mode set to `record` (this costs tokens; tell the person how many
cases first). Make the recording layer its own commit, separate from the wrapper.

To confirm replay makes no network call, run it for one case with the model credentials removed,
for example:

```bash
env -u <API key variable> python3 evals/slop_dr_wrapper.py replay case-001 >/dev/null
```

It should exit 0. When the pipeline has no credential variable at all (it needs no model to
decide), this check does not apply; skip it. When a credential variable exists but the replay
path should never use it, run the replay with the variable set to a value that cannot
authenticate, so any call fails loudly, and check it still exits 0:

```bash
<API key variable>=invalid python3 evals/slop_dr_wrapper.py replay case-001 >/dev/null
```

### Register the commands

In the component's entry in `.slop-dr/config.json`, set the kind and commands. `{case}` is
replaced by the shell-quoted case id.

```json
{
  "kind": "agent-pipeline",
  "commands": {
    "doctor": "SLOP_DR_SET=committed python3 evals/slop_dr_wrapper.py index",
    "index": "python3 evals/slop_dr_wrapper.py index",
    "run": "python3 evals/slop_dr_wrapper.py run {case}",
    "replay": "python3 evals/slop_dr_wrapper.py replay {case}"
  }
}
```

`doctor` is the committed-set index command: it makes no model call and succeeds only when the
harness loads and the committed cases can be listed. Every component needs one; `prove` runs it
before it trusts any evidence, and the audit checks for it (`l3.doctor_command`).

When the pipeline has existing unit tests, also register `commands.verify` as the command that
runs them without live model calls (for example `"verify": "python3 -m pytest tests/unit"`).
`/slop-dr:prove` cannot reach `proven` for this component without it.

Check each one: `SLOP_DR_SET=committed python3 evals/slop_dr_wrapper.py index >/dev/null` exits 0,
and the replay command exits 0 for one committed case. Leave out any command you could not build.

## 4. Separate the committed set from the local set

The **committed set** holds synthetic and redacted cases only, with their recordings, and is all
that CI ever runs. The **local set** holds everything else, including every case whose origin is
unknown. It lives outside the repository, in a folder only the people who may see the records can
read, and is run by a person on their own machine.

1. Choose the local folder. If the real cases already live outside the repo, use that folder. If
   they are inside the repo, ask the person where they should live; moving them is their call.
2. Set `verify.local_cases_dir` in the component's config to that folder. The audit accepts a path
   outside the repository, or one inside it that is git-ignored and has no tracked files. When
   there is no local case set (every case is synthetic or reviewed redacted and committed), leave
   `verify.local_cases_dir` unset, and say so in the generated skill (see step 6).
3. Make `index` with `SLOP_DR_SET=committed` describe only committed cases and
   `SLOP_DR_SET=local` only local ones.

Never copy local case content into the repository. When the committed set lacks a kind of case,
step 8 adds invented ones.

## 5. Commit the index

Write the committed set's index with sorted keys:

```bash
SLOP_DR_SET=committed python3 evals/slop_dr_wrapper.py index | python3 -c 'import json,sys; print(json.dumps(json.load(sys.stdin), indent=2, sort_keys=True))' > .slop-dr/verify/<component>/cases.json
```

Then run `python3 .slop-dr/bin/verify.py doctor --component <component>` and
`python3 .slop-dr/bin/verify.py ci --component <component>`. Both must exit 0; `doctor` prints
`pass <component> doctor`, and `ci` prints `pass <component> index` and, when replay is registered, `pass <component> replay` with the count
of structural cases passed. Exit 1 means a step failed and 2 means a command could not run; the
lines below the step say which case ids failed and with which code. When no `verify` command is
registered, `ci` also prints `skipped <component> verify`; that line is expected.

When replay fails on cases the pipeline really gets wrong today, that is a finding about the
pipeline. Leave the expected outcomes as they are, tell the person which case ids fail, and with
their agreement set `verify.threshold` to the current pass rate so CI stops it getting worse.
Raising the threshold back to 1.0 is then a harden item.

Slop Doctor's workflow, `.github/workflows/slop-dr.yml`, runs `verify.py ci`, so once it is in
place, committing this file puts the index check and replay into every pull request. If the repo
has no such workflow, or its CI does not run `python3 .slop-dr/bin/verify.py ci`, tell the person:
until it does, rubric question 6 stays not met.

## 6. Write the criteria map

Install the skill skeleton `templates/SKILL.md` as `.claude/skills/verify-<component>/SKILL.md`
and fill in its placeholders, the values written in double braces: `{{component}}`, `{{paths}}`,
`{{local cases dir}}`, `{{index command}}`, `{{run command}}`, `{{replay command}}`, and
`{{record command}}`. Text in angle brackets, such as `<criterion>` in the failure-code table,
stays as it is. Check that nothing is left to fill in; this must print nothing:

```bash
grep -n '{{' .claude/skills/verify-<component>/SKILL.md
```

Two parts of the template may not apply, and the template has a note in double braces at each
saying what to write instead; follow the note, then delete it:

- When replay needs no recording layer (step 3), there is no record command, and the "When
  prompts change" section says that replay needs no recordings and why, for example "decisions
  are deterministic code, so replay runs the same path as run".
- When there is no local case set (step 4), the "Handling record data" section says this
  component has no local case set, so every case is in the committed set.

Add this to the end of the skill's "Reading a failure" section, word for word:

```markdown
Never skip, sleep on, or retry a failing or flaky test to get a pass (a case counts as a test),
and never loosen a case's expected outcome to match what the pipeline did; find the cause, or
delete the test and record why in the pull request. When three fix rounds have not made it pass, stop and hand the
decision to the person, with what you tried in each round and what it showed.
```

Then write one map file per criterion group at
`.claude/skills/verify-<component>/references/<group>.md`, from `templates/criteria-map.md`. A group
is whatever the pack already groups together, or the criteria one agent decides.

Each map's `paths` frontmatter lists globs for the code that decides those criteria: the agents,
their prompts, and the pack entries. "What it checks" has one list item per criterion, named by
its id. Refer to inputs by field path and committed case id only.

Declare each criterion the standard setup cannot exercise in the map's frontmatter, under
`unreachable`: one that needs a service, an account, or data the standard setup lacks, or that the
runner cannot exercise. Replace `unreachable: []` with one item per criterion, as
`<criterion id>: <reason code>`, with the code one of `needs_backend`, `needs_account`,
`needs_data`, `needs_hardware`, `native_only`, `driver_limit`, `out_of_scope`, or `other`:

```yaml
unreachable:
  - C7: needs_backend
```

Each id must be a criterion under "What it checks", or the audit reports the map as malformed.
Leave `unreachable: []` when every criterion can be exercised. Keep the list current as criteria
and cases change: it is the only place that says what cannot be exercised, `prove` records these
criteria without running them, and the audit reports the share of mapped behaviours that can be
exercised.

When the pack gives only criterion ids, with no text that says what each one decides, ask the
person what each decides. If nobody can say, write the entry from the expected evidence field
paths of the committed cases that cover it (the `expected_evidence` in the index), and end the
entry with `needs review`, so the next reader knows it is inferred, for example
`- C4: decided from inspections[].date and unit.serial; needs review`.

## 7. Measure

These steps call the live models. Tell the person roughly how many calls they make (cases × runs)
before you start.

**Stability and replay agreement.** Run:

```bash
python3 .slop-dr/bin/verify.py measure --component <component> --runs 5
```

It runs every committed structural case five times live and once in replay, and writes
`.slop-dr/verify/<component>/measured.json`. It prints `stability: <n> unstable of <total>` and
`replay agreement: <n> disagree of <total>`, with the case ids. It needs both `run` and `replay`
registered.

**Sabotage.** A suite that still passes after a deliberate break is not protecting anything. Make
each break in a scratch `git worktree`, never in the working tree, so nothing you break can be
committed by accident. The worktree contains only committed files, so commit steps 3 to 6 first.
For each mutation:

```bash
scratch="$(mktemp -d)/sabotage"
git worktree add --detach "$scratch" HEAD
# make one deliberate break inside "$scratch", for example:
#   replace one agent's prompt with an empty string, or
#   change one decision rule, or one agent's model setting
(cd "$scratch" && python3 .slop-dr/bin/verify.py live --component <component> --set committed --runs 1)
echo "exit $?"
git worktree remove --force "$scratch"
```

If the run needs git-ignored files such as an `.env` with credentials, point at the main tree's
copies (its exported variables) rather than copying them in. A virtual environment from the main
tree is different: see the check below before you trust a pass.

Read the exit code. Any non-zero exit that the break itself causes counts as caught, because CI
would fail too: exit 1 because cases failed, or exit 2 because the break made the index invalid
or made the pipeline crash. Exit 0 means the suite passed, so the break was missed. When the exit
is 2 because of the worktree setup (a missing dependency or credential), the break was not tested
yet: fix the setup and run again. After three fix rounds that do not get it to run, stop and hand
the decision to the person, with what you tried in each round.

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

Record each result from the main working tree, describing the change without any record content:

```bash
python3 .slop-dr/bin/verify.py record-sabotage --component <component> --mutation "inverted the decision rule for C2" --caught
python3 .slop-dr/bin/verify.py record-sabotage --component <component> --mutation "blanked the extractor prompt" --missed
```

Choose breaks that test the cases. Removing a criterion from the pack is usually caught by the
index check before any case runs, so it shows little about the cases themselves. Make at least one
break that leaves the index valid, such as blanking one agent's prompt; do one for each agent. When
the pipeline has no prompt files, change one decision rule or one agent's model setting instead.
Run `git worktree list` at the end to confirm no scratch worktree is left.

Commit `measured.json` as its own commit after the setup commit. It records the commit that was
checked out when `measure` ran, which is the commit before the one that adds the file, so that
value is expected and is not a mistake.

## 8. Harden, one gap at a time

Run the audit, with the CLI path the verify-init skill gives:

```bash
slopdr audit --repo .
```

Read the `l3.ap_*` rows for this component. Close them in this order,
one gap per change, each as its own reviewable commit or pull request:

1. `l3.ap_data_separated`, because a leak cannot be undone.
2. Rung 1: `l3.ap_run_command`, `l3.ap_index_present`, `l3.ap_structural_gate`.
3. Rung 2: `l3.ap_replay_command`, `l3.ap_criteria_covered`, `l3.ap_bad_input_cases`,
   `l3.ap_models_pinned`, `l3.ap_cases_versioned`, `l3.ap_levels`.
4. Rung 3: `l3.ap_stable`, `l3.ap_replay_agrees`, `l3.ap_sabotage_caught`.

| Gap | How to close it |
|---|---|
| `l3.ap_structural_gate` | give some cases an expected outcome per criterion, with the person confirming each expectation |
| `l3.ap_criteria_covered` | add invented cases for the named criteria: one where each is met and one where it is not |
| `l3.ap_bad_input_cases` | add invented cases with the named tags: fields left out, garbled text, records that contradict themselves |
| `l3.ap_models_pinned` | replace aliases with exact model versions in the eval config, then regenerate the index |
| `l3.ap_cases_versioned` | have the person confirm each named case against the current pack, then record the pack version on it |
| `l3.ap_levels` | add cases that run a single agent on its own, or whole-pipeline cases if only agents are covered |
| `l3.ap_stable` | find why each named case varies (temperature, an ambiguous criterion, an order-dependent prompt) and report it; do not loosen its expectation |
| `l3.ap_replay_agrees` | find what differs between the live and replayed run of each named case, usually a recording keyed on something that changes |
| `l3.ap_sabotage_caught` | add a case or invariant that fails under the missed mutation, then re-run that mutation |

New cases are invented records. When a local case shows a pattern worth covering, describe the
pattern in words (for example "two inspections on the same date with conflicting readings") and
write a fresh record that has it, with made-up values throughout. Each case you add changes the
committed index, so regenerate `cases.json` as in step 5 and confirm `verify.py ci` passes in the
same change. Re-run `measure` after changes to prompts or to many cases.

## 9. Cost tiers

- On every pull request, CI runs `python3 .slop-dr/bin/verify.py ci`: the index check, replay, and
  invariants. It makes no model calls.
- When a change touches prompts, the criteria pack, or model settings, run
  `python3 .slop-dr/bin/verify.py live --component <component> --set committed` before merging.
  Running the same on a schedule (weekly, say) catches drift on the provider's side.
- `--set local` runs the real cases. Only a person who may see them runs it, on their own machine,
  never CI.

Tell the person which of these you set up and which they still need to schedule.
