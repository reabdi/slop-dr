# Changelog

Notable changes to Slop Doctor. Versions follow [semantic versioning](https://semver.org/);
while the version is below 1.0, a minor version may change behaviour.

When the vendored scripts change, target repos should re-run `slopdr vendor`. Entries that
require this say so.

## 0.43.0

Go and Rust audit fixes, most from a re-judging of 48 disputed results by three judges. See Measured below.

- **Go: custom rules run only by a local recipe.** When a golangci-lint config sets custom rules and no CI command
  the audit reads runs golangci-lint (only a local recipe such as a `make lint` names it), its ban list still
  counts, as for Rust's local-only lists, but `l2.custom_rules_present` is unknown instead of pass. A pass can
  become unknown; nothing new passes.
- **Go: depguard with no rules.** golangci-lint v2 with depguard enabled and no `rules` now gets an inert-linter
  finding: depguard then applies its default list and reports every import outside the standard library.
- **Prose rules count Go calls.** A rule banning a dotted call (``No `fmt.Println` outside `cmd/` ``) now counts
  the Go files that already call it, as for Python and TypeScript, and leaves out a folder the rule exempts. A line
  that starts with ``No `pkg.Call` `` is read as a ban in every language.
- **A hunt entry whose cited file changed is re-checked.** When a file a hunt entry cites changed after
  `.slop-dr/hunt.json` was last committed (committed later, or edited and not committed), the entry reads
  "(from the hunt; re-check)", names the file, and never leads.
- **Rust strict: cargo's warnings switch.** `CARGO_BUILD_WARNINGS=deny` on a CI cargo step that reaches a crate (in
  the command or the workflow's environment), or `[build] warnings = "deny"` in a `.cargo/config.toml` at or above
  it, now counts as warnings-as-errors, for strict and for making a clippy `disallowed-*` list gate.
- **Rust strict: unknown where the audit cannot read the flag.** With nothing else deciding, `l2.typechecker_strict`
  is unknown instead of fail when CI runs the workspace's own `cargo xtask` (a Rust program that may pass
  `-D warnings`), and when a CI command the audit cannot read visibly passes `-D warnings` or
  `CARGO_BUILD_WARNINGS=deny` (a shell function wrapping cargo, as in one Buildkite pipeline: the pipeline was
  already read, its wrapped commands were not).
- **Rust: a crate with no tests fails `l3.verify_in_ci`** even when a CI test run reaches it (a workspace-wide
  `cross test`). A pass can become a fail.

New ways to pass, each a place a wrong pass could come from:

- `l2.typechecker_strict` (Rust) passes on `CARGO_BUILD_WARNINGS=deny` in CI or `[build] warnings = "deny"` in a
  `.cargo/config.toml`.
- `l1.banned_api_list` and `l2.custom_rules_present` (Rust) pass on a clippy `disallowed-*` list that the same
  switch makes fail a CI build.

Measured. A re-judging of 48 disputed keyed results by three judges from other model families led to a ruling: 33
keys written before 0.40.0's Rust strict definition (warnings are errors), or wrong on cargo's package selection,
now expect fail, and one custom-rules key expects pass. On the ruled keys, 0.42.0 has 52 wrong passes and 118
wrong fails; with the Rust changes above, 51 and 101 (17 wrong fails and 1 wrong pass gone, none new), and 11
results move to unknown (ratatui's `cargo xtask` crates, atuin's wrapped Buildkite command). The two judged samples
(266 and 143 results) are unchanged.

On the 300 hand-keyed repos the Go and hunt changes alter no result. Against 0.41.0, 0.42.0's TypeScript strict change moved
five keyed results, all `l2.typechecker_strict`: four passes became fails where CI type-checks with a config that
the key judged strict through another path, and one new wrong pass (a component whose CI-named config is strict
while the key says the component's own code is not checked strictly). The fresh judged sample improved under the
same change (one wrong pass fewer), so it stays.

## 0.42.0

Fixes from a fresh, independently judged sample of the 0.41.0 audit (143 results the earlier fixes never saw).
Re-scored on the same stored verdicts, which the fixes were written against, so this is a regression check, not
a new measure: on that sample wrong passes go from 4 of 63 to 2 of 61 and wrong fails stay at 3; on the first
round's 266 results nothing changes (1 wrong pass, 6 wrong fails).

- **Rust.** A cargo `--manifest-path` (or `-C`) under a shell variable no longer reaches every crate when a `-p`
  names one: it reaches the named crates only, and a Windows `--manifest-path .\app\Cargo.toml` reaches that crate
  only, not the repo root's. A crate such a run passed before can now fail.
- **TypeScript strict follows the project CI type-checks.** When a CI command, or a package script CI runs, names a
  project (`tsc -p <config>`, `tsc --project`, `tsc -b <config>`), strict is judged on that config (with what it
  extends) for the files it checks, not on the nearest `tsconfig.json`. With several, every one must be strict.
  A pass becomes a fail where CI checks with a config that turns strict off (a `tsconfig.typecheck.json` with
  `"strict": false` beside a strict `tsconfig.json`); a new way to pass where the nearest config is not strict and
  the one CI names is.
- **A tsconfig.json elsewhere can configure tsc for a component.** A `tsconfig.json` outside a path root's
  ancestry whose `include` or `files` (relative to it) reach some of that root's files (a sibling app's
  `../../shared`) now counts for that root, judged like the nearest one. A new way to pass
  `l2.typechecker_configured`. Every root still needs one; files a program pulls in only by import are not followed.

New ways to pass, each a place a wrong pass could come from:

- `l2.typechecker_strict` passes where the nearest `tsconfig.json` is not strict but the config CI type-checks
  with is.
- `l2.typechecker_configured` passes on a `tsconfig.json` outside the component's folders whose `include` or
  `files` reach its files.

Known wrong results in this release:

- A component type-checked only because another program imports its files still fails
  `l2.typechecker_configured`: imports are not followed.
- A cargo run under a shell-variable `--manifest-path` with `-p` still credits the named crates even when the
  variable points at another checkout (a base commit).

## 0.41.0

Slop Doctor now works from Codex and opencode as well as Claude Code, and this release clears most of the wrong
results 0.40.0 listed. Re-scored on the same 266 judged results (stored verdicts, judges not rerun): wrong passes
stay at 1 (now of 117), wrong fails go from 7 of 115 to 6 of 114.

- **Codex.** The repository now also installs as a Codex CLI plugin (`.codex-plugin/plugin.json`,
  `.agents/plugins/marketplace.json`). The skills are shared; their text no longer assumes Claude Code.
  The reminder hook is Claude Code only.
