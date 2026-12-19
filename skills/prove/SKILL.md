---
name: prove
description: Proves a change works before review by mapping the changed files to components and their map entries, running each component's doctor and deterministic verification, exercising every affected entry through the component's verification skill, and writing an evidence summary for the pull request. Use when a change is ready for review, when someone asks for evidence that a change works, or before opening or updating a pull request in a repo set up with /slop-dr:verify-init.
---

# Slop Doctor prove

A reviewer can trust a change with less line-by-line reading when it comes with evidence that the
software was run and behaved as intended, and an honest list of what was not checked. Your job is
to produce that evidence for the current branch: plan what the change touches, check each
component is ready, run its verification, exercise each affected behaviour as its map says, and
write a summary the person can add to the pull request.

The evidence is only worth something if it is honest. When verification fails, cannot run, or
covers only part of the change, say so plainly; a partial run presented as proof is worse than no
evidence, because the reviewer stops looking.

For a component marked `sensitive` (the default), everything you write or say about this run names
only component names, map file names, entry names, case ids, criterion ids, failure codes, and
counts. Screenshots, page text, record content, and pipeline output stay in the evidence folder on
this machine; what you read while driving the software stays out of your replies, the files you
commit, and the pull request. Describe what you saw in words ("the message appears after the
click and is hidden again after a reload") rather than quoting it.

## Running the tool

The skill's base directory is the folder this `SKILL.md` is in; the agent that loaded the skill
told you that folder or this file's path (Claude Code and Codex both do). The Slop Doctor CLI
lives two levels above it, at `<skill base directory>/../../bin/slopdr`, and needs only
Python 3.11 or newer. Run every command from the root of the target repository. For example, if
the base directory is `/home/me/.claude/plugins/slop-dr/skills/prove`:

```bash
python3 /home/me/.claude/plugins/slop-dr/skills/prove/../../bin/slopdr prove plan --repo .
```

Below, `slopdr` is shorthand for `python3 <skill base directory>/../../bin/slopdr`.

Other Slop Doctor skills are written below the way Claude Code invokes them, as
`/slop-dr:<name>`. Codex lists the same skill as `slop-dr:<name>`: type `$` and its name, or pick
it from `/skills`. The
verification runner vendored into the repo is run directly as `python3 .slop-dr/bin/verify.py`.

## Before you start

The repo needs `.slop-dr/config.json` and the vendored runner `.slop-dr/bin/verify.py`. If either
is missing, the repo has not been set up for verification: tell the person and offer
`/slop-dr:verify-init`.

Evidence goes in `.slop-dr/evidence/<branch>/`, which must be git-ignored, because it holds
screenshots and run output that may show real records. Check before anything is written there:

```bash
git check-ignore -q .slop-dr/evidence/probe && echo ignored
```

It must print `ignored`. If it does not, run `slopdr audit --repo .`, which adds the missing
`evidence/` line to `.slop-dr/.gitignore`, and check again.

## 1. Plan

```bash
slopdr prove plan --repo .
```

When the person names a base branch or ref, pass it: `slopdr prove plan --repo . --base origin/main`.
Without `--base`, the base is `origin/HEAD` when it exists, otherwise `HEAD`, which covers only
uncommitted changes. The plan takes in committed changes since the merge base, uncommitted changes,
and untracked files.

When it falls back to `HEAD`, it prints this to stderr:

```text
note: no origin/HEAD; comparing against HEAD covers only uncommitted and untracked changes. Pass --base <ref> to include commits.
```

The branch's commits are then left out of the plan. A repo with no remote has no `origin/HEAD`,
so there always pass a base: the branch the work started from, such as `--base main`, and run the
plan again.

It worked when it exits 0 and prints the path of `plan.json`, in the evidence directory. Exit 2 with
a `slopdr: ...` message means it could not plan (not the root of a git repository, a base ref that
does not exist, or an invalid config); fix that and run it again.

Read `plan.json`:

- `evidence_dir`: the evidence directory for this branch, such as `.slop-dr/evidence/my-branch`.
  Below, `<evidence dir>` is this value.
- `components`: one entry per component with changed files, each with `name`, `kind`, `sensitive`,
  `changed` (its changed files), `maps` (each with the map `file`, the changed files it `matched`,
  the `entries` to exercise, and `unreachable`, the entries the map declares unreachable, each
  with its reason code), `malformed_maps`, `unmapped` (changed source files no map covers), `uncounted` (changed
  files no map needs to cover: tests, files that are not the stack's source, files in
  `verify.coverage_exclude`),
  `commands`, and `instructions` (the adapter's `prove.md`, or `null` when the kind has no
  adapter). The kinds with an adapter are `ui`, `agent-pipeline`, `api`, `cli`, and `data-model`.
- `unowned`: changed files that belong to no component.
- `tooling`: changed Slop Doctor files, those under `.slop-dr/` (other than the evidence folder)
  and under `.claude/skills/verify-*/`. They are not assigned to a component and are not a map
  gap, but the summary lists them, because a changed config can loosen a threshold or a
  `sensitive` flag and a changed map changes what the next run checks.
- `questions`: the triggered questions this change raises, one per ledger entry whose trigger
  matches, each with its `id`, the `question`, the matched `files` (at most 10), and
  `files_total`. You answer them in step 6. `[]` when there are none.
- `ledger_errors`, only when some ledger entries could not be read or have a malformed trigger:
  their file names. Tell the person; their questions are missing from the plan until the
  entries are fixed.

If `components` is empty, the change touches no component: tell the person there is nothing to
verify, answer any `questions` as step 6 says, and go to step 7 so the summary records that. If a component's `instructions` is `null`,
its kind is `unclassified` or has no adapter yet: say that this component cannot be exercised, and
offer `/slop-dr:verify-init` for it. The summary lists such a component under
`### Not verifiable here` (name and kind), and it leaves the result alone. Name any `malformed_maps` to the person: they were not used
for matching, so their entries are missing from the plan until they are fixed.

## 2. Check each component is ready

For a UI component, start the app and the browser first, as its skill
`.claude/skills/verify-<component>/SKILL.md` says under "How to launch", because its doctor checks
that both are reachable. It also checks that the app is serving the current code when the skill's
`control.config.json` sets `freshness`: a `freshness: STALE (...)` line makes it fail. That is a
readiness failure to fix by rebuilding or restarting the app, never to work around by editing or
removing the `freshness` setting. When it prints `freshness: not checked`, nothing checks the
build, so restart the app, or confirm it rebuilt, after the last source change and before you
drive anything. When the first entry you exercise in step 5 does not show the change,
suspect a stale build: restart the app and drive it again before you record a failure.
For an API component, start the server first, as its skill says under "How to launch": its doctor
calls the server. Then run the doctor for every component in the plan in one invocation,
with one `--component` per component:

```bash
python3 .slop-dr/bin/verify.py doctor --component <component> --component <other component> --evidence <evidence dir>
```

It writes `<evidence dir>/verify-doctor.json`, which the summary reads for its `### Readiness`
section, and leaves `verify.json` alone. Each run replaces that file with the components named in
it, so after a fix run the whole command again.

Each component must have a `pass <component> doctor` line, and the command must exit 0. Stop on
anything else, because evidence from
a stale or unreachable build is not evidence: fix what it reports (usually the app is not running
or not rebuilt) and run it again. When the doctor fails after you have driven entries, fix
readiness, run the doctor again, and exercise the entries again once it passes; never record an
entry driven before the doctor passed. The summary marks every exercised entry of a component
whose readiness did not pass with
`(readiness did not pass; this evidence may be about a stale or unready build)`. For a sensitive component the runner withholds the command's
output; to see what it reports, run the component's `doctor` command from `plan.json` yourself.
If it prints `skipped <component> doctor` and
`slop-dr: nothing to verify`, the component has no doctor command; tell the person nothing
confirms the build is fresh, and offer `/slop-dr:verify-init` to add one before you go on.

## 3. Run the deterministic verification

Run every component in the plan in one invocation, with one `--component` per component:

```bash
python3 .slop-dr/bin/verify.py ci --component <component> --component <other component> --evidence <evidence dir>
```

This runs each component's `verify` command and any `drift`, `migrate`, snapshot, or scripted-case
step it registers, and, for an agent pipeline, checks its committed index and replays its committed
cases. It writes `<evidence dir>/verify.json`, which the summary reads.
Each run replaces that file with the results of the components named in it, which is why they are
all named in one run. When a component's `prove.md` tells you to run `verify.py ci` with
`--evidence`, that is this step; after any fix, run this whole command again rather than one
component on its own.

Exit 0 means every step passed. Exit 1 means a step failed and exit 2 that a command could not run;
the lines under each `fail` or `error` say which, and for an agent pipeline which case ids failed
with which codes. Note the failures for the person; they go in the summary either way.

When you fix what failed and run it again, stop after three fix rounds: if a check or a behaviour
still fails, hand the decision to the person with what you tried in each round and what it showed.
Never skip, sleep on, or retry a failing test to make it pass, and never mark it skipped or
expected to fail: find the cause, or delete the test and say why in the pull request.

## 4. Check the map still describes the change

For each planned entry, read the entry in its map file and the change to the files it matched,
where `<base>` is the plan's `base`:

```bash
git diff "$(git merge-base <base> HEAD)" -- <matched files>
```

This diff includes uncommitted changes but not untracked files; read those directly. Decide
whether the change alters what the entry says happens: a new step, a different end state, a
removed path, a renamed control. When it does, update the entry and its "Driving it" steps to the new behaviour in the same
change, tell the person which entries you updated, and exercise the new behaviour in step 5. A map
that still describes the old behaviour sends the next agent to check the wrong thing. When the
change adds behaviour no entry describes, add an entry for it, following the map step of the
adapter's `scaffold.md` (beside its `prove.md`), and run step 1 again so the plan includes it.

After any edit to a map file during prove, here or in step 6, commit the edit and run step 1 again
before you write `exercised.json`. The plan was made before the edit: its entries and its list of
Slop Doctor files changed are out of date until you do.

The summary ignores an `exercised.json` or `answers.json` older than `plan.json`, because it was
written for an earlier plan, and says `Ignored <file>: written before the current plan.` So
after re-planning, write `exercised.json` and `answers.json` again.

## 5. Exercise each planned entry

For each component, read its adapter's `prove.md` in full and follow it. The plan's `instructions`
gives its path relative to the plugin root, so the file is at:

```text
<skill base directory>/../../<instructions>
```

For example `<skill base directory>/../../adapters/components/ui/prove.md`. It says how to drive
each planned map entry for that kind and what evidence to collect. Save every artifact
(screenshots, logs) inside `<evidence dir>`, never elsewhere in the repo. Where it calls for a
live agent pipeline run, add `--evidence <evidence dir>`; a live run writes `verify-live.json`
there and leaves `verify.json` alone:

```bash
python3 .slop-dr/bin/verify.py live --component <component> --set committed --evidence <evidence dir>
```

Run `--set local`, over the real cases, only when the person asks, on their machine, and report its
result as counts and case ids.

## 6. Record what was exercised

Write `<evidence dir>/exercised.json`: a JSON list with one record per planned entry, that is, per
entry under each component's `maps` in the plan. The adapter's `prove.md` gives the exact fields.
Each record has `component`, `map` (the map file's basename), `entry`, `status`, `observed`,
`artifacts` (file names inside the evidence directory), and `reason`.

- `status` is `exercised` when you drove it and saw the end state, `unreachable` when you could not
  get to it (it needs an account, data, or a service this machine lacks), or `skipped` when you
  chose not to drive it. `unreachable` and `skipped` need a `reason` and a `reason_code`.
- A map's frontmatter can list entries under `unreachable`, each with a reason code. Record such
  an entry as `unreachable` with that code without attempting it, unless this machine does have
  what it needs; then exercise it as usual. When an entry turns out to be unreachable and its map
  does not list it, add it to the map's `unreachable` list in the same change, then commit and
  run step 1 again as step 4 says.
- `reason_code` is one of these, and nothing else (any other value makes the summary exit 2):
  - `needs_backend`: the entry depends on a server, API, or service that is not running here.
  - `needs_account`: it needs a login, role, or paid plan this machine has no credentials for.
  - `needs_data`: it needs records or state that do not exist here and cannot be created safely.
  - `needs_hardware`: it needs a device, such as a microphone, camera, printer, or paired device,
    this machine lacks.
  - `native_only`: it exists only in a native build, such as a secure store or device discovery
    that does nothing in the web build being driven.
  - `driver_limit`: the driver cannot do what the entry needs, such as stubbing a network response
    or catching a state that lasts less than a command round trip.
  - `out_of_scope`: the change cannot affect this entry, so driving it adds nothing.
  - `other`: none of the above; say what in `reason`.
- The summary shows `reason_code` for every component, and the free-text `reason` only for a
  component that is not sensitive. For a sensitive component the code is all the reviewer sees, so
  pick the one that is true: "needs a backend" and "did not bother" must not look the same.
- For a sensitive component, `observed` and `reason` stay in this local file and are left out of
  the summary, but write them without record content all the same: describe the state, do not
  quote it.

Record every planned entry, including those you could not drive; one with no record shows up in
the summary as `no record`, which tells the reviewer nothing about why.

Then answer each of the plan's `questions` in `<evidence dir>/answers.json`, a JSON list with one
object per question:

```json
[{"id": "<question id>", "status": "answered", "answer": "<what you checked and what it showed>"}]
```

- Read the question and the change to its `files`, and check what it asks: run the code, read
  it, or exercise the behaviour. Then `status` is `answered`, and `answer` says what you checked
  and what you found.
- When the question does not apply to this change, `status` is `not_applicable`, and `answer`
  gives the reason. Never use it to skip a question that does apply.
- `answer` must not be empty. For a sensitive component, write it without record content:
  describe what you checked, do not quote data. The summary shows the answer only when every
  matched file belongs to a non-sensitive component, but the file stays on this machine either
  way.

A question with no answer keeps the result `not proven`.

Then report each component's `unmapped` files to the person as a gap in the map: the change
touched code no map entry describes, so nothing told you what to exercise there. Offer to add map
entries for them, in the component's `.claude/skills/verify-<component>/references/` files,
following the map step of the adapter's `scaffold.md` (beside its `prove.md`). If they agree, add
the entries, run step 1 again, and exercise and record the new entries. Name the plan's `unowned`
files too: they belong to no component, so if they are source code, a component's `paths` in
`.slop-dr/config.json` should probably include them.

## 7. Write the summary

```bash
slopdr prove summary --repo .
```

It worked when it exits 0 and prints the path of `summary.md` in the evidence directory. Exit 2
with a message such as `slopdr: exercised.json: record 2: status skipped needs a non-empty reason`
means a file has the wrong shape; fix it and run it again.

Show the person `summary.md` in full. Its first line under the heading is the result, computed
from the evidence files:

- `**Result: proven.**` when every doctor passed, `verify.py ci` passed with no failure, every
  planned entry was exercised, no changed file is outside every map, no map is malformed, and
  there was at least one planned entry.
- `**Result: partly proven.** Every planned entry that can be exercised was exercised; 2 declared
  unreachable were not (1 needs_backend, 1 needs_hardware).` (`1 declared unreachable was not` for
  one) when all of the above hold except that some planned entries were not exercised, each of
  them is declared under its map's `unreachable` and recorded as `unreachable` with the same
  reason code, and at least one planned entry was exercised.
- `**Result: partly proven.** <component>: no commands.verify registered, so its tests did not
  run` when all of the above hold except that a component's `verify` step was skipped because it
  has no `commands.verify`. This holds for an agent pipeline whose replay passed too: offer
  `/slop-dr:verify-init` to register the component's test command.
- `**Result: not proven.**` followed by the reasons, such as `readiness not checked for <component>` or
  `2 planned entries not exercised (1 needs_backend, 1 out_of_scope)`, which counts the entries
  not exercised by reason code, with `no record` for an entry that has no record. An entry not
  exercised that its map does not declare, or recorded with a different code or status, keeps
  the result here.
- `**Result: nothing to verify.**` when the change touches no component, or only components of a
  kind with no adapter.

Any of these becomes `**Result: not proven.**` when a planned triggered question has no answer in
`answers.json`, with the reason `<k> triggered question(s) unanswered`; answer them and run the
summary again. An `answers.json` of the wrong shape makes it exit 2 with
`slopdr: answers.json: wrong shape`.

Live results do not change it. Below the result, `Exercised tree: <12 hex>` names the git tree
of the working tree the plan was made on (tracked files, untracked files that are not ignored,
and uncommitted edits; the evidence folder left out). When the code has changed since the plan,
the next line is `Warning: the code changed after the plan was made; this evidence is stale.`:
run step 1 again and redo the evidence for the code as it is now. Then it lists the changed components; under `### Readiness`, one
line per doctor result from `verify-doctor.json` with the doctor command that ran (or
`Not checked.` when step 2 did not write it); the deterministic results, where the `verify` line
shows the command that ran; the exercised entries; the entries not exercised with their status,
each one its map declares marked `(declared unreachable)`; under `### Triggered questions`,
when the plan has any, each question with its status (`answered`, `not_applicable`, or
`unanswered`) and the answer, or `(answer withheld: sensitive component)`; the files no map covers; under `### Slop Doctor files changed`, the plan's `tooling` files (or
`None.`); and where the evidence is. For a sensitive component it holds outcomes only, plus the
paths of changed files: those are repository structure and are already visible in the diff.

The command's last output line offers a commit trailer for the exercised tree, such as:

```text
trailer: Slop-Dr-Verified: proven tree=<full tree hash>
```

When the code changed after the plan, the line is `trailer: none (the evidence is stale; run
`slopdr prove plan` again)`: offer no trailer, and redo the evidence from step 1.

The result is `proven`, `partly-proven`, `not-proven`, or `nothing-to-verify`, as in the summary.
Offer the person the `Slop-Dr-Verified: ...` part as a trailer line for the commit message, and
add it only when they say yes: do not add it unasked. It holds for a commit whose tree is the one
exercised, that is, a commit of exactly the working tree the plan was made on.

The trailer is the only evidence CI can see. The repo's risk tier (`.slop-dr/bin/tier.py`)
counts a `proven` trailer on the pull request's head commit whose tree is that commit's own, and
it then drops the `no fresh proven trailer` blocker from its `would be 0` line; it never lowers
the tier or replaces an approval. So still offer the trailer when the result is `proven`, and
still never add it unasked.

The commit that carries the trailer must be the pull request's head. Commit everything else for
the pull request first (its description file, notes), then run `slopdr prove status --repo .`;
when it prints `fresh`, add the trailer to the last commit. Any commit after it makes the evidence
stale for the tier. A file written after the plan changes the tree too, so when `prove status`
prints `stale`, run step 1 again rather than adding the trailer.

## 8. Offer to post it

Before you open a pull request, or post the summary to one, check that the evidence is for the
code as it is now:

```bash
slopdr prove status --repo .
```

It prints `fresh <tree>` and exits 0 when the working tree is the one the plan was made on. It
prints `stale <plan tree> -> <current tree>` and exits 1 when the code changed after the plan, and
`none` with exit 1 when there is no plan or the plan records no tree. On `stale` or `none`, redo
the evidence from step 1 before you go on; never post evidence that is `stale`.

Ask the person whether to add the summary to the pull request, every time, and wait for the answer.
On a yes, check whether a pull request exists for this branch:

```bash
gh pr view --json url --jq .url
```

When it prints a URL, read `summary.md` once more for anything that is not a name, id, or count
before posting it, then post it:

```bash
gh pr comment --body-file <evidence dir>/summary.md
```

When there is no pull request (the command exits non-zero), leave the file and tell the person its
path. When they paste it into the pull request by hand, it replaces the template's
`## Verification evidence` section, heading included, because the summary starts with that same
heading.
For a sensitive component, tell them the summary holds outcomes only, and the screenshots and other
artifacts stay in `<evidence dir>` on this machine; do not attach or upload them anywhere.

## 9. Say what the evidence shows

Finish with a plain statement of the result:

- whether every doctor passed and `verify.py ci` exited 0, and if not, which steps failed or could
  not run;
- how many planned entries were exercised, and which were unreachable or skipped, and why;
- the files no map covers;
- each triggered question and its status, and any left unanswered;
- for an agent pipeline, whether a live run was needed and its result.

Quote the summary's result line exactly. Never describe a `not proven` result as proven, verified,
or working, in whole or in part: say it is not proven, give its reasons, and what would close each
gap. For `partly proven`, name the declared unreachable entries and their codes: those behaviours
were not checked, and the reviewer should know which. Clean up as the adapter's `prove.md` says (close
the browser, stop the app you started), including when a step failed.

Leave the evidence folders of other branches under `.slop-dr/evidence/` alone: they belong to
other work, and the plan already ignores them.
