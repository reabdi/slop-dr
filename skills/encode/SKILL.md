---
name: encode
description: Turns one human correction of an agent (typed in, or taken from a PR review comment, a revert commit, or a line in CLAUDE.md or AGENTS.md) into the strongest deterministic check that fits, with old violations fixed or baselined, CI enforcing it, the prose rule kept or removed, and a ledger entry written. Use when someone wants a review comment or rules-file instruction to become an enforced check, or when an audit gap points at /slop-dr:encode.
---

# Slop Doctor encode

A correction written as prose in a rules file is easy for an agent to miss and cannot be
enforced. A check in the repo's own lint config, type system, or CI keeps working for every
teammate and every agent, with or without this plugin. Your job is to turn exactly one correction
into such a check, prove it works, keep CI green on existing code, and record what you did.

Do one correction per run. Each rule gets its own fixtures, baseline, and ledger entry, and the
person needs to be able to review it as a single change. If they bring several, pick one with
them and leave the rest for later runs.

Never add a suppression comment (`# noqa`, `eslint-disable`, `@ts-ignore`, `# type: ignore`,
`ast-grep-ignore`, and similar) to make a rule pass. Slop Doctor counts suppression comments and
CI fails when the count grows; more to the point, a suppression hides exactly the mistake the rule
exists to catch. The baseline is the only sanctioned exemption.

Wherever this skill has you fix something and run it again (the rule's proof in step 4, a code fix
in step 5, the check in step 9), stop after three fix rounds that do not make it pass: stop and
hand the decision to the person, with what you tried in each round and what it showed. A fourth
guess at the same problem is more likely to weaken the rule than to fix it.

## Running the tool

The skill's base directory is the folder this `SKILL.md` is in; the agent that loaded the skill
told you that folder or this file's path (Claude Code and Codex both do). The Slop Doctor CLI
lives two levels above it, at `<skill base directory>/../../bin/slopdr`, and needs only
Python 3.11 or newer. Run every command from the root of the target repository. For example, if
the base directory is `/home/me/.claude/plugins/slop-dr/skills/encode`:

```bash
python3 /home/me/.claude/plugins/slop-dr/skills/encode/../../bin/slopdr vendor --repo .
```

Below, `slopdr` is shorthand for `python3 <skill base directory>/../../bin/slopdr`.

Other Slop Doctor skills are written below the way Claude Code invokes them, as
`/slop-dr:<name>`. Codex lists the same skill as `slop-dr:<name>`: type `$` and its name, or pick
it from `/skills`. The ratchet,
once vendored into the repo, is run directly as `python3 .slop-dr/bin/check.py`.

## Before you start

The repo needs `.slop-dr/config.json`, which lists its components and their stacks. If it does
not exist, run `slopdr audit --repo .`, show the person the drafted components, and let them
correct names and paths before you go on.

## 0. Get the correction

The person may type the correction. When they have no correction in mind, offer them a first one:

1. Run garden and harvest:

   ```bash
   slopdr garden --repo .
   slopdr harvest --repo .
   ```

   Garden's `## Instruction files` section lists the lines in `CLAUDE.md`, `AGENTS.md`,
   `REVIEW.md`, `.claude/rules/`, and a markdown file one of those tells its reader to read or
   follow (such as `CONTRIBUTING.md`), that read like rules, each as `<file>:<line>: <text>`, and
   leaves out the ones a ledger entry already answers. Harvest lists the reverts and the
   directories two or more reverted commits touched; a revert is a candidate only under the
   two-pull-request rule below.
2. Choose at most three candidates and rank them by how checkable they are: first a rule a type,
   a lint rule, or a banned API can express (it names an import, a call, or a path: rung 1 or 2
   in step 2), then a structural rule a checker script can test (still rung 2), last one that
   needs judgement (rung 5). Skip lines that state a fact, history, or a preference no change
   can be checked against.