- **opencode.** `slopdr install-agent opencode [--repo <dir>] [--remove]`, run from a clone, adds the five skills
  (one symlink to the clone's `skills/`) and five slash commands (`/slop-dr-audit` and so on) to opencode, and
  `--remove` deletes exactly those. No hook.
- **`prove` no longer writes under `.git`.** The tree hash stored each uncommitted file as a git object, which
  failed in a sandbox that mounts `.git` read-only (Codex's default). It now uses a temporary object store; the
  hash is the same.
- **Enforced skip and xfail patterns count like the others.** A pattern named in `enforce_patterns` now counts in
  the suppression-comments metric, in `l1.suppressions_ratcheted` (its hits need a baseline, so the check can
  turn from pass to fail until you record one), in the suppression hot spots, in `slopdr vendor`'s
  "no baseline" note and its upgrade baselines; `slopdr garden` no longer lists it under Observed.
- **Ledger source lines are found again after they move.** `slopdr ledger add` records `source_hash`, the hash of
  the line a `<path>:<line>` source_ref cites. When the line moves, the audit still lists the rule under
  "Already enforced here" at its new line, and `slopdr garden` reports `source_ref ... moved to line <n>`, or,
  when no line of the file holds the text, that the rule was reworded or deleted. Entries recorded before this
  release have no hash and behave as before.
- **Ledger `--tool` and `--rule` are documented**, including what to do for a rule only the team's own lint step
  runs (an import-linter contract): add a `generic` check entry. Garden's "has no check entry" line now names
  that fix.
- **`slopdr vendor` leaves a Ruff config alone when one of the repo's own check entries reads it** (its `paths`
  match the file), and prints the `extend-exclude` note instead. A repo checker that forbids exclude entries
  failed the ratchet on the line vendor added, and vendor added it back on every run after it was removed.
- **Rust audit.** A clippy `disallowed-*` list counts as a banned-API list when a local task runner (an `xtask/`
  crate whose source runs clippy with `-D warnings`) denies it. It does not count as custom rules
  on that ground, and the in-CI checks still need CI to run that runner.
  `cargo run -p xtask -- <task>` is followed like the `cargo xtask` alias. `--features`, `-F` and
  `--no-default-features` are read, so an optional path dependency a feature turns on (given, or a default one)
  counts as compiled. `cargo doc` steps are read: they credit nothing and are no longer unread commands.
- **Package scripts.** yarn and bun pass the words after a script's name on to it (`yarn test --coverage`), as
  npm and pnpm do with the words after `--`.
- The generic stack's old Rust code, replaced by the Rust stack, is removed.

New ways to pass, each a place a wrong pass could come from:

- `l1.banned_api_list` passes on a clippy `disallowed-*` list that only an `xtask` crate denies. Nothing in CI
  has to run it; the in-CI checks say so separately.
- A Rust crate behind an optional path dependency now counts as compiled, and so as reached by a CI lint or test
  run, when a feature named on the command or a default feature turns it on.

Known wrong results in this release:

- Six wrong fails remain on the judged set, all type-checker checks on TypeScript and Python components
  (configured, in CI, strict).
- The audit reports a ledger rule whose source line moved, but only `slopdr garden` reports one whose line is gone.
- pnpm is left out of the script-argument change: words after a script's name are still read as pnpm's own flags.
- Under opencode only the audit command was run end to end (versions 1.18.25 and 2.6.5, non-interactive); under
  Codex, `prove` and `verify-init` were not run past the point where they launch the application.

Upgrade notes: the vendored scripts did not change. Re-running `slopdr vendor` may now print a note instead of
editing the Ruff config (see above), and may name an `enforce_patterns` pattern that has no baseline; record it
with `python3 .slop-dr/bin/check.py baseline --tool suppressions --rule <name>`.

## 0.40.0

This release follows the first outside measure of the audit. Three independent judges from other model families
(two hosted, one run locally) scored 266 results of the 0.39.0 audit on a fresh, seeded random draw of 200 public
repositories that had never been used to tune it. By the majority of the three, 0.39.0 passed 7 of 116 sampled
results it should not have (6%) and failed 13 of 120 it should not have (11%). On the same 266 results this
release passes 1 it should not (of 116) and fails 7 it should not (of 115). The one remaining wrong pass is a
judge error (TypeScript 6.0 is strict by default); six of the seven remaining wrong fails are definitional (three
count a release-only workflow as CI, two count `strict: true` with strict flags switched back off, one counts an
editor setting). The judges were not rerun: the new results were compared with their stored answers, and the
author of the tool sorted the disputed results, so treat the second set of numbers as a lower-confidence reading.

Changes you may notice:

- **Rust is a stack.** A folder with a `Cargo.toml` is drafted as `rust` (it was `generic`). Clippy is the
  linter, the compiler is the type checker, and a cargo run in CI counts only for the crates and targets it
  selects: `--workspace`, `-p`, `--exclude`, `--manifest-path`, `--lib`, `--bins`, `--tests`, `--benches` and
  `--all-targets` are read, so `cargo clippy --tests` no longer credits a crate whose only target is a bench.
  Strict for Rust means warnings are errors (`-D warnings` on a CI cargo step that reaches the crate, rustflags in
  `.cargo/config.toml`, or `#![deny(warnings)]`). On the 200 repositories this moved 128 Rust results for
  `l2.typechecker_strict` from pass to fail. A clippy `disallowed-*` list counts as a banned-API list only when a
  build fails on it.
- **Fewer wrong passes.** A lint config at the repository root is no longer credited to a nested Go module that
  the root run does not reach, and tests in CI are no longer credited when CI runs the tests of sibling folders
  only. Both now say `unknown`, with the reason.
- **Fewer wrong fails.** The audit now finds: a type check done by the package build (`tsc` in the build script,
  declaration output) reached through a monorepo runner; mypy strict set in a per-module override that covers the
  package; a type checker run from pre-commit with no config section; a repository's own checker script run as a
  local pre-commit hook in CI; shellcheck run from a script CI calls; Android Lint run through a Gradle `lint`
  task.
- **Prose rules.** The audit lists every prose rule it finds, in file order, and finds more phrasings ("must
  not import", "not allowed", "only through", "No X in folder/"). It showed at most three before, and the list
  could differ between runs. Expect more prose-rule findings after upgrading.
- **Keeping the prose is supported.** A ledger entry whose `source_ref` points at the rule makes the audit count
  it as enforced. The encode step now says "keep or delete".
- **Skip and xfail patterns can fail the check.** The new config key `enforce_patterns` turns named built-in
  patterns from report-only into ratcheted failures. They stay report-only by default, because many skips are
  legitimate.
- **API contract checks are `na`** for a component served by the standard library alone (`http.server`,
  `wsgiref`, `socketserver`, Node `http`) with no web framework.
- **ast-grep from pip.** `slopdr vendor` drafts `pip install ast-grep-cli==<version>` for Python repositories
  and no longer says the workflow installs nothing when a requirements file pins it.
- **`slopdr vendor` may edit the Ruff config**: it adds `extend-exclude = [".slop-dr"]` when Python example files
  are vendored, and says so.
- Hunt and declaration snippets may contain backquotes. The scaffolds document how to exempt one class or file
  from a banned-call rule, and that import-linter needs `PYTHONPATH=src` in a `src/` layout.
- The vendored scripts changed. After upgrading, run `slopdr vendor` again and commit what it writes.

New ways a result can be `pass`, each a possible new false pass:

- Any Rust result: a clippy config or a gating clippy run that reaches the crate (linter); a gating cargo step
  that compiles the crate (type checker in CI); warnings denied (strict); a deny-gated `disallowed-*` list or
  cargo-deny bans checked in CI (banned API); dylint, ast-grep, Semgrep or a failing search in CI (custom rules).
- `l2.custom_rules_present`: a repository's own script that CI runs, reads the component's source and can fail.
  On the 200 repositories one of the two new passes of this kind is arguable (a conformance-annotation checker).
- `l2.linter_configured`: shellcheck or Android Lint found only through a CI command.
- `l2.typechecker_configured`: mypy found only in pre-commit.
- `l2.typechecker_in_ci`: a build script that type-checks.
- `l2.typechecker_strict`: a mypy override that makes only the package strict.

Known wrong results in this release:

- A clippy `disallowed-*` list that gates only through a local task runner (`cargo xtask ci`) and no CI run is
  reported as `fail`; the judges count the list as configured.
- `--features` on cargo commands is not read, and `cargo doc` steps are reported as unread.
- The suppression counts leave out skip and xfail patterns turned on with `enforce_patterns`.
- A ledger `source_ref` goes stale when the rule's line moves.

An experiment run for this release found no measurable effect of adoption on what current Claude models write:
on a small Python service with six rules in prose, Sonnet 5.5 broke a rule in 0 of 18 runs of tasks built to
tempt it, and Haiku 5.5 with the rules moved out of `CLAUDE.md` and time pressure added in 2 of 18. The gate did
what it is for: all six reference rule-breaking changes passed the plain repository's checks and failed after
adoption, and no correct change was blocked. See `docs/evidence.md`.

## 0.39.0

The first public release. It carries four small changes on top of 0.38.0. They did not measurably change the
report: on eight fresh unseen repositories (0.38.0 to this release) gaps surfaced went 34 to 30 of 80, top-three
16 to 14 of 24, items worth acting on 69% to 69%, first line right 3 of 8 to 3 of 8, wrong items 11 to 11. Two
audit runs of one repository differ by about four items of 80, so a round this small cannot be seen through that
measure. The blind reviewer, the audit agent and the scorer are the same model.

Also in this release: the report's closing line on a dry run no longer points at an `audit.json` a dry run does
not write, the warning about conditional CI jobs reads correctly for one job, CI runs on GitHub-hosted runners on
Linux and macOS (native Windows is not supported yet: use WSL), and the documentation was brought up to date for publication (a short roadmap, a real
sample report in the README).

Before publishing, reviewers new to Slop Doctor walked the whole flow (audit, adopt, encode, verify-init, prove,
upgrade, remove) on Python, TypeScript, Go and Rust repositories, twice, and what they hit was fixed in two rounds.
They are listed here, before the four changes. The keyed-check numbers below (false passes 50, false fails 94)
are unchanged by them.

Changes you may notice:

- Every command refuses to run in a subfolder of a repository or in a folder that is not in a git repository, and
  names the folder to run from, before writing anything. The one exception is `audit --dry-run`, which writes
  nothing and also runs on a plain folder, such as an unpacked download.
- An unknown or misspelled key in `.slop-dr/config.json` is rejected, at the top level, in a component, in a
  `checks` entry and in `verify`, with the key it was likely meant to be. The vendored CI scripts (`check.py`,
  `verify.py`, `tier.py`) reject it too, so a typo meant to turn on `enforce` no longer passes CI quietly. A config
  that worked by accident with a misplaced key now stops every command until it is fixed.
- A change to a tool's own config file (Ruff, mypy, ESLint, golangci-lint, ast-grep's `sgconfig.yml`,
  Rust's `[lints]` tables) is reported by the ratchet as `GUARDRAIL CHANGED`, failing the pull request when
  `guardrail_changes` is `enforce`.
- The vendored scripts changed. After upgrading, run `slopdr vendor` again and commit what it writes. It
  baselines the suppression comments that new patterns find, so the next pull request does not fail on comments
  it never touched.
- `remove` deletes a pull request template that `vendor --pr-template` wrote whole, and takes out a section it
  appended, while they are as vendor wrote them. It lists the files git cannot give back before deleting them, and
  lists what it leaves.

Fixes, by area:

- **Command line.** Clear messages for a malformed, negative or inconsistent baseline file, naming it; `ledger add`
  rejects an empty correction, an unknown component and missing fixture files; the hook stays silent when the
  plugin's files or Python are missing.
- **Ratchet.** No `__pycache__` written into `.slop-dr/bin/`; a missing tool is named as not found on PATH; a
  spaced `// nolint` counts.
- **Reading CI.** Installing a linter is no longer counted as running it; a golangci-lint config that CI never runs,
  or that the installed version cannot load, is reported; nested Go modules and files behind build tags are no
  longer counted as linted; the ratchet's own check entries count as CI runs; compiled tests are reported as
  unknown rather than never run; pytest option values are no longer read as test paths.
- **Report.** The headline and closing words agree with the table; formatting hooks never lead; a ledger entry
  earns credit only while its rule is switched on; prose rules are followed into files an instruction file points
  to (such as `CONTRIBUTING.md`); hand-written SQL migrations are read; excluded packages and test folders CI never
  reaches get findings.
- **Vendor.** It drafts the install steps the check entries need: Python tools pinned from the repository, the
  ast-grep CLI, Go set up and golangci-lint from its prebuilt binary (never built from source), and Node only when
  a command needs it. A check entry added after the workflow exists gets a note with the step to add. Vendored
  Python files carry lines that Ruff, flake8, pylint and the formatters honour, so the repository's own lint stays
  green; a Ruff config that selects `PGH004` flags those lines, and vendor then prints the `extend-exclude` to add.
  The note about a workflow edited by hand appears only when the template changed, and no longer points into the
  installed package.
- **Skills and scaffolds.** encode and verify-init end by running the repository's own CI commands and do not
  finish while one is red without saying which; Go, Rust (clippy) and plain-SQL paths; the cli scaffold's Go
  wrapper runs each case in its own folder; the UI driver starts headless Chromium without a GPU, waits up to 60
  seconds for a first launch, and takes its port from `SLOPDR_UI_PORT` for a second checkout on one machine.
- **Verification.** `prove` reads every kind's verify evidence; a declared result is accepted for
  `l3.dm_migrations_apply`; a request sent twice keeps both exchanges.

- **Prose rules set aside.** The agent that read the repository can set aside a prose-rule line that is no rule
  about its code (how an agent behaves while it works, a step for people, a rule a CI-run test already enforces) in
  `.slop-dr/aside.json`: a list of `{"line": "<path>:<line>", "why": "..."}`. Only prose-rule lines can be set
  aside; the report lists each under `## Prose rules set aside`. On the eight repositories: 4 lines set aside, all
  rightly; 2 more should have been. Wrong prose-rule lines went from 6 to 2.
- **A rule written as a test counts by what it does.** A Go or Python test function that walks real source files,
  parses them and fails when it finds something passes `l2.custom_rules_present` whatever its file is called (not
  one reading fixtures, a temporary directory or an examples folder). On the 300 older keyed checks this adds four
  passes the keys call false, each a real one-rule test: AutoGPT backend (`limits_test.py`, no direct
  `VideoFileClip`), reflex root (`test_base.py`, operand builders), caddy root (`headercheck_test.go`, canonical
  header keys), gemini-api-cli root (`hygiene_test.go`, import and comment hygiene). False passes 46 to 50, false
  fails 94 to 94. The keys predate the ruling that a repository's own CI check counts.
- **A canceller or a required-check stand-in is no empty test run.** A workflow named for tests that cancels runs,
  or reports a required check for paths the real test workflows skip (`paths-ignore`, "finish", "cancel"), is no
  longer reported as "runs no test".
- **Skill.** A publish from a tag whose commit was already tested, and a documented flaky-test retry, are
  deliberate and never lead. The sentence saying `api`, `cli` and `data-model` have no verification adapter is
  corrected.

## 0.38.0

0.37 found the gaps and often led with the wrong one. This release lets the agent that has just read the repository
choose what the report leads with, and credits a repository's own boundary script.

- The lead (audit skill step 4, `.slop-dr/lead.json`): after the hunt, the agent picks up to three lines of the
  report (Findings or Top gaps), in order, each with one sentence why. The audit shows the picks it can match to a
  line as the headline ("Worth doing first", then Next steps), lists a malformed pick or one that names no line
  under "Lead picks not shown", and uses its own order for the rest. The skill says how to choose: a gate the team
  relies on that does not gate the main code first, by what it lets through and not by its count; never a
  deliberate choice, an example or generated suite, an auxiliary tool or a prose rule. Known limit: the lead is the
  agent's judgement, checked only for naming a real line.
- Order without picks: within a group, the code a finding covers, then its count. An order led by the count was
  tried and withdrawn: it lost the first line on unseen repositories. One gap across components is one line;
  example suites and auxiliary tools (formatters, spell checkers, unused-code finders) never lead; a conditional
  job whose workflow says why (cost, optional, a benchmark) is no finding, for the audit and the hunt alike.
- A repository's own import-boundary check script that a gating CI command runs passes `l1.boundaries_declared`
  and `l1.boundaries_in_ci` for the components whose folders it names, when it names two or more; a prose rule
  about imports is no finding beside such a check. The audit reads that the script runs and names the folders, not
  which imports it forbids.
- New findings: test and check jobs that start only once a pull request carries a label; a security scanner that
  cannot fail (`semgrep` without `--error`, zizmor uploading SARIF only); suppression comments that give no reason
  where the repo's linter has a rule that demands one and it is off; a release that ships without waiting for
  tests.
- Fewer false alarms: prose rules only when they instruct about code and nothing enforces them; warn-rule and
  linter-scope findings follow the ESLint flat config's `files`; `helm lint` is no Go linter; a data JSON Schema
  is no API contract; test `exclude` and `--ignore` remove tests from a run; a C or C++ compiler counts as the
  type check where CI runs one; remedies fit the language and do not depend on hash order; a gitignored agent
  file beside a tracked one is informational; files headed "auto-generated by" count as generated; a hunt entry
  merges with a computed finding only when both cite the same line.
- The "team merges without pull requests" reader: a conditional instruction is one; an instruction to skip pull
  requests holds against a bare `pull_request` trigger, not against a PR template or CODEOWNERS.
- Hunt step wording: each class asks for every instance, with new shapes (release jobs not gated on tests,
  scanners and hooks that cannot fail, generators with no drift check, the build matrix against shipped targets,
  lock and toolchain pinning, an end-to-end run of the shipped artifact).

Measured on 8 unseen public repositories against a blind senior-engineer list, 0.37.0 to 0.38.0: top-10 gaps
surfaced 30 to 40 of 80 (lenient 35 to 46); top-3 gaps 14 to 18 of 24; first line true and a top-3 gap 2 to 6 of 8;
items true and worth acting on 64% to 63%; wrong items 11 and 11. All 24 lead picks were true; 11 were blind top-3
items. Precision did not improve: prose-rule lines remain the largest source of wrong items (three new wrong
lines replaced three that went), and three headlines led with a known and deliberate item (publishing from a tag
without tests in two repositories, a documented flaky-test rerun in one). The blind reviewer, the audit agent and
the scorer are the same model, so these numbers measure agreement with that reader, not ground truth.

On the 300 keyed check results of earlier rounds: false passes 40 to 46, false fails 95 to 94. The six new false
passes all come from crediting a repository's own boundary script: prisma (4 components, credited by its
`lint-target-layering` and related scripts, which the older keys counted as no boundary) and mastra (`docs` and
`root`, credited by `check-core-imports.ts`, which names `docs` only in a skip list and checks one package's
imports: a real false pass). The gate ran on the commit before two tightenings of that credit (a script must name
two or more component folders, as paths or quoted names); they only remove passes.

## 0.37.0

This release asks a different question. Earlier versions checked whether a guardrail is present; on repositories
that already have lint, types and tests in CI that answer is mostly yes, and the report missed what a careful
reader would fix first. 0.37 looks for gates that exist and do not bite, and measures itself against that reader.

- The gap hunt (audit skill step 4, `.slop-dr/hunt.json`): after the config review and declarations, the agent
  running the skill reads CI, tool configs and instruction files for ten classes of gate that does not bite (checks
  that run only after merge or under a label, tests no CI command selects, steps that cannot fail, configured tools
  nothing runs, partial reach, unguarded judge files, path filters that skip, versions and pins, checkable prose
  rules, no end-to-end run) and records at most ten entries, each with file:line evidence, a count, one remedy,
  effort and confidence. The audit validates the evidence like a declaration (file listed, line in range, quoted
  text near it; stale entries are never shown), ranks entries with its own findings, merges an entry with a
  computed finding about the same fact, and marks each "from the hunt". Known limit: the audit checks that the
  evidence exists, not that the claim is right; the hunt is as good as the model that runs it.
- New computed findings: `noqa` codes for rule families nothing selects, and `type: ignore[...]` codes where only
  pyright runs; a linter or type checker that reads only some folders; non-strict `xfail`, `--passWithNoTests`, a
  misspelt jest key, Playwright without `forbidOnly`; tests that skip where the code under test failed; tests that
  skip because CI never installs an extra; checks that run only after merge (including a team that merges straight
  to the default branch with no hook), only under a label, or as a recorded value; a workflow named like a test run
  that runs none; gate tools, images and agent plugin sources run unpinned; a configured checker no CI step runs
  (detekt, SwiftLint); "N of M test files run in CI"; an agent instruction file that is gitignored, states a
  version the manifest contradicts, or bans a command the agent settings do not deny; tracked junk.
- Report order: a gate that cannot fail or never runs, then dead suppressions and reach, then a missing linter or
  type checker on real code, then the rest. One fact is one line (per-component repeats merge). Prose-rule findings
  are dropped where a check already enforces the rule or the line is a threshold, capped at three, and say how
  many files break an import or global ban today. The bare suppression count left the default report.
- Check results: a component with no tests of its own fails `l3.verify_in_ci` instead of staying unknown; Go
  `_test.go` files count in the no-tests decision; go-task Taskfiles (`includes`, `for`, vars) and turbo.json
  `command` overrides are followed; `pnpm --filter <pkg> exec <tool>` runs the tool there; an unread CI command
  that names only other components' paths no longer holds a check unknown; a CI-run test that parses the
  component's source and asserts a rule counts for `l2.custom_rules_present` (and boundaries where it asserts
  imports); tests outside the CI pytest run's `testpaths` no longer pass by another component's command; a team
  whose instruction files say it takes no pull requests gets no review-process items; the `cli` kind on a
  shell-only component applies no CLI adapter checks.
