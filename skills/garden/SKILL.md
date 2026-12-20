---
name: garden
description: Reports what has decayed in a repo's Slop Doctor guardrails (levels that moved since the committed levels.json, baselines to burn down, maps that drifted from their code, ledger entries that point at nothing, rule lines still in instruction files, stale vendored scripts, observed results) and proposes at most three fixes. Use when someone asks what needs upkeep, wants a periodic guardrail check-up, or asks whether the guardrails are still current.
---

# Slop Doctor garden

Guardrails decay. Baselines stop shrinking, maps stop matching the code they describe, ledger
entries outlive the rule they recorded, and new rules land as prose in `CLAUDE.md` instead of as
checks. `slopdr garden` reports all of this in one pass. It changes nothing it reports on; it
only runs the audit, which rewrites the audit's own files under `.slop-dr/`.

Your job is to run it, explain each section to the person in plain words, propose at most three
concrete actions ranked by value, and carry out the ones they agree to, each through the existing
skill for it, in a pull request.

## Running the tool

The skill's base directory is the folder this `SKILL.md` is in; the agent that loaded the skill
told you that folder or this file's path (Claude Code and Codex both do). The Slop Doctor CLI
lives two levels above it, at `<skill base directory>/../../bin/slopdr`, and needs only
Python 3.11 or newer. Run every command from the root of the target repository. For example, if
the base directory is `/home/me/.claude/plugins/slop-dr/skills/garden`:

```bash
python3 /home/me/.claude/plugins/slop-dr/skills/garden/../../bin/slopdr garden --repo .
```

Below, `slopdr` is shorthand for `python3 <skill base directory>/../../bin/slopdr`.

Other Slop Doctor skills are written below the way Claude Code invokes them, as
`/slop-dr:<name>`. Codex lists the same skill as `slop-dr:<name>`: type `$` and its name, or pick
it from `/skills`. The ratchet,
once vendored into the repo, is run directly as `python3 .slop-dr/bin/check.py`.

## 1. Run garden

```bash
slopdr garden --repo .
```

It always exits 0 when it ran. If it exits 2 and prints a `slopdr: .slop-dr/config.json: ...`
message, the config is missing or invalid: run `/slop-dr:audit` first, which drafts or repairs
it with the person, then run garden again.

The report has seven sections, in this order. A section with nothing in it says
`nothing to report`.

## 2. Explain each section

Go through the sections in order and say, in a sentence or two each, what it means for this
repo. Do not paste the whole report back; name the lines that matter.

- **Levels**: each component and layer whose level or pass counts differ between a fresh audit
  and the `.slop-dr/levels.json` committed at `HEAD`. A drop means a guardrail was lost since the
  file was last committed; a rise that is not committed yet means the file needs committing.
  `no committed levels.json at HEAD` means the repo has never committed one: commit the file the
  audit just wrote.
- **Baselines**: each baseline with its total, largest first, and the three files with the most
  known violations in each. These are the burn-down candidates.
- **Maps**: a map `paths` glob that matches no file (the code moved or was deleted), and a map
  whose files had commits after the map itself last changed (the map may no longer describe
  them; the number is how many such commits).
- **Ledger**: an entry whose `tool` has no check entry in `.slop-dr/config.json` (the ratchet
  does not run the check it recorded; the fix is to add the entry the line names, a `generic`
  wrapper for a tool such as import-linter), an entry whose `source_ref` line moved (garden names
  the new line; update `source_ref` to it) or is gone (the rule was reworded or deleted), an
  ast-grep entry whose rule file is gone, and a triggered question whose trigger path matches no
  file (it will never be asked).
- **Instruction files**: the total lines in `CLAUDE.md`, `AGENTS.md`, `REVIEW.md`, and
  `.claude/rules/` against the line budget (`garden.instruction_line_budget` in the config,
  default 200), then each line that reads as a rule (it says never, always, must, do not, don't,
  or avoid). Those lines are candidates to become checks.
- **Vendored scripts**: whether `.slop-dr/bin/` was written by this plugin version. `stale`
  means the repo's CI runs older copies of the scripts; `not vendored` means the repo has no
  ratchet yet.
- **Observed**: the results of observed checks (the review-process checks, and any check the
  audit reports but does not score) and how many lines match each observed pattern (test skips,
  retries, expected failures). Nothing here affects a level. If one looks wrong for this repo,
  that is worth a field report to Slop Doctor; it is not something to fix in the repo.

## 3. Propose at most three actions

Pick at most three actions from the report and rank them by value: what most reduces the chance
that an agent-written change is trusted when it should not be. Use this order as the default,
and say why when you depart from it:

1. **A level drop** in the Levels section: find what was lost with `/slop-dr:audit` and restore it.
2. **A drifted map** on a component that changes often: update it with `/slop-dr:verify-init`.
3. **A ledger entry that points at nothing**: fix it (put the check entry back, or re-encode the
   rule with `/slop-dr:encode`), or retire it by deleting its file under `.slop-dr/ledger/` when
   the rule was dropped on purpose.
4. **A rule line in an instruction file** that a tool could enforce: encode it with
   `/slop-dr:encode`, which also keeps or removes the prose, as the person chooses.
5. **A stale vendored copy**: re-vendor with `slopdr vendor --repo .`. A new version can count
   suppression patterns the old one did not: vendor baselines the comments they find
   (`baselined new suppression pattern <name>: <n> existing`), and those baseline files go in the
   same pull request, because the base branch's copy judges it and the next one, touching
   unrelated files, would fail on them. Act on each `note:` line vendor prints: one naming
   suppression comments with no baseline gives the `check.py baseline --tool suppressions --rule
   <pattern>` command to run in the same pull request.
6. **A baseline to burn down**: fix the violations in one of the top files, then lower the
   baseline to the new count with `python3 .slop-dr/bin/check.py tighten`.

For each action, say what you would change, which files, and why it is worth it now. Then ask
the person which, if any, to do.

## 4. Make the agreed changes

Make only the changes the person agreed to, one action at a time, each through the skill or
command named above, on a branch, as a pull request for them to review. Do not edit maps, ledger
entries, baselines, or instruction files by hand outside those skills, and do not baseline
anything to make a section empty.

When a change is done, run garden again and show the person that its line is gone:

```bash
slopdr garden --repo .
```

Then run the ratchet, which must print `slop-dr: no new violations (<n> known)`:

```bash
python3 .slop-dr/bin/check.py check
```

When the change wrote files (a re-vendor, a fix), also run the repo's own lint, format, and test
commands as its CI runs them: read each workflow under `.github/workflows/` other than Slop
Doctor's and follow its `run:` lines through `make` targets and package scripts. The vendored
Python files carry `# ruff: noqa`, `# flake8: noqa`, `# pylint: skip-file`, and `# fmt: off`,
which those tools honour; a tool that still reads `.slop-dr/` (an ESLint flat config, Prettier)
needs it excluded in its own config: `{ ignores: [".slop-dr/"] }` as its own entry in
`eslint.config.*`, the line `.slop-dr/` in `.prettierignore`. Do not finish until they are green or
the person has been told exactly which command is red, on which file, and why.

If the audit changed `.slop-dr/levels.json`, commit it in the same pull request.
