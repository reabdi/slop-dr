---
name: Field report
about: You ran Slop Doctor on a real repo. Tell us where it was right and where it was wrong.
title: "Field report: "
labels: field-report
---

<!--
Do not paste source code, tool output, case data, screenshots, or evidence files from a
private repo. The Guardrails table, check ids, counts, and your own words are enough.
-->

## The repo

- Stacks and rough size (for example: Python service, 40k lines; TypeScript web app, 15k lines):
- Component kinds (ui, agent-pipeline, other):
- Linters, type checkers, and CI already in place:
- Slop Doctor version (`.slop-dr/bin/VERSION` or `slopdr version`):
- Python version (the one running Slop Doctor, and the one the repo requires):

## What you ran

- Setup: who ran it (a person, or an agent and which model), and which skills' commands were
  run exactly as written (followed literally) and which were adapted:
- [ ] `/slop-dr:audit`
- [ ] `/slop-dr:encode` (how many corrections: )
- [ ] `/slop-dr:verify-init` (which kinds: )
- [ ] `/slop-dr:prove`

## Config decisions

What you changed in the drafted `.slop-dr/config.json` during the audit's review step, and why:
component names, kinds, stacks, paths, `tools`, `sensitive`.

## Before and after

Paste the Guardrails table and the metrics from the first audit and from the last one. "Before"
means the first audit after the config was reviewed, not the drafted one; say if the drafted run
differed.

**Before**

```text
```

**After**

```text
```

## False passes

Checks that passed, or levels that were reached, where you know the guardrail is not really
there. Give the check id and why it is wrong.

## False fails

Checks that failed for something the repo does have. Give the check id and what it missed.

## Where the agent got stuck or guessed

Which command, which step, and what happened.

## Rules encoded

One line each: the correction, the rung it reached, whether it was proved on a
deliberate violation (yes or no), and whether it has caught anything since (or "too new").

## Rules you could not encode, and why

One line each: the correction, and what stopped it (the tool cannot express it, it needs
judgement, the fix would change behaviour).

## Numbers that look wrong

Metrics or counts that do not match what you know of the repo (suppressions, prose instruction
lines, revert rate, unsupported code), with what you expected.

## Defects

One entry per defect in Slop Doctor itself:

- Where (command, skill step, or check id):
- What it said or did:
- What happened:
- Why it matters:
- Suggested fix:

## Time

Roughly how long each command took, including your own time answering questions.

## Verdict

Would you keep it in this repo? What would have to change for the answer to be different?