- `slopdr/adapters.py` is now the package `slopdr/adapters/` (17 modules, no behaviour change). Releases 0.29.0 and
  earlier moved to `docs/changelog-archive.md`.

Measured on 300 keyed check results, audit alone: false passes 40 (unchanged), false fails 98 to 95, unknown 5,918 to
5,915; no key worse.

How usefulness is measured from this release on: for each repository an engineer agent lists its top ten guardrail
gaps without the tool; the default report is then scored for recall (how many of the ten it shows), precision
(items that are true and worth acting on) and whether its first line is true and one of the top three. The 1 to 5
rating is retired.

Release gate, on the release commit (this release adds a fix for a crash found by the gate, the version number and
this changelog): eight unseen repositories (llama-swap, mistral-vibe, smolvm, vibesdk, RLinf, coze-loop, zizmor,
ministack), 0.36.0 against this release. Top-ten gaps shown in full: 8 to 24 of 80 (in full or in part: 17 to
38); top-three gaps: 3 to 12 of 24; precision 49% to 67%; first line true and a top-three gap: 2 of 8, unchanged.
15 of the 24 full matches come from the hunt; of 47 hunt entries checked against the repositories none was wrong
and 4 were noise. Seven items are wrong or noise that 0.36.0 did not show, three of them in the lead slots: on
vibesdk the report leads with minor configured-but-unrun tools, on zizmor with a benchmark job the workflow
comment calls deliberate, on ministack with example suites. Two items 0.36.0 surfaced are gone from the default
report (a CODEOWNERS line, a suppression count). An earlier candidate without the hunt was gated on eight other
repositories and not released: its new computed findings raised precision (49% to 61%) but not recall (11 to 12
of 79). Known weaknesses: the first line (hunt entries currently sort ahead of computed findings, quick ones
first); a false "gofmt gates nothing" line; the hunter and the engineer who writes the top-ten list are the same
model, so recall partly measures that model agreeing with itself.

