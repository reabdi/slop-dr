# Commands

Slop Doctor has two kinds of command:

- **Five slash commands** you run in Claude Code. Each is a skill: instructions the agent
  follows, with you confirming the decisions that are yours.
- **Four command-line tools** that do the deterministic work. The agent runs them for you, and
  three of them are copied into your repo so CI can run them without the plugin.

## Slash commands

### `/slop-dr:audit`

Scores the repo and tells you what to fix next.

1. When the repo has no `.slop-dr/config.json`, offers a dry run first
   ([`slopdr audit --dry-run`](#slopdr-audit---dry-run)): it shows the
   [headline](#the-headline), says the report is based on an unreviewed draft, and asks
   whether to adopt. A no ends the run with nothing written.
2. Runs the static audit, which writes `.slop-dr/audit.md` and `.slop-dr/audit.json`, and on the
   first run the drafted `.slop-dr/config.json`.
3. Reports the findings, the levels, the ranked gaps, and the metrics in plain language, then
   reviews a drafted config with you: report first, review after. For each check under
   `## Could not tell` it helps you tell the audit what it could not see. What `tools` or a
   split cannot settle, the agent reads the repository to settle: it shows you the file, the
   line, and a proposed [`declared`](configuration.md#declared) entry, writes it only when you
   agree, and re-runs the audit.
4. Hunts for gates that do not bite: the agent reads the workflows, scripts, tool configs and instruction files
   for checks that run only after the merge, tests no CI command selects, steps that cannot fail, configured tools
   nothing runs, partial reach, unguarded expected files, path filters, untested versions and unchecked prose rules,
   and records each with file:line evidence in `.slop-dr/hunt.json` (see [the gap hunt](#the-gap-hunt)).
5. Adds design findings that need judgement to `.slop-dr/judgement.md`.
6. Offers the next step, usually `/slop-dr:encode` or `/slop-dr:verify-init` for the top gap.

It changes nothing outside `.slop-dr/`. See [audit checks](audit-checks.md).

### `/slop-dr:encode`

Turns one correction into an enforced check.

The correction can be typed after the command, or taken from a pull request review comment, a
revert commit, or a line in a rules file; [`slopdr harvest`](#slopdr-harvest) lists reverts
and resolved review threads as candidates. When the person has no correction in mind, the
agent runs [`slopdr garden`](#slopdr-garden) and [`slopdr harvest`](#slopdr-harvest) and offers
at most three candidates: the rule-like lines garden lists under `## Instruction files`, and
reverts. It ranks them by how checkable they are (a type, lint, or banned-API rule first, then
a checker script, then one that needs judgement), shows where each came from and the rung it
expects, and the person picks one or declines. The agent then:

1. Restates it as a rule with a bad and a good example, and confirms the rule and its scope
   with you.
2. Picks the strongest of [five rungs](concepts.md#the-correction-loop-and-its-five-rungs) that
   can express it, and says why the stronger ones do not fit.
3. Implements it in the component's own tooling, following the stack adapter's instructions.
4. Proves it: the rule must fire on the bad example and stay silent on the good one.
5. Handles existing violations by fixing them or recording a baseline; when a baseline would turn
   the team's own lint step red, puts the choice to you (fix them now, have that step skip the
   rule id, or lint only through the ratchet).
6. Makes sure CI runs the ratchet.
7. Keeps or deletes the prose version, if there was one, as you choose. Kept prose stays linked to
   the check by the ledger entry's `source_ref`, so the audit counts the rule as enforced.
8. Writes a ledger entry.
9. Confirms the ratchet exits 0, so CI will be green.
10. Runs the repo's own lint, format and test commands as its CI runs them, and keeps them green.

A rule that is subtly wrong fails CI on good code and teaches people to ignore it, which is why
step 1 waits for your confirmation.

When a correction can only stay prose (rung 5), it goes where its reader is: a correction aimed
at the agent goes into `CLAUDE.md` or `AGENTS.md`, and one aimed at reviewers, something to look
for in a pull request, goes into `REVIEW.md` at the repo root, which encode creates when it is
missing and keeps short. Step 7 keeps or removes the prose version in either. When the correction can
be tied to paths, the rung 5 entry also gets a [trigger and a question](#triggered-questions),
which `/slop-dr:prove` asks on every change that touches those paths. Wherever the skill fixes
and runs again (proving the rule, fixing existing violations, the final check), it stops after
three fix rounds that do not make it pass and hands the decision to you with what it tried.

### `/slop-dr:verify-init`

Sets up verification for one component.

1. Settles which component and its `kind`.
2. Confirms the `sensitive` flag with you.
3. Copies the verification runner into `.slop-dr/bin/`.
4. Follows the component adapter's instructions: assess what exists, wrap the existing
   harness, and scaffold only what is missing.
5. Writes the verification skill and the map files.
6. Registers the commands in `config.json`.
7. Makes sure CI runs `verify.py ci`, checks it from a clean checkout as CI will run it, and adds
   a "Verification evidence" section to the pull request template.
8. Runs the repo's own lint, format and test commands as its CI runs them, and the ratchet, and
   keeps them green.
9. Re-audits and reports what changed.

See [verification](verification.md).

### `/slop-dr:prove`

Produces evidence for the change on the current branch.

1. Plans: maps changed files to components and map entries.
2. Runs each changed component's `doctor`.
3. Runs the deterministic verification.
4. Checks that each matched map still describes the changed code, and updates it if not.
5. Exercises each planned entry through the component's verification skill.
6. Records what was and was not exercised, with a reason code for anything skipped, and
   answers each [triggered question](#triggered-questions) the plan lists.
7. Writes `summary.md`, and offers a `Slop-Dr-Verified` commit trailer for the tree it
   exercised. It adds the trailer only when you say yes, and on the pull request's head commit,
   last: everything else is committed first, and `slopdr prove status` must print `fresh`.
8. Runs `slopdr prove status`, redoes the evidence when it is stale, and asks before adding
   the summary to the pull request.
9. Says in plain words what the evidence does and does not show.

The result is `proven`, `partly proven` (every planned behaviour that can be exercised was,
and the rest are declared unreachable in their map; or a component has no `commands.verify`,
so its own tests did not run, though another of its deterministic steps passed), `not proven`,
or `nothing to verify`. An unanswered triggered question makes it `not proven`. See
[the result](verification.md#the-result).

When a check or a behaviour still fails after three fix rounds, the agent stops and hands the
decision to you with what it tried. It never skips, sleeps on, or retries a failing test to
make it pass. See [verification](verification.md#evidence-is-tied-to-a-tree).

`/slop-dr:prove` never posts anything by itself.

### `/slop-dr:garden`

Periodic upkeep: reports what has decayed in the repo's guardrails and proposes at most three
fixes.

1. Runs [`slopdr garden`](#slopdr-garden). When it exits 2 because the config is missing or
   invalid, it sends you to `/slop-dr:audit` first.
2. Explains each of the seven sections in plain words, naming the lines that matter.
3. Proposes at most three actions, ranked by value: by default a level drop, then a drifted map
   (`/slop-dr:verify-init`), a ledger entry that points at nothing, a rule line in an
   instruction file (`/slop-dr:encode`), a stale vendored copy (`slopdr vendor`), and a
   baseline to burn down (`check.py tighten`).
4. Makes only the changes you agree to, one at a time, each through the skill or command for
   it, on a branch, as a pull request. It never edits maps, ledger entries, baselines, or
   instruction files by hand outside those skills, and never baselines anything to empty a
   section.
5. Runs garden and the ratchet again, and commits `.slop-dr/levels.json` in the same pull
   request when the audit changed it.

### The hook

After an agent edits `CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md` (each in any case),
`.github/copilot-instructions.md`, `.cursorrules`, `.windsurfrules`, or a file under
`.claude/rules/` or `.cursor/rules/`, a hook adds a short reminder to the session to consider
`/slop-dr:encode` instead. `REVIEW.md` is left out, since encode writes it. It never blocks the
edit, and when the plugin's files or `python3` cannot be found it does nothing.

## Command-line tools

All four need Python 3.11 or newer and nothing else. On an older Python, `bin/slopdr`,
`check.py`, `verify.py`, and `tier.py` print `Slop Doctor needs Python 3.11 or newer (found
3.<minor>)` on standard error, print nothing on standard output, and exit 2.

| Tool | Lives in | Runs in CI | Purpose |
|---|---|---|---|
| `slopdr` | the plugin (`bin/slopdr`) | no | Audit, vendoring, ledger, prove planning and summary, harvest, garden, scorecard |
| `check.py` | your repo (`.slop-dr/bin/check.py`) | yes | The ratchet |
| `verify.py` | your repo (`.slop-dr/bin/verify.py`) | yes | The verification runner |
| `tier.py` | your repo (`.slop-dr/bin/tier.py`) | yes | The risk tier: how many people a change needs |

### `slopdr`

Run it in any of three ways:

- from a clone or the installed plugin: `python3 /path/to/slop-dr/bin/slopdr <command>`;
- without installing anything, with uv:
  `uvx --from git+https://github.com/reabdi/slop-dr slopdr <command>`;
- installed as a package (`pip install` of a clone or its wheel), as `slopdr <command>`. The
  package bundles the adapters and templates, so `vendor` works from it too.

Every command except `version`, `scorecard` and `install-agent` takes `--repo <dir>` (default: the current
directory); `scorecard` takes it only with `--write-key`. `slopdr --version` prints the same as
`slopdr version`. The repository is the top of a git work tree: CI runs only the top level's
workflows, and a monorepo's packages are components of the one config there. So `audit`,
`vendor`, `garden`, `ledger add`, `remove`, `harvest`, and `prove plan`, `prove summary` and
`prove status` exit 2 before writing anything when `--repo` is a folder below the top
(`slopdr: <dir> is not the top of its git repository; run from <top> or pass --repo <top> ...`)
or is not in a git work tree at all (`slopdr: <dir> is not in a git work tree; ...`). The one
exception is `audit --dry-run` in a folder that is in no git repository at all (a downloaded
source archive, say): it writes nothing, so it runs, on the files as they are, with no history.
Below the top of a repository it is refused like the rest, since the folder's CI and history
belong to the top.

| Command | What it does |
|---|---|
| `slopdr version` | Prints the plugin version. |
| `slopdr audit [--dry-run] [--full]` | Runs the audit and prints the path of `audit.md`. Drafts `config.json` when there is none (see [drafting](audit-checks.md#how-the-config-is-drafted)). Also writes [`levels.json`](configuration.md#other-files-in-slop-dr) when the levels changed. With `--dry-run`, see [below](#slopdr-audit---dry-run). |
| `slopdr vendor [--pr-template]` | Copies `check.py`, `verify.py`, `tier.py`, the normalizers for the stacks in use, and the suppression patterns into `.slop-dr/bin/`, writes `.slop-dr/bin/VERSION`, and writes or upgrades `.github/workflows/slop-dr.yml` and `.github/workflows/slop-dr-tier.yml` (see [upgrading the workflows](#upgrading-the-workflows)). For a new workflow, the push branch is taken from `origin/HEAD`, else the branch the repo's other workflows push to, else a local `main` or `master`; the runner is the one the other workflows use most, and both workflows get the same runner; `actions/checkout`, `actions/setup-python`, and `actions/setup-node` get the version the other workflows use most, else the template's. A new `slop-dr.yml` gets [drafted install steps](#drafted-install-steps), and vendor prints a note naming the branch and the runner so you can check them. With `--pr-template`, also adds the "Verification evidence" section to the pull request template, the first found of `.github/pull_request_template.md`, `.github/PULL_REQUEST_TEMPLATE.md`, `pull_request_template.md`, `docs/pull_request_template.md`, unless it already has that heading. When the repo has none, it creates `.github/pull_request_template.md` with the sections `## What changed`, `## How it was tested`, `## Risk`, and `## How to revert`, each with a one-line prompt, then the evidence section, so it passes [`review.pr_template`](audit-checks.md#review-process-observed); an existing template gets only the evidence section, and a blank one is treated as missing. Writes, and prints, only the files whose content changed, so a second run with nothing new prints nothing. Then prints, on standard error, a note for each workflow it left alone that the template has changed for (see [upgrading the workflows](#upgrading-the-workflows)), a note naming the install steps for a check entry whose tool the existing workflow never installs (see [drafted install steps](#drafted-install-steps)), `note: Add this step to .github/workflows/slop-dr.yml: python3 .slop-dr/bin/verify.py ci` when that workflow lacks the verify step, `note: fill in, then delete, this line of .github/workflows/slop-dr.yml: <what>` for each `# slop-dr: TODO` line left in it, and ``note: <n> `<pattern>` suppression comments and no baseline for them, so the ratchet fails on them; record them before merging: python3 .slop-dr/bin/check.py baseline --tool suppressions --rule <pattern>`` for each suppression pattern (not an observed one) that has comments in the repo and no baseline. On an upgrade, a pattern the old `suppressions.json` did not have (and that is not observed) is baselined at once, printing `baselined new suppression pattern <name>: <n> existing` and writing `.slop-dr/baseline/suppressions--<name>.json`, because the base branch's copy judges the upgrade and the next pull request would otherwise fail on comments it never touched; a new baseline file is not baseline growth. Each Python file it copies into `.slop-dr/bin/` starts (after its `#!` line) with `# ruff: noqa`, `# flake8: noqa`, `# pylint: skip-file` and `# fmt: off`, so the repo's own Ruff, flake8, pylint, Ruff formatter or Black skip it. A Ruff config that selects `PGH004` (through `PGH` or `ALL`) flags that `# ruff: noqa` line itself, and no comment both skips a file and passes that rule, so vendor then prints ``note: Ruff here selects PGH004, which flags the `# ruff: noqa` line Slop Doctor's Python files start with; add ".slop-dr" and ".claude/skills/verify-*" to extend-exclude in <file>`` (with `and RUF105` when the config turns on preview), unless `exclude` or `extend-exclude` already names `.slop-dr`. When `.slop-dr/rules/fixtures/` holds a Python file and the Ruff config Ruff reads at the root (`ruff.toml`, `.ruff.toml`, or `[tool.ruff]` in `pyproject.toml`) does not exclude `.slop-dr`, vendor adds `extend-exclude = [".slop-dr"]` to it and prints `added ".slop-dr" to Ruff's extend-exclude in <file>, ...`, so the team's own `ruff check .` skips the bad fixtures; when that config already sets `extend-exclude`, or a check entry's `paths` in `.slop-dr/config.json` match that file (a checker of the repo's own that reads it may forbid exclude entries), it changes nothing and prints a note with the entry to add. |
| `slopdr remove [--yes]` | Lists what Slop Doctor added, one `would remove: <path>` line each: `.slop-dr/`, `.github/workflows/slop-dr.yml`, `.github/workflows/slop-dr-tier.yml`, and `.claude/skills/verify-<name>/` for each component in the config (a name holding `/` or `\` is skipped), each only when it exists. With `--yes` it deletes them and prints `removed: <path>`. A broken config is read leniently, so `.slop-dr/` can still be removed. Before those lines it prints `would delete, not recoverable from git: <file> (untracked)` (or `(ignored by git)`, `(uncommitted changes)`) for each file under them whose content git cannot give back (not the audit's `audit.json`, `audit.md` and `audit.prev.json`, which an audit writes again), ten at most and then `<n> more files` (`deleted, ...` with `--yes`). It undoes `vendor --pr-template` only where the template is still as vendor wrote it: a template vendor wrote whole is listed as `would remove: <file> (slopdr vendor --pr-template wrote it whole)`, and a section vendor appended as `would remove: <file>: its ## Verification evidence section`; a template whose section was edited since is printed as `edit by hand: <file>: delete its ## Verification evidence section`. From the ledger, it names what `/slop-dr:encode` changed and where each rule lives afterwards: `left in place: <file>: encode deleted a prose rule from it ("<correction>"); ...`; `would delete with .slop-dr/: <tool> rule <rule> ("<correction>"); it lives there, so nothing enforces it afterwards` (`deleted with ...` with `--yes`) for an ast-grep rule under `.slop-dr/rules/` or a checker script under `.slop-dr/` that is the rule itself; `left in place: <tool> rule <rule> ("<correction>"), in your own config, but <workflow>:<line> skips it, ...` when one of the repo's own workflows names the rule on a line that ignores, disables, allows, skips or excludes it (encode's way of letting a team step skip a baselined rule); and otherwise `left in place: <tool> rule <rule> ("<correction>"), in your own config: it keeps working wherever your own checks run <tool>; ...`. Then `left in place: <file>:<line> names .slop-dr/; edit it by hand ...` for each line of another file that still names `.slop-dr` (an `sgconfig.yml` `ruleDirs` entry, which stops ast-grep once the folder is gone, a linter's exclude, a Makefile target), ten at most. With `--yes` it also deletes `.claude/skills/` and `.claude/` when they are left empty. Prints `nothing to remove` when there is nothing. Exits 2 outside a git work tree or below its top. |
| `slopdr install-agent opencode [--repo <dir>] [--remove]` | Adds the five skills and five slash commands to [opencode](../README.md#opencode). Run it from a clone (`bin/slopdr`); an installed package has no skills to link and exits 2. Writes, and prints, six paths in opencode's global config folder (`$XDG_CONFIG_HOME/opencode`, else `~/.config/opencode`), or in `<dir>/.opencode` with `--repo`: the symlink `skills/slop-dr` to the clone's `skills/`, and `commands/slop-dr-<skill>.md` for each skill, which names the absolute paths of the skill file and of `bin/slopdr`. Run it again after moving the clone. It exits 2, writing nothing, when `skills/slop-dr` is a real folder or a command file of that name was not written by it. `--remove` deletes those paths, only when they are a symlink or a file it wrote, prints `removed: <path>` for each, and then deletes `skills/`, `commands/` and the config folder when they are left empty. `--repo` here needs no git work tree. |
| `slopdr ledger add` | Writes one ledger entry. Required: `--correction`, `--source` (`typed`, `pr-comment`, `revert`, `prose`), `--rung` (1 to 5). Optional: `--source-ref` (where it came from, such as `CLAUDE.md:42`, or a commit sha; a revert's sha or the reverted commit's [answers that revert](audit-checks.md#metrics)), `--component` (repeat it for a rule that covers several), `--tool`, `--rule`, `--baseline-count`, `--subject`, `--bad` and `--good` (fixture paths, given together), `--prose-removed`, `--date`, and, at rung 5 only, `--trigger-path` (repeatable), `--trigger-added`, and `--question` (see [triggered questions](#triggered-questions)). Exits 2 on an empty `--correction`, a `--bad` or `--good` that is not a file in the repository, and, when the repo has a config, a `--component` it does not name. For a `--source-ref` of the form `<path>:<line>` naming a non-blank line of a file in the repo, it also records `source_hash`, a hash of that line's text, unless `--prose-removed` names the same file; the audit and `slopdr garden` then find the line again after it moves (see [ledger tool, rule and source line](#ledger-tool-rule-and-source-line)). |
| `slopdr prove plan [--base <ref>]` | Writes `plan.json` into the branch's evidence folder. Without `--base` it compares against `origin/HEAD`, or against `HEAD` when there is no remote, which covers only uncommitted changes and prints a note saying so. Changed files the config's [`exclude`](configuration.md#top-level-keys) matches are left out, except those under `.slop-dr/` and `.claude/skills/verify-*`. The plan records `tree`, the git tree of the working tree it was made on, and `questions`, the [triggered questions](#triggered-questions) the change raises. |
| `slopdr prove summary` | Writes `summary.md` from `plan.json`, `exercised.json`, `answers.json` (when present), and the runner's result files. The result follows [these rules](verification.md#the-result): a component with no `commands.verify` caps it at `partly proven` (with the reason `<component>: no commands.verify registered, so its tests did not run`) when another of its deterministic steps passed, and makes it `not proven` when none did; components of a kind with no verification adapter are listed under `### Not verifiable here` and leave the result alone; the readiness and verification reasons name the components (`readiness not checked for <names>`, `deterministic verification not run for <names>`); and an `exercised.json` or `answers.json` older than `plan.json` is ignored, with the line `Ignored <file>: written before the current plan.` Prints the path of `summary.md`, then a last line `trailer: Slop-Dr-Verified: <result> tree=<tree>` (see [the trailer](verification.md#the-commit-trailer)). When the evidence is stale it prints ``trailer: none (the evidence is stale; run `slopdr prove plan` again)`` instead, and for a plan made before 0.6.0 ``trailer: none (the plan records no tree; run `slopdr prove plan` again)``. |
| `slopdr prove status` | Says whether the evidence is for the working tree as it is now. Prints `fresh <tree>` and exits 0 when the current tree is the plan's tree; `stale <plan tree> -> <current tree>` and exits 1 when they differ; `none` and exits 1 when there is no plan or it records no tree. Trees are shown as their first 12 hex digits. |
| `slopdr harvest [--github] [--prs <n>] [--json]` | Lists reverts and, with `--github`, resolved review threads as candidate checks. It never writes anything. See [below](#slopdr-harvest). |
| `slopdr garden [--json]` | Reports what has decayed: levels, baselines, maps, ledger, instruction files, vendored scripts, observed results. See [below](#slopdr-garden). |
| `slopdr scorecard --key <file> [--key <file> ...] [--json] [--list-unkeyed]` | Scores the audit against hand-checked answer keys, for Slop Doctor's maintainers. See [below](#slopdr-scorecard). |

Exit codes: 0 on success, 2 on a usage or configuration error, and for `prove status`,
`scorecard`, and `remove` as described. `garden` and `vendor` need a readable config: a missing one exits 2
with `slopdr: .slop-dr/config.json: file not found; run `slopdr audit` first, which drafts it`, an
invalid one exits 2, and neither drafts one. `audit` (and its dry run) exits 2 on a baseline file
it cannot read, with `slopdr: baseline <file> is not valid JSON: <reason>`, `baseline <file> is
malformed`, or `baseline <file> duplicates tool ... rule ...`; `garden` instead reports it under
`## Baselines`. `harvest` exits 0 even without a readable config (it then uses
no components and the default `revert_window`) and when `gh` fails.

#### `slopdr audit --dry-run`

```bash
slopdr audit --dry-run [--full] [--repo <dir>]
```

Writes nothing, not even `.slop-dr/`. When the repo has no config, it drafts one in memory
(validated as a written one would be), audits, and prints to standard output the `audit.md` a
normal audit would write, with an `Adopting writes:` line in its headline and its `## Next steps` section
named `## What each level needs`, so next steps are printed once. An existing config
is used as it is. Exit 0, or 2 with `slopdr: <message>` on a config error, as for the normal
audit. Unlike every other command, it also runs on a folder that is not in a git repository.

#### The headline

`audit.md`, and the dry run, open with a short headline before the first `## ` section:

```text
# Slop Doctor audit
2 components: api (python, unclassified), web (typescript, unclassified) [drafted, not yet reviewed]
Next steps:
1. web: no linter config found at or above web
2. api: no type checker config found at or above api
3. api: no banned-API list found for this component (an ast-grep rule counts as one only when its file has the
   top-level block `metadata:` with `  slop-dr: banned-api`) (fix: /slop-dr:encode)
Adopting writes: .slop-dr/config.json, .slop-dr/audit.json, .slop-dr/audit.md, .slop-dr/levels.json,
  .slop-dr/.gitignore
```

| Line | Meaning |
|---|---|
| `<n> components: <name> (<stack>, <kind>), ...` | Every component. ` [drafted, not yet reviewed]` is added while `reviewed` is `false`. |
| `No CI: no workflow runs lint, type checks or tests on pull requests (no CI configuration in the repo).` | First, when the repo has no GitHub Actions workflow, no pre-commit.ci and no other CI system's config. |
| `Worth doing first (<cost>): <headline> (<evidence>)` | The top of the ranked list: a `not_in_ci`, then `partial_scope`, then `strict_holes` finding, the component with the most source files first; never a component with no source files by its stack, a strict hole in tests or examples only, an uncertain finding (a `not_in_ci` or a strict hole whose CI status is unknown, which Next steps lists after the gaps), an observed check, a gap, or an adoption step. The cost comes from a fixed table: `enable a CI step` (`not_in_ci`; `one line in a package.json` when the package lacks the task runner's script), `widen the paths of an existing CI step` (`partial_scope`; `add a CI step` when the only CI type check is a build such as `next build`), `one setting in the existing type-checker config` (`strict_holes`; `a code migration: strictNullChecks flags every possibly-null use` when the hole turns `strictNullChecks` off). Next steps then lists the next two. With no such finding, and for every component its linter and type checker configured and run in CI (or both not applicable) and its tests run in CI (or none): `Lint, types and tests gate every component in CI.` (`Lint and types gate every component in CI; tests gate all but <components>, which have no test files.` when a component with code has no test file, however small), then `Sharpest edge: <headline> (<evidence>)` for the first `weakened_gate` finding when there is one, and Next steps lists the rest of three. |
| `<n> in-CI checks are not graded: <file> defines CI the audit does not read (under Could not tell).` | When the repo configures another CI system the audit does not read and some in-CI check waits on it alone. Could not tell then names those checks on one line, not one per component (0.36). |
| `No failing lint, type or test check in the CI the audit read; <n> checks it could not read are under Could not tell.` | With no such line, no strong finding and no failing check other than a rule check, an optional step or an adoption step, when some in-CI lint or type check is unknown. Otherwise `No one CI change stands out; the next steps follow.`, or, when no component has a linter or a type checker configured, `No linter or type checker in this repository; the next steps follow.` With a strong finding or a failing check, no line: Next steps leads. The headline never asks to settle checks (0.36): `Settle first: <n> lint, type or test checks the audit could not read, such as <what>.` is the first line of Could not tell, naming the first unread CI command (`` `make vet` in test.yml ``) or config (`all on <what>` when every such check waits on it), and is left out when only `l3.verify_in_ci` checks are unknown. |
| `Next steps:` | Then the first three steps of one ranked list (two after a `Worth doing first` line). [Findings](audit-checks.md#findings) come first, as `<i>. <headline> (<evidence>)`, where the headline is the finding's short form (`packages: tsc strict mode has holes (noImplicitAny off)`); `unowned_package` findings come only after the gaps, then prose-rule and suppression findings; a gap whose detail calls the step optional (type-checking JavaScript) comes last. Never Next step 1 (0.36): an optional step, a strictness change (`l2.typechecker_strict`, a `strict_holes` finding), or an item about a component whose name says it ships no code (docs, website, evals, fixtures, testdata, vendored, third-party, examples, samples, benchmarks); they come after the rest, and when nothing else is left the line is `Next steps: none beyond optional, strictness or docs-only items (under Findings and Top gaps).` Then the [top gaps](audit-checks.md#how-gaps-are-ranked), as `<i>. <component>: <what is wrong>`: the check's detail for this repo. When the gap's remedy names a slash command, ` (fix: /slop-dr:<command>)` follows. A step wraps onto a second line, indented under its text. A longer step keeps its longest whole clause that fits (cut before a parenthesis or a semicolon), else is cut with `...` at the end of its second line, and Top gaps leaves out a detail the headline already shows in full; its evidence or its `(fix: ...)` is never cut. The full remedy is in Top gaps. Only failures are listed, never a check the audit [could not tell](audit-checks.md#could-not-tell). Until the config is committed, steps for [adopting Slop Doctor](audit-checks.md#adopting-slop-doctor) are left out. With nothing to list: `Next steps: none, every scored check passes.` (`Next steps: nothing else; every scored check passes.` after a `Worth doing first` or `Sharpest edge` line), or, when some checks are unknown, `Next steps: none found; <n> checks listed under Could not tell.`, or, when only adoption steps fail, `Next steps: none outside Adopting Slop Doctor.` A failing rule check with no concrete candidate is not a step, but these lines never deny it: they end with `; <n> rule checks fail with no concrete candidate (see --full)`, and Top gaps then reads `No gaps listed; <n> rule checks fail ...` rather than `No gaps found.` |
| `Adopting writes: <paths>` | Dry run only: the files a normal audit would write, `.slop-dr/config.json` first when it would be drafted, then the reports, and `levels.json` and `.slop-dr/.gitignore` when they would change. On a repo that already has a config the line reads `Without --dry-run, the audit writes: <paths>`. |

Lines are under 120 characters. The components line and the adopting line wrap with a
two-space indent, at most four and two lines, ending ` ...` when cut.

Right after the headline, `audit.md` has a `## Findings` section when there are any: one line
per finding, as `- <text> (<evidence>)`. See [findings](audit-checks.md#findings).

For an `unclassified` component with `proposed_kinds`, the `## Next steps` section adds ``- <component> (proposed kind <kind>, not scored until the kind is set): `<check id>` fails: ...`` when that kind's first check (`l3.api_contract_present`, `l3.cli_runs_present`, `l3.dm_schema_found`) fails; it is not scored (`audit.json`: the component's `proposed`).

Below the findings and warnings, `audit.md` has a `## Could not tell` section
when any scored check is `unknown`: one line per check, as ``- **<component>** `<check id>`:
<why>. <how to tell the audit>``, then a note that these hold the level but are not failures. It opens with the `Settle first: ...` line (see the headline above), and the in-CI checks that wait only on another CI system the audit does not read share one line, ``- <n> in-CI checks of **<component>**, ...: <file> defines CI the audit does not read, ...``.
See [the unknown result](audit-checks.md#could-not-tell). A `## Declared` section follows when
the config [declares](configuration.md#declared) any result: one line per declaration, with
`pass (declared)` or `fail (declared)`, or why it is stale or no longer needed, and its
evidence. See [declared](audit-checks.md#declared).

#### The gap hunt

`.slop-dr/hunt.json` (committed) is a JSON list the audit skill's hunt step writes, at most 10 entries. The step maps
what CI runs (triggers, `if:`, `paths:`, `needs:`, matrices, every command down to the tool) and asks each class for
every instance of its shape: every package's test, lint and typecheck scripts and every generator against the CI
commands, every path filter against the inputs its job tests, every skip condition against every lane, the lock,
toolchain, OS and build-tag lines per ecosystem, release jobs that do not wait for the tests, scanners and hooks that
cannot fail, and the shipped artifact no job starts. Many instances with one remedy are one entry with their total as
`count`. It leaves out examples, benchmarks, docs and vendored code, and choices a comment or the instruction files
call deliberate. Each entry has
exactly the keys `class` (`a` to `j`, the skill's checklist), `component` (a config component or `null`), `claim`,
`evidence` (at most three items, each `<file>:<line>` followed by that line's text in backquotes, or in double backquotes when the text holds one, hops joined by ` → `, as in a
declaration), `count` (a number or `null`), `remedy`, `effort` (`S`, `M` or `L`) and `confidence` (`certain` or
`likely`). Every audit re-checks each entry's evidence the way it re-checks a declaration (the file is in the
repository, the line exists, each backquoted snippet is within 3 lines of it). A valid entry is a finding of kind
`hunt`, ranked with the computed findings: classes a to d with the gates that never run or cannot fail, e with the
reach holes, f to h with runner strictness and pins (with the reach holes when `certain` with a count of 10 or more),
i and j last and never first. It ends `(from the hunt: <confidence>, effort <effort>)` with its evidence, may be
`Worth doing first (<effort>)`, and is merged into a computed finding that cites the same file within 3 lines in
the same group. A malformed, stale or eleventh entry is never shown; `## Hunt entries not shown` lists it with why.
Since 0.38 an entry ranks with the computed findings of its group by its `count` first (a computed finding with a
larger count comes before it), then by the code of its component; its effort only breaks a tie, and the top item
is `Worth doing first` whatever its effort. An entry about a configured auxiliary tool that does not run (an
unused-code finder, a commit-message linter, a formatter, a spell checker) is in group 4, one about tests of
examples, samples, demos, templates, benchmarks, docs or vendored code in group 5; a class a entry whose workflow
explains the condition (a comment beside the `if:` naming cost, an optional or opt-in run, a benchmark or perf
job) is recorded as `deliberate` and not shown, by the same reader as the computed label-gate finding.
`audit.json` keeps one record per entry under `hunt`. A dry run holds no entries and says the hunt has not been done in
the line above `Not shown:`. The audit can check that the evidence exists, not that the claim is right: the hunt is the agent's
reading, and its quality is the model's. Hunt entries never change a check or a level.

Since 0.36 the default report is the headline, `## Findings` (and `## Already enforced here`), `## Warnings`,
`## Could not tell`, `## Declared`, `## Hunt entries not shown` when any, `## Top gaps`, `## Judgement findings` when `.slop-dr/judgement.md` holds any,
and `## Config not reviewed`. The rest folds into the report's last line, `Not shown: the Guardrails table and its
next steps, <n> adoption steps, <m> review-process checks and the metrics (see audit.json, or --full).`: the
`## Guardrails` table and `## Next steps` (`## What each level needs` in a dry run), `## Review process (observed)`,
`## Since the last audit`, `## What can be exercised`, `## Code outside its component's stack`, `## Adopting Slop
Doctor` (the steps that set up Slop Doctor itself while `.slop-dr/config.json` is not committed: the ratchet in CI,
verification, the risk tier) and `## Metrics`. `audit.json` keeps all of it, and `--full` (with or without
`--dry-run`) shows it. See [adopting Slop Doctor](audit-checks.md#adopting-slop-doctor).

#### Ledger tool, rule and source line

`--tool` and `--rule` tie the entry to the check that enforces it. `--tool` is the `tool` of an
entry in the config's [`checks`](configuration.md#checks), and `--rule` the rule id that check
reports: the ast-grep rule's `id`, the linter's code (`TID251`), or a generic checker's `rule`.
When a new violation of that rule fails the ratchet, `check.py check` prints the entry's
correction under it. A rule the team's own lint step runs and no check entry runs, such as an
import-linter contract run by `lint-imports` in a Makefile, still needs a check entry: add one
with `"format": "generic"` whose command runs the tool and prints one finding per broken contract,
with the contract's `id` as `rule`, and pass that tool name and contract id here. Without it,
`slopdr garden` reports the ledger entry as having no check entry. Leave both out at rungs 4 and
5, where no check runs.

A `--source-ref` of the form `<path>:<line>` keeps the line as written, and the entry also records
`source_hash`, the line's text hashed. When the line moves, the audit and garden search the same
file for that text: the audit lists the rule as enforced at its new line, and garden reports
`moved to line <n>`. Only when no line holds the text does garden report the ref as gone.

#### Triggered questions

A triggered question is a rung 5 correction that `prove plan` asks on exactly the changes it
concerns. The ledger entry carries a `trigger` and a `question` (see
[configuration](configuration.md#other-files-in-slop-dr)); `slopdr ledger add` takes them as:

- `--trigger-path <glob>`, repeated for each glob: a changed file matching one raises the
  question. The globs take the [three forms](configuration.md#path-globs) component paths use.
- `--trigger-added <regex>`, optional: a Python regular expression. A matched file then counts
  only when one of the lines the change adds to it matches (`re.search`).
- `--question <text>`: what a reviewer or the agent answers about the change. It is printed in
  the summary for every component, sensitive ones included, so it must hold no data.

`--trigger-path` and `--question` must come together, and only with `--rung 5`;
`--trigger-added` needs `--trigger-path`. A missing partner, another rung, an empty question, or
a regular expression that does not compile prints `slopdr: <message>` and exits 2.

**In the plan.** `prove plan` reads every `.slop-dr/ledger/*.json`. For each entry with a
trigger, it matches the plan's changed files (all of them: owned, unowned, and Slop Doctor
files) against `paths`. With `added`, a file is kept only when a line it adds matches: the `+`
lines of `git diff -U0` from the merge base to the working tree, or every line of an untracked
file. A binary or non-UTF-8 file never matches `added`. Each entry whose trigger matches gives
one item in `plan.json`'s `questions`, sorted by id:

```json
{"id": "2026-11-22-transcripts-load-1", "question": "Does a transcript saved before this change still load?",
 "files": ["src/storage/transcript.py"], "files_total": 1}
```

`files` lists at most 10 matched files and `files_total` counts them all. `questions` is `[]`
when nothing matches. A ledger file that is not valid JSON, or whose trigger is malformed (no
`paths`, an `added` that does not compile, no `question`), is skipped, and the plan records its
file name in `ledger_errors`, sorted; the key is absent when there are none. Entries without a
trigger are ignored.

**Answers.** The agent writes `answers.json` in the evidence folder, a JSON list with one object
per question:

```json
[{"id": "2026-11-22-transcripts-load-1", "status": "answered",
  "answer": "Loaded a transcript saved by the previous release; it opened unchanged."}]
```

`status` is `answered` or `not_applicable`, and `answer` is a non-empty string, the reason when
the question does not apply. The file is optional; any other shape makes `prove summary` print
`slopdr: answers.json: wrong shape` and exit 2. Answers for ids the plan does not list are
ignored.

**In the summary.** When the plan has questions, `summary.md` has a `### Triggered questions`
section, after `### Not exercised`, with per question:

```text
- 2026-11-22-transcripts-load-1: answered
  Does a transcript saved before this change still load?
  Loaded a transcript saved by the previous release; it opened unchanged.
```

The status is `answered`, `not_applicable`, or `unanswered`. The question is always shown. The
answer is the agent's words, so its line is shown only when every matched file is listed (at most
10) and owned by a component marked `"sensitive": false`; otherwise it reads `(answer withheld:
sensitive component)`. Unowned and Slop Doctor files count as sensitive. Question and answer are
each printed on one line.

When any question is unanswered, the result is `not proven`, whatever it would have been,
including `nothing to verify`: `<k> triggered question(s) unanswered` is added to the reasons,
and the trailer says `not-proven`.

#### `slopdr harvest`

```bash
slopdr harvest [--repo <dir>] [--github] [--prs <n>] [--json]
```

Lists candidate corrections from history, sorted, with no timestamps. It never writes a rule
or a file; turning a candidate into a check is `/slop-dr:encode`'s job, approved by a person.

| Option | Meaning |
|---|---|
| `--repo <dir>` | The repository. Default: `.`. |
| `--github` | Also read resolved review threads through the GitHub CLI, `gh`, which must be logged in. For a person's machine only, never CI. |
| `--prs <n>` | How many merged pull requests to read, 1 to 100. Default: 50. Anything else is a usage error (exit 2). |
| `--json` | Print the same data as one JSON object, with sorted keys. |

**Reverts.** Over the last `revert_window` commits on `origin/HEAD` (else `HEAD`), the same
branch as the audit's revert rate, every commit whose message has a `This reverts commit <sha>`
line naming an ancestor of that commit (`git merge-base --is-ancestor`). A squash-merged pull
request whose body keeps the line for a commit squashed away, or for one on a side branch, is
not a revert of main-line work and is not listed; when a message has several such lines, the
first that names an ancestor counts:

```text
Reverts (last 200 commits)

revert 3f9c2a1b7d04 reverts 8e1d0c55a2b9: 2 files, answered: no
revert 91ab44e0c3d2 reverts 0c7f2e9d1a63: 1 files, answered: yes
area src/storage/: 2 reverted commits (0c7f2e9d1a63, 8e1d0c55a2b9)
```

| Line | Meaning |
|---|---|
| `Reverts (last <n> commits)` | The heading, with `revert_window`. |
| `revert <revert> reverts <reverted>: <k> files, answered: yes\|no` | One per revert, newest first, both shas as their first 12 hex digits. `<k>` counts the reverted commit's files. `answered` is `yes` when a ledger entry's `source_ref` holds a 7 to 40 hex prefix of either commit (see [the metric](audit-checks.md#metrics)). |
| `no reverts` | There are none in the window. |
| `area <dir>/: <k> reverted commits (<shas>)` | A directory (a file's parent; `.` for the root) holding files of two or more reverted commits, sorted by directory. |

A `Revert "..."` subject without a `This reverts commit` line is not listed here, though the
audit's revert rate counts it, so the two counts can differ.

**Review threads**, with `--github`. It runs `gh repo view --json nameWithOwner`, then one
`gh api graphql` query: the `--prs` merged pull requests most recently updated (GraphQL cannot
order them by merge time), the first 100 review threads of each, and each thread's first
comment.

```text
Review threads

thread #41 src/api/client.py
    Use app.http.client here, not requests.
thread #44 src/storage/db.py
    (comment withheld: sensitive component)
area src/api/: threads from 2 pull requests (#41, #47)
```

| Line | Meaning |
|---|---|
| `thread #<pr> <path>` | One per resolved thread, sorted by pull request number, then path. |
| the next lines, indented 4 spaces | The first comment's text, one line per line, only when the path belongs to a component marked `"sensitive": false`. Otherwise `(comment withheld: sensitive component)`, also for a path no component owns and for every path when there is no readable config. |
| `area <dir>/: threads from <k> pull requests (#a, #b)` | A directory with resolved threads from two or more pull requests. |
| `no resolved review threads` | There are none. |
| `review threads: not read (<reason>)` | `gh` failed: the reason is the first line of its error output, `gh exited <n>`, `gh: <error>` when it could not be run or timed out (after 120 seconds), or `unexpected gh output: <error class>`. The exit code is still 0. |

**`--json`** prints:

```json
{"window": 200,
 "reverts": [{"revert": "<sha>", "reverts": "<sha or prefix>", "files": ["..."], "answered": false}],
 "revert_areas": [{"dir": "src/storage", "commits": ["<sha>", "<sha>"]}],
 "threads": [{"pr": 41, "path": "src/api/client.py", "comment": "..."}],
 "thread_areas": [{"dir": "src/api", "pull_requests": [41, 47]}],
 "threads_error": null}
```

Shas are in full here. `threads` is `null` without `--github` or when `gh` failed, and a
withheld comment is `null`. `threads_error` holds the reason `gh` failed, else `null`.

#### `slopdr garden`

```bash
slopdr garden [--repo <dir>] [--json]
```

Reports what has decayed since the guardrails were set up. It changes nothing it reports on:
it runs the audit, which rewrites the audit's own files under `.slop-dr/` (`audit.md`,
`audit.json`, and `levels.json` when the levels changed), and reads the rest. It first loads
`.slop-dr/config.json` and, unlike `slopdr audit`, never drafts one.

The report is Markdown: a `# Slop Doctor garden` title, then seven sections in this order, each
a `## <name>` heading followed by its lines, or by `nothing to report` when it has none. Lines
hold ids, paths, counts, and fixed texts, never a source line or a tool's message; the one
exception is an instruction-file rule line, since that file is prose the team wrote for agents.

```text
# Slop Doctor garden

## Levels

- web layer 2: level 2, 5 of 5 -> level 1, 4 of 5

## Baselines

- ruff PLW1510: 34
  - tests/test_vendor.py: 5
  - slopdr/check.py: 3
  - tests/test_e2e.py: 3

## Maps

- .claude/skills/verify-web/references/checkout.md: 4 commits to its files since the map changed

## Ledger

nothing to report

## Instruction files

- 231 lines in 2 files, budget 200: over by 31
- CLAUDE.md:12: Never call fetch from components in web/src.

## Vendored scripts

- 0.8.0+1a2b3c4d, plugin 0.9.0+5e6f7a8b: stale: re-run slopdr vendor

## Observed

- review.codeowners: fail
- pattern test-skip-py: 3 found
```

| Section | Line | Meaning |
|---|---|---|
| Levels | `- <component> layer <n>: level <a>, <p> of <q> -> level <b>, <r> of <s>` | A layer whose level or counts differ between the [`levels.json`](configuration.md#other-files-in-slop-dr) committed at `HEAD` (left) and a fresh audit (right). `<p> of <q>` is passing of applicable checks. A level of `-` means none applies; a side shows `absent` when it does not have the component. For an honest kind whose layer 3 is only `l3.kind_set` and `l3.verify_in_ci` ([honest kinds](audit-checks.md#layer-3-verification-all-kinds)), the right side reads `tests run in CI`, `tests not run in CI`, or `tests in CI: could not tell`; `--json` adds `"tests"` with the result. Sorted by component, then layer. |
| | `- no committed levels.json at HEAD; commit the one the audit writes` | `HEAD` has no `.slop-dr/levels.json`, or it is not a JSON object. |
| Baselines | `- <tool> <rule>: <total>` | One per baseline file, largest total first, ties by tool and rule. |
| | `  - <path>: <count>` | Under each baseline, its three files with the most known violations, ties by path. |
| | `- baselines unreadable: <message>` | A baseline file is not valid JSON, has the wrong shape, or duplicates another's tool and rule; the message names the file. The audit cannot run then, so `## Levels` and `## Observed` each read `- not read: the audit cannot run until the baseline is fixed`. |
| Maps | `- <map>: <glob> matches no file` | A `paths` glob in a map file that matches no file in the repo. Only components whose `kind` has a component adapter (`ui`, `agent-pipeline`) have maps. |
| | `- <map>: <n> commits to its files since the map changed` | Commits after the map file's own last commit that touch a file its `paths` match. A map that was never committed has no drift. |
| Ledger | `- <entry id>: tool <tool> has no check entry in the config, so the ratchet never runs it; add one to ...` | The entry's `tool` matches no `checks` entry, so the ratchet does not run the check it recorded (a tool the team's own lint step runs, such as `lint-imports`, still needs an entry: a `generic` wrapper, see [`slopdr ledger add`](#ledger-tool-rule-and-source-line)). Entries for `suppressions` are skipped. |
| | `- <entry id>: source_ref <path>:<line> moved to line <n>; set it to <path>:<n>` | The entry recorded the text of the line its `source_ref` cites (`source_hash`); that line no longer holds it and line `<n>` of the same file does (the nearest one, when several do). The audit and garden already read the rule at its new line. |
| | `- <entry id>: source_ref <path>:<line>: no line of <path> holds the text it cited, ...` | No line of the file holds the recorded text: the rule was reworded or deleted. An entry without `source_hash` (recorded before 0.41.0) is never reported here and keeps its line as written. |
| | `- <entry id>: ast-grep rule <rule> has no rule file` | An `ast-grep` entry whose `rule` is the top-level `id:` of no `.yml` or `.yaml` file in the repo. |
| | `- <entry id>: trigger path <glob> matches no file` | A [triggered question](#triggered-questions) whose trigger glob matches no file, so it will never be asked. |
| Instruction files | `- <n> lines in <k> files, budget <b>` | The lines of every `CLAUDE.md`, `AGENTS.md` (in any case), and `REVIEW.md` in the repo, at any depth, of `.github/copilot-instructions.md`, `.cursorrules`, and `.windsurfrules`, of every file under `.claude/rules/` and `.cursor/rules/`, and of a markdown file one of those tells its reader to read or follow (`Read CONTRIBUTING.md first`; one level, never a README), against [`garden.instruction_line_budget`](configuration.md#garden) (default 200). `: over by <m>` is added when the total is above it. No line when there are no such files. |
| | `- <file>:<line>: <text>` | A line that reads as a rule: it holds `never`, `always`, `must`, `do not`, `don't`, or `avoid` as a word, in any case, or lists two or more bans as `no X, no Y` (`no Flask, no requests`), or is a sentence that starts ``No `x` `` or ``Only `<path>` ... may`` (or `can`, `should`). A wrapped list item is cited once, at its first line, its text read from there. Headings, lines inside fenced code blocks (opened by three backticks or `~~~`), and `REVIEW.md` bullets equal to a ledger entry's `correction` or `question` (ignoring case, spacing, and a final period: the ones encode wrote) are left out, and so is a line a ledger entry's `source_ref` cites (`AGENTS.md:8`: encode answered it). The text is stripped and cut to 120 characters at a word boundary, ending ` ...` where cut. These are candidates for `/slop-dr:encode`. |
| Vendored scripts | `- <found>, plugin <expected>: stale: re-run slopdr vendor` | `.slop-dr/bin/VERSION` differs from what this plugin's `slopdr vendor` would write: `<version>+<digest>`, the digest covering `check.py`, `verify.py`, and `tier.py`, so a script change without a version bump also reads as stale. Nothing is printed when it matches. |
| | `- not vendored (no .slop-dr/bin/VERSION); plugin <expected>` | The repo has no vendored scripts. |
| Observed | `- <id>: <result>` | A [review-process check](audit-checks.md#review-process-observed), with its result only. |
| | `- <component> <id>: <result>` | A component check marked observed. |
| | `- pattern <name>: <n> found` | An [observed suppression pattern](audit-checks.md#observed-suppression-patterns) of a stack in use, not one the config's `enforce_patterns` names, with how many lines match it outside `.slop-dr/`. |

Files are those git lists, tracked and untracked but not ignored, apart from those the config's
[`exclude`](configuration.md#top-level-keys) matches.

**`--json`** prints the same report as one JSON object, with sorted keys:

```json
{"levels": {"committed": true, "changes": [{"component": "web", "layer": 2,
            "before": {"level": 2, "progress": [5, 5]}, "after": {"level": 1, "progress": [4, 5]}}]},
 "baselines": [{"tool": "ruff", "rule": "PLW1510", "total": 34, "top": [{"path": "tests/test_vendor.py", "count": 5}]}],
 "maps": {"unmatched_globs": [{"map": "<map file>", "glob": "<glob>"}], "drifted": [{"map": "<map file>", "commits": 4}]},
 "ledger": [{"entry": "<id>", "problem": "no_check_entry", "tool": "<tool>"}],
 "instruction_files": {"files": 2, "lines": 231, "budget": 200,
                       "candidates": [{"file": "CLAUDE.md", "line": 12, "text": "<line>"}]},
 "vendored": {"found": "0.8.0+1a2b3c4d", "expected": "0.9.0+5e6f7a8b", "stale": true},
 "observed": [{"component": null, "id": "review.codeowners", "result": "fail"},
              {"pattern": "test-skip-py", "found": 3}]}
```

`levels` is `{"committed": false, "changes": []}` without a committed file, and `before` or
`after` is `null` for a side without the component. A ledger item's `problem` is
`no_check_entry` (with `tool`), `source_moved` and `source_gone` (with `ref`, `path` and `line`: the new line
for `source_moved`, the recorded one for `source_gone`), `rule_file_gone` (with `rule`), `rule_off` (with `tool` and
`rule`: a ruff or ESLint rule, or a golangci-lint linter, the entry records that the config of every
component it names no longer switches on), or `trigger_matches_nothing` (with `glob`). A malformed baseline gives `baselines` as `[{"error": "<message>"}]`, `levels` a
`"not_read": true`, and `observed` as `null`. `vendored`
has `"found": null` when the repo is not vendored. An observed check's `component` is `null`
for a repo-wide check.


| Exit code | Meaning |
|---|---|
| 0 | The report was printed, whatever it says; garden is advice. |
| 2 | A usage error, a `--repo` that is not a directory, or a `.slop-dr/config.json` that is missing or invalid (`slopdr: .slop-dr/config.json: <reason>`, on standard error). |

#### `slopdr scorecard`

```bash
slopdr scorecard --key <file> [--key <file> ...] [--json] [--list-unkeyed]
slopdr scorecard --write-key <file> --repo <dir>
```

For Slop Doctor's maintainers: scores the audit itself against answer keys, hand-checked
expected results for real repositories, kept outside any repo. See
[CONTRIBUTING](../CONTRIBUTING.md) for when to run it.

An answer key is a JSON file:

```json
{"version": 1, "repo": "/path/to/clone", "expected": {"web l2.linter_in_ci": "pass", "web l3.kind_set": "fail"}}
```

`version` must be 1. `repo` is the repository's path; a relative one is read from the key
file's directory, not the working directory. Each key in `expected` is `<component> <check id>`
(one space, no other whitespace), and each value is `pass` or `fail`. A key never holds
`unknown`: a check the audit [could not tell](audit-checks.md#could-not-tell) is keyed by hand
with what it really is. A [declared](audit-checks.md#declared) result is scored as the result
it shows, so a declared pass on a check keyed `fail` is a false pass. `--write-key` copies
declared results like any other, so check them by hand too.

| Option | Meaning |
|---|---|
| `--key <file>` | An answer key. Repeat it for several repositories. Every key is checked before any audit runs. |
| `--json` | Print the result as one JSON object, with sorted keys. |
| `--list-unkeyed` | Also list each check the audit reports that the key does not cover. |
| `--write-key <file>` | Instead of scoring, write a key for the one `--repo <dir>` holding the audit's current result for every check that is not `na` or `unknown`, with `repo` as an absolute path. It is a starting point: correct each result by hand before scoring with it. It refuses to overwrite an existing file. |
| `--repo <dir>` | The repository for `--write-key`, given exactly once, and only with it. |

For each key it runs the audit on the key's repository (which rewrites that repository's
`.slop-dr/` audit files, and drafts a config when it has none) and compares, per
`<component> <check id>`, every result that is not `na`, observed checks included:

```text
api: keyed 58, false passes 1, false fails 0, missing 1, unkeyed 3, unknown 1
  false pass: api l2.typechecker_in_ci
  missing: api l3.doctor_command
  unknown: api l2.linter_in_ci
total: keyed 58, false passes 1, false fails 0, missing 1, unkeyed 3, unknown 1
```

| Line | Meaning |
|---|---|
| `<name>: keyed <k>, false passes <a>, false fails <b>, missing <m>, unkeyed <u>, unknown <n>` | One per key, in the order given. `<name>` is the repository folder's name. |
| `  false pass: <component> <check id>` | The audit says `pass`, the key `fail`. |
| `  false fail: <component> <check id>` | The audit says `fail`, the key `pass`. |
| `  missing: <component> <check id>` | A keyed check the audit no longer reports, or now reports as `na`. |
| `  unknown: <component> <check id>` | A keyed check the audit reports as `unknown`. It counts as neither a false pass nor a false fail. |
| `  unkeyed: <component> <check id>` | With `--list-unkeyed` only: a check the audit reports that the key does not cover. |
| `total: keyed <k>, false passes <a>, false fails <b>, missing <m>, unkeyed <u>, unknown <n>` | The sums over every key. |

Under each repository line come its false passes, then false fails, then missing, then
unknown, then unkeyed checks, each group sorted. With `--write-key` it prints one line,
`<file>: <n> checks; correct each by hand before scoring`.

**`--json`** prints:

```json
{"repos": [{"name": "api", "keyed": 58, "false_passes": ["api l2.typechecker_in_ci"], "false_fails": [],
            "missing": ["api l3.doctor_command"], "unkeyed": ["..."], "unknown": ["api l2.linter_in_ci"]}],
 "total": {"keyed": 58, "false_passes": 1, "false_fails": 0, "missing": 1, "unkeyed": 3, "unknown": 1}}
```

Each repository holds the lists, always including `unkeyed`; `total` holds the counts.

| Exit code | Meaning |
|---|---|
| 0 | No false pass in total (or a key was written). |
| 1 | At least one false pass, so it can gate a release. |
| 2 | A usage error (no `--key`; `--write-key` without exactly one `--repo`, or with `--key`; `--repo` without `--write-key`), or a bad key or failed audit, printed on standard error as `slopdr scorecard: <path>: <reason>`, where `<path>` is the key file, or with `--write-key` the repository or the file to write. The reasons for a key: `cannot read`, `not valid JSON`, `version must be 1`, `repo must be a path`, `repo is not a directory`, `expected must be an object`, `<key>: key must be '<component> <check id>'`, `<key>: expected pass or fail`, and `audit failed: <config error>`. For `--write-key`: `not a directory`, a config error, `exists; not overwritten`, or `cannot write (<reason>)`. |

### `check.py`

```bash
python3 .slop-dr/bin/check.py check [--base-ref <ref>]
python3 .slop-dr/bin/check.py baseline --tool <tool> [--rule <rule>]
python3 .slop-dr/bin/check.py tighten
```

Every command also takes `--repo <dir>` (default: two levels above the script, which is the
repo the script is vendored into), `--normalizers-dir`, and `--suppressions-file` (defaults:
beside the script). CI uses `--repo` to run the base branch's copy against the change.

| Command | What it does |
|---|---|
| `check` | Runs every entry in `checks` plus the suppression scan, and compares the counts with the baselines. With `--base-ref`, also fails when a baseline's total grew since that git ref, and reports [guardrail changes](#guardrail-changes) since it. |
| `baseline --tool <tool>` | Records the tool's current violations as its baselines. Use `--tool suppressions` for suppression comments. `--rule` limits it to one rule. A rule with no violations has its baseline file removed. |
| `tighten` | Lowers every baseline to the current count and removes baselines that reached zero. It never raises one. It prints a line per file it changed, then `slop-dr: <n> baselines lowered`, or `slop-dr: nothing to tighten (no baseline is above its current count)`. |

| Exit code | Meaning |
|---|---|
| 0 | No new violations outside observed patterns, no baseline grew, and no guardrail change under `"guardrail_changes": "enforce"`. `OBSERVED` lines, and `GUARDRAIL CHANGED` lines in observe mode, may still be printed; the last line is then `slop-dr: no new violations (<n> known)`. |
| 1 | A rule that is not observed exceeded its baseline, a baseline grew (an observed rule's too), or the guardrail changed while the base ref's config says `"enforce"`. The output names the rule, each path with the line numbers of the rule's violations in it, and the rule's own sentence from the ledger. |
| 2 | The config is not one `check.py` can read (not an object; `components` not a list of objects with a string `name`, list `paths` and boolean `sensitive`; `exclude` or `checks` not a list; a check entry without string `tool`, `format`, `command`, `cwd`), a tool could not be run, its output could not be read, a config or baseline file is malformed (including the base ref's `config.json`), or the base ref does not exist. This is never treated as a pass. A baseline file is malformed when it is not valid JSON, lacks a string `tool` and `rule`, an integer `total` or a `paths` object, has a count below 0, or has a `total` that is not the sum of its `paths`; the message names the file. Baselines at the base ref are held only to the first two of these, so a change can repair a hand-edited one. |

The output comes in this order: `NEW VIOLATIONS` blocks, `OBSERVED` blocks, `BASELINE GREW`
lines, `GUARDRAIL CHANGED` lines, the observe note, and the success line when the exit code is 0.

Notes:

- **What a failure prints.**

  ```text
  NEW VIOLATIONS ruff TID251: 3 now, baseline 2
    api/client.py: 2 (baseline 1), lines 14, 88
    rule: HTTP calls go through app.http.client, never requests directly.
  ```

  For a file owned by a component with `"sensitive": false`, the line numbers are followed by a
  colon and the tool's message for the first of them: `lines 14, 88: <message>`.
  The `rule:` line is the `correction` sentence of the ledger entry for that tool and rule. It
  is printed for every component, because a person wrote and committed it. Baselines count per
  file, so the lines listed are all of the rule's violations in that file, old and new.
- **Sensitive output.** The tool's own message is shown only when the file belongs to a
  component with `"sensitive": false`. For any other file only the line numbers are shown. A tool's
  error output is withheld unless every component is non-sensitive, and the line then says how
  to re-run the command locally. A suppression comment's source line is never printed.
- A tool that exits non-zero and reports no violations is treated as a failure, not as "clean".
- When the shell says the command's program does not exist (exit 127), the failure names it
  instead of withholding the output: `slop-dr: tool failure: <tool>: '<program>' was not found
  on PATH (command '<command>' exited 127); install it where the check runs (in CI: the
  workflow's install steps)`. Only the program name is taken from the shell's message.
  `verify.py` names it the same way in a step's detail: `'<program>' was not found on PATH
  (command exited 127); install it where verify.py runs (in CI: the workflow's install steps)`.
- Violations and suppression comments in files under any `.slop-dr/` folder, a nested one
  included, are ignored, so the vendored scripts and deliberately bad rule fixtures are never
  counted.
- Violations and suppression comments in files the config's
  [`exclude`](configuration.md#top-level-keys) matches are ignored too, in `check`, `baseline`,
  and `tighten`. A malformed `exclude` in the working tree is a config error (exit 2); at the
  base ref it counts as none, the stricter reading.
- `--base-ref` needs that ref to exist locally. In GitHub Actions, check out with
  `fetch-depth: 0`, as the workflow template does. After a force-push the previous commit may
  no longer exist, and the check then exits 2. The all-zero SHA that GitHub gives for the first
  push of a branch is accepted: the growth comparison is skipped with a note.
- **Observed patterns.** A suppression pattern with `"observed": true` (the test skip, focus,
  and retry patterns; see [audit checks](audit-checks.md#observed-suppression-patterns)) is
  scanned and compared with its baseline like any other, but a rise is printed as

  ```text
  OBSERVED suppressions test-skip-py: 2 now, baseline 0
    tests/test_api.py: 2 (baseline 0), lines 14, 30
  ```

  with no message and no ledger sentence, and it never fails the check. `check.py baseline
  --tool suppressions --rule test-skip-py` records one, which silences the lines until the count
  rises again; after that its baseline may not grow, as for any rule.
  To make such a pattern fail the check like the others, name it in the config's
  [`enforce_patterns`](configuration.md#top-level-keys); its new hits are then `NEW VIOLATIONS`.

#### Guardrail changes

With `--base-ref`, `check` compares the guardrail at that ref with the working tree and prints
one line per change that can weaken it, sorted. Rule files are compared with the committed `HEAD`
as well, and a change in either counts: the CI workflow restores the base's `.slop-dr/checkers/`
and `.slop-dr/rules/` into the working tree before the ratchet runs, so the working tree alone
would show the base's copies.

| Line | When |
|---|---|
| `GUARDRAIL CHANGED check entry removed: tool=<tool> cwd=<cwd>` | A `checks` entry, keyed by `tool` and `cwd`, is gone. |
| `GUARDRAIL CHANGED check entry changed: tool=<tool> cwd=<cwd> (<keys>)` | Its `command`, `format`, or `paths` differ; the keys are named, never the command text. A missing `paths` counts as `["*"]`. |
| `GUARDRAIL CHANGED suppression pattern removed: <name>` | A pattern in `suppressions.json` is gone. A deleted file counts as every pattern removed. |
| `GUARDRAIL CHANGED suppression pattern changed: <name> (<keys>)` | Its `regex` or `globs` differ, or it became `observed` (turning `observed` off is not reported). |
| `GUARDRAIL CHANGED bin file added: <path>`, `... removed: <path>`, `... changed: <path>` | A file under `.slop-dr/bin/` other than `suppressions.json` differs by content. Files under `__pycache__/` are ignored on both sides, and `check.py` writes no bytecode. When the base has no `.slop-dr/bin/` at all (the pull request that adopts the ratchet), one line says so: `bin file added: .slop-dr/bin/ (<n> files; the base had none)`. |
| `GUARDRAIL CHANGED workflow changed: <path>`, `... removed: <path>` | A vendored workflow, `.github/workflows/slop-dr.yml` or `.github/workflows/slop-dr-tier.yml`, differs or is gone. Adding one prints nothing. |
| `GUARDRAIL CHANGED rule file changed: <path>`, `... removed: <path>` | A rule file at the base ref differs by content or is gone. Rule files are every file under `.slop-dr/checkers/` (custom checker scripts) and `.slop-dr/rules/` (ast-grep rules), every file under a `ruleDirs` folder of the `sgconfig.yml` an `ast_grep` entry finds at the base, and every file the base ref tracks that a `checks` entry's `command` in the **base** config names: the command is split into words as a shell would (by whitespace when its quoting is unbalanced), and each word is looked up relative to the entry's `cwd`, then the repo root. Files under `.slop-dr/bin/`, the vendored workflows, the suppression file, and directories are left out, and a file two rules name prints once. Adding one prints nothing. |
| `GUARDRAIL CHANGED tool config added: <path>`, `... removed: <path>`, `... changed: <path>`, each with ` [<section>]` for a shared file | A config file the tool of a **base** `checks` entry reads by default, looked for in the entry's `cwd` and every folder above it up to the repo root, by `format`: `ruff`: `ruff.toml`, `.ruff.toml`, `pyproject.toml [tool.ruff]`; `mypy`: `mypy.ini`, `.mypy.ini`, `pyproject.toml [tool.mypy]`, `setup.cfg [mypy]` (with the `[mypy-<module>]` sections); `pyright`: `pyrightconfig.json`, `pyproject.toml [tool.pyright]`; `eslint`: `eslint.config.{js,mjs,cjs,ts,mts,cts}`, `.eslintrc` and `.eslintrc.{js,cjs,json,yaml,yml}`, `package.json [eslintConfig]`; `tsc`: `tsconfig.json`; `golangci`: `.golangci.{yml,yaml,toml,json}`; `ast_grep`: `sgconfig.yml`, `sgconfig.yaml` (comment lines and blank lines ignored). A `generic` entry whose `tool` or `command` names clippy watches `Cargo.toml [lints]`, `Cargo.toml [workspace.lints]`, `clippy.toml`, `.clippy.toml`, `.cargo/config.toml` and `.cargo/config`. In a shared file only the tool's section is compared, so an unrelated edit to `pyproject.toml` or a version bump in `Cargo.toml` prints nothing; a file that does not parse is compared whole. A changed line ends with ` (no longer names <rules>)` when the file named a rule of a base ledger entry and no longer does (the rule's last part, `unwrap_used` for `clippy::unwrap_used`, counts as naming it), which tells a deleted rule from an ordinary edit. Every change is reported, a tightening too: whether a config change weakens a rule cannot be told reliably, so a person reads it. A file a check command names is a rule file instead and prints once. |
| `GUARDRAIL CHANGED component no longer sensitive: <name>` | A component that was sensitive at the base (or had no `sensitive` key) is now `"sensitive": false`. |
| `GUARDRAIL CHANGED enforced pattern dropped: <name>` | A name in the base config's [`enforce_patterns`](configuration.md#top-level-keys) is gone, so that pattern's hits stop failing the check. |
| `GUARDRAIL CHANGED exclude widened: <globs>` | The config's [`exclude`](configuration.md#top-level-keys) has globs the base's lacks; the new ones are listed, sorted and comma-separated. Removing globs prints nothing. |

Adding a check entry, a pattern, or a component prints nothing, and so does the all-zero SHA or
a base ref with no `.slop-dr/config.json` (first adoption).

What is not guarded: a file a tool config pulls in (ruff's `extend`, a tsconfig's `extends`, a
module an `eslint.config.js` imports, a shared config package), a config the tool finds outside
the repository (a user-level ruff or mypy config), a check entry with the `generic` format other
than clippy (only the files its command names are guarded), a rule turned off in the CI workflow or a script it
runs rather than in the check's command, and a tool or plugin upgrade that changes what a rule
finds. A suppression comment is counted by the suppression scan, not here. The patterns compared are those of
the `--suppressions-file` when it is inside the repo; when the script runs from outside the
repo, as CI's base copy does, the repo's own `.slop-dr/bin/suppressions.json` is compared.

The mode comes from `guardrail_changes` in the **base ref's** config (see
[configuration](configuration.md#top-level-keys)). In `observe`, the default, the lines are
followed by

```text
slop-dr: note: guardrail changes are observed, not enforced (set "guardrail_changes": "enforce" to fail on them)
```

and the exit code is unchanged. In `enforce` the check exits 1 and ends with

```text
slop-dr: failing: the base's config enforces guardrail changes ("guardrail_changes": "enforce"). If the change is intended, a person reviews the lines above and merges it over this check. Switching "guardrail_changes" to "observe" is itself reported here, so it needs the same review
```

Every reported change fails in `enforce`, a tightening or a harmless edit too, since the script
cannot tell which a config edit is. An intended change lands the way that line says: a person
who has read the `GUARDRAIL CHANGED` lines merges it over the failed check (where the check is
required, someone allowed to bypass it does). Switching the setting to `observe` is reported as
`GUARDRAIL CHANGED guardrail_changes switched from enforce to observe` and fails the same way,
so no pull request can turn enforcement off unseen.

With any `GUARDRAIL CHANGED` line, a rule that now finds fewer violations than its baseline in
files the change leaves alone is named, since a rule switched off in its config finds nothing
and its baseline then counts nothing:
`slop-dr: note: <tool> <rule> finds <n> where its baseline has <m>, in files this change leaves alone: a changed config may have switched the rule off`.

### `verify.py`

```bash
python3 .slop-dr/bin/verify.py doctor [--component <name>] [--evidence <dir>]
python3 .slop-dr/bin/verify.py ci     [--component <name>] [--evidence <dir>]
python3 .slop-dr/bin/verify.py live   [--component <name>] [--set committed|local] [--runs <n>] [--evidence <dir>]
python3 .slop-dr/bin/verify.py measure --component <name> [--runs <n>]
python3 .slop-dr/bin/verify.py record-sabotage --component <name> --mutation "<text>" (--caught | --missed)
```

| Command | What it does |
|---|---|
| `doctor` | Runs each component's `doctor` command. |
| `ci` | Runs each component's `verify` command. For agent pipelines it also checks the committed index is current and replays every committed case. Makes no model calls. |
| `live` | Runs agent pipeline cases against live models, `verify.live_runs` times each by default. `--set local` runs the local set. |
| `measure` | Measures stability and replay agreement for one agent pipeline (5 live runs per case by default, minimum 2) and writes `measured.json`. |
| `record-sabotage` | Records whether the suite caught one deliberate break. |

`--component` can be repeated. `--evidence <dir>` writes the results as JSON into that folder:
`verify-doctor.json` for `doctor`, `verify.json` for `ci`, and `verify-live.json` for `live`.
Each result's `cases` list has one record per case, the same for every kind, which `slopdr prove
summary` reads: `id`, `judge`, `runs`, `passed` and `failures`. A scripted CLI case is one
`structural` run whose `failures` are the parts that differ (`could_not_start` when the program
did not start), with its `status` as well.

Each step prints one line, `<status> <component> <step>`, where the status is `pass`, `fail`,
`error`, or `skipped`.

| Exit code | Meaning |
|---|---|
| 0 | Every step passed, or there was nothing to verify. |
| 1 | A step failed. |
| 2 | A command could not be run, or a config or index file is malformed. |

For a sensitive component, the output of a failing command is withheld and the line shows how
to re-run it locally.

### `tier.py`

```bash
python3 .slop-dr/bin/tier.py --base-ref <ref> [--repo <dir>] [--head-ref <ref>] [--reviews-file <file> | --github]
```

Says how many people a change needs, 1 or 2, and why. No model is involved: it reads only git
and, with `--github`, the pull request's reviews.

| Option | Meaning |
|---|---|
| `--base-ref <ref>` | Required. The branch the change merges into, such as `origin/main`. It must exist locally. |
| `--repo <dir>` | The repository. Default: two levels above the script. CI passes it because it runs the base branch's copy from outside the repo. |
| `--head-ref <ref>` | The change's head commit. Default: `HEAD`. |
| `--reviews-file <file>` | A JSON list of reviews in the shape GitHub's "list reviews for a pull request" endpoint returns. |
| `--github` | Fetch the reviews from GitHub, inside GitHub Actions (see below). |

`--reviews-file` and `--github` cannot be used together. With neither, approvals are not
counted.

**What it judges.** The changed paths are those of `git diff --no-renames <merge-base> <head>`,
so a rename counts as both names. Everything that decides the tier is read from the
**base ref**: the [`tier` settings](configuration.md#tier), `revert_window`, and the
components (their paths and `sensitive` flags) come from the base ref's `.slop-dr/config.json`,
so a change that edits the config does not change its own tier. The levels come from the base
ref's [`.slop-dr/levels.json`](configuration.md#other-files-in-slop-dr), so a change cannot
raise its own levels either. Only when the base ref has no
config at all (first adoption) is the head's config used; with neither, the defaults apply and
there are no components.

| Rule | Effect |
|---|---|
| Any change | Tier 1. |
| A changed path matches a glob in `tier.two_person` | Tier 2. |
| A touched component's revert rate is above `tier.revert_threshold` (the circuit breaker) | One more, at most 2. |
| A changed path is under `.github/workflows/` or `.slop-dr/`, or matches `tier.always_person` | Blocks `would be 0`. |
| A changed path is one the ratchet reports as a [guardrail change](#guardrail-changes) elsewhere: a rule file a base check names, or a check tool's config whose part that tool reads changed | Blocks `would be 0`. |
| A changed path belongs to a sensitive component | Blocks `would be 0`. |
| The head commit has no fresh `proven` trailer | Blocks `would be 0`. |
| A touched component has a layer below `tier.min_level` in the base ref's `levels.json` | Blocks `would be 0`. |
| A touched component is not in the base ref's `levels.json`, or the base has none | Blocks `would be 0`. |

A path belongs to the component whose longest glob matches it, as in the ratchet; a path no
component owns belongs to none. The revert rate of a component is computed over the last
`revert_window` commits on the base ref: of the commits there that touch the component, the
share that a newer commit in the same window reverts (a message line `This reverts commit
<sha>`, matched by prefix, that names an ancestor of the reverting commit, as in
[harvest](#slopdr-harvest)). A rate equal to the threshold does not raise the tier. For the
levels, a layer whose level is `null` is ignored; any other level that is not an integer counts
as unknown, as does a `levels.json` that is not valid JSON. Levels never change the tier number. A trailer is
fresh when the head commit's message has a `Slop-Dr-Verified:` line (the last one counts) whose
result is `proven` and whose `tree=` equals `git rev-parse <head>^{tree}`; see
[the trailer](verification.md#the-commit-trailer).

There is no tier 0 yet. When nothing blocks it, the output says `would be 0: yes` so a team
can see how often a change would need no person; the tier is still 1.

**Output.** Four kinds of line, in this order:

```text
slop-dr tier: 2 (observe)
reason: any change needs one person
reason: two-person path: migrations/0042_users.sql
would be 0: no (no fresh proven trailer, two-person path (migrations/0042_users.sql))
approvals: 1 of 2 on 3f9c2a1b7d04
```

| Line | Values |
|---|---|
| `slop-dr tier: <n> (<mode>)` | The tier, and the mode: `observe` or `enforce`. In `off` mode the whole output is `slop-dr tier: off`. |
| `reason: <reason>` | One line per reason that sets the tier, sorted: `any change needs one person`; `two-person path: <paths>`; `revert rate <rate> above <threshold> for <component>`, one per component. At most five paths are listed, then `and <k> more`. |
| `would be 0: yes` or `would be 0: no (<blockers>)` | The blockers, sorted by category and comma-separated, from this fixed list: `always-person path`, `component below level <n>` (with `tier.min_level` as `<n>`), `guardrail change`, `levels unknown`, `no fresh proven trailer`, `revert rate`, `sensitive component`, `two-person path`, `workflow or .slop-dr path`. Each but `no fresh proven trailer` names what triggered it, as `<category> (a, b, c)`: the paths for `always-person path`, `guardrail change`, `two-person path`, and `workflow or .slop-dr path`, the component names for the others. At most three are named, sorted, then `and <k> more`, as in `sensitive component (api, billing, core and 2 more)`. |
| `approvals: <k> of <n> on <head>` | The approvals counted on the head commit (its first 12 hex digits), against the tier. |
| `approvals: not counted` | Neither `--reviews-file` nor `--github` was given. |
| `approvals: not counted (<why>)` | `--github` could not count them. `<why>` is one of `no GITHUB_EVENT_PATH`, `no GITHUB_REPOSITORY`, `no GITHUB_TOKEN`, `no pull request in event (<error class>)`, `event head is not the head ref`, `HTTP <status>`, `next page off the API URL`, `response is not a list`, `reviews must be a JSON list of review objects`, or the class name of a network or decoding error, such as `URLError` or `JSONDecodeError`. |

The output names paths, component names, the head commit, and numbers only; it never prints a
review's text, a pull request's title or body, the token, or a response body. When the
environment variable `GITHUB_STEP_SUMMARY` is set, the same lines are appended to that file as
one fenced code block, which GitHub shows as the job summary.

**Counting approvals.** Reviews are sorted by `submitted_at`, then `id`. For each reviewer
(`user.login`) the latest review whose state is `APPROVED`, `CHANGES_REQUESTED`, or
`DISMISSED` is kept; comment-only reviews change nothing. That review counts as an approval
when it is `APPROVED`, its `commit_id` is the head commit, and the reviewer's `user.type` is
`User`, so a bot never counts and an approval of an earlier commit does not carry over a push.

**`--github`.** Reads the pull request's number and head commit from the event file named by
`GITHUB_EVENT_PATH` (`pull_request.number`, `pull_request.head.sha`), the repository from
`GITHUB_REPOSITORY`, and the token from `GITHUB_TOKEN`. When the event's head is not the
`--head-ref` commit, nothing is counted. It then reads
`<GITHUB_API_URL>/repos/<repo>/pulls/<n>/reviews?per_page=100` (`GITHUB_API_URL` defaults to
`https://api.github.com`), following `Link: rel="next"` pages, with a 20-second timeout. The
token is sent only to the API URL: a next page elsewhere is refused, and a redirect is not
followed but reported as `not counted (HTTP 30x)`. The token needs `pull-requests: read`.

| Exit code | Meaning |
|---|---|
| 0 | Mode `off` or `observe`, whatever the tier and approvals; or mode `enforce` and the approvals counted are at least the tier. |
| 1 | Mode `enforce` and fewer approvals than the tier, or approvals not counted. |
| 2 | A usage error (reported by the argument parser as `tier.py: error: ...`); a ref that does not exist (`slop-dr tier: error: ref '<ref>' not found; fetch it before running the tier`); a git error; a judging config that is not valid JSON or holds an invalid `tier` setting (`tier.min_level` included) or `revert_window`; or a `--reviews-file` that cannot be read or is not a list of review objects. Except for a usage error, the message goes to standard error as `slop-dr tier: error: <what>`, and nothing goes to standard output or the job summary. |

## The CI workflow

`slopdr vendor` creates this workflow when the repo has no `.github/workflows/slop-dr.yml`:

```yaml
# slop-dr: managed 0123456789ab
name: slop-dr
on:
  pull_request:
  push:
    branches: ["main"]
permissions:
  contents: read
jobs:
  slop-dr:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
        with:
          fetch-depth: 0
      - uses: actions/setup-python@v7
        with:
          python-version: "3.11"
      # slop-dr: your steps (kept on upgrade)
      - run: pip install uv  # slop-dr: drafted, check it
      - run: uv sync --frozen  # slop-dr: drafted, check it
      # slop-dr: end of your steps
      # The base branch's copy of .slop-dr/bin/ judges the change, so a change cannot loosen its own judge.
      # On first adoption the base has no copy, and the change's own copy runs.
      # The base's custom checkers and ast-grep rules are restored too; files the change adds stay.
      - run: |
          if git cat-file -e "$BASE_REF:.slop-dr/bin/check.py" 2>/dev/null; then
            for p in .slop-dr/checkers .slop-dr/rules; do
              if git cat-file -e "$BASE_REF:$p" 2>/dev/null; then git checkout "$BASE_REF" -- "$p"; fi
            done
            git archive "$BASE_REF" .slop-dr/bin | tar -x -C "$RUNNER_TEMP"
            cd "$RUNNER_TEMP"
          fi
          python3 .slop-dr/bin/check.py check --base-ref "$BASE_REF" --repo "$GITHUB_WORKSPACE"
        env:
          # On a pull request the base branch; on a push the commit before it.
          BASE_REF: ${{ github.event_name == 'pull_request' && format('origin/{0}', github.base_ref) || github.event.before }}
      - run: python3 .slop-dr/bin/verify.py ci
```

It runs on pull requests and on pushes to the default branch, so a repo that pushes straight
to its branch is checked too.

The ratchet step runs the **base ref's** `.slop-dr/bin/` (its `check.py`, normalizers, and
suppression patterns), extracted into `$RUNNER_TEMP`, against the change's checkout. A pull
request that edits `check.py` or deletes a pattern is therefore still judged by the old ones,
and the edit itself shows as a `GUARDRAIL CHANGED` line. Before that, the step restores
`.slop-dr/checkers` and `.slop-dr/rules` from the base ref, each when the base has it
(`git checkout "$BASE_REF" -- <path>`), so the base's custom checkers and ast-grep rules judge
the change; files the change adds there stay as they are. Other files a check command names,
such as `tools/lint_x.py`, are not restored: an edit to one is reported as a `rule file
changed` line, but the change's copy runs. When the base has no
`.slop-dr/bin/check.py` (first adoption, or the all-zero SHA of a first push), the change's
own copy of everything runs. The `verify.py ci` step runs the change's own copy.

Your dependency installs go between `# slop-dr: your steps (kept on upgrade)` and
`# slop-dr: end of your steps`: the steps that install your lint tools and whatever your
`verify` commands need, with versions pinned. If you would sooner add the two `run` steps to a
workflow you already have, that works equally well; the audit looks for the commands, not the
file name.

### Drafted install steps

When vendor creates `slop-dr.yml`, it fills the "your steps" block from what the repo has, each
line ending `# slop-dr: drafted, check it`. With nothing to draft, the block holds the template's
one-line placeholder comment instead. Per folder, from the files git lists (folders named
`node_modules`, `.venv`, `venv`, `vendor`, `third_party`, `fixtures`, `testdata`, or
`__fixtures__`, and paths the config's [`exclude`](configuration.md#top-level-keys) matches, are
skipped):

| Found | Drafted |
|---|---|
| `uv.lock` | `pip install uv`, `uv sync --frozen` |
| else `poetry.lock` | `pipx install poetry`, `poetry install` |
| else a `pyproject.toml` with a `dev` optional-dependencies group | `pip install -e ".[dev]"` |
| each `requirements*.txt` | `pip install -r <file>` |
| `package-lock.json`, else `pnpm-lock.yaml`, else `yarn.lock`, when a `checks` command or a component's command starts with `npx`, `npm`, `pnpm`, `yarn`, `bun`, `bunx` or `node` | one `actions/setup-node` for the whole workflow, with the `node-version` (or `node-version-file`) the repo's other workflows use most, else `node-version-file: .nvmrc` or `.node-version` when one exists, else `node-version: lts/*`; then `npm ci`, or `corepack enable` and `pnpm install --frozen-lockfile`, or `corepack enable` and `yarn install --immutable` |
| after a Node install, each one-line `run:` build step of the other workflows (`npm run build ...`, `pnpm build`, `yarn build`, `bun run build`) | that step, without its `working-directory` |
| a `checks` entry for `ruff`, `mypy`, or `pyright` that none of the drafted files names | `pip install <tool>==<version>`, the version an exact `<tool>==` pin in those files or the other workflows names, else the one on this machine (`<tool> --version`), else a TODO line |
| a root `go.mod`, or a `checks` command that runs `go` or `golangci-lint` | `actions/setup-go` with the `go-version` (or `go-version-file`) the other workflows use most, else `go-version-file: go.mod` when the root has one, else a TODO line |
| a `checks` command that runs `golangci-lint` (after any `NAME=value` prefix) | the prebuilt binary, installed the way the other workflows install it: `golangci/golangci-lint-action` (v6 or later) at their version, with `install-only: true` and `version: v<version>` (the v2 version they name, a `go install ...@v2...` line or the action's `version:`, else the one on this machine), or their one-line `run:` of golangci-lint's `install.sh`; else a TODO line naming both. Never `go install`, which builds it from source on every run and may need a newer Go than `go.mod` names |
| a `checks` entry for `ast-grep` that none of the drafted files names (`ast-grep-cli` in a requirements file, `pyproject.toml` or a lockfile, or `@ast-grep/cli`) | `pip install ast-grep-cli==<version>`, the version an exact `ast-grep-cli==` pin in those files or the other workflows names, else the one on this machine (`ast-grep --version`), else a TODO line. No note for an existing workflow that installs such a file. |
| a `checks` entry whose command starts with `npx`, `npm`, `pnpm`, `yarn`, `bun`, `bunx` or `node`, and no Node lockfile | a TODO line |
| a `checks` entry whose command starts with anything but those, `python`, `python3`, `cargo`, `go` or `golangci-lint` (for example a bare `eslint`, which is not on PATH after `npm ci`) | a TODO line |

A file in a subfolder gets `working-directory: "<folder>"`. A `pyproject.toml` counts as naming a
tool only when its `.[dev]` install was drafted. A TODO line is a comment, `# slop-dr: TODO <what to
fill in>`, left where the step goes, and vendor prints a note for each until it is deleted. Vendor
drafts from the `checks` that exist when it creates the workflow, so add the check entries first.
For an entry added later it never rewrites your block; it prints
`note: .github/workflows/slop-dr.yml installs nothing for <tool>, which a check entry runs; add to its "your steps" block (drafted, check it):`
followed by the drafted lines, for `ruff`, `mypy`, `pyright`, `ast-grep` and `golangci-lint`
entries whose tool the workflow's lines never name. These are guesses: check each, and the versions.

### Upgrading the workflows

Both vendored workflows start with a stamp, `# slop-dr: managed <12 hex>`: a hash of every line
except the stamp and the lines inside the "your steps" block, with the versions on `uses:`
lines left out. On each run, vendor:

- writes a workflow that does not exist;
- rewrites one whose content still matches its stamp from the current template, keeping the
  lines in its "your steps" block, its push branch, its runner, and the versions on its
  `uses:` lines (so a Dependabot bump is not an edit);
- leaves alone one with no stamp, or whose stamp no longer matches. For one with no stamp it
  prints `<path> has no "# slop-dr: managed" line, so vendor never upgrades it; to let it, copy
  out the lines you added or changed, delete <path>, run `slopdr vendor` again, and put them
  back`. For an edited one it prints `<path> was edited outside its "your steps" block, so vendor
  left it alone, and this version's template for it has changed; to take the change, ...` with
  the same steps, and only when the template did change since the workflow was written: an edit
  to a workflow whose template is the same draws no note.

A workflow vendored before 0.10.0 has no stamp, so it is never upgraded. To migrate, keep a
copy of any steps you added, delete the workflow, run `slopdr vendor` again, and put your steps
in the new "your steps" block. See [upgrading](getting-started.md#upgrading).

## The tier workflow

`slopdr vendor` creates this workflow when the repo has no
`.github/workflows/slop-dr-tier.yml`, with the same runner as the main workflow:

```yaml
# slop-dr: managed 0123456789ab
name: slop-dr-tier
on:
  pull_request:
  pull_request_review:
    types: [submitted, dismissed]
permissions:
  contents: read
  pull-requests: read
jobs:
  slop-dr-tier:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
        with:
          fetch-depth: 0
      - uses: actions/setup-python@v7
        with:
          python-version: "3.11"
      # slop-dr: your steps (kept on upgrade)
      # slop-dr: end of your steps
      # Both events check out the pull request's merge commit, so the head commit is named explicitly; it may be
      # missing from the clone when the merge ref is stale.
      # The base branch's copy of .slop-dr/bin/ judges the change, so a change cannot lower its own tier.
      # On first adoption the base has no copy, and the change's own copy runs.
      - run: |
          git cat-file -e "$HEAD_SHA^{commit}" 2>/dev/null || git fetch --no-tags origin "$HEAD_SHA"
          if git cat-file -e "$BASE_REF:.slop-dr/bin/tier.py" 2>/dev/null; then
            git archive "$BASE_REF" .slop-dr/bin | tar -x -C "$RUNNER_TEMP"
            cd "$RUNNER_TEMP"
          fi
          python3 .slop-dr/bin/tier.py --base-ref "$BASE_REF" --head-ref "$HEAD_SHA" --repo "$GITHUB_WORKSPACE" --github
        env:
          # The base_ref context is empty on pull_request_review; both events' payloads carry the pull request.
          BASE_REF: origin/${{ github.event.pull_request.base.ref }}
          HEAD_SHA: ${{ github.event.pull_request.head.sha }}
          GITHUB_TOKEN: ${{ github.token }}
```

It runs on every pull request event and again when a review is submitted or dismissed, so the
newest run counts the latest approvals. The token is limited to `contents: read`, for the checkout,
and `pull-requests: read`, which the reviews endpoint needs.

GitHub checks out the pull request's merge commit for both events, so the step passes the
pull request's head commit as `--head-ref` and fetches it when the clone lacks it. The base is
`origin/<base branch>` from the event payload, because `github.base_ref` is empty on
`pull_request_review`. As in the ratchet step, the base branch's copy of `.slop-dr/bin/` runs
when it has a `tier.py`, so a change cannot edit the script that judges it. When it has none
(first adoption, including the first pull request after a repo already using Slop Doctor
re-vendors to 0.7.0), the change's own copy runs. The settings come from the base ref's config
either way (see [`tier.py`](#tierpy)).

In `observe` mode, the default, the job always passes and the tier is read in the log or the job
summary. In `enforce` mode the job fails while the head commit has fewer approvals than the
tier; it is a gate only when branch protection or a ruleset requires the `slop-dr-tier` check.
Without that, a failing check is advisory.

`slopdr vendor` upgrades this file as it does the main workflow (see
[upgrading the workflows](#upgrading-the-workflows)); its "your steps" block starts empty. The
ratchet reports a change to it, or its removal, as a [guardrail change](#guardrail-changes).
