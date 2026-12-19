---
name: verify-init
description: Sets up verification for one component of a repository (a UI, an agent pipeline, an API, a CLI, or a data model) by wrapping the test or eval harness it already has in a project-local verification skill, a doctor command, and a map of behaviours, then registers the commands, wires them into CI, and re-audits. Use when someone wants agents to prove their changes work by running the software, or when an audit gap points at /slop-dr:verify-init.
---

# Slop Doctor verify-init

Tests show that code does what its tests say. Verification shows the software works when someone
actually uses it: an agent drives the interface or runs the pipeline and keeps evidence a reviewer
can check. Your job is to give one component a verification setup that any agent can reuse: a
project-local skill at `.claude/skills/verify-<component>/`, a `doctor` command that says whether
the thing under test is ready to run, map files that say what to exercise for a change, and
commands registered in `.slop-dr/config.json` so CI and `/slop-dr:prove` can run them.

Set up one component per run. Each component has its own harness, maps, and commands, and the
person needs to review the setup as one change. If the repo has several components, ask which one
to do now and leave the others for later runs.

## Three things that hold throughout

**The existing tests and evals stay as they are.** Their cases, expectations, and harness are the
team's work and encode decisions you cannot see. You add files next to them (a wrapper, a driver,
a recording layer, new invented cases) and register commands that call them; you leave the
existing test and eval files unchanged. When something in the existing suite looks wrong, tell the
person instead of fixing it.

**Record content stays where it is.** A component marked `sensitive` may work on confidential
records. For such a component, talk about its data only by case id, criterion id, field path, map
file name, entry name, and counts: in your replies, in commit messages, in files you write, and in
the summary you give at the end. Do not open a real case file to read it, and do not paste the
output of the repo's own harness into the conversation; send it to `/dev/null` or to a file under
`.slop-dr/evidence/` and read the exit code and counts. The component scaffold in step 4 says how
to do this for its kind. Anything that reaches git or a pull request cannot be pulled back, so
when in doubt, leave it out and describe it in words.

**Three fix rounds, then a person decides.** Wherever this skill or the scaffold has you fix
something and run it again (the runner checks in step 6, the harness proof in the scaffold), stop
after three fix rounds that do not make it pass: stop and hand the decision to the person, with
what you tried in each round and what it showed. Never skip, sleep on, or retry a failing or
flaky test to get a pass; find the cause, or delete the test and record why, with the person's
agreement, since the existing tests are theirs.

## Running the tool

The skill's base directory is the folder this `SKILL.md` is in; the agent that loaded the skill
told you that folder or this file's path (Claude Code and Codex both do). The Slop Doctor CLI
lives two levels above it, at `<skill base directory>/../../bin/slopdr`, and needs only
Python 3.11 or newer. Run every command from the root of the target repository. For example, if
the base directory is `/home/me/.claude/plugins/slop-dr/skills/verify-init`:

```bash
python3 /home/me/.claude/plugins/slop-dr/skills/verify-init/../../bin/slopdr vendor --repo .
```

Below, `slopdr` is shorthand for `python3 <skill base directory>/../../bin/slopdr`.

Other Slop Doctor skills are written below the way Claude Code invokes them, as
`/slop-dr:<name>`. Codex lists the same skill as `slop-dr:<name>`: type `$` and its name, or pick
it from `/skills`. The
verification runner, once vendored into the repo, is run directly as
`python3 .slop-dr/bin/verify.py`. The component adapters are in
`<skill base directory>/../../adapters/components/<kind>/`.

## Before you start

The repo needs `.slop-dr/config.json`, which lists its components. If it does not exist, run
`slopdr audit --repo .`, show the person the drafted components, and let them correct names and
paths before you go on.

Run the audit now in any case, so you can say at the end what changed:

```bash
slopdr audit --repo .
```

It worked when it exits 0 and prints `.slop-dr/audit.md`. Note the component's current layer 3
level with the command in step 9.

