---
name: audit
description: Scores a repository against the four layers of agent guardrails (codebase, deterministic checks, verification, prose), drafts its Slop Doctor config on first run, and reports the ranked gaps to fix next. Use when someone asks to audit a repo, wants to know which guardrails it is missing, or is setting up Slop Doctor in a repo for the first time.
---

# Slop Doctor audit

You are auditing the repository in the current working directory. The audit is a static script:
it reads config files, CI workflows, baselines, the ledger, and the source tree, and it writes
`.slop-dr/audit.md` (for people) and `.slop-dr/audit.json` (for machines). The same repo state
always gives the same score. Your job is to run it, help the person correct the drafted config,
explain the result in plain language, and add design findings that no script can score.

## Running the tool

The skill's base directory is the folder this `SKILL.md` is in; the agent that loaded the skill
told you that folder or this file's path (Claude Code and Codex both do). The Slop Doctor CLI
lives two levels above it, at `<skill base directory>/../../bin/slopdr`, and needs only
Python 3.11 or newer. Run every command from the root of the repository being audited. For
example, if the base directory is `/home/me/.claude/plugins/slop-dr/skills/audit`:

```bash
python3 /home/me/.claude/plugins/slop-dr/skills/audit/../../bin/slopdr audit --repo .
```

Below, `slopdr` is shorthand for `python3 <skill base directory>/../../bin/slopdr`.

Other Slop Doctor skills are written below the way Claude Code invokes them, as
`/slop-dr:<name>`. Codex lists the same skill as `slop-dr:<name>`: type `$` and its name, or pick
it from `/skills`.

## 1. Run the audit

**When the repo has no `.slop-dr/config.json` yet, report first and review later.** Offer the
dry run before anything else: "I can try it without writing anything to your repo first." With
the person's yes, run

```bash
slopdr audit --dry-run --repo .
```

It drafts the config in memory, audits, and prints the report to standard output; it writes
nothing, not even `.slop-dr/`. It worked when it exits 0 and the output starts with
`# Slop Doctor audit`. Show the person the headline, the lines before the first `## ` heading,
as it is: the components found, `Worth doing first` (the one item to act on, when there is one), `Next steps:`, and
`Adopting writes:` with the files a normal audit would write. Say plainly that this first
report is based on an unreviewed draft of the config (the components line ends
`[drafted, not yet reviewed]`), so the components and scores can still be wrong, and that the gap
hunt of step 4, which a dry run cannot hold, is still to come (the line above `Not shown:` says so). Then ask
whether to adopt it. If they say no, stop: nothing was written. If they say yes, run the normal
audit below, then review the drafted config with them in step 2.

When a config already exists, or the person adopts, run

```bash
slopdr audit --repo .
```

It worked when it exits 0 and prints `.slop-dr/audit.md`. If it exits 2 and prints a
`slopdr: .slop-dr/config.json: ...` message, the existing config is invalid: show the person
the message, fix the config with them (it must stay strict JSON, because the CI script reads it
with a plain JSON parser), and run the audit again.

Then read both outputs:

