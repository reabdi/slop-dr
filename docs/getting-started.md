# Getting started

This guide takes one repository from nothing to a working setup. Each step is useful by
itself, so you can stop after any of them.

Slop Doctor hardens what a repo already has. It does not replace your linter, your test suite,
or your evals, and it never asks you to fix old code before you can start.

## Before you begin

- Install the plugin (see the [README](../README.md#install)) and open Claude Code at the root
  of the repo you want to harden.
- Work on a branch. Every step after the dry run ends in ordinary file changes you review and
  commit.
- Check the [requirements](../README.md#install). Python 3.11 or newer is the only one that
  always applies.

## Step 1: try it without writing anything

```text
/slop-dr:audit
```

On a repo with no `.slop-dr/config.json`, the skill offers a dry run first. It drafts the config
in memory, audits, and shows the headline of the report: the components it found, up to three
next steps (the first may be printed as "Worth doing first"), and the files adopting would write. Nothing is written, not even
`.slop-dr/`. The components line ends `[drafted, not yet reviewed]`, because the draft is a guess
from the file layout.

The same from a shell, with or without Claude Code:

```bash
slopdr audit --dry-run --repo .
```

where `slopdr` is `python3 /path/to/slop-dr/bin/slopdr`, or
`uvx --from git+https://github.com/reabdi/slop-dr slopdr`.

The dry run also works on a folder that is not a git repository, such as an unpacked download.
Every other command needs the top of a git repository: run it there, or pass `--repo <top>`.

If you stop here, there is nothing to undo.

## Step 2: adopt

Tell the skill to adopt. It runs the real audit, which writes the drafted
`.slop-dr/config.json` and the reports, and then goes through the draft with you. For each
component, check:

- **the name and paths**: does this match how your team thinks of the repo? Split or merge
  components by editing the `paths` globs. The draft cannot see domains inside one package;
  splitting those is the usual edit.
- **the kind**: `ui`, `api`, `cli`, `data-model`, `agent-pipeline`, or leave it `unclassified` for now.
- **the sensitive flag**: leave it `true` unless the component has nothing to protect.
- **`exclude`**: folders the draft left out of scope, such as test fixtures, vendored code,
  generated code, and docs. Remove an entry you want audited, add one for model weights or
  data. See [configuration](configuration.md#top-level-keys).

When the config is right, set `"reviewed": true`. Until you do, every audit ends with a
`Config not reviewed` reminder.

The audit writes `.slop-dr/audit.md`. Read three things:

1. **The headline and the findings.** The headline's "Next steps" are the first things to do.
2. **Top gaps.** The ranked list of what to do next, each with a remedy.
3. **Could not tell.** The checks the audit could not judge, and how to settle each.

`slopdr audit --full` adds the Guardrails table (one row per component, one column per layer:
`3 of 7 (level 0)` means three of seven checks pass and the layer is at level 0), the next steps per
level, and the metrics (suppression comments, prose instruction lines, the revert rate: your
starting numbers).

Before that, the agent hunts for gates that do not bite: checks that run only after the merge, tests no CI command
selects, steps that cannot fail, configured tools nothing runs. It records each with the file and line it read in
`.slop-dr/hunt.json`; the audit re-checks that evidence on every run and ranks the entries with its own findings,
marked `from the hunt`. They rest on the agent's reading, so check the evidence before acting on one.

The agent may also add design findings that no script can score (a module that does two jobs,
an API that invites misuse) to `.slop-dr/judgement.md`. They are shown in the audit and never
change the levels.

**Commit:** `.slop-dr/config.json`, `.slop-dr/.gitignore`, `.slop-dr/levels.json`, and
`.slop-dr/judgement.md` and `.slop-dr/hunt.json` if they exist. The audit reports themselves are git-ignored.

## Step 3: encode your first correction

Pick a real correction, one you have given an agent or a colleague more than once. For example:

```text
/slop-dr:encode HTTP calls go through app.http.client, never requests directly
```

You can also point it at a PR review comment, a revert commit, or a line in `CLAUDE.md`.

**No correction in mind?** Run `/slop-dr:encode` with nothing after it and say so. Encode runs
`slopdr garden` and `slopdr harvest`, and suggests at most three candidates from the lines in
`CLAUDE.md`, `AGENTS.md`, `REVIEW.md`, `.claude/rules/`, and the other agents' instruction
files (Copilot, Cursor, Windsurf) that read like rules, and from
reverts. Each comes with where it was found and the rung it expects, the most checkable first.
Pick one or decline.

The agent will:

1. Restate the rule with a bad and a good example and confirm it with you.
2. Choose the strongest way to enforce it (see
   [the five rungs](concepts.md#the-correction-loop-and-its-five-rungs)).
3. Write the rule in your existing tooling, with a message that says how to fix the problem.
4. Prove that it fires on the bad example and not on the good one.
5. Deal with existing violations: fix them, or record them as a baseline.
6. Copy the ratchet script into `.slop-dr/bin/` and make sure a CI workflow runs it.
7. Keep or delete the prose version of the rule, if there was one; your choice. A kept line is
   linked to the check by the ledger entry, and the audit lists it under "Already enforced here".
8. Write a ledger entry.

**Commit:** the rule in your lint config, `.slop-dr/bin/`, `.slop-dr/baseline/`,
`.slop-dr/ledger/`, the updated `checks` in `config.json`, and the CI workflows.

From now on, CI runs:

```bash
python3 .slop-dr/bin/check.py check --base-ref origin/<base branch>
```

Repeat this step every time you catch yourself explaining the same thing twice. This loop is
the main thing Slop Doctor is for.

### Check the CI workflow

If the repo had no Slop Doctor workflow, `slopdr vendor` creates
`.github/workflows/slop-dr.yml`. It has a block between `# slop-dr: your steps (kept on
upgrade)` and `# slop-dr: end of your steps`, where your dependency install steps go. On a new
workflow that block is drafted from the repo's lockfiles, requirements files, and checks (such
as `uv sync --frozen`, `npm ci`, or `pip install ruff`); each drafted line ends
`# slop-dr: drafted, check it`. The action versions and the Node version follow the ones your
other workflows use most, and a build step they run (`npm run build`) is copied. Where vendor
cannot tell the right step from the repo, it leaves a `# slop-dr: TODO <what to fill in>` line
and prints a note for it. Check each line against your existing CI, fill in each TODO, and pin
the tool versions to the ones the baselines were made with. Add the `checks` entries before you
first run vendor: it drafts installs for the checks it finds.

### Keep your own checks green

The files Slop Doctor puts in the repo (`.slop-dr/bin/`, and the helpers verify-init copies into
`.claude/skills/verify-<component>/`) are its code, not yours. Their Python files start with
`# ruff: noqa`, `# flake8: noqa`, `# pylint: skip-file`, and `# fmt: off`, so Ruff, flake8,
pylint, the Ruff formatter, and Black skip them. One exception: a Ruff config that selects
`PGH004` (through `PGH` or `ALL`) flags the `# ruff: noqa` line itself, so `vendor` prints a note
asking you to add `".slop-dr"` and `".claude/skills/verify-*"` to Ruff's `extend-exclude`.
The bad fixtures encode keeps under `.slop-dr/rules/fixtures/` carry no such comment, so when one is a
Python file `vendor` adds `".slop-dr"` to Ruff's `extend-exclude` itself and prints
`added ".slop-dr" to Ruff's extend-exclude in <file>`; commit that change with the fixtures.
Tools that do not read those comments need the folders excluded too: an ESLint flat config gets
`{ ignores: [".slop-dr/", ".claude/skills/verify-*/"] }`, and Prettier gets both folders in
`.prettierignore`. The encode and verify-init skills end by running your own CI's lint, format,
and test commands, and they do not finish while one is red without telling you which and why.

## Step 4: set up verification for one component

Choose the component where review is most expensive, then:

```text
/slop-dr:verify-init
```

What happens depends on the component's kind.

**For a `ui` component**, the agent finds any end-to-end suite you already have and registers
it as the `verify` command, installs a browser driver into
`.claude/skills/verify-<component>/`, writes one map file per area of the source listing the
behaviours a user can see, and proves the harness by driving one behaviour and taking a
screenshot. Inside Claude Code's Bash sandbox Chromium may not start; the driver says so, and
the browser then has to run outside the sandbox.

**For an `agent-pipeline` component**, the agent assesses your existing eval suite against a
rubric and wraps it in three commands (`index`, `run`, `replay`) without rewriting it. It
separates cases that may be committed from real ones that must stay local, writes a criteria
map, measures stability, and then hardens the suite one gap at a time.

Details for both are in [verification](verification.md).

A partial setup is fine. The audit shows exactly which checks pass, and you can return to the
rest later.

**Commit:** `.claude/skills/verify-<component>/`, the `commands` in `config.json`,
`.slop-dr/verify/` for an agent pipeline, and the CI workflow change that adds
`python3 .slop-dr/bin/verify.py ci`.

## Step 5: prove a change

On a branch with a change, before opening the pull request:

```text
/slop-dr:prove
```

The agent maps the changed files to components and map entries, runs each component's doctor
and deterministic verification, exercises each affected behaviour, and writes
`.slop-dr/evidence/<branch>/summary.md`. It asks before adding the summary to a pull request.

The summary opens with a result line. `not proven` with clear reasons is a good outcome: it
tells the reviewer exactly which behaviours still need a person.

If you accept the `Slop-Dr-Verified` trailer it offers, it goes on the pull request's head
commit, last: commit everything else first, check that `slopdr prove status` prints `fresh`,
then add the trailer. See [the trailer](verification.md#the-commit-trailer).

## Keeping it healthy

- **Tighten baselines** after fixing old violations: `python3 .slop-dr/bin/check.py tighten`.
- **Re-run the audit** when the repo's tooling or structure changes, and commit
  `.slop-dr/levels.json` when it changes: the risk tier reads it from the base branch.
- **Run `/slop-dr:garden` now and then.** It reports what has drifted (levels, baselines to
  burn down, maps and ledger entries that no longer match the code, instruction files over
  budget, stale vendored scripts) and proposes a few changes; it changes nothing on its own.
- **Keep maps current.** `/slop-dr:prove` checks that a map still describes the code a change
  touched and reports changed source files that no map covers.

## Upgrading

After upgrading the plugin, run

```bash
slopdr vendor --repo .
```

It rewrites `.slop-dr/bin/` and lists only the files it changed; `.slop-dr/bin/VERSION` shows
what is installed.

A new version can count suppression comments the old one did not (a new `# ty: ignore` pattern,
for example). The base branch's copy judges each pull request, so the upgrade's own pull request
would pass and the next one, whatever it touches, fail on comments it never added. So vendor
baselines the comments each new pattern finds and prints
`baselined new suppression pattern <name>: <n> existing`; commit the new
`.slop-dr/baseline/suppressions--<name>.json` files with the upgrade. A pattern that has comments
and still no baseline gets a `note:` with the command to record them. Run
`python3 .slop-dr/bin/check.py check`, which must exit 0, before you merge the upgrade.

Vendor also upgrades the two workflows. Each starts with a stamp line,
`# slop-dr: managed <hash>`, the hash of everything outside the "your steps" block. When the
workflow still matches its stamp, vendor rewrites it from the new template and keeps your
steps, the push branch, the runner, and the action versions it has; a version bump of a
`uses:` line, by Dependabot for example, does not count as an edit. When you edited it outside
the block, vendor leaves it alone; when this version's template changed since, it prints
`<path> was edited outside its "your steps" block, so vendor left it alone, and this version's
template for it has changed; ...`, ending with how to take the change: copy out the lines you
added or changed, delete the workflow, run `slopdr vendor` again, and put them back.

**Workflows vendored before 0.10.0** have no stamp, so vendor never upgrades them, and
says so. Migrate once:

1. Copy any steps you added by hand, such as dependency installs.
2. Delete `.github/workflows/slop-dr.yml` and `.github/workflows/slop-dr-tier.yml`.
3. Run `slopdr vendor --repo .` again. It writes both, stamped, drafts the install steps, and
   prints a note naming the push branch and the runner it chose; check both.
4. Put your own steps between `# slop-dr: your steps (kept on upgrade)` and
   `# slop-dr: end of your steps`, in place of the drafted ones.

Commit the result. The ratchet reports the rewritten workflows as `GUARDRAIL CHANGED workflow
changed`, which is expected for this pull request. When the base branch's config says
`"guardrail_changes": "enforce"`, the ratchet fails on it, as on any guardrail change.

## Removing it

```bash
slopdr remove --repo .
```

lists what it would delete: `.slop-dr/`, the two workflows, and the `.claude/skills/verify-<name>/`
folder of each component in the config. It first lists every file there that git cannot give
back (untracked, ignored, or with uncommitted changes), so commit or copy anything you want to
keep. Run it again with `--yes` to delete them. A pull request template `vendor --pr-template`
wrote is removed, and a section it appended is taken out, while they are as vendor wrote them;
otherwise it prints `edit by hand` with the file to fix. A rule encode wrote into your own lint
config stays there; an ast-grep rule or a checker script under `.slop-dr/` goes with it, and the
prose encode deleted from your instruction files stays deleted. remove says which is which for
each rule, from the ledger, warns when your own CI skips a rule because the ratchet enforced it,
and names every other line that still points at `.slop-dr/` (an `sgconfig.yml`, a linter's
exclude) for you to edit.