The audit also writes `.slop-dr/.gitignore`, which keeps `.slop-dr/evidence/` and the audit's own
`audit.json` and `audit.md` out of git. Evidence
can hold screenshots and run output about real records, so confirm the folder is ignored before
anything is written to it:

```bash
git check-ignore -q .slop-dr/evidence/probe && echo ignored
```

It must print `ignored`. If it does not, `.slop-dr/.gitignore` is missing its `evidence/` line;
run the audit again, which adds the missing line, and check again.

## 1. Choose the component and settle its kind

Show the person the components in `.slop-dr/config.json` (each one's `name`, `kind`, and `paths`)
and agree which one to set up. Then read that component's entry.

The `kind` picks the component adapter, which says how to verify it. If it is `"unclassified"`,
settle it with the person:

- `ui`: an interface a person uses in a browser.
- `agent-pipeline`: one or more model-driven agents that reason over an input record against a
  pack of criteria and give an outcome per criterion.
- `api`, `cli`, or `data-model`: an HTTP or RPC service, a command-line program, or a schema and
  its data.
- `native-app` or `library`: an app built for a phone or a desktop operating system, not run in
  a browser, or code that others import, with no interface of its own.

Write the kind into the component's entry. `.slop-dr/config.json` must stay strict JSON, because
the CI runner reads it with a plain JSON parser; check it after every edit:

```bash
python3 -m json.tool .slop-dr/config.json > /dev/null && echo ok
```

Kinds with a component adapter today are `ui`, `agent-pipeline`, `api`, `cli`, and `data-model`.
For `native-app` or `library`, tell the person that the adapter for that kind arrives in a later
release, keep the kind they chose in the config, and stop here.

## 2. Confirm the sensitive flag

A component with no `sensitive` key is sensitive, because the default is true. Before you touch
any of the component's data, confirm the setting with the person, and explain what it controls
now:

- **What `verify.py` prints.** For a sensitive component, when a command fails, the runner prints
  only `output withheld (sensitive component); re-run locally: <command>` instead of the
  command's output, and for agent pipelines it reports only case ids, criterion ids, failure
  codes, and counts.
- **What the `prove` summary holds.** For a sensitive component, `summary.md` lists only outcomes:
  pass and fail counts, case ids, map file names, and entry names. What the agent observed, its
  reasons for skipping an entry, and the names of screenshots stay out, and the screenshots,
  recordings, and traces themselves stay in the local evidence folder.
- **Where real cases live.** For a sensitive agent pipeline, the committed case set holds only
  synthetic or reviewed redacted cases; real cases live outside git, in a folder only the people
  who may see them can read, and CI never runs them. The audit check `l3.ap_data_separated` holds
  the repo to that.

A component with nothing to protect (public demo data, no customer records) can be set to
`"sensitive": false`; then failing output is printed, and the summary includes what was observed
and the artifact names. Keep the strict setting when the person is unsure: a wrong strict setting
costs one config change, while a wrong loose one can leak data that cannot be pulled back.

When the person confirms the setting, write it into the component's entry explicitly, as
`"sensitive": true` or `"sensitive": false`, so whoever reads the config sees it without having
to know the default.

## 3. Vendor the verification runner

```bash
slopdr vendor --repo . --pr-template
```

It prints each file it wrote. Check that `.slop-dr/bin/verify.py` is among them. It may also
write `.github/workflows/slop-dr.yml` (when the repo had none; step 7 finishes it). The
`--pr-template` option adds a `## Verification evidence` section to the pull request template, at
`.github/pull_request_template.md` when the repo has no template, so reviewers see where the
`/slop-dr:prove` summary goes; without the option `vendor` leaves the template alone. Tell the
person about each file it wrote.
If it exits 2 with a `slopdr: .slop-dr/config.json: ...` message, the config is invalid: fix it
with the person and run it again.

Act on every line it prints that starts with `note:`.
`note: Add this step to .github/workflows/slop-dr.yml: python3 .slop-dr/bin/verify.py ci` means
the workflow exists but does not run the runner yet; step 7 adds that step.
`note: fill in, then delete, this line of .github/workflows/slop-dr.yml: ...` marks an install
step vendor could not read from the repo; step 7 fills it in. A note naming suppression comments
with no baseline means the ratchet fails on them: run the `check.py baseline` command it prints.

## 4. Follow the component adapter's scaffold

The scaffold for the component's kind is the working sequence for this kind of component:

```text
<skill base directory>/../../adapters/components/<kind>/scaffold.md
```

`<kind>` is `ui`, `agent-pipeline`, `api`, `cli`, or `data-model`. Read the whole file before you act on any of it, because its
later steps depend on what you find in the first.

Before you write the skill, check the repo does not ignore its path; for a component named `web`:

```bash
git check-ignore -q .claude/skills/verify-web/SKILL.md && echo ignored
```

It must print nothing. If it prints `ignored`, stop before writing anything into
`.claude/skills/verify-<component>/`, because a skill only one machine has verifies nothing for
anyone else: it cannot be committed, so teammates and CI never get it and the audit fails it as
git-ignored. Tell the person the verification skill cannot be committed until `.gitignore` stops
ignoring that path. Find the pattern that ignores it:

```bash
git check-ignore -v .claude/skills/verify-web/SKILL.md
```

It prints the ignore file, line, and pattern. Offer the exact lines for how the ignore is written,
keeping the rest of `.claude/` ignored:

- `.claude/` or `.claude` (the whole folder): git never looks inside an ignored folder, so replace
  that line with these two:

  ```gitignore
  .claude/*
  !.claude/skills/
  ```

- `.claude/*`: add `!.claude/skills/` after it.
- `.claude/**`: add these three lines after it, because `**` also ignores every folder below:

  ```gitignore
  !.claude/skills/
  !.claude/skills/verify-*/
  !.claude/skills/verify-*/**
  ```

- Any other pattern (for example `.claude/skills/` or `*.md`), or a file outside the repo such as
  a global ignore file: show the person the pattern and let them decide how to exclude
  `.claude/skills/verify-*/`.

Go on only once the person has changed it, or asked you to, and the check above prints nothing.

The scaffold's templates are in the `templates/` directory beside it. Follow it from start to
finish, in its order: it covers finding out what exists, wrapping the existing harness, writing the skill and the map files, registering the commands,
checking them, and, for every kind but `ui`, measuring. Tell the person what you found in its first
step before you change anything.

When a scaffold step cannot be done today, the scaffold says what to register and which audit
checks stay as gaps; a partial setup is a valid stopping point.

Where the scaffold asks for commits, follow it: two commits are fine when it calls for them (the
setup first, then the measurements file, which records the commit it measured). The person still
reviews them as one change.

The two sections below are requirements that apply at particular points of the scaffold. They do
not add steps of their own.

## 5. When the scaffold has you write the skill and the map files

Also make sure of the following.

The skill file is `.claude/skills/verify-<component>/SKILL.md`, with every placeholder replaced.
The templates write the values to fill in with double braces, such as `{{component}}` and
`{{paths}}`; text in angle brackets, such as `<selector>`, stays as it is. Where the template
already puts a placeholder inside backquotes (`` `{{start command}}` ``), write the bare value
there, with no backquotes of its own. Check for leftovers in
the skill and the maps; for a component named `web`:

```bash
grep -n '{{' .claude/skills/verify-web/SKILL.md .claude/skills/verify-web/references/*.md
```

It must print nothing.

Each map file at `.claude/skills/verify-<component>/references/<area>.md` lists in its `paths`
frontmatter real globs for that area's source, quoted, in a block list. A glob that matches nothing
makes the map useless to `prove`, which picks map entries by matching changed files against these
globs. Check each glob matches at least one tracked file, for example:

```bash
git ls-files | python3 -c 'import fnmatch,sys; print(sum(fnmatch.fnmatch(l.rstrip("\n"), sys.argv[1]) for l in sys.stdin))' 'web/src/panel/**'
```

It prints the number of matching files; it must be more than 0. Keep the four headings of the
template in its order; the audit reports a map with a missing or misordered heading as malformed
(`l3.maps_wellformed`) and ignores it. For a sensitive component, the maps name cases by committed
case id and fields by path; they never quote record content.

Each map's frontmatter keeps the template's `unreachable` list: the entries the standard setup
cannot exercise, each as `<entry name>: <reason code>`, or `unreachable: []` when there are none.
It is the only place that says what cannot be exercised; do not list such entries anywhere else
in the skill. A name that is not one of the map's entries, or an unknown code, makes the map
malformed. The audit reports the share of mapped behaviours that can be exercised.

## 6. When the scaffold has you register the commands

Also make sure of the following.

The commands go in the component's `commands` object in `.slop-dr/config.json`: `verify` and
`doctor` for a UI component; `doctor`, `index`, `run`, and `replay` for an agent pipeline; `doctor`,
`verify`, and the `drift`, `migrate`, or `cli` commands its scaffold names for an API, a CLI, or a data
model. Keep the file strict JSON, and check it with the `json.tool` command from step 1. Every
scaffold sets a `doctor` command (the UI one to the driver's `doctor`, the agent pipeline one to its
committed-set index command), because `prove` runs it before it trusts any evidence and the audit checks for it
(`l3.doctor_command`).

For a UI component, record what `commands.verify` is. When it is a real end-to-end suite that
drives the app, set `"e2e": true` in the component's `verify` settings (inside its existing
`verify` object when it has one), for example `"verify": {"e2e": true}`. When it is a stand-in
(unit tests, a type check, a lint), leave `e2e` out and tell the person that layer 3 will stay at
level 2 until an end-to-end suite exists. Never set it for a stand-in: it is what lets the audit
tell an interface CI drives from one that is only scaffolded.