## 0.36.0

This release changes what the default report shows and fixes reading bugs that affect many repositories at once,
rather than single-repository fixes: three gate rounds in a row showed those no longer change results on unseen
repositories.

- Default report: headline, Findings, Already enforced here, Warnings, Could not tell, Declared and Top gaps. The
  Guardrails table, per-level next steps, review-process checks, adoption steps and metrics moved behind
  `slopdr audit --full`; `audit.json` still holds everything. A closing `Not shown: ...` line says what was folded.
- Headline: "First, settle N checks" no longer leads; it is the first line of Could not tell. A repository with
  nothing failing reads "Lint, types and tests gate every component in CI", followed by its sharpest
  weakened gate. Optional steps, strictness-only items and docs-only components never take Next step 1. A CI system
  the audit does not read is named once, not once per component.
- Findings: weakened gates (such as a lint rule at warn with no `--max-warnings 0`, which never fails CI); an
  "Already enforced here" list so the report does not ask for what exists; generic rule asks are hidden; prose-rule
  findings are more selective.
- Rule reading: under nested ESLint configs the nearest `no-restricted-imports` block replaces an inherited one; a
  ban on a whole workspace package counts as a boundary, not a banned-API list; an `off` block allowlists a ban
  only inside its own config. `no-restricted-syntax` counts as a banned-API list only when a selector names an API
  (a callee, member, import source); syntax-only selectors (`ForInStatement`, enums, labels) do not, and a selector
  list the audit cannot read is unknown.