- `.slop-dr/audit.md`: the headline (the components, then `Worth doing first` and `Next steps:` with
  the first three items of one ranked list), `## Findings`, `## Warnings`, `## Could not tell`, `## Declared`,
  `## Hunt entries not shown` (step 4), the top gaps, and the judgement section when `.slop-dr/judgement.md` has
  findings. The headline and
  `## Findings` share one order: first a gate that cannot fail, never runs, or runs only after the code has
  landed (checks only after the merge or with no pull requests, a check under a label or by hand, a recorded pass,
  a test run that runs no test, a test that skips where it should fail, tests CI never reaches or reaches in part,
  a configured checker no CI step runs); then suppressions that silence nothing and checkers that leave code out;
  then a missing linter, type checker or test suite on real code; then runner strictness, unpinned tools, the
  agent harness and tracked junk; then the rest, with the prose rules last (every one, in file order; a rule a ledger entry's `source_ref` cites is under "Already enforced here" instead). Within a group the item
  about the most code, then the larger count, comes first; a missing linter for a few shell scripts, optional
  advice or a docs-only component never leads. A fact that holds for several components is one line naming
  them, and a failing check a finding stands for is not repeated under Top gaps. When an instruction file says
  the team works without pull requests (a solo project, commit straight to main), the pull request template,
  CODEOWNERS and review-process checks are left out everywhere, `--full` included, with one line saying why. When it has a `## Config not reviewed`
  section, the config still needs step 2. The `## Guardrails` table, `## Next steps`, `## Since the last
  audit`, `## What can be exercised`, `## Review process (observed)`, `## Code outside its component's
  stack`, the adoption steps and the metrics are folded into a closing `Not shown: ...` line;
  `audit.json` has them, and `slopdr audit --full --repo .` writes them into `audit.md`.
- `.slop-dr/audit.json`: the same data in full. `config_reviewed` says whether a person has
  reviewed the config; `components[].checks` lists every check with its result
  (`pass`, `fail`, `unknown`, or `na`) and remedy (`"declared": true` on a result taken from a
  declaration; `declared` lists every declaration and its status), and
  `components[].progress` the passed and applicable counts per layer, `components[].reachable`
  how many mapped behaviours the maps list and which reason codes keep some from being exercised
  (`null` when the component has no well-formed maps); `changes` what changed since the previous
  audit, with the components that came and went in `added` and `removed` and the audit it
  compares with in `since` (`null` when there was none or nothing changed); `gaps` is the complete
  ranked gap list; `warnings` the same warnings as `audit.md`; `metrics` holds suppression
  count, prose instruction lines, ledger entries, revert rate, and `reverts_answered` (how many
  of the window's reverts a ledger entry answers).

## 2. If the config is not reviewed, review it with the person

A config Slop Doctor drafts from what it detected carries `"reviewed": false`, and every audit
run ends `audit.md` with `## Config not reviewed` (and sets `config_reviewed` to `false` in
`audit.json`) until it is set to `true`. Everything later depends on that file, so get it right
before reading anything into the scores. Show the person each component's `name`, `stack`,
`kind`, and `paths`, and ask them to correct:

- **Names**, so they match how the team talks about the parts of the repo.
- **Kinds.** A drafted component is `"kind": "unclassified"`, or `"library"` (still sensitive) when it
  looks like code other projects import; confirm that one too. A component may carry
  `"proposed_kinds"` (`api`, `cli`, `data-model` or `ui`, each with what suggested it): a guess for the
  person to confirm or reject, never applied; delete the key once they choose. Offer `ui`, `agent-pipeline`,
  `api`, `cli`, `data-model`, `native-app`, or `library`, and pick the one that describes the
  component honestly. The kind selects the component adapter that grades layer 3 (verification)
  and that `/slop-dr:verify-init` and `/slop-dr:prove` follow. `ui` and `agent-pipeline` have an
  adapter. `ui` means a web interface driven in a browser, so a native mobile or desktop app is
  not `ui`. `ui` also covers a React Native app that has a working Expo web target, verified
  through that target, with the limits the ui adapter's `scaffold.md` lists; a native app with no
  web target is `native-app`:
  - `native-app`: an app built for a phone or a desktop operating system (Android, iOS, macOS,
    Windows), not run in a browser.
  - `library`: code other components or other projects import, with no interface or entry point
    of its own.

  A `cli` component of shell scripts only (a wrapper, a cron job) is scored as an honest kind: the
  cli adapter's checks are for a program's own command line, so it gets none of them.

  `api`, `cli` and `data-model` have their own layer 3 checks (`l3.api_*`, `l3.cli_*`,
  `l3.dm_*`), which the report scores and may fail. `native-app` and `library` are honest kinds
  with no verification adapter yet: `l3.kind_set` passes (the kind is set), and their verify-skill checks
  (`l3.doctor_command`, `l3.verify_skill_present`, the maps) are `na` with the detail `no
  verification adapter for kind '<kind>' yet`. `l3.verify_in_ci` is still scored, by the
  component's own test suite run in CI, as for `unclassified`, so setting the honest kind never
  hides a missing test run. Only `unclassified` fails `l3.kind_set`. The Guardrails cell for such
  a layer 3 reads `tests run in CI` (`levels.json` still holds level 3, `2 of 2`), and so do the
  `## Since the last audit` and garden level lines. Tell the person that this means its tests
  run in CI, not full verification.
- **Paths**: the path globs (such as `"web/**"`) that say which files belong to each component.
  Add components the detection missed, and remove ones that are not real.
- **Stacks.** `stack` is `typescript`, `python`, `go`, `rust`, or `generic`, because those are the only stacks
  with an adapter; any other value gets only the core checks, and the audit warns about it. Code
  in any other language (Kotlin, Swift, and so on) gets its own component with stack
  `generic`, which supports ast-grep rules for it. The audit lists such code, per component,
  under `## Code outside its component's stack` in `audit.md`; give each line there its own
  component.
- **Tools the audit cannot see.** The rust adapter reads clippy and the Rust compiler; the generic
  adapter reads checkstyle through Maven or Gradle, and lintr, but not a Swift linter, `detekt`, or a
  compiler, so such a component scores no linter or type checker even when CI
  runs one. Declare them in the component's `tools` key, each value the command token CI runs:

  ```json
  "tools": {"linter": "swiftlint", "typechecker": "swiftc -typecheck", "boundary": "<CI command>"}
  ```

  Each key is optional. A declared tool counts as configured and is looked for in CI under that
  token. A tool is credited as running in CI when a job of a push or pull request workflow runs
  it, or a reusable workflow such a job calls (`uses: ./.github/workflows/<file>.yml` or
  `$/...`). A tool the stack knows that CI runs on the component's files counts as configured
  even with no config file, so it needs no entry here. A job with a job-level `if:` counts, and a check that passes only there ends `(in a
  conditional job)`; a job whose `if:` is `false` or names only another event, steps or jobs
  with `continue-on-error: true`, and workflows that run only on manual or scheduled triggers
  or on other events (named in the warning, such as `runs on issues, not on push or pull
  request`) are not counted, and the audit lists them under `## Warnings`. A `continue-on-error`
  step still gates when a later step without it fails the job on its outcome (see step 2 of declaring). Declare only what such a job
  really runs, because a declaration CI does not back fails the "in CI" check, and a tool in a
  job that is switched off or cannot fail the build guards nothing.
- **Inputs outside a component's paths.** Look for files that steer a component but live
  elsewhere, such as a prompt registry, schema files, or shared config, and add their paths to
  that component, so a change to them is planned and verified with the component it affects.
- **What the draft left out, and how it split the repo.** Show the person the drafted top-level
  `exclude` list. The draft keeps test fixtures, vendored, generated, and docs code out (a
  Sphinx tree, whose only code is its `conf.py`, counts as docs; a `fixtures` package inside a
  Python package's own source is kept as source; a `docs`, `doc` or `website` folder that holds
  its own `package.json` or `pyproject.toml` and code, such as a docs generator, is a package and
  drafted like any other), and also
  example, demo, and sample apps and project templates (`examples/`, `demo/`, `sample/`,
  `playground/`, `sandbox/`, `cookbook/` at the repository root, and any such folder or
  `templates/` that holds its own build file). A build file inside a test folder
  (`tests/data/pkg/setup.py`) is test data, so that code belongs to the enclosing component.
  Workspace members (pnpm, npm or yarn workspaces, uv, cargo, Nx projects) and packages with
  their own linter or type checker config each get a component; a package that mixes Rust and
  Python is two (`<name>` for the Rust, `<name>-python`); `.vue` and `.svelte` files stay in
  their TypeScript package; a folder of only symlinks is no component, and a symlinked build file seeds none; and a few scattered shell
  scripts stay with the component around them. More than eight sibling packages of one stack
  with no config of their own under one folder (`packages/*`) are drafted as one component over
  that folder. Past 25 components, members and configured packages fold too, with one
  `<package>/**` glob each. A published package (a `package.json` with a name and a version, not
  private) is never folded, and the packages under a `benchmarks/`, `benchmark/`, `bench/` or
  `e2e/` folder are one component over that folder. A top-level `tests/<pkg>` or `test/<pkg>` in the same language
  joins the top-level package `<pkg>`; a published workspace package is its own component even under a test-folder
  name (`packages/testing`); an unpublished JavaScript-only package with no tsconfig and one source file folds into
  the code around it. Generated code (a tree an `unasync` script writes, files whose first lines say `AUTOGENERATED`,
  `DO NOT EDIT` or `@generated`) and example or test-data projects inside a package (`libs/cli/js-monorepo-example`)
  are excluded, and the draft records why in a top-level `exclude_reasons` key: show
  it to the person with the `exclude` list, and delete the key once they have reviewed it (nothing reads it). A
  top-level `folded` key maps each component that folds many packages to a note saying what it folded and how to split
  one back out: show each note beside that component's `paths`, and delete the key once reviewed. A top-level
  `notes` key does the same for a component that needs a word (a nested Go module CI never builds); show and delete it
  the same way. Ask
  whether anything excluded is product code, and whether a merged folder should be split.
- **Code that belongs to no component.** Note any Python or TypeScript code that no component's
  `paths` cover, and ask the person whether it belongs to an existing component or a new one;
  uncovered code is never audited or verified.

Point out the `sensitive` flag explicitly. Every component starts as `"sensitive": true`. It
means Slop Doctor treats the component's data as possibly sensitive: verification evidence such
as screenshots, recordings, and traces stays in the local, git-ignored evidence folder, and only
outcomes (pass and fail counts, case ids) may go into a pull request. The verification runner
withholds a failing command's output for a sensitive component, and the `prove` summary leaves
out what was observed, so a repo with real customer or record data is safe by default. A repo
with nothing to protect can set it to `false`. The strict default is deliberate: a wrong strict
setting costs one config change, while a wrong loose setting can leak data that cannot be pulled
back.

Make the changes the person asks for in `.slop-dr/config.json`, and once they have confirmed the
config, set the top-level key `"reviewed": true` in it. Then run `slopdr audit --repo .` again.
The config now exists, so it is not redrafted, the `## Config not reviewed` section is gone, and
the levels reflect the corrected components. `.slop-dr/config.json`, `.slop-dr/judgement.md`, `.slop-dr/hunt.json`,
`.slop-dr/.gitignore`, and `.slop-dr/levels.json` belong in git; `audit.md` and `audit.json` are
git-ignored on purpose, so parallel branches do not conflict on them.

Every audit also writes `.slop-dr/levels.json`: each component's level and passing and
applicable counts per layer, with no timestamps, rewritten only when a number changed. Tell the
person to commit it whenever `git status` shows it changed. The risk tier reads it from the base
branch, and until the base branch has one, every pull request that touches a component reports
`levels unknown` on its `would be 0` line.

## 3. Report the result

The sections this step quotes beyond the default report (the Guardrails table, Next steps, Since the
last audit, What can be exercised, Review process, Code outside its component's stack, the metrics)
are in `audit.md` only after `slopdr audit --full --repo .`; run it once before this step.

Tell the person, in plain language:

- **The counts first**, from the `## Guardrails` table: one row per component and one column per
  layer. Each cell reads `<passed> of <applicable> (level <n>)`, such as `5 of 7 (level 0)`: how
  many of that layer's checks that apply to the component pass, then the level. Lead with the
  counts, because they move with every guardrail added. A `-` means no check applies to that
  layer. Layer 1 is the codebase itself (module boundaries, banned APIs, suppression comments),
  layer 2 is deterministic checks (linter, type checker, custom rules, the ratchet), and layer 3
  is verification (a verification skill per component, with a doctor command, map files, and the
  verification runner in CI). For a kind with no verification adapter (`library`,
  `native-app`), whose only scored layer 3 check is `l3.verify_in_ci`, the layer 3 cell reads
  `tests run in CI` or `tests not run in CI` instead of a level: say that, not a level number.
- **Next steps**: the lines of `## Next steps` in `audit.md`.
  Each names, for one layer, the failing check ids at the lowest failing rung, and every
  component that same step applies to, such as `svc layer 2 -> level 1: l2.typechecker_configured`
  or `api, web layer 1 -> level 1: l1.banned_api_list`. Quote them, because they say
  which checks would move the level, which the counts alone do not. A line ending `(the level
  stays at <n> until the checks under Could not tell are settled)` means fixing it is not enough
  on its own.
- **Could not tell**, when that section is there: each line is a check the audit could not
  judge, with why and how to tell it. Such a check is not a failure and is never a next step or
  a gap, but it earns no credit and holds its layer's level. Go through each with the person and
  settle it. **One rule decides between `tools` and `declared`: try `tools` first, re-run, and
  declare only what is still unknown.**

  1. **`tools` first**, when CI runs the linter, type checker, or boundary tool through a
     command the audit does not follow (a task runner or `make` target such as `nx affected`,
     `turbo`, `bazel`, `moon run`, a package-manager script runner, or a script). Read what that
     command runs for this component, and the tool's own excludes (`[tool.ty.src] exclude`,
     pyright `exclude`, ruff `extend-exclude`, ESLint `ignores`): a tool that excludes all of this
     component's files never runs on them, so declare a fail citing the exclude line. When it
     runs the tool on this component's own files (partial reach: step 2 of declaring), name the
     command in the component's `tools` (any stack) in `.slop-dr/config.json`, exactly as CI runs it. The
     audit then looks for that command in CI on every run, so the result stays re-checked
     automatically. Example: `.github/workflows/ci.yml` runs `moon run lint`, and the `moon.yml`'s
     `lint` task runs `ruff check .`, so for component `api`:

     ```json
     "tools": {"linter": "moon run lint"}
     ```

     Do the same for a tool whose config the stack cannot read (a `.golangci.yml` in a
     `generic` component: `"linter": "golangci-lint"`). Never add a `tools` entry for a command
     that does not run the tool: that is a fail, and it is declared below. When one script runs
     several tools, name that script for each tool it runs (`"linter": "scripts/check",
     "typechecker": "scripts/check"`). A `tools` entry also counts for the matching
     `*_configured` check, so it settles `l2.linter_configured` or `l2.typechecker_configured`
     too. A script, `make` or `task` target whose steps run a type checker or linter is named, whatever its name
     (`pnpm check` running `tsc --noEmit`, `task build` running `vue-tsc`, `make dist` reaching `go build`). Never name a
     build command under `typechecker` or `linter` whose only check is a bundler's or framework's own (`vite build`,
     `next build`, `ng build`; step 2 of declaring says which check): declare instead. Go's and Rust's compilers are their type checkers, so `go vet`, `go build`, `go test`,
     `cargo check`, `cargo build`, `cargo run`, `cargo clippy`, `cargo test` and `napi build` (each compiles the crates it
     names; `napi build` runs cargo on its `Cargo.toml`) are the type checker, not build commands. At a workspace root
     that is also a package, `cargo clippy` without `--workspace` or `--all` lints that package, not the members it
     does not depend on. Never name a command that takes a matrix value
     (`poe --directory ${{ matrix.package }} mypy`): it runs once per matrix row (after `include` and `exclude`) and
     reaches only the components a row names, which a `tools` entry cannot say (a run line that is wholly `${{ matrix.command }}` with fixed rows is read as each
     row's command, like any command). Declare instead:
     a pass cites the run line, then the row naming this component as its own hop, then each hop
     after it (the recipe of a `make` target the row runs is one); a fail cites
     the matrix that leaves it out. A matrix computed at run time (`fromJson(needs.<job>.outputs.x)`)
     with fixed `include` rows names a component only through those rows: a pass cites the fixed row,
     and the run-time part never backs a fail. A run-time matrix that only picks versions
     (`python-version`), never paths or packages, reaches every component its run line reaches: with one `**`
     component, a pass cites that run line. The same holds for a project list computed at run time
     (`nx run-many --projects="$AFFECTED"` fed by an nx or turbo affected script): declare from the
     target this component's own scripts or `project.json` define, never a `tools` entry.
     `nx affected --targets=a,b` runs the targets of those names in each affected project; a
     `package.json` with `nx.includedScripts` makes only the scripts it lists targets, so cite that list.

     A linter config for other files sets up nothing for this component, whatever the reason
     says: a sibling's ESLint config for a Rust or Go component, `.flake8` for a folder with no
     Python file, or a config that reaches only a few glue files in another language (the
     `guest-js/` of a Rust crate). Never name a `tools` linter from it. With no linter set up or
     run in CI for the component's own languages (shellcheck needs no config; read the lint driver CI
     runs, such as `tools/lint` running `puppet-lint`), declare `l2.linter_configured` a fail, citing that config's
     file globs (`files: ["**/*.ts"]`) or the language it lints; which languages a linter reads
     is part of the audit's tool knowledge, not memory.

     When CI runs tox or nox, read only the envs that CI run selects: `-e <envs>`, `-f <factor>`
     (the envs whose name contains the factor), or, with neither, the `TOX_ENV` or `TOXENV`
     variable in the step's or job's `env:` (nox: `-s <sessions>` or `NOXSESSION`); only with
     none of these does tox run its `env_list` (nox its default sessions). An env CI does not
     select (a `docs` env when CI sets `TOX_ENV: py3.x`) runs nothing for the check.

     A linter the audit does not read (`standard` or `dprint check`), or a package script named
     `lint` that runs no tool the audit knows, that CI runs on the component's files leaves
     `l2.linter_configured` under `## Could not tell`, not failed. Read what it runs: when it is a
     linter, name the command in `tools` (`"linter": "standard"`), which settles `l2.linter_configured` and
     `l2.linter_in_ci` together; declare only what is still unknown after the re-run.
  2. **Split** a component whose line says configs sit below its root: it spans several
     packages that each carry their own config, so give each configured package its own
     component with its own `paths` (step 2).
  3. **Re-run** `slopdr audit --repo .`. Each line settled so far becomes a plain pass or fail.
     If a result the `tools` entry gives is one you read as wrong (the audit attached the
     command to a tool that is switched off, say), remove the entry and declare instead. The
     same holds when any `tools` command (a task runner such as `turbo run lint` or `nx run-many`,
     or a plain package script such as `npm run lint`) turns into a fail that says the tool `does
     not reach` this component, while what it runs does reach this component's files (this
     package's own script in its own folder, or `eslint .` from the root of a root component):
     that fail is wrong, so remove the entry and declare from the hops you read.
  4. **Declare** only the lines still under `## Could not tell`: the checks `tools` cannot
     express (`l3.verify_in_ci`, `l2.linter_configured`, `l2.typechecker_configured`,
     `l2.typechecker_strict`), another CI system's config, and a command whose run you read
     but that does not run the tool (a declared fail). Follow the steps below.

  **Declaring what the audit could not tell.** For each line still under `## Could not tell`,
  in order:

  1. Read what the line names: the other CI system's config (such as `.circleci/config.yml`),
     the script, task, or action an opaque command runs, and what that runs in turn. Commands
     that cannot run a check are already read as inert and never named: variable assignments,
     formatters (`prettier`, `oxfmt`, `biome format`, `dprint`, `ruff format`, `black`, `isort`,
     also with `--check`: they lint nothing, so never name one as the `tools` linter), `pip` and `uv pip` commands, `docker` commands other than a build (see Docker builds), `python -m build`, `uv build`,
     `uv venv`, `twine check` and `upload`, shell comments, `vite build` with no checker plugin,
     and Python or Node scripts in the repo that cannot start a program. The reason names first
     the commands that reach the component and look like the check. Unrendered template text in a
     reason (`{{ ... }}` outside `${{ }}`) is never named, and nor are build and publish steps;
     when only those are left it names their workflows. A line `on a task named by a template` means a task
     runner's task name is template text (such as a mise `depends`): read the task definition
     and the step that runs it. The commands the line names are where to start, not the list, and
     can be wrong (a script from another package's `package.json`): check each against its file, and
     read every push and pull-request workflow and what each step reaches, because the step that
     really runs the tool (or that proves it never runs) may be one the reason does not name.
  2. Decide whether the tool the check is about runs for this component, where "the tool" is:
     - for `l2.linter_in_ci`, `l2.typechecker_in_ci`, `l1.boundaries_in_ci`: the linter, the
       type checker, or the boundary tool, run in CI on every change (every push or pull
       request, not a manual or scheduled job) on this component's files. When it reaches only
       some of them, pass only when the component's own config or script runs the tool on part of
       its own source (say in plain words what it misses); fail when it reaches only a nested
       package the component holds (`root` whose only linted files are `packages/testing`). A
       package listed in the component's reviewed `paths` is its own source, never a nested
       package. Another package's checker or tests reaching this code through imports never give
       partial reach: they count only when they cover all of its non-test source (a consumer's `tsc` over a
       package whose entry re-exports every file), so a consumer importing `src/index.ts` but not
       the package's `cli.ts` or `generate.ts` leaves a fail. `pull_request_target`
       is a pull request. A workflow that runs only when a pull request gets a label (`types:
       [labeled]`, or a job `if:` on the label's name) is a conditional job, and counts. A step with
       `continue-on-error` does not count, so a tool that runs only there is a fail, unless a later step
       without it fails the job on that step's outcome (`steps.<id>.outcome == 'failure'`, then `exit 1`):
       that is a gate, so declare the pass and cite that later step as the last hop. A job without it
       counts even when a comment calls it informational and an all-required aggregator job leaves it
       out (branch protection is unreadable): declare the pass, and tell the person it may not be a gate. Before
       deciding a boundary or linter check, find which tool really enforces the rule: any
       config that names it for this component (a dependency-cruiser config,
       `eslint-plugin-boundaries` or `import/no-restricted-paths` in an ESLint or oxlint
       config, import-linter contracts), not only the tool the reason names, then follow that
       tool's run. A config whose rules only warn enforces nothing, unless CI fails on
       warnings (`--max-warnings 0`). Nor does a golangci-lint run limited to uncommitted changes (`--new`,
       `--new-from-rev HEAD`): on a CI checkout it can never fail, so declare a fail citing that flag. One limited to a
       pull request's changed lines (`--new-from-rev origin/main`, `only-new-issues: true`) gates those lines: a pass, saying so. For the type checker:
       - a script that is only `tsc` (`"build": "tsc"`) or `marko-type-check` (`mtc`, tsc for Marko
         files) is the type checker, whatever its name;
       - a tsup or tsdown build with `dts` type-checks every file its `dts` entries import
         (`dts: true` uses the build's `entry`). Files no entry imports (a CLI) and nothing else
         checks are partial reach: pass, and say what it misses. A tsdown (rolldown-plugin-dts) build
         whose tsconfig sets `isolatedDeclarations: true`, or with `dts: {oxc: true}`, writes the
         declarations from syntax alone and checks no types: it is no type checker. When that setting may come
         from an `extends` base not in the repository, leave the check unknown (the base rule below);
       - `ng build` type-checks the whole Angular app its tsconfig reaches, and fails on a
         type error: it is the type checker for those files. `next build` is too, unless
         `typescript.ignoreBuildErrors` is `true`. With `next` 15 or older (the version in its `package.json`)
         and an ESLint config, `next build` also runs ESLint on `app`, `pages`, `components`, `lib` and `src`
         (or the `eslint.dirs` its next.config sets), unless `eslint.ignoreDuringBuilds` is `true`: it is
         the linter in CI for those files. From `next` 16 on, `next build` lints nothing;
       - a type checker that a test plugin or type-test runner runs only on test fixtures, snippets
         or type-test files (pytest-typing `typing_checkers`, pytest-mypy-plugins, tstyche's
         `testFileMatch`) does not check the component's source, even when those files sit in its
         `paths`. Type tests do check the hand-written declarations they import: for a JavaScript
         package whose types are hand-written `.d.ts` files (`fastify.d.ts`, `types/*.d.ts`), those
         are its typed source, and the type tests' tsconfig and CI run are its type checker. Nor
         does a rollup `dts` bundler, `vite-plugin-dts` (it logs type errors, fails no build) or
         typedoc check source;
       - a test runner or docs build that only transpiles TypeScript (Playwright, Cypress, `@swc/jest`,
         vitest, `docusaurus build`, `astro build`; only `astro check` type-checks) does not type-check;
       - ts-jest type-checks the files its tests import (a type error fails the test): partial reach, so
         pass and say what it misses. With `isolatedModules: true` (in its ts-jest options or in the
         tsconfig it uses) or `diagnostics: false`, it only transpiles and is no type checker;
     - for `l3.verify_in_ci`: for a component whose kind has a verification adapter (`ui`,
       `agent-pipeline`), `.slop-dr/bin/verify.py` run in CI; the audit always reads that, so it
       is never unknown and never declared. For any other kind, the component's own test suite,
       run in CI on every push or pull request; a coverage wrapper (`nyc`, `c8`, or `coverage
       run`) running the test command counts as running the tests, and so does a runner that
       on pull requests tests only the packages a change touches (`llama-dev test`, `nx
       affected`, `turbo --filter=...[origin/main]`), when it reaches this component's package
       and its tests. Its own suite is the tests written to check this component's code, wherever
       they sit: in its `paths`, or in a folder or package the config gives another component (a
       `test/` that sources its `shell/` scripts, a package's tests loading `scripts/runner.py` with
       importlib or calling the Rust binding split out of that package). An own suite passes even
       when it leaves some of the component's files untested (helper scripts too); say what it
       misses. Only tests written for another component's code, reaching this code through it,
       must check all of this code to count: exercising part of it (one parser of several) is no
       suite for it. A shared integration test that drives several packages in turn (one case per
       reporter, plugin or adapter) is written for the host: it is no package's own suite, and
       when a package has test files of its own that no CI step runs, declare a fail citing the
       step that skips them (tdd-guard: five reporters). A test that only reads its source as text (asserting
       on what `MainActivity.java` contains), or a build of it, runs none of it (nor do lint, render or schema checks of an infra
       component: `helm lint`, `helm template`, kubeconform; nor a docs site's build or a scanner of
       its built pages, such as afdocs) and is not its test suite. Tests that run a committed build artifact made from it (a checked-in `.wasm`
       compiled from C) test only that artifact: unless a CI step rebuilds it from this source
       before the tests run, a source change is never tested, so declare a fail citing the test
       step and the line that loads the committed artifact. Nor is test tooling tested by being run: a test driver script CI runs (one that
       starts the product and checks it, such as `termux.sh` or `tools/test-e2e.sh`) tests the
       product, not itself, and a package that other packages' tests import only to use (test
       helpers, fakes, an error class) is used by them, not checked. Such code passes only through a
       test that checks its own behaviour (a test that runs `install.sh` and asserts on the result,
       even only that the binary it installed runs `--version`; a setup step installing what later steps use tests nothing).
       Test files of its own that CI runs under a test runner (`node --test consumer.test.mjs`)
       are its test suite, whatever they exercise. For a component that is itself tests (an e2e
       package, `test/**`), this wins: its runner config and helpers need no tests of their own. The
       same holds for a benchmark crate or package: CI running its benches (`cargo test --benches`, which runs
       each `[[bench]]` once) runs its suite; only building them (`cargo check --benches`, clippy) does not. Before
       declaring a fail, search the tests CI runs for this component's files;
     - for the layer 3 rows of the `api`, `cli` and `data-model` adapters: the file the check
       looks for in this component. For `l3.cli_runs_present`, a test that runs the built binary
       (assert_cmd, or `process::Command` in a harness) and compares its output for equality pins a run;
       a test that calls the CLI's code in process (`rootCmd.ParseFlags`, a renderer's string checked with
       `strings.Contains`) runs no CLI. For `l3.cli_error_cases`, a test or case that asserts a non-zero exit
       (`exit_code != 0`, `code(2)`); one that only fails on an error (`t.Fatal(err)`) asserts none.
       For `l3.api_contract_tests`, a test file that checks the
       component's requests or responses against its contract (schemathesis, openapi-core, Pact,
       ajv, `jsonschema.validate`); declare a fail when its tests hold none, citing a test file. `l3.api_contract_complete` is judged on the
       committed contract files, never on a document code builds at run time: when the repository commits only
       fragments (no `openapi` key) that code merges and fills in, leave it unknown;
     - for `l2.linter_configured`, `l2.typechecker_configured`, `l2.typechecker_strict`: the
       config line that sets the tool up (or turns strict on) for this component's files. A
       known tool that a CI workflow runs on those files with no config is already a pass
       (`no config file found`); its strict check then needs a config, or `--strict` on that
       CI run. A setting (`strict`, `isolatedDeclarations`) that only an `extends` base not in the repository
       could set cannot be read here: a version pinned in a lockfile is not its content, and memory is no
       evidence. Leave the check unknown, or declare from the person's answer (cite the `extends` line, their
       answer in plain words).
  3. Show the person the evidence and the declaration you propose. `evidence` starts with
     `<file>:<line>`, then the text that line says in backquotes; the audit re-checks that each
     backquoted snippet appears within 3 lines of that line. Quote the file, never the audit's
     reason text: a reason may add what the audit inferred (`TOX_ENV from env: selects ...`),
     which no file holds. For an "in CI" check (`*_in_ci`)
     the first file must be a CI config: a `.github/workflows` file or another CI system's
     config. For example, for component `web`:

     ```json
     "declared": {
       "l2.linter_in_ci": {"result": "pass", "evidence": ".circleci/config.yml:41 runs `npm run lint`",
                           "by": "agent", "date": "2026-11-23"}
     }
     ```

     When CI reaches the tool through several files, cite each one as a hop, joined by ` → `
     (or `->`): each hop is its own `<file>:<line>` followed by its own backquoted snippets,
     and each is re-checked against its own file. A hop starts only after an arrow: a second
     `<file>:<line>` written in prose stays part of the hop before it, and its snippets are
     checked against that hop's file, so give each file its own hop. Prose after the last hop is
     checked against the last hop's file; keep backquotes out of it:

     ```json
     "l2.linter_in_ci": {"result": "pass",
                         "evidence": ".github/workflows/ci.yml:40 `mise run lint` → mise.toml:12 `eslint .`",
                         "by": "agent", "date": "2026-11-23"}
     ```

     A declared fail has no line that runs the tool, so cite the step that reaches the component
     and quote what it runs. When no step reaches it, cite what leaves it out: the path filter
     or matrix that omits it, the tool's exclude line, the workspace file a recursive runner reads
     (`pnpm-workspace.yaml`) that does not list it, or the only workflow that names it and its
     manual trigger. When a step reaches the component but the tool runs only in another, cite
     the tool's chain as hops and name the reaching step's file and line in plain words after it.
     A `*_configured` fail where no config for the tool exists cites the step that reaches the
     component (or its `package.json` scripts) and says in plain words that no config covers it.
     When nothing in CI names it at all, cite the step that runs the tool on
     other folders or components (the hops of their test step) and say in plain words that this
     one is not among them:

     ```json
     "l3.verify_in_ci": {"result": "fail",
                         "evidence": ".github/workflows/ci.yml:31 the only test step runs `pytest tests/unit`",
                         "by": "agent", "date": "2026-11-23"}
     ```

     Every backquoted span is re-checked as text that must appear within 3 lines of the line
     cited, so backquote only what is there, character for character: a command quoted from
     `package.json` keeps the file's escapes (`\"`), so quote a part of it that has none. Name what is missing (a script, a task, a tool) in
     plain words, never in backquotes.
  4. When the person agrees, add it under that component's `"declared"` key in
     `.slop-dr/config.json`, with `"by": "agent"` and today's date as `YYYY-MM-DD`. Only a check
     the audit can report as unknown can be declared: `l1.boundaries_in_ci`, `l2.linter_in_ci`,
     `l2.typechecker_in_ci`, `l3.verify_in_ci`, `l2.linter_configured`,
     `l2.typechecker_configured`, `l2.typechecker_strict`, the three rule checks
     (`l1.banned_api_list`, `l1.boundaries_declared`, `l2.custom_rules_present`), and the layer 3 rows the `api`, `cli`
     and `data-model` adapters report unknown (`l3.api_contract_present`, `l3.api_contract_tests`,
     `l3.api_contract_complete`, `l3.cli_runs_present`, `l3.cli_error_cases`,
     `l3.dm_schema_found`, `l3.dm_migrations_apply`, `l3.dm_property_tests`).
  5. Run `slopdr audit --repo .` again and confirm the check now shows as `pass (declared)` or
     `fail (declared)` and is listed under `## Declared`. If it says `declaration stale`, fix the
     hop it names: its file and line, or a backquoted snippet, which must appear within 3 lines
     of that hop's line. The usual causes: a cited line more than 3 lines from one of its
     snippets (cite a line between them), or a backquoted span in the prose after the last hop.

  Declare `pass` only when you can point to a line that runs the tool on this component's files.
  Declare `fail` when you read everything CI runs for the component and none of it runs the tool.
  When you cannot tell either, leave the check unknown and tell the person so. Never declare from
  memory, or from what the tool usually does in projects like this one: only from a line you read
  in this repository.

  - **Rule checks (`l1.banned_api_list`, `l1.boundaries_declared`, `l2.custom_rules_present`).**
    Under ESLint or Oxlint the audit reports these three as unknown whenever it found no rule
    itself (its reason says the lint config `needs a read`), because the config may extend a
    shared package, load a plugin, or scope a rule by `files`, and what counts is a judgement.
    A pass the audit computed stands: do not re-judge it. For the unknown ones:
    1. **Group the components by the config that reaches them**, and decide once per group.
       Start from the lint command each package runs (its `lint` script, the root script, the CI
       step) and find the config that command loads: a package with its own config does not get
       the root one, and a root config covers a package only when the root lint run reaches its
       files. Then read that config to the end: every `extends`, every shared config package
       inside the repository, every plugin it loads from the repository, and each block's
       `files`, `ignores` and `overrides`. A config no command loads counts for nothing.
       Look at every linter CI runs, not only the package's own `lint` script: a second linter
       run over the whole repository (a root `oxlint` beside per-package ESLint) reaches the
       package too, and a check passes when any run that reaches the component's files holds the
       rule. The audit's reason may name the wrong linter for a package that carries two configs.
    2. **Decide each check for the group**, by the rows for these ids in `docs/audit-checks.md`
       and, for a tool or form the docs do not name, by what the check is for:
       - `l1.banned_api_list`: a rule at error that bans named APIs, imports, globals or syntax
         (`no-restricted-imports`, `-syntax`, `-globals`, `-properties`, or a rule of the
         repository's own plugin that bans a named import) and applies to files this component
         owns. A rule at `warn` counts only when the lint run fails on warnings
         (`--max-warnings 0`, `--deny-warnings`). The list must be the repository's own: a stock
         rule of ESLint core or of a published plugin with its default list (`no-eval`,
         `ban-types` with no options, a plugin's built-in deprecation rule) is not one.
       - `l1.boundaries_declared`: a rule that keeps one area of the repository out of another
         (`no-restricted-paths`, eslint-plugin-boundaries, a restricted-imports rule naming the
         repository's own packages or folders, a monorepo tool's enforced boundaries that CI
         runs). A ban of a third-party package is a banned API, not a boundary. A monorepo
         tool that fails CI when a package imports a workspace package it does not declare
         (`turbo boundaries`, also without tags; Nx `enforce-module-boundaries`) counts for the
         workspace packages it checks. A rule about how a package is imported (no deep `/src/`
         paths, entry points only, no barrel files) does not: it says nothing about who may
         import whom. Nor does a ban that names folders the repository no longer has.
       - `l2.custom_rules_present`: a rule written in this repository (a local plugin or rule
         file the config loads) that is switched on for files this component owns. Published
         plugins and presets do not count. A plugin that is loaded but has no rule switched on for
         the component's files does not count for that component, and a repository-wide checker
         that guards one folder is not a custom rule for every other component. A checker
         script CI runs that fails on a finding is a custom rule for the files it scans when it
         fits the docs' checker-script form (it parses the source: an AST walk or a parser
         library). A test CI runs that parses the source and asserts on it (an AST walk, an
         import-graph test) and is named for the rule it holds is credited by the audit itself, for
         Python and Go too (and for `l1.boundaries_declared` when it asserts imports; the form is in
         docs/audit-checks.md): its pass stands; one the audit left failing is still a close call. A plain grep or
         regular-expression scan, or a unit test that scans source with no parser, is a close call
         to put to the person. It is not a boundary or a banned-API list unless the
         docs name its form.
    3. **Declare** each one as in steps 3 to 5. For a pass, cite the rule's own line
       (`path:line` with the rule's name backquoted). For a fail, cite the line of the config
       that the component's lint run loads (its `extends` or `rules` line, or in a flat config
       the line where the exported array or its shared rules object starts) and say in plain
       words what you read to the end. When no lint run reaches the component at all, cite the
       line of the lint command that shows its scope, or the component's `scripts` line.
       Components that share a config share the evidence line.
       Two reasons name their own read. "configures dependency-cruiser, and the audit read no
       depcruise command with path targets": open the script that starts depcruise, find the
       folders it scans, and declare a pass only for components with files under them, citing
       the line that holds the targets; a fail for the rest. A folder no lint run reaches (the
       lint script names `./src` and the component sits beside it): the config's rules do not
       apply there, so declare a fail citing the lint script's path arguments, unless another
       run reaches it.
       The report folds the three checks into one line when the same components wait on them;
       each still takes its own entry. A declared pass for `l1.boundaries_declared` makes the
       next run ask for `l1.boundaries_in_ci`: add that entry in the same edit, from the CI line
       that runs that lint or boundary command, so one re-run settles both.
    4. **Leave a close call unknown and put it to the person**: a rule that half fits the check,
       a pass that rests on a single weak rule, or a config that extends the organisation's own
       published config package that is not in the repository (it may hold project rules you
       cannot read). A well-known public preset (`eslint:recommended`, airbnb, standard, antfu,
       a framework's own preset) holds no project rules: extending one is no reason for unknown.
       Say which reading you lean to and why. A wrong pass costs more than an unknown. A pass the
       audit computed that looks wrong to you cannot be declared over: tell the person in words.

    5. **Look past the lint config before a fail.** Search the component's tests and scripts for
       files that read source and assert on it (a test that walks `src/`, parses imports and
       fails on a banned one; an architecture test). Several such tests that CI runs are the
       repository's own rules: do not declare a fail from the lint config alone while they
       exist. One that parses the source (an AST or import parser) is a custom rule for the files
       it scans, and a banned-API list or a boundary when that is what it asserts; several text
       or regular-expression scans that each fail on a named import, API or folder crossing are
       the close call of step 4. This is about tests that enforce a code rule. A test that reads
       source to check data (translation keys present in every locale, a list kept in sync, a
       version string) enforces no rule, and one lone regular-expression scan is not a rule set:
       neither holds a check unknown, so declare the fail. A plugin that only sorts or groups
       imports is neither a boundary nor a banned-API list. In a flat config built in one place
       and exported in another, the line to cite for a fail is where the array is built.

  - **A CI system the audit does not read.** When every line under `## Could not tell` rests on
    one CI system's files the audit names as unread (its own pipeline folder, a `.gitlab-ci.yml`),
    a `tools` entry settles nothing: read those files and declare each check from them, pass or
    fail, with the pipeline file as the first hop. Read the pipeline that runs on pull requests
    or pushes, not the one the reason happens to name (a release or tag pipeline gates nothing
    before merge). An unread file that holds only build, image or deploy jobs (also through an
    `include:` of another project's template named for them) blocks nothing: declare from the CI
    that is read.
  - **Which runs count as CI.** A workflow that starts only on a tag push, a release, a
    schedule or a manual dispatch runs after the merge or never for a pull request: it backs no
    pass. A run whose package list is built at run time from the files a change touches (a turbo
    or Nx filter in a variable) still runs the task for each package when that package changes:
    judge the task by the package's own script, and say so in the evidence. A generator followed
    by `git diff --exit-code` checks that generated files are current; it is no test of the
    generator script. One wrapper script that reaches several components with different tools
    (a lint script that fans out to golangci-lint, ESLint and shellcheck) fits no `tools` entry:
    declare each component's check with the workflow line, then the wrapper's line for that tool.
  - **A gate that lives elsewhere.** When the repository itself says its pull-request checks run
    in another repository or service you cannot read (a migration note, a contributing guide, a
    workflow that only forwards the pull request), that is CI outside the repository: leave the
    in-CI checks unknown and tell the person once, naming the document line. The rule that
    another repository's pipeline blocks no fail is for a pipeline that tests some other code.
    A public mirror whose own workflows run nothing on pull requests, with no such statement, is
    judged by what is here: fail.
  - **Commands reached indirectly.** `docker exec <container> <command>` and `docker compose
    run|exec <service> <command>` run that command: judge it as written, for the component whose
    files the container holds (the mounted or copied folder). npm and yarn classic run a
    `pre<script>` and `post<script>` beside the script CI names (`prebuild: tsc` type-checks
    when CI runs `build`); pnpm and yarn berry do not unless configured to. A build tool's hook
    that runs the checker (`onSuccess: 'tsc --noEmit'` in a tsup or tsdown config) counts when CI
    runs that build for the package: cite the CI line, then the hook line. golangci-lint
    type-checks the Go packages it loads, so its CI run settles `l2.typechecker_in_ci` for them.
  - **Whose tests an end-to-end run is.** A suite belongs to the component that holds its test
    files. An end-to-end suite kept inside one component (a client's cucumber or Playwright
    features) is that component's test run even though it drives the whole product. A smoke run
    that installs or starts the product and checks it answers (an installer script followed by
    a curl of the welcome page) is no test suite of the scripts it happens to execute: it backs
    no `l3.verify_in_ci` pass for a shell or packaging component.
  - **CI outside the repository.** Never declare `fail` for an "in CI" check while a CI system
    may run outside the repository: pre-commit.ci (a `.pre-commit-config.yaml` whose hooks
    include the tool, a README badge or link to `pre-commit.ci`, or `pre-commit-ci[bot]`
    commits), another CI service named by a badge (a build, coverage, or translation service
    such as Depot, Codecov, or Crowdin is not one, nor is a code-analysis service such as Codacy, SonarCloud, Code
    Climate or DeepSource: it backs no pass and blocks no fail), or a CI bot's commits. A deploy preview
    (Vercel or Netlify: a `vercel.json`, a `netlify.toml`, a badge, or a comment that the host
    builds the app) is not CI, even when it runs `next build`: it never backs a pass and never
    blocks a fail. A bot the repo's own
    workflows drive (an app whose token a workflow mints with `actions/create-github-app-token`)
    or a coding agent's bot is not a CI system. Its settings live outside
    the repository, so an absence you read here proves nothing. Leave the check unknown and tell
    the person which system may run the tool; declare `pass` only from evidence in the
    repository (a `ci:` block, a badge line), or when the person confirms it. When the repository
    states what that system runs (a workflow comment `Vercel CI runs every task tagged` with the
    turbo.json `tags`), the statement counts both ways, per package: a pass cites it, then the
    tagged task this package runs through its own script (a package with no `test` script runs no
    tagged `test`); a fail cites it when no tagged task reaches the component. A pre-commit config
    blocks nothing when pre-commit.ci cannot add to what you read: its hooks for the tool are
    `language: system` (pre-commit.ci cannot run them), or an in-repo push or pull-request job
    already runs it with `pre-commit run --all-files`. A run in another repository's pipeline
    (named in a README or `AGENTS.md`) is not a run on this repository's changes: it blocks no fail.
  - **Third-party actions** (`uses: owner/action@v1`) cannot be read offline. Judge one by its
    name and the inputs the workflow gives it, never from what the action is said to do. The rule:
    `pre-commit/action` and `j178/prek-action` run the `.pre-commit-config.yaml` hooks: read each hook's
    `entry` (a `repo: local` hook too) and credit only hooks the step does not skip (`SKIP=` in its `env:`, a hook
    id or `--hook-stage` in `extra_args`); a pass cites the step, then the hook line. An action named for the tool
    (`golangci/golangci-lint-action`) runs it, at the root unless given a
    working directory, so a Go action stops at nested `go.mod` folders (see Recursive runners); an action whose name
    shows it is not a linter, type checker or test runner never backs a pass and never blocks a
    declared fail; any other action stays unknown. A reusable workflow from another repository
    (`uses: owner/repo/.github/workflows/lint.yml@main`) is judged the same way, and an input
    naming the tool's config or version (`golangci_path: .golangci.yml`) names the tool. Examples of the second kind, not a full list:
    security scanners (`zizmor`, `github/codeql-action`), coverage uploads (`codecov/*`),
    `docker/*` other than a build (see Docker builds; a `uses: docker://<image>` step is no action: it runs its `args:`, judged as
    that command), checkout, setup (`actions/setup-*`, `pnpm/action-setup`, `gradle/actions/*`),
    caches, artifact upload and download, labelers, and path filters (`dorny/paths-filter`).
    super-linter with any `VALIDATE_<LANG>: true` input runs only those (`VALIDATE_BASH` is
    shellcheck): it backs a pass for them and blocks no fail for the rest. Any action, even one
    that stays unknown, settles nothing for a component whose files its workflow's `on:`
    triggers, `paths:` filter, or a job `if:` on a paths-filter output leave out (`paths:
    ['**.md']` for Python code): it never runs for them, so it backs no pass and blocks no fail.
  - **Docker builds.** A Docker build of an in-repo Dockerfile (`docker build -f <file>`,
    `docker buildx build`, `docker/build-push-action` with `file:` or `context:`) runs that
    Dockerfile's `RUN` lines. A `RUN` that runs the stack's type check, linter or tests (`RUN go
    build`, `RUN pnpm tsc --noEmit`, a `RUN npm run build` whose script is `next build`) counts for
    the events the workflow runs on, as any step does; a build on push only is a post-merge run, and
    counts. A pass cites the build step, then the Dockerfile's `RUN` line as its own hop, then what
    that runs. A pulled image with no Dockerfile in the repository runs nothing for it.
  - **Path filters.** A workflow whose push and pull request `paths:` filters, or a job whose `if:` on a
    paths-filter output, match none of the component's own files never runs when only that component's
    files change, and neither does a reusable workflow it calls: it backs no pass and blocks no fail for
    that component, whatever it runs. When it is the only CI run of the tool or the tests, the check is a
    fail: the audit's detail then ends `CI skips <workflow>: <command> when only this component's files change`.
  - **Recursive runners** (`pnpm -r <script>`, `pnpm --recursive`, `pnpm run --parallel`, `yarn workspaces
    foreach`, `npm run --workspaces`, `turbo run`, `lage <task>` with its `lage.config.js` pipeline) reach workspace
    members only, and a member with no script of that name runs nothing (turbo's `dependsOn` aside, below). A folder the workspace
    file does not list is not reached, so they never back a declaration for it. A turbo root
    task (`turbo run //#lint`) runs the root `package.json` script once, from the root. `turbo
    run <task>` started in a package folder (`working-directory: ./frontend`) runs that package's
    script only, plus what its turbo.json `dependsOn` names in its dependencies (`^build` runs
    their `build`, not their `typecheck`). In any `turbo run`, a package with no script for the task
    still runs what `dependsOn` names in its dependencies (`^types` runs their `types`). A Go tool run in a folder (`golangci-lint run`,
    `go vet ./...`, or a reusable workflow given no working directory, which runs at the root)
    stops at every nested folder with its own `go.mod`: only a step run inside that module
    reaches it.

  The audit re-checks every declaration on each run. A declaration applies only while the audit
  itself cannot tell; when it computes a pass or a fail, that result wins and `## Declared` says
  the declaration is no longer needed, so remove it. A declaration whose file or line is gone, or
  whose backquoted snippet is no longer near its line, is stale: the check is unknown again.
- **Declared**, when that section is there: each declaration, its result, its evidence, who made
  it and when. Tell the person these results rest on a reading of the repository, not on the
  script, so a reviewer should check the evidence. A declared fail is a gap like any fail.
- **Since the last audit**, when that section is there: it starts `Compared with the audit at
  <short sha>.` when the previous audit recorded its commit; say which commit that is. Then the
  cells whose counts or level changed since the previous run, such as `svc layer 2: 2 of 5
  (level 0) -> 4 of 5 (level 0)`, and the checks that now pass or now fail. Quote them, so the
  person sees what their work changed. Cells and checks are compared only for components present
  in both audits; a component added or removed by a config change is listed once as `- new
  component: <name>` or `- removed component: <name>`. Report those as config changes, not as
  regressions: after a component is split or renamed, the new components' failing checks were
  failing before under the old component.
- **The levels, second.** The levels are rungs: 1 present, 2 enforced in CI, 3 enforced in CI
  with the ratchet in place. A level is the highest rung at which every check passes, so one
  failing rung-1 check gives a 0 even when most checks pass; that is why the counts come first.
- **What can be exercised**, when that section is there: per component with well-formed maps,
  how many mapped behaviours can be exercised in the standard setup and, for the rest, the reason
  codes the map files declare under `unreachable:`. It is information, not a check: it changes no
  level, but a high layer 3 level with most behaviours out of reach verifies less than it seems.
- **Review process (observed)**, when that section is there: the result of each review-process
  check, `review.pr_template` (the pull request template has testing, risk, and how-to-revert
  sections), `review.codeowners` (`CODEOWNERS` covers the workflow files, `.slop-dr/config.json`, and
  every sensitive component; the generated and vendored `.slop-dr/` files need no owner), `review.review_md` (a `REVIEW.md` exists), and `review.tier_in_ci` (a workflow runs
  `.slop-dr/bin/tier.py` on pull requests), with what a failing
  one means for this repo. These checks are observed, and so is any other check the report marks
  as observed: they are reported with their result, but observed checks never change a level and
  are left out of the counts. Say so, so the person does not expect fixing one to move a level.
  Branch protection is not readable from files, so no check covers it.
- **Warnings**: every line of `## Warnings` in `audit.md`, when the section is there, with what
  it means for this repo (for example, a ratchet that runs only on pull requests in a repo that
  pushes straight to its branch checks nothing). Report in particular the warnings about CI jobs
  that are conditional (`if:`), steps or jobs with `continue-on-error`, and workflows that run
  only on manual or scheduled triggers (a reusable workflow whose only trigger is
  `workflow_call` is not one). A conditional job counts, but it runs only for some
  changes, so a pass marked `(in a conditional job)` is a gate only when that condition holds;
  a job whose condition is `false` or names only another event, and the other two kinds, are
  not counted as running in CI. Name the workflow files the warning lists and tell the person
  that a tool they rely on there may not be a gate. A warning is not scored, so it would
  otherwise go unnoticed.
- **Code outside its component's stack**, when that section is there: say which code is not
  checked by its component's stack and offer to give it its own component (step 2).
- **The top five gaps**: the first five entries of `gaps` in `audit.json`, in that order. They are
  already ordered: by priority (layers 1 and 2 weigh most), then prerequisites first (a missing
  linter or type checker comes before the rules that need one), then larger components first. For each, say what is missing and what the remedy
  means in practice for this repo, not just the remedy text. Layer 3 gaps (ids starting `l3.`)
  are closed with `/slop-dr:verify-init`, which sets up one component's verification.
- **The suppression finding**, when it is there, counts source and tests apart, and ends
  `... comments already fail CI (<tool> <setting>)` only for a setting the audit read on in a
  tool CI runs (mypy `warn_unused_ignores`, `strict` or `ignore-without-code`, ruff `RUF100`, pyright
  `reportUnnecessaryTypeIgnoreComment`, ESLint `reportUnusedDisableDirectives: "error"`, tsc for
  `@ts-expect-error`). Repeat that as it is; never say a suppression is justified or unneeded,
  which the audit does not know.
- **The metrics** that matter: the suppression comment count and the revert rate, which is the
  share of recent commits that are reverts. The line `Reverts answered by a ledger entry (last
  N): m of n` says how many of those reverts already became a ledger entry (one whose
  `source_ref` names the revert or the reverted commit). It counts only reverts with a `This
  reverts commit <sha>` line, so `n` can be lower than the revert rate suggests. When some are
  unanswered, `slopdr harvest --repo .` lists them, and `/slop-dr:encode` turns one into a check.

Say plainly that the levels summarise where guardrails exist (checks, CI enforcement,
verification); they are not a quality score for the code. A well-written repo can score 0, and a
poor one can score 3.

## 4. Hunt for gates that do not bite

Do this after step 2 and after declaring what you could under `## Could not tell` (an open line does not block it).
Hunt for gates that look enforced and are not, by reading only (step 6). Map what CI really runs first, as step 3
reads it: every workflow on `pull_request`, `merge_group` or `push` (and other CI systems' files), each job's `on:`,
`if:`, `paths:`, `needs:`, `continue-on-error` and matrix, and each command down to the tool (package scripts,
`Makefile`, `scripts/*`, tox or nox envs, pre-commit and git hooks); a `workflow_call` workflow runs on its callers'
triggers. Of a workflow that runs only on a tag, a release or a schedule, read its test and check steps and what its
build, publish or deploy jobs wait for. Then read the instruction files (`AGENTS.md`, `CLAUDE.md`, `CONTRIBUTING.md`,
`.cursorrules`, copilot instructions) and every tool config. Go through the classes in order. Each says what to open
and the shapes that count; an empty class is normal, and a fact that fits two classes takes the first. Each class asks
for every instance of its shape, not the first: hold every path filter, skip condition, tool config, generator and
package script against every CI command. Many instances with one remedy are one entry: `count` is the total, the claim
says it (`9 packages, 120 test files, run in no CI job`), the evidence cites the two or three largest, and `component`
holds most of them (`null` when they span components).

- **a. Too late or by choice**: workflow `on:`, job `if:` and `needs:`. A lint, type or test job with no
  `pull_request` or `merge_group` trigger (push to the default branch, `schedule`, tag, `workflow_dispatch` only); an
  `if:` that skips it on pull requests (a label, an actor, `github.event_name != 'pull_request'`, forks:
  `head.repo.full_name == github.repository`); a pass read from a committed hash or status file instead of a run; a
  release, publish or deploy job that neither `needs:` the test jobs nor runs them, or a branch it ships from that the
  test workflow's triggers leave out.
- **b. Tests no command selects**: list the test files per folder and per package, then each CI test command's paths,
  `testpaths`, `-m`/`-k` filters, `--ignore`, jest or vitest `testMatch`/`projects`, a test script's `find` roots,
  matrix rows. A folder or package none reaches (count its test files); a marker or variable that keeps tests off pull
  requests (`-m "not slow"`, `SLOW=true` only on push; count the marked tests); every skip condition (`skipif`,
  `importorskip`, an environment variable, `#[ignore]`, `t.Skip`, a `//go:build` constraint) against every lane's
  markers, environment and install lines, where a test whose condition no lane meets runs nowhere (count them); a
  suite only a release workflow runs.
- **c. Steps that cannot fail**: run lines, runner configs, scanners and hooks. `|| true`, `|| exit 0`, `set +e`, a
  pipe with no `pipefail`, `--exit-zero`, `--passWithNoTests`, `continue-on-error` (unless a later step fails on its
  outcome, step 3), retries on every test (`--reruns`, `--retries`, a suite-wide `retries:`), non-strict xfail, a skip
  list or pass floor in a file a change can grow, a budget or baseline a pull request can raise with no CI step
  comparing it to the base branch, a harness that counts skips as passes; a scanner that only uploads SARIF with no
  step that fails on its results, `semgrep` without `--error`, a check that prints a warning and exits 0; a hook
  script of several commands with no `set -e`, where only the last one's status counts (husky 9 already runs hooks
  with `sh -e`).
- **d. Configured, never run**: each tool config (`deny.toml`, `.rustfmt.toml`, `.golangci.yml`, `mypy.ini`,
  `.importlinter`, `codecov.yml`, a second `.pre-commit-config.yaml`) and every package's `lint`, `typecheck` or
  `test` script against every CI command. One no command reaches (a local target or hook the instruction files tell
  agents to run still counts); a pre-commit hook CI skips (`SKIP:`) or runs at another version or with other
  arguments; a coverage floor switched off (`informational: true`); a doc that says a check runs where no CI command
  runs it; a generator (`go:generate`, protobuf or thrift IDL, OpenAPI or GraphQL codegen, an ORM's migration
  generator, a `generate` script) whose output no CI step regenerates and diffs (`git diff --exit-code`) and no test
  compares: check each generator, and count the generated files.
- **e. Partial reach**: the lint and type-check commands' paths and the tool's `include`, `exclude`, `files`,
  `ignorePatterns`, against the component's folders. A tool given one folder of several (count the files left out); a
  step named type-check whose command checks no types (step 3 lists the tools that only transpile; a command it does
  not name and the repo does not settle is left out); rules at `warn` with no `--max-warnings 0`; a rule category
  switched off.
- **f. Unguarded judges**: only where the repo routes changes by path (CODEOWNERS, a risk or sensitive-path list).
  Workflows, check scripts, expected or golden files, `conftest.py`, baselines outside every route; expected outputs
  the docs say come from a reference that no CI step regenerates or compares.
- **g. Filters that skip**: every `paths:`, `paths-ignore:` and paths-filter output against every input its job tests:
  the packages its commands build and test, the files its tests read (fixtures, docs, schemas, example configs), the
  binaries or servers they start, shared packages. One the filter leaves out; a dependent that a change to its
  dependency never triggers.
- **h. Versions, targets and pins**: versions CI installs (`python-version`, `node-version`, toolchain files, image
  tags) against what the project declares (`requires-python`, `engines`, `rust-version`, `packageManager`, a linter's
  target version), and the OSes, build tags and features it ships (`*_darwin.go`, `//go:build`, `#[cfg(target_os)]`,
  cargo features, a release config's targets) against what a pull-request job builds. A declared version, OS, tag or
  feature no row builds or tests (a build-only row tests nothing), or a row on a version the project does not declare;
  per ecosystem, an install that ignores the lock (`cargo` without `--locked`, `uv sync` without `--locked` or
  `--frozen`, `npm install` where `npm ci` fits, `pnpm install` without `--frozen-lockfile`); a floating toolchain
  (`bun-version: latest`, a `stable` or `nightly` channel with no `rust-toolchain.toml`); a tool fetched unpinned
  (`npx`, `uvx`, `@latest`) where the repo pins one.
- **i. Prose rules nothing checks**: an instruction line with a checkable shape (never import X in Y, every function
  annotated, Conventional Commits) that no rule, test or hook checks; count with a search whether the repo already
  breaks it, and name in the remedy the rule that would check it (a lint code, a banned-API entry). A threshold, a
  domain constant, a style taste or a step for people is not one.
- **j. No end-to-end run**: the shipped artifact as it ships (the release binary with its build tags and embedded
  assets, the container image, the app factory) that no CI job builds and starts for one real request, where the repo
  already has what a cheap test needs (a fake model, a fixture server, a test client). One entry at most.

Leave out: the same fact `## Findings`, `## Declared` or Top gaps already states (one you read as wrong: tell the
person); a choice shown deliberate, where the instruction files, a comment beside the step or the job's name call it
advisory or name what replaces it (a merge-queue run, a blocking nightly) and the replacement does cover it, and for a
team that merges to main with no pull requests anything about pull request checks or reviews; a line that only states
the gap (`slow tests on master only`, `CI uses 3.13`) gives no reason, so report it and quote it; tests, tools and
checks of examples, samples, benchmarks, docs, or vendored or third-party code (`vendor/`, a nested copy of another
project); domain logic you cannot verify by reading (whether a floor or threshold is right); repository settings
(branch protection, required checks); code quality (step 5); and anything you cannot cite at a file and line you
opened. A claim you could not verify is left out, not marked likely.
A label or manual `if:` with a comment beside it naming cost, an optional run or a benchmark, or on a benchmark or
perf job, is deliberate: the audit drops such a class a entry itself, as it drops its own finding.

Write at most 10 entries to `.slop-dr/hunt.json`, a JSON list. Their order does not matter: the audit lists them with
its findings by group, then by how much code each covers, and you choose what leads below. With more than 10, keep those that cover the most code or tests; an auxiliary tool (an unused-code finder, a
formatter, a commit-message linter) counts least. Each entry has exactly these keys: `class` (`"a"` to `"j"`),
`component` (a name from the config, or `null` for the whole repository), `claim` (one sentence of at most about 20
words that becomes the headline, so its first clause must stand alone, its count first where countable, no
parentheses: `4 test files under deploy/ run in no CI job`, details after a semicolon), `evidence` (a list of at most
three items; each `<file>:<line>` then a stretch of that line's text in backquotes, character for character
(text that holds a backquote goes in double backquotes, ``No `print()` in `src/` ``; never escape one with `\`), leading spaces left out, hops joined by ` → `, as for a declaration in step 3), `count` (a number of
files or tests where the class says what to count, or `null`), `remedy` (the one change), `effort` (`"S"` under 30
minutes, `"M"` half a day, `"L"` more) and `confidence` (`"certain"` when you read every hop, `"likely"` when one hop
cannot be read, such as what a third-party action does). For an absence, cite the line that sets the scope (the `on:`
block, the `testpaths` line, the run line) and name what is missing in the claim, in plain words. Example, for an
invented repository whose `ci.yml` line 31 runs `pytest -m "not slow"` on pull requests while 64 tests carry
`@pytest.mark.slow` and only `nightly.yml` runs them:

```json
[{"class": "b", "component": "api", "claim": "64 tests marked slow never run on a pull request; only the nightly schedule runs them",
  "evidence": [".github/workflows/ci.yml:31 `pytest -m \"not slow\"`", ".github/workflows/nightly.yml:3 `schedule:`"],
  "count": 64, "remedy": "run `pytest -m slow` in ci.yml on pull requests that touch api/, or in the merge queue",
  "effort": "S", "confidence": "certain"}]
```

Then run `slopdr audit --repo .` again: valid entries join `## Findings` with `(from the hunt: <confidence>, effort
<effort>)`, and a malformed or stale one is listed under `## Hunt entries not shown` with why: fix or remove it.

Then read each `a rule written as prose, which a check could enforce` line of `## Findings` against the file and
line it cites. The audit cannot tell what the sentence is about; you can. Set a line aside when the sentence is not
a rule about this repository's code: an instruction for how an agent behaves while it works or talks (which tool to
call first, how to phrase a reply, how to treat dates, what to put in a message), a step for people, product
documentation; or when a test, lint rule or script that CI runs already enforces it (name it in `why`). Keep a line
you are unsure of. Write the ones you set aside to `.slop-dr/aside.json`, a JSON list of objects with exactly the
keys `line` (the `<path>:<line>` the report line ends with) and `why` (one sentence):

```json
[{"line": "AGENTS.md:127", "why": "tells the agent how to format its own task header, not a rule about code"}]
```

Only prose-rule lines can be set aside; the next run lists each under `## Prose rules set aside` with your reason.

Then choose the lead. The audit orders its lines by a fixed rule that knows nothing about this repository, and you
have just read it. From the lines of `## Findings` and Top gaps in the report you just produced (your hunt entries
are among them), pick the three a maintainer here should do first, in order, and write them to `.slop-dr/lead.json`:
a JSON list of at most three objects, each with exactly the keys `item` (the first words of the line as the report
prints it, 20 characters or more and enough to name one line; for a Top gap, the component and the check id:
`api l2.linter_in_ci`) and `why` (one sentence: what gets through unnoticed today, and why this comes before the
others). Choose by what the gap lets through, not by its count:

- First a gate the team relies on that does not gate the product's main code: tests or checks that never run on a
  change, cannot fail, or run only after the merge. Then code no checker reaches, then a missing checker.
- Between two, the one covering more of what the product ships and more likely to be tripped by an agent's change;
  then the cheaper one. Three unrun tests of the core path come before 200 unrun files of an SDK sample.
- Never lead with: a choice the repository shows is deliberate (an opt-in or costly suite with its reason beside
  it; a publish or deploy from a tag or release that runs no tests itself when the tagged commit already passed
  them on the main branch; a documented retry of a known flaky test); tests or tools of examples, benchmarks, docs, generated or vendored code; an auxiliary tool (a formatter, a
  spell checker, a commit-message linter, an unused-code finder); optional strictness; a prose rule; a line you
  read as wrong or overstated.

Pick fewer than three when fewer deserve it, and write `[]` when none does. Example:

```json
[{"item": "api: 64 tests marked slow never run on a pull request",
  "why": "the slow marks hold every database test, so a schema change merges untested"}]
```

Run `slopdr audit --repo .` once more: the picks are the headline, in your order ("Worth doing first", then Next
steps), and the rest follows the audit's own order. A pick that names no line is listed under `## Lead picks not
shown`: pick again from the report, or remove it. Pick again whenever the report's first lines change. A pull
request that fixes a picked item makes that pick name no line from then on, so in the same pull request edit
`.slop-dr/lead.json`: remove the fixed pick and choose again from the new report, or write `[]`.

Commit `.slop-dr/hunt.json`, `.slop-dr/aside.json` and `.slop-dr/lead.json`, and tell the person these items and their order are your
reading: the audit checked that the cited lines exist, not that the claims are right, and they change no level.

## 5. Add judgement findings

Read the code of each component and note design problems that no script can score: an API that
invites misuse, a module that mixes concerns, two ways of doing the same thing that agents will
copy at random. Agents imitate whatever patterns exist, so these matter, but they need judgement
and must stay out of the score.

Write them to `.slop-dr/judgement.md`, which is committed: one bullet per finding that starts
with `Judgement:`, names the component and file, and says what the problem invites agents to do.
For example:

```markdown
- Judgement: api, `src/orders/service.py`: `create_order` and `place_order` both write orders,
  so agents will pick one at random.
```

Then run `slopdr audit --repo .` again. Every run copies that file under the
`## Judgement findings` heading of `audit.md`, so the findings are kept across runs; `audit.md`
itself is rewritten each time, so do not edit it. To update or remove a finding, edit
`.slop-dr/judgement.md` and run the audit again. When you report the findings, say clearly that
they are judgement and do not change the levels.

## 6. Keep the audit static

Do not run the repo's linters, type checkers, or tests as part of the audit. The audit's value is
that it needs no installed dependencies or network and gives the same result for the same repo
state; running tools would make the result depend on the machine.

Do not edit `audit.json` by hand. It is the machine record of what the script found; to change a
result, change the repo or the config and re-run the audit.

## 7. Offer the next step

When the top gap is a layer 3 check (its id starts `l3.`), offer `/slop-dr:verify-init` for that
gap's component. It works on one component per run, so name the component.

Offer `/slop-dr:encode` for the top gap whose remedy names it (banned APIs, module boundaries,
custom rules). `encode` turns one correction the person keeps making into an enforced check, so
ask which recurring review comment or mistake fits that gap, and suggest one if the code shows
an obvious candidate. When the top gap is a setup step instead (a missing type checker, the
ratchet not in CI), explain the step and offer to do it. For the ratchet, `slopdr vendor --repo .`
copies the ratchet script into `.slop-dr/bin/` and, when it does not exist yet, writes
`.github/workflows/slop-dr.yml`. Then record the existing suppression comments with
`python3 .slop-dr/bin/check.py baseline --tool suppressions`, or the first CI run fails on them
(the ratchet also counts the hits the audit's count leaves out: the `@ts-expect-error` lines of
type-test files, test data, and matches inside a string); vendor prints a `note:` naming each
pattern that has comments and no baseline. Confirm `python3 .slop-dr/bin/check.py check` exits 0.
The workflow's dependency install steps (each drafted line ends `# slop-dr: drafted, check it`,
and a `# slop-dr: TODO` line marks one vendor could not read from the repo) must be checked
against, and filled in from, the repo's existing CI, and the person should review it before
merging. Last, run the repo's own lint, format, and test commands as its CI runs them (follow each
workflow's `run:` lines through `make` targets and package scripts) and confirm they are still
green: the vendored scripts carry `# ruff: noqa`, `# flake8: noqa`, `# pylint: skip-file`, and
`# fmt: off`, which those tools honour, but a tool that still reads `.slop-dr/` (an ESLint flat
config, Prettier) needs it excluded: `{ ignores: [".slop-dr/"] }` in `eslint.config.*`,
`.slop-dr/` in `.prettierignore`. A Ruff config that selects `PGH004` (through `PGH` or `ALL`)
flags the `# ruff: noqa` line itself; vendor's note then names the `extend-exclude` to add. Do not finish until they are green or the person has been told
exactly which command is red, on which file, and why.

When the repo is already hardened and the person wants periodic upkeep rather than the next
gap (what has decayed since the guardrails were set up: baselines, maps, ledger entries,
instruction files, the vendored scripts), offer `/slop-dr:garden`.