Once they are registered, run both runner checks. For a UI component, first start the app and the
browser as the generated skill's "How to launch" section says, because the UI doctor checks that
the browser is reachable and, with a `freshness` setting, that the app is current; close the
browser (`control close`) and stop the app afterwards. A `freshness: STALE (...)` line from the UI
doctor is a readiness failure: rebuild or restart the app and run the doctor again, and fix the
setting only when it is wrong (for example a rebuild does not write its `file`), never to get past
the check.

```bash
python3 .slop-dr/bin/verify.py doctor --component <component>
python3 .slop-dr/bin/verify.py ci --component <component>
```

Each prints one line per step, `<status> <component> <step>`, where the status is `pass`, `fail`,
`error`, or `skipped`. Both must exit 0 before you go on:

- Exit 1 means a step failed; exit 2 means a command could not run or its output could not be read.
  For a sensitive component the runner does not print the command's output, so re-run the command
  it names yourself with the output sent to a file under `.slop-dr/evidence/`, and read only what
  you need to fix it. Create the folder first:

  ```bash
  mkdir -p .slop-dr/evidence
  ```

  Fix the command or the setup and run both again, for at most three fix rounds.
- `slop-dr: nothing to verify` with exit 0 means no command for that step is registered; nothing
  was checked, so that is not a pass. Register the command.
