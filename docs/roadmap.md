# Roadmap

What Slop Doctor does today, what it may do next, and what it will not do. The current version
is in the [changelog](../CHANGELOG.md). Nothing under "What is next" is promised or dated; the
order will follow what real use shows is needed.

## What is built

- **Five skills**, each a slash command: `/slop-dr:audit`, `/slop-dr:encode`,
  `/slop-dr:verify-init`, `/slop-dr:prove`, and `/slop-dr:garden`, plus a hook that suggests
  encode after an agent edits an instruction file such as `CLAUDE.md`. See
  [commands](commands.md).
- **The `slopdr` command line**, which runs without Claude Code (`uvx` or `pip`): audit
  (with `--dry-run`, which writes nothing), vendor, remove, ledger, prove, harvest, garden, and
  scorecard.
- **The audit.** Static: it reads files and git history and never runs your tools. It scores
  each component per layer, reads CI as a closed world (a check it cannot judge is `unknown`,
  not a fail), lets the agent record a [declaration](configuration.md#declared) with its
  evidence, hunts for gaps, and leads the report with the agent's picks. See
  [audit checks](audit-checks.md).
- **Stack adapters** for TypeScript, Python, Go, and Rust, and a generic adapter for every other
  language (ast-grep rules, plus tools you declare). See [adapters](adapters.md).
- **Component adapters** for five kinds: `ui`, `agent-pipeline`, `api`, `cli`, and
  `data-model`.
- **The ratchet** (`check.py`), run in CI: new violations fail, old ones are a baseline to burn
  down, and a change that weakens a guardrail is reported as `GUARDRAIL CHANGED`. It reads the
  output of ESLint, `tsc`, Ruff, mypy, pyright, golangci-lint, and ast-grep. See
  [the ratchet](concepts.md#the-ratchet).
- **Verification** (`verify.py`): per-component verify skills and maps, a runner for CI, and
  evidence tied to a git tree, with a `Slop-Dr-Verified` commit trailer. See
  [verification](verification.md) and [evidence](concepts.md#evidence).
- **The risk tier** (`tier.py`): on every pull request it says whether a change needs one or
  two people, and why. See [the risk tier](concepts.md#the-risk-tier).
- **Garden**: a report of what has decayed (levels, baselines, maps, ledger, instruction files,
  vendored scripts, observed results), with at most three proposed fixes. See
  [gardening](concepts.md#gardening).
- **Harvest and the scorecard**: candidate checks from reverts and review threads, and a way
  to score the audit against hand-checked answer keys.

## Known limits

See [Status and known limits](../README.md#status-and-known-limits) in the README.

## What is next

Intentions, not promises:

- **More evidence from real repositories.** [Field reports](../CONTRIBUTING.md#field-reports)
  from people outside the project are the best test of the audit's accuracy.
- **A public demo repository**: a small app with known gaps, and pull requests that show
  audit, encode, and prove on it.
- **Running the plugin evals** in `evals/`, which are checked for format but not yet run.
- **An agent-pipeline trial** against a production pipeline with live model calls, not only
  a deterministic stand-in.
- **Native Windows support.** The suite does not pass on Windows yet; WSL works today.
- **Ratchet normalizers for Biome and Oxlint.** The audit detects both; the ratchet cannot
  read their output yet.
- **More stack adapters**, such as Kotlin and Swift, which today use the generic adapter.
- **More CI systems.** The audit reads GitHub Actions, GitLab CI, CircleCI, Buildkite, Woodpecker and
  pre-commit.ci; any other CI leaves checks `unknown`.
- **More task runners followed** to the commands they run (`nx affected`, `bazel`, `just`), and
  the scope of a Python tool checked through `make`, `tox`, or a noxfile.
- **Request stubbing in the UI driver**, so a screen that depends on a backend can be exercised
  without one.
- **Finer map matching** than whole files, so a file holding two features does not plan both.
- **Per-item baselines** for tools that report every banned item under one rule id (Ruff's
  `TID251`, ESLint's `no-restricted-imports`).
- **Prove's stale-evidence rule** compares file times, so editing `plan.json` by hand also
  discards evidence that was still good; it could compare content instead.
- **Adapters for `native-app` and `library` components**, which have none yet.
- **Tier 0.** The tier never goes below one person. Its output already says when a change
  `would be 0`; once those blockers have been watched on real pull requests, it may one day
  mean no person. Acting on it would stay the team's decision.

## Not planned

- **Replacing your linter, test runner, or eval harness.** Slop Doctor wraps what exists.
- **Judging code quality with a model.** The levels come from deterministic checks. Findings
  that need judgement are kept apart and never change a level.
- **A hosted service or a dashboard.** Everything is files in your repo and steps in your CI.
- **Auto-merging anything today.** A tier may later say a change needs no person; acting on
  that stays a decision for the team.
- **Trusted authors.** The scripts have no identity to check, so who wrote a change never
  lowers its tier. The old per-component `trust_level` key is still written into drafted
  configs and is not read; the risk tier replaced it.
- **Code hosts other than GitHub**, until someone who uses one wants to build and maintain it.
- **Building an AI reviewer** (parallel finders, voting, severity tags). Slop Doctor may check
  that a reviewer is wired in; it does not build one.
- **A classifier model for the tier.** The levels and the tier stay deterministic.
- **Merge queues, feature flags, staged releases.** Deployment infrastructure, out of scope.
- **Human-time metrics** (approvals per pull request, wait time) for now. They need API
  history; they may later become a `garden` section.
- **Property and differential tests as audit checks**, until a real repo asks for them.