- CI reading: a failing in-CI check says so when the only workflow that would run it is skipped by its `paths:`
  filter for that component's files. `(( ))` and `[[ ]]` shell tests and spaced `case` alternatives are no commands.
- CLI check: a test whose only CLI run asks for the version pins no command's output.
- Drafting: generated and template trees stop becoming components (797 to 91 on one Nx repository); code under
  docs and templates is kept; CI helper scripts get an owner.
- Speed: repository-wide work is done once per audit (one 797-package repository: 817 s to 69 s).
- Audit skill: rule tests versus data tests; boundaries declared together with their CI entry; which runs count as
  CI (tag, release, schedule and manual runs back no pass); a gate that lives in another repository; the shorter
  default report and path filters.

Measured on 300 keyed check results, audit alone: false passes 52 to 40, false fails 101 to 98, unknown 5,913 to 5,918.
Four keys changed by ruling of the maintainer: mlflow `java l3.verify_in_ci` and activepieces
`packages-server-utils l2.linter_configured` now expect pass; ntfy `web` and vue core `root l1.banned_api_list`
expect fail (syntax-only selectors). No key is worse.

Release gate, on the release commit (this release adds only the version number and this changelog): fifteen unseen
repositories (forge, chopin, reticle, deja-vu, motty, mecatl, agent-foundation, videorc, prometheus, minio,
sveltekit, astro, nuxt, turborepo, siyuan), scored end to end. Audit alone, 0.35 to 0.36: fourteen repositories
identical; on prometheus two false passes became unknown (false passes 16 to 14, false fails 26, unknown 425 to
427). With the audit skill's agent settling unknowns: 0.35 alone decided 1,141 non-trivial checks with 42 wrong
(3.7%) and 425 unknown; 0.36 with the agent decided 1,513 with 55 wrong (3.6%) and 53 unknown. The agent made 374
declarations, 15 wrong. Ten of those are one open question on one repository (whether a repository's own CI
boundary script counts as a declared boundary: the agent said no, the reviewer's key says yes). New false passes,
all from declarations: turborepo `examples-with-typeorm-apps-docs l2.typechecker_strict` and
`packages-turbo-repository-rust l3.verify_in_ci`, and astro `astro l1.banned_api_list` (one Biome import rule the
reviewer counted as a boundary and the agent as a banned-API list). Reviewers rated usefulness 2.5 of 5 (2.4 in
the two rounds before): small repositories 3, large well-guarded ones 2. Known weaknesses this round: a check that
reaches only part of a component still passes in full; a component no CI step reaches is reported unknown rather
than failing; go-task Taskfiles and turbo.json `command` overrides are not followed.

## 0.35.0

- ESLint legacy cascade (found in this release's gate, on an Nx repository of 797 packages): a package config's
  `ignorePatterns: ["!**/*"]` now un-ignores what a config above ignored with `["**/*"]`, and a package that extends
  a `root: true` base no longer inherits the rules of the directory config above it. Before, every such package was
  reported as having no linter, with its rule checks failed outright.
- CI command scope: `vitest --project` runs only the named projects; a root turbo run reaches only its own
  workspace's packages; lint-rule credit (banned APIs, boundaries, custom rules) only where a lint run reaches the
  component; a `$(...)` among a task runner's arguments leaves only the filter unread; npm and yarn classic pre/post
  scripts; a tsc call in a tsup or tsdown `onSuccess` hook; same-repository reusable workflows by full ref.
- Other CI systems: Woodpecker (`.woodpecker/*.yaml`) and GitLab (`.gitlab-ci.yml`) pipelines are read. More
  commands known to run no check (actionlint, zizmor, codegen, license tools) and more runners (cucumber-js,
  `python -m unittest`, flake8 actions, `find -exec`, `svelte-check --tsconfig`, shellcheck).
- CLI checks: an exact compare must be on the captured output; a subprocess helper counts where a test calls it.
  A Go test that reads imports and fails on a forbidden one is a boundary.
- Report: a "no tests at all" finding; the headline no longer leads with "settle N checks" when a finding or a
  failing check exists; findings for linters that check nothing; no pull-request advice where CONTRIBUTING.md says
  pull requests are not accepted; inert `nolint` findings cite their own line; remedies name the stack's own tool.
- Drafting: small fixtures, lone config files and vendored or test-utility folders no longer become components;
  every exclusion states its reason. The audit is faster (lobe-chat CPU time 30.2 s to 27.2 s).
- Audit skill: source-asserting tests are checked before a rule-check fail; a CI system the audit does not read is
  declared from its own files; commands reached through `docker exec`, pre/post hooks and build hooks.

Measured on 285 repositories, audit alone: false passes 72 to 38, false fails 97 to 93, unknown 4,051 to 4,050.
One key is worse: claude-usage `l3.cli_runs_present` now passes on a subprocess `--version` test compared exactly
to the version, which the check's definition counts; its key says fail.

Release gate, on the release commit (this release adds only the version number and this changelog): fifteen unseen
repositories (anakin, pele, flint-chart, gemini-api-cli, freehire, securo, disktree, open-knowledge, authelia,
traefik, k6, activepieces, windmill, nocobase, coder), scored end to end. On fourteen of them the audit alone gives
the same result as 0.34.0; with the agent, 0.34.0 alone decided 678 results, 12 wrong (1.8%), 598 unknown, and
0.35.0 with the agent decided 991, 19 wrong (1.9%), 286 unknown (277 of them on one repository whose pull-request
checks run in another repository). On the fifteenth, activepieces, 0.34.0 was wrong 2,693 times (2,692 false
fails from the cascade bug); 0.35.0 with the agent is wrong 10 times: 1 false fail and 9 false passes, 8 of them
new, which the old blanket fail had hidden (a ban that names only workspace packages is counted as a banned-API
list). All fifteen together: 0.34.0 alone 2,705 wrong of 6,484 decided; 0.35.0 with the agent 29 wrong of 8,378
(0.3%), 17 false passes, 12 false fails. The agent made 2,360 declarations, 7 wrong. Mean usefulness 2.4 of 5,
unchanged from round 25. That repository's audit takes 13 minutes.

## 0.34.0

Fewer false passes from the audit alone, and unknown reasons that name the right CI step.

- Computed passes are stricter: see the commits and `docs/audit-checks.md` for each rule (lint configs that do not
  reach the component's files, empty flat configs, aliases among third-party bans, expressions left in a turbo run).
  On the 270 measured repositories the audit's false passes fell from 100 to 37, false fails went from 93 to 95, and
  unknowns rose from 3,690 to 3,730.
- Unknown reasons. Setup, install, audit, checksum and background commands are inert and no longer blamed. An
  unread command for another language no longer holds a component's lint, type or boundary checks: the check fails
  with "no CI step reaches this component". `timeout` and retry wrappers are read through.
- Runners followed: Nx `project.json` targets, Vite+ (`vp`), `gotestsum`, `./custom-gcl run`, and Buildkite
  `.buildkite/pipeline.yml`. `./gradlew` and `./mvnw` are the build tool, never read as scripts; a Gradle
  `test`/`check`/`build` task or a Maven phase from `test` on is the test run unless tests are skipped on the command.
- A tsup or tsdown declaration build that a followed task runner runs type-checks its package. A "boundary test" that
  only exercises a checker on fixtures in a temp folder declares no boundary.
- Drafting and findings fixes from round 24, and audit skill rules for shared integration tests, depcruise, folders
  no lint run reaches, checker scripts and evidence escapes.

Release gate, on the release commit (this release adds only the version number and this changelog): fifteen unseen
repositories (fulling, omnilogue, videoeditor, mcp2cli, zenfeed, whosthere, once, msgvault, woodpecker, planka,
answer, healthchecks, mathesar, gotify/server, mastra), scored end to end. 0.33.0 alone on the same keys: 738 results
decided, 58 wrong (7.9%): 56 false passes, 2 false fails, 248 unknown. 0.34.0 with the agent: 943 decided, 41 wrong
(4.3%): 36 false passes, 5 false fails, 55 unknown. The agent made 278 declarations, 4 wrong; 184 were rule checks,
2 wrong. The audit alone gave the same result as 0.33.0 on fourteen of the repositories; on mastra its false passes
fell from 55 to 34 and its unknowns rose from 177 to 250. No key is worse. Mean usefulness 2.4 of 5 (round 24: 2.7).
Audit CPU time on lobe-chat is unchanged (29.3 s against 29.4 s).

Known: 34 false passes remain on mastra (lint-rule, type-check and test credit given to packages the CI command's
scope does not reach), and `l3.cli_runs_present` was wrong once in each direction.

## 0.33.0

This release changes who decides three checks. Under ESLint, Oxlint or xo, when the audit finds no banned-API list,
import boundary or project-specific rule for a component, it now reports `l1.banned_api_list`,
`l1.boundaries_declared` and `l2.custom_rules_present` as `unknown`, not `fail`, and the agent running
/slop-dr:audit reads the lint config and settles each with a `declared` entry. The plain CLI therefore leaves these
under "Could not tell" until someone declares them. A pass the audit computes, a fail under any other linter (Ruff,
golangci-lint, Biome, clippy) and a fail with no linter are unchanged.

Why: on held-out rounds 21 to 23 the audit's fails on these three checks under ESLint and Oxlint were wrong 413 times
in 950 (shared config packages, plugins, `files` scoping, and what counts being a judgement); an agent reading the
same configs was wrong 27 times. Under the other linters the audit's fail was as good as the agent's.

Release gate, on the release commit (this release adds only the version number and this changelog): fifteen unseen
repositories, eight of them newer projects (OpenArchiver, freecut, tdd-guard, ralph-tui, claude-usage, jarvis,
roborev, whatomate) and seven mature applications (Flowise, docmost, ntfy, lightdash, Ghost, pocket-id, atuin).
From this release the gate is scored end to end (the audit, then an agent's declarations) and without the checks
about Slop Doctor itself being installed, which fail on any repository that has not adopted it. 0.32.0 alone on the
same keys: 783 results decided, 79 wrong (10.1%): 60 false passes, 19 false fails, 121 unknown. 0.33.0 with the
agent: 876 decided, 67 wrong (7.6%): 66 false passes, 1 false fail, 29 unknown. The audit alone in 0.33.0 has the same
60 false passes, 1 false fail and 218 unknown, and no key is worse than in 0.32.0. The agents made 190 declarations;
6 were wrong (5 of them one cause: a shared integration test taken as each reporter package's own suite). Of the 80
declarations on the three rule checks, 1 was wrong. Ghost holds 48 of the false passes: passes the audit computes
from a root dependency-cruiser config and from loaded lint plugins, which a declaration cannot overturn. Reviewers
rated usefulness 2.7 of 5 on average. The same flow on round 23's keys, which prompted the change: 24.3% wrong with
0.32.0 alone, 5.0% with 0.33.0 and the agent. On the measure set of earlier rounds (255 repositories) the audit alone
has 40 false passes against 86 for 0.32.0 and 92 false fails against 478 (most of those are now unknown), and no key
worse. Audit CPU time: lobe-chat 31.3 s ->
29.4 s, n8n 126.1 s -> 124.7 s.

- The three rule checks are declarable, and /slop-dr:audit has a "Rule checks" item: group components by the config
  that reaches them, look at every linter CI runs, what counts for each check (a stock rule's default list, a
  deep-import rule and a ban of folders that are gone do not; `turbo boundaries` and Nx module boundaries do), cite
  the rule's line for a pass and the config line for a fail, and leave a close call unknown.
- "Could not tell" folds the three rule checks into one line when the same components wait on them. The
  workspace-packages finding says "no import-boundary check found" while the boundary check is unknown.
- A declared pass for `l1.boundaries_declared` makes `l1.boundaries_in_ci` unknown, asking for the CI line, where it
  used to stay not applicable.
- Biome with `linter.enabled: false` (also through `extends`) is no linter, and `biome ci` or `biome check` is then
  no lint step (n8n: 19 false passes).
- `cd "$VAR"` in a CI script or run block is resolved from an assignment in the same script or the step's `env:`;
  when it cannot be, the commands after it are credited to no component and the in-CI checks are unknown (ToolJet:
  13 false passes).
- An ESLint flat config whose rule blocks all carry `files` that match no source of a component is no linter for it.
  npm `--workspace`, lerna `--scope`/`--ignore`, `yarn workspace` and `nx <target> <project>` credit only the
  packages they name (bruno: 10 false passes).
- A jest or vitest run with `--passWithNoTests` whose patterns match no file of the component is no test run.

## 0.32.0

This release fixes what held-out round 22 found: type-check and strict settings inherited from a published base
config outside the repository were credited, ESLint boundary and oxlint `extends` rules were missed, and make, Taskfile,
lage and pre-commit hook steps in CI were not followed. It adds findings for checks that can never fail.

Release gate on the commit released: fifteen unseen applications (navidrome, photoprism, ToolJet, nocodb,
jellyfin-web, zitadel, kratos, vikunja, strapi, shlink, linkding, bruno, audiobookshelf, budibase, n8n). Of 3,161 keyed
results, the audit decided 2,781: 58 were false passes and 382 false fails (15.8% wrong; n8n and strapi, whose shared
oxlint configs and `turbo boundaries` the audit does not follow, hold 385 of the 440), 269 were `unknown` and 111
missing. 0.31.0 on the same keys: 58 false passes, 382 false fails, 273 unknown and 111 missing; no key is worse in
0.32. Fresh agents settled 198 unknowns with declarations; 6 were wrong (1 more on an unkeyed check). Reviewers rated
usefulness 2.3 of 5 on average. On the measure set of earlier rounds (240 repos) false passes fell from 34 to 28 and
false fails from 121 to 96, with no key worse. Audit CPU time: lobe-chat 31.9 s -> 30.2 s, n8n 129.5 s -> 132.6 s.

One false headline from new code was fixed before release: "N test files, never run in CI" for a component whose
kind is verified by verify.py (ui), where the audit does not read CI for its tests (jellyfin-web, zitadel).

- A tsdown/tsup declaration build under an `extends` base the repository does not hold is no type check: unknown,
  never pass. The remedy for such inherited settings now matches the audit skill: declare only from what the person
  confirms, otherwise leave it unknown.
- ESLint `no-restricted-imports` patterns bound by a same-file constant are read; relative paths into another
  package are a boundary. Oxlint `extends` is followed; a local plugin's rules count when the component's config
  turns them on.
- golangci-lint configs named by `-c`/`--config` are read. TypeScript 6+ defaults `strict` on;
  `typescript-strict-plugin` with `tsc-strict` in CI credits strict. Ruff per-file-ignores brace patterns expand.
- CI reading: make targets are followed through prerequisites and variables; go-task Taskfiles, `lage`, `pnpm run
  --parallel`, and `pre-commit/action`/`prek-action` hooks (with `SKIP`, stages and `files`) are followed; more
  install, archive and toolchain steps are inert; golangci-lint `--new`/`--new-from-rev HEAD` gates nothing; a
  tags-only push trigger no longer widens pull-request credit.
- A Go component with code and no `_test.go` file fails `l3.verify_in_ci`.
- Findings: test files no CI workflow runs; `gofmt -d`/`-l` that gates nothing; golangci-lint limited to new code;
  `cargo clippy` without `--workspace`; tools that run only at release; each unread command is named once.
- Drafting: Go files inside a frontend folder join their Go module; launcher packages and stray files are no
  component; a Go HTTP server proposes kind `api`.
- Fixed a crash on a `next build` in a folder whose parents hold no files (create-t3-app).
- Audit skill: one rule for settings from an external `extends` base; build targets that type-check are named in
  `tools`; changed-lines linters; contract completeness on committed files; pre-commit/prek actions; code-analysis
  services are not CI.

## 0.31.0

This release fixes what held-out round 21 found: commands that cannot check anything made checks unknown, builds and
task graphs that type-check were not followed, and ESLint and oxlint rules were credited outside the files their
blocks cover. It adds findings for CI gates that were removed or can never run.

Release gate on the commit released: fourteen unseen applications (listmonk, miniflux, actual, logto, directus,
teable, pocketbase, glance, filebrowser, insomnia, AppFlowy-Cloud, chainlit, onyx, hatchet). Of 1,534 keyed results,
the audit decided 1,435: 6 were false passes and 37 false fails (3.0% wrong), 94 were `unknown` and 5 missing.
0.30.0 on the same keys: 6 false passes, 51 false fails, 96 unknown and 19 missing; no key is worse in 0.31. Fresh
agents settled 57 unknowns with declarations; 3 were wrong. Reviewers rated usefulness 2.6 of 5 on average.

One false next step from new code was fixed before release: a commented-out variant beside the live step that runs
the same tool (onyx's `# run: ct lint ...` under `run: ct lint --all`) was reported as a removed gate.

On round 21's keys, before this gate: 8 false passes, 5 false fails and 46 unknown, against 23, 30 and 84 for 0.30.0.
On all 226 measured keys: 28 false passes, 84 false fails and 901 unknown, against 43, 109 and 945; no key gained a
false result. The audit takes about 6% more CPU on lobe-chat than 0.30.

### Changed

- **Commands that cannot check** (package installs, file operations, docker infrastructure commands, a third-party
  action in a job with no checkout) no longer make a check unknown. Shell `case` arms, `python -c` and `node -e`
  code, and YAML anchors in `paths` filters are read.
- **Followed:** `node --run`, `pnpm -s`, a Docker build into its in-repo Dockerfile's `RUN` lines (counted for the
  build's own event), turbo `dependsOn`, `next build` (type check; ESLint for `next` 15 and older), PHPStan, a
  `continue-on-error` step whose outcome a later step fails the job on, and an unreadable step only for the package
  or directory it names.
- **ESLint and oxlint scope:** a later block or override switching a rule off wins for its files; an in-repo plugin
  counts only where a block using it reaches; a ban list of the repo's own packages is a boundary, not a banned-API
  list. `alwaysStrict: false` no longer turns strict mode off.
- **Drafting:** a Go server with a buf protobuf contract is proposed as `api`; a workspace root of a few scripts is
  no component; root `.sh` files join the shell component; CI running a script's own `<x>_test.sh` is that
  component's test suite.
- **Audit skill:** Docker builds, `continue-on-error` gates, `next build` lint, one rule for deploy previews, ts-jest,
  and plain package scripts in `tools`.

### Added

- Findings: a commented-out CI step that ran a check (a removed gate); a workflow `paths` filter that matches no
  file; no workflow running on pull requests. An unread type-check wrapper blocks the "no CI tsc run type-checks its
  test files" claim; partial-scope findings are ranked by file count; the settle line names a shared command once;
  pre-commit hooks CI already runs through their entry are not reported as missing.

## 0.30.0

This release fixes what held-out round 20 found: checks that cannot fail, ban scripts, test runners and config
shapes the audit did not read. It adds a finding for agent instruction files whose claims about CI are wrong, and it
fixes a slowdown 0.29 introduced on large TypeScript repositories.

Release gate on the commit released: fifteen unseen applications (novel, homepage, memos, uptime-kuma, khoj,
papermark, openstatus, plane, growthbook, LibreChat, karakeep, linkwarden, dokploy, langflow, firecrawl). Of 1,849
keyed results, the audit decided 1,765: 23 were false passes and 30 false fails (3.0% wrong), and 84 were `unknown`.
0.29.0 gives exactly the same result on every key: no regression. Fresh agents settled 81 unknowns with
declarations; 4 were wrong. Reviewers rated usefulness 2.8 of 5 on average, against 1.9 for round 20's libraries.

On round 20's keys, before this gate: 3 false passes, 3 false fails and 20 unknown, against 8, 13 and 27 for 0.29.0.
On the earlier keys, no new false result.

### Fixed

- **Speed.** 0.29's check for test files no CI tsc run reaches rebuilt the repository's file set and re-parsed every
  tsconfig for each test file (lobe-chat: 13 s of CPU in 0.28, 114 s in 0.29). It is back to 17 s, with the same
  output.

### Added

- **`doc_drift`.** An agent instruction file (CLAUDE.md, AGENTS.md, `.cursorrules`, Copilot instructions) that names a
  tool version CI does not pin, or a check it says CI runs or gates on that no CI step runs, is a finding citing the
  file line and the CI evidence. Precision first: no claim is made where any CI check is `unknown` or CI calls another
  repository's workflow.
- **`untested_release`.** A release workflow that publishes without running the tests (informational; it never leads).

### Changed

- **CI reading.**
  - A lint run that cannot fail is no gate (`--issues-exit-code=0`, a script ending in `exit 0`).
  - An unquoted `**` in a CI step reaches one directory level, unless the step runs `shopt -s globstar`.
  - `tox -f <factor>` runs the envs with that factor; an env replace inside a posargs default yields its command.
  - `cargo hack ... test` runs the tests.
  - When a tests check is `unknown`, the reason names the step that runs a test runner first.
- **Tool configs.**
  - A CI script that searches the source with rg or grep and fails on a match is a banned-API list and a custom rule.
  - clippy.toml `disallowed-*` lists are read as TOML (a comment before the first entry no longer hides them).
  - `deno lint` is a TypeScript linter.
  - A tsconfig that checks none of a component's sources and few of its tests configures no type checker for it.
  - The stale type-ignore note is scoped to the files a CI mypy run checks; `mypy strict = true` counts next to ty.
  - The banned-API detail names the stack's own tool first (Python: a ruff `banned-api` table, TID251).
- **CLI checks and drafting.**
  - trycmd case files: a `--help` case with a `.stdout` is a help snapshot, a non-zero `status.code` an error case.
  - Go CLI tests that run the command and check its output pin a run.
  - A test named for dependencies is a boundary check only when it asserts a forbidden edge.
  - Linter and type checker configs are never excluded; a nested Go module CI never builds is drafted with a note.
- **Audit skill.** Third-party Go actions stop at nested modules; in-process CLI tests and `cli_error_cases`;
  version-only matrices; turbo `dependsOn` with no script; docs builds are no tests; install-script tests; draft
  notes.

## Earlier releases

0.29.0 and earlier: [docs/changelog-archive.md](docs/changelog-archive.md).