- For an agent pipeline with no `verify` command, `ci` also prints `skipped <component> verify`.
  That line is expected: its checks are the index and replay steps.
- For an agent pipeline, `ci` also checks that the committed index is current and replays the
  committed cases; the scaffold says how to read its `fail` lines. Change an existing case's
  expected outcome only when the person confirms the new outcome is the intended one.

## 7. Make sure CI runs the runner

Do this once the scaffold is done.

```bash
grep -rn "verify.py ci" .github/workflows/
```

- If `.github/workflows/slop-dr.yml` was just created in step 3, it already runs the ratchet
  (`check.py check`) and the runner (`verify.py ci`), and it still has a placeholder line
  `# slop-dr: add this repo's dependency install steps here, ...`. Replace that line with the
  steps the registered commands need. When the repo has CI already, copy them from it: for example
  `actions/setup-node` and `npm ci`, the browser install the end-to-end suite uses
  (`npx playwright install --with-deps chromium`), or `pip install -e ".[dev]"`. When it has none,
  add only what the registered commands need to run, and nothing else. Keep the template's Python
  version unless a registered command needs another.
- If `.github/workflows/slop-dr.yml` existed but does not run it (step 3 printed the note), add
  this step to that workflow, after its dependency install steps:

  ```yaml
  - run: python3 .slop-dr/bin/verify.py ci
  ```