3. Show each candidate with where it came from (the `<file>:<line>` garden printed, or the
   revert's commit) and the rung you expect, and ask the person to pick one or decline. If they
   decline, or no line is a rule, stop: there is nothing to encode in this run.

If they want it taken from other history instead, list candidates and let them choose one:

- PR review comments (needs the GitHub CLI, `gh`):

  ```bash
  gh pr list --state merged --limit 20
  gh api "repos/{owner}/{repo}/pulls/<number>/comments" --jq '.[] | {path, body}'
  ```

- Revert commits:

  ```bash
  git log --grep='^Revert "' --format='%h %s' -n 30
  ```

- Lines in `CLAUDE.md`, `AGENTS.md`, `.claude/rules/`, or `.cursor/rules/` that state a rule.

To find corrections the repo keeps needing, run harvest. It lists the reverts in the audit's
window, whether a ledger entry already answers each, and the directories two or more reverted
commits touched. With `--github` (needs a logged-in `gh`; run it here, never in CI) it also
lists resolved review threads from recent merged pull requests and the directories with threads
from two or more of them:

```bash
slopdr harvest --repo .
slopdr harvest --repo . --github
```

It only lists; it never writes a rule. Offer a candidate to the person only when the same
pattern shows up in at least two pull requests (two reverts, or threads from two pull requests,
that make the same correction; a shared directory alone is not enough) and the trigger can be
read from a diff: a path, or a line a change adds. Grouping by directory is the tool's;
deciding that two comments are the same pattern is your judgement, so show the person the
reverts or threads behind it. They approve each candidate, and each becomes its own encode run
and its own pull request. A comment it prints as `(comment withheld: sensitive component)`
belongs to a sensitive component: read it in the pull request yourself, and do not copy its text
into the rule. For a correction taken from a revert, record the reverted commit's sha with
`--source-ref` in step 8, so the audit counts the revert as answered.

Note where it came from; the ledger records it as `typed`, `pr-comment`, `revert`, or `prose`,
and records the exact place (the file and line, the PR, or the commit) with `--source-ref`.

## 1. Restate it as a rule and confirm

Write the correction as one rule, with one bad example and one good example in the repo's own
language and style:

> Rule: HTTP calls go through `app.http.client`, never `requests` directly, so retries,
> timeouts, and tracing are applied.
> Bad: `import requests` then `requests.get(url, timeout=5)`
> Good: `from app.http import client` then `client.get(url)`

The confirmed rule sentence becomes the ledger's `--correction` in step 8, and `check.py` prints
it under every new violation of the rule in CI, for every component, sensitive ones included. For
a sensitive component the tool's own message is withheld, because it can quote source, so this
sentence is often all the next person sees. Write it as the instruction they need: name the
replacement, as in "HTTP calls go through `app.http.client`, never `requests` directly", and never
put data, record values, or secrets in it.

Say which paths the rule covers and which component in `.slop-dr/config.json` they belong to
(its `paths` globs); that component's `stack` decides the tooling. Confirm the rule, the
examples, and the scope with the person before changing anything. A rule that is subtly wrong
fails CI on good code, which teaches people to ignore it.

## 2. Pick the strongest rung

Choose the first of these five rungs that can express the rule, tell the person which one and
why the stronger rungs do not fit:

1. Make the bad state impossible to write: change a type or the API shape so the bad form does
   not compile or type-check.
2. A lint rule, banned API, or import-boundary rule that fails CI. This includes turning on a
   rule the tool already ships (a stock Ruff or ESLint rule) when one expresses the correction
   exactly; it needs no custom code. Its limit is the message: a stock rule's message cannot be
   changed, so it cannot name the replacement. When the correction needs to name one ("use
   `app.http.client`"), use a banned-API entry or an ast-grep rule with a custom message instead.
   A cross-file or structural rule ("every module has a test file", "new files of kind X live
   in folder Y") cannot be a lint rule; it is still rung 2, built as a checker script (generic
   scaffold): a small script, standard library only, committed in the repo, that prints a JSON
   list of `{"rule", "path", "line", "message"}` objects, registered as a check entry with
   `"format": "generic"`, proven with a bad and a good state like any rule, and with messages
   that never include file content, because the ratchet prints them.
3. A canonical helper that the lint rule points to: when the good form needs a helper that does
   not exist yet, add the helper and a rung 2 rule whose message names it.
4. A runtime check: an assertion or validation at the boundary, with a test that exercises it.
5. Prose, only when the rule really needs judgement, and then with an example of the failure.
   Where it goes depends on who has to act on it. A correction aimed at the agent writing the
   code goes in the repo's instruction file (`CLAUDE.md` or `AGENTS.md`, whichever it uses). A
   correction aimed at reviewers, something to look for in a pull request, goes in `REVIEW.md` at
   the repository root instead: create it if it is missing, keep it short (a heading and a few
   bullets per concern), and add one bullet with the example.
   When the correction can be tied to paths, and optionally to the lines a change adds, also
   record it as a triggered question: `/slop-dr:prove` then asks it on every change that
   touches those paths (step 8 says how).

Then read the stack's scaffold, which says how to build each rung with the tools that stack
supports, where rules live, and which check entry to add:

```text
<skill base directory>/../../adapters/stacks/<stack>/scaffold.md
```

A banned-API entry (Ruff `banned-api`, ESLint `no-restricted-imports`) counts toward the audit's
banned-API check. An ast-grep rule counts there only when its file has this top-level block:

```yaml
metadata:
  slop-dr: banned-api
```

Add it to a rule that bans an API, an import, or a call, because the audit counts only marked rules
as a banned-API list; do not mark a rule that enforces naming, placement, or a required argument,
which bans nothing.

Module boundaries are a separate thing: the audit counts a boundary only when a boundary tool
declares it (import-linter for Python; dependency-cruiser or ESLint `no-restricted-paths` for
TypeScript; a depguard rule scoped by `files` that denies one of the module's own packages, in
golangci-lint, for Go), so a banned-API entry that forbids one layer importing another does not close a
boundary gap. Encoding a boundary correction means adopting one of those tools, or adding a contract
to it when the repo already has one.

`<stack>` is `typescript`, `python`, `go`, `rust`, or `generic`. The TypeScript, Python, Go, and Rust scaffolds send
patterns their linters cannot express to the generic one (ast-grep); read that too when you use
it. Before you settle on a tool, check the shared rule id case in step 5: it can force a
different choice.

## 3. Implement it

Extend the configuration the repo already has: its ESLint config, `pyproject.toml` or
`ruff.toml`, `tsconfig.json`, and so on. Do not add a second config file for a tool that is
already configured, do not switch tools, and do not reformat existing config. Teammates already
run that config; a parallel one gets out of sync.

The rule's error message is what the next agent reads when it trips the rule (when it runs the
tool itself, or in the ratchet's output for a component that is not sensitive), so it must say how
to fix the root cause: name the replacement (the helper, module, or pattern to use) and why. "Do
not use requests" leaves the agent guessing; "Use app.http.client so retries, timeouts and
tracing are applied" tells it what to write.

## 4. Prove the rule

Write the bad and good examples as two small files and run the tool on each, directly, with the
repo's config. Show the person the output: the bad file must produce the rule with your message,
and the good file must produce nothing for it.

- Put the files in `.slop-dr/rules/fixtures/<rule-name>/` (for example `bad.py` and `good.py`)
  when the rule applies there, as it does for ast-grep rules and repo-wide bans. The generic
  scaffold gives the exact ast-grep command.
- When the rule lives in a config file that applies by directory (a component's own
  `pyproject.toml`, an ESLint override for some paths), the tool does not apply it to
  `.slop-dr/rules/fixtures/` by default. Keep the fixtures there anyway and run the tool on them
  with an explicit config option that points at that file, so they can be kept and named in the
  ledger. For Ruff, pass `--config` with the path of the `pyproject.toml` that holds the rule:

  ```bash
  ruff check --config <component>/pyproject.toml --output-format json .slop-dr/rules/fixtures/no-raw-requests/bad.py
  ruff check --config <component>/pyproject.toml --output-format json .slop-dr/rules/fixtures/no-raw-requests/good.py
  ```

  For ESLint, pass the config file with `--config`, and when the rule is in an override for some
  paths, also pass `--stdin --stdin-filename <a path inside that scope>` and pipe the fixture in.
- An ast-grep rule whose `files:` globs do not cover `.slop-dr/rules/fixtures/` (for example
  `src/**`) never matches a file there, because that folder is outside its scope (an
  `ignores:`-only rule still does). Create the bad and good files inside the scope instead, prove
  the rule as the generic scaffold says, then delete both files, and leave `--bad` and `--good`
  out of the ledger entry.
- Only when the tool has no such option, create the two files inside the rule's scope for the
  proof, show the output, then delete them, and leave `--bad` and `--good` out of the ledger.

For a rule in the repo's top-level config, with Ruff:

```bash
ruff check --output-format json .slop-dr/rules/fixtures/no-raw-requests/bad.py
ruff check --output-format json .slop-dr/rules/fixtures/no-raw-requests/good.py
```

If the bad file is not flagged, or the good one is, fix the rule and run both again, for at most
three fix rounds as said at the top. Do not go on with a rule that has not been shown to fire.

Before you commit fixtures, exclude `.slop-dr` from the repo's own linter config where the
stack's scaffold says it is needed. The ratchet ignores everything under `.slop-dr/`, but the
repo's own `ruff check .` or `eslint .` (flat config) does not, so a committed bad fixture would
fail the team's existing lint CI; `mypy .`, `tsc`, and pyright with its default exclude
already skip folders whose names start with `.`. The stack's scaffold names the setting for each
tool and says how the proof commands above still check a fixture passed by explicit path. Run
the proof again after adding the exclude, and make sure the bad file is still flagged.

At rung 4 the proof is the test: it fails on the bad input and passes on the good one; skip the
check entry and baseline in step 5 and make sure CI runs that test. At rung 5 there is nothing to
prove or enforce: write the prose where rung 5 in step 2 says (the instruction file, or
`REVIEW.md` for a correction aimed at reviewers), then go to step 8. For a triggered question,
check the trigger instead: list the files a recent change of the kind it is about touched, and
confirm with the person that the globs match them and, with `--trigger-added`, that the
expression matches the line that change added.

## 5. Handle existing violations

Add the tool's check entry to the `checks` list in `.slop-dr/config.json`. Set `cwd` to a
directory that contains every file the tool has to read: the component's root when the component
is one folder, else the repository root `"."`, because a tool run inside one of several folders
never sees the others. For a checker script (a `"format": "generic"` entry) and for any tool no
stack adapter lists (the stack adapters list ast-grep, Ruff, flake8, pylint, mypy, pyright,
ESLint, tsc, Biome, and golangci-lint), also add `"paths"` with the globs of the files the tool examines, in the
same forms as component paths, for example `"paths": ["services/**"]`, so the audit credits only
the components it really covers. Add the entry once per tool: if an entry for that tool is
already there, leave it. Keep the file strict JSON.

For the entry's `command`, first find how the repo already runs that tool: its CI workflow,
Makefile, or package scripts (`package.json` `scripts`, `tox.ini`, `noxfile.py`). Use the same
paths and options, changing only what is needed to get the JSON or other parseable output the
scaffold's entry names (for Ruff, `--output-format json`; for ESLint, `--format json`). Linting
more than the team lints today pulls unrelated findings into the baseline. If the repo does not
run the tool anywhere, use the scaffold's command. Write the command as CI will run it: in a plain
shell, where only what the workflow installs is on PATH. A tool installed from `package.json` is
not on PATH there; run it through the package manager (`npx eslint`, `pnpm exec eslint`,
`yarn eslint`).

Use the version of the tool the repo already pins (a lock file, dev dependencies, or the version
its CI installs), both to produce the baseline here and in the CI step in step 6. If the machine
has a different version, get the pinned one first, and check it with `<tool> --version`:

- A Python tool (Ruff, mypy, pyright): `pip install "ruff==<version>"`, in a repo that uses `uv`
  `uv pip install "ruff==<version>"`, or without installing it `uvx ruff@<version> check ...`.
- A Node tool (ESLint, tsc): the version in the lockfile, installed with the repo's own install
  command (`npm ci`, `pnpm install --frozen-lockfile`, `yarn install --immutable`) and run through
  the package manager (`npx eslint`).
- ast-grep: from PyPI, `pip install ast-grep-cli==<version>` (in a Python repo, pin it in the
  requirements file or dev extra CI already installs), or from npm,
  `npm install -g @ast-grep/cli@<version>`; both are the same tool at the same version numbers.
  Install it one way only.
- golangci-lint: v2 only, `go install github.com/golangci/golangci-lint/v2/cmd/golangci-lint@v<version>`
  (the Go scaffold says why v1 will not do and how to migrate a v1 config).
- clippy: it comes with the Rust toolchain, so use the toolchain `rust-toolchain.toml` names, else
  the one the repo's CI installs (`rustup toolchain install <version> --component clippy`).

Only when the repo pins nothing, pin the version you have locally. Two versions of one linter in
CI drift apart, and a different version can report different rules than the baseline records.
When another workflow in the repo already runs the same tool at a different version, or unpinned
(for example `uvx ruff check .`), tell the person and propose pinning it to the same version as a
separate change they can review on its own; do not change that workflow in this one.

If `.slop-dr/bin/check.py` does not exist, vendor the ratchet into the repo now, after the check
entry is in the config, because vendor drafts a new workflow's install steps from the `checks` it
finds:

```bash
slopdr vendor --repo .
```

It prints each file it wrote. If `.github/workflows/slop-dr.yml` is in the list, the CI workflow
was just created from the template; step 6 finishes it. It does not touch the pull request
template; that is `/slop-dr:verify-init`'s job. Act on each `note:` line it prints: step 6 covers
the workflow notes, and a note about suppression comments with no baseline is handled by "First
adoption of a tool" below.

Now see what the check reports:

```bash
python3 .slop-dr/bin/check.py check
```

It prints `NEW VIOLATIONS <tool> <rule>: <n> now, baseline <m>` for each rule over its baseline,
then each path with its counts and the line numbers of that rule's violations there, and exits 1.
The `<rule>` there is the rule id the tool reports (for example `TID251` for a Ruff banned API,
`no-restricted-imports` for ESLint, or the rule file's `id` for ast-grep); use that id below. An
exit of 2 with `tool failure` means the tool is not installed or the command is wrong; fix that,
because a check that cannot run protects nothing.

Then, in this order:

- **Shared rule id.** Some tools report every banned item under one rule id: Ruff's `TID251` for
  all banned APIs, and ESLint's `no-restricted-imports`, `no-restricted-syntax`,
  `no-restricted-globals`, and `no-restricted-properties`. Look in `.slop-dr/baseline/` for a
  file named `<tool>--<rule>.json` (for example `ruff--TID251.json`). If one exists, re-baselining
  would make that baseline grow, and CI rejects a baseline that grew. So either fix every existing
  violation of the new rule in this change, or, when there are too many to fix now, write the rule
  as an ast-grep rule instead (generic scaffold): it has its own rule id, so it gets its own new
  baseline file. New baseline files are allowed; growth of an existing one is not.
- **A violation that is correct code, or a fix that would change behaviour.** Read each violation
  before fixing it. When one is deliberate and correct (for example a query that must bypass the
  helper for a reason), or when the fix the message asks for would change what the code does (a
  missing value that now falls back to a default would raise instead), narrow the rule first so
  it no longer matches that case, and prove it again as in step 4. If the rule cannot express the
  exception, baseline that violation as below and tell the person which one and why.
  Never rewrite correct code to satisfy a rule: the rule is what is wrong.
- **Ten or fewer violations of the new rule:** fix them in the code, the way the rule's message
  says. If the check still reports the rule afterwards, record a baseline for it as below.
  Then run the project's own tests for the files you changed and show the person the result. The
  lint proof shows the rule works, not that the code fixes are right. When the tests cannot run
  (missing dependencies or services), say so plainly and list the changed files as not
  behaviour-tested.
- **More than ten:** record them as the baseline, so CI fails only on new ones:

  ```bash
  python3 .slop-dr/bin/check.py baseline --tool <tool> --rule <rule>
  ```

- **First adoption of a tool.** If you just added the tool's check entry, the check reports all of
  the tool's rules, not only yours. After handling your rule as above, baseline the rest and, if
  `.slop-dr/baseline/` has no `suppressions--*.json` files yet, the suppression comments, so CI
  is green on day one:

  ```bash
  python3 .slop-dr/bin/check.py baseline --tool <tool>
  python3 .slop-dr/bin/check.py baseline --tool suppressions
  ```

Baselines are written to `.slop-dr/baseline/<tool>--<rule>.json`; the `total` field in your
rule's file is the baseline count for the ledger (0 if there is no file).

**A baseline and the team's own lint step.** The baseline is Slop Doctor's record. A CI step that
runs the same tool directly (`ruff check .`, `eslint .`, or a `make lint` or `npm run lint` that
does) knows nothing of it, so when your rule's baseline is above 0 that step fails on the very
violations the baseline records, while `check.py check` passes. Find the team's command for the
tool (step 10 says how), run it as CI does, and when it fails on the baselined violations, put
this choice to the person, with what each option means:

- **Fix them now, with no baseline for this rule.** The team's step stays as it is, local runs and
  pre-commit hooks stay green, and the audit reports the rule as enforced. Prefer this whenever
  the fixes are safe to make in this change (the narrowing rule above still applies).
- **Keep the baseline, and let the team's step skip this one rule id.** Add the rule to that
  step's command and leave the config alone: `ruff check --extend-ignore <rule> .`, or
  `eslint --rule '<rule>: off' .`. golangci-lint has a better form of this: `only-new-issues: true`
  on `golangci/golangci-lint-action`, or `--new-from-rev=<base ref>`, which keeps that step red on
  new violations of every rule (the Go scaffold says how). The ratchet reads the config, not the step, so it still
  enforces the rule in CI: it fails on any new violation and prints the rule sentence, and the
  audit counts a rule the ratchet enforces even when the team's own step skips it. What it costs:
  an editor, a pre-commit hook, or anyone running the plain tool still sees the baselined
  violations, so tell the person; and for a shared rule id (`TID251`, `no-restricted-imports`)
  the step skips every entry under that id, the older ones too, while the ratchet still enforces
  all of them.
- **Run the tool only through the ratchet.** Remove the team's direct step for that tool, so
  `check.py check` in `slop-dr.yml` is the lint gate. It fails on a new violation of any rule the
  config turns on, so CI loses nothing, and the audit credits the ratchet as running the linter
  for the components its check entries cover. What it costs: the same local noise as above, a
  change to the team's own workflow that they must agree to, and a lint gate that depends on
  `slop-dr.yml` staying in place.

Never use a per-file ignore or a suppression comment for the baselined lines: the ratchet runs
with the same config, so a per-file ignore switches the rule off for the whole file, a new
violation in that file then passes, and the audit no longer counts the rule there.

An import-linter contract has no baseline here: its existing violations go in the contract's
`ignore_imports`, and it must be shown to fail and to see every package it names, as the Python
scaffold's option B says, because a contract can pass while checking nothing. The ratchet runs it
only through a check entry; step 8 says what to add.

## 6. Make sure CI runs the ratchet

Check that a workflow runs it:

```bash
grep -rn "check.py check" .github/workflows/
```

- If `.github/workflows/slop-dr.yml` was just created in step 5, it still has a placeholder line
  `# slop-dr: add this repo's dependency install steps here, ...`. Replace it with the steps that
  install what the commands in the `checks` list need, copied from the repo's existing CI (for
  example its `npm ci` or `pip install -e ".[dev]"` steps), plus the new tool if the existing CI
  does not install it. When vendor drafted the block, each drafted line ends
  `# slop-dr: drafted, check it`: compare it with the repo's CI and fix what differs (the Node
  version, a build step the checks need). A line starting `# slop-dr: TODO` marks a step vendor
  could not read from the repo, and vendor printed a `note: fill in, then delete, ...` line for
  it: write that step, and delete the TODO line. Install each lint tool at the version chosen in step 5 (the repo's pinned
  version), for example `pip install ruff==<that version>` or `uv pip install "ruff==<that
  version>"`, because a different version in CI can report different rules than the baseline
  records. Change the `actions/checkout` and `actions/setup-python` versions in the new workflow
  to the action versions the repo's other workflows use, so action-version checks and updates
  treat all workflows alike. The workflow runs on pull requests and on pushes to the default
  branch, so commits pushed straight to that branch are checked too. When `slopdr vendor` wrote
  it, it printed `note: workflow runs on pushes to <branch> and on <runs-on>; check both`.
  Confirm `<branch>` is the repo's default branch (`git symbolic-ref refs/remotes/origin/HEAD`,
  or the branch the other workflows' `push:` triggers name) and `<runs-on>` is a runner the
  repo's other workflows use, and fix `branches:` and `runs-on:` in the file if not, because a
  ratchet that triggers on the wrong branch, or waits for a runner that does not exist, never
  runs. Tell the person the workflow is new and needs their review before merging.
- If no workflow runs it and a different workflow already runs on pull requests and on pushes to
  the default branch, add a step there (the checkout needs `fetch-depth: 0` so the base commit is
  available). Pass the base ref through `env:`, never as `${{ }}` inside `run:`, because an
  expression inside `run:` is pasted into the shell script before it runs:

  ```yaml
  - run: python3 .slop-dr/bin/check.py check --base-ref "$BASE_REF"
    env:
      BASE_REF: ${{ github.event_name == 'pull_request' && format('origin/{0}', github.base_ref) || github.event.before }}
  ```

  On a pull request that compares with the base branch; on a push, with the commit before the
  push. When no existing workflow runs on both pull requests and pushes, run
  `slopdr vendor --repo .` instead, which writes `.github/workflows/slop-dr.yml` (and the risk-tier workflow,
  `.github/workflows/slop-dr-tier.yml`) when it is missing, and finish it as in the first case: a ratchet that runs only on pull requests never
  checks commits pushed straight to a branch.

- If a workflow already runs it, make sure it also installs the tool you just added. If it runs
  only on pull requests, tell the person and propose adding the push trigger and the `env:` form
  above; the audit warns about this case under "Warnings".

## 7. Keep or delete the prose version

If the rule also exists as prose in `CLAUDE.md`, `AGENTS.md`, `REVIEW.md`, `.claude/rules/`,
`.cursor/rules/`, or a file one of those points its reader to (such as `CONTRIBUTING.md`, when
garden listed the rule from it), ask the person whether to keep it or remove it. Both are
supported:

- **Keep it** when the team wants the rule readable where it is (an agent reads it before it
  writes the code the check would reject). Leave the line as it is. The ledger entry's
  `--source-ref` (step 8) links the line to the check: the audit then lists the rule under
  "Already enforced here" instead of as a prose rule a check could enforce, with no
  `.slop-dr/aside.json` entry. The entry records the line's text too, so when the line later
  moves the audit still finds it and `slopdr garden` names the new line to put in `source_ref`.
- **Remove it** when two versions would drift apart. A rule is often a clause inside a line, or
  one of several rules on a line, next to history or facts that are not enforced. Delete the line
  when it holds only the enforced rule; otherwise rewrite it so the enforced rule is gone and
  nothing else is lost. When the check covers only part of the prose rule, narrow the prose to the
  part the check does not cover and point at the check, for example "Format money with
  `fmt_money` (float amounts are checked by the `no-float-money` rule)". Pass `--prose-removed`
  in step 8.

Under Claude Code, Slop Doctor's hook will remind you about `/slop-dr:encode` after you edit the
file; that reminder is expected here. Note the file's path, and the line the rule was on, for the ledger. Deleting or
adding lines moves the lines below them: when an entry in `.slop-dr/hunt.json` cites a line of
this file below your edit, update its line number in the same change, or the audit drops that
entry as stale.

## 8. Write the ledger entry

```bash
slopdr ledger add --repo . \
  --correction "HTTP calls go through app.http.client, never requests directly." \
  --source prose --rung 2 --tool ruff --rule TID251 --baseline-count 0 \
  --component api --subject requests \
  --bad .slop-dr/rules/fixtures/no-raw-requests/bad.py \
  --good .slop-dr/rules/fixtures/no-raw-requests/good.py \
  --prose-removed CLAUDE.md --source-ref CLAUDE.md:42
```

- `--correction`: the rule sentence as confirmed in step 1. Under each `NEW VIOLATIONS <tool>
  <rule>` block, `check.py check` prints the correction of every ledger entry with that `--tool`
  and `--rule`, as `  rule: <correction>`, for every component, sensitive ones included, while
  the tool's own message is withheld for a sensitive component. So it must read as the instruction
  the next person needs and name the replacement, and it must never hold data, record values, or
  secrets. Keep it to one sentence: it is printed on one line and cut at 300 characters.
- `--source`: `typed`, `pr-comment`, `revert`, or `prose`.
- `--source-ref`: where the correction came from, so a reader can find the original: for
  `prose`, the file and line before your edit (`CLAUDE.md:42`); for `pr-comment`, the PR number
  or comment URL; for `revert`, the reverted commit's hash, so the audit and `slopdr harvest`
  count the revert as answered (an entry answers it when its `--source-ref` holds 7 to 40 hex
  digits of the revert or the reverted commit). Omit it for `typed`.
- `--rung`: 1 to 5, from step 2.
- `--tool` and `--rule`: the `tool` of the check entry in `.slop-dr/config.json` that runs the
  rule, and the rule id that check reports (the ast-grep rule's `id`, a linter code such as
  `TID251`, a generic checker's `rule`); `check.py check` matches both to print the correction.
  Omit both at rungs 4 and 5. A rule that only the team's own lint step runs still needs a check
  entry, or `slopdr garden` reports the ledger entry as having none: for an import-linter
  contract, tell the person and add a `"format": "generic"` entry whose command runs
  `lint-imports` (with `PYTHONPATH=src` in a `src/` layout) and prints one finding per broken
  contract with the contract's `id` as `rule`; then pass `--tool` with that entry's `tool` and
  `--rule` with the contract `id`.
- `--baseline-count`: the `total` from the rule's baseline file, or 0.
- `--component`: the component the rule covers, from step 1. Always pass it, once per component
  the rule covers (`--component api --component worker`), so each component's history counts the
  rule.
- `--subject`: what is banned or required, such as the banned module's or function's name. Pass
  it whenever the rule id is shared by other rules (Ruff `TID251`, ESLint `no-restricted-*`), so
  entries with the same rule id can be told apart.
- `--bad` and `--good`: the fixture paths, given together, only when the fixtures were kept.
- `--prose-removed`: the rules file you edited in step 7, only if you removed the rule from it. Leave it
  out when the prose was kept: then `--source-ref` is the link the audit reads.

At rung 5, when the correction can be tied to paths, record it as a triggered question:

```bash
slopdr ledger add --repo . \
  --correction "A change to the storage format keeps transcripts saved before it loadable." \
  --source pr-comment --rung 5 --component storage --source-ref 41 \
  --trigger-path "src/storage/**" --trigger-added "\bschema_version\b" \
  --question "Does a transcript saved before this change still load?"
```

- `--trigger-path`: a glob whose change raises the question, in the forms component paths use;
  repeat it for each glob.
- `--trigger-added`: optional, a regular expression one of the lines the change adds to a
  matched file must match. Leave it out when any change to those paths should raise the question.
- `--question`: one question a reviewer or the agent answers about the change, such as "Does a
  transcript saved before this change still load?". It is shown in the evidence summary for
  every component, sensitive ones included, so it must hold no data, record values, or secrets.

The three go only with `--rung 5`, and `--trigger-path` and `--question` together.

It prints the path of the new entry under `.slop-dr/ledger/`.

## 9. Confirm CI will be green

```bash
python3 .slop-dr/bin/check.py check
echo "exit $?"
```

It must print `slop-dr: no new violations (<n> known)` and `exit 0`. Show the person the output.
Then run it with `--base-ref`, which is what CI runs; it additionally fails if any baseline grew.
When the repo has a remote default branch (for example `origin/main`):

```bash
python3 .slop-dr/bin/check.py check --base-ref origin/main
```

When it has no remote, use the local default branch (`main` or `master`), or the commit the work
started from if you made it on the default branch:

```bash
python3 .slop-dr/bin/check.py check --base-ref main
```

## 10. Leave the repo's own checks green

`check.py check` passing is not enough. The team's own CI runs its linters, formatters, and tests
over the same tree, and they know nothing of the baseline or of which files are Slop Doctor's.

1. List the commands CI runs. Read each workflow under `.github/workflows/` other than
   `slop-dr.yml` and `slop-dr-tier.yml`, and follow each `run:` to what it calls (a `make`
   target, a `package.json` script, `tox`, `nox`, `pre-commit run`) until you have every lint,
   format check, type check, and test command, each with its working directory.
2. Run each one from its working directory, exactly as CI does, and then the ratchet,
   `python3 .slop-dr/bin/check.py check`. When the repo has a `.pre-commit-config.yaml` and
   `pre-commit` is installed, also run `pre-commit run --all-files`; if a hook rewrites a file you
   added, look at the change, because the committed file would differ from the one you tested.
3. For each command that fails, read the files it names:
   - **A file Slop Doctor put in the repo** (under `.slop-dr/` or `.claude/skills/verify-*/`).
     Its Python files start with `# ruff: noqa`, `# flake8: noqa`, `# pylint: skip-file`, and
     `# fmt: off`, which Ruff, flake8, pylint, the Ruff formatter, and Black honour (a Ruff
     config that selects `PGH004`, through `PGH` or `ALL`, flags the `# ruff: noqa` line itself:
     see the table); never delete those lines. A tool that still reads these files needs them
     excluded in the config file that already configures it:

     | Tool | Add |
     |---|---|
     | ESLint flat config (`eslint.config.*`) | a global ignores entry as its own array item, `{ ignores: [".slop-dr/", ".claude/skills/verify-*/"] }`, or both patterns in the one it has; a legacy `.eslintrc*` already skips folders whose names start with `.` |
     | Prettier (`prettier --check .`) | the lines `.slop-dr/` and `.claude/skills/verify-*/` in `.prettierignore` (create it if missing) |
     | Ruff, when its config selects `PGH004` (through `PGH` or `ALL`; `vendor` prints a note) | `extend-exclude = [".slop-dr", ".claude/skills/verify-*"]` under `[tool.ruff]` (in `ruff.toml`, at the top level) |
     | Ruff, for the bad fixtures under `.slop-dr/rules/fixtures/` | nothing: `slopdr vendor` adds `extend-exclude = [".slop-dr"]` to the Ruff config itself and says so (`added ".slop-dr" to Ruff's extend-exclude in <file>`); commit that change. When the config already sets `extend-exclude`, or a check entry's `paths` match the file (the repo's own checker may forbid exclude entries), vendor prints a note instead: add `".slop-dr"` by hand unless the repo forbids exclude entries and its Ruff run never reaches `.slop-dr/` |
     | anything else | the tool's own ignore file or exclude setting |

     Then run the command again.
   - **A violation your rule's baseline records**: the choice in step 5, "A baseline and the
     team's own lint step".
   - **Something that also fails on the commit you started from**: not this change's doing. Tell
     the person; do not fix it here.
4. Do not finish until every command is green, or the person has been told exactly which command
   is red, on which file, and why.

Finish by listing the changed files for the person to review as one change: the rule and its
config, the fixtures and the `.slop-dr` excludes from step 4, any code fixes, the excludes and
workflow changes from steps 5 and 10, `.slop-dr/config.json`, baseline files, the workflow, the
rules file, and the ledger entry.
