# Concepts

This page explains the ideas the rest of the documentation relies on.

## The four layers

Slop Doctor ranks guardrails by how much trust they buy, following Lauren Tan's talk
["All Code Is Slop (Except Mine)"](https://youtu.be/O_zcc6Xl12g):

| Layer | What it is | Why it ranks here |
|---|---|---|
| 1. The codebase | Module boundaries, banned APIs, API shapes that make the wrong thing hard to write | Agents copy what they find. A bad pattern in the repo is reproduced; a pattern that cannot be written is not. |
| 2. Deterministic checks | Linters, type checkers, custom rules, all enforced in CI | A check gives the same answer every time and costs nothing to run again. |
| 3. Verification | The agent runs the software and keeps evidence | Checks cannot show that a feature works. Running it can. |
| 4. Prose | `CLAUDE.md`, `AGENTS.md`, rules files, skills | Prose is read and then forgotten or misapplied. Keep it for what needs judgement. |

The audit scores layers 1 to 3. Layer 4 is only counted (the number of instruction lines),
because the aim is for that number to fall as instructions become checks.

## Components

A repository is split into **components**: a web app, a service, an agent pipeline. Each
component has a name, a set of path globs, a **stack** (which language tooling applies), and a
**kind** (how it is verified). Components are declared in
[`.slop-dr/config.json`](configuration.md). The first audit drafts them and a person corrects
them.

Everything is scored and enforced per component, so a strict web app and a legacy service in
the same repo are judged separately.

## Levels

For each component and each layer, the audit runs a set of checks. Every check belongs to a
**rung** from 1 to 3:

| Rung | Roughly means |
|---|---|
| 1 | The guardrail exists |
| 2 | It is enforced in CI |
| 3 | It is strict, ratcheted, or measured |

A layer's **level** is the highest rung at which every applicable check at that rung and below
passes, and at least one such check exists. One failing rung 1 check holds a layer at 0
however many rung 3 checks pass.

Each check is `pass`, `fail`, or `unknown`, or not applicable (`na`). `unknown` means the audit
could not judge the check, for example because CI runs `nx affected`, which it does not follow.
An unknown check earns no credit and holds the level as a fail does, but it is not a gap: it is
never in the headline, Next steps, or Top gaps, and is listed under "Could not tell" with how
to tell the audit (see [audit checks](audit-checks.md#could-not-tell)). An in-CI check fails
only when the audit understood every CI command that could reach the component; any command it
cannot read leaves the check unknown. Reading the repository can settle an unknown check: the
result is recorded, with the file and line it rests on, as a
[declaration](configuration.md#declared), and shown as `pass (declared)` or `fail (declared)`.

Because of that, the level is a coarse signal: a repo can gain several real guardrails while
every level stays at 0. So the report leads with the count of passing checks and gives the
level second, for example `3 of 7 (level 0)`. Its "Next steps" section names the checks that
hold each layer back, and "Since the last audit" names what moved since the previous run.

Levels show where guardrails exist. They are not a quality score, and two limits follow from
that:

- A level says a check runs, not that the check is a good one.
- The audit is static. It reads config files, CI workflows, and git history, and never runs
  your tools. The same repo state always gives the same result.

Every audit writes the levels to `.slop-dr/levels.json`, a small committed file with no
timestamps that changes only when a level or count does. The risk tier reads it from the base
branch, and `slopdr garden` reports what moved since it was last committed.

The full list is in [audit checks](audit-checks.md).

## Gaps

Every failing check (not an unknown one) is a **gap** with a remedy. Gaps are ranked by:

1. Priority: layers 1 and 2 weigh more than layer 3, and lower rungs come before higher ones.
2. Prerequisite order: a linter must be configured before a rule can be added to it.
3. Component size: larger components first.

So the top of the list is the next thing to do, not just the worst thing.

## The correction loop and its five rungs

When a person corrects an agent, `/slop-dr:encode` turns the correction into the strongest
enforcement that can express it. It picks the first of these that fits:

1. **Make it impossible to write.** Change a type or an API shape so the bad form does not
   compile or type-check.
2. **A lint rule, banned-API entry, or boundary rule** that fails CI.
3. **A canonical helper plus a rule that points to it**, when the good form needs a helper that
   does not exist yet.
4. **A runtime check** at a boundary, with a test.
5. **Prose**, only when the rule needs judgement, and then with an example of the failure.
   When the correction can be tied to paths, and optionally to the lines a change adds, it
   becomes a **triggered question**: still rung 5, but `slopdr prove plan` asks it on every
   change that matches. Which changes raise it is deterministic; the answer is the agent's,
   recorded with the evidence, and a question left unanswered keeps the result from being
   `proven`. See [triggered questions](commands.md#triggered-questions).

These five rungs are a different scale from the three rungs of an audit level. They share the
word because both are ladders: one for how strong a single correction's enforcement is, one for
how complete a layer's guardrails are.

## The ratchet

Adding a rule to an existing codebase usually finds old violations. The ratchet lets you adopt
the rule today without fixing them all first:

- The rule's current violations are recorded as a **baseline**, one file per tool and rule in
  `.slop-dr/baseline/`, with a count per file path.
- CI fails when a rule's violations exceed its baseline total.
- CI also fails when a baseline file's total grew compared with the base branch, so the
  baseline cannot be quietly raised in the same pull request.
- When violations are fixed, `check.py tighten` lowers the baselines, and a baseline that
  reaches zero is deleted.

**Suppression comments** (`# noqa`, `eslint-disable`, `@ts-ignore` and the like) are counted
and ratcheted the same way. Without this, a rule could be bypassed one comment at a time.
The audit's count leaves out type-test files (`*.test-d.ts`, `types.test.ts`, `dts-test/`),
whose `@ts-expect-error` lines are assertions, test data (`tests/data/`, `__fixtures__/`), and
matches inside a string. The ratchet still counts them all.

A lint tool that crashes or cannot be found is a failure (exit code 2), never a pass with zero
violations.

## The ledger

Each encoded correction is recorded as a small JSON file in `.slop-dr/ledger/`: what the
correction was, where it came from (typed in, a PR comment, a revert, a prose line), which rung
it reached, and which rule enforces it. The audit reports the number of entries, the share
that reached rungs 1 to 3 (a triggered question is rung 5, so it is outside that share), and
how many recent reverts an entry answers. The ledger is the repo's record of what people have
taught it. `slopdr harvest` lists reverts and resolved review threads as candidate corrections;
a person still approves each one that becomes a check.

## Verification skills and maps

Layer 3 lives in the target repo as a **project-local skill** at
`.claude/skills/verify-<component>/`. Any agent can follow it, with or without the plugin. It
holds:

- a **driver**: the tool the agent uses to operate the software (a browser driver for a UI, a
  set of commands for an agent pipeline, `call.py` for an API, the program's own commands for a
  CLI, `scratch_db.py` for a data model's migrations);
- a **doctor** command: confirms the thing under test is built, fresh, and reachable;
- a **proof bar**: what counts as having shown a behaviour works;
- **map files**: one per area of the component, each listing the behaviours in that area and
  how to reach and drive each one.

A map file names the source paths it covers. That gives two things: the audit can report which
areas of a component no map covers, and `/slop-dr:prove` can turn a list of changed files into
a list of behaviours to exercise.

## Evidence

`/slop-dr:prove` writes an evidence folder for a change under `.slop-dr/evidence/`, which is
git-ignored. Its `summary.md` opens with a result computed by a script, not chosen by the
agent:

- **proven**: every changed component passed its doctor and its deterministic verification,
  at least one behaviour was planned and every planned behaviour was exercised, no changed file
  was left unmapped, and no map file is malformed;
- **partly proven**: as above, except that some planned behaviours were not exercised and
  every one of those is declared unreachable in its map, with the same reason code; or that a
  component's other deterministic steps (an agent pipeline's replay) passed while it has no
  `commands.verify`, so its own tests did not run;
- **not proven**, with the reasons, such as
  `2 planned entries not exercised (1 needs_backend, 1 out_of_scope)`;
- **nothing to verify**.

Changed components of a kind with no verification adapter (`library`, `native-app`,
`unclassified`) are listed under "Not verifiable here" and leave the result alone.

A triggered question the agent left unanswered makes the result **not proven**, whatever it
would have been.

Anything not exercised carries a reason code from a fixed list (`needs_backend`,
`needs_account`, `needs_data`, `needs_hardware`, `native_only`, `driver_limit`, `out_of_scope`,
`other`). Evidence gathered while readiness had not passed is marked as possibly stale. An
honest "not proven" is a correct outcome. The summary is for a person to read before deciding
how closely to review the diff.

## The risk tier

On a pull request, `tier.py` says how many people a change needs, 1 or 2, and why: a path the
team marked two-person, or a touched component whose recent commits were often reverted. The
change sets the tier, not its author, and the settings that decide it are read from the base
branch, so a change cannot lower its own. A reviewer reads the reason lines to see why a second
person was asked for, and the `approvals:` line to see whether the head commit has enough
approvals. It starts in observe mode: it only reports. In enforce mode its check fails until the
approvals reach the tier.

The tier never goes below 1 yet. The output also says whether a change `would be 0`, meaning
needing no person, and lists what blocks that: workflow and `.slop-dr/` paths, always-person
paths, sensitive components, the two-person and revert rules, a missing fresh `proven`
trailer on the head commit, and a touched component whose levels in the base branch's
`levels.json` are below `tier.min_level` (default 2) or unknown. Levels never raise the tier,
and because the base branch's file is read, a change cannot raise its own levels. See [`tier.py`](commands.md#tierpy) and
[configuration](configuration.md#tier).

## Gardening

Guardrails decay: baselines stop shrinking, maps stop matching the code they describe, ledger
entries outlive the rule they recorded, and new rules land as prose instead of as checks.
`/slop-dr:garden` is the periodic check-up. It runs `slopdr garden`, which reports all of this
and changes nothing, then proposes at most three fixes, each made through the existing skills
in a pull request. See [`slopdr garden`](commands.md#slopdr-garden).

## Sensitive components

Every component starts as `"sensitive": true`. For a sensitive component, nothing that could
contain real data leaves the machine that produced it: no tool output in CI logs, no free text
or screenshots in summaries or pull requests. Only counts, identifiers, file paths, and values
from fixed lists are printed. See [verification](verification.md#the-sensitive-flag).

## Adapters

Slop Doctor's core knows nothing about any language or any kind of software. That knowledge
lives in two kinds of adapter:

- a **stack adapter** knows a language's tools: how to detect them, what a strict setup looks
  like, how to read their output, and how to add a rule;
- a **component adapter** knows how one kind of software is verified: what the map files look
  like, what a good harness has, and how to drive it. There is one for each of `ui`,
  `agent-pipeline`, `api`, `cli`, and `data-model`; a `native-app` or `library` component is
  scored only on its tests in CI.

Adding support for a new language or a new kind of component means adding a folder, not
changing the core. See [writing adapters](adapters.md).