- If a workflow already runs `verify.py ci` but lacks what the newly registered commands need (for
  example Node and `npm ci` for a web client whose `verify` command is `npm run lint`), add those
  install steps before the runner step. Without them the runner fails in CI on the first change.

For versions (the Node version, and any tool installed outside a lock file), use the ones the
repo's CI already uses for the same check, because the team's CI is the reference the check is
already known to pass on. Only when the repo's CI has none, pin to the version that passed
locally.

- CI runs only `verify.py ci`: the existing suite through the `verify` command, and for an agent
  pipeline the index check and replay, with no model calls. `doctor` never runs in CI, because it
  checks a running app or browser on this machine. CI never needs model credentials or the local
  case set, so do not add either to CI.

Copy what the repo's CI does before its tests, not only the installs: a build (`npm run build`,
`tsc -b`), a code generator, an environment variable. `verify.py ci` in your working tree passes
on files a fresh checkout does not have (a `dist/` folder, generated code, a virtual environment),
so check it the way CI will run it, from a clean checkout of the committed setup:

```bash
clean="$(mktemp -d)/clean"
git worktree add --detach "$clean" HEAD
cd "$clean"
# run the steps of slop-dr.yml's "your steps" block here, in order, as written
python3 .slop-dr/bin/verify.py ci
echo "exit $?"
cd -
git worktree remove --force "$clean"
```

Commit the setup first: the worktree holds only committed files. Install into the worktree, never
from the main tree: for Python, create a virtual environment inside it first
(`python3 -m venv "$clean/.venv" && . "$clean/.venv/bin/activate"`) so the workflow's
`pip install` steps do not reuse the main tree's environment; for Node, run the workflow's
`npm ci` (or pnpm or yarn) there. A step that needs something the runner does not have here (a
service, a browser) can be left out of this check; say which. It must exit 0. When it fails and
your working tree passes, the workflow lacks a step: add it to the "your steps" block, commit,
and run the check again, for at most three fix rounds.

Tell the person the workflow changed and needs their review before merging.

## 8. Leave the repo's own checks green

`verify.py doctor` and `verify.py ci` passing is not enough. This run put files in the repo (the
wrapper or driver under `.claude/skills/verify-<component>/`, `.slop-dr/bin/`), and the team's
own CI runs its linters, formatters, and tests over them, as does the ratchet.

1. List the commands CI runs. Read each workflow under `.github/workflows/` other than
   `slop-dr.yml` and `slop-dr-tier.yml`, and follow each `run:` to what it calls (a `make`
   target, a `package.json` script, `tox`, `nox`, `pre-commit run`) until you have every lint,
   format check, type check, and test command, each with its working directory.
2. Run each one from its working directory, exactly as CI does, and then the ratchet,
   `python3 .slop-dr/bin/check.py check`. When the repo has a `.pre-commit-config.yaml` and
   `pre-commit` is installed, also run `pre-commit run --all-files`; if a hook rewrites a file you
   added, look at the change, because the committed file would differ from the one you tested.
