---
paths:
  - "{{component root}}/{{path to the agents, prompts, or pack entries for this group}}/**"
# Criteria the standard setup cannot exercise, as "  - <criterion id>: <reason code>" lines under "unreachable:"; [] for none.
unreachable: []
---
# {{Criterion group name}}

## What it checks
- {{criterion id}}: {{what the criterion decides about a record, in one sentence, with no record content}}

## How to trigger it
{{The input conditions that make each criterion above come out met, and the ones that make it come
out not met: which fields must be present, absent, degraded, or in conflict. Name the committed
case ids that exercise each condition, for example "case-014 (not met: the last inspection date is
missing)". Name the committed set only; a local case id can itself identify a record.}}

## Driving it
{{The commands that exercise this group, from the repository root:}}

```bash
python3 .slop-dr/bin/verify.py ci --component {{component}}
python3 .slop-dr/bin/verify.py live --component {{component}} --set committed --runs 1
```

{{Which agents and prompt files decide these criteria, in the order the pipeline calls them, and
which fields each agent hands to the next. When a single agent can be run on its own, give its
agent-level case ids here.}}

## What usually goes wrong
{{The failure modes seen for this group: a criterion skipped when an earlier agent drops a field,
evidence cited from a field the record does not have, an outcome that flips between runs, a pack
change that leaves these cases stale. Say how each one shows up in the verify output (the failure
code, such as mismatch:C3 or evidence_exists:C3) so the next person recognises it.}}
