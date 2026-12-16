# Changelog archive

Releases 0.29.0 and earlier. Newer releases are in [CHANGELOG.md](../CHANGELOG.md).

## 0.29.0

This release fixes what held-out round 19 found: comments in JSONC oxlint configs, pyrefly, cargo aliases and
xtasks, catch-all make rules, more test runners, matrices fed from job outputs, tox env scoping, and checks that
credited a rule or a test by its shape.

Release gate on the commit released: fifteen unseen repositories (viper, validator, glow, just, eza, starship,
pydantic-settings, tox, tenacity, structlog, kysely, unstorage, solid, vite-plugin-react, fastify-cli). Of 464 keyed
results, the audit decided 437: 8 were false passes and 13 false fails (4.8% wrong), and 27 were `unknown`. 0.28.0
has every one of those false results and one false pass more: no regression. The gate first found two problems from
this release's new code (a root golangci-lint action credited to a nested Go module; tsd type tests counted as
unchecked tests); both are fixed here and the gate was re-run on the fixed commit. Fresh agents settled 23 unknowns
with declarations, none wrong. Reviewers rated usefulness 1.9 of 5 on average.

On round 19's keys, before this gate: 0 false passes, 1 false fail and 55 unknown, against 3, 20 and 39 for 0.28.0
(some former passes are now `unknown` where a matrix comes from a job output). On the earlier keys, no new false
result (one key re-ruled with evidence: langgraph's help tests check substrings, not a snapshot).

### Changed

- **CI reading.**
  - A matrix or `--project` value fed from a job or step output reaches no component for certain: `unknown`.
  - `tox -e a,b` runs only the envs it names; `--parallel-live` no longer swallows `-e`; block-scalar env values are
    read whole.
  - cargo aliases in `.cargo/config.toml` are followed, and an xtask's Rust source is read for the cargo commands
    each task runs.
  - A catch-all make rule (`%:`, `.DEFAULT:`) runs for a target with no rule of its own.
  - ava, virtue and `cargo llvm-cov` run tests; a vitest `typecheck` project is a type check; `cargo fmt` runs no
    check; golangci-lint is a Go type check.
- **Tool configs.**
  - `.oxlintrc.json` comments are stripped before `ignorePatterns` is read.
  - pyrefly is a Python type checker (`preset = "all"` is strict).
  - A `no-restricted-syntax` selector matching every node (`*`, `Program`) is a file-type ban, not a banned-API list.
  - A ban of the repo's own `#` subpath imports is a custom rule.
  - A golangci-lint config nothing runs is dead, and reported as not run in CI.
  - A golangci-lint or staticcheck action lints its working directory's Go module only, never a nested module.
  - Cargo `[lints]` with clippy `all = "allow"` voids clippy custom-rule credit.
- **CLI checks and drafting.**
  - A help call is a help snapshot only beside a snapshot library or an equality check on its output, and never on a
    command the test defines itself.
  - A non-zero exit code passed to an `exit_code`-style keyword is an error case; a Rust test comparing the output of
    `CARGO_BIN_EXE_` pins a CLI run.
  - Non-member crates CI never builds, JSON data suites and `*-fixtures` packages are excluded; a crate's front-end
    folder named by a package script is its own component; a Rust binary with an argument parser proposes `cli`.
- **Findings and headline.**
  - The "First, settle" line names what is unread, and is dropped when only test steps are unknown.
  - Tests outside every CI tsc project are their own finding; type tests a CI tsd, tstyche or `vitest --typecheck`
    run checks, and benchmarks, are not counted.
  - The security scanners CI runs are named; an unpinned golangci-lint (`version: latest`) is a finding.
  - A headline step is cut at a clause, and Top gaps does not repeat it.
- **Audit skill.** A tsdown `dts` build with `isolatedDeclarations` does not type-check; nx `includedScripts`;
  Rust's `check`/`clippy`/`test` are its type check; mixed run-time and fixed matrices; Rust CLI run pins.

## 0.28.0

This release fixes what held-out round 18 found: turbo tasks credited to packages that do not define them, shared
ESLint config packages, Rust drafting and test detection, GNU make pattern rules, and several test runners and
GitHub Actions the audit did not read.

Release gate on the commit released: fifteen unseen repositories (urfave/cli, gorilla/mux, echo, fd, mdBook,
ratatui, jsonschema, build, pip-tools, mitmproxy, ky, xstate, msw, TanStack virtual, hono middleware). Of 1,256
keyed results, the audit decided 1,217: 3 were false passes and 20 false fails (1.9% wrong), and 39 were `unknown`.
0.27.0 gives the same false passes and false fails on every key and leaves 3 more unknown: no regression. Fresh
agents settled 25 unknowns with declarations; 1 was wrong. Reviewers rated usefulness 2.1 of 5 on average.

On round 18's keys, before this gate: 2 false passes, 6 false fails and 26 unknown, against 15, 28 and 57 for
0.27.0. On the earlier keys, no new false result (one key re-ruled with evidence: uv's uv-build crate has no tests).

### Changed

- **CI reading.**
  - `turbo run <task>` runs a root package script only when turbo.json registers `//#<task>`; a package without
    the script is not credited.
  - `cargo ... --exclude <crate>` leaves that crate out, also as another crate's path dependency.
  - GNU make pattern rules (`test-%:`) are followed, with `$@`, `$*` and command-line variables substituted.
  - `-v` is a version print only for node, npm, pnpm, yarn, bun and deno; `pytest -v` runs tests.
  - A `working-directory` equal to the `actions/checkout` path is the repo root.
  - `richgo test` is `go test`; borp and tstyche run tests; `tsgo` is a TypeScript type checker.
  - vitest reads the config `--config` names; a `projects` list built at run time credits no component.
  - An input naming a tool's config (`golangci_path`) in another repo's reusable workflow names that tool.
  - `actions-rs/clippy-check` and similar clippy actions run clippy.
- **Tool configs.**
  - A shared ESLint config workspace package is read even when the config's `exclude` leaves it out.
  - A `nolint` naming only linters the golangci-lint config leaves off is reported as silencing nothing.
  - Coverage-ignore comments (`c8`, `istanbul`, `v8 ignore`, `# pragma: no cover`) count as suppressions where a
    coverage threshold is configured.
- **Rust and drafting.**
  - A root crate is drafted as a component named for the crate, keeps its `examples/`, and leaves out fixture trees
    under `tests/`; a fixture `.rs` file gets no clippy or cargo credit.
  - A crate with no tests fails `l3.verify_in_ci`; a binding crate (napi, pyo3, wasm-bindgen) whose host package has
    tests is `unknown`; benches count as tests.
  - Rust CLI tests (assert_cmd, trycmd, expect_test) feed the CLI checks.
- **Findings.**
  - The stale-noqa note is not made where RUF100 is per-file-ignored for every noqa comment.
  - A pre-commit hook running a task runner is followed to the type checker's scope.
  - "cargo-deny cannot fail" names only the matrix values that are continue-on-error.
  - The headline always has a first line, also when the core checks are unknown.
  - Shell plumbing (Add-Content, echo, export) is never named as a reason's evidence.
  - A uv root with `package = false` is not a workspace package.
- **Audit skill.** Type tests check the hand-written declarations they import; bench crates; infra lint and render
  are no tests; informational jobs; Go is a full stack.

## 0.27.0

This release fixes what held-out round 17 found: linter configs for tools nothing installs, CI commands named
differently from the tool they run, a stale-suppression note claimed for files no CI type check reads, and
unquoted globs that the shell expands before the tool sees them. It also makes the audit much faster on big
repositories.

Release gate on the commit released: fifteen unseen repositories (cobra, chi, lipgloss, bat, clap, tracing, the
MCP Python and TypeScript SDKs, fastmcp, logfire, anyio, better-auth, trigger.dev, fastify, openapi-ts). Of 959
keyed results, the audit decided 902: 15 were false passes and 28 false fails (4.8% wrong), and 57 were `unknown`.
0.26.0 gives exactly the same result on every key: no regression. Fresh agents settled 37 unknowns with
declarations; 3 were wrong. Reviewers rated usefulness 2.1 of 5 on average.

On round 17's keys, before this gate: 0 false passes, 2 false fails and 95 unknown, against 15, 5 and 103 for
0.26.0. On the earlier keys, no new false result (two keys re-ruled with evidence: axios and netbox lint with an
unquoted `**`).

### Changed

- **Faster.** A Python test file is parsed only when its text can hold what a check looks for, and once; per-component
  scans of the file list and package manifests are shared. lobe-chat: 42 s to 14 s; litellm: 85 s to 14 s. Results
  are identical.
- **Tools and configs.**
  - An ESLint config that no package.json installs and no CI step runs is dead: no linter, no banned-API list.
  - `rye lint` / `rye fmt` are ruff; `dominikh/staticcheck-action` runs staticcheck; `oxlint --type-check` is a type
    check; `cargo insta test` is a test run.
  - A Biome `importNames` ban is a banned-API entry, not a boundary; a component Biome's file filters leave out gets
    no Biome credit.
- **CI reading.**
  - An unquoted `**` in a command runs under sh as `*`: it reaches one directory level.
  - `pnpm-workspace.yaml` and package.json `workspaces` both declare members.
  - A CI tsc project that checks only declaration files is partial scope.
  - A reason never leads with a publish or release step.
- **Findings.**
  - "Stale ts-expect-error comments already fail CI" only for files a CI tsc project includes.
  - A whole-file disable leads the suppressions finding.
  - Go: the banned-API remedy names forbidigo and depguard.
  - The dry run prints next steps once; no_boundaries does not lead for a small library bounded by `exports` maps.
- **Drafting.**
  - A library (a Go module whose root package is not `main`, a built Python package, a published npm package with
    no `bin`) is drafted `kind: library`; it stays `sensitive`, which only the user lowers. A Next.js app proposes
    `ui`.
  - Bench workspaces inside a package are excluded; root shell scripts join the shell component; a Vim plugin folder
    is its own component.
- **Audit skill.** A component's own suite is the tests written for its code, wherever the config puts them; a
  component that is itself tests; runtime nx/turbo project lists are declared; deploy previews are not CI; Cypress
  is transpile-only.

## 0.26.0

This release fixes what held-out round 16 found: how far a CI command reaches (a `cd` into one folder, nested Go
modules, workflow env values, path filters), repositories' own lint plugins, ignore lists that cover a whole
component, and pre-commit hooks named differently from the CI command that runs them.

Release gate on the commit released: fifteen unseen repositories (fzf, go-gh, go-plugin, toml, tauri, rye, quart,
databases, remix, the Vitest VS Code extension, t3-env, elysia, refine, novu, cal.com's platform starter kit). Of
1,819 keyed results, the audit decided 1,716: 15 were false passes and 5 false fails (1.2% wrong), and 103 were
`unknown`. 0.25.0 gives exactly the same result on every key: no regression. Fresh agents settled 99 unknowns with
declarations; 1 was wrong. Reviewers rated usefulness 2.3 of 5 on average.

On round 16's keys, before this gate: 6 false passes, 2 false fails and 94 unknown, against 23, 47 and 75 for
0.25.0. Some former passes are now `unknown` where the audit had credited a check by luck. On the earlier keys, no new
false result (one key re-ruled with evidence: pydantic-ai).

### Changed

- **Run scope.**
  - `cd <dir> && <command>` in a CI step or a package script runs only in that folder.
  - A Go command stops at nested Go modules (a folder with its own `go.mod`).
  - `${{ env.X }}` resolves from workflow, job and step `env:`.
  - A job gated on a paths-filter output counts only for the components the filter matches.
  - mage targets, `pipenv run`, and steps in a generated project outside the checkout are read; `tsrs` is a
    TypeScript type checker; a checker script that raises on its findings exits non-zero.
- **Lint configs.**
  - A repository's own oxlint or ESLint plugin (a workspace package) gives custom rules; its rule that allowlists
    each package's imports is a boundary check.
  - `no-restricted-imports` blocks built by a local helper per area are boundaries.
  - A component every hand-written file of which the linter ignores has no linter; a `!` entry in oxlint
    `ignorePatterns` no longer hides the entries after it.
  - A pygrep hook whose pattern names no identifier, and a restricted rule at `warn` with no `--max-warnings 0`,
    ban no API; both still count as custom rules.
  - mypy `exclude` paths narrow partial-scope coverage.
- **Findings.**
  - A pre-commit hook `<tool>-<sub>` matches the CI command `<tool> <sub>`.
  - A type-checker pass that covers none of the component's files is a fail; partial scope names the checker that
    covers most.
  - The leak finding skips `scripts/` and deploy tooling.
  - `oxlint-disable` and `biome-ignore` count as suppressions.
- **Drafting.**
  - A vendored tree with a pin manifest is excluded whole; a root holding only config files is no component.
  - A nested Go module CI does not build is excluded with a reason.
  - The root is named after the repository when a `verify-<name>` skill exists.
  - `api` is not proposed from test folders or from a client library's OpenAPI file.
- **Audit skill.** Tests that run a committed build artifact do not test its source unless CI rebuilds it; Go's
  `vet`/`build`/`test` count as its type checker; cross-repo reusable workflows; tstyche; nested Go modules; an
  evidence shape for a `*_configured` fail with no config.

## 0.25.0

This release fixes what held-out round 15 found: tools the audit did not read yet, CI systems it did not read, and
a skill rule that let a component count as tested through another package's imports.

Release gate on the commit released: the last thirteen unseen repositories of the study pool (hugo, bubbletea,
ripgrep, openai-python, create-t3-app, pipenv, sentry-python, lobe-chat, prefect, payload, tldraw, smolagents,
outline). Of 1,180 keyed results, the audit decided 1,105: 23 were false passes and 47 false fails (6.3% wrong), and
75 were `unknown`. 0.24.0 gives exactly the same result on every key: no regression. The gate first found one false
statement from this release's new code (a stale ts-expect-error note claiming files go unchecked); it is fixed here
and the gate was re-run on the fixed commit. Fresh agents settled 38 unknowns with declarations; 1 was wrong.
Reviewers rated usefulness 2.2 of 5 on average.

On round 15's keys, before this gate: 1 false pass, 32 false fails and 39 unknown, against 8, 100 and 78 for
0.24.0. On the earlier keys, no new false result (three keys re-ruled with evidence: gradio, nestjs, marimo).

### Changed

- **More tools are read.**
  - dependency-cruiser run with `--config`.
  - Biome GritQL plugins (custom rules; an import ban is a banned API).
  - A hatch env script that runs mypy.
  - A flat ESLint config named by `eslint -c`.
- **ESLint 9 and later load no `.eslintrc*`** unless `ESLINT_USE_FLAT_CONFIG=false`; such a file is no linter
  config (fixes false passes).
- **CircleCI** (`.circleci/config.yml`) is read like a workflow.
- **nox sessions CI runs are followed for every stack**, not only Python.
- **A repository checker script CI runs is a custom rule** when it parses repo source, reads files and exits
  non-zero. Its name alone never counts.
- **More of CI is followed:** `vp run`, pnpm `/regex/` script names, and reusable workflows' `inputs`.
- **A stale ts-expect-error note claims files go unchecked** only when CI runs no task runner the scan cannot
  follow.
- **Placeholder tests** (`expect(true).toBe(true)` only) are no suite.
- **Findings.**
  - The pre-commit finding names only hooks whose tool no CI step runs.
  - Suppressions inside proc-macro output are generated.
  - The stale ts-expect-error note is scoped to files a CI tsc run checks.
  - A security scanner whose job cannot fail "runs in CI but cannot fail".
  - A tooling config re-exporting a shared config is no cross-package leak.
  - A ruff pre-commit hook lints nothing where ruff's exclude covers the files.
- **Drafting.**
  - Example projects inside a package are excluded.
  - Internal crates (`publish = false`) fold into their parent crate.
  - Below the fold threshold, each named Python package is its own component.
- **Audit skill:**
  - partial reach counts only through the component's own project, or when another package's checks cover all
    of its source;
  - a package listed in the component's paths is its own source;
  - turbo run from a package folder scopes to that package.

Vendored scripts are unchanged; re-vendoring only updates the version stamp.

## 0.24.0

This release fixes what held-out round 14 found. Most of its false results came from a few tools and configs the
audit did not read, and from turbo task graphs. It also drafts large monorepos into fewer components.

Release gate on the commit released: twelve public repositories nobody had opened before (caddy, axum,
cryptography, faker, marimo, langgraph, markitdown, TanStack form, prisma, shadcn-ui, react-hook-form, wagtail). Of
1,281 keyed results, the audit decided 1,203: 8 were false passes and 100 false fails (9.0% wrong), and 78 were
`unknown`. 0.23.0 gives exactly the same result on every key: no regression, and no gain on this round, whose
causes are new. 89 of the false fails are one repository (prisma: dependency-cruiser with `--config`, Biome GritQL
plugins and custom lint scripts not read yet). Fresh agents settled 47 unknowns with declarations; 3 were wrong,
all from this release's looser partial-reach skill rule, which 0.25 tightens. Reviewers rated usefulness 2.3 of 5
on average.

On round 14's keys, before this gate: 1 false pass, 10 false fails and 290 unknown, against 25, 143 and 376 for
0.23.0. On the earlier keys, no new false result; a few passes credited from unrelated commands are now unknown.

### Changed

- **Python type checkers.**
  - Every configured checker is seen. One whose scope misses the component (a mypy config for one file) no
    longer hides another that reaches it (strict pyright).
  - Coverage counts the union of the checkers CI runs.
  - A repository script named for the tool (`run-mypy`) counts as running it.
  - A local pre-commit hook's `entry` and `args` are followed.
  - flake8-tidy-imports `banned-modules` is a banned-API list.
- **JavaScript and TypeScript configs.**
  - A shared ESLint base that no config extends is no linter (fixes false passes).
  - An Oxlint config re-exported from `vite.config.ts` (vite-plus) is read.
  - Biome `noRestrictedImports` is a boundary.
  - A konsistent import ban CI runs is a banned-API list; one CI is not seen running is unknown.
- **CI reading.**
  - Vercel CI runs the turbo tasks tagged `ci`, plus `vercel.json` build commands.
  - A filter that selects nothing the component holds reaches nothing (fixes a false pass), and an expression
    filter is unknown.
  - super-linter's `VALIDATE_*` inputs select what it runs.
  - A lint driver script the audit cannot read leaves rule checks unknown, never a hard fail.
  - A test script that only echoes runs no test, and a crate with no tests has no suite (fixes false passes).
  - `nest build` type-checks, and `on: merge_group` gates.
- **Rust:** a crate-wide `#![allow(warnings)]` voids clippy's banned-API and custom-rule credit for that crate
  (fixes false passes).
- **Findings.**
  - An AGENTS.md that is a no-agents policy gives no prose-rule findings.
  - The "stale noqa already fail CI" note names the paths where RUF100 is off.
- **Drafting at scale.**
  - Past 25 components, published packages of one stack under one parent that share tooling fold into one
    component, with a note on how to split one back out.
  - Vendored crates fold into one component; generated API clients are excluded.
  - vercel/ai drafts 17 components, not 98.
- **Audit skill, declaring results:**
  - outside-CI statements count per package;
  - test helpers used by other packages' tests are not tested by them;
  - partial reach, build type checks, super-linter inputs and turbo root tasks.

Vendored scripts are unchanged; re-vendoring only updates the version stamp.

## 0.23.0

This release fixes what held-out round 13 found: a tool's own excludes, a Go stack, and CI reading that settles
more unknowns. Vendored scripts changed (`check.py` counts a suppression pattern once when two stacks list it),
so target repos must re-vendor.

Release gate on the commit released: twelve public repositories nobody had opened before (cal.com,
meilisearch, zulip, reflex, litestar, django-rest-framework, dify, openai-agents-python, pydantic-ai, continue,
drizzle-orm, vercel/ai), the largest round yet. Of 2,502 keyed results, the audit decided 2,126: 25 were false
passes and 143 false fails (7.9% wrong), and 376 were `unknown`. None is new, checked result by result: 0.22.0
gives 25, 144 and 376 on the same keys. The gate first found two regressions in this release's own code (the Go
stack's golangci-lint credit, and a template literal read as an import); both are fixed here and the gate was
re-run on the fixed commit. Most false results come from a few tools the audit does not read yet: a konsistent
rule (vercel/ai, 87 false fails), an Oxlint config re-exported from vite.config.ts (dify, 28), a shared ESLint
base taken for a config (continue, 11 false passes). Fresh agents settled 323 unknowns with declarations; 1 was
wrong. Reviewers rated usefulness 1.9 of 5 on average.

On round 13's keys, before this gate: 1 false pass, 8 false fails and 89 unknown, against 23, 19 and 120 for
0.22.0. On the earlier keys, no new false result.

### Added

- **A Go stack.**
  - Drafting from `go.mod`.
  - The linter is golangci-lint (v1 or v2 config); depguard and forbidigo give banned APIs and boundaries, and
    ruleguard rules count as custom rules.
  - The type checker is the compiler (`go build`, `go vet`, `go test` in CI); tests are `go test`, narrowed by
    package patterns.
  - golangci's own path excludes are its scope; the lint action reaches only its `working-directory`.

### Changed

- **golangci-lint run by CI with no config** lints with its default linters.
- **An import inside a template literal** (a code generator's output) is no leak.
- **A tool's own excludes are its scope.**
  - ruff `exclude` and `extend-exclude`, read even from a ruff.toml that tomllib cannot parse.
  - ty `src.exclude` written as `./dir/`.
  - pyright and basedpyright `exclude`, and pyright `extends` is followed for strict.
  - A component all of whose files a tool excludes has no such tool. This fixes false passes.
- **ESLint:**
  - ESLint that never reaches a package lints nothing (fixes false passes).
  - A rule switched off (`"off"`, `0`) is no boundary check (fixes a false pass).
  - An ignore that leaves a few generated files out no longer fails the whole component.
- **CI reading:**
  - Matrix variables in run lines expand per row (with `exclude:`).
  - `uses: docker://` steps run their `args:`.
  - In-repo Python scripts that import no tool and spawn none are inert.
  - Cargo commands reach only the crates they build (`-p`, `--manifest-path`, workspace members); this fixes
    false passes. `cargo nextest run` is a test runner.
  - shellcheck run by CI, directly or through make, is the shell linter.
  - `--exit-zero` credits nothing.
  - Unknown reasons name the deciding commands first.
- **Findings and headline:**
  - A tool CI runs only in a step that cannot fail is "runs in CI but cannot fail".
  - A format check run after the same job's fix step can never fail, and says so.
  - A Cargo workspace gets no no-boundaries finding.
  - The boundary finding names a relative import that crosses a package root.
  - A TypeScript test that asserts import rules and runs in CI is a boundary check.
- **Audit skill, declaring results:**
  - a test driver is not a test of itself, and test helpers are not verified by the tests that import them;
  - the bot-commit rule means CI bots only;
  - rules for matrix and label-gated commands, a tool's own excludes, and evidence hops.

## 0.22.0

This release fixes what held-out round 12 found. Most of it is scope: a gate is credited only for what it really
covers. It also makes audits about 15 times faster on large repositories, and makes the headline's "Nothing stands
out" line hold only when it is true.

Release gate on the commit released: twelve public repositories nobody had opened before, including three
in languages earlier rounds had not covered (gitea in Go, uv in Rust, litellm), AI agent frameworks (mem0,
OpenHands, AutoGPT, autogen) and young repositories. Of 1,248 keyed results, the audit decided 1,128: 23 were
false passes and 19 false fails (3.7% wrong), and 120 were `unknown`. None is new, checked result by result:
0.21.0 gives 27, 20 and 120 on the same keys. Most false passes left come from a tool's own `exclude` the audit
does not read yet (ruff, pyright, ty); 0.23 starts there. Go and .NET have no stack yet. Fresh agents settled 93
unknowns with declarations; 2 were wrong. Reviewers rated usefulness 2.3 of 5 on average.

On round 12's keys, before this gate: 0 false passes, 3 false fails and 32 unknown, against 5, 35 and 34 for
0.21.0. On the 80 earlier keys and round 11's, no change.

### Changed

- **Faster.**
  - Path globs are indexed, and command parsing and script following are cached.
  - A dry run on formbricks drops from 277 s to 19 s, and on Infisical from 15 s to 6 s. Results are identical.
- **Run scope.**
  - A pytest run of only part of a component's tests credits `l3.verify_in_ci` only from a workflow without a
    `paths:` filter, and the pass says how many test files it runs.
  - A command before `|| true` (or `|| :`, `|| exit 0`) credits no tool.
  - ruff `fix = true` without `--exit-non-zero-on-fix`: fixable violations never fail the lint, the detail says
    so, and the "stale noqa already fail CI" note is not given.
  - `ruff check --fix-only` lints nothing.
- **More of CI is read.**
  - `pnpm install` runs workspace packages' install lifecycle scripts (`prepare`, `postinstall`), and a tsc
    there counts.
  - A Node script that forwards its arguments to pnpm reads as `pnpm <args>`.
  - `go vet`, `staticcheck`, `helm lint` and `ct lint` count as configured linters when CI runs them.
  - Migration and coverage-report commands, and a super-linter step that validates only prose, no longer hold a
    type check at unknown.
  - CI tsc type-checks JavaScript only with `checkJs`.
- **Config and ownership.**
  - oxlint `ignorePatterns` leave paths out (fixes a false pass).
  - A shared oxlint config package is read through its imports: its local plugins count as project rules, and
    its restricted-syntax lists as banned APIs.
  - An API contract inside another API component's paths is credited only to that component (fixes a false
    pass).
  - ty's `src.include` limits its coverage.
  - A ruff banned-API table counts only when its TID rule is selected.
- **Headline.**
  - "Nothing stands out" requires every component's linter and type checker configured and run in CI, and its
    tests run in CI.
  - A repository with no CI at all says so first.
  - A component with a proposed kind shows that kind's first adapter gap, marked proposed and not scored.
- **`l3.cli_error_cases`** counts unittest-style exit assertions (`assertRaises(SystemExit)`, an exit code
  compared to non-zero).
- **Drafting.**
  - Lint-preset packages go to `exclude`.
  - A `setup.py` that calls no `setup(` is no manifest.
  - Globs that own no file are dropped.
- **Audit skill, declaring results.**
  - The list of actions that do not block a fail is examples, with the rule stated.
  - A workflow whose triggers or `paths:` leave the component out settles any action in it.
  - pre-commit.ci does not block a fail when in-repo CI runs the same hooks.
  - A linter config for other files sets up nothing.
  - Tests count only when they run the component's code.

Vendored scripts are unchanged; re-vendoring only updates the version stamp.

## 0.21.0

This release fixes what held-out round 11 found. In round 11 the real gap was most often an
`unknown` that the repository's own files could settle. This release reads more of those files, so
the gap becomes a decided result. Dry-run reports also get shorter, and rule suggestions now come
only from the repository's own text.

Release gate on the commit released: ten public repositories nobody had opened before, all applications,
AI repositories and younger repositories (formbricks, hoppscotch, wger, Infisical, dspy, aider,
crewAI, Marinara-Engine, opensox, Arnold). Of 994 keyed results, the audit decided 960: 5 were false passes
and 35 false fails (4.2% wrong), and 34 were `unknown`. None is new: 0.20.0 gives 5, 36 and 35 on the same
keys. The gate first found one new false pass (a root Playwright suite credited to a component it never
tests); this release fixes it, and the gate was re-run on the fixed commit. 26 of the false fails are one
repository whose shared Oxlint plugin's rules are not read yet. Fresh agents settled 22 unknowns with
declarations; 1 was wrong. Reviewers rated usefulness 2.5 of 5 on average.

On round 11's keys, before this gate: 0 false passes, 2 false fails and 9 unknown, against 2, 10 and
24 for 0.20.0. On the 80 earlier keys: 7, 17 and 142, against 7, 17 and 152.

### Changed

- **More CI commands are read.**
  - `just <recipe>` is followed like a make target.
  - `bun test`, `playwright test`, and test runners wrapped in `c8` or `nyc` count as test runners.
  - turbo `run <task>` with filters is read as turbo. Setup commands (`pre-commit install`,
    `playwright install`) run no check.
- **More results are decided rather than unknown:**
  - a type checker run only in `continue-on-error` steps fails, naming the step;
  - `next build` with `typescript.ignoreBuildErrors` checks nothing;
  - `tsc --noCheck` credits nothing;
  - a tsup or tsdown `dts` build type-checks its package, and one whose `dts.entry` leaves entries
    out fails, naming them.
- **`playwright test` counts only for a component with test files under its config's `testDir`.**
- **A workflow run only on pushed tags gates nothing** and credits no in-CI check. Before, a release
  workflow could pass `l2.typechecker_in_ci` (a false-pass risk).
- **Config reading:**
  - ESLint `globalIgnores()` leaves paths out. This fixes a false pass.
  - ESLint and Oxlint base configs imported by workspace package name are read.
  - `eslint-plugin-boundaries` in Oxlint is a boundary tool. A dependency-cruiser config with no
    `error` rule credits nothing.
  - The shellcheck pre-commit hook is a shell linter.
  - clippy `disallowed-*` lists count as banned APIs.
  - A root `[tool.pyright]` that CI never runs is a `not_in_ci` finding.
- **Drafting:**
  - test packages and base-config folders fold into the root;
  - a Python or TypeScript package with no matching-stack root around it gets its own component;
  - `.mts` and `.cts` files are TypeScript.
- **Headline:**
  - a strict-mode-holes item never shows for a component whose type checker CI does not run;
  - when that is unknown, the item is marked uncertain and never comes first;
  - `strictNullChecks` is costed as a code migration, not one setting;
  - `l2.typechecker_strict` says "is configured strict", never "runs strict".
- **Dry runs fold adoption and review process into one line** at the end:
  `Not shown: N adoption steps and M review-process checks (see audit.json, or --full)`. Metrics
  show only the suppression count. A new `--full` flag shows everything.
- **PR template testing prompt:** any line asking how the change was tested counts (test,
  verification, validation), checklist items included; a link does not. A template with no such
  line is a `no_test_prompt` finding.
- **Rules from the repository's own text.**
  - A prose rule that names an import, module or global becomes a stack-native snippet (ruff
    `banned-api`, ESLint `no-restricted-imports`, import-linter), carrying the rule's own scope or
    not given.
  - A rule some sibling packages have and others do not is shown as "extend `<rule>` at
    `<file:line>` to `<packages>`".
  - Scaffold and template instruction files give no rule.
- **Audit skill, declaring results:**
  - third-party actions that plainly are not the tool no longer block a declared fail;
  - read every push and pull request workflow;
  - rules for `dts` builds, `ng build`, and checkers run by test plugins;
  - find which tool really enforces a boundary before declaring it.

Vendored scripts are unchanged; re-vendoring only updates the version stamp.

## 0.20.0

This release fixes what held-out round 10 found and starts the usefulness work: reviewers on 48
repositories found the audit accurate but said it changed little of what they do. Gaps that were
buried in passes and unknowns now become findings, and the report's first line names one thing
worth doing, with its cost.

Release gate on the commit released: twelve public repositories nobody had opened before, six
libraries held back for this release (jinja, pluggy, cattrs, nitro, execa, jotai) and, for the first
time, six applications and young repositories (umami, paperless-ngx, mealie, langfuse, browser-use,
labby). Of 438 keyed results, the audit decided 414: 2 were false passes and 10 false fails (2.9%
wrong), and 24 were `unknown`. None is new: 0.19.0 gives the same false results on the same keys and
leaves 28 unknown. Both false passes (an ESLint flat config's `globalIgnores()` is not read) and 7 of
the false fails (an oxlint base config imported by package name is not read) are long-standing and
listed for 0.21. Fresh agents settled 17 unknowns with declarations; 2 were wrong, both where the
audit does not model the tool (a tsup `dts` build, an oxlint boundaries plugin).

Reviewers rated usefulness 2.2 of 5 on average. Where the report missed the real gap, it was most often
an `unknown` the repository's own files could settle; that is the first theme for 0.21.

### Changed

- **Workflows written in YAML's one-line form are read.** `on: { push: ..., pull_request: ... }`,
  and flow mappings and lists in `with:`, `env:` and `matrix:`, read like the block form. Before,
  every such workflow was ignored, which gave false fails on linter and verification checks.
- **Formatters credit nothing as linters**: `oxfmt`, `prettier --check`, `biome format`, `dprint`,
  `ruff format`, `black`, `isort`. A `lint` script that runs only formatters is "no linter".
  `tools.linter` naming a formatter is refused when the config loads. This fixes a false pass
  (`biome format` credited biome).
- **tsconfig `files` entries are paths, never globs.** tsc expands only `include`, so a wildcard
  in `files` names no file. This fixes a false pass (pinia).
- hatch: `hatch fmt --check` runs ruff, `hatch test` runs pytest, and `hatch run <env>:<script>`
  follows the env's scripts. `hatch fmt` alone is an autofix and credits nothing.
- **pre-commit.ci is seen through its bot's commits.** With no `ci:` block and no badge, commits by
  `pre-commit-ci[bot]` among the last 200 show that pre-commit.ci runs the hooks. Before, the new
  pre-commit finding said the hooks ran in no CI on such a repository (pluggy).
- `ember-tsc`, `glint` and `tsrx-tsc` read like tsc.
- A tox or nox selection given by a matrix expression resolves per matrix row.
- Reasons quote the step's own text and give what the audit inferred separately.
- ruff `flake8-import-conventions` `banned-from` and `banned-aliases` count as project rules when
  selected, not ignored, and run in CI with that selection.
- Drafting leaves out generated code (an unasync target folder, or files marked `AUTOGENERATED`,
  `DO NOT EDIT`, `@generated`) and records why under `exclude_reasons`. `tests/<pkg>` attaches to
  `<pkg>`. A published package is never folded into the root. Nuxt 4 extending its generated
  tsconfig is strict by default.

### Added

- **Gap findings.** A known tool's config that CI never runs (mypy, pyright, bandit, typos,
  shellcheck, ...) is a `not_in_ci` finding. A Python type checker that CI runs on under half of a
  component's source is a `partial_scope` finding, and the pass says `covers N of M source files`.
  A check the audit can decide (a task runner lints other packages and this one has no target) is a
  fail, not unknown.
- **One thing worth doing.** The headline's first line is the top-ranked gap finding with a cost
  class (`Worth doing first (<cost>): ...`). A test-only relaxation is never first. When nothing
  ranks, the line says `Nothing stands out: ...`.

Vendored scripts are unchanged; re-vendoring only updates the version stamp.

## 0.19.0

This release gives the `api`, `cli`, and `data-model` kinds their own verification adapters,
following the approved design for those kinds. Before, these kinds scored only "tests run in CI"
at layer 3, and `prove` listed them as not verifiable. It also fixes what held-out round 9 and a
held-out check of the new adapters found, and closes several safety gaps in the adapters'
templates and the CLI case runner. Vendored scripts changed (`verify.py` and
`suppressions.json`), so target repos must re-vendor.

Release gate on the commit released: six public repositories nobody had opened before
(werkzeug, hatch, httpcore, ofetch, pinia, TanStack table). Of 340 keyed results the audit
decided, 1 was a false pass and 3 were false fails (1.2% wrong); 21 were `unknown`. None is new:
0.18.0 gives 1 false pass and 4 false fails on the same keys. The false pass (a glob in a
tsconfig's `files`, which tsc does not expand) and both of one repository's false fails (a
workflow `on:` written as a one-line `{ ... }` mapping is not read) are long-standing, and 0.20
fixes them first. Fresh agents settled 13 unknowns with declarations; none was wrong.

The new adapters were checked separately on 13 repositories they were not tuned on: on their own
checks, 1 false pass and 7 false fails, whose recurring causes this release fixes. The same review
found the four safety issues listed under Security, all fixed here.

Known issue: when a repository's `lint` script runs only a formatter, the `unknown` reason can
suggest naming that formatter in `tools`, which would wrongly pass the linter checks. Do not name
a formatter (`oxfmt`, `prettier`, `biome format`, `ruff format`, `black`) as a linter; 0.20 refuses it.

### Added

- **Component adapters for `api`, `cli`, and `data-model`.** Each has checks, a scaffold
  (assess, wrap, harden: existing contracts, snapshots, and migrations are never edited), a
  `prove.md`, a skill template, and a map template. Every component starts sensitive.
  - `api`: `l3.api_contract_present`, `l3.api_contract_drift`, `l3.api_contract_tests`,
    `l3.api_contract_complete`, plus `call.py`, a stdlib driver that records one exchange. For
    a sensitive component it records only the shape of each body, and it never records header values.
  - `cli`: `l3.cli_runs_present`, `l3.cli_interface_snapshot`, `l3.cli_cases_valid`,
    `l3.cli_error_cases`, plus example case files and a component entry with a `--help` snapshot.
  - `data-model`: `l3.dm_schema_found`, `l3.dm_drift`, `l3.dm_migrations_apply`,
    `l3.dm_property_tests`, `l3.dm_compat_fixtures`, plus Django, Alembic, Prisma, and
    Flask-Migrate component entries, and first Hypothesis and fast-check round-trip tests.
  - Each kind also has `l3.<kind>_stable` and `l3.<kind>_sabotage_caught` (`l3.dm_*` for
    data-model), graded from `measured.json`.
- **Generic runner steps.** `verify.py ci` runs `commands.drift`, `commands.migrate`, and one
  `snapshot:<name>` step per `verify.snapshots` entry (`{name, command, file}`). A snapshot passes
  when the command prints exactly the committed file. The runner never writes that file, and a
  sensitive component gets line counts only. `measure` and `record-sabotage` now work for every
  kind, not only agent pipelines.
- **CLI case runner.** With `verify.cases_dir` and `commands.cli` set, `verify.py ci` runs each
  `<cases_dir>/*.json` case. Each case runs without a shell, in a fresh temporary directory, with
  its own home, `TZ=UTC`, and a C.UTF-8 locale. Cases can check the exit code, stdout and stderr
  against goldens or inline text, substrings, files created, and normalize patterns, with a
  timeout of 60 s by default. `{repo}` in `commands.cli` is the repository's absolute path.
- **`scratch_db.py`**, a stdlib wrapper that gives one command an empty SQLite or loopback
  Postgres database (`SLOPDR_SCRATCH_PG`) and then removes it. It never touches an existing
  database. The data-model entries run migrate and drift through it.
- **A static asset scan** (`slopdr/assets.py`) for contracts, contract tests, snapshots,
  property tests, migrations, and error-exit asserts. A signal counts only as a file name or in
  import or call position in a test file. "Not found" fails only when every owned test file is
  Python, JavaScript, or TypeScript. Otherwise it is `unknown`, and a `declared` entry can settle it.
- **Config keys** `commands.drift`, `commands.migrate`, `commands.cli`, and `verify.snapshots`,
  `contract`, `contract_tests`, `property_tests`, `cases_dir`, `compat_dir`, all validated. A
  layer 3 row can now be `unknown`. Seven of the new checks are declarable.
- **Drafting proposes adapter kinds.** `proposed_kinds` names `api`, `cli`, or `data-model`
  with the reason (migrations, a console entry point or CLI library, an OpenAPI document or
  routes). `kind` stays `unclassified` until a person picks one.
- **CI reading:** `tap`, Django's `manage.py test`, `django-admin test`, and `python -m django test`
  count as test runners. poe tasks are followed like package scripts. `astral-sh/ruff-action`
  runs ruff. `astro check`, `nuxt typecheck`, and `nuxi typecheck` run tsc. `sfw` and `dotenv` are
  launchers. `ty: ignore` and `pyrefly: ignore` are suppressions.

### Changed

- **`l3.verify_in_ci` for `api`, `cli`, and `data-model`.** The component's own test suite
  in CI still passes the check, because the adapter adds its checks on top of the repo's tests
  and does not replace them. Any of the new runner steps also counts as something to run, and
  the remedy names them.
- **Drift and migrate from CI.** API drift passes when one CI job regenerates the contract and then
  diffs it, where a difference fails the job (not before `|| true`). Data-model drift
  passes on `makemigrations --check`, `alembic check`, `prisma migrate diff --exit-code`,
  `flask db check`, or `drizzle-kit check` in CI. Migrate passes only in a job with its own
  database (`services:` or containers). A compare script no CI runs is named.
- **No contract or schema found is never `na`.** On a component a person typed `api` or
  `data-model`, the dependent checks fail with a remedy naming `verify.contract`. Next to an
  OpenAPI document, a JSON Schema is not the API contract.
- **Drafting:** packages under `benchmark(s)/`, `bench/`, or `e2e/` fold into one component per
  stack. A published workspace package always stays its own component.
- `.vue`, `.svelte`, and `.astro` files are TypeScript source for suppressions, coverage, and
  ownership.
- A missing generated tsconfig base, or one outside the checkout, makes strict unknown. A short,
  cited table of published strict bases counts as strict when the package is a declared dependency.
- The strict-unknown remedy says to settle the check with a `declared` entry backed by in-repo
  evidence, not "by hand".
- The scaffolds say that a drift command must write no tracked file and name four observed traps.
  A harden step that edits an existing file waits for consent.

### Fixed

- ESLint and Oxlint restricted-import rules and in-config plugins credit only the components
  their config block's `files` globs reach. A rule scoped to one folder had been credited to every
  component. This was a false-pass risk.
- A `no-restricted-imports` ban of a folder's own index (a barrel) is no boundary. This was a
  false-pass risk.
- A `[tool.ruff]` table that sets only `target-version`, `line-length`, or `indent-width`, with
  ruff named nowhere else, is no linter config. This was a false-pass risk.
- A CI job that checks out another repository at the workspace root credits nothing. A step whose
  `working-directory` is outside the checkout reaches nothing. `go test` reaches a component only
  when it has `_test.go` files. These were false-pass risks.
- `l3.api_contract_tests` counts a validator only against this component's contract. This was a
  false-pass risk.
- `pytest.raises(SystemExit)` around `--help` or `--version` is no error case. A help snapshot
  suite must call the CLI with `--help` or `-h`, or name its snapshots per command. These were
  false-pass risks.
- `ruff format`, `black`, and `isort` credit nothing, so `ruff format --check` no longer passes
  `l2.linter_in_ci`.
- A linter's published pre-commit hook run in CI counts as its configuration, but a `repo: local`
  hook does not. Hook entries are followed through task runners such as `uv run poe lint`.
- A quoted last argument in a `run:` value keeps the script followed.
- Exit codes compared in any assertion form now count as error cases, and so do tests that run
  the CLI and compare its output. TypeORM migrations and `.sql` files under a migrations folder
  count as migrations. Property tests elsewhere in the repo that import the component's models
  count.

### Security

- **CLI cases run with an allowlisted environment.** A case had inherited the caller's whole
  environment, so tokens, cloud credentials, and config overrides reached the CLI under test. Now
  only `PATH` (and `SYSTEMROOT`, `COMSPEC`, `PATHEXT`, `WINDIR` where present) is copied, then
  the temporary home, locale, and XDG entries, then the case's `env`. **This changes behaviour:**
  a case that needs `CARGO_HOME`, `VIRTUAL_ENV`, `NODE_PATH`, or a proxy must set it in its `env`.
- **Prisma datasource URLs.** `scratch_db.py --prisma-schema PATH` gives the scratch URL to
  every `url`, `directUrl`, and `shadowDatabaseUrl` read as `env("NAME")`. It refuses (exit 2,
  nothing run) a literal URL, an unreadable schema, or a schema with no datasource block.
  `--url-var` may be given several times. The Prisma template names no fixed schema path.
- **Django aliases.** The scratch settings replace every database alias, not only `default`.
  `makemigrations --check` opens every database, so Django drift also runs through the wrapper.
- **`scratch_db.py --canary`** runs the command once against a database that cannot exist. It
  exits 0 when the command failed and its output shows the canary database, 3 when the command
  succeeded (it reads another database), 4 when it failed for another reason (nothing proven), 2
  on a timeout or refused options, and 127 when the command could not start. The scaffold runs it
  before registering a wrapped command.
- **Flask-Migrate** has a recipe that runs `flask db upgrade` and `flask db check` only through
  the wrapper.

### Known limits

- A generator that only adds files passes a whole-tree `git diff`, because `git diff` does not
  see untracked files.
- A drift check that runs only as a pre-commit hook is not followed into CI evidence.
- An API contract found elsewhere in the repo matches routes by folder names only. Routes
  registered in code need `verify.contract`.

### Upgrade notes

- **Re-vendor.** `verify.py` (the new runner steps, CLI cases, and the case environment) and
  `suppressions.json` changed. Run `slopdr vendor`.
- **Results can change without any change to the repo.** `api`, `cli`, and `data-model`
  components get new `l3.*` rows, and some that were `na` now fail. Some passes that came from
  scoped ESLint rules, other repositories' checkouts, or format checks become fails or unknown.
  Commit the new `levels.json` if it changes.

## 0.18.0

The 0.17.0 release gate on six unseen repositories left no false passes and 2 false fails.
Reviewers flagged two false-pass risks: autofix jobs and `tox -f`. This release fixes those and
the other patterns the round found, and builds changes E, G, and H of the usefulness design.
No vendored script changed; target repos need not re-vendor.

### Added

- **xo** is a TypeScript linter: `xo.config.{js,cjs,mjs,ts}`, `.xo-config*`, or an `"xo"` key in
  `package.json`. `xo` in CI or a package script runs it.
- **`node --test`** is a test runner, and `coverage run --debug <value>` launches what follows.
- **`TOX_ENV`, `TOXENV`, and `NOXSESSION`** in a workflow's, job's, or step's `env:` select the
  tox envs or nox sessions a run with no `-e` or `-s` runs.
- **A linter the audit does not read.** With no linter found, a CI command reaching the
  component that runs `standard`, `dprint check`, or (for JS and TS files) a `lint` package
  script that runs no known tool makes `l2.linter_configured` unknown, not failed.
- **Suppression policing (design G).** The suppression finding counts source and tests apart,
  and names a setting that already fails stale ones in CI, such as `stale noqa comments already
  fail CI (ruff RUF100)`. Read: mypy `warn_unused_ignores`, `strict`, and
  `ignore-without-code`; ruff `RUF100`; pyright `reportUnnecessaryTypeIgnoreComment`; ESLint
  `reportUnusedDisableDirectives`; tsc for `@ts-expect-error`.

### Changed

- **Evidence names the gating workflow (design E).** When several workflows satisfy a check,
  the detail names the one that runs on pull requests, not on tags only, publishes nothing, has
  no path filter, and runs the most commands, then `; +N more`.
- **One list of next steps (design H).** The headline's three steps come from one ranked list
  and wrap onto a second line instead of being cut. `## Next steps` names every component that
  shares a step on one line. `## Adopting Slop Doctor` numbers `review.tier_in_ci` after the
  gaps. The dry run's `Adopting writes:` line takes at most two lines.
- **Workspace boundary finding** counts only members with code of their own: not shims,
  re-exports, config-only members, or test apps under `test`, `tests`, `__tests__`, or `e2e`.
- **Native-TOML tox** keeps a command's other words around `{replace = "posargs", ...}`.
- **Unknown reasons** name only the tox and nox envs CI selects, and a task named by a template
  is a reason only when it could reach the component.

### Fixed

- An autofix job (one that commits what a `--fix`, `--write`, or `--apply` run changed) is no
  gate, unless it also runs `git diff --exit-code`. A CodSpeed job and a `--codspeed` or
  `--benchmark-only` test run are no test gate. These were false-pass risks.
- `tox -f <factors>` selects only the envs whose name holds every factor, not every env. This
  was a false-pass risk.
- A tsconfig `extends` package outside the repo, with no `strict` in the files read, leaves
  `l2.typechecker_strict` unknown, not failed.
- Type tests in a `type` or `types` folder, and a `@ts-expect-error` or `@ts-ignore` right before
  a type assertion in a test file, are not counted as suppressions.

### Measured

Release gate on the commit released: six large public repositories nobody had opened before
(textual, sqlmodel, yarl, TanStack router, starlight, nuxt ui). Of 116 generic results the audit
decided, 13 were false passes and 3 false fails (13.8% wrong); 18 were `unknown`. None is new:
0.17.0 gives the same results on five of the six, and on starlight 0.18.0 turns 3 false fails
into `unknown`. 11 of the 13 false passes are one repository and one cause, ESLint rules
scoped by `files` to one folder credited to every component, which 0.19 fixes first. A second
fresh agent made no declaration on these six; each held back where the skill says to.

Across every tuned and private key, false fails went from 17 to 15 and false passes stayed at 7.

### Upgrade notes

- **Re-vendoring is optional.** `check.py`, `verify.py`, `tier.py`, the normalizers, the
  suppression patterns, and the workflow templates are unchanged; `slopdr vendor` only updates
  `.slop-dr/bin/VERSION`.
- **Results can change without any change to the repo.** An in-CI pass that came only from an
  autofix or benchmark job, or from a `tox -f` env, can become a fail or unknown. Some linter
  and strict fails become unknown. Commit the new `levels.json` if it changes.

## 0.17.0

The 0.16.0 release gate on six unseen repositories left 5 false passes, all in one monorepo, and
3 false fails. This release fixes the patterns behind them and the report wording the reviews
flagged. No vendored script changed; target repos need not re-vendor.

### Added

- **basedpyright** is a Python type checker: `basedpyrightconfig.json` or
  `[tool.basedpyright]`, read before pyright. Strict is `"strict"` or `"all"`, and `"off"`
  switches it off. CI runs of `basedpyright` are read for path scope, like pyright.
- **Ruff `banned-module-level-imports`** (`TID253`) counts as a banned-API list, like
  `banned-api`. Per-file-ignores of `TID253` take that credit away.
- **Text-wide pygrep hooks.** A `repo: local` pygrep hook over every text file
  (`types: [text]`) counts for `l2.custom_rules_present` when its pattern names a word. It does
  not count as a banned-API list.
- **Path-filter note.** When every push and pull request trigger of a workflow has a `paths:`
  or `paths-ignore:` filter, a passing in-CI detail ends `(runs only when <globs> change)`.
- **JS test files.** `*.tests.ts` and a bare `tests.ts` (any JS or TS extension) are test files.
- **Drafting** keeps a `docs` package: a `docs` folder with its own `package.json` or
  `pyproject.toml` and code besides `conf.py` is drafted like any other package.

### Changed

- **Pre-commit hooks are judged by their `entry`.** A hook that states an `entry` credits a tool
  only when the entry runs it, after a `bash -c` script is unwrapped. `entry: true` or
  `bash -c "export ..."` credits nothing. An in-repo script the entry runs counts when its text
  names the tool.
- **Honest kinds pass `l3.kind_set`.** Layer 3 of `api`, `cli`, `data-model`, `native-app`, and
  `library` components now scores `l3.kind_set` (pass) and `l3.verify_in_ci`. `slopdr garden`
  shows such a layer 3 as `tests run in CI`, `tests not run in CI`, or `tests in CI: could not
  tell`, as the audit report does.
- **Unknown reasons name the likeliest commands.** Commands that reach the component come first,
  then those whose words suggest the check. Unrendered template text and build or publish steps
  are never named. A task named by a template reads `on a task named by a template, which the
  audit does not render`.
- **Linter evidence** names the credited linter's own command first, then `pre-commit`.
- **Verified commits** line reads `(k stamped; merge commits skipped)`.

### Fixed

- `uv build`, `uv venv`, `twine check`, `twine upload`, and a shell comment after an
  assignment are inert, not opaque.
- A `tox` command whose environments or config the audit cannot resolve is opaque, not
  followed with no commands.
- `pnpm <name>` with no package script of that name is read as the binary, not as opaque.
- Subshell parentheses are dropped, so `(echo "${{ ... }}" && exit 1)` is inert and
  `(cd sub && ruff check .)` is read.
- Matrix `include` entries written as flow mappings (`- { tox: py311 }`) are read, so
  `tox -e ${{ matrix.tox }}` resolves.
- `ty check <paths>` reaches only components under those paths.
- A `!` pattern in Ruff per-file-ignores turns the code off for the files it does not match.

### Measured

Release gate on the commit released: six large public repositories nobody had opened before
(uvicorn, click, attrs, got, swr, h3). Of 51 generic results the audit decided, none was a false
pass and 2 were false fails (3.9% wrong); 2 were `unknown`. A second fresh agent made 2
declarations; neither was wrong.

### Upgrade notes

- **Re-vendoring is optional.** `check.py`, `verify.py`, `tier.py`, the normalizers, the
  suppression patterns, and the workflow templates are unchanged; `slopdr vendor` only updates
  `.slop-dr/bin/VERSION`.
- **Honest kinds' layer 3 changes once.** It now counts `l3.kind_set`, so a committed
  `levels.json` changes on the next audit: `1 of 1` becomes `2 of 2`, and a component whose
  tests do not run in CI reads level 1, not 0. Commit the new `levels.json`.
- **Results can change without any change to the repo.** A pre-commit hook whose entry runs
  nothing no longer credits a tool, and some in-CI checks move from pass to unknown.

## 0.16.0

The 0.15.0 release gate on six unseen repositories left 4 false passes and 1 false fail. This
release fixes the patterns behind them and the report wording those reviews flagged. No
vendored script changed; target repos need not re-vendor.

### Added

- **Ruff per-file-ignores.** A Ruff `banned-api` table does not count for a Python component
  when `per-file-ignores` or `extend-per-file-ignores` turn `TID251` (or `TID`, `TID2`, `ALL`)
  off for all of its `.py` files. This applies to `l1.banned_api_list` and
  `l2.custom_rules_present`. See [audit checks](audit-checks.md#audit-checks).
- **Switched-off type checkers.** mypy with `ignore_errors = true` in its top section, and
  pyright with `typeCheckingMode = "off"`, count as no type checker. The next configured one is
  judged. When none is left, `l2.typechecker_configured` fails with the reason, and a CI run of
  the switched-off tool credits nothing.
- **`metrics.shallow_commits`** in `audit.json`: the commits read on a shallow clone, else
  `null`. The history metrics then read `(shallow clone: <n> commits read)`.
- **`.pyi` files** are Python source, for map coverage and the other source counts.

### Changed

- **Plain `tsc` does not follow `references`.** Only `tsc -b` or `--build` reaches the
  referenced projects. Plain `tsc` on a solution config with `"files": []` reaches nothing. A
  package script's `tsc -b` is no longer read as `tsc -p`.
- **pre-commit hooks with `pass_filenames: false`** reach only the paths their `entry` and
  `args` name (`mypy src`), for the in-CI checks and for `--strict`.
- **More hits are not suppressions.** The audit's count, and now the hot-spot finding too,
  leave out more type tests (`*.test-d.js`, a test file named for types such as
  `types.test.ts`, `api-types.test.ts` or `middlewareTypes.test.tsx` but not
  `prototype.test.ts`, the folders `type-tests/`, `types-tests/`, `test/types/`, `tests/types/`, and
  any JS test file that only asserts types), test data (`__fixtures__/`, `testdata/`,
  `test(s)/data/`, `test(s)/fixtures/`), and matches inside a one-line string. The vendored
  ratchet still counts them all.
- **An honest kind's layer 3.** When `l3.verify_in_ci` is the only scored layer 3 check, the
  Guardrails cell reads `tests run in CI`, `tests not run in CI`, or `tests in CI: could not
  tell`, and the Next steps line reads `- <c> layer 3: l3.verify_in_ci (tests not run in CI)`.
  Levels and `levels.json` are unchanged.
- **The CODEOWNERS finding ranks after the gaps** in the headline's Next steps, before prose
  rules and suppression hot spots.
- **`review.codeowners` remedy.** With a CODEOWNERS file present, it reads `Extend <file> so
  that it assigns an owner to ...`. `.slop-dr/config.json` still needs an owner; the generated
  and vendored `.slop-dr/` files are never counted as unowned.
- **Workflows on other events.** A workflow that runs only on events other than push or pull
  request gets its own warning, naming the events (`1 workflow runs on issues, not on push or
  pull request, and is not counted: <file>`). Both warnings use "workflow" or "workflows" to
  match the count.
- **The audit skill** counts coverage wrappers (`nyc`, `c8`, `coverage run`) as running the
  tests, never takes a build tool's type check (tsdown or rollup `dts`, typedoc) as the type
  checker, names a multi-tool script for each tool, and removes a `tools` entry whose result
  reads wrong in favour of a declaration.

### Fixed

- A launcher that runs a shell (`uv run bash x.sh`, `poetry run sh x`, `npx bash x.sh`) is
  followed into the script.

### Measured

Release gate on the commit released: six more large public repositories nobody had opened
before (tqdm, httpie, date-fns, scrapy, marshmallow, llama_index). Of 127 generic results the audit
decided, 5 were false passes (3.9%) and 3 false fails (6.3% wrong); 7 were `unknown`. 0.15.0 gives
the same results on all six, so none is new. All 5 false passes are in one monorepo, where a
type-check job that checks one package was credited to every package. A second fresh agent made 8
declarations; none was wrong.

On the 0.15.0 release-gate repositories, now tuned data, false passes went from 4 to 1. Across
every tuned and private key, false passes went from 11 to 7.

### Upgrade notes

- **Re-vendoring is optional.** `check.py`, `verify.py`, `tier.py`, the normalizers, the
  suppression patterns, and the workflow templates are unchanged; `slopdr vendor` only updates
  `.slop-dr/bin/VERSION`.
- **Results can change without any change to the repo.** A switched-off type checker, a Ruff
  banned-API table ignored per file, or a plain `tsc` on a solution config no longer passes.

## 0.15.0

The fresh reviews of 0.14.0 found 22 false passes, the result that costs the most trust. Most
came from a config credited without its scope. This release applies the rule: every config
that credits a component has its scope applied, and a rule with no live entry credits nothing.
No vendored script changed; target repos need not re-vendor.

### Added

- **pre-commit.ci by its badge.** With no `ci:` section, a link or badge to `pre-commit.ci` in
  a README, CONTRIBUTING, or docs page counts as pre-commit.ci running the hooks, unless a
  workflow runs pre-commit itself. The pass detail names the file. See
  [audit checks](audit-checks.md#audit-checks).
- **Local pygrep hooks.** A `repo: local` hook with `language: pygrep` that reaches a Python
  component's `.py` files counts for `l1.banned_api_list` and `l2.custom_rules_present`.
- **Inline ESLint plugins.** A plugin whose rules are defined in the config (an object with
  `rules`, inline or bound to a name in the file) counts as custom rules, as one imported from
  a relative path did. `n/no-restricted-import` can be a scoped boundary, like
  `no-restricted-imports`.
- **`.mypy.ini`** is read like `mypy.ini`, in mypy's order (`mypy.ini`, `.mypy.ini`,
  `pyproject.toml`, `setup.cfg`), with its `files` as mypy's scope.
- **tox and nox envs from the CI matrix.** `tox -e ${{ matrix.x }}` (and nox `-s`) takes each
  value of the job's `strategy.matrix`, including `include` entries. In tox commands,
  `{env:X:default}` reads as its default.
- **`vue-tsc`** is read like `tsc` for which files it reaches. `tsc --noCheck` reaches nothing.

### Changed

- **tsconfig scope.** `files`, `include`, and `exclude` are each inherited along `extends`, with
  TypeScript's defaults (`**/*`; `node_modules`, `bower_components`, `jspm_packages`, and the
  `outDir`). A `.js` file counts only with `allowJs` or `checkJs`. This applies to
  `l2.typechecker_configured`, `l2.typechecker_in_ci`, and `l2.typechecker_strict`. A
  component none of whose roots is checked by its nearest tsconfig fails
  `l2.typechecker_configured` with `tsc is configured in <tsconfig>, but its project (...)
  checks none of this component's files`. Strict is judged by each root's nearest tsconfig.
- **ESLint ignores.** Flat-config global ignores (also from imported configs), legacy
  `ignorePatterns`, and `.eslintignore` are read. A component whose files are all ignored has no
  ESLint linter, and that config's rules count for nothing.
- **Restricted-* rules need a live entry.** `no-restricted-syntax`, `-imports`, `-globals`, and
  `-properties`, in any plugin's form, count only when they are not `off` and keep at least one
  entry after comments are stripped.
- **Honest kinds keep the test check.** For `api`, `cli`, `data-model`, `native-app`, and
  `library`, `l3.verify_in_ci` is judged by the test gate, as for `unclassified`. Its fail
  reads `no CI workflow for this component runs its test suite`. The verify-skill checks stay
  not applicable. A layer whose only scored check passes shows its top level, so such a
  component with tests in CI shows layer 3 at level 3.
- **A pre-commit hook with no workflow running it is unknown.** A Python component's hook that
  runs the tool, with no workflow running pre-commit and no sign of pre-commit.ci, leaves the
  in-CI check unknown (`it may run on pre-commit.ci, which is configured outside the
  repository`), not fail.
- **Type tests are not suppressions.** The audit's suppression count leaves out `*.test-d.ts`
  files, `dts-test/` folders, and `__tests__/` files that only assert types. The vendored
  ratchet and the hot-spot finding still count them.
- **Benchmarks are not tests.** A `*.bench.*` file is no test file, even in a `tests/` folder.
- **Drafting.** A symlinked build file (`requirements/pyproject.toml` pointing at the root's)
  seeds no component.
- **The audit skill** never declares fail for an in-CI check while CI may run outside the
  repository (pre-commit.ci, a badge, a bot), judges third-party actions only by the audit's
  own lists, and treats recursive runners as reaching workspace members only.

### Fixed

- A pre-commit hook's own `files:` and `exclude:` are read in the `-   id:` style too.
- A tsconfig `include` such as `rollup.*.js` no longer reaches every file.
- **Import boundaries from `no-restricted-imports` (regression in 0.14.0).** The rule in effect
  for a file decides: a later block or oxlint override that sets the same rule replaces an
  earlier one. An entry counts as a boundary only when it bans another in-repo directory or
  workspace package; a ban of a third-party module, a builtin, or the package's own name is not
  a boundary.
- **YAML ESLint configs.** `no-restricted-*` rules in `.eslintrc.yml` count when they have a live
  entry, as in JSON and JS configs.
- **In-repo scripts with no extension** (`scripts/check`) run by a CI step are followed when the
  file is in the repository and its shebang, if any, names a shell. A variable glued to a
  program name (`${PREFIX}ruff`, `$VENV/bin/mypy`) is read as a path prefix.

### Measured

Six more large public repositories nobody had opened before (httpx, starlette, flask, axios,
express, vitest), frozen benchmark at the build before the last fixes. Of 170 generic results
the audit decided, 16 were false passes and 1 a false fail (10.0% wrong); 10 were `unknown`. All
17 come from two regressions this benchmark caught, both fixed in this release: the scoped
`no-restricted-imports` boundary rule from 0.14.0 credited a boundary that a later override
replaced, or that banned only a third-party or the package's own name (16), and the new
live-entry rule did not read YAML ESLint configs (1). The other five repositories had no false
pass and no false fail. A second fresh agent made 4 declarations; none was wrong.

A release gate on the exact commit released: six more unseen repositories (loguru, typer,
black, requests, zustand, react-router). Of 206 generic results the audit decided, 4 were false
passes (1.9%) and 1 a false fail (2.4% wrong); 0.14.0 on the same repositories: 23 false passes
and 1 false fail of 202 (11.9% wrong).

On round 4's repositories of 0.14.0, now tuned data, false passes went from 22 to 4. Across every
tuned and private key, false passes went from 28 to 7.

### Upgrade notes

- **Re-vendoring is optional.** `check.py`, `verify.py`, `tier.py`, the normalizers, and the
  suppression patterns are unchanged; `slopdr vendor` only updates `.slop-dr/bin/VERSION`.
- **Results can change without any change to the repo.** A TypeScript config that excludes a
  component, an ESLint config that ignores it, or an empty restricted-* rule no longer passes.
  Honest-kind components gain a layer 3 level. Some in-CI fails become unknown. The suppression
  count can drop. Re-run the audit and commit `.slop-dr/levels.json` when it changes.
- **Known gap.** For a component ESLint ignores, `l2.linter_configured` still says `no linter
  config found at or above <root>`.

## 0.14.0

Six fresh reviews of 0.13.0 showed false fails as a long tail of config locations the audit did
not read. This release adds the general rule first (a tool CI runs counts as configured), then
the specific locations. No vendored script changed; target repos need not re-vendor.

### Added

- **A tool CI runs counts as configured.** When the stack finds no config, a known linter or
  type checker that a counted CI workflow command runs on the component's files passes
  `l2.linter_configured` or `l2.typechecker_configured`, with the detail `<tool> runs in CI on
  this component's files (<workflow>); no config file found`. Wrappers and formatter runs do not
  count, nor does a tool whose own config sits at or above the component. Strict then passes
  only when that CI run of mypy or tsc passes `--strict`. See
  [audit checks](audit-checks.md#audit-checks).
- **Reusable workflows and `$/` uses.** A job's `uses: ./.github/workflows/<file>.yml` or
  `$/.github/workflows/<file>.yml` is followed, and `$/` local composite actions are read like
  `./`. A workflow whose only trigger is `workflow_call` is no longer warned about as manual.
- **More inert commands.** Variable assignments (also with `${{ }}` or an array), `prettier`,
  `i18next`, `pip` and `uv pip` commands, `docker buildx`, `python -m build`, and `vite build`
  with no checker plugin in a `package.json` at or above it. A Python or Node script in the
  repo, or one fed in by a here-document, is inert when its text names nothing that can start a
  program or load a check tool; a Python script must import only standard modules, a Node
  script must have no relative or dynamic import.
- **TypeScript:** Oxlint `jsPlugins` that name a relative path count for
  `l2.custom_rules_present`. A vite-plus `lint` block in `vite.config.*` is an Oxlint config,
  and `vp lint` and `vp check` run Oxlint. A `no-restricted-imports` rule in a block whose
  `files` names a directory, forbidding another in-repo package or directory, counts for
  `l1.boundaries_declared`.
- **Python:** flake8 config in `[tool.flake8]` (Flake8-pyproject) and `tox.ini`, and `flake8p`
  as running flake8. mypy overrides that turn strict on (`strict = true`, or every per-module
  `--strict` flag) make the component strict when they cover all its modules. Nox sessions
  include the noxfile's own helper functions they call; their test-runner lines count for
  `l3.verify_in_ci`, scoped by the words after `--` when the session reads `session.posargs`.

### Changed

- **The ESLint config chain.** The nearest ESLint config is read with the ESLint configs it
  extends or imports by relative path, and a legacy `.eslintrc` without `root: true` with the
  next one up.
- **tsconfig scope after `extends`.** A tsconfig that states no `include` or `files` takes them
  from the last `extends` base that does, relative to that base.
- **Test runners and `tsc -p` are scoped.** `pytest` path arguments (and `a.py::test` ids) limit
  which components it reaches. `tsc -p <project>`, `tsc -b <project>`, or plain `tsc` reaches
  the files its project's `include` and `files` state, and a solution config what its
  `references` reach.
- **Drafting.** A Sphinx docs tree (only `conf.py` as code, beside `.rst` or `.md` files) is
  skipped like `docs`. A `fixtures` folder that is part of a Python package's source, outside
  any test folder, is drafted as source.

### Fixed

- **`${{ }}` is one word.** A workflow expression's `||` no longer splits a command, and a
  variable assignment holding one is read whole.

### Measured

Six large public repositories nobody had opened before (pytest, rich, aiohttp, svelte, vue core,
prettier), frozen benchmark, each keyed by a fresh reviewer. Of 148 generic results the audit
decided, 22 were false passes (14.9%) and 8 false fails (20.3% wrong); 6 were `unknown`. 0.13.0
gives the same 22 false passes on these repos, so they are not new in this release, and 19 of
them come from two TypeScript repos where a config is credited without its scope (tsconfig
`exclude`, an ESLint rule whose entries are all commented out). They are the first target for
0.15. A second fresh agent made 3 declarations; 1 was wrong (a linter declared not run in CI
that pre-commit.ci, configured outside the repository, runs).

On the round-3 repos of 0.13.0, now tuned data: 3 false passes and 33 false fails became 1 and 1.

### Upgrade notes

- **Re-vendoring is optional.** `slopdr vendor` only updates `.slop-dr/bin/VERSION`.
- **Results can change without any change to the repo.** A configured check may now pass from
  a CI run alone, and its strict check may then fail; more unknown in-CI checks become a plain
  pass or fail; a TypeScript component may gain a boundary. Re-run the audit and commit
  `.slop-dr/levels.json` when it changes. Declarations the audit now computes are reported as
  no longer needed.

## 0.13.0

Six fresh reviews of untuned repositories after 0.12.0 showed the same patterns: CI reached
the tools through task runners the audit did not follow, strict mode judged by the wrong rule,
and declarations that could not cite more than one file. This release fixes those patterns.
The vendored `check.py` changed (the glob matcher), so target repos should re-vendor.

### Added

- **Task runners followed.** mise tasks (`mise run <task>`, `mise <task>`, `[tasks.<name>]` in
  `mise.toml` and the other mise configs, and file tasks), tox environments (`tox.ini`,
  `tox.toml`, `[tool.tox]`, `setup.cfg`; plain `tox` runs the `envlist`), and `nub run` are
  read through to the commands they run, each in its own working directory. So are `make`
  recipe lines that `cd` (`cd frontend && yarn lint` runs `yarn lint` in `frontend`), and
  workspace fan-outs (`pnpm -r`, `npm run <s> --workspaces`, `yarn workspaces foreach`,
  `lerna run`, and filters), in each selected member's folder. A task file the audit cannot
  read keeps the check `unknown`. See [audit checks](audit-checks.md#audit-checks).
- **prek** reads as pre-commit (`prek run`, `uvx prek`, `j178/prek-action`). `prek.toml` is
  not read yet.
- **A failing step re-raised later is a gate.** A `continue-on-error: true` step with an `id:`
  counts when a later step of the job tests `steps.<id>.outcome == 'failure'` (or
  `!= 'success'`) and exits non-zero.
- **Evidence chains in `declared`.** Evidence may hold several hops, each `<file>:<line>` with
  its own backquoted quote, joined by ` → ` or ` -> `. Each hop is re-checked against its own
  file. Evidence for an in-CI check must start in a CI config. See
  [`declared`](configuration.md#declared).
- **A warning for a glob that matches no file**, for each `exclude` glob and component `paths`
  glob.
- **mypy strict from flags.** mypy counts as strict when every flag `--strict` turns on is set
  one by one, or when `--strict` is passed where mypy runs: a CI command, a `make` target CI
  runs, or a pre-commit hook. The pass detail names where.
- **TypeScript 6 is strict by default.** From TypeScript 6.0 (the component's `typescript`
  dependency, a pnpm catalog, or `@typescript/native-preview`), a tsconfig that never sets
  `strict` is strict, unless an `extends` base could not be read or a solution config covers
  none of the component's files.
- **`extends` a workspace package.** `"extends": "@scope/tsconfig/base.json"` resolves to the
  repository's own package with that name.
- **Biome file filters.** Biome counts as a component's linter only when its `files` and
  `linter` include and ignore globs (Biome 1 and 2) leave in some of its source files.
- **More prose instruction files.** The prose metric, garden, and findings read `AGENTS.md` in
  any case, `.github/copilot-instructions.md`, `.cursorrules`, `.windsurfrules`, and
  `.cursor/rules/`, as well as `CLAUDE.md` and `.claude/rules/`.

### Changed

- **`l2.typechecker_strict` judges the config only.** A strict config no longer fails because
  CI's run does not reach the component; `l2.typechecker_in_ci` already says that.
- **A job's working directory reaches only its own components.** A command that is not a tool
  itself (a package script, a task runner) reaches only the components with files under its
  working directory. pre-commit and prek still reach every component.
- **`l3.verify_in_ci` is `na`** for an `unclassified` JavaScript or TypeScript component with no
  test files, with the detail `the component has no test files`. Python is not judged this way.
- **Unknown reasons name the real blocker first**: opaque commands that reach the component
  come before others. More shell noise is inert (`continue`, `break`, `shift`, a bare
  redirection, `curl ... | bash`, `base64`, calls to a shell function the workflow defines).
- **Remedies follow one rule: `tools` first, then `declared`.** An in-CI unknown from a command
  the audit does not follow says to name that command in `tools`, re-run, and declare only
  what is still unknown. An unknown `l3.verify_in_ci` points to `declared`, not to checking
  by hand. `/slop-dr:audit` follows the same rule.
- **In-repo scripts and task runners are followed up to 5 levels**, up from 3.

### Fixed

- **Glob matching.** A `dir/**` glob with a wildcard in `dir` (`packages/template-*/**`) matched
  no file. It now matches every file under each folder it names. A real folder whose name
  holds `[` (`routes/[[version]]/**`) still matches as written. The fix is in the vendored
  `check.py` too.
- **`l3.verify_in_ci` for `ui` and `agent-pipeline` components is never `unknown`.** For those
  kinds the check asks whether CI runs `verify.py`, which the audit always reads; CI it could
  not read no longer turns that fail into `unknown`. The audit skill now says what the check
  means for each kind, and that only text on the cited line goes in backquotes.

### Measured

Six more large public repositories nobody had opened before (hono, poetry, excalidraw,
sqlalchemy, trpc, open-webui), frozen benchmark, each keyed by a fresh reviewer. Of 295 generic
results the audit decided, 3 were false passes (1.0%) and 33 false fails (12.2% wrong in all);
only 12 were `unknown`, against 66 on the previous six. Two config locations the audit does not
read yet (an oxlint plugin loaded by `jsPlugins`, and oxlint configured through vite-plus) make 25
of the 33 false fails. A second fresh agent settled all 12 unknowns with declarations; 2 were
wrong, both `l3.verify_in_ci` on `ui` components, which is fixed in this release (see Fixed).
On the six repos the 0.12.0 benchmark used, now tuned data: 24 wrong results became 8.

### Upgrade notes

- **Re-vendor.** Run `slopdr vendor --repo .`: `.slop-dr/bin/check.py` changed.
- **Results can change without any change to the repo.** Checks that were `unknown` behind
  mise, tox, or `make` may now pass or fail; a strict check that failed only on CI reach may
  pass; a JavaScript component with no tests gets `na` for `l3.verify_in_ci`. Re-run the audit
  and commit `.slop-dr/levels.json` when it changes. Declarations the audit now computes are
  reported as no longer needed.
- **A declaration for an in-CI check whose evidence starts outside a CI config is now stale.**
  Cite the workflow line first, then the file it runs, as a chain.

## 0.12.0

Three large public repositories reviewed after 0.11.1 (pip, nest, gradio) had 14% of generic
results wrong, most of them CI the audit could not read answered as "fail". This release reads
CI as a closed world, lets the agent settle what the script cannot, and leads the report with
findings. No vendored script changed; target repos need not re-vendor.

### Added

- **Closed-world CI reading.** Every command a counted CI job runs is a known tool, a wrapper
  the audit followed, an inert command (an explicit list: `echo`, `cd`, `git`, installs,
  version prints, shell builtins, text filters, setup and upload actions, ...), or opaque. An
  in-CI check (`l1.boundaries_in_ci`, `l2.linter_in_ci`, `l2.typechecker_in_ci`,
  `l3.verify_in_ci`) fails only when no opaque command could reach the component; otherwise it
  is `unknown`, naming up to three opaque commands. See
  [Every CI command is read](audit-checks.md#every-ci-command-is-read).
- **Command position.** A tool counts only where it is the command being run: first, or after
  a known launcher (`python -m`, `uv run`, `npx`, `pnpm exec`, `cargo`, `sudo`, `env`, ...),
  across `&&`, `||`, `;`, `|`, and line breaks. A tool name in another command's arguments no
  longer counts. `bash -c` strings are read as commands; here-document bodies are not.
- **Other CI systems.** A `.circleci/`, `.gitlab-ci.yml`, `Jenkinsfile`, `azure-pipelines.yml`,
  `.travis.yml`, `.buildkite/`, or similar config at the root makes a failing in-CI check
  `unknown`, even with the tool declared in `tools`.
- **In-repo scripts are followed.** A CI step running `bash x.sh`, `./x.sh`, or
  `scripts/x.sh` is read into the script, up to 3 levels, in the caller's working directory
  until a `cd` moves it. A script it cannot read (missing, binary, over 2000 lines) makes a
  failing in-CI check `unknown`. Local composite actions and `make` recipes (with
  prerequisites) are followed too.
- **`l3.verify_in_ci` can be `unknown`**, for the same CI reasons, instead of failing.
- **The `declared` key** for a component: a result for a check the audit could not tell,
  settled by reading the repository, with evidence that starts `<file>:<line>` and quotes what
  the line says in backquotes, `by` (`agent` or `person`), and `date`. The audit re-checks the
  evidence each run; a stale one leaves the check `unknown`. An applied one shows as
  `pass (declared)` or `fail (declared)` and counts toward the level. `/slop-dr:audit` proposes
  declarations for the lines under `## Could not tell` and writes them only when you agree.
  See [`declared`](configuration.md#declared).
- **`## Declared`** in `audit.md`, after `## Could not tell`: every declaration, its status
  (applied, stale, or no longer needed), and its evidence. `audit.json` gets a top-level
  `declared` list and `"declared": true` on each check a declaration settled.
- **Findings first.** `audit.md` opens with `## Findings` after the headline: a configured tool
  CI does not run (or a commented-out workflow step), strict mode with holes, packages
  CODEOWNERS leaves unowned, workspace packages with no import boundary, prose rules a check
  could enforce, and suppression hot spots, each with its file and line. The headline's next
  steps start with them. `audit.json` gets `findings`, each with a short `headline`. See
  [Findings](audit-checks.md#findings).
- **`## Adopting Slop Doctor`.** Until `.slop-dr/config.json` is committed, the steps that set up
  Slop Doctor itself (`l1.suppressions_ratcheted`, `l2.ratchet_in_ci`, every `l3.*` check,
  `review.tier_in_ci`) are listed in their own section, not in the headline or Top gaps.
  `audit.json` gets `config_committed`, and each gap `adoption`.
- **Python:** ty's `src.include` and `src.exclude` are read as its scope; nox sessions are
  read, so CI running `nox -s lint` credits only what that session runs; pygrep-hooks
  `python-no-*` hooks count as a banned-API list.
- **Semgrep** configs that CI runs count as a banned-API list and as custom rules, for Python and
  generic components.

### Changed

- **TypeScript strict mode.** `compilerOptions` are merged along the `extends` chain, and a
  strict-family flag switched off beside `strict: true` (`noImplicitAny: false`, say) turns
  strict off, with the flag and its file named. A solution tsconfig with only `references` is
  judged by the referenced projects that cover the component.
- **TypeScript components with several paths** need a linter and a tsconfig at or above every
  root, and strict is judged at each.
- **Runner names keep a single `:`**: `pnpm test:browser` no longer counts as `pnpm test`.
- **Top gaps** shows one line per check and remedy, naming every component it fails for.
- **Drafting.** `_vendor`, `vendored`, and `extern` are vendored code, never drafted from. A
  drafted component never contains another of its stack.
- **Faster on large repos.** Each CI command is parsed once per audit: a 10k-file monorepo went
  from 3.5 minutes to 12 seconds, with identical results.

### Measured

Six large public repositories nobody had tuned against (fastapi, celery, vite, immich, zod,
streamlit), each keyed by a fresh reviewer: 8.8% of the 274 generic results the audit decided
were wrong (5 false passes, 19 false fails), against 14% for 0.11.1 on three other unseen repos;
66 results were `unknown`. A second fresh agent, following `/slop-dr:audit` without seeing the
keys, settled 31 of those with declarations, none wrong. The 35 left are mostly lint and type
checks run through task runners the audit does not follow yet.

### Upgrade notes

- **Re-vendoring is optional.** `slopdr vendor` only updates `.slop-dr/bin/VERSION`.
- **Results can change without any change to the repo.** Many in-CI checks that failed may now
  be `unknown`, most often `l3.verify_in_ci`, and a pass that rested on a tool name inside
  another command's arguments is no longer a pass. Settle unknowns with `/slop-dr:audit`.
  Re-run the audit and commit `.slop-dr/levels.json` when it changes.

## 0.11.1

The four results the public-repo study's large-repo reviews still showed wrong after 0.11.0, and one
found while documenting it. No vendored script changed; target repos need not re-vendor.

### Fixed

- `l3.verify_in_ci` follows test suites behind task runners: a test runner reached through the package
  scripts Nx, turbo, npm-run-all, or nested `npm run` resolve now counts (TanStack query).
- A component made only of symbolic links (plus at most a `setup.py`) gets `not applicable` for its code
  checks instead of borrowing another component's config (mlflow).
- An ESLint plugin loaded from the repository itself counts for `l2.custom_rules_present` (mlflow).
- `l2.typechecker_strict` is off when a strict flag is switched off in the top-level mypy section, not only
  in an override; the detail names the flags (langchain). `warn_redundant_casts` and
  `implicit_reexport = true` are recognised too.
- `ty` has no strict mode, so `l2.typechecker_strict` is not applicable for it, instead of failing.

On the four large repos' hand-checked keys (382 results after removing 20 entries that are now correctly
not applicable): 1 false pass and 6 false fails, from 4 and 8 in 0.11.0. Private trial keys: 0 false
passes.

## 0.11.0

Fixes from the public-repo study: the audit run as a dry run on 45 popular public repositories,
and four large ones (pydantic, TanStack query, langchain, mlflow) each reviewed by an agent acting
as their maintainer, against a hand-checked answer key. On those four keys (402 results) the
audit went from 8 false passes and 42 false fails to 4 and 8, and the headline's next steps from
false in all four repos to 1 false step of 12. The private trial keys stay at 0 false passes.
The vendored scripts did not change; results can, because conditional jobs now count (see
Upgrade notes).

### Added

- **A third result, `unknown`** ("could not tell"), for a check the audit cannot judge from the
  files. It earns no credit and holds the level, but it is never a gap: never in the headline,
  Next steps, or Top gaps. `audit.md` lists each one under a new `## Could not tell` section,
  with why and how to tell the audit. A check becomes unknown when CI runs a task runner the
  audit does not follow (`nx`, `turbo`, `lerna run`, `bazel`, `just`, `task`, `moon`, `rush`,
  `pants`, `earthly`, `dagger`, or `make` with a recipe it cannot read), when the generic stack
  finds a linter config it cannot read (`.golangci.yml`, `detekt.yml`, ...), or when a
  component's linter or type checker configs sit below its root. Declaring the tool in `tools`,
  or splitting the component, settles it. See
  [Could not tell](audit-checks.md#could-not-tell).
- **`slopdr scorecard` counts `unknown`** apart: an audit `unknown` against a keyed `pass` or
  `fail` is neither a false pass nor a false fail. `--write-key` leaves unknown checks out, for
  the person to key by hand. See [`slopdr scorecard`](commands.md#slopdr-scorecard).
- **New tools.** TypeScript: Oxlint as a linter (its configs, or `oxlint` in a package script,
  with `ignorePatterns` read), and `vue-tsc`, `ngc`, and `svelte-check` as runs of the type
  checker in CI. Python: `ty` as a type checker (`[tool.ty]` or `ty.toml`). Generic: clippy and
  `cargo check` for Rust (a Rust type check is always strict), checkstyle through Maven or
  Gradle, and lintr (a `.lintr` anywhere in the component). See
  [the tools each stack reads](audit-checks.md#tools-each-stack-reads).
- **Task runners followed to package scripts.** `nx affected -t`, `nx run-many -t`,
  `nx run <project>:<target>`, `turbo run`, `turbo <tasks>`, and `npm-run-all`, `run-s`, `run-p`
  credit the tools the scripts of those names run in the component's packages. A target that is
  no `package.json` script makes the check unknown.
- **`pre-commit/action`** counts as `pre-commit run` with its `extra_args`, else
  `--all-files`, and **pre-commit.ci** (a top-level `ci:` section in the root
  `.pre-commit-config.yaml`) as a pull request workflow that runs every hook.
- **Drafting for monorepos**, for repos with no config yet: workspace members (pnpm, npm and
  yarn, uv, cargo, Nx `project.json`) are drafted one component each; packages with their own
  linter or type checker config are never merged with siblings; a package that mixes Rust and
  Python is two components (`<name>` and `<name>-python`). See
  [how the config is drafted](audit-checks.md#how-the-config-is-drafted).

### Changed

- **Jobs with a job-level `if:` count.** A tool run only in such a job passes, with the detail
  ending `(in a conditional job)`; the warning about conditional jobs stays. A job whose `if:` is
  `false`, or names only an event other than push or pull request, still does not count. This
  also applies to `review.tier_in_ci` and to test runners for `l3.verify_in_ci`.
- **The headline and Next steps use only confident failures.** With no failures left but some
  unknowns, the headline says `Next steps: none found; <n> checks listed under Could not tell.`
  A Next steps line for a layer an unknown also holds says the level stays until those are
  settled.
- **Drafting skips test and example folders.** A build file in a test folder (`tests/`,
  `spec/`, ...) is never a component root; example, demo, and sample apps (at the repository
  root, or holding a build file) go into `exclude`. More than eight sibling packages of one
  stack under one folder are one component over it; past 25 components, members and configured
  packages fold too, with one `<package>/**` glob each. `.vue` and `.svelte` files stay in their
  TypeScript package, a folder of only symlinks is no component, and fewer than five scattered
  `.sh` files are not a shell component. In the study the largest drafts went from 190, 77, and
  51 components to 10, 4, and 12.
- **Scripts and hooks are scoped.** A TypeScript package script credits only the components its
  tool's path arguments reach, read from the script's own package folder. A Python pre-commit
  hook credits only when it names the configured tool and its `files:` and `exclude:` let it
  reach the component's files.
- **mypy overrides.** An override that wins for some of a component's files and sets
  `strict = false`, `disallow_untyped_defs = false`, `disallow_incomplete_defs = false`,
  `check_untyped_defs = false`, or `ignore_errors = true` turns `l2.typechecker_strict` off, and
  the detail names the override. Module patterns follow mypy's docs: `pkg.sub` is only that
  module, and an inner `*` matches zero or more names.
- `tsc -b` and `--build` take project paths like `-p`, so building one project is no longer
  credited to every component.
- The audit skill explains `## Could not tell` and how to settle each line, says conditional jobs
  count, and describes the new drafting rules in its review step.
- Each workflow is parsed once per audit instead of once per component.

### Fixed

- **Linters run through pre-commit under today's hook ids were not credited.** `ruff-check`,
  `ruff-format`, and `mirrors-mypy` hooks did not match, because the hyphen was read as part of
  the tool's name.
- **Two drafted components could share a name** after the `-<stack>` suffix; they are now named
  after their path (`client/js/**` gives `client-js`).
- **A hand-written component over several configured packages failed** its linter and type
  checker checks, since config is read only at or above a component's root. It is now unknown,
  with the folders named.

### Upgrade notes

- **Re-vendoring is optional.** `check.py`, `verify.py`, `tier.py`, the normalizers, and the
  workflow templates did not change; `slopdr vendor` only updates `.slop-dr/bin/VERSION`.
- **Results can change without any change to the repo.** Conditional jobs now count, so checks
  that failed because a tool ran only in an `if:` job may pass, marked `(in a conditional
  job)`; checks behind a task runner may move from `fail` to `unknown`; and a mypy override that
  relaxes strict now fails `l2.typechecker_strict`. Re-run the audit and commit
  `.slop-dr/levels.json` when it changes.
- **Drafting changed for new adopters only.** An existing `.slop-dr/config.json` is never
  redrafted.
- **Answer keys** written by `slopdr scorecard --write-key` no longer include unknown checks;
  existing keys still load.

## 0.10.0

The first two minutes: what a stranger needs to try Slop Doctor and adopt it with little
friction.
`check.py`, `verify.py`, `tier.py`, and both workflow templates changed: re-run `slopdr vendor`
in target repos, and migrate the workflows once (see Upgrade notes).

### Added

- **`slopdr audit --dry-run`.** Drafts the config in memory when there is none, audits, and
  prints the report; it writes nothing, not even `.slop-dr/`. The audit skill offers it first
  on a repo with no config, and reviews the drafted config after the first report instead of
  before it. See [`slopdr audit --dry-run`](commands.md#slopdr-audit---dry-run).
- **A short headline** at the top of `audit.md`: the components (`name (stack, kind)`, marked
  `[drafted, not yet reviewed]` until the config is reviewed), `Next steps:` with the first three
  top gaps, each saying what is wrong in this repo and, when there is one, the command that fixes
  it (`(fix: /slop-dr:encode)`), and in a dry run `Adopting writes:` with the files a normal audit
  would write. At most about 15 lines under 120 characters. See
  [the headline](commands.md#the-headline). Each component in `audit.json` now carries its
  `kind`.
- **`exclude`**, a top-level list of path globs kept out of scope. The audit, the ratchet
  (`check`, `baseline`, `tighten`, and the suppression scan), `slopdr prove plan`,
  `slopdr garden`, and vendor's drafted installs skip matching files; `prove plan` still lists
  Slop Doctor's own files under `.slop-dr/` and `.claude/skills/verify-*`. See
  [configuration](configuration.md#top-level-keys).
- **Config drafting from code roots.** A component per directory with its own build file
  (`pyproject.toml`, `setup.py`, `setup.cfg`, `requirements.txt`, `tsconfig.json`,
  `package.json`, `Cargo.toml`, `go.mod`, `pom.xml`, `build.gradle`, `*.csproj`); roots of one
  language that hold all the code under their parent become one component; a `root` component
  for the rest, never a catch-all `**` beside other components. Test fixtures, vendored,
  generated, and docs code are never drafted from, and those holding code go into `exclude`.
  On this repo the drafted config needs no edits; on six trial copies of three private repos,
  each reviewed by hand, it needs 3 to 6 edits each, down from 4 to 7, most of them domain splits inside one package. See
  [how the config is drafted](audit-checks.md#how-the-config-is-drafted).
- **`slopdr remove [--yes]`.** Lists `.slop-dr/`, the two workflows, and each component's
  `.claude/skills/verify-<name>/`; deletes them with `--yes`. It never edits the pull request
  template and names the section to delete by hand.
- **Stamped workflows that upgrade.** Both vendored workflows start with
  `# slop-dr: managed <hash>` and have a block between `# slop-dr: your steps (kept on upgrade)`
  and `# slop-dr: end of your steps`. `slopdr vendor` rewrites a workflow that still matches its
  stamp from the current template, keeping that block, the push branch, the runner, and the
  action versions; a version bump on a `uses:` line is not an edit. An edited workflow is left
  alone with a note. See [upgrading the workflows](commands.md#upgrading-the-workflows).
- **Drafted install steps.** A new `slop-dr.yml` gets its "your steps" block filled from the
  repo's `uv.lock`, `poetry.lock`, `pyproject.toml` with a `dev` extra, `requirements*.txt`,
  and npm, pnpm, or yarn lockfiles, plus `pip install <tool>` for a Ruff, mypy, or pyright check
  nothing else installs. Each line ends `# slop-dr: drafted, check it`. See
  [drafted install steps](commands.md#drafted-install-steps).
- **The CLI without Claude Code.** `pyproject.toml` makes the repo an installable package with a
  `slopdr` console script and the adapters and templates bundled, so
  `uvx --from git+https://github.com/reabdi/slop-dr slopdr audit --dry-run` works once the
  repository is public.
- **A clear message on old Python.** `bin/slopdr`, `check.py`, `verify.py`, and `tier.py` print
  `Slop Doctor needs Python 3.11 or newer (found 3.x)` and exit 2 on a Python before 3.11,
  instead of a traceback.
- **CI on macOS and Windows** (Python 3.11), beside Linux on 3.11 to 3.14. The CLI works
  natively on Windows; the ratchet and the verifier run a repo's commands through a shell, so
  there they need Git Bash or WSL.
- **Encode offers a first correction.** With no correction in mind, `/slop-dr:encode` runs
  garden and harvest and offers at most three candidates, ranked by how checkable they are.
- **Plugin evals** in `evals/`: three `claude plugin eval` cases for the newcomer path (dry run,
  first audit, first encode) on an invented fixture repo. Validated for format, not yet run.
  See [CONTRIBUTING](../CONTRIBUTING.md#changes-to-skills-and-scaffolds).
- **`launchTimeoutMs`** in a UI component's `control.config.json` (default 30000): how long
  `launch` waits for Chromium to answer and connect. See
  [`control.config.json`](configuration.md#controlconfigjson).
- **A release checklist** in [CONTRIBUTING](../CONTRIBUTING.md#releasing), with
  `claude plugin tag` for `slop-dr--v<version>` tags and a GitHub Release per version.

### Changed

- **Tier blockers name what triggered them**: `would be 0: no (sensitive component (api,
  billing), two-person path (migrations/0042_users.sql))`, at most three names, then
  `and <k> more`. `no fresh proven trailer` is unchanged. See
  [`tier.py`](commands.md#tierpy).
- **Verified commits counts proven evidence only.** The metric reads `Verified commits (last
  N): k of n carry proven evidence for their own tree (m stamped)`, and `verified_commits` in
  `audit.json` gains `proven`. A trailer for another result no longer counts.
- **The ratchet reports `exclude widened: <globs>`** as a
  [guardrail change](commands.md#guardrail-changes) when a change adds globs to `exclude`.
- `slopdr vendor` writes and lists only the files whose content changed, and prints the
  branch-and-runner note only when it creates `slop-dr.yml`. The templates use
  `actions/checkout@v7` and `actions/setup-python@v7`; a new workflow takes the versions of
  `actions/checkout`, `actions/setup-python`, and `actions/setup-node` that the repo's other
  workflows use most.
- Garden's instruction-file candidates skip headings, fenced code blocks, and `REVIEW.md`
  bullets encode wrote from a ledger entry.
- Stack detection: the repository root no longer swallows a nested Python or TypeScript root;
  `requirements.txt` marks a Python root anywhere; `package.json` marks a TypeScript root; the
  generic stack detects `Cargo.toml`, `go.mod`, `pom.xml`, `build.gradle(.kts)`, and `*.csproj`.
- The prove skill puts the trailer on the pull request's head commit, after everything else is
  committed and `slopdr prove status` prints `fresh`.
- Plurals in garden and prove output (`1 commit`, `1 changed file`, `1 malformed map`,
  `1/1 structural case passed`).
- The README is rewritten for a first-time reader: a 30-second dry run, a real report, what it
  changes in a repo, and a trust section.

### Fixed

- **A `#` comment line inside a map's `paths:` or `unreachable:` list ended the list**, so every
  glob after it was dropped while the map still read as well formed. Comment lines are now
  skipped.
- **tsc reached through nested npm scripts was not credited.** A package script now counts when
  it runs the tool or runs (`npm run x`, `pnpm x`, `yarn x`, `bun run x`, `npm test`,
  `npm start`) a script that does, up to five deep.
- **Prove listed non-source files as unmapped**, such as `package.json` and lockfiles, which
  made a result `not proven`. Only files the component's stack reads as source count, as in the
  audit's map coverage.
- **The UI driver's launch gave up after 10 seconds** while Chromium was still starting on a
  slow machine, and blamed a missing browser when the real cause was the agent's sandbox. It
  waits `launchTimeoutMs` (30 seconds by default), and the message names the sandbox first,
  then the timeout, then `npx playwright install chromium`.
- **A new workflow ignored the repo's action versions**, using the template's even when every
  other workflow pinned older ones.

### Upgrade notes

- **Re-vendor.** Run `slopdr vendor --repo .` in each target repo and commit `.slop-dr/bin/`.
- **Migrate the workflows once.** Workflows vendored before 0.10.0 have no stamp, so vendor
  reports them as edited outside their "your steps" block and never upgrades them. Keep a copy
  of any steps you added, delete `.github/workflows/slop-dr.yml` and
  `.github/workflows/slop-dr-tier.yml`, run `slopdr vendor --repo .` again, and move your steps
  into the new "your steps" block. The ratchet reports the rewrite as `GUARDRAIL CHANGED workflow
  changed`, as expected. See [upgrading](getting-started.md#upgrading).
- **`exclude` is opt-in for existing configs.** Only a newly drafted config gets one. Widening
  it later is reported as a guardrail change, so a reviewer sees it.
- **The 0.9.2 changes stay**: map coverage per source file, and the rules for `proven`.
- **UI driver.** A `control.mjs` copied before 0.10.0 keeps the 10-second launch wait. To get
  `launchTimeoutMs` and the sandbox message, copy `adapters/components/ui/templates/control.mjs`
  from the plugin over `.claude/skills/verify-<component>/control.mjs`.
- Tier blocker texts and the Verified commits line changed; update anything that matches them.

## 0.9.2

Fixes for what round 3 found: three fresh agents adopting Slop Doctor on three private
repositories, 205 hand-checked checks. `check.py` and `tier.py` changed: re-run `slopdr vendor`
in target repos, and update the ratchet step by hand (see Upgrade notes).

### Fixed

- **A change could switch off a custom checker.** `check.py check --base-ref` compared only
  `.slop-dr/bin/`, so an edit to a checker script under `.slop-dr/checkers/` or an ast-grep rule
  under `.slop-dr/rules/` went unreported. It now prints `GUARDRAIL CHANGED rule file changed:
  <path>` or `rule file removed: <path>` for every file under those two folders, and for every
  file the base ref tracks that a `checks` entry's `command` in the base config names (looked
  up relative to the entry's `cwd`, then the repo root). Files are compared by content; added
  ones print nothing. See [guardrail changes](commands.md#guardrail-changes).
- **The vendored ratchet step restores the base's checkers and rules.** Before running the
  base copy of `check.py`, it checks out `.slop-dr/checkers` and `.slop-dr/rules` from the base
  ref when the base has them, so the base's rules judge the change; files the change adds there
  stay. See [the CI workflow](commands.md#the-ci-workflow).
- **`l3.maps_cover_paths` passed with most files unmapped.** An area (the first folder level)
  counted as covered when one of its files matched a map. Coverage is now per source file:
  every source file of the component, apart from `verify.coverage_exclude`, must match a
  well-formed map's `paths`. The detail is `<m> of <n> source files are matched by a map; not
  matched: <up to five files>` (and `and <k> more`), or `every source file of the component is
  matched by a map (<m> of <n>)`.
- **`proven` without the component's own tests.** A `ui` or `agent-pipeline` component whose
  `verify` step was skipped (no `commands.verify`) caps the result at `partly proven`, with
  `<component>: no commands.verify registered, so its tests did not run`, when another of its
  deterministic steps passed (an agent pipeline's replay); a component where no deterministic
  step passed is `not proven`. See [the result](verification.md#the-result).
- **`prove` ignored `verify.coverage_exclude`.** A changed file it matches is no longer counted
  as unmapped, as in the audit.
- **Components with no verification adapter blocked `proven`.** A changed `api`, `cli`,
  `data-model`, `library`, `native-app`, or `unclassified` component is listed under `### Not
  verifiable here` (name and kind) and leaves the result alone; a change touching only such
  components gives `nothing to verify`. The reasons name the components: `readiness not checked
  for <names>`, `deterministic verification not run for <names>`.
- **Stale evidence files were accepted.** `prove summary` treats an `exercised.json` or
  `answers.json` older than `plan.json` as absent and says `Ignored <file>: written before the
  current plan.`
- **`l3.ap_models_pinned`** passed for any name without `latest`. A name now counts as pinned
  only with a date stamp (`2024-06-01`, or a `20240601` that parses as a date) or a version after
  `@` or `:` (`name@2`, `name:2024-06`); this is a name heuristic, and the fail detail names up
  to five `models with no date or snapshot version`. `settings.models: []` gives not applicable
  (`the index declares no model calls`) instead of a fail.
- **`l3.ap_cases_versioned`** passed for a pack with no version whose cases all said
  `unversioned`. It now fails when the pack version is empty or `unversioned`, or when a
  structural case's `pack_version` is `unversioned`, and the detail says which.
- **`l2.typechecker_configured`** credited mypy for a component whose modules are all under an
  override with `ignore_errors = true` (`[[tool.mypy.overrides]]` in `pyproject.toml`,
  `[mypy-<pattern>]` in `mypy.ini` or `setup.cfg`). The rule counts over the component's `.py`
  files that mypy's stated scope reaches; when all of them are covered, the check fails with
  `mypy is configured in <file>, but ignore_errors = true covers this component's modules`.
  Partly covered components are unchanged.
- **The PR template `slopdr vendor --pr-template` writes failed `review.pr_template`.** With no
  template in the repo, it now writes `## What changed`, `## How it was tested`, `## Risk`, and
  `## How to revert`, each with a one-line prompt, then the verification evidence section. An
  existing template still gets only the evidence section; a blank one is treated as missing.
- **Squash-merged pull requests counted as reverts.** A `This reverts commit <sha>` line now
  counts only when `<sha>` is an ancestor of the reverting commit, so a revert of a commit
  squashed away, or of one on a side branch, is ignored. This applies to the revert rate,
  reverts answered, `slopdr harvest`, and the tier's circuit breaker. A `Revert "..."` subject
  with no `This reverts commit` line still counts toward the revert rate only.

### Changed

- The agent-pipeline scaffold tells the agent to register the pipeline's existing unit tests,
  without live model calls, as `commands.verify`; the ui scaffold describes per-file map
  coverage.

Scorecard on the round-3 answer keys: 205 checks, 0 false passes and 2 false fails (was 5 and
2). The two left are listed in the [roadmap](roadmap.md#what-is-next). The round-2 keys
(170 checks) still score 0 and 0, after one key entry that round 3 showed was wrong was
corrected.

### Upgrade notes

- Re-run `slopdr vendor` in target repos: `check.py` gained the rule-file comparison and
  `tier.py` the revert rule. The ratchet reports it as `GUARDRAIL CHANGED bin file changed:`
  lines for `check.py`, `tier.py`, and `VERSION`.
- `slopdr vendor` never rewrites an existing workflow, so copy the new ratchet step from
  `templates/slop-dr.yml` into `.github/workflows/slop-dr.yml` by hand. The step becomes:

  ```yaml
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
  ```

  Keep its `env:`. The ratchet reports the edit as `GUARDRAIL CHANGED workflow changed:
  .github/workflows/slop-dr.yml`.
- Map coverage is now per file, so a component that passed `l3.maps_cover_paths` with partly
  mapped folders fails until the unmatched files are mapped or listed in
  `verify.coverage_exclude`. Re-run the audit and commit `.slop-dr/levels.json` if it changes.
- `proven` now needs `commands.verify` to have run for every changed `ui` and `agent-pipeline`
  component. Register the component's tests as `commands.verify` (an agent pipeline's unit
  tests, with no live model calls). Without it the result is at best `partly proven`, and `not
  proven` when no other deterministic step passed, as for a `ui` component.

## 0.9.1

Fixes for the two errors the first scorecard run found. No vendored script changed; target repos
need not re-vendor. Re-run the audit and commit `.slop-dr/levels.json` if it changes.

### Fixed

- `l2.typechecker_strict` no longer passes when CI runs the type checker but that run does not
  reach the component: a strict config CI never applies to the component guards nothing. The
  fail detail says so, and the remedy points to `l2.typechecker_in_ci`.
- `l3.verify_in_ci` credits a test suite CI already runs, for a component whose kind has no
  verification adapter (`unclassified`): the runner (`cargo test`, `go test`, `pytest`,
  `python -m unittest`, `npm test`, `yarn test`, `pnpm test`, `vitest`, `jest`, `mvn test`,
  `gradle test`, and their variants) must match the component's language, run in a counted job,
  and reach the component's files. `ui` and `agent-pipeline` components still need their
  adapter's verification or a registered `commands.verify`.

Scorecard on the three trial answer keys: 170 checks, 0 false passes, 0 false fails (was 1 and
1).

## 0.9.0

Milestone 4 of phase 3:
grading Slop Doctor itself. This completes the design's four milestones. `tier.py` changed:
re-run `slopdr vendor` in target repos (see Upgrade notes).

### Added

- **`.slop-dr/levels.json`**, written by every audit and committed: `{"version": 1,
  "components": {"<name>": {"levels": {"1": <int|null>, "2": ..., "3": ...}, "progress": {"1":
  [<passing>, <applicable>], ...}}}}`, the same numbers as `audit.json`, with sorted keys and no
  timestamps. It is rewritten only when its content changes, and the audit never adds it to
  `.slop-dr/.gitignore`. See [configuration](configuration.md#other-files-in-slop-dr).
- **Levels in the tier.** For each touched component, `tier.py` reads the **base ref's**
  `levels.json`: a layer whose level is below `tier.min_level` adds the blocker `component below
  level <n>`; a base with no file, or a component missing from it, adds `levels unknown`. A
  `null` level is ignored. Levels never change the tier number. See
  [`tier.py`](commands.md#tierpy).
- **`tier.min_level`**, an integer 0 to 3, default 2. `slopdr` commands reject any other value,
  and `tier.py` exits 2 on one.
- **`slopdr garden [--repo <dir>] [--json]`.** Runs the audit, then reports in seven sections
  (`## Levels`, `## Baselines`, `## Maps`, `## Ledger`, `## Instruction files`, `## Vendored
  scripts`, `## Observed`, each `nothing to report` when empty): levels and counts that moved
  since the `levels.json` committed at `HEAD`; each baseline's total and top three files; map
  globs that match no file and maps whose files had commits since the map's last commit; ledger
  entries whose tool has no check entry, whose ast-grep rule is gone, or whose trigger matches
  no file; instruction-file lines against a budget, and lines that read as rules (cut to 120
  characters); a stale or missing `.slop-dr/bin/VERSION`; observed checks and observed
  suppression pattern counts. It exits 0 whatever it finds, and 2 for a usage error or a missing
  or invalid config, which it never drafts. See [commands](commands.md#slopdr-garden).
- **`/slop-dr:garden`**, the skill: runs garden, explains each section, proposes at most three
  actions ranked by value, and makes the agreed ones through the existing skills, in a pull
  request.
- **`garden.instruction_line_budget`**, a top-level `garden` block with one key, an integer of at
  least 1, default 200. An unknown key in `garden` is an error naming it.
- **`slopdr scorecard`**, for maintainers: `--key <file>` (repeatable) audits each answer key's
  repository and prints, per repository and in total, `keyed`, `false passes`, `false fails`,
  `missing`, and `unkeyed`, with each false pass, false fail, and missing check named;
  `--list-unkeyed` names the unkeyed ones too; `--json`. It exits 1 on any false pass. A relative
  `repo` in a key is read from the key file's directory. `--write-key <file> --repo <dir>`
  drafts a key from the current audit, to be corrected by hand, and never overwrites a file. Bad
  keys exit 2 with `slopdr scorecard: <file>: <reason>`. See
  [commands](commands.md#slopdr-scorecard) and
  [CONTRIBUTING](../CONTRIBUTING.md#before-a-release).

### Changed

- `/slop-dr:audit` says to commit `.slop-dr/levels.json`, and offers `/slop-dr:garden` for
  periodic upkeep.
- The skill tests now require every `/slop-dr:<name>` a skill mentions to be an existing skill.
- This repo commits its own `.slop-dr/levels.json`.

### Upgrade notes

- Re-run `slopdr vendor` in target repos: `tier.py` gained the level blockers and
  `tier.min_level`. The ratchet reports the change as `GUARDRAIL CHANGED bin file changed:`
  lines for `tier.py` and `VERSION`.
- Commit `.slop-dr/levels.json` after the next audit. Until the base branch has one, every
  pull request that touches a component shows `levels unknown` on its `would be 0` line.
- With the default `tier.min_level` of 2, a component with any layer at level 0 or 1 now blocks
  `would be 0` too. The tier itself does not change.

## 0.8.0

Milestone 3 of phase 3:
more ways for a miss to become a check. The vendored scripts did not change; re-vendoring is
optional (see Upgrade notes).

### Added

- **Triggered questions.** A rung 5 ledger entry may carry `trigger` (`{"paths": [<globs>],
  "added": <regex>}`, `added` optional) and `question`. `slopdr ledger add` takes
  `--trigger-path` (repeatable), `--trigger-added`, and `--question`: only with `--rung 5`,
  `--trigger-path` and `--question` together, the regex must compile, and the question must not
  be empty; otherwise exit 2. Entries get `trigger` and `question` keys, `null` when absent. See
  [commands](commands.md#triggered-questions).
- **`prove plan` lists the questions** a change raises in `plan.json` under `questions`: one per
  entry whose globs match a changed file and, with `added`, whose regex matches a line the change
  adds (`git diff -U0` from the merge base, or every line of an untracked file), with `id`,
  `question`, at most 10 `files`, and `files_total`, sorted by id. Ledger files that cannot be
  read or have a malformed trigger are named in `ledger_errors`.
- **`answers.json`** in the evidence folder: `[{"id", "status": "answered" | "not_applicable",
  "answer"}]`, optional; any other shape exits 2 with `answers.json: wrong shape`.
- **`### Triggered questions`** in `summary.md`: each question with its status (`unanswered`
  when it has no answer), the question, and the answer, which is withheld unless every matched
  file is listed and owned by a `"sensitive": false` component. An unanswered question makes the
  result `not proven`, with `<k> triggered question(s) unanswered`, and the trailer
  `not-proven`.
- **`slopdr harvest [--repo <dir>] [--github] [--prs <n>] [--json]`.** Lists the reverts in the
  audit's window (`revert <sha> reverts <sha>: <k> files, answered: yes|no`) and the directories
  two or more reverted commits touched; with `--github`, through `gh`, the resolved review
  threads of the `--prs` (1 to 100, default 50) most recently updated merged pull requests, first
  100 threads each, with each thread's first comment, and the directories with threads from two
  or more pull requests. Comment text is shown only for paths of `"sensitive": false`
  components. A `gh` failure prints `review threads: not read (<reason>)` and still exits 0. It
  never writes anything. See [commands](commands.md#slopdr-harvest).
- **Reverts answered**, an audit metric: `Reverts answered by a ledger entry (last N): m of n`
  in `audit.md`, `metrics.reverts_answered` (`reverts`, `answered`) in `audit.json`. A ledger
  entry answers a revert when its `source_ref` holds a 7 to 40 hex prefix of the revert or the
  reverted commit. It changes no level. See [audit checks](audit-checks.md#metrics).

### Changed

- `/slop-dr:encode` records a rung 5 correction that can be tied to paths as a triggered
  question, finds candidates with `slopdr harvest`, and records a revert's reverted commit in
  `--source-ref` so the revert counts as answered.
- `/slop-dr:prove` reads the plan's `questions`, answers them in `answers.json`, and treats an
  unanswered question as `not proven`.
- `/slop-dr:audit` explains the reverts-answered line.

### Upgrade notes

- `check.py`, `verify.py`, and `tier.py` are unchanged since 0.7.0, and so are the normalizers
  and suppression patterns. Re-running `slopdr vendor` only rewrites `.slop-dr/bin/VERSION`, which
  the ratchet reports as `GUARDRAIL CHANGED bin file changed: .slop-dr/bin/VERSION`.
- Ledger entries written before 0.8.0 have no `trigger` key; they raise no questions and need
  no change. A plan written before 0.8.0 has no `questions`, and its summary has none.
- The revert rate also counts `Revert "..."` subjects without a sha, while reverts answered
  (and harvest) need a `This reverts commit <sha>` line, so the two counts can differ.

## 0.7.0

Milestone 2 of phase 3:
a risk tier per change. Re-run `slopdr vendor` in target repos (see Upgrade notes).

### Added

- **`tier.py`**, a third standalone script, vendored as `.slop-dr/bin/tier.py`: `tier.py
  --base-ref <ref> [--repo <dir>] [--head-ref <ref>] [--reviews-file <file> | --github]`. It
  prints `slop-dr tier: <n> (<mode>)`, one `reason:` line per reason, `would be 0: yes` or
  `would be 0: no (<blockers>)`, and `approvals: <k> of <n> on <head>` or `approvals: not
  counted (...)`, and appends the same lines to `GITHUB_STEP_SUMMARY` when it is set. The tier
  is 1, or 2 for a path in `tier.two_person`, plus one (at most 2) for a touched component whose
  revert rate on the base ref is above `tier.revert_threshold`. There is no tier 0:
  `would be 0` is blocked by workflow or `.slop-dr/` paths, `tier.always_person` paths,
  sensitive components, the two rules above, and a head commit without a fresh `proven`
  `Slop-Dr-Verified` trailer. The settings, `revert_window`, and the components are read from
  the base ref's config, or the head's on first adoption. Approvals are counted from GitHub's
  pull request reviews: each reviewer's latest approved, changes-requested, or dismissed review,
  counted when it is approved, on the head commit, by a `User` account. The token goes only to
  the API URL; redirects are not followed. Exit 0 in `off` and `observe`, 1 in `enforce` with
  too few approvals or none counted, 2 on an error. See
  [commands](commands.md#tierpy).
- **`tier` config block**: `mode` (`off`, `observe` (default), `enforce`), `always_person`,
  `two_person`, `revert_threshold` (default `0.1`). `slopdr` rejects unknown keys and bad
  values in it. Drafted configs have no `tier` block. See
  [configuration](configuration.md#tier).
- **Tier workflow**, `.github/workflows/slop-dr-tier.yml`, created by `slopdr vendor` when
  missing: runs on `pull_request` and on `pull_request_review` (submitted, dismissed), with
  `contents: read` and `pull-requests: read`, and runs the base branch's copy of `tier.py` with
  `--github` against the pull request's head commit. See
  [the tier workflow](commands.md#the-tier-workflow).
- **`review.tier_in_ci`**, an observed review-process check: passes when a workflow that runs on
  `pull_request` runs `.slop-dr/bin/tier.py`.
- This repo runs the tier workflow.

### Changed

- `slopdr vendor` also writes `.slop-dr/bin/tier.py`, includes it in the `VERSION` hash, and
  creates the tier workflow when it does not exist. Both workflows get the same runner, and the
  workflow facts it reads from other workflows leave out both of its own.
- The ratchet's guardrail comparison covers `.github/workflows/slop-dr-tier.yml` as well as
  `.github/workflows/slop-dr.yml`: changed or removed prints `GUARDRAIL CHANGED workflow ...`.
- The prove skill says that the trailer is what lets the CI tier see the evidence.
- The roadmap's per-component trust levels are replaced by the tier per change.

### Upgrade notes

- Re-run `slopdr vendor` in each target repo. It writes `.slop-dr/bin/tier.py` and a new
  `VERSION`, and creates `.github/workflows/slop-dr-tier.yml` only when that file is missing.
  The ratchet reports the new bin file as `GUARDRAIL CHANGED bin file added:
  .slop-dr/bin/tier.py`; under `"guardrail_changes": "enforce"` that fails the re-vendoring pull
  request, as any change to `.slop-dr/bin/` does.
- The tier starts in observe mode: with no `tier` block it prints and exits 0. Read its lines in
  the job log or the job summary before turning on enforce.
- `"tier": {"mode": "enforce"}` needs the workflow's token to have `pull-requests: read` (the
  vendored workflow sets it; add it if you run `tier.py` from your own workflow). Without branch
  protection or a ruleset that requires the `slop-dr-tier` check, a failing check is advisory.
  Like every tier setting, it takes effect from the change after the one that sets it.
- The tier workflow judges with the base branch's copy of `tier.py`. On a repo that already uses
  Slop Doctor, the base has no `tier.py` until the re-vendoring change lands, so that first pull
  request runs the change's own copy (first adoption); the settings still come from the base's
  config.

## 0.6.0

Milestone 1 of phase 3:
guardrails that a change cannot weaken quietly, evidence tied to the code it exercised, and
observed checks. Re-run `slopdr vendor` in target repos, and update the workflow's ratchet step
by hand (see Upgrade notes).

### Added

- **Guardrail changes.** With `--base-ref`, `check.py check` prints `GUARDRAIL CHANGED <what>`
  when, since that ref, a `checks` entry was removed or its `command`, `format`, or `paths`
  changed; a suppression pattern was removed, its `regex` or `globs` changed, or it became
  observed; a file under `.slop-dr/bin/` was added, removed, or changed; the vendored workflow
  was changed or removed; or a component stopped being sensitive. Adding things prints nothing.
  See [commands](commands.md#guardrail-changes).
- **`guardrail_changes`** config key: `"observe"` (default) prints the lines and a note and
  keeps the exit code; `"enforce"` exits 1. It is read from the base ref's config, so a change
  cannot switch it off for itself.
- **Observed suppression patterns.** A pattern with `"observed": true` is scanned and printed
  as `OBSERVED <tool> <rule>: <n> now, baseline <m>`, without messages, and never fails the
  check. New observed patterns for test skips, expected failures, focused tests, and retries:
  `test-skip-py`, `test-xfail-py`, `test-retry-py`, `test-retry-py-config`, `test-skip-js`,
  `test-only-js`, `test-retry-js`, `test-retry-js-config`, `test-skip-rs`, `test-skip-go`. The
  audit leaves them out of the suppression-comments metric and `l1.suppressions_ratcheted`.
- **Evidence tied to a tree.** `prove plan` records `tree` in `plan.json`: the git tree of the
  working tree, uncommitted and untracked-not-ignored files included, the evidence folder left
  out. `summary.md` shows `Exercised tree: <12 hex>`, and a stale warning when the code changed
  after the plan.
- **`slopdr prove status`**: `fresh <tree>` (exit 0), `stale <plan tree> -> <current tree>`
  (exit 1), or `none` (exit 1).
- **Commit trailer.** `prove summary` ends with `trailer: Slop-Dr-Verified: <result>
  tree=<tree>` (`proven`, `partly-proven`, `not-proven`, `nothing-to-verify`), or `trailer:
  none (...)` when the evidence is stale or the plan has no tree. The prove skill offers it and
  adds it only on a yes, and runs `prove status` before opening or posting to a pull request.
- **Observed audit checks.** A check can be observed: reported with its result, never counted
  in a level, the Guardrails cells, Top gaps, or Next steps. `audit.json` carries `observed` on
  every check, and "Since the last audit" lists observed result changes separately
  (`changes.observed`).
- **Review-process checks** (observed), in a new `## Review process (observed)` section and
  `audit.json` `review_process`: `review.pr_template` (testing, risk, and how-to-revert
  headings), `review.codeowners` (owners for workflows, `.slop-dr/config.json`, and every
  sensitive component's files, read with GitHub's CODEOWNERS rules), and `review.review_md`.
- **Verified-commits metric**: `Verified commits (last N): m of n carry evidence for their own
  tree`, and `metrics.verified_commits` in `audit.json`.
- `REVIEW.md` for this repo, `## Risk` and `## How to revert` sections in its pull request
  template, and this repo's own ratchet in CI (Ruff 0.17.5 with baselines), with a test that
  fails when `.slop-dr/bin/` is not re-vendored.

### Changed

- **The vendored workflow runs the base branch's ratchet.** The `check.py` step extracts the
  base ref's `.slop-dr/bin/` into `$RUNNER_TEMP` and runs it with `--repo
  "$GITHUB_WORKSPACE"`, so a change cannot loosen the check that judges it. When the base has
  no `.slop-dr/bin/check.py` (first adoption, or the all-zero SHA), the change's own copy runs.
  Run from outside the repo, `check.py` compares the repo's own `.slop-dr/bin/suppressions.json`
  for guardrail changes.
- Skills stop after three fix rounds that do not make a check or behaviour pass and hand the
  decision to the person (prove, encode, verify-init, and the verification skills the UI and
  agent-pipeline scaffolds generate). Prove, verify-init, and the generated skills never skip,
  sleep on, or retry a failing or flaky test to get a pass.
- `encode` puts a prose correction aimed at reviewers into `REVIEW.md` (created if missing),
  and one aimed at the agent into the instruction file as before.
- The audit skill explains the review-process section and observed checks.
- This repo's pull request template heading "How it was checked" is now "How it was checked
  and tested".
- Drafted configs include `"guardrail_changes": "observe"`.

### Upgrade notes

- Re-run `slopdr vendor` in each target repo to get the new `check.py`, `verify.py`, and
  suppression patterns.
- `vendor` does not rewrite an existing `.github/workflows/slop-dr.yml`. Replace its ratchet
  step's `run:` line by hand with this, keeping the step's `env:`:

  ```yaml
        # The base branch's copy of .slop-dr/bin/ judges the change, so a change cannot loosen its own judge.
        # On first adoption the base has no copy, and the change's own copy runs.
        - run: |
            if git cat-file -e "$BASE_REF:.slop-dr/bin/check.py" 2>/dev/null; then
              git archive "$BASE_REF" .slop-dr/bin | tar -x -C "$RUNNER_TEMP"
              cd "$RUNNER_TEMP"
            fi
            python3 .slop-dr/bin/check.py check --base-ref "$BASE_REF" --repo "$GITHUB_WORKSPACE"
  ```

  The pull request that makes these changes is judged by the base branch's 0.5.0 `check.py`,
  which does not report guardrail changes; the reports start with the next change.
- The new test skip and retry patterns are observed: existing skips print `OBSERVED` lines and
  do not fail CI. To silence the lines, record a baseline, for example `check.py baseline
  --tool suppressions --rule test-skip-py`; after that the baseline may not grow.
- `guardrail_changes` defaults to `observe`, so guardrail changes are printed, not blocked. Set
  `"guardrail_changes": "enforce"` to fail on them; it applies from the change after the one that
  sets it, because the base ref's value is used.
- Plans made before 0.6.0 have no tree: re-run `slopdr prove plan` to get a trailer and a
  `prove status` answer.

## 0.5.0

A second round of field trials on the same three repositories, with fresh agents, and the fixes
for what it found. Re-run `slopdr vendor` in target repos (the ratchet's output changed). Some
checks are stricter, so an audit may show fewer passes than under 0.4.0.

### Fixed

- **A root tool config was credited to every component under it.** A config found above a
  component now counts only when its stated scope reaches the component (mypy `files`,
  `packages`, `modules`; pyright `include`; import-linter root packages; tsconfig `include`
  and `files`), and a CI command counts only for components its path arguments reach
  (`mypy src`). This was a regression from 0.3.0's fix for config lookup.
- **"Runs in CI" counted jobs that never run.** Jobs with an `if:`, jobs and steps with
  `continue-on-error: true`, and workflows with only manual or scheduled triggers are not
  counted, and the audit warns about each. Reusable workflows called from a counted job are.
- **The ratchet hid each rule's fix from the agent that tripped it.** Under a new violation it
  now prints the rule's sentence from the ledger, for every component.
- **The ratchet's example line could be an old, baselined violation.** It now lists the line
  numbers of all the rule's violations in the file.
- **The vendored workflow took the current branch as the default branch.** The branch and the
  runner now come from `origin/HEAD` and the repo's existing workflows, and `vendor` prints
  what it chose.
- **Any ast-grep rule counted as a banned-API list.** Only rules marked `metadata:` /
  `slop-dr: banned-api` do.
- **A custom checker run from the repo root was credited to every component.** A check entry
  for a tool no stack adapter lists is credited only when it declares `paths`.
- **A git-ignored verification skill passed.** It now fails, with a warning.
- **"Since the last audit" showed a component split as regressions.** New and removed
  components are listed as such, and the section names the commit it compares with.
- **Evidence gathered before the doctor passed was listed as good.** The summary marks it.
- The first-run draft proposes a generic component for each other language it finds, and no
  longer lists the plugin's own driver as stray code.
- Statements about import-linter in the Python scaffold were checked against import-linter
  2.17 and corrected.

### Added

- A third `prove` result, `partly proven`: every planned behaviour that can be exercised was,
  and the rest are declared unreachable in their map with the same reason code.
- Reason code `native_only`, kinds `native-app` and `library`, check entry key `paths`,
  repeatable `ledger add --component`, and a `# shellcheck disable` suppression pattern.
- Passing "runs in CI" checks name the workflow and command; passing "configured" checks name
  the tool.
- `encode` guidance for structural rules (a committed checker script with the `generic`
  format), for import-linter baselines, and for writing the correction sentence that CI prints.
- `verify-init` stops when the skill folder is git-ignored and offers the `.gitignore` lines.

## 0.4.0

The open items from the field trials. The audit report's headings and cell format changed;
anything that reads `audit.md` by heading needs updating. Re-copy the UI driver
(`control.mjs`) into existing verification skills to get the freshness check.

### Changed

- **The audit report leads with check counts.** The `## Levels` section is now `## Guardrails`
  and each cell reads `4 of 5 (level 0)`. `## What blocks the next level` is now `## Next
  steps`. In the trials every level read 0 before and after real guardrails were added; the
  counts are what moved.
- The generated UI verification skill no longer has a free-text "What cannot be reached on
  this machine" section. That list now lives in each map file's frontmatter.

### Added

- `## Since the last audit` in the report, and `changes` in `audit.json`: the cells and checks
  that moved since the last audit that differed. An unchanged re-run keeps showing it.
- Map files can declare `unreachable:` entries with a reason code. The report's `## What can
  be exercised` section, and `reachable` per component in `audit.json`, give the share of
  mapped behaviours that can be exercised in the standard setup.
- The UI doctor checks freshness when `control.config.json` says how (`freshness` with mode
  `stamp` or `watch`), and exits 1 with `freshness: STALE` when source files changed after the
  build output or start stamp.

### Fixed

- Statements in the stack scaffolds and the encode skill about how linters and type checkers
  behave were checked by running the tools (Ruff 0.17, mypy 1.11 to 2.4, pyright 1.1.400 to
  1.1.414, ESLint 8 and 10, TypeScript 5 to 7, ast-grep 0.51), and six were wrong:
  - mypy and tsc already skip `.slop-dr`; the advice to add excludes is gone, and for tsc that
    advice broke the fixture proof.
  - pyright never analyzes a file under `.slop-dr`, so a pyright rule is proven with temporary
    files inside the source tree.
  - TypeScript 6 and later refuse a file name alongside a `tsconfig.json` instead of ignoring
    the config.
  - In ast-grep patterns only `$` followed by an upper-case letter or `_` is a variable; and a
    rule scoped only with `ignores:` does match fixtures.
- Each scaffold now states the tool versions it was checked against, and tests feed every
  normalizer real captured tool output.

## 0.3.0

Hardening from field trials on three more real repositories (a Python project with a long
`CLAUDE.md`; a Python and React Native project; a large Python, Kotlin, and Rust project). Re-run
`slopdr vendor` in target repos: the vendored ratchet changed, and suppression baselines for
generic-stack components need recording.

### Fixed

- **The ratchet printed source lines and tool output for sensitive components.** `check.py`
  now shows a tool's message only for a file owned by a component marked `"sensitive": false`,
  withholds tool error output unless every component is non-sensitive, and never carries a
  suppression comment's source line.
- **False fails after splitting a repo into components.** Tool configuration is now found in
  the component's root or any parent folder, as the tools themselves find it.
- **False passes from rules that cannot see a component.** An ast-grep rule credits a component
  only when the component owns files in the rule's language and `files:` scope, and a `checks`
  entry covers a component only when its tool can see it.
- **False passes from loose CI detection.** Only `run:` and `uses:` steps count, comments and
  install commands do not, and a workflow limited by `paths:` filters counts only for the
  components it runs for.
- **A suppressions baseline covered every kind of suppression.** Each kind found in a component
  now needs its own baseline.
- **Levels reached with no passing check.** A level now needs at least one applicable check.
- **Generic-stack components could never leave level 0.** Checks the generic stack cannot
  judge are not applicable unless the tool is declared in the new `tools` key.
- **Honest kinds were told to relabel.** For `api`, `cli`, and `data-model`, layer 3 is not
  scored; only `unclassified` fails `l3.kind_set`.
- **The vendored workflow ran only on pull requests.** It now also runs on pushes to the
  default branch, and passes the base ref through an environment variable.
- **Committed bad fixtures failed the repo's own linter.** `encode` now excludes `.slop-dr`
  from the repo's linter and type-checker config.
- **The UI doctor was described as checking freshness.** It checks reachability, and now says
  `freshness: not checked`.
- **The first browser launch against a slow dev server could hang the driver.** `launch` waits
  for the first build, and commands that cannot connect fail quickly and say what to do.
- The prose-instruction count no longer counts bold lines, flags, or fenced code, and includes
  nested `CLAUDE.md` and `AGENTS.md` files.
- Not-applicable checks no longer carry text that reads like a pass; failing checks say what
  was looked for.
- The suppression scan is much faster on large repos.

### Added

- `tools` per component: declare a linter, type checker, or boundary check the audit cannot
  detect, by its CI command.
- `verify.e2e` and the check `l3.ui_verify_e2e`: a UI reaches layer 3 level 3 only with a
  declared end-to-end suite.
- Audit report sections "Warnings", "What blocks the next level", and "Code outside its
  component's stack"; `warnings` and `unsupported` in `audit.json`.
- Suppression patterns for Kotlin, Java, Rust, Swift, and Go in the generic stack.
- `slopdr ledger add --source-ref`.
- `encode`: a proof procedure for path-scoped ast-grep rules, a completeness check against a
  plain text search, and guidance for violations that are correct code and for prose rules a
  check covers only in part.
- UI scaffold: Playwright and Chromium build matching, a note for React Native through Expo
  web, and a rule to ask before adding dependencies.
- The `prove` result line breaks unexercised entries down by reason code.
- Documentation under `docs/`, `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`, issue and
  pull request templates, and CI for the plugin itself.

## 0.2.0

Verification. Re-run `slopdr vendor` in target repos.

### Added

- `/slop-dr:verify-init`: sets up verification for one component.
- `/slop-dr:prove`: plans, gathers, and summarises evidence for a change. The summary opens
  with a computed result line and gives a reason code for anything not exercised.
- `verify.py`, the standalone verification runner, with `doctor`, `ci`, `live`, `measure`, and
  `record-sabotage`.
- Component adapters for `ui` (a browser driver over Playwright, feature maps) and
  `agent-pipeline` (index, run, and replay commands; invariants; stability, replay-agreement,
  and sabotage measurements).
- Layer 3 checks in the audit, including map coverage and `verify.coverage_exclude`.
- The `sensitive` flag now controls what evidence may leave the machine.
- `.slop-dr/judgement.md` for design findings, and the `reviewed` flag for drafted configs.
- `component` and `subject` fields on ledger entries.

### Changed

- The levels table shows passed and applicable check counts beside each level.
- Gaps of equal priority are ordered by prerequisite, then by component size.
- `l1.boundaries_declared` passes only for a real boundary tool. A banned-API entry no longer
  counts.
- `l2.ratchet_in_ci` and `l3.verify_in_ci` need evidence for the specific component, not just a
  workflow that runs the script.
- The ledger metric counts rungs 1 to 3 and is named `ledger_rung_1_3_share`.
- `slopdr vendor` writes the pull request template section only with `--pr-template`.
- The vendored `VERSION` includes a hash of the scripts.

## 0.1.0

The first version.

### Added

- `/slop-dr:audit`: a static audit with levels per component and layer, ranked gaps, and
  metrics.
- `/slop-dr:encode`: turns one correction into an enforced check, with a ledger entry.
- `check.py`, the standalone ratchet, with `check`, `baseline`, and `tighten`, including
  ratcheted suppression comments.
- Stack adapters for TypeScript (ESLint, tsc), Python (Ruff, mypy, pyright), and a generic
  adapter using ast-grep.
- A hook that suggests `/slop-dr:encode` after an instruction file is edited.