3. For each command that fails on a file this run added:
   - Slop Doctor's Python files (`.slop-dr/bin/*.py`, and the `scratch_db.py`, `call.py`, and
     `scratch_settings.py` copied from the templates) start with `# ruff: noqa`,
     `# flake8: noqa`, `# pylint: skip-file`, and `# fmt: off`, which Ruff, flake8, pylint, the
     Ruff formatter, and Black honour (a Ruff config that selects `PGH004`, through `PGH` or `ALL`,
     flags the `# ruff: noqa` line itself: see the table); never delete those
     lines, and copy the templates as they are. A tool that still reads these files, such as
     ESLint reading the UI driver `control.mjs`, needs them excluded in the config file that
     already configures it:

     | Tool | Add |
     |---|---|
     | ESLint flat config (`eslint.config.*`) | a global ignores entry as its own array item, `{ ignores: [".slop-dr/", ".claude/skills/verify-*/"] }`, or both patterns in the one it has; a legacy `.eslintrc*` already skips folders whose names start with `.` |
     | Prettier (`prettier --check .`) | the lines `.slop-dr/` and `.claude/skills/verify-*/` in `.prettierignore` (create it if missing) |
     | Ruff, when its config selects `PGH004` (through `PGH` or `ALL`; `vendor` prints a note) | `extend-exclude = [".slop-dr", ".claude/skills/verify-*"]` under `[tool.ruff]` (in `ruff.toml`, at the top level) |
     | anything else | the tool's own ignore file or exclude setting |

     Then run the command again.
   - A helper you wrote yourself (a script a registered command calls): fix it so it passes the
     repo's own checks, as any other code in the repo must.
   - Something that also fails on the commit you started from is not this run's doing: tell the
     person, and do not fix it here.
4. Do not finish until every command is green, or the person has been told exactly which command
   is red, on which file, and why.

## 9. Re-audit and report

```bash
slopdr audit --repo .
```

Then read the component's layer 3 level and its remaining layer 3 gaps, in ranked order, from
`.slop-dr/audit.json`:

```bash
python3 -c 'import json,sys; a=json.load(open(".slop-dr/audit.json")); n=sys.argv[1]; print("layer 3 level:", next(c["levels"]["3"] for c in a["components"] if c["name"] == n)); [print(g["id"], "-", g["remedy"], g["detail"]) for g in a["gaps"] if g["component"] == n and g["layer"] == 3]' <component>
```

Layer 3 is 0 until every rung 1 check passes, then 1, 2, or 3 as the higher rungs pass. Tell the
person the level before and after this run, and list the remaining layer 3 gaps in the order
printed, with what each means for this repo. The generic checks are `l3.kind_set`,
`l3.verify_skill_present`, `l3.doctor_command`, `l3.maps_wellformed`, `l3.verify_in_ci`, and
`l3.maps_cover_paths`; a UI component adds `l3.ui_driver_present`, `l3.ui_proof_bar`, and
`l3.ui_verify_command`; an agent pipeline, an API, a CLI, or a data model adds the `l3.ap_*`,
`l3.api_*`, `l3.cli_*`, or `l3.dm_*` checks its scaffold lists. Offer to close the top gap, as its
own change. For every kind but `ui`, the scaffold's harden step gives the order and how to close
each one.

When a remaining gap is `l3.maps_cover_paths` and its detail names areas that have nothing a user
can reach (code that is never loaded, build scripts) or that are tests, a map for them would
describe nothing. Agree with the person to exclude them instead, by adding their globs to
`verify.coverage_exclude` in the component's entry in `.slop-dr/config.json` (inside its existing
`verify` object when it has one), for example:

```json
"verify": {"coverage_exclude": ["web/server/**", "web/test/**"]}
```

Tell the person in one line what is excluded and why. Every later audit shows the number of
excluded files in the check's detail, so the exemption stays visible.

When `commands.verify` is a stand-in weaker than an end-to-end suite, such as a type check or a
lint, say so in one sentence in the report, for example "`commands.verify` runs the lint; nothing
in CI opens the interface, so layer 3 stays at level 2 until an end-to-end suite exists".

Finish by listing the changed files for the person to review as one change: the skill and its
`references/` maps, the driver or wrapper, `.slop-dr/config.json`, `.slop-dr/bin/`, the committed
index and measurements under `.slop-dr/verify/<component>/` when there are any, the workflow, the
lint excludes from step 8, and the pull request template. Stage files by name when committing, and check `git status --short`
shows nothing under `.slop-dr/evidence/` and no real case files. For a sensitive component, the
commit message and your summary name only ids, file names, and counts.
