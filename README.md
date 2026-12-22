# Slop Doctor (`slop-dr`)

[![CI](https://github.com/reabdi/slop-dr/actions/workflows/ci.yml/badge.svg)](https://github.com/reabdi/slop-dr/actions/workflows/ci.yml)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-blue.svg)](LICENSE)

Slop Doctor is a plugin for Claude Code, Codex and opencode that finds the guardrails a repository is missing and
installs them as real lint rules, type checks, and verification steps, so that code written by
agents needs less line-by-line review.

## See it on one rule

A coding agent made one change that breaks a rule written in `CLAUDE.md`. The same change is open as two
pull requests:

- [Rule in prose only](https://github.com/reabdi/slop-dr-one-rule/pull/1): every check is green.
- [Rule as a check](https://github.com/reabdi/slop-dr-one-rule/pull/2): CI fails and says why.

```text
api/ does not import storage/: go through services/ (use stockroom.services.container)
so transactions and business rules stay in one place BROKEN

stockroom.api is not allowed to import stockroom.storage:
-   stockroom.api.routes -> stockroom.storage.db (l.26)
```

For the whole workflow, from the first audit to verification, see the six pull requests in
[slop-dr-demo](https://github.com/reabdi/slop-dr-demo/pulls). What was measured, and what was not shown, is in the
[report with charts](https://reabdi.github.io/slop-dr/) and, in full, in [docs/evidence.md](docs/evidence.md).

## Try it in 30 seconds

The dry run drafts a config in memory, audits the repo, and prints the report. It writes
nothing, not even `.slop-dr/`.

With the plugin [installed](#install), open Claude Code at the root of your repo and run:

```text
/slop-dr:audit
```

When the repo has no Slop Doctor config yet, it offers the dry run first. Say yes.

The dry run works on any folder, even one that is not a git repository (an unpacked download).
Every other command needs the top of a git repository: run them from there, or pass `--repo`.

Without Claude Code, with [uv](https://docs.astral.sh/uv/) installed:

```bash
uvx --from git+https://github.com/reabdi/slop-dr slopdr audit --dry-run
```

## What the report looks like

The dry run on a small Python repo with no CI and one rule written in `CLAUDE.md`, before any
work (long lines shortened):

```text
# Slop Doctor audit
1 component: root (python, unclassified) [drafted, not yet reviewed]
No CI: no workflow runs lint, type checks or tests on pull requests (no CI configuration in the repo).
Next steps:
1. root: no linter config found at or above .
2. root: no type checker config found at or above .
3. a prose rule a check could enforce (CLAUDE.md:7)
Adopting writes: .slop-dr/config.json, .slop-dr/audit.json, .slop-dr/audit.md, .slop-dr/levels.json,
  .slop-dr/.gitignore

## Findings

- a rule written as prose, which a check could enforce: "Never call `requests` directly; HTTP calls go
  through `app.http_client.get`, which sets the timeout." (CLAUDE.md:7)

## Top gaps

1. **root** `l2.linter_configured`: No linter is configured. Add ruff (`[tool.ruff]` in pyproject.toml) ...
2. **root** `l2.typechecker_configured`: No type checker is configured. Add mypy or pyright ...

Not shown: the Guardrails table and its next steps, 7 adoption steps, 3 review-process checks and the
metrics (see --full).
```

The first lines are the headline: the components it found, up to three next steps (what is wrong
in this repo, and the command that fixes it when there is one; the first may be printed as
"Worth doing first"), and the
files a real audit would write. `## Findings` lists specific observations with their file and
line, such as a rule that exists only as prose, a linter configured but not run in CI, or strict
mode with flags switched off. `## Top gaps` ranks the failing checks. With `--full` the report
goes on with the Guardrails table (per component, the checks that pass in each layer and the
level they add up to), the adoption steps, the metrics (suppression comments, prose instruction
lines, revert rate), and the review-process checks. The levels show where guardrails exist. They
are not a quality score for the code. Steps that set up Slop Doctor
itself (the ratchet in CI, verification) are listed apart, under `## Adopting Slop Doctor`,
until its config is committed.

A check the audit cannot judge from the files is `unknown`, not a failure. An "in CI" check
fails only when the audit understood every CI command that could reach the component. CI on
another system, or a script or command it cannot read, leaves the check unknown. Unknown checks
are listed under `## Could not tell` with how to tell the audit, and are never a next step. In
`/slop-dr:audit`, the agent reads the repository to settle them and, with your agreement,
records each answer with its file and line as a `declared` result, which the audit re-checks
on every run.

## Install

The repository is both the plugin and its own marketplace. In Claude Code:

```text
/plugin marketplace add reabdi/slop-dr
/plugin install slop-dr@slop-dr
```

From a shell, the same is `claude plugin marketplace add reabdi/slop-dr`, then
`claude plugin install slop-dr@slop-dr`. To install from a local clone, give the clone's folder
instead of `reabdi/slop-dr`. To try a working copy without installing it, start Claude Code
with `claude --plugin-dir /path/to/slop-dr`.

The plugin adds about 550 tokens to every session. Each skill is loaded only when you use it.

Without Claude Code, the `slopdr` command-line tool runs the audit, vendoring, and the other
deterministic steps: `uvx --from git+https://github.com/reabdi/slop-dr slopdr <command>`. The
slash commands need Claude Code.

**Requirements**

- Python 3.11 or newer. On an older Python, `bin/slopdr` and the vendored scripts print
  `Slop Doctor needs Python 3.11 or newer (found 3.x)` and exit 2. The scripts use only the
  standard library, so there is nothing else to install.
- git.
- The linters and type checkers your repo already uses.
- For a `ui` component: Node 18 or newer and the `playwright` npm package (1.49 or newer) with
  its Chromium, in the target repo.
- To post evidence to a pull request: the GitHub CLI, `gh`.

**Platforms.** Linux and macOS. CI runs the test suite on Linux (Python 3.11 to 3.14) and macOS
(Python 3.11). Windows is not supported natively yet: the ratchet, the verification runner and
the hook run commands through a POSIX shell, and the suite does not pass there. On Windows use
WSL.

### Codex

The same repository installs in the Codex CLI:

```
codex plugin marketplace add reabdi/slop-dr
codex plugin add slop-dr@slop-dr
```

The five skills are the same files. Codex lists them as `slop-dr:audit` and so on: type `$audit`, or pick
one from `/skills`, where Claude Code uses `/slop-dr:audit`. Two differences: the reminder hook that fires after a rules file is
edited is not shipped for Codex, and `verify-init` still writes its per-component skill under
`.claude/skills/`, which Codex does not list as a skill; `$prove` reads that file by path, so the
flow works.

Codex's default sandbox keeps `.git` read-only and asks before it starts a server. The skills need
neither to plan or check, but committing the result and launching the app for `prove` or
`verify-init` need your approval, so run those two in an interactive session.

### opencode

[opencode](https://opencode.ai) has no plugin marketplace, so install from a clone:

```
git clone https://github.com/reabdi/slop-dr && cd slop-dr
python3 bin/slopdr install-agent opencode
```

That writes six paths into opencode's config folder (`~/.config/opencode`) and prints them: the
symlink `skills/slop-dr`, to the clone's `skills/`, and the commands `/slop-dr-audit`, `/slop-dr-encode`,
`/slop-dr-garden`, `/slop-dr-prove` and `/slop-dr-verify-init`. Each command names the absolute path of
its skill file and of `bin/slopdr`, so run the install again if you move the clone. With
`--repo <dir>` it writes into `<dir>/.opencode` instead, for one repository; `--remove` deletes what it
wrote, and nothing else. opencode also loads the skills by itself when a request fits one; it lists
them as `audit`, `encode` and so on, so another skill with the same name can be chosen instead, and the
`/slop-dr-*` commands avoid that. Prefer the commands: opencode cuts a long skill (`audit`) short, and with it
the line that tells the agent where the skill lives; the commands give that path. The reminder hook is not shipped for opencode. `verify-init` writes its
per-component skill under `.claude/skills/`, which opencode reads too.

## What it changes in your repo

Nothing until you adopt it. Everything it writes is a plain file you review and commit.

| Path | What it is | Written by |
|---|---|---|
| `.slop-dr/config.json` | The components and the check commands. Drafted, then reviewed by you. | `/slop-dr:audit` |
| `.slop-dr/levels.json`, `.slop-dr/.gitignore` | The committed levels, and the ignore list for the reports. | `/slop-dr:audit` |
| `.slop-dr/audit.md`, `audit.json`, `audit.prev.json`, `evidence/` | The reports and the evidence. Git-ignored. | `/slop-dr:audit`, `/slop-dr:prove` |
| `.slop-dr/bin/` | The vendored ratchet, verification runner, and risk tier, so CI runs them without the plugin. | `slopdr vendor` |
| `.slop-dr/baseline/`, `.slop-dr/ledger/`, `.slop-dr/checkers/`, `.slop-dr/rules/` | Existing violations, a record of each correction, custom checkers, ast-grep rules. | `/slop-dr:encode` |
| `.github/workflows/slop-dr.yml`, `.github/workflows/slop-dr-tier.yml` | The ratchet workflow and the risk-tier workflow. | `slopdr vendor` |
| `.claude/skills/verify-<component>/` | A verification skill and map files for one component. | `/slop-dr:verify-init` |
| A `## Verification evidence` section in the pull request template | Where the evidence summary goes. | `/slop-dr:verify-init` |
| Your own lint and type-check config | The rules encode writes, such as a banned import in `ruff.toml`. | `/slop-dr:encode` |

`slopdr remove` lists `.slop-dr/`, the two workflows, and the verification skills it wrote;
`slopdr remove --yes` deletes them, and the pull request template section while it is as
vendor wrote it. Rules written into your own lint config stay there; ast-grep rules and checker
scripts under `.slop-dr/` go with it. remove says which, and names the lines that still point at
`.slop-dr/`.

## Trust

- **Standard library only.** Slop Doctor has no dependencies of its own; in CI it installs only
  the tools your repo already uses.
- **Network only to GitHub's API**, and only when asked: the risk tier reads a pull request's
  reviews in CI; `slopdr harvest --github` reads resolved review threads through `gh`; and
  `/slop-dr:prove` posts its summary to a pull request only when you say yes. The audit reads
  files and git history and never runs your tools.
- **Observe mode by default.** The guardrail-change report and the risk tier only report until
  you set them to `enforce`.
- **Sensitive by default.** Every component starts as `"sensitive": true`, which keeps tool
  output, screenshots, and free text out of CI logs, pull requests, and committed files. See
  [verification](docs/verification.md#the-sensitive-flag).
- **Everything is removable.** Plain files and CI steps, listed above, and `slopdr remove`.

## Commands

| Command | What it does |
|---|---|
| `/slop-dr:audit` | Scores each component per layer, ranks the gaps, and reports suppression comments, prose instruction lines, and the revert rate. On a repo with no config it offers the dry run first, then drafts the config and reviews it with you after the first report. Static: it reads files and git history and never runs your tools. |
| `/slop-dr:encode` | Turns one correction into the strongest check that fits (a type change, a lint or banned-API rule, a boundary rule, an ast-grep rule), proves it on a bad and a good example, baselines existing violations, and records it in a ledger. With no correction in mind, it suggests up to three from your instruction files and reverts. |
| `/slop-dr:verify-init` | Sets up verification for one component: wraps the test or eval suite it already has, writes a project-local verification skill with map files, and makes CI run the deterministic part. |
| `/slop-dr:prove` | For a change: works out which mapped behaviours it touches, runs the checks, exercises each behaviour, and writes a summary that opens with `proven`, `partly proven`, `not proven`, or `nothing to verify`, tied to the git tree it exercised. |
| `/slop-dr:garden` | Periodic upkeep: reports what has decayed (levels, baselines, maps, ledger entries, rule lines in instruction files, stale vendored scripts, observed results) and proposes at most three fixes. |
| `slopdr audit --dry-run` | The report without writing anything. |
| `slopdr vendor` | Copies the scripts into `.slop-dr/bin/` and writes or upgrades the two workflows. |
| `slopdr remove [--yes]` | Lists, or deletes, what Slop Doctor added. |

A hook also adds a one-line reminder to consider `/slop-dr:encode` whenever an agent edits
`CLAUDE.md`, `AGENTS.md`, or a rules file. It never blocks the edit. All commands are in
[commands](docs/commands.md).

## Where the idea comes from

Lauren Tan's talk ["All Code Is Slop (Except Mine)"](https://youtu.be/O_zcc6Xl12g) ranks where
to invest so that agent output can be trusted:

1. **The codebase itself**: API design and architecture, because agents copy the patterns they
   find.
2. **Deterministic checks**: lint rules, types, import-boundary rules.
3. **Verification**: the agent runs the software and produces evidence a reviewer can check.
4. **Prose**: rules files and skills, kept for what really needs judgement.

Her working loop is the core of this plugin: every time a person corrects an agent, the
correction becomes a deterministic check, not more prose. Slop Doctor is an independent
implementation of those ideas and is not affiliated with her.

The review and trust features (a ratchet that reports a change to the guardrails themselves,
its rule files, scripts, workflows and the tools' config files, as `GUARDRAIL CHANGED`, with
the cases it does not see listed under [guardrail changes](docs/commands.md#guardrail-changes);
a risk tier per change; evidence tied to a git tree) follow two posts by the Claude Code team:
["How the Claude Code team does code review"](https://claude.dev/blog/solving-code-review-at-anthropic/)
and
["How the Claude Code team thinks about verification"](https://claude.dev/blog/how-the-claude-code-team-thinks-about-verification/).
Slop Doctor is a plugin for Claude Code and is not affiliated with Anthropic.

## Status and known limits

Slop Doctor is pre-release; the [changelog](CHANGELOG.md) gives the current version ([earlier releases](docs/changelog-archive.md)). It has
been run on test fixtures, on a few private repositories, and read-only on a few hundred public
ones, but not yet by people outside the project. See the [roadmap](docs/roadmap.md).

- Measured on eight repositories the tool had never seen (release 0.38.0; 0.39.0 measured the same; agent-scored, so treat
  the figures as rough): about 7 in 10 report items were true and worth acting on, about 1 in 10
  was wrong, and the report surfaced four to five in ten of the gaps an engineer reading the repo by
  hand listed as the top ten. Read the report as a starting list to check, not a verdict.
- The audit shows where guardrails exist, not how good the code is. A component can score well
  on thin checks.
- The drafted config is a guess from the file layout. It skips test fixtures, vendored,
  generated, docs, and example code, and reads workspace layouts, but it cannot know how your
  team splits one package into domains; that is what the review after the first report is for.
- Whether a UI's `verify` command is a real end-to-end suite is the team's own declaration
  (`verify.e2e`); the audit cannot check it. For an agent pipeline it cannot tell at all.
- "Runs in CI" means a job in a push or pull request workflow runs the tool on that
  component's files; a job with a job-level `if:` counts, marked as conditional. The audit
  reads GitHub Actions, GitLab CI, CircleCI, Buildkite, Woodpecker and pre-commit.ci. It cannot see whether the job passes.
  It follows scripts, `make` recipes, mise tasks, tox environments, and package scripts
  (workspace fan-outs too) to the commands they run, but for a Python component a `make`
  target, `tox`, or a noxfile that names the tool can still credit it without its scope being
  checked. Another CI system, a task runner it does not follow (`nx affected` to a
  `project.json` target, `bazel`, `just`), or any command it cannot read leaves the check
  `unknown`, so on a large repo many in-CI checks can come out unknown until they are declared.
- Go has its own adapter (golangci-lint, `go vet`, staticcheck, and the compiler), and so has Rust
  (clippy, the compiler, clippy's disallowed lists and cargo-deny bans, dylint). Kotlin, Swift, and
  other languages have no dedicated adapter. They use the generic adapter: ast-grep rules,
  checkstyle, lintr, plus tools you declare in config.
- The UI driver cannot stub network requests, so a screen that depends on a backend needs the
  backend running. Inside Claude Code's Bash sandbox Chromium may not start; run the browser
  outside the sandbox.
- Map matching is per file: when one file holds two features, a change to it plans both.
- Baselines are kept per tool and rule id. Some tools report every banned item under one id
  (Ruff's `TID251`, ESLint's `no-restricted-imports`), so a new banned item under an id that
  already has a baseline must have its existing violations fixed, or be written as an ast-grep
  rule with its own id.
- The audit detects Biome and Oxlint, but the ratchet has no normalizer for their output yet.
- The agent-pipeline adapter has been exercised against a deterministic stand-in, not yet
  against a production pipeline with live model calls.

## Documentation

| | |
|---|---|
| [Getting started](docs/getting-started.md) | From the dry run to a working setup, step by step; upgrading and removing |
| [Concepts](docs/concepts.md) | Layers, levels, the ratchet, the ledger, maps, evidence |
| [Commands](docs/commands.md) | The five commands, the hook, the four command-line tools, and the CI workflows |
| [Configuration](docs/configuration.md) | Every key in `.slop-dr/config.json` |
| [Audit checks](docs/audit-checks.md) | Every check the audit runs, what makes it pass, and how the config is drafted |
| [Verification](docs/verification.md) | UI and agent-pipeline verification, and the `sensitive` flag |
| [Writing adapters](docs/adapters.md) | Adding a language stack or a component kind |
| [Architecture](docs/architecture.md) | How the plugin is put together, for contributors |
| [Roadmap](docs/roadmap.md) | What is built, what is next, and what is not planned |
| [Evidence](docs/evidence.md) | What was measured: 200 repositories, audit accuracy by three AI judges, and an experiment whose result depended on the agent |

## Contributing

Bug fixes, new adapters, and reports from running it on a real repo are all welcome. Field
reports are the most useful contribution at this stage. See [CONTRIBUTING.md](CONTRIBUTING.md)
and the [code of conduct](CODE_OF_CONDUCT.md). Security problems go through
[SECURITY.md](SECURITY.md).

## Licence

MIT. See [LICENSE](LICENSE).
