# Audit checks

This is every check `/slop-dr:audit` runs. Each check belongs to a layer and a rung, and each
result is `pass`, `fail`, `unknown` (the audit [could not tell](#could-not-tell)), or `na` (not
applicable). A layer's level is the highest rung at which every applicable check at that rung
and below passes, so an `unknown` check holds the level as a `fail` does. See
[concepts](concepts.md#levels).

A check can be **observed**: it is reported with its result, but it never changes a level, is
not counted in the Guardrails cells, and never appears in Top gaps or Next steps. New checks
start observed, so a false result in the field costs nothing while it is found. Today the
observed checks are the four [review-process checks](#review-process-observed).

The audit is static. It decides each check from committed files: config files, CI workflow
files under `.github/workflows/`, baselines, the ledger, map files, and git history. It never
runs a tool. Files the config's [`exclude`](configuration.md#top-level-keys) matches are left
out of every check, of unowned files, of the suppression scan, and of map coverage.

"Runs in CI" means all of the following:

- A `run:` or `uses:` step runs the tool's command, in command position (see
  "Command position" below). Comments and install-only commands (`pip install ...`,
  `npm ci`) do not count. A `uses: pre-commit/action@...` step counts as `pre-commit run` with
  its `with: extra_args:`, or `pre-commit run --all-files` without them. `prek` is read as
  `pre-commit` wherever it is the command (`prek run`, `uvx prek`, `uv run prek`), with the
  same `.pre-commit-config.yaml`. A `uses: j178/prek-action@...` step reads like
  pre-commit's action, with its `extra-args`; with `install-only: true` it runs nothing.
  `prek.toml` is not read.
- The workflow runs on push or pull request, or is a reusable workflow called from a job of
  one that does (`uses: ./.github/workflows/<file>.yml`, or `$/.github/workflows/<file>.yml`).
  The called workflow runs with its caller's triggers. A workflow with only manual or scheduled
  triggers does not count, nor does one that runs only on other events (`issues`, `release`,
  and the like). A workflow whose only trigger is `workflow_call` is not "manual":
  it counts when a counted job calls it.
  [pre-commit.ci](https://pre-commit.ci) counts as a pull request workflow that runs
  `pre-commit run --all-files` when the root `.pre-commit-config.yaml` has a top-level `ci:`
  section: it runs as a GitHub App, so no workflow file shows it. Without a `ci:` section, a
  link or badge to `pre-commit.ci` or `results.pre-commit.ci` is the sign, when no counted
  workflow runs pre-commit itself. The audit looks in a README or CONTRIBUTING file at the
  root or in `.github/`, `docs/`, or `doc/`, and in any `.md`, `.rst`, or `.txt` file directly
  in those three folders. The workflow is then named `pre-commit.ci runs the hooks (badge in
  <file>)` in pass details. Without either, commits by `pre-commit-ci[bot]` among the last 200
  are the sign (the app commits its autofixes and hook updates).
- Neither the job nor the step is marked `continue-on-error: true`: a step that cannot fail
  the build is not a gate. One exception: a `continue-on-error: true` step with an `id:` is
  still a gate when a later step of the same job re-raises its failure. That later step's
  `if:` tests `steps.<id>.outcome == 'failure'` (or `!= 'success'`), or its `env:` hands
  `${{ steps.<id>.outcome }}` to a variable its script reads and the script names `failure`
  (a summary step); and its run exits non-zero (`exit 1`, or `false`).
- A command followed by `|| true` (or `|| :`, `|| echo ...`, `|| printf ...`, `|| exit 0`) in the same and-or list runs no check: that list exits 0 whatever it does (Infisical's `grep ... || true | cut ... > file`). Since 0.34 so do the commands of a line that ends in `; true` (or `; :`). A test command written that way gates nothing and is no test run for `l3.verify_in_ci`; a second batch that can fail still counts.
- A lint run that cannot fail is no gate either: `--exit-zero`, golangci-lint's `--issues-exit-code=0` (in a command or an action's `args:`), a script whose last command is `exit 0`, and ESLint with every rule at warn and no `--max-warnings` (as the stack reports it).
- A job with a job-level `if:` (an empty-matrix or label guard, say) counts, because it runs for
  some changes. A check that passes only through such jobs says so: its detail ends `(in a
  conditional job)`. A reusable workflow called only from conditional jobs is conditional too.
  A job whose condition is `false`, or `github.event_name == '<event>'` for an event other than
  `push`, `pull_request`, or `pull_request_target`, never runs on a change and does not count.
- When the workflow's triggers all carry `paths:` filters, one of them matches a file the
  component owns. When every push and pull request trigger has a `paths:` or `paths-ignore:`
  filter, a passing detail ends `(runs only when <globs> change)` or `(runs only when files
  outside <globs> change)`. It lists all the filter's globs. `paths-ignore:` is read only for
  this note. A workflow whose filters match none of the component's files backs nothing for it, nor
  does a reusable workflow only such a workflow calls; when that leaves an in-CI check failing and
  that workflow would run the tool (or the tests), the fail detail ends `; CI skips `<workflow>: <command>`
  when only this component's files change: its paths filter matches none of them` (0.36).
- The command reaches the component. Path arguments after the tool (`mypy src`, `ruff check
  api`, `ty check src`) are read, relative to the step's working directory; the command counts only for
  components that own a file at or under one of them. No path arguments, or `.`, means the
  working directory. `pytest` is read this way too: `pytest tests/unit` reaches only
  `tests/unit`, and a test id (`tests/a.py::test_x`) names its file. A command that is not a tool itself (a package script, a task runner, a
  script) reaches only the components with files under its working directory (the job's
  `working-directory` default, the step's, or a `cd`). Run at the repository root, it can reach
  any component. `pre-commit` and `prek` run from the git root, so they reach every component
  wherever they start.

A passing check names the workflow file and the command that matched. When several workflows
match, it names the one most likely to be the gate a change waits on, judged by these keys in
turn (a workflow run only on pushed tags is a release and gates nothing): it runs on pull requests; it has no publishing step
(`npm publish`, `twine upload`, `uv publish`, a PyPI publish or release action, and the like);
it has no path filter; it runs the most distinct commands. Names never count. The detail then
adds `; +<n> more` for the other workflows that match, as in `the linter runs in CI (ci.yml:
ruff; +1 more)`. The test gate and a tool CI runs with no config get the same suffix.

**Jobs that are no gate.** A job that commits what it changed (an `autofix-ci/action`,
`stefanzweifel/git-auto-commit-action`, `EndBug/add-and-commit`, `pre-commit-ci/lite-action`,
or `peter-evans/create-pull-request` step, or a `git commit` or `git push` run) counts for
nothing when one of its runs, followed into scripts and package scripts, rewrites files
(`--fix`, `--fix-only`, `--write`, `--apply`, `--apply-unsafe`). It still counts when it also
runs `git diff --exit-code` or `git diff --quiet`, which fails the job on any change. A job
with a `CodSpeedHQ/action` step counts for nothing. A test runner run with `--codspeed` or
`--benchmark-only` is a benchmark, not the test suite.

**Flow style.** A workflow's flow mappings and lists (`on: { push: { branches: [main] } }`, `with: { a: b }`, `env: { X: y }`, `matrix: { node: [20, 22] }`, a list over several lines) are read like the block form; block scalars (`run: |`) are kept as written. Since 0.36 a `run:` (or a pipeline `script:`/`command:`) is read whole whatever its scalar form: a plain or quoted value continued on the lines indented below it, and a folded (`>`, `>-`) block, are folded as YAML folds them (a line break between two lines is a space, an empty line ends a command); a literal block (`|`, any chomping or indentation indicator) keeps its lines.

The audit warns about
conditional jobs, `continue-on-error`, manual-only workflows, and workflows that run only on
other events, each with a count. A run is
still not proof that the job passes. Task runners the audit reads (below) are followed to the
commands they run, each in its own working directory, and those commands are judged like CI's
own. For a Python component, a `make` target, `tox`, or a noxfile that names the tool can still
credit it without its scope being read. An npm script and, for a Python component, a
pre-commit hook are read for scope (both below). A task runner the audit does not follow, or a
command it cannot read, makes the check `unknown`, not `fail` (see
[closed-world reading](#every-ci-command-is-read) below).

**Command position.** A tool counts only where it is the command being run: the first word of
a command (after `VAR=value` assignments), or the first word after a known launcher:
`python -m`, `uv run`, `uvx`, `poetry run`, `pipx run`, `hatch run`, `pdm run`, `npx`,
`npm exec`, `pnpm exec`, `pnpm dlx`, `yarn dlx`, `yarn exec`, `bunx`, `bun x`, `nub exec`,
`cargo`, `time`, `xvfb-run`, `sudo`, and `env`. Commands are split on `&&`, `||`, `;`, `|`,
and line breaks, outside quotes. A workflow expression `${{ ... }}` is one word, so its `||`
does not split the command. Subshell parentheses are dropped, so `(cd sub && ruff check .)`
runs `ruff check .` in `sub`, and `(echo "..." && exit 1)` stays inert. The string of a `bash -c` or `sh -c` is read as commands, and
the body of a here-document is not read as commands. `pnpm eslint .`, `yarn tsc`, and `node scripts/x.js`
are read through to the binary or script they run. `pnpm <name>` with no package script of that
name runs the binary `<name>`. A tool name inside another command's
arguments never counts, and a version print (`mypy --version`) runs nothing. Runner names keep
a single `:`, so `pnpm test:browser` does not count as `pnpm test`; R's `lintr::lint_package`
still names `lintr`.

**In-repo scripts.** A CI command that runs a script in the repo (`bash x.sh`, `sh x.sh`,
`./x.sh`, `scripts/x.sh`) is followed into it, up to 5 levels deep. So is a shell run through a
launcher (`uv run bash x.sh`, `poetry run sh x`, `npx bash x.sh`). The script's commands run
in the caller's working directory until a `cd` moves them; `cd "$(dirname "$0")"` moves to the
script's own folder, and `$GITHUB_WORKSPACE/` paths start at the repo root. A local composite
action (`uses: ./path`, or `uses: $/path`; both start at the repo root) is followed into its
`action.yml` the same way. A script CI runs that
the audit cannot read (missing, binary, or over 2000 lines) makes a failing in-CI check
unknown. A `cd dir && cmd` or `cd dir; cmd` in a CI step's own text moves `cmd` the same way.

0.33: `cd "$VAR"`, `cd $VAR` and `pushd "$VAR"` go where the same script or run block set `VAR`, when
that is a path the audit can resolve: a literal (`DIR=server`), the checkout's root (`$(git rev-parse
--show-toplevel)`, `$GITHUB_WORKSPACE`), the script's folder (`$(cd "$(dirname "$0")" && pwd)`),
`$(pwd)`, another such variable (`"$ROOT/server"`), or the step's `env:` value. A variable the audit
cannot resolve (never set there, set twice to different values, or set from a command) leaves the
directory lost: the commands after it are credited to no component by path, and every in-CI check
they could decide is unknown rather than a pass for every component or a fail, with the command named
in the reason.

**Task runners followed.** These are read through to the commands they run, each in its own
working directory, in every stack. A runner, script, or recipe counts toward the same 5 levels.

- **make.** The Makefile in the command's own directory (or the one `-C` or `-f` names) must
  define every target named. Each recipe line runs from the Makefile's folder, in its own
  shell, so a `cd frontend; yarn lint` or `cd frontend && yarn lint` line runs `yarn lint` in
  `frontend` and moves only that line. Lines continued with `\` are joined, `$$` reads as `$`,
  and a redirection (`>/dev/null`) is not a target.
- **mise.** `mise run <task>`, `mise r <task>`, `mise tasks run <task>`, and `mise <task>` when
  `<task>` is no mise command, with `-C`, `:task`, and `//path:task`. Tasks come from
  `[tasks.<name>]` in `mise.toml`, `.mise.toml`, `mise/config.toml`, `.mise/config.toml`,
  `.config/mise.toml`, or `.config/mise/config.toml` (the nearest first): their `run` (a string
  or a list, including `{ task = ... }` and `{ tasks = [...] }`), `depends`, `dir`, and `file`.
  File tasks come from `mise-tasks/`, `.mise-tasks/`, `mise/tasks/`, `.mise/tasks/`, and
  `.config/mise/tasks/`. A task runs in its config's folder unless `dir` says otherwise.
  `mise exec -- <cmd>` runs `<cmd>`. `mise install`, `mise trust`, and the other mise commands
  are inert, and so is `jdx/mise-action`. Task arguments are not passed on.
- **tox.** `tox.ini`, `tox.toml`, `[tool.tox]` in `pyproject.toml` (native or
  `legacy_tox_ini`), or `[tox:tox]` in `setup.cfg`. Plain `tox` runs the `envlist`, with braces
  expanded; `-e a,b` and `tox run -e a,b` run those environments; `-m` runs every one. `-f`
  (or `--factor`) runs the defined environments whose name, split on `-`, holds every factor it
  names (`-f py311 django` and `-f py311-django` take `py311-django-x`); each `-f` adds environments. A factor filled in at run time (`-f ${PYTHON}-tests`) takes every environment with the other factors, and runs only the programs each of them runs (`coverage run -m pytest` runs pytest). With no `-e`,
  `TOX_ENV` or `TOXENV` in the step's, job's, or workflow's `env:` selects the environments, as
  `-e` would. Each environment's `commands` are read, with factor-conditional lines and
  `{posargs:...}` filled in. In native TOML, `{replace = "posargs", default = [...]}` reads as
  its default and the command's other words are kept, and so does `{replace = "env", default = ...}`, also nested in a
  posargs default; a command with any other replacement (`ref`) is not read. `{env:X:default}` reads as its default (`{env:X:{posargs:tests}}` as `tests`); `setenv` is not read. A line starting with `-` or `!` (its exit code ignored or inverted) is dropped.
  `tox -e ${{ matrix.x }}` takes every value the job's `strategy.matrix` gives `x` (its lists
  and its `include` entries, also when written as flow mappings such as `- { tox: py311 }`;
  `exclude` is not read). A matrix key set by an expression stays unresolved. A selection that is a whole expression over the matrix (`${{ matrix.tox || format('py{0}', matrix.python) }}`: matrix keys, quoted strings, `format`, `||`) takes its value in each of the job's matrix rows (the key lists' product, `include` entries merged in or added), when every row gives one and the matrix has no `exclude`. A tox command
  whose environments or config the audit cannot resolve is opaque, and so is one whose
  `TOX_ENV` is an expression the audit cannot resolve. Nox `-s` and `-e` read the matrix the
  same way, and with neither, `NOXSESSION` in `env:` selects the sessions, as `-s` would.
  Commands run in `changedir`, else the config's folder. `coverage run -m pytest` runs pytest,
  also with `--debug <value>`.
- **hatch.** `hatch run [env:]<script>` runs the script from `[tool.hatch.envs.<env>.scripts]` (pyproject.toml) or `[envs.<env>.scripts]` (hatch.toml), with its template's scripts, `{args}` filled in, and a command naming another script of the env followed; a name that is no script runs as the command. `hatch fmt --check` runs ruff (`ruff check`, `ruff format --check`), or the `hatch-static-analysis` env's `lint-check` and `format-check` scripts when it sets them; `hatch fmt` without `--check` fixes the files and gates nothing. `hatch test` runs pytest (the `hatch-test` env's `run` script when set).
- **just.** `just [name=value] <recipe> [args]` runs the recipe's dependencies and body lines from the nearest `justfile` (`-f`, `-d` read), parameters, `:=` values and simple `if` expressions filled in; a line it cannot fill in keeps the check unknown.
- **nub.** `nub run <script>` runs the package script like `npm run`, with its `pre` and `post`
  scripts.
- **go-task (0.32).** `task [flags] [name ...]` (`default` when none) runs each task's `deps`, then its `cmds`
  (a `- task: x` item runs that task) in the task's `dir`, from the nearest `Taskfile.yml` (`-d`, `-t` read). A
  `for:` or `defer:` item, an unknown task, or a command named by a template (`{{.CMD}}`) keeps it unread.
  Since 0.37: `includes:` (`<ns>:<task>` runs the included Taskfile's task in the include's `dir`, else where the
  including Taskfile runs; a task's own `dir` there is read only under an include `dir`), a `for:` item over a
  literal list or a list variable of the Taskfile (`{var: NAME}`, `as:`), `VAR=value` on the command line, and the
  templates in commands: `{{.VAR}}`, `default`, `shellQuote`/`q`, `trim` and `if`/`else` on a variable's value
  or `eq`/`ne`, from the Taskfile's `vars:`, the caller's `vars:` and the task's own (`sh:` values are not run).
  Any other template keeps the command unread when it names the program, and is no value otherwise. A command
  with `ignore_error: true` holds no check. `--list`, `--list-all`, `--summary`, `--dry`, `--status` run nothing.
  An unread task is named once in the reasons (`and the audit cannot read its task <name>`).
- **make (0.32).** A target or prerequisite named by a variable (`build: $(BIN)`, `$(BIN): ...`) is its value;
  a value written over several lines (`\`) is read whole. A goal the Makefile has no rule for (`make docker.up
  cache`, where the Makefile turns `cache` into a no-op) runs no recipe: the defined goals are followed.
- **lage (0.32).** `lage <task> ...` runs each task as the package script of every workspace package that has it;
  `pnpm run --parallel <s>` in a pnpm workspace runs recursively, like `-r`.
- **Python wrappers (0.32).** A Python script run by `python <file>` (or `uv run <file>`) whose only process calls
  are `subprocess` calls with a literal argv, optionally `+ sys.argv[1:]`, runs those commands, its own
  arguments passed on (`scripts/lint.py` running `ruff check`); a matrix row's `${{ matrix.command }}` is read
  through it.
- **pre-commit and prek (0.32).** `pre-commit run` / `prek run` (and the `pre-commit/action`, `j178/prek-action`
  steps) run each hook of `.pre-commit-config.yaml` of the stage run (`--hook-stage`, default pre-commit; a hook
  with no `stages` runs in every stage), or the one hook named, less those `SKIP` (in the step's `env:`) names:
  a local hook's `entry` with its `args` at the repo root (`bash -c '<script>'` read as the script); a hook that
  passes file names is given the directories its and the top-level `files`/`exclude` leave, and is left out when
  a regex is not a plain directory prefix. A published hook, and a hook running a Python checker, are judged by
  the stacks from the config, as before.
- **Called workflows' inputs.** A local workflow a job calls reads `${{ inputs.x }}` as what each caller's `with:` passes, once per row of the caller's matrix (a `make test` in `working-directory: ${{ inputs.working-directory }}`).
- **vite-plus.** `vp run <script>` runs the package script like `pnpm run`; `pnpm run "/<regex>/"` runs every script whose name the regex matches.
- **nox.** `nox` runs the sessions `-s`/`-e`/`--sessions` (or `NOXSESSION`) select, else `nox.options.sessions` or every session not `default=False`: each `session.run` / `run_always` command, in the noxfile's folder (`session.chdir` followed), `if session.name ==` branches decided; a session whose command is built at run time, or a selection by tag or expression, is not read.
- **Workspace fan-out.** `pnpm -r` or `--recursive`, `npm run <s> --workspaces` or `-ws`,
  `yarn workspaces foreach ... run <s>`, `lerna run <s>`, and the filters `--filter`,
  `--workspace`, `yarn workspace <name>`, `--include`, `--exclude`, `--scope`, `--ignore`, and
  `--from` run the `<s>` script of each member they select, in that member's folder. Members
  come from the nearest workspace: `package.json` `workspaces`, `pnpm-workspace.yaml`
  `packages:`, or `lerna.json` `packages`, with `!` patterns. A recursive run leaves out the
  workspace root. When the audit cannot tell which members a run selects, it is not expanded.

A task runner the audit read through is not itself a tool run: the check is judged by what it
runs. A task file it cannot read keeps the check [unknown](#could-not-tell), naming the runner.

### Every CI command is read

The audit reads CI as a closed world: an in-CI check fails only when the audit understood
every command that could reach the component. Each command a counted job runs, directly or
through what the audit followed, is one of four:

- **tool**: a linter, type checker, boundary tool, or test runner the audit knows, in command
  position.
- **followed**: a wrapper the audit resolved to its commands: package scripts (with npm's
  `pre` and `post` scripts, and recursive or filtered runs), `make` recipes it can read (with
  their prerequisites and `$(MAKE)`), mise tasks, tox environments, `nub run`, workspace
  fan-outs and `lerna run` (see "Task runners followed" above), in-repo
  scripts, local composite actions, local reusable workflows called by a job's `uses:`,
  pre-commit and prek, nox, and Slop Doctor's own
  `.slop-dr/bin/` scripts. `python3 .slop-dr/bin/check.py check` (the ratchet, from any
  folder, as the vendored workflow runs it after `cd "$RUNNER_TEMP"`) runs each `checks` entry's
  `command` in its `cwd` from the repository root, so those commands are read as CI commands
  there, with their own scope; an "in CI" check passed only through them says `, through the Slop
  Doctor ratchet (check.py runs `<command>`)`. Those scripts act on the checkout wherever they
  start, so one run after such a `cd` makes no check unknown. For the generic stack, `mvn` and
  `gradle` commands whose build file it read count too.
- **inert**: a command that cannot run a check. The list is explicit: `echo`, `cd`, `mkdir`,
  `cp`, `mv`, `rm`, `cat`, `ls`, `export`, `git`, `curl`, `wget`, `tar`, `unzip`, `chmod`,
  `sleep`, `test`, `[`, `[[`, `printf`, `touch`, `pwd`, `which`, `gh`, `apt-get`, `brew`;
  `prettier`, `i18next`, and any `pip`, `pip3`, or `uv pip` command (`pip list`, `uv pip
  compile`); a command that only assigns variables (`platform=${{ matrix.os }}`,
  `flags=(-a -b)`); package installs (`pip install`, `uv sync`, `npm ci`, `pnpm install`,
  `yarn`, `poetry install`, `bundle install`, `cargo fetch`, ...); `docker` `login`, `pull`,
  `build`, `buildx`, `push`, and `tag`; `python -m build`, `uv build`, `uv venv`, `twine check`,
  and `twine upload`; a shell comment (`result=0  # ok so far`); `vite build`, unless a
  `package.json` at or above where it runs lists a checker plugin (`vite-plugin-checker`,
  `vite-plugin-eslint`, and the like); a Python or Node script that cannot start a program
  (below); `dedupe`, `pack`, and `publish`; version prints such as
  `python --version`; shell syntax and builtins (`fi`, `done`, `for`, `set`, `exit`, `true`,
  `shopt`, `local`, `trap`, `continue`, `break`, `shift`, a function definition, ...); a call
  to a shell function the workflow defines (its body is read on its own); a bare redirection
  (`> file`); an installer piped into a shell (`curl ... | bash`); an install behind a filter
  (`pnpm --filter x install`); `mise install`, `mise trust`, and the other mise commands that
  run no task; virtual environments (`venv`,
  `virtualenv`, `source .../activate`); `Xvfb`; text filters (`grep`, `sed`, `awk`, `jq`,
  `head`, `tail`, `sort`, `tee`, `base64`, ...); `find` without `-exec`; coding-agent command lines
  (`claude`, `codex`, `aider`, `cursor-agent`); Django's `manage.py makemigrations` (also
  `django-admin`); coverage's report commands (`coverage lcov`, `report`, `xml`, `html`, `json`,
  `combine`, `erase`, `debug`, `annotate`; not `coverage run`); a super-linter step whose `env:` turns on
  only prose and config linters (`VALIDATE_MARKDOWN`, `_NATURAL_LANGUAGE`, `_YAML`, `_JSON`,
  `_EDITORCONFIG`, `_GITHUB_ACTIONS`: when any `VALIDATE_` is true, only those run); `actions/*` steps, toolchain setup actions
  (`*/setup-*@`, `*/action-setup@`), and third-party actions that set up tools, upload coverage, publish,
  deploy, scan, or notify (`jdx/mise-action`, codecov, `docker/`, `github/codeql-action/`, `anthropics/`, ...).
  Also (0.31): system package tools and services (`apt`, `apk`, `dpkg`, `yum`, `dnf`, `systemctl`, `service`,
  also behind `sudo`), `corepack`, `rimraf`, `tsc-alias`, `ln`, `kill`, `addlicense`, `go install`, `go mod`;
  `docker` `swarm`, `network`, `volume`, `image`, `ps`, `logs`, `stop`, `rm`, `inspect`; `docker compose` (or
  `docker-compose`) `up`, `pull`, `down`, `build`, `logs` and the other service subcommands, but not `up` with
  `--exit-code-from` or `--abort-on-container-exit`; the rest of a test split at `||` (`-z "$b" ]]`); an
  associative array's `["k"]=v` line; a third-party action seen only in jobs with no `actions/checkout` step
  (it reads no file of the repo; not `docker/build-push-action`, and not a called workflow).
  Also (0.32): system administration (`update-ca-certificates`, `update-alternatives`, `ldconfig`, `locale-gen`,
  `useradd`, `groupadd`, `usermod`, `chown`, `chgrp`, `sysctl`, `ulimit`), archivers (`gzip`, `gunzip`, `zip`,
  `xz`, `zstd`), `docker save` and `load`, `cargo sqlx database`/`migrate`; Rust toolchain and cache actions
  (`*/*toolchain@`, `*/*-cache@`), `taiki-e/` install actions and commit-message linters (`*commitlint*@`); an
  in-repo script run by path whose shebang names `node` or `python` (no extension needed) and that starts no
  program, read like a `.js` or `.py` file.
- **opaque**: anything else.

**Never failing (0.32).** golangci-lint with `--new` or `--new-from-rev HEAD` reports only uncommitted changes,
which a CI checkout has none of: it gates nothing, like `--issues-exit-code=0`. A base other than HEAD
(`--new-from-rev origin/main`), `--new-from-patch`, `--new-from-merge-base` and `only-new-issues: true` lint a
pull request's changed lines and still gate. `cargo run` builds the package first: it counts as the `cargo build`
of its flags for the type checker. A workflow's push of tags only runs after the merge: its pull request path
filter alone decides which components the workflow reaches.

**Shell read (0.31).** A `case` arm's pattern (`a|b) cmd ;;`) is no command; the command after it is read. An
array a step sets (`e2e=(yarn workspace web playwright test)`, once per case arm) is expanded where the step runs
`"${e2e[@]}"`. A changed-files array in a step with one `git diff` and one `grep '^(a|b)/'` stands for those
directories (`eslint -- "${FILES[@]}"` reaches `a` and `b` only). `node --run <script>` runs the package script
like `npm run` (no pre/post scripts); `-s`/`--silent`/`-q` before a package manager's subcommand are skipped. An
in-repo Node script that reads `process.argv`, makes one process call whose program is no literal and only
literal calls of inert programs otherwise (`git`) runs the command after its `--`. A `shell: python` step's run,
and the code of `python -c` / `node -e`, are read as scripts (below), not as shell lines. A package manager
command that names one workspace package (`yarn workspace <name>`, `pnpm --filter <name>`, `npm -w <name>`) or
directory (`pnpm -C <dir>`) reaches only it when it is opaque. turbo reaches no component with no JavaScript
file in a package below the root.

**Docker builds (0.31).** `docker build` (`buildx build`, `image build`) and `docker/build-push-action` (its
`file:` and `context:`) are followed into the in-repo Dockerfile: each `RUN` (here-documents too) runs in the
repo directory its `WORKDIR` holds through a `COPY`/`ADD` from the context (`COPY . .` then `WORKDIR
/app/apps/x`: `apps/x`); a `RUN` no copy maps is left out. These runs count for the build's workflow and event
(a push-only image build is a post-merge run, as any push-only step), and are evidence only: an unreadable
`RUN`, or what it runs, makes no check unknown.

**Steps read.** A `run:` whose command or `working-directory` uses `${{ matrix.x }}` is read once per value the
job's matrix rows give (`include:` and `exclude:` read; left as written when a row lacks the key). A `uses:
docker://<image>` step runs its `with: args:` (after `entrypoint:`). A cargo command reaches only the crates it
builds: the manifest's package where it runs or `--manifest-path`'s, a virtual manifest's (default) members,
`--workspace` all members, `-p` those named, less `--exclude`, and for `check`, `build` and `clippy` their path
dependencies (their library; an optional one only with `--all-features`); `cargo nextest run` is a test runner. A package counts only when the command
selects one of its targets: with no target flag `check`, `build` and `clippy` build the library and binaries and a
test run those, the integration tests and the examples; `--lib`, `--bins`/`--bin`, `--tests` (targets with `test =
true`), `--benches` (`bench = true`), `--examples` and `--all-targets` pick theirs. So `cargo clippy --workspace
--tests` lints no crate whose only target is a `[[bench]]`. `cross` is read as cargo, and `cargo hack <command>` as
that command. A manifest in TOML 1.1 (an inline table over several lines) is read. The clippy actions
(`actions-rs/clippy-check`, ...) run `cargo clippy` with their `args` in their `working-directory`,
`tauri-apps/tauri-action` runs `tauri build` in its `projectPath`, and `EmbarkStudios/cargo-deny-action` runs
`cargo deny <arguments> <command>`. `go test`, `go vet` and `go build` reach the directories their package patterns
name (`./x/...`). A make variable's value ends at `#`. poe `include` files and `default_item_type = "cmd"`
sequences are read. `shellcheck` run by CI (directly or through what it follows) is the linter of a component of
shell scripts only. `vacuous_checks` lists a formatter check a job runs after rewriting the files with that formatter.

**Scripts that cannot start a program.** A Python script (`python x.py`, or a `python -
<<EOF` here-document) or a Node script (`node x.mjs`, `.js`, `.cjs`) that CI runs is inert when
its text names nothing that can start another program or load a check. A Python script must
load no module of the repo and no check or spawning module (`pytest`, `mypy`, `ruff`, `runpy`, `importlib`,
`multiprocessing`, `unittest`, `doctest`, `sh`, `plumbum`, `invoke`, `nox`, `tox`, ...; other third-party modules
such as `yaml` are fine), call no `exec`, `eval`, `__import__`, `os.system`, `os.popen`, `os.exec*`, `os.spawn*` or
`os.fork*`, and call `subprocess` only with a literal argument list whose program is inert (`["gh", "api", ...]`);
it is read with Python's parser (a here-document whose indentation the step dropped keeps the older text rule). A Node script must have no relative or
dynamic import and name no `child_process`, `worker_threads`, `vm`, `execa`, `zx`, `spawn`,
`exec`, `eval`, or check tool (`eslint`, `typescript`, `vitest`, `jest`, `playwright`, ...).
The script file must be in the repo. This reads text only: a script that starts a program
under a name not on these lists reads as inert.

Then an in-CI check (`l1.boundaries_in_ci`, `l2.linter_in_ci`, `l2.typechecker_in_ci`,
`l3.verify_in_ci`):

- **passes** when a tool or followed command runs the tool and reaches the component;
- **fails** only when none does, and no opaque command, unfollowed task runner, or unreadable
  script could reach the component (a command run in the repo root, in a directory the audit
  cannot work out, or in a folder that holds the component's files);
- **fails** also (linter, type checker) when a task runner CI runs (`nx affected`/`run-many`, `turbo`, `pnpm -r` or `--filter ./…`) runs a target that lints or type-checks other packages and the component's package has no such script; opaque commands then hold it only from a workflow step on its files that is no build or publish (not for Nx with `plugins` or a `project.json`);
- is **unknown** otherwise. For opaque commands the detail names up to three, as ``CI runs
  commands the audit cannot read, which could run the linter (<workflow>: `<command>`; ...)``. Commands that
  name the check or a check tool come first; when none of the rest does, the count says so (`and 38 other steps
  that name no check`).
  A command is quoted as the step writes it; a selection the audit added from `env:` or the matrix follows in parentheses (`` `tox run` (TOX_ENV from env: selects `typing`) ``).
  The commands that reach the component's files (by their working directory, or a path
  argument under the component) come first, then those of workflows where some command
  does, then the rest. Within each group, commands whose words suggest the check come first
  (for tests: `test`, `tests`, `check`, `ci`, `pytest`; for the others: `lint...`, `type`,
  `types`, `typecheck`, `typing`, `check`, `ci`). Two kinds of command are never named:
  unrendered template text (`{{` outside `${{`), and build or publish steps (`build`,
  `publish`, `release`, `deploy`, `upload`, or `pack` as a word) with no check word. After
  three, the detail adds `and <n> more`. When only such commands are left, it names their
  workflows: `(build, publish or templated steps in <workflows>)`. A task runner whose task is
  named by template text (a mise `depends` holding `{{...}}`) reads `CI runs <runner>
  (<workflow>) on a task named by a template, which the audit does not render`. That reason is
  given only when the task could reach the component: the fixed folder of its `//path` (the
  part before the template) holds some of the component's files, or, with no `//path`, its
  working directory could reach them.

`.circleci/config.yml` is read as a workflow: the `run:` steps of each job a workflow with no `triggers:`, `when:` or `unless:` lists without `filters:` (background and `on_fail` steps left out).
A repository with another CI system's config (`.circleci/` without a `config.yml`,
`azure-pipelines.yml`, `.travis.yml`, `Jenkinsfile`, `.buildkite/`, `bitbucket-pipelines.yml`,
`.drone.yml`, `appveyor.yml`, `.appveyor.yml`, or a `.gitlab-ci.yml`, `.woodpecker.yml` or `.woodpecker/` pipeline the audit cannot
fully read, at the root) makes every in-CI check that would fail unknown.

Woodpecker CI (0.35): each top-level `.woodpecker/*.yml|yaml` file (else `.woodpecker.yml|yaml`) is read as CI. Every step with `commands:` is a job running them in its `directory:`, on the push and pull request events the pipeline's and the step's `when:` allow (`event:`, `branch:`, `path:` with `include`/`exclude`, `status:` with `success`; YAML anchors, aliases and `<<` merges resolved). A `path:` filter works as a workflow's `paths:` (a component whose files it matches none of earns nothing); tag, release, cron, deployment and manual events do not count; `failure: ignore` and detached steps never fail the build. A step under `evaluate:` (or another condition the audit does not read) is a conditional job, as a GitHub job with `if:`. Plugin steps (`settings:` with no commands) and services are not read. Details name the file and, when its steps run under different conditions, the steps: `.woodpecker/test.yaml (steps lint, test)`.

GitLab CI (0.35): `.gitlab-ci.yml` is read the same way. Each job (not a hidden `.job`) runs its `before_script:` (or the default one) and `script:` from the repository root, on the merge request and branch pipelines its `rules:` (first match wins; `if:` on `$CI_PIPELINE_SOURCE`, `$CI_COMMIT_BRANCH`, `$CI_COMMIT_TAG`, `$CI_MERGE_REQUEST_IID`; `changes:` as paths filters) or `only:`/`except:` allow; tag, schedule, manual and delayed jobs do not count, `allow_failure: true` never fails the build, `extends:` of a job in the file and `include: local:` files are merged. The file stays "CI the audit does not read" when a job extends one defined elsewhere (unless every include of another project or a remote file names only a build or deploy template, such as `.docker-build-push.yml` or `.deploy-helm.yml`), when it has a `trigger:` job, a `!reference`, or an include of a GitLab template or component. A rule the audit does not read makes its job conditional, as a GitHub job with `if:`; `workflow: rules:` is not read.

Unread CI of any system turns only a would-be fail into unknown: a pass the read CI proves stays a pass. A make variable whose value make computes (`TOOLS_BIN := $(shell ...)`) stays `$(TOOLS_BIN)` in a recipe, and a program installed under a versioned file name (`$(TOOLS_BIN)/golangci-lint-v2.6.2 run`) is that program. A tool declared in the component's [`tools`](configuration.md#tools) is looked for by
its own command, so opaque commands and unfollowed runners do not make its check unknown;
another CI system's config still does.

For a TypeScript component, a package script counts as running a tool when its body runs the
tool, or runs another script that does (`npm run x`, `pnpm x`, `pnpm run x`, `yarn x`,
`yarn run x`, `bun run x`, and `npm test` or `npm start` for those two names), followed up to
five scripts deep. So CI running `npm test`, whose script runs `npm run build`, whose script
runs `tsc -p .`, credits tsc. Scripts come from every `package.json` at or above the
component's root, and from each workspace package the component owns. A script's tool is read
like a CI command run in the script's own package folder: `tsc -b packages/b/tsconfig.json`
credits only the component that owns `packages/b`. (`tsc -b` and `--build` take project paths
like `-p`, in CI commands too; a `--build` with no path means `.`.)

A CI command that runs `tsc -p <project>` or `tsc -b <project>` (or plain `tsc`, which reads
the `tsconfig.json` where it runs) reaches only the files that project checks. `vue-tsc` is
read the same way. The project's `files`, `include`, and `exclude` are read after `extends`:
each is inherited on its own unless the config sets it, and is relative to the config that
sets it. `${configDir}` is the top config's folder. TypeScript's defaults apply: `include` is
`**/*` (nothing when `files` is set), and `exclude` is `node_modules`, `bower_components`,
`jspm_packages`, and the `outDir`. A pattern whose last part has no wildcard and no extension
names a folder. An `exclude` also leaves out a folder's contents. A `.js` file counts only when
`allowJs` or `checkJs` is on. Under `tsc -b` or `--build`, a solution config reaches what its
`references` reach. Plain `tsc` and `tsc -p` check no referenced project, so they reach only
the project's own files. A solution config checks nothing itself when it has `"files": []` and
no `include`, so plain `tsc` on it reaches nothing. `tsc --noCheck` reaches
nothing, because it emits without type-checking. For a CI run, JavaScript counts only with `checkJs`: `allowJs` alone parses it and reports no type error. A tsconfig the audit cannot read reaches its
folder. An `extends` base the audit cannot read is taken to set no `include` or `exclude` and
to allow JavaScript, so it never narrows the scope.

Task runners are followed to package scripts: `nx affected -t <targets>`, `nx run-many -t
<targets>` (`-t`, `--target`, `--targets`, comma- or space-separated), the older `nx
affected:<target>`, `nx run <project>:<target>`, `turbo run <tasks>`, `turbo <tasks>`, and
`turbo watch <tasks>` (a `pkg#task` names the task) each run the `package.json` script of that
name in the component's packages, and `npm-run-all`, `run-s`, and `run-p` run the scripts their
patterns name. A target that is no `package.json` script anywhere in the repo (an Nx
`project.json` or inferred target) cannot be followed and makes the check
[unknown](#could-not-tell).
A plain `pnpm install` (or `pnpm i`; not with `--ignore-scripts`, a filter or another directory) runs the `preinstall`, `install`, `postinstall` and `prepare` scripts of every workspace package; the linters, type checkers and test runners they run, through the package scripts and task runners they call, count as run by CI (hoppscotch's `prepare` runs tsc).
An in-repo Node script that only forwards its arguments to pnpm (one process call, given `...process.argv.slice(2)`, and the name "pnpm" in the file: Marinara-Engine's `node ./scripts/pnpm-runner.mjs <script>`) is read as `pnpm <script>`; any other Node script CI runs stays opaque.

Tool configuration is looked for in the component's root folder and then in each parent up to
the repository root, the way linters and type checkers look, so a component deep in a repo is
credited for a root `pyproject.toml` or `tsconfig.json`. For a Python or generic component
with several paths, each path's root is tried in order. For a TypeScript component, each root
is read on its own: a linter or a tsconfig counts only when one is found at or above every
root (the first root's names the tool), and strict mode is judged at every root.

A config found that way counts for a component only when the config's own stated scope
reaches it: mypy's `files`, `packages`, and `modules` (mypy reads, in each folder, `mypy.ini`,
then `.mypy.ini`, then `[tool.mypy]` in `pyproject.toml`, then `[mypy]` in `setup.cfg`); pyright's and basedpyright's `include`; ty's `src.include`
(`[src]` in `ty.toml`, which wins, or `[tool.ty.src]`); import-linter's root packages; a
tsconfig's `files`, `include`, and `exclude`, after `extends`, with `.js` files only under
`allowJs` or `checkJs` (read as for `tsc -p` above). For TypeScript, the nearest
`tsconfig.json` at or above a root (or a project it references) must check at least one of
that root's source files, and when it checks none but tests, at least half of the root's test files unless the root holds only tests (the detail then ends `but <n> of its <m> test files`); a component counts when that holds for at least one of its roots.
The detail then reads `tsc is configured in <tsconfig>, but its project (files, include and
exclude after extends; .js files only with allowJs or checkJs) checks none of this component's
files` (or `of the files under <root>`). A ty `src.exclude` that covers every one of the component's
files rules it out too (an exclude list with a `!` pattern is not used); so does a pyright or basedpyright `exclude` (pyproject or `<checker>config.json`, relative to the config's folder). A config that states no scope covers
everything at or below its folder. When the scope leaves a component out, the check fails and
says so, for example `mypy is configured in pyproject.toml for packages core, bench, which
does not include this component's files`.

**A tool CI runs with no config.** When the stack finds no linter config for a component, a
known linter that a counted CI workflow command runs in command position, and that reaches
the component's files, counts as configured with its defaults. The same holds for a type
checker, when no type checker config was found and none whose scope leaves the component out.
The pass detail is `<tool> runs in CI on this component's files (<workflow>); no config file
found`. Wrappers (`make`, `pre-commit`, `nox`, package scripts) and formatter runs (`ruff
format`, `biome format`) do not count. Nor does a tool whose own config file (an ESLint,
Biome, or Oxlint config, or a `tsconfig.json`) sits at or above the component: the stack
already judged that config, and it left the component out. `l2.typechecker_strict` then
passes only when that CI run passes `--strict` itself (mypy and tsc both take it), with the
detail `CI runs the type checker with --strict (in <workflow>)`; otherwise
it fails with `no config file turns on <tool> strict mode`. For ty it is not applicable.

A mypy config also does not count for a component when every one of its `.py` files that
mypy's stated scope reaches falls under an override with `ignore_errors = true`:
`[[tool.mypy.overrides]]` in `pyproject.toml` (with `module` a string or a list), or
`[mypy-<pattern>]` sections (comma-separated patterns) in `mypy.ini`, `.mypy.ini`, or `setup.cfg`, read from
the same file the mypy config came from. As in mypy's own docs, a pattern `pkg.sub.*` covers
the package `pkg/sub/` and everything in it, `pkg.sub` only that module (`pkg/sub.py` or
`pkg/sub/__init__.py`), and an inner `*` zero or more names, under any source root such as
`src/`. The check then fails with `mypy is configured in <file>, but
ignore_errors = true covers this component's modules`, and is treated like a scope miss (a
type checker declared in `tools` still counts). A
component only partly covered by such overrides still counts.

**A switched-off type checker.** A type checker its config switches off is no type checker:
mypy with `ignore_errors = true` in its top section (in the first mypy config found, in mypy's
order), and pyright with `typeCheckingMode = "off"` (`pyrightconfig.json` wins over
`[tool.pyright]`). basedpyright is read the same way, from `basedpyrightconfig.json` or
`[tool.basedpyright]`, before pyright. The audit skips it and judges the next type checker configured. When none is
left, `l2.typechecker_configured` fails with the reason, such as `pyright is switched off:
pyproject.toml sets typeCheckingMode = "off"`, and a CI run of the switched-off tool credits
nothing, not even as a tool CI runs with no config.

**A hatch script running mypy.** With no mypy config, a `[tool.hatch.envs.<env>.scripts]` (or `hatch.toml`) script that runs mypy configures it for `l2.typechecker_configured`; only its own `--strict` is strict.

**A failing Python banned-API list** names a ruff `banned-api` table (TID251) first in its reason, so the headline's step shows it, as Go's names forbidigo.

**Ruff per-file-ignores.** A Ruff `banned-api` table does not count for a component when the
same Ruff config's `per-file-ignores` or `extend-per-file-ignores` (under `lint` or at the top
level) turn `TID251` off for every one of the component's `.py` files. A code counts when it is
`TID251`, a prefix of it (`TID`, `TID2`), or `ALL`. A `banned-module-level-imports` list
(`TID253`) counts like `banned-api`, and its per-file-ignores of `TID253` are read the same
way. Patterns are relative to the config's folder; `*` crosses `/`, as in Ruff, and a pattern
also matches the file name alone. A `!` pattern turns the code off for the files it does not
match. This applies to `l1.banned_api_list` and `l2.custom_rules_present`.

**konsistent.** When a CI command or a script CI reaches runs a konsistent check (`konsistent`, `konsistent check`; not `konsistent validate`), a convention in its `--config-path` config (default `konsistent.json`) whose `paths` take in the component and that uses a rule with `mustNot` `import*From` (inline, or defined in its `conventionSources` package's files) is a banned-API list. A `konsistent.json` whose conventions reach the component and that no CI command runs leaves `l1.banned_api_list` unknown, never a pass.

**Biome restricted imports.** In the nearest `biome.json`, a `noRestrictedImports` set in an override whose `includes` names a folder and banning another in-repo folder or workspace package (`paths` or `patterns`) is a boundary (`biome`) when it covers at least half the component's source files; a `paths` ban of a module that is no repo package is a banned-API entry; a `useFilenamingConvention` with a `match` regex over the component's folder is a custom rule.

**Oxlint, 0.26.** A shared config package found by its `main` is read, so a workspace plugin it loads (`require.resolve('@acme/lint-plugin')`) is a custom rule. An own-plugin `<plugin>/no-undeclared-dependencies` rule at error is a boundary (`l1.boundaries_declared`) for files in a workspace package its block reaches. Restricted-imports blocks built by a local helper (`(files, rule) => ({ files, rules })`), with any plugin prefix and `regex` patterns, are read as scoped blocks. A component whose files the `ignorePatterns` all leave out (declaration and generated files aside) has no linter (`l2.linter_configured`). A restricted rule at `warn` is no `l1.banned_api_list` unless a run passes `--max-warnings 0`; it is still a custom rule.

**Tools and configs, 0.27.** An ESLint config is dead, no linter and no banned-API list (`l2.linter_configured`, `l1.banned_api_list`), when the repo's package.json files list dependencies but none is ESLint, an `eslint*` package, xo, standard or gts, and no package script, CI command, pre-commit hook or make/just recipe runs `eslint`. Aliases: `rye lint` is ruff with its defaults (`l2.linter_configured`, `l2.linter_in_ci`; not with `-p`), `rye fmt` lints nothing; `uses: dominikh/staticcheck-action` runs staticcheck, a Go linter with no config file (its `working-directory` is its scope); `oxlint --type-check` is a type check (`l2.typechecker_in_ci`); `cargo insta test` is a test run (`l3.verify_in_ci`). A Biome `noRestrictedImports` `paths` entry with `importNames` bans those names only: a banned-API entry (`l1.banned_api_list`), never a boundary (`l1.boundaries_declared`). A component Biome's file filters leave out entirely gets no Biome ban and no credit from a CI `biome` run (`l2.linter_in_ci`).

**Tools and configs, 0.32.** A tsup/tsdown declaration build is no type check (`l2.typechecker_in_ci`) when the component's tsconfig sets `isolatedDeclarations: true`, and leaves the check unknown when that tsconfig extends a base the audit cannot read (a package outside the repository) and sets no `isolatedDeclarations` itself. A restricted-* rule's value names read through a same-file `const` (an array, object or string) are inlined, and a `regex` whose literal head ends in `/` with more pattern after it bans the package's subpaths (a banned-API entry, not the whole package). Oxlint `extends` (relative paths and workspace package files, also in a package the config's `exclude` leaves out) is read as part of the extending config, so its rules and `jsPlugins` count. A golangci-lint config named by `-c`/`--config` in a CI command, recipe or script is read, whatever its file name. A tsconfig with `references` that checks the root's files itself is judged on its own strict setting (with TypeScript 6's default), and a root no project checks does not veto strict for the roots that are checked. `typescript-strict-plugin` (a tsconfig `plugins` entry whose `paths` cover the component's sources) run by `tsc-strict` in CI makes `l2.typechecker_strict` pass when no file has `@ts-strict-ignore`; with some, it stays a fail that names them. No committed tsconfig and a `.gitignore` at or above the root that ignores tsconfig files leave strict unknown. A ruff per-file-ignores pattern's `{a,b}` alternatives are expanded. A Go component with Go code and no `_test.go` file fails `l3.verify_in_ci`, whatever CI the audit cannot read.

**Tools and configs, 0.33.** An ESLint flat config lints only what its blocks match: when every block of the nearest `eslint.config.*` that sets anything (an ignores-only block aside) carries its own `files` list, written as an array of strings or as a name a top-level `const` binds to one, and no list matches a source file of the component, ESLint is no linter for it (`l2.linter_configured` fails with that reason, `l2.linter_in_ci` is not applicable). A block with no `files` still covers every file not ignored, and so does anything the audit cannot read as such a block: a spread, a shared config's name, a call, a `files` it cannot resolve, a config that imports another config file, or a config that exports no single array (`tseslint.config(a, b)`); the config then counts as before.

**Named packages, 0.33.** A script run that names its packages runs only in them, for every in-CI check and for `l3.verify_in_ci`: npm `--workspace=<name or directory>` / `-w`, lerna `--scope` / `--ignore`, `yarn workspace <name>`, next to pnpm/yarn/bun `--filter`. The names are also read through the root script an unfiltered run runs, with the arguments after `--` passed on (`yarn test -- --ignore=@acme/ui`, where the root `test` is `lerna run test`). A lerna run with `--include-dependencies` or `--include-dependents`, or a pattern with braces, is not narrowed. For Nx, `nx <target> <project>`, `nx run-many`/`nx affected` with `-p` / `--projects` and `--exclude` run the target only in the named projects when each name is a package.json name; a glob, a `tag:`, a directory or a project.json name is not read, and the run counts for every project as before.

**turbo filters, 0.34.** `turbo run <task> --filter=<pkg>` (or `-F`), in a CI command or in a package script CI runs (a root `lint` that is `turbo run lint --filter=a --filter=b`), runs the task only in the packages the filters select: a package.json name or name glob, `!name` to leave one out, `name...` with its workspace dependencies, `...name` with its dependents, `^` leaving the named package itself out. Tasks that `dependsOn` adds run in the selected packages (`build`) and in their workspace dependencies (`^build`), not in every package. A filter the audit does not read (a directory, `{...}`, a `[git range]`, an expression, a name no package.json has) narrows nothing, as before. The words of a workflow expression after the task (`${{ matrix.args }}`) are no task; an expression the audit could not expand makes the in-CI checks unknown, since it may add tasks or filters. A test runner that only lists tests runs none: `vitest list`, `playwright test --list`, `jest --listTests`, `pytest --collect-only` earn no `l3.verify_in_ci` credit.

**Test patterns, 0.33.** A jest or vitest run told to pass with no tests (`--passWithNoTests`, or `passWithNoTests: true` in its config) is no test run for a component (`l3.verify_in_ci`) when its config names the test files by patterns that match none of the component's files: jest `testRegex` or `testMatch` (in `jest.config.*`, the `--config` file, or the `jest` key of package.json, under its `rootDir`), vitest `test.include`. The run succeeds having run nothing. Without the flag, without those keys (the runner's defaults then apply), or when the audit cannot read them (a variable, a regex anchored at the start of the absolute path, a negated or `!(...)` glob, a config with `projects`, `roots`, `preset`, `root` or `dir`), the run counts as before.

**CI reading, 0.27.** An unquoted `**` in a command runs under sh as one `*`: when that pattern matches something and leaves out owned files the tool's own glob would lint, the command does not reach the component (`l2.linter_in_ci`, and any in-CI check; a quoted glob is the tool's own). CI tsc projects that check none of a component's TypeScript code, only declaration files (tsd type tests aside, checkJs JavaScript counted), are partial scope (`l2.typechecker_in_ci`). Workspace members are the union of package.json `workspaces` and pnpm-workspace.yaml `packages:`. `cargo insta test` is a test run (`l3.verify_in_ci`). An unknown's reason names a publish or release step last.

**CI reading, 0.30.** The unquoted `**` rule holds for every tool a CI `run:` step runs (bash has no globstar unless the step runs `shopt -s globstar`), not only the tools whose path arguments the audit reads (`shellcheck install/**/*.sh`). `cargo hack [flags] test` is a test run (`l3.verify_in_ci`); other cargo hack runs stay unread. A double-quoted `run:` over several lines is one command. For the tests, an unknown's reason names a step that names a test runner first.

**CI reading, 0.28.** `turbo run <task>` runs the root package.json's script only when turbo.json registers `//#<task>` (`l2.linter_in_ci`, `l2.typechecker_in_ci`). `cargo <cmd> --workspace --exclude <crate>` (a glob too) does not reach the excluded crate, even as a path dependency; `cargo +toolchain <cmd>` is read as `cargo <cmd>`. GNU make pattern rules (`clippy-%:`) are followed with `$*`, `$@`, `$(@:a%=%)` and command-line variables (`make test-x ARGS=...`) substituted; `$(info ...)` lines run nothing. `-v` is a version print only for node, npm, pnpm, yarn, bun and deno. A `working-directory` equal to the actions/checkout `path` is the repo root. `richgo test` is `go test`, borp and tstyche run tests, tsgo is tsc's command line. A vitest run reads the config its `--config` names; a `projects` set from a variable or helper credits no component, and `--merge-reports` runs no test (`l3.verify_in_ci`). A matrix `include:` list written at its key's indent is read.

**CI reading, 0.29.** A vitest `--project` named by an expression (a matrix fed from a job output) reaches no package for certain: unknown, never every package (`l3.verify_in_ci`). `tox -e a,b` runs only the envs it names (`--parallel-live` takes no value), and a block-scalar `env:` value (`TOXENV: >-`) is read whole. Cargo aliases (`.cargo/config.toml` `[alias]`) are followed; `cargo run -p <crate> -- <task>` (an xtask) reads the crate's source for the cargo commands the task runs. A catch-all make rule (`%:`, `.DEFAULT:`) runs for a target with no rule of its own. ava, virtue (also `coverage run -m virtue`) and `cargo llvm-cov` run tests (not `cargo llvm-cov report`); a vitest run with `typecheck` enabled in a project it selects is a type check (`l2.typechecker_in_ci`); `cargo fmt` runs no check. golangci-lint type-checks the Go packages it lints.

**Test runs given paths, 0.36.** `bun test <paths>` and `vitest [run] <paths>` run the tests under the paths they name (a word that names a file or folder of the repository, from where they run), so they count for `l3.verify_in_ci` only for the components holding those paths; a filter word that names no path narrows nothing, and `vitest related` is read as before. A vitest run whose `--config` names a config in another folder (neither where it runs, above it nor below it) runs the tests that config names, which the audit does not read: it is credited to no component there.

**npm workspaces and deploy-only jobs, 0.36.** `npm run <script> -w <dir|name>` (also `--workspace`, `--workspace=<dir>`, `--workspaces`) runs the script in those workspaces, named by package name or by directory. Registry queries (`npm view`, `npm info`, `npm show`, `npm dist-tag`, `pnpm view`, `yarn info`), like `curl` and `wget`, run no check. A job whose own `if:` holds only on a deploy, tag or manual condition (`github.event_name == 'workflow_dispatch'`, `'release'`, `'schedule'`, a commit-message marker such as `contains(github.event.head_commit.message, '[deploy]')`, a `refs/tags/` ref or `github.ref_type == 'tag'`, in every `||` alternative) gates no change: it earns no "in CI" pass and the commands it runs hold no check unknown.

**Byte order marks, 0.36.** A config or script file that starts with a UTF-8 byte order mark (a `tsconfig.json` or `package.json` saved by some Windows editors) is read as if it had none.

**Shell words, 0.36.** A bash arithmetic test `(( a >= 1 && a <= 5 ))` and a `[[ … && … ]]` test are one command each (their `&&` and `||` split nothing), and run no check; a case pattern of alternatives written with spaces (`ok:true | ok:false) ;;`) is a pattern, not a command.

**Plugin rules and lint reach, 0.34.** A lint plugin from the repository counts for `l2.custom_rules_present` only where one of its rules is switched on for a file of the component. For Oxlint `jsPlugins`: a `"<name>/<rule>"` key that is not off, in a block whose `files` (less `excludeFiles`) reach the component, a later block switching it off winning; `<name>` is the entry's `name`, and for a bare path entry any prefix that is neither a built-in Oxlint plugin's nor a published JS plugin's. For an ESLint plugin registered under a name (`plugins: {local: plugin}`, imported by relative path or defined in the config): a `"local/<rule>"` key the same way; one used another way (spread, its own preset) counts as before. A plugin that is loaded with no rule on for the component is no pass: the check is then unknown, for the agent to read. A folder no run of the linter reaches earns no rule credit from its config (banned API, boundary, custom rules): every ESLint or Oxlint run the audit read (package scripts at or above the component or in its packages, CI commands) names paths, and none holds a component file (`oxlint ./src` beside a nested `sdk/`). The words a script passes to the script it runs are that script's arguments (`"lint": "pnpm run linter ./src"` lints `./src` only), also for `l2.linter_in_ci`. A repo checker script whose only failing exit sits in a `catch` block or `.catch(...)` handler reports a crash, not a finding: no custom rule.

**Unread commands, 0.34.** More commands are inert: installs and setup of other ecosystems (`gem install`, `bundle config`, `composer install`, `dotnet restore`), dependency audits (`npm audit`, `pnpm audit`, `yarn audit`), listings (`go list`, `go env`), `go tool cover`, checksum tools (`sha256sum`, `shasum`, `md5sum`, ...), `mapfile`, and `find ... -exec <inert command>`. A command sent to the background (`./server -migrate &`) in a workflow that never calls `wait` cannot fail its step and holds no check. `timeout <duration> <command>` and a retry wrapper (`retry`, `kit-retry 3 5 <command>`: any program with `retry` in its name) are read as the command they run; `xargs <command>` is read only to tell an inert or other-language command (a tool behind it earns no credit: its arguments come from input the audit cannot see). `golint`, `go build`, `golangci-lint` and the Go linter actions (`golangci/golangci-lint-action`, `dominikh/staticcheck-action`) are known tools for every component. Also inert: a `VAR+=value` assignment, a detached `docker run -d`, `svelte-kit sync`, `playwright merge-reports`, an inert program behind `pnpm -C <dir> exec`, `astro build` (like `vite build`), and the goreleaser and crowdin actions; the shell string of `timeout <n> sh -c '...'` is read as commands. An unread command of one language's toolchain (`go` other than `go run`/`generate`/`tool`, `gotestsum`, `staticcheck`, `govulncheck`, `custom-gcl`, `cargo` other than `run`/`xtask`/`make`/`tauri`, `gem`, `rubocop`, `rspec`, `composer` other than `run`/`exec`, `phpunit`, `phpstan`, `psalm`; not Maven, Gradle or dotnet, whose builds often run a frontend's npm scripts) holds no linter, type checker or boundary check of a component with no file of that language: when only such commands are left, the check fails and its detail ends `no CI step reaches this component (the commands the audit cannot read, such as ..., run another language's tools)`. For `l3.verify_in_ci` such a command still holds the check (a Go test may run the shell scripts) and is named after the others. A tsup or tsdown build with `dts` in a package script that a followed task runner runs (turbo's `^build` in the packages a filtered app depends on) type-checks the package it runs in, like one CI runs itself. An import-rule test that builds its subject in a temporary directory (`mkdtemp`, `tmpdir()`) tests a tool on fixtures and declares no boundary.

**Runners followed, 0.34.** Nx: a `project.json` target counts like a package.json script when the audit can read what it runs in the project's folder: `nx:run-commands` whose `cwd` is the project (`{projectRoot}`), `nx:run-script`, and the ESLint, Jest and Vitest executors (`@nx/eslint:lint`, `@nx/jest:jest`, `@nx/vite:test`) on their defaults; `-p`/`--projects` and `nx run <project>:<target>` match a project.json `name`. Any other target (another executor, commands run from the workspace root, a target a plugin infers) stays unknown. Nx's own commands that run no target (`nx show`, `graph`, `report`, `reset`, `start-ci-run`, `format:check`, ...) are inert. Vite+: `vp [-C <dir>] run|exec|install ...` is read as the package manager's command, `vp test` as `vitest`, `vp build` as `vite build`, `vp fmt` as `oxfmt`; `vp check` also counts as the type checker when the `vite.config.*` where it runs sets `typeCheck: true`. Go: `gotestsum [flags] [-- <go test args>]` (also `go tool gotestsum`) is `go test` on those arguments (`./...` when it names no package; not with `--raw-command`), and `./custom-gcl run` is golangci-lint (the binary `golangci-lint custom` builds from `.custom-gcl.yml`). Buildkite: `.buildkite/pipeline.yml` is read as CI run on every push and pull request, one job per command step (`command:` or `commands:` as a string, a block scalar or a list; a `*alias` of an anchored scalar is resolved; steps under `group:` too). A step with `if:` or `branches:` is left out, plugins and `trigger:` steps are not read, and when builds start is configured in Buildkite, not in the repository. `.buildkite/cache.yml`, scripts and hooks are never "CI the audit does not read"; another pipeline file in `.buildkite/`, or a `pipeline.yml` with no command step, still is.

**Unread commands, 0.35.** More commands are inert, so a component that no other CI step reaches fails its in-CI checks: workflow-file linters (`actionlint`, `zizmor`, and the `rhysd/actionlint`, `raven-actions/actionlint`, `reviewdog/action-actionlint` and zizmor actions), code generation (`react-router typegen`, `swagger generate`), `react-router build` and `docusaurus build` (Vite and webpack builds that type-check nothing), `gofmt`, license-header tools (`hawkeye`, `license-eye`, the `korandoru/hawkeye` and `apache/skywalking-eyes` actions, and a `docker`/`podman run` of their images), `cspell`, `get-pnpm`, release uploads (`svenstaro/` actions), and an assignment from a backtick substitution of inert commands (``DIR=`echo $L | tr / _` `` in a license loop). `pnpx` runs its command like `pnpm dlx`. Also inert: `uv publish`, and `python -c` code that imports only `sys`, `platform`, `os`, `json`, `struct` or `importlib.metadata` and starts nothing (a version print).

**No tests and unread commands, 0.37.** A `_test.go` file is a test file in the no-test-files decision, so a Go
component with a stray `.js` file keeps its Go tests (`l3.verify_in_ci` is no longer not applicable for it). A
component with no file a test runner reads, whose code is shell (or that has no code), fails `l3.verify_in_ci`
with `the component has no tests: ...` when no file of it is a test (in a test folder, named as one, a `.bats`
file, or `<x>_test.sh` beside its own `<x>.sh`), no test file elsewhere names one of its scripts or its folder,
no unread CI command names them and no CI command names one of its scripts, and it has shell scripts or CI the audit cannot read (it was unknown);
with ten or more scripts it is a `no tests at all` finding. An unread command run at the root or outside the
component that names at least two repository paths (words with a `/`: its program and what it runs on) and none
of the component's, with no shell variable outside an option's value, holds no check of the component: when
nothing else does, the in-CI check fails with `no CI step reaches this component (... name only other
components' paths)`. `pnpm --filter <pkg> exec <tool> ...` (or `-r exec`) runs the tool in each package it
selects. With turbo's `futureFlags.experimentalTaskCommand`, a task's `command` (an argument list, or its
`javascript` entry) is what `turbo run` runs in a package: the package turbo.json's task, else the root's
`<name>#<task>` (`//#<task>` for the root package), else the root task when the package's turbo.json lists it; a
package.json script of that name wins, and `command: null` adds nothing.

**Runners followed, 0.35.** `cucumber-js` is a JavaScript test runner. `python -B -m unittest` (any of python's own flags before `-m`) is `python -m unittest`. The flake8 actions (`julianwachholz/flake8-action`, `py-actions/flake8`, `TrueBrain/actions-flake8`) run `flake8 <path>` on their `path` input (`.` by default). `docker exec <container> ./script` and `docker compose run|exec <service> ./script` (podman's too) run that in-repo script, read from where CI runs the command; any other command inside a container (its paths are relative to the container's workdir, which the audit does not read), a detached run or one with `--entrypoint` is not read. `find <paths> ... -exec <cmd> {} +` runs `<cmd>` on those paths (`.` when none is named), and shellcheck lints the paths it is given: a shell component's shellcheck counts only from a run that reaches its files. `svelte-check --tsconfig <file>` type-checks what that tsconfig includes (test files too), else the folder it runs in.

**Other-language lint configs, 0.35.** For a generic component, a lint config the stack cannot read (`.flake8`, `ruff.toml`, `.rubocop.yml`, an ESLint config, ...) is named as the reason `l2.linter_configured` is unknown only when its linter lints some of the component's files: Python files for flake8 and Ruff, JavaScript/TypeScript (and any extension the config names, `**/*.{json,md}`) for ESLint, and so on. A shell-only component beside a root `eslint.config.js` is still unknown (CI may run a linter the generic stack does not read, such as puppet-lint or a shellcheck behind `xargs`), with the reason `the generic stack reads no linter for this component's files, and CI may run one it does not read`.

**CI command scope, 0.35.** A vitest run with `--project <glob>` (`*` matches anything, `!` leaves out, any case) runs only the projects whose name matches: a config's `name:`, else the package.json name of its folder (vitest's default), else the folder's name; a component's tests are run when a project its files sit in (its own vitest config or one above it) matches (`l3.verify_in_ci`). When the run's config builds its project list in code and may name projects there (`` name: `unit:${dir}` ``), an unnamed project is unknown, never credited; so is a `name:` that is no plain string. A single-project config's `root:` (its own folder by `__dirname` or `fileURLToPath(new URL('.', import.meta.url))`, a string from where vitest runs) and `--root`/`--dir` limit the run to that folder; a `root:` the audit cannot read is unknown. A root `turbo` run reaches only the packages of the root workspace: a package of a nested workspace with its own pnpm-workspace.yaml is not built by it. A tsconfig that `tsc -p <file>` names in a package script or CI command configures tsc (`l2.typechecker_configured`, strict and in-CI) for the files it checks, where the nearest tsconfig.json checks none. A folder no ESLint or Oxlint run reaches earns no rule credit (`l1.banned_api_list`, `l1.boundaries_declared`, `l2.custom_rules_present`) also when the linter runs only in other packages (a package with no `lint` script under a turbo `lint`); under ESLint or Oxlint the checks are then unknown with that reason. A command substitution among a turbo run's arguments (`turbo build $(jq ...)`) leaves only its filter unread: it is no task, the run is credited to no package, and it makes the in-CI checks unknown only for packages of the workspace that have the task. A tsup/tsdown `onSuccess` hook that runs tsc (a string command, or a function imported from the repo that spawns `tsc -p` and fails when it fails) type-checks the package. yarn classic (a v1 yarn.lock or `packageManager: yarn@1`, no .yarnrc.yml) runs `pre<name>` and `post<name>` scripts like npm; pnpm only with `enable-pre-post-scripts=true` in an .npmrc; yarn Berry never. A `|` in a shell `case` pattern (`auto|standard)`) is no pipe. A call of this repository's own reusable workflow by full ref (`owner/repo/.github/workflows/x.yml@main`, the origin remote's owner and name) is followed like `./.github/workflows/x.yml`. Go: a `_test.go` file named for boundaries, imports, dependencies, architecture or layers that reads the imports of packages (`parser.ImportsOnly`, `go list -deps`, `packages.Load`, `go/build`) and fails a test on them is a boundary (`l1.boundaries_declared`), run in CI by `go test`.

**Build wrappers, 0.34.** `./gradlew` and `./mvnw` (also `gradlew.bat`, `mvnw.cmd`) are Gradle and Maven: the audit reads the tasks on the command line and never the wrapper script's own text. A Gradle lifecycle task that runs the tests (`test`, `check`, `build`, a subproject's `:app:check` too) and a Maven phase from `test` on (`test`, `package`, `verify`, `install`, `deploy`, `integration-test`) count as the test run for `l3.verify_in_ci`, unless the command excludes them (`-x test`, `-DskipTests`, `-Dmaven.test.skip`).

**Configs that set no rule, 0.34.** These are no linter for `l2.linter_configured`, and a CI run of that linter is then not credited as a linter with its defaults; the fail names the config. An ESLint flat config that exports an empty array (`export default []`). A legacy ESLint config whose `extends` names a relative file that is not in the repository and is not git-ignored (ESLint cannot load it; a git-ignored target may be generated, so that config still counts). A JSON Oxlint config that switches every category off (`correctness`, on by default, and each one it names), extends nothing, and sets no rule on for the component's files (top-level `rules`, or an `overrides` block whose `files`, less `excludeFiles`, reach them). Linter configs below the component's root still make the check unknown, as before.

**ESLint block scope.** A restricted-* rule or an in-config plugin counts for `l1.banned_api_list` and `l2.custom_rules_present` only for a component some of whose files its config block's `files` match, less that block's `ignores` (Oxlint `overrides` too; an eslintrc or Oxlint glob with no `/` matches at any depth).
Since 0.31 a later block that switches the rule off for files (an Oxlint `overrides` entry with `"off"`) wins there: the
rule counts only if, for some file of the component, the last block setting it sets it live. A plugin imported from a
relative path counts only where a block that uses it reaches, and `no-restricted-paths` counts as a boundary only from a
rule a reaching block sets (not a mention in the file). A restricted-imports rule whose every ban is of the repo's own
code (a workspace package, a relative path, an in-repo folder, or a glob such as `*back-end*` matching a package or
folder name) is a boundary, not a banned-API list. An unscoped ban of a workspace package counts as a boundary for files
outside that package when another block switches the rule off for some files (an allowlist of permitted importers).
Since 0.36 a restricted-imports rule whose every named module is a workspace package banned whole (by name or name glob; not a subpath, and not an exact `paths` entry, which bans only the package root: an API surface; a name under a workspace package's npm scope that names no package counts as one), one of them not the file's own, is a boundary wherever it is set. For one file, the rule the nearest config sets (its last matching block or `overrides` entry) replaces the same rule from a config it extends or cascades from: ESLint does not merge rule options, so a package override banning its sibling packages drops the root's lodash ban for the files it matches, and a nearer `"off"` leaves no ban. eslintrc `overrides` globs with no `/` match at any depth here too.
Since 0.34 a ban of deep paths into a package is no boundary, scoped or not: a specifier whose every literal segment
after the package name (or after a leading glob) is `src`, `dist`, `build`, `out`, `esm` or `cjs` (`@acme/common/src`,
`@acme/common/src/**`, `**/dist/**`, and a leading glob then a workspace package's folder name: `**/common/src/**`).
It says how to import the package, not who may; a named subpath (`@acme/db/models`) still counts. A ban of a
package's subpaths by glob alone (`@acme/common/*`: import only its entry point) is no boundary either when the same
group also bans such a deep path and not the package name itself; alone it still counts. A ban of every import (`*`) names no directory and is no boundary either. A ban of the repo's own
path alias (`@/features`, `~/lib`) is the repo's own code: a boundary when a `files` glob scopes it to a directory
apart from the folder the alias names (under the nearest `src` or `app`), and never a banned-API list. In a rule that also bans a module from outside the repository, the alias is one more banned-API entry and no boundary.

**Builds and task graphs, 0.31.** `next build` type-checks its app (`l2.typechecker_in_ci`) unless next.config sets
`typescript.ignoreBuildErrors`; it lints (`l2.linter_in_ci`) only with a pinned `next` 15 or older, an ESLint config at or
above the app, and some of the component's files in `app`, `pages`, `components`, `lib` or `src` (or next.config's
`eslint.dirs`), unless `eslint.ignoreDuringBuilds`. CI's `turbo <task>` also runs the tasks the root turbo.json's
`dependsOn` names: `typecheck` in the same package, `^typecheck` in packages another package depends on. tsconfig
`alwaysStrict: false` does not turn `l2.typechecker_strict` off. PHPStan (`phpstan.neon`, `phpstan.neon.dist`,
`phpstan.dist.neon`) is the generic stack's linter and type checker for PHP; strict is `level: max` or 9 and up. A
TypeScript-stack component with no `.ts` file and no tsconfig is told that type-checking it is optional (`checkJs`).

Overrides can also relax strict mode. When mypy's `strict` is on but an override that wins for
one of the component's files sets `strict = false`, `disallow_untyped_defs = false`,
`disallow_incomplete_defs = false`, `check_untyped_defs = false`, or `ignore_errors = true`,
`l2.typechecker_strict` fails with `mypy strict is on in <file>, but its override for <pattern>
sets <flag> = <value> for <n> of this component's <m> files`. The winning override follows
mypy's precedence, flag by flag: a concrete module name beats a wildcard, a longer pattern a
shorter one, and a later section an earlier one. A later, more specific override that turns the
flag back on keeps strict on.

Overrides can also turn strict on. When mypy's top-level config is not strict, overrides that
set `strict = true`, or set every per-module flag `--strict` turns on (all but the global-only
`warn_redundant_casts`) plus `no_implicit_reexport = true` or `implicit_reexport = false`,
make their modules strict. The component counts as strict when such overrides cover every one
of its `.py` files that mypy checks. The pass detail names the file and the override patterns.
mypy applies an override's `strict = true` to the whole run, but the audit credits only that
override's own modules. A more specific override that relaxes a flag still wins, as above.

**0.30.** A mypy config that is not strict fails with `mypy strict mode is off: <file> does not set strict = true,
and leaves out these flags it turns on: <flags>`. A top-level `warn_redundant_casts = false` does not void strict
(it checks no types). When ty (no strict mode) is the type checker, a strict mypy, pyright or pyrefly configured
beside it that reaches the component is judged instead.

**Pre-commit hooks.** For a Python component, CI running `pre-commit` credits a tool only
through a hook in `.pre-commit-config.yaml` (at or above the
component's root) that runs it: one whose text names the configured tool, also inside a
hyphenated id such as `ruff-check`, `ruff-format`, or a hook from `ruff-pre-commit` or
`mirrors-mypy`, or, with no tool of that kind configured, any tool of that kind. A hook that
states an `entry` (a `repo: local` hook, or a remote hook whose entry is replaced) is judged
by its entry instead: the entry must run the tool in command position, after a `bash -c` or
`sh -c` script is unwrapped. So `entry: true` or `bash -c "export ..."` credits nothing. An
entry that runs an in-repo `.py` or `.sh` script also counts when the script's text names the
tool. The same rule applies to `--strict` passed by a hook. The hook must
also reach the component: its `files:` regex, and the config's top-level one, must match one of
the component's files (searched, as pre-commit does), and `exclude:` must not leave out all of
them. A hook with no `files:` reaches every file. A regex the audit cannot compile counts as
reaching. A hook with `pass_filenames: false` runs its `entry` and `args` as written, so a
known tool there reaches only what its path arguments reach, as for a CI command (`mypy src`
reaches only `src`). This also holds for `--strict` passed by such a hook. When such a hook runs the linter, type checker, or boundary tool, and no counted
workflow runs pre-commit (and pre-commit.ci is not seen, above), the in-CI check that would
fail is unknown: `a .pre-commit-config.yaml hook runs the <tool kind> and no workflow runs
pre-commit: it may run on pre-commit.ci, which is configured outside the repository`.

**Local pygrep hooks.** A `repo: local` hook with `language: pygrep` and an `entry` fails on
any line its entry matches, so it bans a construct. Its pattern must name a word to ban an API (0.26: a double-backtick ban is formatting, a custom rule only). It counts for `l1.banned_api_list` and
`l2.custom_rules_present` of a Python component when it reaches the component's `.py` files
(its `files:` and `exclude:`, as above), its `types` or `types_or` (when set) take `python` or
`pyi`, and it does not pass `--negate`. A hook whose `types` take every Python file without
naming `python` (such as `types: [text]` or `[file]`) counts only for
`l2.custom_rules_present`, and only when its pattern names a word: with escapes (`\x..`,
`\u....`) and character classes dropped, two letters in a row are left. A ban on a word in
every text file bans no Python API.

**Nox sessions.** For a Python component, a `noxfile.py` that parses is read session by
session: each `@nox.session` (its `name=`, else the function's name) runs the string arguments
of its `session.run`, `run_install`, and `run_always` calls. The noxfile's own top-level
functions a session calls (`_tests(session)`) are read as part of it, at any depth. In a
session that builds its arguments, a list of string constants (`["python", "-m", "pytest"]`)
reads as one command. CI running nox credits a tool only
when a session it selects runs it (`-s`, `-e`, `--session`, `--sessions`; a name also selects
its `-<python>` and `(<params>)` variants; `-s` takes exact names, not globs; a
`${{ matrix.x }}` name takes each value of the job's matrix, as for tox). Plain `nox`
selects every session. A session that runs `pre-commit` credits what the hooks credit. The
test-runner lines of the selected sessions also count for `l3.verify_in_ci`. When a session
reads `session.posargs`, the words after `--` on CI's nox command are added to its test
commands, so for `l3.verify_in_ci`, `nox -s test -- tests/unit` counts only for components with
files under `tests/unit`. A noxfile that does not parse is
credited as before, for any tool it names.

`.slop-dr/audit.json` holds every check with its result and detail, including the passing
ones, each with a detail: a passing check says what was found, a failing one says what was
looked for, and a not-applicable one starts `not applicable:` with the reason.
`.slop-dr/audit.md` opens with a short [headline](commands.md#the-headline) (the components,
up to three next steps, and in a dry run what adopting would write), then the
[findings](#findings), the passing-check counts and levels, the next steps, the checks it
[could not tell](#could-not-tell), the [declared](#declared) results, the observed
review-process checks, what changed since the last audit, the ten highest-ranked gaps, and,
until the config is committed, the steps for [adopting Slop Doctor](#adopting-slop-doctor). In
`audit.json` every check carries `"observed": true` or `false`, and every component its
`kind`.

Every audit also writes `.slop-dr/levels.json`, which, unlike the two reports, is committed. It
holds, per component, each layer's level and its passing and applicable check counts, the same
numbers as `levels` and `progress` in `audit.json`, so observed checks are left out. It has no
timestamps and no details, and is rewritten only when a number changed, so an audit that finds
nothing new leaves `git status` clean. The [risk tier](commands.md#tierpy) reads it from the
base ref, and [`slopdr garden`](commands.md#slopdr-garden) compares a fresh audit with the copy
committed at `HEAD`. The shape is in [configuration](configuration.md#other-files-in-slop-dr).

## Could not tell

A check is `unknown` when the audit cannot judge it from the files. It is not a pass: it earns
no credit, and it holds the layer's level as a fail does (it counts as applicable in the
Guardrails cells). It is not a fail either: it is never a gap, so it never appears in the
headline, Next steps, or Top gaps. `audit.md` lists each one under `## Could not tell`, as
``- **<component>** `<check id>`: <why>. <how to tell the audit>``; a GitHub `${{ }}` expression in a reason reads `<expression>`, and a list of unread CI commands cut at three points to the full list, `unread_ci` per component in `audit.json`. Since 0.32 checks with the same reason share one line, since 0.33 the rule checks (`l1.banned_api_list`, `l1.boundaries_declared`, `l2.custom_rules_present`) that are unknown for the same components, for a reason that differs only in what the rule would be, fold into one line that names the components once and then the checks (``- **a**, **b** `l1.boundaries_declared`, `l2.custom_rules_present`: ...``), an unreadable script several workflows run is named once (`(build.yml: <command>; also in check.yml, e2e.yml)`), and a quoted command is cut to its first line, at most 100 characters. `audit.json` carries it
like any other result, and in `levels.json` it counts as applicable but not passing. When
nothing fails but something is unknown, the headline says `Next steps: none found; <n> checks listed under Could not tell.`, and a Next
steps line for a layer an unknown check also holds says `(the level stays at <n> until the
checks under Could not tell are settled)`.

A check becomes unknown in these ways:

- **CI runs a command the audit cannot read.** A command that is no known tool, no followed
  wrapper, and not inert, and that could reach the component (see
  [closed-world reading](#every-ci-command-is-read)). A failing, applicable in-CI check is then
  unknown, with up to three such commands named.
- **Another CI system's config.** A `.circleci/`, `.gitlab-ci.yml`, `Jenkinsfile`, or another
  listed [above](#every-ci-command-is-read) at the repo root. The audit reads only GitHub
  Actions workflows, `.circleci/config.yml`, `.buildkite/pipeline.yml`, Woodpecker pipelines, `.gitlab-ci.yml` and
  pre-commit.ci, so a failing in-CI check is unknown, even when the tool
  is declared in `tools`. The detail is `<file> defines CI the audit does not read`.
  Since 0.36 the headline says so once (`<n> in-CI checks are not graded: <file> defines CI the audit does
  not read (under Could not tell).`), and the checks that wait on it alone share one line under Could not tell.
- **CI runs an in-repo script the audit cannot read**: missing, binary, or over 2000 lines.
  The detail names the script and the step.
- **CI runs a task runner the audit does not follow.** A CI command for the component whose
  command word (after environment assignments and `npx`, `pnpm exec`, `uv run`, and similar)
  is `nx`, `turbo`, `lerna run`, `mise`, `bazel` or `bazelisk`, `just`, `task` (go-task),
  `moon`, `rush`, `pants`, `earthly`, or `dagger`, or `make` with a recipe it cannot read.
  `mise`, `lerna run`, `just` and `task` are a reason only when the audit cannot read the task; a turbo `--dry` run runs no task and is never one, and `pnpm turbo ...` runs the turbo binary (its `--filter` is turbo's). `make` is
  read when the Makefile in the step's working directory (or the one `-C` or `-f` names)
  defines every target the command names; run at the repository root, any Makefile in the repo
  that defines them counts, since an earlier `cd` may lead there. Runners the TypeScript stack
  followed to package scripts (see above) are left out, but an Nx or turbo target that is no
  `package.json` script is a reason too. A command run in a directory the repo does not have
  belongs to another checkout and is skipped. Then a failing, applicable
  `l2.linter_in_ci`, `l2.typechecker_in_ci`, or `l1.boundaries_in_ci` is unknown, and its
  detail names the runner and the command (at most three, then `and <n> more`). A tool of that
  kind declared in `tools` is looked for by its own command instead, so its check is a plain
  pass or fail.
- **A linter the audit does not read, run in CI.** The stack found no linter, and a CI
  command that reaches the component runs `standard`, or, for a component
  with JavaScript or TypeScript files, a `lint` package script (`npm run lint`, `pnpm lint`,
  `yarn lint`, `bun run lint`, and the like) that the audit cannot read or that runs no tool it
  knows. `l2.linter_configured` is then unknown, with the detail `CI runs <command>
  (<workflow>), a linter the <stack> stack does not read, and no linter config it reads was
  found`. Name the linter in [`tools`](configuration.md#tools) to settle it. A `lint` script that runs only formatters is no linter: `l2.linter_configured` fails with `no linter: <command> (<workflow>) runs only a formatter (<formatter>)`, and `tools.linter` naming a formatter is refused when the config loads.
- **A config the stack cannot read.** The generic stack finds a linter config of a tool it does
  not read (`.swiftlint.yml`, `detekt.yml`, `.rubocop.yml`, `.clang-tidy`,
  `phpcs.xml`, `.credo.exs`, a `checkstyle.xml` with no Maven or Gradle plugin, or a Ruff,
  flake8, ESLint, or Biome config) and no linter it knows. `l2.linter_configured` and
  `l2.linter_in_ci` are then unknown, with the file named, even where they would otherwise
  be not applicable.
- **Configs below the component's root.** Config is read only at or above a component's root.
  When a hand-written component spans several packages that each carry their own linter or
  type checker config (`pyproject.toml`, `ruff.toml`, `mypy.ini`, `.mypy.ini`, `setup.cfg`,
  `pyrightconfig.json`, `.flake8`, `tox.ini` for Python; ESLint, Oxlint, or Biome configs and
  `tsconfig.json` for TypeScript), and no such config is found at or above its root, the
  configured, in-CI, and (for the type checker) strict checks are unknown, with up to three of
  the folders named. For TypeScript this also holds when the `tsconfig.json` found at or above
  the root checks none of the component's files (see the scope rules above).
- **pre-commit.ci may run a hook.** A Python component's `.pre-commit-config.yaml` hook runs
  the tool, no counted workflow runs pre-commit, and no `ci:` section, badge or bot commit
  shows pre-commit.ci (see [pre-commit hooks](#audit-checks) above). A failing
  `l2.linter_in_ci`, `l2.typechecker_in_ci`, or `l1.boundaries_in_ci` is then unknown. Its
  remedy says to check pre-commit.ci's app settings or its `[pre-commit.ci]` commits; a `ci:`
  section or a badge lets the audit see it, else settle it with a declaration.

A failing `l3.verify_in_ci` is unknown for the four CI reasons above (an opaque command,
another CI system, an unreadable script, a task runner the audit does not follow), for a
component whose own test suite counts (any kind but `ui` and `agent-pipeline`). Its remedy
is to read what CI runs and settle it with a [`declared`](#declared) entry.

0.24 CI reading, one line per check:
- CI (every "in CI" check): when a workflow or a README, CONTRIBUTING or docs page names Vercel CI, turbo.json tasks tagged `ci` run on pull requests (a root `//#x` task is the root script x), and so does each vercel.json `buildCommand`; `on: merge_group` gates a change; a super-linter step that turns `VALIDATE_*` linters on runs only those.
- `l3.verify_in_ci`: a `--filter` run reaches only the packages it selects (an expression filter is unknown); `node --test <paths>` runs only those files; a `test` script that only echoes runs no test; `cargo test` credits a crate only with a `#[test]`, a `tests/` file or a doctest that runs. For a component no test runner reads (no `.py`, `.go`, `.rs`, JS/TS, Java or Kotlin file), a CI run of `<x>_test.sh` (or `<x>-test.sh`, `<x>.test.sh`) beside its own `<x>.sh` runs its tests; a script testing no script of its own (`test-integration.sh`) does not. A crate whose Rust (shell aside) has no test attribute, no `tests/` or `benches/` file and no doctest fails, even when CI is partly unreadable or a CI test run reaches it (since 0.43, a workspace-wide `cross test` or `cargo test` no longer passes it); a binding crate (napi, napi-derive, pyo3 or wasm-bindgen dependency, or `cdylib`; since 0.37 a `cdylib` with none of those only when a JavaScript, TypeScript, JSON or Python file of the host names the crate by its package name) whose host package (nearest `package.json` or `pyproject.toml`) has tests is unknown instead.
- `l2.typechecker_in_ci`: `nest build` and `nest start` type-check unless Nest builds with swc.

0.26 CI reading, one line per check:
- `l3.verify_in_ci`: a package script's `cd e2e && npm run test` runs the tests of `e2e/` only, not of the package that holds the script.
- `l2.typechecker_in_ci`, `l3.verify_in_ci`: `go build`, `go vet` and `go test` reach only the Go module they run in (the nearest `go.mod` of the working directory or `-C`); `./...` stops at a nested module.
- CI (every "in CI" check): `${{ env.X }}` in a `run:` step reads the step's, job's or workflow's `env:` value like a literal.
- CI (every "in CI" check): a job whose `if:` needs a `dorny/paths-filter` output (inline `filters:` or a filters file) counts only for a component with a file its filter matches.
- `l2.custom_rules_present`: a Python checker script that raises an exception under `if <findings>:` exits non-zero, like `sys.exit(1)`.
- `l2.typechecker_in_ci`: `tsrs` is a TypeScript type checker with tsc's command line (`-p` scopes it like tsc).
- CI (every "in CI" check): `mage <target>` is read from the magefile (`mg.Deps` and the commands its `sh.Run*` calls run); `pipenv run <cmd>` runs `<cmd>`; a command after a `cd` out of the checkout (an app scaffolded next to it) reaches nothing.
- `l1.banned_api_list`, `l1.boundaries_declared`, `l2.custom_rules_present`: a lint driver CI runs that the audit cannot read (a non-shell `lint` script) makes a failing one unknown.
- 0.36: an in-CI check whose only unread commands look unable to run the tool stays unknown. Measured on every keyed round, no such rule was safe: the same unread commands sat under checks whose key was pass (the tool ran through something the audit read but did not credit), a type check run inside `docker run` was one, and a test check waiting only on a publish step was a pass. Settle these with a `declared` entry, as before.
- 0.33: the same three checks are unknown, not fail, for a component whose linter is ESLint, Oxlint or xo when the audit found no rule it counts: such a config may extend a shared package, load a plugin or scope a rule by `files`, and what counts is a judgement, so the agent or person reads it and settles it with a `declared` entry (see "Rule checks" in /slop-dr:audit). A pass the audit computed stands. Under any other linter (Ruff, golangci-lint, Biome, clippy), and with no linter, a failing one stays a fail. On held-out rounds 21 to 23 the audit's fails under ESLint and Oxlint were wrong 413 times in 950; an agent reading the config, 27.

The `api`, `cli`, and `data-model` adapters report seven of their checks as unknown when the
audit's scan of the component's test files is incomplete (a test file in a language the scan
cannot read, or any Rust file, whose tests are inline; for the three cli checks, a Rust test is read, and
only one that runs a process with no signal found stays unread) or when a contract cannot be read:
`l3.api_contract_present`, `l3.api_contract_tests`, `l3.api_contract_complete`,
`l3.cli_runs_present`, `l3.cli_error_cases`, `l3.dm_schema_found`, `l3.dm_migrations_apply`, and `l3.dm_property_tests`.
The detail names what could not be read. Settle one by setting the path it looks for in the
component's [`verify`](configuration.md#verify) settings, or with a [declaration](#declared).

Each line says how to settle it. One rule decides between `tools` and `declared`: try `tools`
first, re-run, and declare only what is still unknown. When CI runs the linter, type checker,
or boundary tool through a command the audit does not follow, name that command in the
component's [`tools`](configuration.md#tools) and re-run; the audit then re-checks it on every
run. For configs below the root, split the component so each configured package is its own
component. What is still unknown after that (another CI system, `l3.verify_in_ci`, a
configured or strict check) is settled with a [declaration](#declared).

## Declared

A person, or the agent in `/slop-dr:audit`, can settle an unknown check by reading the
repository and recording the result in the component's
[`declared`](configuration.md#declared) key, with the file and line it rests on. The audit
re-checks that evidence on every run.

- An applied declaration shows as `pass (declared)` or `fail (declared)`. Its detail is
  `<result> (declared): <evidence> (by <by>, <date>)`. It counts toward the level and the
  Guardrails cells like any other result. A declared fail is a gap.
- Evidence can be a chain of hops, joined by ` → ` or ` -> `, such as
  ``.github/workflows/ci.yml:40 `mise run lint` → mise.toml:12 `eslint .` ``. Each hop is
  re-checked against its own file.
- A stale one (a hop's file is gone or unreadable, its line is past the end, or one of its
  backquoted snippets is not within 3 lines of it) leaves the check unknown, with the detail
  `declaration stale: <why>; <the original reason>`. Evidence for an in-CI check
  (`*_in_ci`) whose first hop is not a CI config is stale too.
- When the audit computes a pass, fail, or not applicable itself, its result wins and the
  declaration is reported as no longer needed; when the computed result is not the declared one, the report says
  the two disagree instead (the reading behind the declaration may show the check is wrong there).
- 0.33: a declared pass for `l1.boundaries_declared` makes `l1.boundaries_in_ci` unknown where it
  was not applicable ("no module boundaries are declared"). The boundary now exists, but the audit
  never read the tool that checks it, so it cannot tell whether CI runs that check: settle it with
  a `declared` entry for `l1.boundaries_in_ci` that cites the CI line (the lint step, for a lint
  rule). A declared fail leaves it not applicable.

`audit.md` lists every declaration under `## Declared`, after `## Could not tell`, as
``- **<component>** `<check id>`: pass (declared). Evidence: <evidence> (by <by>, <date>)``,
with `declared <result>, stale (<why>), so still unknown` or `declared <result>, no longer
needed: the audit now computes <result>; remove the declaration` in place of
`pass (declared)` for the others. A note says these results rest on a reading of the repository, not on
the script. In `audit.json` an applied result carries `"declared": true` on its check, and the
top-level `declared` list holds every declaration: `component`, `id`, `result`, `evidence`,
`by`, `date`, and `status` (`applied`, `stale`, or `not needed`), with `why` for applied and
stale ones (`null` when applied) and `computed` for one not needed.

## Layer 1: the codebase

| Check | Rung | Passes when |
|---|---|---|
| `l1.boundaries_declared` | 1 | A real boundary tool is configured for the component: import-linter for Python; dependency-cruiser with at least one `severity: "error"` rule (a warn-only config gates nothing), `no-restricted-paths`, `eslint-plugin-boundaries` (in an ESLint or Oxlint config), or a scoped restricted-imports rule (below) for TypeScript. A boundary tool declared in the component's `tools` also counts, and so does a rule written as a test (TypeScript): a test file named for imports, boundaries, layers or architecture that reads the sources' imports (a regular expression over import lines) and asserts on them, over directories holding at least half the component's source files, when CI's test runner reaches it (`l1.boundaries_in_ci` then passes on that run). A banned-API entry does not. Not applicable for a generic-stack component with none declared. Remedy, for this and `l1.banned_api_list`: `Extend <rule> at <file:line> to <packages>` when a shared `.eslintrc.json` base holding a `no-restricted-*` rule is extended by some sibling packages and not by these (a package the rule's text names is left out); else one line naming ruff `banned-api`, import-linter or `no-restricted-imports` first and `/slop-dr:encode` second. A dependency-cruiser config, default-named (`.dependency-cruiser.{js,cjs,mjs,json}`) or named by `depcruise --config <file>` (or `-c`), counts for the components a depcruise run reaches: a run in a package script (at or above the component, or in its packages) or CI command whose path targets hold a component file, with an error-severity rule in the config and, when the config or a JSON file it imports names globs, one matching a component file. A root config whose run scans two folders is no boundary for the rest of the workspace. With a default-named config at or above the component and no depcruise command with readable path targets (a script starts it, or the targets are variables), the check is unknown, never a pass: read the script and settle it with a `declared` entry. |
| `l1.banned_api_list` | 1 | A banned-API list is configured: flake8-tidy-imports' `banned-modules` (in `[flake8]` of `.flake8`, `setup.cfg` or `tox.ini`, or `[tool.flake8]`) when flake8 is the linter, runs in CI and the plugin is named in a pre-commit, build or requirements file (this also counts for `l2.custom_rules_present`); Ruff's `flake8-tidy-imports` `banned-api` table or `banned-module-level-imports` list (only when `select` turns `TID251` or `TID253` on and, when CI runs `ruff check`, some CI run keeps it: a command-line `--select`, `--ignore` or `--extend-ignore` in one step does not erase the rule another run enforces, the ratchet's included; when every CI run turns it off, the fail says so, naming a run; and unless A Biome GritQL plugin (below) whose pattern matches an import counts. |
`per-file-ignores` turn it off for all of the component's files; see [Ruff per-file-ignores](#audit-checks)), one of ESLint's `no-restricted-imports`, `-syntax`, `-globals`, or `-properties` rules with a live entry (see [live restricted rules](#tools-each-stack-reads)), or an ast-grep rule that can see the component and is marked as one with the top-level block `metadata:` / `  slop-dr: banned-api`. An unmarked ast-grep rule (a naming or placement rule, say) does not count here. For a Python component, a pygrep-hooks hook whose id starts with `python-no-` (such as `python-no-eval`) and that reaches its `.py` files also counts, and so does a `repo: local` pygrep hook (see [local pygrep hooks](#audit-checks)). For a Python or generic component, so does a Semgrep config that a CI command runs (see below). |
| `l1.boundaries_in_ci` | 2 | A CI workflow runs the boundary tool itself: depcruise for a dependency-cruiser boundary, or the linter (ESLint, Oxlint, Biome) whose config holds the boundary rule that reaches the component. A lint run is not a boundary check for a component whose boundary another tool declares. Not applicable until boundaries are declared. |
| `l1.suppressions_ratcheted` | 3 | A CI workflow runs the ratchet, and every kind of suppression comment found in the component has its own baseline. A baseline for `noqa` does not cover `type-ignore`. Observed patterns (test skips, focused tests, retries; see [below](#observed-suppression-patterns)) are not counted and need no baseline. |

## Layer 2: deterministic checks

| Check | Rung | Passes when |
|---|---|---|
| `l2.linter_configured` | 1 | A linter the stack adapter knows is configured: Ruff, flake8, or pylint for Python; ESLint, Oxlint, Biome, or xo for TypeScript (Biome only when its file filters leave in at least one of the component's source files, below); for a generic component, clippy (Rust), checkstyle (Java, through Maven or Gradle), lintr (R), or ast-grep when a rule can see it; or a linter declared in `tools`. A `[tool.ruff]` table that sets only `target-version`, `line-length` or `indent-width`, with no `ruff.toml` and ruff named nowhere else (a dependency, requirements file, pre-commit config, Makefile, tox.ini, noxfile), is no linter config. A shared base ESLint never loads by itself (`.eslintrc.shared.json`; ESLint's own names are `.eslintrc{,.js,.cjs,.json,.yaml,.yml}` and `eslint.config.*`) counts only through a config that extends it. An ESLint config whose ignores leave out every source file of the component does not count (see [ESLint ignores](#tools-each-stack-reads)). With no config found, a known linter CI runs on the component's files also counts (see [a tool CI runs with no config](#audit-checks)), and so does the published pre-commit hook of flake8, Ruff or pylint (not a `repo: local` one) when CI runs `pre-commit run` (or pre-commit.ci does). Linters that need no config file count that way for any stack: `go vet`, `staticcheck` and `go tool staticcheck` for a component with `.go` files, `helm lint` and chart-testing's `ct lint` for one with a `Chart.yaml` (also through `make` and the other task runners). For a generic component, Android Lint counts when CI runs a Gradle `lint*` task (`lint`, `lintRelease`, `lintVitalRelease`; not `lintFix`) where it builds an Android module the component holds (a build file applying `com.android.application`, `library` or `dynamic-feature`, or the version-catalog alias); `abortOnError false` makes its `l2.linter_in_ci` fail. shellcheck counts for a component of shell scripts also when a script CI runs calls it, including `find <dirs> ... | xargs shellcheck` (find's start folders are what it lints). See [the stacks' tools](#tools-each-stack-reads). With ESLint 10, or ESLint 9 and no `ESLINT_USE_FLAT_CONFIG=false` in a script, workflow or `.env` file (the version from the nearest `eslint` dependency), a legacy `.eslintrc*` or `eslintConfig` is no config, and the fail names it. A flat config named by `eslint -c <file>` in a package script or CI command counts for the paths that command lints, unless its global ignores (relative to where it runs) leave out every source of the component. |
| `l2.typechecker_configured` | 1 | A type checker the stack adapter knows is configured: mypy, pyright, basedpyright, `ty`, or pyrefly (`pyrefly.toml` or `[tool.pyrefly]`, scoped by `project-includes` and `project-excludes`) for Python; a `tsconfig.json` for TypeScript; `cargo check` for a generic component with Rust code a crate holds (the nearest `Cargo.toml` with a `[package]` above it) and builds (a target: `src/`, `tests/*.rs` and test modules, `examples/`, `benches/`, the build script, a target `path`; a fixture `.rs` elsewhere in the crate earns no clippy or cargo credit); or a type checker declared in `tools`. A config whose scope leaves the component out (for a tsconfig: its `files`, `include`, and `exclude` after `extends`, and `.js` files only with `allowJs` or `checkJs`), or a mypy config whose `ignore_errors = true` overrides cover all of the component's modules, does not count, and nor does a switched-off mypy, pyright, or basedpyright (see [the scope rules](#audit-checks) at the top of this page). Every Python type checker configured is seen: one whose scope or exclude misses the component does not hide another that reaches it (the nearest folder with one that reaches wins, and there the one checking most of the component's files). With no config found, a known type checker CI runs on the component's files also counts, also where the run cannot fail (`|| true`, an exit-zero flag; `l2.typechecker_in_ci` then fails, saying so), and for Python so does a pre-commit hook that runs mypy on the component's files (`mypy (a pre-commit hook)`). Not applicable for any other generic-stack component with none declared. |
| `l2.linter_in_ci` | 2 | A CI workflow runs the linter. For Python, a pre-commit hook whose `entry` with its `args` runs a task that lints (`entry: make`, `args: [lint]`) counts when CI runs pre-commit. The pass detail names the credited linter's own command first, then `pre-commit` or `prek` (counted only when a hook runs that linter), then other linters. `astral-sh/ruff-action` runs `ruff <args> <src>` (`check` on `.` by default); a formatter (`ruff format`, `biome format`, `black`, `isort`, `prettier`, `oxfmt`, `dprint`, also with `--check`) lints nothing and is no opaque command; `ruff check --fix-only` fails on fixable violations only and lints nothing; when every `ruff check` CI runs on the component fixes what it can (`--fix`, or `fix = true` in its config, with neither `--no-fix` nor `--exit-non-zero-on-fix`), it still passes, the detail adds `fixable violations never fail it`, and the suppressions finding no longer says stale noqa comments fail CI; `pre-commit install` (and the other set-up subcommands) runs no hook, and `playwright install` is inert. A tool declared in the component's `tools` that no CI command runs fails this check (and `l2.typechecker_in_ci`, `l1.boundaries_in_ci` for those keys), with `<tool> is declared in config for this component, and no CI workflow runs it`, even when CI runs another tool the stack found. Not applicable with no linter. |
| `l2.typechecker_in_ci` | 2 | A CI workflow runs the type checker. For Python, a repository script named for the tool (`run-mypy`, `run_pyright.sh`, also for linters) whose text names it counts as running it. For a TypeScript component, `astro check` (its root, or `--root`) and `nuxt typecheck [dir]` run tsc, and so do `ember-tsc`, `glint` and `tsrx-tsc` (read like tsc: the project `-p` names, else the tsconfig where they run), also through the scripts CI runs; `tsc --noCheck` (or a wrapper's) checks nothing. A `tsup` or `tsdown` build with `--dts` or `dts: true` type-checks its package; one whose `dts.entry` leaves entries out fails, naming them; one without dts checks nothing. Fails, not unknown, when CI runs it only in steps marked `continue-on-error`, or when the only build is a `next build` whose next.config sets `typescript.ignoreBuildErrors` (that build, with `eslint.ignoreDuringBuilds` or on Next 16+, checks nothing). Not applicable with no type checker. |
| `l2.typechecker_strict` | 3 | The type checker's config turns strict mode on for the component. The pass detail reads `the type checker is configured strict (<source>)`, never that it runs strict, and adds `; CI does not run the type checker` or `; whether CI runs the type checker is under Could not tell` when `l2.typechecker_in_ci` fails or is unknown. Only the config is judged: whether CI's run reaches the component is `l2.typechecker_in_ci`'s question. For mypy, strict is `strict = true`, or every flag `--strict` turns on set one by one (`no_implicit_reexport = true` or `implicit_reexport = false` both count; `allow_<x> = false` spellings are not read). For pyright, strict is `typeCheckingMode = "strict"`, followed along `extends` (the config's own value wins); for basedpyright, `"strict"` or `"all"`; for pyrefly, `preset = "strict"` or `"all"`. When the config is not strict, `--strict` where mypy is run also counts, for the files that run reaches: a CI command (including the scripts and task runners it runs), a recipe line of a `make` target CI runs, or a pre-commit mypy hook whose `args` or `entry` pass it. The pass detail then names where, as `the type checker runs in strict mode (<workflow>: <command>)`. Nox sessions are not read for `--strict`. mypy overrides that turn strict on for every file of the component count too (see above). A type checker configured only because CI runs it (no config file) is strict only when that CI run passes `--strict`. A mypy override that relaxes strict for the component's files, or a strict flag switched off in the top-level `[tool.mypy]` / `[mypy]` section (such as `disallow_untyped_defs = false`), turns it off, also when strict comes from `--strict`, and the detail names it. For TypeScript, each root is judged by its nearest `tsconfig.json`, so a package whose own tsconfig does not extend the strict one is judged by its own settings. `compilerOptions` are merged along the `extends` chain, and strict is on only when `strict` is `true` and no strict-family flag (any `strict*` flag, `noImplicitAny`, `noImplicitThis`, `useUnknownInCatchVariables`) is `false` (`alwaysStrict: false` only changes the emitted "use strict" and weakens no type check); the detail names each such flag and the file that sets it. From TypeScript 6.0, a config that never sets `strict` is strict. The version is the lower bound of the nearest `typescript` dependency at or above the component (a pnpm `catalog:` is read from `pnpm-workspace.yaml`; `@typescript/native-preview` counts as 7); an unknown version (`latest`, a tag, `workspace:`) keeps the old default. Two guards: every `extends` base must have been read (one in `node_modules`, a missing file, or one more than 5 hops away might set `strict: false`), and a solution config (`references`, no `strict`) counts only when a referenced project covers the component's files. An `extends` that names a package (`@scope/tsconfig/base.json`, or a bare `@scope/tsconfig`) resolves to the repository's own `package.json` with that `name`, outside `node_modules`: its `exports` entry, else the subpath file (`.json` optional), else for a bare name its `tsconfig` field or `tsconfig.json`. An array `extends` is merged in order. A package not in the repository is not read. When no file the audit read sets `strict` and an `extends` names such a package (installed in `node_modules`), the check is unknown, not failed, because that package may turn strict on; settle it with a [`declared`](configuration.md#declared) entry. A relative `extends` base that is not in the checkout (a generated, git-ignored `.nuxt/tsconfig.json`) is unknown the same way. Except Nuxt 4 and later (the lower bound of the `nuxt` dependency as written): its generated `.nuxt/tsconfig.json` turns strict on, so a config extending it passes, with that reason, unless the repository's own config sets `strict: false` or a strict-family flag off. A few published bases whose current versions set strict (`@tsconfig/strictest`, `@tsconfig/recommended`, `@tsconfig/node<N>`, `@tsconfig/node-lts`, `astro/tsconfigs/strict` and `strictest`, `@sindresorhus/tsconfig`) count as strict when their package is a declared dependency. A tsconfig with `references` that sets no `strict` itself is judged by the referenced projects (one level deep) whose files cover the component: every one must be strict. `ty` has no strict mode, so the check is not applicable for it; Rust's type checking has none to turn off, so `cargo check` passes. Not applicable with no type checker, or when the type checker is only declared in `tools`, because its settings cannot be read. |
| `l2.custom_rules_present` | 3 | The component has project-specific rules: since 0.37 a test CI runs (its `l3.verify_in_ci` passes) that parses the component's source and fails on a finding (Python: `ast.parse`/`ast.walk`, libcst or grimp, with an `assert`; Go: go/parser or go/packages, with `t.Error`/`t.Fatal`), walks files and is named for rules, conventions, structure, architecture, lint, guards, bans, policy or conformance; or one named for imports, boundaries, layers or architecture that reads imports (`ast.Import`, grimp; `Imports`) over folders holding at least half the component's source, which also passes `l1.boundaries_declared` and `l1.boundaries_in_ci`; never one reading fixtures or test data or building files in a temporary directory, an ast-grep rule that can see the component, a Ruff `banned-api` table or `banned-module-level-imports` list that `per-file-ignores` do not switch off for it, a Ruff `flake8-import-conventions` `banned-from` or `banned-aliases` setting whose rule (ICN003, ICN002) `select` turns on and neither `ignore`, `per-file-ignores` nor every CI `ruff check --select` leaves out, an ESLint `no-restricted-syntax` rule with a live entry, an ESLint or Oxlint `no-restricted-imports` rule that bans one of the repository's own modules by a `#` subpath import (package.json `imports`), also as a regex (a ban of relative paths or of a workspace package by name does not count), an ESLint plugin loaded from the repository itself (a relative import or `require`), an ESLint plugin defined in the config itself (a `plugins` entry that is an object with `rules`, or a name bound in the file to one), a Python `repo: local` pygrep hook (also one over every text file whose pattern names a word), an Oxlint `jsPlugins` entry that names a relative path (`./`, `../`; a string or `{name, specifier}`; a package name does not count), a Semgrep config CI runs (Python and generic components), or a ledger entry at rung 1 to 3 that names the component, when CI runs the ratchet; not a suppressions entry nor one that names no tool, and for a ruff, ESLint, ast-grep, golangci-lint or clippy entry only when the audit sees its `rule` on for the component (a ruff code `select` covers and no `ignore` names, an ESLint rule set to `error` or `warn` in the config, an ast-grep rule file with that `id` that sees the component, a golangci-lint linter the config enables, and for depguard a rule whose `files` globs can match a file, a clippy lint a `[lints.clippy]` table sets to `warn`, `deny` or `forbid`, or that a clippy.toml, `.cargo/config.toml` or the config names, with no `allow` and no `-A` in rustflags). An entry of another tool keeps its credit: the audit cannot see that rule either way. A Biome config's `plugins` listing a repo `.grit` file (GritQL) counts, through `extends` (`"//"` or a relative path), when each config in that chain lints some source of the component. A repo checker script CI runs (`python x.py`, `node x.mjs`; also through a script, task runner or `repo: local` pre-commit hook CI runs) counts when its code parses source (Python `ast.parse` or libcst, or an imported JS parser), reads files and exits non-zero on a finding, and the paths CI passes it (else the path literals in it) hold the component's files of that language; a Python script that walks the tree, matches regular expressions over what it reads and exits non-zero on a finding counts the same way for the files of the code extensions it names (`rglob("*.rs")`), for any stack; its name never counts. |
| `l2.ratchet_in_ci` | 3 | A CI workflow runs `.slop-dr/bin/check.py`, and at least one entry in `checks` covers this component: its `cwd` is the repo root, the component's root, or a directory above or below it; its `paths`, when given, match a file the component owns; and its tool can see the component. A tool that belongs to a stack (Ruff, ESLint, mypy) covers only components of that stack, and a Go tool's entry whose `cwd` sits above the component's own `go.mod` does not cover it (`./...` stops there); an ast-grep entry covers a component only when a rule can see it; an entry for a tool no stack adapter lists, such as a custom checker script, counts only when it declares `paths`, unless its `format` names the tool (an entry renamed per module, `golangci-lint-tools` with format `golangci`, is golangci-lint's). It fails for every component, saying why, when check.py would fail on every run: a check entry without a string `tool`, `format`, `command` or `cwd`, or an ast-grep entry with no `sgconfig.yml` at or above its `cwd` that lists `.slop-dr/rules`. |

A component that holds no code of its own (only symbolic links into another component, plus at most a `setup.py`) gets `not applicable` for its code checks, with the detail "the component holds no files of its own (only symlinks)".

**Semgrep rules CI runs.** A CI command running `semgrep` names its rule files with
`--config`, `-c`, or `-f`: a file, or a directory of `.yml` and `.yaml` files, read from the
step's working directory, then the repo root. With none, `.semgrep.yml`, `.semgrep.yaml`, or
`.semgrep/` is read. A rule file counts for a component when one of its rules can scan one of
the component's files, by its `languages` and its `paths` `include` and `exclude`.

**When an ast-grep rule can see a component.** Each rule file's `language:` and optional
`files:` are read. The rule counts for a component only when the component owns a file in that
language and, when `files:` is given, a file one of its globs matches. A Python rule does not
credit a Swift component. No rule counts unless an `sgconfig.yml` (or `sgconfig.yaml`) in the
repository lists `.slop-dr/rules` in its `ruleDirs`, because `ast-grep scan` runs no rule
without one, and a rule with `severity: off` reports nothing, so it never counts. For a generic component, a CI run of
ast-grep (the ratchet's included) is its linter only when such a rule, or an `sgconfig.yml` in the
component's own folder, sees it.

**Tools the audit cannot detect.** Beyond Rust, Go, Maven or Gradle checkstyle, and lintr, the
generic stack cannot see a compiler, detekt, and the like. Declare them in the
component's [`tools`](configuration.md#tools) key. A declared tool counts as configured, and
the audit then looks for its command in CI.

### Tools each stack reads

| Stack | Linters | Type checkers | In CI, also credited through |
|---|---|---|---|
| `python` | Ruff, flake8 (`.flake8`, `[flake8]` in `setup.cfg` or `tox.ini`, or `[tool.flake8]` in `pyproject.toml` for Flake8-pyproject; in CI `flake8` or `flake8p`), pylint | mypy, pyright, basedpyright (`basedpyrightconfig.json` or `[tool.basedpyright]`), `ty` (`[tool.ty]` or `ty.toml`; CI token `ty check`), pyrefly (`pyrefly.toml` or `[tool.pyrefly]`) | `make` targets, `tox`, the `nox` sessions that run the tool, and pre-commit hooks that reach the component (above) |
| `typescript` | ESLint, Oxlint (`.oxlintrc.json`, `.oxlintrc.jsonc`, `oxlint.config.ts`, `oxlint.config.mts`, `oxlintrc.json`, the `lint` block of a vite-plus `vite.config.*`, or `oxlint`, `vp lint`, or `vp check` in a package script), Biome, xo (`xo.config.js`, `.cjs`, `.mjs`, or `.ts`, `.xo-config`, `.xo-config.json`, `.js`, or `.cjs`, or an `"xo"` key in `package.json`; `xo` in CI or a package script runs it), deno lint (a `lint` section in `deno.json` or `deno.jsonc` at or above the component, or `deno lint` in CI or a package script whose paths, else its working directory, reach the component) | `tsc` (a `tsconfig.json`); in CI, `vue-tsc`, `ngc`, and `svelte-check` also count as running it | package scripts, Nx, turbo, and npm-run-all targets |
| `go` | golangci-lint (`.golangci.yml`, `.yaml`, `.toml` or `.json`, v1 or v2, at or above the root; a config that enables no linter, or whose `linters.exclusions.paths` (v1 `issues.exclude-dirs`, `exclude-files`, `run.skip-dirs`, `skip-files`) leave out every Go file of the component, is none, and so is one in a repo whose CI the audit read when no CI command, recipe, script or hook file names golangci-lint (an install line such as `go install <golangci-lint package>@v2` runs nothing): its rules count for nothing and the linter CI runs is named. A config only a local recipe runs (a `make lint` in a repo whose CI never runs make; CI commands are followed into the scripts, make, just and package scripts they run) stays configured, but gets a "configured but no CI workflow runs it" finding, its ban list still counts for `l1.banned_api_list` but its custom rules are not credited (`l2.custom_rules_present` is unknown: only the local run enforces them, as for a Rust list only a local runner denies), its nolintlint is not listed as enforced, and the finding says when the config is in v1 format while the repo names golangci-lint v2, which cannot load it, or names no version at all, so that an install today gets v2); `go vet` and staticcheck run in CI | the Go compiler (`go build`), for a component with `.go` files and a `go.mod`; no strict mode | `golangci-lint run`, `go tool golangci-lint run`, `go run <golangci-lint package> run`, `golangci/golangci-lint-action` (for the components under its `with: working-directory`), an in-repo program `go run` is handed the golangci-lint package in an environment variable; `go build`, `go vet`, or `go test` runs the type checker. depguard `deny` (scoped by its `files`: globs on the absolute path, so a relative glob such as `internal/api/*.go` matches no file, as in golangci-lint 2.16; `${base-path}/x/*.go` from the config's folder) and forbidigo `forbid` are the banned-API list, a depguard `deny` of the module's own packages a boundary (with depguard switched off, `l1.boundaries_declared` fails and says so; with that rule's every `files` glob a relative one that matches no file, it stays not applicable and its detail names the glob), and so is an import-rule `_test.go` (0.35; with neither, the boundary checks are not applicable and say so; the banned-API fail and its remedy name forbidigo and depguard), and those with gocritic ruleguard rules and module plugins the custom rules. Since 0.36 those rules count only for a component a golangci-lint run CI makes lints, when CI runs one: a command lints the Go module where it runs (`./...` stops at a nested `go.mod`), the action its `working-directory`'s module; a nested module no run enters earns no rule credit: those checks are unknown, since a run the audit cannot read may still lint it (the linter is still configured). A config a CI command, recipe or script downloads (`curl`/`wget` naming a remote golangci config URL, or writing `-o .golangci.yml`), with golangci-lint run, makes golangci-lint the configured linter, and its banned-API, custom-rule and boundary checks unknown (the config is not in the repository), never fail. `go run <module>/cmd/<tool>@<version>` runs that tool (`staticcheck`, `golangci-lint`, `gotestsum`). A `generic` component with Go code and a `go.mod` is read the same way |
| `rust` | clippy: a `clippy.toml` or `.clippy.toml`, or a `[lints.clippy]` or `[workspace.lints.clippy]` table in a `Cargo.toml`, at or above the component or in a crate it owns; else `cargo clippy` (or a clippy action) CI runs on the component's crates. rustfmt is a formatter, never the linter | the Rust compiler (`cargo check`), for a component with `.rs` files a crate builds (its targets: `src/`, `tests/`, `benches/`, `examples/`, `build.rs`, a target's `path`); `.rs` files no crate builds have none (fail). Strict means warnings are errors: `-D warnings` (or `-Dwarnings`, `--deny warnings`) after a CI `cargo clippy --` that reaches the component, `RUSTFLAGS` with it in the command or its workflow, `rustflags` with it in a `.cargo/config.toml` at or above a crate, or `#![deny(warnings)]` in a crate root; since 0.43 also cargo's own switch, `CARGO_BUILD_WARNINGS=deny` on a CI cargo step that reaches the crate (in the command or its workflow's environment) or `[build] warnings = "deny"` in that `.cargo/config.toml`. With none of these, strict is unknown, not fail, when CI runs the workspace's own `cargo xtask` (its Rust source is not read) or when a CI command the audit cannot read (a shell function wrapping cargo) visibly passes `-D warnings` or `CARGO_BUILD_WARNINGS=deny`. The same switch makes a clippy `disallowed-*` list gate (`l1.banned_api_list`, `l2.custom_rules_present`) | `cargo check`, `cargo build`, `cargo test`, `cargo clippy`, `cargo nextest run`, `cargo insta test`, `cross`, `cargo hack`, and a Tauri CLI build (`tauri build`, `npm run tauri build`, `cargo tauri build`; it compiles the crate of the `tauri.conf.json` under where it runs) run the type checker on the crates they select (package and target flags, above). A workflow run only on tags, by hand or on a schedule gates no change; when only such a workflow lints or compiles the component, the in-CI fail names it. The banned-API list: a non-empty `disallowed-methods`, `-types` or `-macros` in the crate's nearest `clippy.toml`, only while it fails a build: the `clippy::disallowed_*` lints warn by default, so a deny or forbid level (in `[lints.clippy]`, a crate-root `#![deny(...)]`, or `.cargo/config.toml` rustflags) or `-D warnings` on a CI clippy run that reaches the component is needed (else the fail says so); and cargo-deny's `[bans] deny` list in the `deny.toml` a CI `cargo deny check` (all checks, or `bans`) reads, run at or above the crate. Custom rules: that disallowed list, dylint libraries (`[workspace.metadata.dylint]`, `dylint.toml`, a `dylint_linting` crate) with `cargo dylint` in CI, ast-grep and Semgrep rules, and failing `rg`/`grep` searches. Boundaries are not read (a crate reaches only the crates its `Cargo.toml` names). A `generic` component with Rust a crate builds is read the same way |
| `generic` | checkstyle (`maven-checkstyle-plugin` in a `pom.xml`, or the Gradle `checkstyle` plugin), lintr (a `.lintr` at or above the root or anywhere in the component), shellcheck (its published `shellcheck-py` or `koalaman/shellcheck-precommit` pre-commit hook, for a component with `.sh` or `.bash` files; CI running `pre-commit` or `prek` runs it; or CI running `shellcheck` for a component with no other language's source files), ast-grep | any only when declared | checkstyle runs through `mvn` with `checkstyle:check` or a phase at or after the one its `check` goal is bound to (default `verify`), unless `-Dcheckstyle.skip`, or through `gradle` with `check`, `build`, `checkstyleMain`, or `checkstyleTest` |

An Oxlint config counts for a component unless its `ignorePatterns` (gitignore-style globs
rooted at the config's folder) leave out every source file of the component, even when a package script
runs `oxlint` over the whole repo; the nearest
Oxlint config at or above the root is the one read, and the rules of every Oxlint config found
there count toward banned-API and custom-rule checks.

A `vite.config.ts` (or `.js`, `.mts`, `.mjs`, `.cts`, `.cjs`) that imports `vite-plus` and has
a `lint: { ... }` block (or `lint: name`, a `const name = {...}` in the file or imported from a repo module; a config that is only `export { default } from "..."` is followed to that module) is an Oxlint config for the files below it. Only that block is read:
its `ignorePatterns` and `jsPlugins` count, the `fmt` block's ignores do not. `vp lint` and
`vp check` count as running Oxlint, in package scripts and in CI.
An Oxlint config's imports and re-exports (default or named) of a workspace package by name (`import base from
"@repo/oxlint-config"`) or a relative path are read too, followed on up to 20 modules, their globs as if written
in the importing config, and a `jsPlugins` entry naming a workspace package, or a `specifier` built from a
relative path (`new URL("./plugins/x.mjs", import.meta.url)`), is the repo's own rules. A plugin's
`<plugin>/restricted-syntax` rule counts like `no-restricted-syntax`. For Rust, a non-empty
`disallowed-methods`, `disallowed-types` or `disallowed-macros` in `clippy.toml` (read as TOML, comments anywhere) counts for both
`l1.banned_api_list` and `l2.custom_rules_present` while a build fails on it (the `rust` row above), unless a crate the component holds has `#![allow(warnings)]`,
`#![allow(clippy::all)]` or `#![allow(clippy::style)]` in `src/lib.rs` or `src/main.rs` (those lints are off there),
or a `Cargo.toml` at or above it sets `[lints]` or `[workspace.lints]` clippy `style = "allow"`, `all = "allow"` with
no `style` level, or rust `warnings = "allow"`, and does not set a `disallowed_*` lint back on. A stock clippy lint set to deny (`[lints.clippy] unwrap_used = "deny"`, `expect_used`, `print_stdout`) counts for neither: it is clippy's own rule with a fixed meaning, not a list the project wrote, as ESLint's `no-eval` is not; to ratchet such a ban, list the methods in `disallowed-methods` or write an ast-grep rule. For any `generic` or `rust` component with code other than shell scripts, a CI command (or a line of a script CI runs) that searches it with `rg` or `grep` and fails on a match (`! rg PATTERN PATHS`, `rg ... && exit 1`, or `if rg ...` then `exit 1`) counts for both too: its paths, else its working directory, must reach the component.

**The ESLint config chain.** The nearest ESLint config at or above the component is read
together with every ESLint config file (a file name holding `eslint`) it extends or imports by
a relative path, or imports by a workspace package name holding `eslint` (not a plugin or rules
package), followed on. A legacy `.eslintrc*` or `eslintConfig` without `root: true` also takes in
the next config up, as ESLint's cascade does. Flat configs do not cascade. Rules anywhere in
that chain count for the banned-API, custom-rule, and boundary checks. A workspace config package is
read also when `exclude` leaves it out of every component.

**ESLint ignores.** When the nearest ESLint config ignores every source file of a component
root, that root has no ESLint linter. When that holds for every root, none of that config's
rules, custom rules, or boundaries count for the component either. A flat config's global
ignores are read: an object holding only `ignores` (and `name`) or a `globalIgnores([...])` call, also in configs it imports,
relative to the config's folder. An `ignores` in a block with other keys applies to that block
only, and is not read. A legacy config's `ignorePatterns` are read up the cascade, and
`.eslintignore` at the root, gitignore-style. A `!` pattern un-ignores. An ignore list that is
not written out as strings (a variable, a spread) cannot be read and ignores nothing. The fail
detail of `l2.linter_configured` reads `ESLint is configured, but its ignores cover every source file of this component`. A root whose every source is ignored does not veto the component's other roots that ESLint lints. ESLint run in CI with no ESLint config at or above a component lints none of it (ESLint lints only files below its config's folder), unless the command passes `--config` or CI runs another linter.

**Live restricted rules.** A `no-restricted-syntax`, `-imports`, `-globals`, or `-properties`
rule, in any plugin's form (`@typescript-eslint/`, `n/`, or a `-x` variant), counts only when
its severity is not `off` or `0` and it has at least one live entry after comments are
stripped. An entry is a string, or an object or array holding a string value. A name or a
spread the audit cannot read is taken as live. A severity alone (`"error"`) sets no entry.
eslint-plugin-n's `n/no-restricted-import` and `n/no-restricted-require` do not count as a
banned-API list. Since 0.36, a `restricted-syntax` rule (ESLint or Oxlint) counts as one only when a selector
names an API: the node it reports (its last part, after the last combinator; `:not(...)` and `:has(...)` left
out) has an attribute naming a callee, member, property, identifier or import source
(`CallExpression[callee.name='fetch']`, `MemberExpression[object.name='process'][property.name='env']`,
`ImportDeclaration[source.value='x']`). A selector that names only a node type or syntax form (`ForInStatement`,
`TSEnumDeclaration`, `WithStatement`, `*`, `Program`), or the shape of a named call's argument
(`CallExpression[callee.object.name='x'] > ObjectExpression`), bans no API and counts only as a custom rule. A
selector the audit cannot read (a name, a spread of anything but an array literal in the same file, a template)
leaves `l1.banned_api_list` unknown when nothing else passes it.

**Restricted imports as a boundary.** A `no-restricted-imports`,
`@typescript-eslint/no-restricted-imports`, or `n/no-restricted-import` rule counts for `l1.boundaries_declared` when it
sits in a config block whose `files` names a directory, and it forbids an in-repo package or
directory outside that directory. The target can be a relative path, a workspace package name
or name glob, or the literal tail of a path glob (`**/core/**`). It counts for the components
with files in that directory. `files` globs in an extended file are read relative to the
config that extends it, as ESLint does. The rule is read from ESLint and from Oxlint configs;
for Oxlint, `oxlint`, `vp lint`, and `vp check` then count as running the boundary tool in CI.
A ban with no directory scope, a ban of a third-party module, or a ban of a path inside the
scoped directory (the package's own entry point, say) stays a banned-API entry only. So does a core `no-restricted-imports` `paths` entry (or bare string) naming a relative path: it bans one folder's index (a barrel), and the modules under it stay importable.

A Biome config counts for a component only when its file filters leave in at least one of the
component's source files below the config. Both the `files` and the `linter` sections are read.
In Biome 2, `includes` patterns are read in order: `!` and `!!` exclude, the last pattern that
matches wins, and a pattern that matches a folder decides everything in it. `*` stays within
one path segment and `**` matches whole segments. In Biome 1, `include` and `ignore` are read
with `**/` in front of every glob, and `*` crosses `/`. Globs are relative to the config's
folder.

0.33: Biome whose linter is off is no linter. `linter.enabled: false` in the nearest Biome config, or in
a config it `extends` (its own value first, then the last extended config that sets one), means Biome
only formats there: `l2.linter_configured` does not count it, its rules, bans and plugins are not read,
and `biome ci` or `biome check` (a `format:check` script, say) is not a lint step for `l2.linter_in_ci`.
An override that sets `linter.enabled: true` for some files keeps Biome a linter. An extended config
outside the checkout is not read.
0.36: Biome's banned-API and custom rules (a `noRestrictedImports` ban, `useFilenamingConvention`, GritQL plugins; a boundary stays declared) count only where a Biome lint run reaches: when the audit reads Biome runs (package scripts at or above the component or in its packages, CI commands) and no `biome lint`, `biome check` or `biome ci` run holds a file of the component, they count for nothing; `biome format` alone lints nothing.

A component whose stack has no adapter gets only `l1.suppressions_ratcheted`,
`l2.ratchet_in_ci`, and the layer 3 checks, and the audit warns about it.

## Layer 3: verification, all kinds

| Check | Rung | Passes when |
|---|---|---|
| `l3.kind_set` | 1 | The component's `kind` is not `unclassified`. For an honest kind (below), the detail reads `component kind '<kind>' is set (no verification adapter for kind '<kind>' yet)`. |
| `l3.verify_skill_present` | 1 | `.claude/skills/verify-<component>/SKILL.md` exists and git can commit it. A skill in a git-ignored folder fails, with a warning. |
| `l3.doctor_command` | 1 | `commands.doctor` is set. |
| `l3.maps_wellformed` | 1 | The skill's `references/` folder has at least one map file, and every map file has frontmatter with a `paths` list, the kind's required headings in order, and at least one entry under the first heading. |
| `l3.verify_in_ci` | 2 | (A `ui` or `agent-pipeline` component that fails while CI runs its test suite says so: `; CI does run this component's test suite (<gate>), which a <kind> component's layer 3 counts only through verify.py`.) A CI workflow runs `.slop-dr/bin/verify.py`, and the component registers something for it to run: `commands.verify`; for an agent pipeline both `commands.index` and `commands.replay`; for an `api`, `cli`, or `data-model` component also `commands.drift`, `commands.migrate`, or a `verify.snapshots` entry, and for a `cli` `verify.cases_dir` with `commands.cli`. For a component whose kind has no verification adapter (`unclassified`, and the honest kinds below), and for an `api`, `cli`, or `data-model` component, it also passes when a counted CI job already runs a test runner for the component's language that reaches its files: `cargo test`, `go test`, `pytest`, `python -m unittest`, `npm test`, `npm run test`, `yarn test`, `pnpm test`, `vitest`, `jest`, `node --test` (also under `c8` or `nyc`), `bun test`, `playwright test` (only for a component with test files under its config's `testDir`), `tap`, Django's `manage.py test`, `django-admin test` and `python -m django test`, `mvn test`, `gradle test` (`go test` only for a component with `_test.go` files; a job that checks out another repository at the workspace root, and a step whose `working-directory` is outside the checkout, reach nothing), including through the package scripts that Nx, turbo, npm-run-all, and nested `npm run` reach, and the task runners the audit follows (poe tasks among them, and npm's own `node . <command>`). A `vitest` run whose config lists plain-string `projects: [...]` reaches only those projects. A component whose JavaScript or TypeScript test files assert only `expect(true).toBe(true)` (a placeholder; setup files that declare no test are skipped) has no suite for its JavaScript runners. A `pytest` run given paths reaches the `test_*.py` / `*_test.py` files under them: when the runs reach only part of the component's test files, a workflow whose every push and pull request trigger has a `paths:` filter does not count, and an unfiltered one passes with `, <n> of <m> test files` after the runner. A runner found in a script or task a CI step runs, not in the step itself, is named with `, run by a script or task a CI step runs` after it. A `node --test` run in the component's folder whose every path names nothing in the checkout (`tsc && node --test dist/test/*.test.js`: files a build writes) may run the component's tests, which the audit cannot map back to their sources: unknown, not a fail. Not applicable, with the detail `the component has no test files`, for an `unclassified`, honest-kind, `api`, `cli`, or `data-model` component that has JavaScript or TypeScript sources and no file named as a test (`*.test.*`, `*.spec.*`, `*.e2e.*`, `*.cy.*`, `*.test-d.*`, `*.tests.*`, a file named `tests.*`, or a file under `__tests__/`, `test/`, `tests/`, `e2e/`, `spec/`, or `specs/`; a benchmark `*.bench.*` file is no test file, even in a `tests/` folder), unless it passes through `verify.py`. Python is not judged this way, because its tests often live outside the package. A `ui` or `agent-pipeline` component needs its adapter's verification, or a test suite registered as `commands.verify`. An `api`, `cli`, or `data-model` component keeps its own test suite in CI as a pass, because its adapter adds contract, snapshot, case, and migration checks on top of the repo's tests rather than replacing them. |
| `l3.maps_cover_paths` | 3 | Every source file of the component is matched by a well-formed map's `paths`. Only files matching the stack's source globs count, never a test file; for the `generic` stack, whose globs take every file, never a dotfile, a file under `docs/`, a README, licence or changelog, a lockfile, or a markdown, text, TOML, YAML, JSON, INI or CFG file. Files matched by `verify.coverage_exclude` are left out (the detail states how many). The detail gives the count (`<m> of <n>`) and names up to five unmatched files. |

A component of kind `native-app` or `library` is honest about what it is, and no
verification adapter exists for those kinds yet. `l3.kind_set` passes. Its verify-skill checks
(`l3.verify_skill_present`, `l3.doctor_command`, and the map checks) are not applicable, with the
detail `no verification adapter for kind '<kind>' yet`. `l3.verify_in_ci` is still scored, by
the test gate, as for `unclassified`. Its fail reads `no CI workflow for this component runs its
test suite`, with the remedy `Run this component's test suite in a CI workflow.` When
`l3.kind_set` (passed) and `l3.verify_in_ci` are a component's only scored layer 3 checks, its Layer 3 cell in the
Guardrails table reads `tests run in CI`, `tests not run in CI`, or `tests in CI: could not
tell`, not a count and a level. Its Next steps line reads `- <component> layer 3:
l3.verify_in_ci (tests not run in CI)`. The level itself is still counted: `levels.json` and
`audit.json` hold `2 of 2` (level 3) when the tests run in CI, else `1 of 2` (level 1).
`## Since the last audit` shows the cell as the Guardrails table does, and `slopdr garden`
shows the new cell after the arrow. When the test gate makes `l3.verify_in_ci` not applicable
(a JavaScript or TypeScript component with no test files), `l3.kind_set` is not applicable too,
so the layer has no level and shows `-`: a set kind alone is not a verified layer. Only
`unclassified` fails `l3.kind_set`.

## Layer 3: `ui` components

| Check | Rung | Passes when |
|---|---|---|
| `l3.ui_driver_present` | 1 | The verification skill contains a driver (`control.mjs`, `control.js`, `control.ts`, or `control.py`). |
| `l3.ui_proof_bar` | 1 | The skill's `SKILL.md` has a `## Proof bar` section. |
| `l3.ui_verify_command` | 2 | `commands.verify` is set. |
| `l3.ui_verify_e2e` | 3 | `verify.e2e` is `true`: the team declares that `commands.verify` is an end-to-end suite that drives the app. A stand-in such as unit tests or a type check stops at level 2. |

## Layer 3: `agent-pipeline` components

These are graded from the committed case index (`.slop-dr/verify/<component>/cases.json`) and
the measurements file (`measured.json`). A "structural" case is one with an expected outcome per
criterion; a case graded only by a model is reported and never counts.

| Check | Rung | Passes when |
|---|---|---|
| `l3.ap_run_command` | 1 | `commands.run` is set. |
| `l3.ap_index_present` | 1 | The committed case index exists and is valid. Every check below is not applicable without it. |
| `l3.ap_structural_gate` | 1 | At least one structural case has expected outcomes. |
| `l3.ap_replay_command` | 2 | `commands.replay` is set. |
| `l3.ap_criteria_covered` | 2 | Every criterion in the pack has a structural case where it is met and one where it is not met. |
| `l3.ap_bad_input_cases` | 2 | Every tag in `verify.required_tags` has a structural case. |
| `l3.ap_models_pinned` | 2 | The index's `settings.models` is a non-empty list and every name in it looks pinned. This is a name heuristic: a name is pinned when it holds a date stamp (`2024-06-01`, or eight digits such as `20240601` that parse as a date) or a version after `@` or `:` that starts with a digit, optionally after `v` (`name@2`, `name:2024-06`), and does not contain `latest`. The fail detail names up to five names with no date or snapshot version. Not applicable when `settings.models` is exactly `[]` (`the index declares no model calls`); a missing key fails. |
| `l3.ap_cases_versioned` | 2 | The pack has a version that is not empty or `unversioned`, no structural case has `pack_version` `unversioned`, and every case's `pack_version` equals the pack's current version. The detail says which: `the criteria pack has no version`, the count of structural cases at `unversioned`, and the ids of the other cases at another version. |
| `l3.ap_levels` | 2 | There are structural cases at both levels: a single agent and the whole pipeline. |
| `l3.ap_data_separated` | 2 | No committed case has origin `real`, and `verify.local_cases_dir` does not point at files the repo lists. Not applicable when the component is not sensitive. |
| `l3.ap_stable` | 3 | `measured.json` shows no unstable case over at least 3 live runs. |
| `l3.ap_replay_agrees` | 3 | `measured.json` shows replay agreeing with live runs on every case. |
| `l3.ap_sabotage_caught` | 3 | At least one sabotage mutation is recorded and every recorded one was caught. |

## Layer 3: `api`, `cli`, and `data-model` components

These three adapters read the component's config, its owned files, and
`.slop-dr/verify/<component>/measured.json`; they start no process. A signal in a file counts only
as a file name, or in import or call position in a test file: a comment, a string, a README, or a
lockfile counts for nothing. A path you set in `verify` (`contract`, `contract_tests`,
`property_tests`) is checked against every file git lists, so it may sit outside the component's
`paths`; one git does not list fails, and the detail names it. "Unknown" below means the scan of
the component's test files is incomplete (see [could not tell](#could-not-tell)); each such check
can be settled with a [`declared`](#declared) entry. Each detail names at most 10 files, cases,
or operations, then `and <n> more`.

Every kind here has two measured checks, graded from `measured.json`, which
[`verify.py measure`](verification.md#stability-and-sabotage-for-every-kind) and
`verify.py record-sabotage` write:

| Check | Rung | Passes when | Otherwise |
|---|---|---|---|
| `l3.api_stable`, `l3.cli_stable`, `l3.dm_stable` | 3 | `stability` shows at least 3 runs and no unstable step (for a `cli`, no unstable step or case). | Fails when a step changed status between runs (the detail names them), with fewer than 3 runs, or when `measured.json` is missing, not listed by git, or malformed. Never unknown or not applicable. |
| `l3.api_sabotage_caught`, `l3.cli_sabotage_caught`, `l3.dm_sabotage_caught` | 3 | At least one sabotage mutation is recorded and every one was caught. | Fails when one was missed (the detail names it), none is recorded, or `measured.json` is missing or malformed. Never unknown or not applicable. |

### `api`

| Check | Rung | Passes when | Otherwise |
|---|---|---|---|
| `l3.api_contract_present` | 2 | `verify.contract` names a file or folder git lists, or an owned file is a contract: an OpenAPI or Swagger document (by name, or an `openapi:` / `swagger:` key with a version), GraphQL SDL (a `.graphql` file with type definitions, not only queries), protobuf, or a JSON Schema (`*.schema.json`, or a `$schema` that names json-schema.org); next to an OpenAPI document a JSON Schema is not the contract. With none of its own, a contract elsewhere in the repo (never one inside another component's paths) counts when at least half of its paths have a route folder among the component's files (their first two fixed segments as consecutive folders). | Unknown when nothing is found and some owned test files are unscanned; else fails, naming contracts elsewhere that did not match. Not applicable, with the three checks below, when no contract is found or set and the component's Python or JavaScript code serves HTTP with the standard library (`http.server`, `wsgiref`, `socketserver`, Node's `http`) and imports no web framework (FastAPI, Flask, Django, Starlette, Express, NestJS and others): no framework can generate its contract, and the scaffold forbids writing one by hand; set `verify.contract` to have a committed one read. While it does not pass otherwise, the three checks below fail too (unknown with it, except drift), with a remedy naming `verify.contract`. |
| `l3.api_contract_drift` | 2 | `commands.drift` is set and names nothing missing (an in-repo script or Python file git lists, a package script that exists), or a `verify.snapshots` entry's `file` is one of the contract files, or one CI job regenerates the contract (a generate step, or one naming its file) and then runs `git diff --exit-code` or `--quiet` over it, a folder above it, or the whole tree, where a difference fails the job (bare, before `|| exit 1`, or in an `if` whose difference branch exits non-zero; not before `|| true`). | Fails, naming a contract compare script (such as `verify-openapi.sh`) when no CI job runs it. |
| `l3.api_contract_tests` | 2 | `verify.contract_tests` lists paths git lists, or an owned test file imports or calls a contract validator (schemathesis, openapi-core, openapi-spec-validator, `jsonschema.validate`, Pact, ajv, jest-openapi, chai-openapi-response-validator, Dredd) against this component's contract: a string in it names a contract file, its schema comes from the app (schemathesis' `from_asgi`, `from_wsgi`, `from_app`, `from_fixture`), or it is a Pact test. | Unknown when nothing is found and the scan is incomplete; else fails. |
| `l3.api_contract_complete` | 3 | Every operation of every OpenAPI contract has a success response (a 2xx with a schema, a 204 or 205, or any 2xx on `HEAD`) and an error response (4xx, 5xx, or `default`). Internal `$ref`s are followed. | Fails, naming the operations missing one (prefixed with the file when there are several), or a document that declares no operations. Unknown when no gap was found but some contract cannot be read: JSON Schema only, flow-style YAML, an anchor or alias, or an external or dangling `$ref`. Not applicable when every contract is GraphQL or protobuf, which are typed by construction. |

When several OpenAPI files are found and none is declared, all are read, so an old copy can
fail completeness: set `verify.contract` to the one that counts.

### `cli`

| Check | Rung | Passes when | Otherwise |
|---|---|---|---|
| `l3.cli_runs_present` | 1 | `verify.cases_dir` holds at least one valid case, or an owned test file pins a run: a snapshot library (syrupy, pytest-snapshot, snapshottest, pytest-regressions, approvaltests, `toMatchSnapshot` and its kin, tap's `matchSnapshot`), a `CliRunner`, a snapshot file (`__snapshots__/`, `tap-snapshots/`, `*.snap`, `*.trycmd`, `*.txtar`, `*.bats`), or a Python test that runs the CLI (`main([...])`, a `run_*cli` harness, `invoke`, a subprocess) and compares captured output (`out`, `stdout`, `output`) for equality; since 0.36 a run that only asks for the version (`--version`, `-V`, `version`) pins nothing. The adapters scan the files the audit assigns the component, not every path its globs match. A pytest fixture parameter such as `snapshot` counts only when a Python manifest in the test's folder or above declares its library. | Unknown when neither is found and the scan is incomplete; else fails. Never not applicable. In Rust tests, assert_cmd's `.assert()` with `.stdout(..)`/`.stderr(..)`, or trycmd's `TestCases`, pins a run, and so does the built binary (`env!("CARGO_BIN_EXE_<name>")`, `cargo_bin`) with an `assert_eq!` on its stdout or stderr. In Go tests, cobra's `Execute` (or `exec.Command` of a binary the test builds) with captured output compared exactly or with a golden file pins a run; `ParseFlags` alone does not, and a Go test that runs nothing is read (so the check can fail). |
| `l3.cli_interface_snapshot` | 2 | A `verify.snapshots` entry exists, or `commands.drift` is set, or an owned snapshot test asks the CLI for help (`--help`, `-h`, or `help <command>` as call arguments) or has at least two snapshots named for one command's help or usage (a committed help snapshot suite). In Python the help output must be stored: a snapshot library or fixture, or a test that asks for help and compares the captured output for equality (a `CliRunner` alone, or `startswith`/`in` checks, do not count), and the help of a command the test file defines itself does not count. | Fails. In Rust tests, a `"--help"` or `"-h"` beside an insta, expect_test (`expect_file!`) or snapbox snapshot counts, and so does a trycmd `.toml` case (named by a `TestCases` glob) whose `args` hold `--help` or `-h` and whose stdout is stored (a non-empty `.stdout` beside it, or `stdout =`). |
| `l3.cli_cases_valid` | 2 | Every `*.json` directly in `verify.cases_dir` passes the runner's own case rules, and each `stdout` or `stderr` golden file it names is listed by git. | Fails, naming the bad cases and the first problem of each (key names, never values), or when the folder holds no case file. Not applicable when `verify.cases_dir` is not set. |
| `l3.cli_error_cases` | 3 | A valid case expects a non-zero `exit`, or an owned test file asserts a non-zero exit: `pytest.raises(SystemExit)` or `self.assertRaises(SystemExit)` around no `--help` or `--version`, or `exit_code`, `returncode`, `exitcode`, `rc`, `ret`, `excinfo.value.code`, `cm.exception.code`, a CLI invocation's result or a name assigned from one compared with a non-zero number (or `!= 0`); `exitCode` or `exit_code` in JavaScript, also in an assertion call (`t.equal(process.exitCode, 1)`); a testscript `! exec` line in a `.txtar` file; a call passing a non-zero number to a keyword ending in `exit_code`, `exitcode`, `returncode` or `exit_status` (a harness's `expect_exit_code=2`). | Unknown when neither is found and the scan is incomplete; else fails. In Rust tests, assert_cmd's `.failure()` or `.code(<non-zero>)`, or a negated `status.success()`, counts, and so does a trycmd case with a non-zero `status.code` (or `status = "failed"`, `? 2` in a `.trycmd` file, or a `.fail(glob)` case); in Go, `ExitCode()` compared with a non-zero number, or a keyed table row setting a field the test compares as an exit value to a non-zero code (`wantCode: 2` beside `code != tt.wantCode`); a Go test that compares an exit value with no such row (positional rows) leaves the check unknown. |

### `data-model`

The schema's path, when the audit cannot find it, goes in `verify.contract`.

| Check | Rung | Passes when | Otherwise |
|---|---|---|---|
| `l3.dm_schema_found` | 1 | `verify.contract` names a file or folder git lists, or an owned file is a migration (Django `migrations/0*.py`, Alembic `versions/*.py` beside an `alembic.ini`, `prisma/migrations/`, Drizzle's output folder, digit-led JavaScript or TypeScript files under `migration/` or `migrations/`, Flyway `V<n>__*.sql`, paired `*.up.sql` and `*.down.sql`, `.sql` under a `migration/` or `migrations/` folder, a TypeORM `MigrationInterface` class in a folder whose name holds `migration`, Rails `db/migrate/`) or a schema (Prisma, Avro, GraphQL SDL, protobuf, JSON Schema). | Unknown when nothing is found and the scan is incomplete; else fails. Never not applicable. |
| `l3.dm_drift` | 2 | `commands.drift` is set (a models-against-migrations check such as `makemigrations --check`, `alembic check`, `prisma migrate diff --exit-code`, `drizzle-kit check`), or a `verify.snapshots` entry's `file` is one of the schema files (for hand-written `.sql` migrations with no migration tool, also any committed `.sql` file, or a snapshot whose command runs through the scratch-database wrapper: the schema dump the scaffold has you commit), or a CI job runs such a check (`makemigrations --check`, `alembic check`, `prisma migrate diff --exit-code`, `flask db check`, `drizzle-kit check`), or runs a migration generator and then `git diff --exit-code` or `--quiet` in the same job. | Not applicable when a schema is found with no migration and `verify.contract` is not set; else fails (with no schema found, the remedy names `verify.contract`; for hand-written `.sql` migrations with no migration tool in the repo, no `schema.prisma` or `drizzle.config.*`, the remedy is a `verify.snapshots` entry pinning a dump of the schema they build). |
| `l3.dm_migrations_apply` | 2 | `commands.migrate` is set: a command that applies every migration, in order, to a scratch database it creates; or a CI job with a database of its own (`services:`, or `docker compose up`) applies them (`manage.py migrate`, `alembic upgrade`, `flask db upgrade`, `superset db upgrade`, `prisma migrate deploy` or `dev`, `migration:run`). | Not applicable under the same condition as `l3.dm_drift`; unknown for hand-written `.sql` migrations with no migration tool (a test or script CI runs may apply them, which the audit cannot see); else fails, naming the migrations found. |
| `l3.dm_property_tests` | 3 | `verify.property_tests` lists paths git lists, or an owned test file uses Hypothesis (`@given`) or fast-check (`fc.assert`, `fc.property`; fast-check is recognised only when bound as `fc`), or such a test elsewhere in the repo imports one of the component's files. | Unknown when nothing is found and the scan is incomplete; else fails. |
| `l3.dm_compat_fixtures` | 3 | `verify.compat_dir` holds at least one file git lists: samples of data in older shapes, which the repo's tests load. | Fails when it is not set, empty, or missing. |

An ORM model with no migrations and no schema file (SQLAlchemy without Alembic, `prisma db push`)
fails `l3.dm_schema_found`: the audit does not read models. Commit the generated schema, or set
`verify.contract` to it.

## Review process (observed)

Four repo-wide checks about how changes are reviewed. All are observed: they appear in their
own `## Review process (observed)` section of `audit.md`, after Next steps (only with `--full`; see [Adopting Slop Doctor](#adopting-slop-doctor)), and in
`audit.json` under `review_process` as a list of `{id, result, detail, remedy, observed}`
sorted by id. Each result is `pass` or `fail`. They change no level, warning, gap, or next
step. A file counts only when it is in the repo's file list (tracked, or untracked and not
git-ignored), because GitHub reads only committed files.

| Check | Passes when |
|---|---|
| `review.pr_template` | A pull request template exists, the first found of `.github/pull_request_template.md`, `.github/PULL_REQUEST_TEMPLATE.md`, `pull_request_template.md`, `docs/pull_request_template.md`, and it asks about testing, risk, and how to revert. Testing counts when any line of the template (a heading, a checklist item, a comment) has a word starting with `test`, `verif` or `validat`, outside a link (`Tested locally`, `## Verification`, `## Validation`, `Test plan`, `How tested`). Risk and revert need a Markdown heading line (`#` to `######`) whose text contains, ignoring case, `risk`; and one of `revert`, `undo`, `roll back`, `rollback`. The detail names the missing sections. |
| `review.codeowners` | A CODEOWNERS file exists, the first found of `.github/CODEOWNERS`, `CODEOWNERS`, `docs/CODEOWNERS` (as GitHub reads them), and it assigns an owner to every file under `.github/workflows/`, to `.slop-dr/config.json` when that exists, and to every file owned by a component marked `sensitive`. The config needs an owner because it steers the audit, its `declared` entries too. The other `.slop-dr/` files are generated or vendored and are never counted as unowned. The detail gives the number of unowned paths and names up to five. With no CODEOWNERS file the remedy says to add one; with one, it says `Extend <file> so that it assigns an owner to .github/workflows/, .slop-dr/config.json, and every sensitive component's paths.` |
| `review.review_md` | `REVIEW.md` exists at the repository root and is in the file list. A git-ignored one fails and says so. The remedy asks for a short file that tells reviewers what matters in this repo. |
| `review.tier_in_ci` | A workflow under `.github/workflows/` with a `pull_request` trigger, or a local reusable workflow such a workflow's jobs call, has a step that mentions `.slop-dr/bin/tier.py`, in a job not marked `continue-on-error: true` (a job with a job-level `if:` counts, as in "runs in CI" above, unless its condition is `false` or names only another event). Comments and install-only commands do not count, as in "runs in CI" above, and `pull_request_target` or `pull_request_review` alone is not enough. The detail is `<workflow file> runs .slop-dr/bin/tier.py on pull requests` or `no CI workflow runs .slop-dr/bin/tier.py on pull requests`. The remedy is to run `slopdr vendor --repo .`, which adds `.github/workflows/slop-dr-tier.yml`, or to add a step running `python3 .slop-dr/bin/tier.py --base-ref <base> --github` to a workflow that runs on `pull_request`. It does not check the tier's mode or whether the job passes. |

When `CONTRIBUTING.md` (at the root, in `.github/` or `docs/`) says the repository takes no pull requests
("Pull requests are currently disabled", "we do not accept pull requests"), every review-process check is `na`
with that line as its detail, and there is no `no_test_prompt` finding (0.35).

**How CODEOWNERS is read.** As GitHub does: the last matching line wins, and a line with a
pattern and no owners un-assigns. Blank lines, lines starting with `#`, and anything after an
inline `#` are ignored. Pattern forms:

- `*` matches within one path segment, `?` one character, and `**` (also `**/` and `/**`)
  any number of segments.
- A leading or inner `/` anchors the pattern at the repository root (`/build/logs`,
  `docs/*`). A pattern with no `/` except a trailing one matches at any depth (`*.js`,
  `apps/`).
- A trailing `/` matches a directory only, and owns everything below it.
- A pattern whose last segment has no wildcard (`/src`, `apps/`) also owns everything below a
  directory of that name. `docs/*` owns only the files directly in `docs`, and `dir/**` owns
  everything below `dir`.

Branch protection and required reviews are settings on GitHub, not files, so the audit cannot
see them.

## How the config is drafted

When the repo has no `.slop-dr/config.json`, the audit drafts one from the files git lists
(the dry run drafts it in memory). The draft is a guess from the file layout, written with
`"reviewed": false`; a person reviews it after the first report.

**Never drafted from.** Files under a directory named `fixtures`, `testdata`, `__fixtures__`,
`vendor`, `_vendor`, `vendored`, `extern`, `third_party`, `node_modules`, `.venv`,
`generated`, or `docs` (at any depth),
generated files (`*_pb2.py`, `*.gen.*`), and directories whose name starts with a dot. No
component owns them. One exception: a `fixtures` directory that is part of a Python package's
source (it and its parent hold an `__init__.py`, and no `test`, `tests`, `__tests__`, or
`spec` folder is above it) is source code, drafted as usual. So is a `docs` directory that
holds its own `package.json` or `pyproject.toml` and code besides a `conf.py`: it is a package
(a docs generator or a site). And so is a `docs` directory below a `src`, `app` or `components`
directory: it is part of an app's source (the components of a docs feature, a `/docs` route).
A directory named `artifacts` directly inside a `test`, `tests`, `__tests__`, `spec` or `testing`
directory is skipped like `fixtures`: sample projects the tests run on.

**Generated trees.** A folder an unasync script (a `.py` file named `*unasync*`) writes from another, read from a call naming both folders (`unasync_dir("pkg/_async", "pkg/_sync")`), and a code file whose first 5 lines say `AUTOGENERATED`, `DO NOT EDIT` or `@generated` (as the outermost folder all of whose code says so) go into `exclude`, with the reason under the drafted config's `exclude_reasons`.

**Sphinx docs.** A Sphinx docs tree is skipped like `docs`, wherever it is: the outermost
directory below the root over a `conf.py` that names Sphinx (or sets `html_theme`), whose only
code is `conf.py` files, and that holds `.rst` or `.md` files.

**Example apps.** A directory named `example`, `examples`, `demo`, `demos`, `sample`,
`samples`, `playground`, `sandbox`, or `cookbook` at the repository root, or one of those or
`templates` anywhere when it holds a build file or a workspace member, is skipped the same way
(the outermost such directory). Elsewhere such a name is often product code
(`core/playground/`, `server/sandbox/`), so it is drafted as usual. Inside another package, a folder holding a
build file whose name has an example word between `-` or `_` (langgraph's `libs/cli/js-monorepo-example`,
`libs/cli/uv-examples`) is skipped too, with the reason under `exclude_reasons`. A root crate's (a `[package]` in the root `Cargo.toml`)
`examples/` is its own code, not skipped, unless it holds crates of its own. A crate's `tests/<dir>` that cargo
never builds (no `main.rs` or `mod.rs` in it, no `tests/<dir>.rs`, no target `path` in it), holds code of another
language and no crate of its own is the crate's test fixtures (bat's `tests/syntax-tests`), excluded with a reason.

**Vendored trees and nested Go modules.** A folder below the root holding a `.txt` of `name==version` pins only, at least half of which name a package folder or module beside it (pip's `_vendor/vendor.txt`, pipenv's `patched/patched.txt`), is vendored and skipped whole, with a reason. A Go module (`go.mod`) inside another module's tree whose code is mostly Go is drafted unless CI builds it, with a draft `notes` entry saying no CI step builds or tests it (viper's published `remote/`), and skipped with a reason when a folder name in its path is an example or tutorial word (bubbletea's `tutorials/`, chi's `_examples/rest`). CI builds it with a `working-directory:` of it (a step's, or a reusable workflow's input), `cd <dir> && go build|test|vet|install|run`, or `go -C <dir>`; one CI builds is drafted even under `examples/`.

**Modules in a folder skipped by name.** A Go module or crate inside a `docs`, example or `templates` folder that CI
builds or tests (as above, also from a script a CI config names by path: `./scripts/validate.sh` running `cd <dir>`
then `go test` on the next lines) is a component, and so is a published workspace member inside a `templates` folder
(nocobase's `packages/templates/app-template-*`); the rest of the folder is still skipped, its other parts excluded
with the folder's reason. A published package in an examples folder stays sample code. A folder named for examples
or templates whose own Go files, a `_test.go` among them, belong to the Go module above it is a package that
module's `go test ./...` tests: never skipped (authelia's `internal/templates`).

**Scripts CI runs.** A script (`.sh`, `.bash`, `.py`, `.js`, `.mjs`, `.cjs`, `.ts`) a CI config names by path, or
one such a script names (three steps deep: a Buildkite pipeline generator naming its step scripts), that no drafted
component owns joins the component named for its language (`shell`, `typescript`, `python`; a new one when there is
none) with its folder's extension glob (`.github/scripts/*.mjs`), even in a dot folder. Finally, any drafted
`paths` or `exclude` glob that matches no file is dropped, and a component left without paths with it.

**A root of config files.** A root whose own code is only top-level tool config (`*.config.*`, dotfiles) and `.d.ts` files is no component: those files are excluded, except a linter or type checker config (ESLint, Oxlint, Biome, ruff, mypy, pyright, ty), which the audit must still read (vite-plugin-react's `oxlint.config.ts`).

**Test folders.** A build file in or under `test`, `tests`, `__tests__`, `spec`, or `testing` (at any
depth) is test data, never a component root: its code belongs to the component around it, unless it is a published workspace member that is itself the test-named folder (pinia's `packages/testing`; nitro's published `test/fixture` member stays test data), or most of its code is Python or TypeScript and no root around it has that stack (mealie's TypeScript `tests/e2e` in a Python repo is its own component). A folder with a `tsconfig.json`, no `package.json`, that another tsconfig `extends` (nitro's `lib`) is a shared base, not a component. `.mts` and `.cts` files are TypeScript, so the root owns `*.mts` beside `*.mjs`. A top-level `tests/<name>` or `test/<name>` of a package's language joins the package in the top-level folder `<name>` (hatch's `tests/backend`). An unpublished package of JavaScript only, with no `tsconfig.json` and one source file besides its `*.config.*` files and `scripts/`, is no component: it folds into the code around it.

**What goes into `exclude`.** For each skipped directory that holds code (Python, TypeScript or
JavaScript, or another language the audit knows), the outermost one as `<dir>/**`, and each
generated file pattern that matches a code file. A skipped directory without code is neither
owned nor excluded.

**Components.**

1. A code root is a directory other than the repository root with its own build file:
   `pyproject.toml`, `setup.py`, `setup.cfg`, or `requirements.txt` (Python); `tsconfig.json` or
   `package.json` (TypeScript); `Cargo.toml` (Rust); `go.mod`, `pom.xml`, `build.gradle`,
   `build.gradle.kts`, or a `*.csproj` (generic). It must hold code of its own: a folder with
   only a `setup.py`, or whose code files are all symlinks to other code, is none. A `setup.py` beside an
   `__init__.py` that calls no `setup(` is a module, not a build file. An unpublished ESLint shareable config
   package (`eslint-config`, `eslint-config-*`, `@scope/eslint-config`) of JavaScript only is no component; it
   goes into `exclude`. A language component's glob that would own no file is dropped. A build file
   that is a symlink (`requirements/pyproject.toml` pointing at `../pyproject.toml`) is another
   root's file and seeds no component or workspace member. A root inside
   another root is part of it, unless a workspace lists it as a member.
2. Workspace members are roots too, wherever they sit: pnpm's `pnpm-workspace.yaml`
   `packages:`, npm and yarn `workspaces` in `package.json`, uv's `[tool.uv.workspace]`
   `members` (and `exclude`), cargo's `[workspace]` `members` (and `exclude`), and every folder
   with an Nx `project.json`. Globs and `!` patterns are followed, and a member must hold the
   workspace's manifest.
3. Each root is a component over `<root>/**`, named after its folder. Its stack is the most
   common language inside it, counting `.vue` and `.svelte` files as TypeScript: `python`,
   `typescript`, `go`, `rust`, else `generic`; a crate (a folder with a `Cargo.toml`) whose code is
   mostly C or shell is still `rust`. A package is never split by file extension.
4. A package with both a `Cargo.toml` and a `pyproject.toml`, whose `pyproject.toml` has a
   `[tool.maturin]` table or which has a `python/` folder, is two components: `<name>`
   (`rust`, over the package, for the Rust) and `<name>-python` (`python`, over the
   shallowest folders in it that hold more Python than Rust).
5. Roots of one language that between them hold all the code under their parent become one
   component over the parent: `crates/a` and `crates/b` give `crates/**`, and a lone
   `services/worker` gives `services/**`. Python packages whose `pyproject.toml` has a `[project]` `name`
   (markitdown's `packages/*`), workspace members, and packages with their own
   linter or type checker config, are never merged this way. Own config means a `ruff.toml`,
   `.ruff.toml`, `mypy.ini`, `pyrightconfig.json`, `ty.toml`, an ESLint, Oxlint, or Biome
   config, a `pyproject.toml` with a `[tool.ruff]`, `[tool.mypy]`, `[tool.pyright]`,
   `[tool.basedpyright]`, `[tool.pylint]`, or `[tool.ty]` table, or a `tsconfig.json` with
   `compilerOptions`.
6. More than eight components of one stack directly under one parent (`packages/*`, `libs/*`)
   become one component over the parent, `<parent>/**`, named after it. The deepest parent is
   folded first, so a folded parent then counts as one sibling of its own parent. Packages with
   their own config are never folded; a component of another stack keeps its own, more specific,
   glob.
7. When that still drafts more than 25 components, members and configured packages fold too
   (mixed Rust and Python packages stay apart), but a folded component then lists one
   `<package>/**` glob per package instead of `<parent>/**`, so each package's own config is
   still found at its root. Published packages of one stack under one parent that share their
   tooling (no linter or type checker config of their own, the same `tsconfig.json` `extends` and
   strictness flags, the same test runner config files) fold too, the largest such set per parent,
   into one component named after the parent; the draft's top-level `folded` key says how many
   and how to split one back out. A family of at least 26 published packages under one parent that have linter
   configs of their own with the same content (the package's own folder and name read alike), the same
   `tsconfig.json` `extends` and strictness flags, the same test runner config files and the same package script
   names folds the same way, each such family one component (`community`, `community-2`, ...; activepieces' 749
   `packages/pieces/community/*`); a package whose tooling differs stays its own. Packages under an `external*` folder (vendored crates) are
   always one component. Crates cargo never publishes (`publish = false`, also through `publish.workspace`)
   directly under another crate fold into that crate's component at any size (cryptography's `src/rust/*`). An openapi-generator output folder (holding `.openapi-generator/`) and a
   top-level test sandbox (`manual-testing-sandbox`) are excluded.
8. Python or TypeScript code no root owns, or Rust code of a root crate (a `[package]` in the root
   `Cargo.toml`), becomes a component named `root`, with the stack of
   the repository root's own build file when that stack has code there, else the more common
   one. Alone it owns `**`. Beside other components it is never a catch-all: its paths are the
   shallowest directories holding its code that hold no other component, or, for a file in a
   directory another component sits under, an extension glob such as `scripts/*.py`. Beside other
   components, a root whose code is only top-level tool config (`*.config.*`, `*.d.ts`, dot files) is no
   component; those files go into `exclude`. Nor is the root of a workspace that is no package itself (`pnpm-workspace.yaml`
   or `workspaces` in the root `package.json`, no other build file at the top) with fewer than three source files of its
   stack (tool config aside), none at the top or in a folder with a build file of its own: its code stays unowned
   (a `scripts/` of shell helpers and one `.mjs`; a CSS-only package whose one JS file is `postcss.config.js`). When `.claude/skills/verify-<name>/SKILL.md` exists and `<name>` is
   the repository's folder or the name its root `package.json`, `pyproject.toml`, `Cargo.toml` or `go.mod` gives,
   `root` is named `<name>`. A root crate is the `root` (`rust`, owning its Rust only beside other components; a few
   JavaScript assets among its modules stay with it); it, or else the drafted `rust` component, takes the crate's name. A proposed `api` kind never comes from files in a test folder, nor from an OpenAPI
   document when the manifests at the top of the component depend on an HTTP client (httpx, requests, axios, ...)
   and on no web server framework: a client library.
   A component that proposes nothing is drafted `kind: library` (still `sensitive: true`, which only the user lowers), when its Go module's root
   package is not `main` (`cmd/` helpers not named after the module do not count), its `pyproject.toml` has a
   `[build-system]` and a project name, or its `package.json` is published with `exports`/`main` and no `bin`; a
   Python framework whose only CLI is a console script (library or application-framework classifiers, no
   `Environment :: Console`) is one too. A `pyproject.toml` or `setup.cfg` beside the component's top files
   counts as its own even when its paths do not own it: console scripts there propose `cli`, so a console-script app
   whose component owns only `*.py` is not drafted `library`. A server (a web framework among its required dependencies), a VS Code
   extension, a browser app (`index.html` at its top), a docs site and an `npm init` stub (`main: index.js` only)
   are not. A Next.js app (`next` dependency and a `next.config.*`) proposes `ui`. A Go command (`cmd/<name>/main.go`)
   beside `.proto` files and a `buf.yaml` (or `buf.work.yaml`), whose Go code registers a gRPC or Connect server
   (`grpc.NewServer(`, `x.Register...Server(`, `x.New...ServiceHandler(`), proposes `api` and not `cli`.
   A Go command whose non-test Go code listens for HTTP (`http.ListenAndServe(` or any `x.ListenAndServe(`, `http.Serve(`, `http.Server{`, `fasthttp.Server{`,
   `gin.Default()`/`gin.New()`, `echo.New()`, `chi.NewRouter()`, `fiber.New(`) proposes `api` and not `cli`; a cobra or
   urfave/cli import in a `_test.go` file proposes nothing. A `package.json` `bin` beside `optionalDependencies` (a
   launcher of a prebuilt binary) proposes no `cli`.
   A Rust binary crate (`[[bin]]` or `src/main.rs`, code mostly Rust) that depends on an argument parser (clap, lexopt, argh, ...) proposes `cli`, unless it is a Tauri app or an `xtask`.
   Also excluded: a crate inside a cargo workspace that is no member, no member's path dependency, and that no CI step builds (`--manifest-path`, `working-directory`, `cd <crate> && cargo`); a folder whose `package.json` has no dependencies, scripts or entry points and that holds ten times more JSON files than code (a vendored test suite); a package in a folder named `*-fixtures` or `*_fixtures`. A folder inside a crate that a `package.json` script names by path, with no `package.json` of its own and at least five JavaScript or TypeScript files, is a `typescript` component of its own (mdBook's front-end).
   A `bench`, `benchmark` or `benchmarks` workspace inside another package (remix's `packages/*/bench`) is excluded
   with a reason; a top-level one is still drafted.
9. Another language with at least five files gets a `generic` component (`go` for Go, `rust` for Rust) over the shallowest
   directories (at most eight) that hold its files and no other component's source; a file
   whose directories all hold such source adds its top directory's extension glob
   (`scripts/*.sh`). Shell is drafted only when at least five `.sh` files lie outside every
   other component; a few scattered scripts stay with the component around them. Extensionless scripts at the
   root with a shell shebang (`install`), and `.sh` files at the root, join the shell component. `.vim` files in a top-level `plugin/` or
   `autoload/` folder are a `vim` component (generic), however few. `.vue` and
   `.svelte` files a TypeScript component owns are never drafted apart.
   For Python, TypeScript and Go, such a component needs at least five files it owns that are not tool config
   (`*.config.*`) and that lie under a glob whose code is mostly that language (a `<dir>/**` of shell scripts with one
   `.ts` test does not count): a few stray scripts, `commitlint.config.js` and a test stay unowned. Go files inside
   another stack's component (an embed shim such as `frontend/assets.go`) join, as `<dir>/*.go`, the Go component of
   the nearest `go.mod` above them instead. A published `package.json` that is only a launcher (a `bin` beside
   `optionalDependencies`, one source file) is folded into the code around it like an unpublished tool folder.

A drafted component never contains another of its stack. When one component's `<dir>/**`
glob holds another's paths, the outer one keeps only the code it owns, with paths drawn around
the other components as for `root` in step 8. An outer component left with no code is dropped.

Since 0.35: a package of under five code files with a Dockerfile, in a folder named for tests or integration or
itself named `*test*` (a test app a test image builds), is excluded; so is a config file or two at the top in another
stack's language (`release-config.ts` at a Go root), never a linter or type checker config. Below the top,
`_examples` is an example folder. Every example tree drafting excludes gets a reason under `exclude_reasons`. A
workspace member named for a playground or demo, below the top, with test files of its own, is a component.
Packages under `_vendored/` fold like vendored crates, a family's `_test-utils` package joins the family's fold, and a
folder named `e2e-tests` (any name holding the word `e2e`) is an e2e tree, one component per stack.

Two components that would share a name get `-<stack>` added; when they still match, each is
named after its first path (`client/js/**` gives `client-js`).

Domains inside one package (agent code against analytics, say) cannot be seen from the
layout; splitting those is the review's job.

## How gaps are ranked

Each failing check gets a priority of `weight × (4 − rung)`, where layers 1 and 2 weigh 4 and
layer 3 weighs 2. Ties are broken by prerequisite order, in this sequence:

`l2.linter_configured`, `l2.typechecker_configured`, `l1.banned_api_list`,
`l1.boundaries_declared`, `l3.kind_set`, `l3.verify_skill_present`, `l3.doctor_command`,
`l3.maps_wellformed`

and then by component size, larger first.

`## Top gaps` shows one line per check and remedy, naming every component it fails for in
gap order, as ``1. **api**, **web** `l2.linter_in_ci`: <remedy> (<detail>)``. The detail is kept
only when those components share it. The first ten lines are shown. `audit.json`'s `gaps`
still has one entry per component, and each carries `adoption` (see below).

## Findings

For a repository whose basic guardrails pass, the levels say little. So the report leads with
findings: specific, checkable observations about the repo, each with its evidence. They come
right after the headline, under `## Findings`, as `- <text> (<evidence>)`. They change no
level. There are fifteen kinds, in rank order (`no_tests` and `inert_linter`: see Findings, 0.35; `weakened_gate`: 0.36), at most three of each and ten in all (the `partial_scope` findings
naming the most files first):

| Kind | What it says | Evidence |
|---|---|---|
| `ci_triggers` | No workflow runs before the merge: every GitHub workflow runs on a push to named branches or tags only (no `pull_request`, `pull_request_target` or `merge_group`, no push to any branch, a branch glob or `branches-ignore`), so every check in CI runs after the merge; never with pre-commit.ci, CircleCI, another CI system, or a workflow whose triggers were not read. Also a push or pull request `paths:` entry naming a path not in the repo (`.pre-commit-config.yml` for the `.yaml` file, a removed folder's `config/**`): the part before its first wildcard is no tracked file or folder, the config's excludes not applied; a glob with no fixed part (`**/*.yaml`) and a `!` entry never count. Also, per in-CI check (linter, type checker, boundary check, test suite): a pass of a component for whose files every workflow that runs is one that runs only on a push to named branches (a Docker image build on `main`; never a reusable workflow, which also runs with its callers' triggers) gives `<components>: the type checker runs in CI only after merge (<workflow> runs on a push to <branches>, not on pull requests)`. The check still passes (it runs on every merge); its detail ends with `(only after merge: ...)`, it carries `"post_merge": true` in `audit.json`, and the headline never says the "gate every component" headline for that component. A pull request workflow that runs any command for the component (not only actions, as a CLA bot does) means no such claim: it may run the check through a script the audit does not read. Never with another CI system or pre-commit.ci in the repo, which may run the check on pull requests. Not given beside "no workflow runs on pull requests", which names its triggers: `pushed tags only`, `a push to named branches only`, or both. | The workflow's `on:` line; the filter entry's line |
| `not_in_ci` | A configured linter, type checker, or boundary tool that CI does not run for the component (its in-CI check fails; an unknown is never a finding). When a workflow has a commented-out `run:` line running a tool of that kind, it says the step is commented out, and that finding leads. Any other commented-out `run:` line that ran a lint, type check or test (`# - run: pnpm test`, with a commented `working-directory:` of the same step naming the folder and so the component) is a removed gate, unless an active step runs the same command in the same folder. Also a known tool's own config (`typos.toml`, `.bandit`, `pyrefly.toml`, `mypy.ini`, `pyrightconfig.json`, `.lintr`, `.codespellrc`, `.shellcheckrc`, `.yamllint`, `knip.json`, `zizmor.yml`, or a `[tool.mypy|pyright|pyrefly]` section in any pyproject, the root one too, unless it is the credited type checker's) that no CI command the audit read runs (in or naming its folder, or an action named for it), and pre-commit hooks when no workflow and no pre-commit.ci runs pre-commit (naming only the hooks whose tool, by hook id, a `<tool>-<sub>` id read as `<tool> <sub>` (`ruff-format` is `ruff format`), or hook repo name, or what its `entry:` runs (an in-repo script path, else the program after its launchers with its subcommand, as `ruff check`; nothing for `python -c`) no CI step runs); never one in vendored, generated, docs or fixture folders. Such a config finding, for a component with an unknown in-CI or `l3.verify_in_ci` check (any component, for the pre-commit hooks), ends `; uncertain: CI the audit could not read may run it (see Could not tell)` and is never the headline's first item. A tool CI runs only in a job or step marked `continue-on-error` is not missing: the finding says it `runs in CI but cannot fail`; for a config no in-CI check scores (knip) it follows the repo's own gaps and is never the headline's first item. So does a security scan (cargo-deny, cargo-audit, govulncheck, pip-audit, osv-scanner, trivy, grype, snyk, gitleaks, trufflehog, semgrep, zizmor, bandit, `npm`/`pnpm`/`yarn audit`) in a gating job whose job-level `continue-on-error` is set, to `true` or an expression such as `${{ matrix.checks == 'advisories' }}`; where other matrix values or another job running the same scan gate, it says `cannot fail for checks advisories` and names what gates. So is a formatter check the same job runs after rewriting the files with that formatter (`prettier --write`, then `prettier --check`): it `can never fail`. Also a vitest or jest suite no CI step runs while `l3.verify_in_ci` passes on another runner (Playwright) or is unknown: `<component>: vitest is configured (<config>) and no CI step runs it: no workflow runs `vitest` or the package script that does (`test:unit`)`. Said for a TypeScript component with a `vitest.config.*` or `jest.config.*` and a `package.json` at its root, when a script there runs the runner, no CI file or followed command names the runner, and none starts one of those scripts: by name after npm, pnpm, yarn, bun, turbo, nx, lerna, rush, vp, make, just, task, moon, lage, run-s, run-p, npm-run-all, concurrently or wireit; through another script of the package that names it; through its `pre`/`post` hook; or through a `dependsOn` of a started task in `turbo.json`, `nx.json` or a `project.json`. Never when `prepare` or an install hook runs the runner, when a Makefile, `*.mk`, justfile, Taskfile, `*.sh`, Dockerfile, compose file, lefthook or pre-commit config in the repo names the runner, when a task graph cannot be parsed, nor with a CI system the audit does not read. While the check is unknown the finding is uncertain (`may never run`). | The commented-out line, the check's workflow line, else the nearest config file of the tool |
| `partial_scope` | The Python type checker CI runs (mypy, pyright, ty) covers under half of a component's source files (tests, vendored and generated files left out), by the paths its CI commands or root pre-commit hooks name (a hook's `files`/`exclude`, or with `pass_filenames: false` its entry and args, or the checker command a task runner it runs runs, as `make typecheck`), else its config's `files`/`include`, less the folders a plain-path mypy `exclude` names for a folder it searches (ty: `[tool.ty.src].include` or `ty.toml` `[src]`), as `mypy in CI covers 9 of 161 source files`. Every other Python checker CI runs on the component adds the files it reaches, the one covering most named first (`pyright and mypy in CI cover ...`); a pyright project (`-p`) reaches its config's `include` less its glob-free `exclude` and `ignore`, and `pyright --verifytypes` reaches nothing. The passing `l2.typechecker_in_ci` detail carries the same count, or `scope not read` (a variable, a mypy config file, an unknown path, a checker the configured or in-CI check names whose scope is not read, or an unread CI command whose words name type checking, such as `scripts/typecheck_changed.py`), and then there is no finding. A config entry with a glob (`gradio/**/*.py`) reaches its folder. Covering none of the component's Python files, its tests too, with every checker's scope read, fails `l2.typechecker_in_ci`. Also, where tsc in CI is credited, the TypeScript unit test files (in a `test`, `tests`, `__tests__` or `spec` folder, or named `*.test.ts`, `*.spec.ts`; never under an `e2e` or fixture folder) no CI tsc run type-checks, as `no CI tsc run type-checks its test files`, only when the audit can tell (Nx and turbo targets are followed into each package's script; `bun check -p <tsconfig>` reads as tsc on that project; `tsc --build`, a filter, an Nx plugin or `project.json`, or another task runner gives no finding, and an unread type-check wrapper (an in-repo script named `typecheck`, `check-types`, `tsc` or `check`, or a package script so named the audit could not follow) gives none for the files under the folder it runs in). Also Go files behind a `//go:build` tag that CI passes to `go build`, `go test` or `go vet` (`-tags integration`) while golangci-lint is used and neither its config's `run.build-tags` nor a `--build-tags` on a CI or check-entry command sets that tag: golangci-lint never lints them. | The config's `files` line, the hook, or the command; the first such test file; the first tagged Go file and its `//go:build` line |
| `strict_holes` | Strict mode with holes: `l2.typechecker_strict` fails because strict is on but some flags or modules are exempted, named (every flag in the headline). None for a component whose `l2.typechecker_in_ci` fails; where it is unknown the finding ends `; whether CI runs this type checker is under Could not tell`, its headline `(whether CI runs it is unknown)`, and it is never the headline's first item. A hole that turns `strictNullChecks` off is costed as a code migration, not one setting. | The file and line of the first relaxed flag |
| `unpinned_linter` | A gating workflow step that uses `golangci/golangci-lint-action` with `version: latest`: a new golangci-lint release can fail or pass a pull request with no change in the repo. Comes before the gaps in Next steps. | The `version: latest` line |
| `doc_drift` | A claim an agent instruction file (CLAUDE.md, AGENTS.md, Copilot's, Cursor's, nested ones too) makes about CI that CI contradicts: a tool version (`golangci-lint v2.0.2`) other than every version a CI file or Makefile pins for it, or a sentence saying CI runs or gates on benchmarks, tests, lint, type checks or a named tool that no CI step runs (tests, lint and type checks only when that in-CI check fails for every component). Never a hedged, conditional, negated or local sentence (`run X before you push`), a minimum version, nor an absence while an in-CI check is unknown or CI calls another repo's reusable workflow. | The instruction-file line; the text cites the CI pin or the workflows read |
| `untested_release` | A workflow that never gates a change (a release, a tag push, a manual run) and publishes a package (`pypa/gh-action-pypi-publish`, `twine upload`, `uv`/`poetry`/`hatch`/`flit`/`pdm publish`, `npm`/`pnpm`/`yarn`/`bun publish`, `cargo publish`, `gem push`, changesets, goreleaser), where no step runs anything that may be a test (a command naming test, check, tox, nox, make, just or ci) and it neither calls another workflow nor waits for one (`workflow_run`), nor is called by one (`workflow_call`); never a `--dry-run`. Informational: it follows the repo's own gaps. | The publish step's line |
| `unowned_package` | A CODEOWNERS file leaves package directories without an owner (most of their source files have none). Only when a CODEOWNERS file exists. Up to five directories are named. | The CODEOWNERS file |
| `no_test_prompt` | The pull request template (as `review.pr_template` finds it) never asks how the change was tested, by the testing rule of `review.pr_template`. No finding without a template. | The template |
| `no_boundaries` | Two or more packages of one workspace belong to components, and none of those components passes `l1.boundaries_declared`. In a JS workspace of at most four such packages with no such relative import, where a member depends on another and every member another one depends on has an `exports` map, the text adds `the packages others depend on list their entry points in exports maps` and the finding follows the gaps in Next steps (not when `.npmrc` or `pnpm-workspace.yaml` hoists node_modules: `node-linker=hoisted`, `shamefully-hoist=true`, `nodeLinker: hoisted`). A member counts only when it has a file of its own code: not only manifests, config files (`.json`, `.toml`, `.yaml`, `.ini`, `.cfg`), `.md` files, and JS or TS files that only re-export another module. A member under a `test`, `tests`, `__tests__`, or `e2e` folder is a test app and does not count. Never for a Cargo workspace: its crate graph is the declared boundary. In a JS workspace the finding names the first relative import that crosses a package root (`packages/email imports apps/web by relative path`) and cites it; never one from a file in a `scripts` or `deploy` folder (build and deploy tooling) or from a tool's config (`vite.config.ts`, `vite.config.shared.mts`). When the members' manifests already name each other as dependencies, the finding says so and follows the repo's gaps instead of leading, unless a package itself imports another by relative path. | The relative import, else the workspace manifest |
| `prose_rule` | A line in an instruction file (or a markdown file an instruction file says to read, such as `CONTRIBUTING.md`) that reads as a rule (`never`, `always`, `must`, `do not`, `avoid`, or a list of two or more `no X` bans such as `no Flask, no requests`, a sentence ``No `x` ...`` (bold or not) or ``Only <path> may ...``, a plain "no X in <folder>/", or a ban said as a fact: `does not import`, `do not call`, `imports nothing from`, `not allowed`, `is forbidden`, `only through`), which a check could enforce. Every such rule is listed, in file and line order, outside the per-kind and total caps; the default report shows the first ten and the count, `--full` and `audit.json` all of them. A rule whose list item or paragraph a ledger entry's `source_ref` cites (see [other files](configuration.md#other-files-in-slop-dr)), with the prose kept, is no finding: it is listed under `## Already enforced here` as ``a prose rule encoded as a check (<tool> `<rule>`, ledger <id>)``; not when the entry's `prose_removed` names that file, and only when the item and the entry's `correction` or `subject` share two words, so a line that moved into the cited place is not taken for it. A banned dotted call (`pytest.mark.skip`) names code the repo has when its first part (`pytest`) is in the code. A `no X` ban is shown only when the code or config names one of its words; for Python, an import of it is counted as a break. A rule against a dotted call (``never call `sqlite3.connect` ``) ends with how many files call it now (`; 2 files call `sqlite3.connect` now (a.py:10, ...)`), a count rather than a break, since the rule may allow one place; the place the rule names is left out of the count (a path in backticks, or the module of the wrapper it says to use instead: ``use `pantry.db.connect()` `` leaves out `pantry/db.py`), and the line adds that `/slop-dr:encode` turns the rule into a check. The same lines [`slopdr garden`](commands.md#slopdr-garden) lists, less lines about PRs, issues, commits, reviews or how an agent behaves. A line that names in backticks what it bans (`never import from \`x\``, a negated import statement, or a named global) ends with a snippet for the stack: a ruff `banned-api` (TID251) entry or an import-linter `forbidden` contract (when the line also names the importing module) for Python, `no-restricted-imports` or `no-restricted-globals` for TypeScript; none when the lint config already quotes every name. A snippet carries its scope: an instruction file in a subfolder gives a TypeScript block `"files": ["<folder>/**"]` (and no Python snippet), and "outside tests" gives ruff `per-file-ignores` or ESLint `ignores`; any other scope word (`outside`, `except`, `only in`, `inside`, `unless`) gives no snippet. Instruction files in template, scaffold, example, fixture, vendored or generated folders give no finding. Those lines come first; next come lines where `must`, `never`, `do not` or `don't` is followed in the same clause by a code span or by "in sync"/"lockstep" (``do not add `src.` to imports``, "two tables that must stay in sync"). A slogan gives none: a line with no code span, file or path, identifier (`snake_case`, `camelCase`) or verb about code (import, use, call, add, remove, edit, commit, run, write, log, hardcode, name, test, mock, export, throw, raise, catch, return, install, include, create, leave, touch, bump, update, sync). A no-agents or generative-AI policy file that names no code (no backticks) gives none. | The file and line |
| `suppressions` | Suppression hot spots: the three files with the most suppression comments in a component, when the top one has at least three or a file disables a tool for the whole file (each stack's patterns; TypeScript: `eslint-disable`, `oxlint-disable`, `biome-ignore`, `@ts-ignore`, `@ts-expect-error`, `@ts-nocheck`; `c8`, `istanbul` or `v8 ignore` and Python `# pragma: no cover` only where a coverage threshold is configured, such as `--check-coverage`, `coverageThreshold` or `fail_under`). A whole-file disable (`@ts-nocheck`, or `/* eslint-disable */` or `/* oxlint-disable */` naming no rule) leads: `whole-file disables in <file> (@ts-nocheck, eslint-disable); most in ...`, and that file is the evidence. Vendored, skipped, and generated files (also any under a `__generated/` folder) are left out. The count is split as `(<n> in source, <m> in tests)` when some are in test files (in a test folder, or named as a pytest or JS test). The line ends with what already polices them, as `stale noqa comments already fail CI (ruff RUF100)`, only when the tool's config turns the setting on and that tool is the one the in-CI check credits: mypy `warn_unused_ignores` or `strict` (not when a module override turns it off), mypy `ignore-without-code` (`type-ignore comments without an error code`), ruff `RUF100` (naming the `per-file-ignores` paths that turn it off, `except in tests/**`, a negated `!src/**.py` as `files outside src/**.py`, only when a noqa comment sits there; no note when every one does), pyright `reportUnnecessaryTypeIgnoreComment` (`error` or `true`), ESLint `reportUnusedDisableDirectives` (`"error"` or `2`), and tsc for `@ts-expect-error`, only when the component has one and a CI tsc command's project includes a file holding one (tsdown `--dts` or `oxlint --type-check` is no tsc run; `except in <files>, which no CI tsc run checks`, or `where the audit sees no CI tsc run` when CI also runs a task runner it does not follow; when no CI tsc run checks any such file and no task runner runs, it says `no CI tsc run checks <files>, so stale ts-expect-error comments there pass`). Go: `<n> nolint comments name only linters .golangci.yml does not enable (mnd)` when the nearest golangci-lint config turns on none of the linters a `//nolint:<linters>` names. It never says whether a suppression is justified. | The top file |

Last, outside the cap, `security_scans` names the security scanners a gating workflow runs (the list above, and
gosec), as `CI runs security scanners the audit does not grade: gosec, govulncheck`, citing the first workflow; never
one a `cannot fail` finding names, never a step.

A finding that holds for several components is listed once, naming them all. Since 0.37 the headline and Findings
follow the groups of the "Findings, 0.37 (ranking, defaults, credit)" paragraph below; an `unowned_package` or
`no_test_prompt` finding comes from an observed check, so it comes after the gaps, and prose rules and suppression
hot spots come last.

**Findings, 0.32.** `not_in_ci` also says: a component's test files (`*_test.go`, a pytest or JS test file, or one in
a test folder, of the stack's source) that no CI workflow runs, when `l3.verify_in_ci` fails (not when unknown, and
not when the repo has no CI at all); it leads its kind, so it can be the headline's first item. A bare `gofmt -d` or
`gofmt -l` line in a gating workflow (not piped, redirected or captured, no `-w`) gates nothing: gofmt exits 0 on
unformatted files. golangci-lint run with `--new` or `--new-from-rev HEAD`, in a workflow, the action's `args`, or a
pre-commit hook a workflow runs (its `entry` followed into the script; a hook the workflow's `SKIP=` names is left
out), lints uncommitted changes only and can never fail on a CI checkout; `--new-from-rev <base>`, `--new-from-patch`,
`--new-from-merge-base` and the action's `only-new-issues: true` report changed lines only (informational; no finding when a `checks` entry runs golangci-lint and CI runs the ratchet, whose baseline holds the issues already in the code). A component golangci-lint is configured for that CI only reaches with `go vet` (a nested module, while golangci-lint runs at the root) gets `golangci-lint is configured but no CI run lints this module`. An in-CI
check failing with `no CI workflow runs <tool>` while a release workflow (tag push only, publishing, or on
`release`) runs it (GoReleaser counts as `go build`) says `<tool> runs only at release (<workflow>, which gates no
change)`. `partial_scope` also names the workspace members a `cargo clippy` run at a workspace root that is also a
package (no `--workspace`, `--all`, `-p` or `--manifest-path`, no `default-members`) leaves out: it lints the root
package and its path dependencies; members another clippy run reaches, or whose component's `l2.linter_in_ci`
passes, are not named. `no_boundaries` also notes (informational) a Go component of ten or more packages whose
`l1.boundaries_declared` is not applicable (no depguard boundary), and says why the check stays not applicable.

**Findings, 0.35.** `no_tests` (after `not_in_ci`): a component with ten or more source files and not one test file (never a docs site: named `docs`, `doc`, `website` or `site`, or all under such a folder), when its
`l3.verify_in_ci` says it has no test files (or no Go or Rust tests), or when no file in the repo is a test (Python
tests often live in another component): `<component>: no tests at all`; it comes before the gaps in Next steps. The
vitest/jest `not_in_ci` finding also reads a `jest` key in the package's `package.json`, and a script running
`vitest`, `jest` or `mocha` with no config file. `inert_linter` (after `unpinned_linter`): a golangci-lint config
that enables `gomodguard` with no blocked module or version, or a linter that reads only test files (`paralleltest`,
`tparallel`, `thelper`, `testpackage`, `testifylint`) while tests are kept out of linting (`run.tests: false`, or an
exclusion path matching `_test.go`), or a v2 config that enables `depguard` with no `rules` (v2 then reports every
import outside the standard library); it cites the linter's line. A `partial_scope` test-file finding whose only CI type
check is a build (`next build`) says so and costs `add a CI step`. Go and Rust `l1.banned_api_list` details drop the
ast-grep clause; a Rust crate (a generic component with a `Cargo.toml`) is told clippy's `disallowed-methods`. A
rule check declared `fail` is remedied with `/slop-dr:encode`, not "Make CI run this check".

**Findings, 0.36.** `weakened_gate` (after `inert_linter`, so before the gaps in Next steps): a gate that runs and
checks less than it seems, each citing a file and line. First, a `//nolint` naming only linters the golangci-lint
config does not enable (moved out of the suppression count's line, for every Go component, hot spot or not). Then:
a lint run in CI (ESLint, Oxlint, Biome, ruff, flake8, pylint, followed into package scripts) whose path arguments
leave out a top folder of the component holding three or more source files (`eslint src/` and `tests/`; files right
in the component's root, and `public`, `static`, `dist`, `build`, `out`, `coverage`, `assets` folders do not count;
no claim when a step lints through pre-commit, lint-staged, Nx, turbo, lefthook, reviewdog or a lint action, or an
unread CI command names lint); an ESLint, Oxlint or Biome run in CI with no `--max-warnings`, `--deny-warnings`,
`--error-on-warnings` or `-D warnings` (and no `-c`) whose nearest config sets rules to `"warn"` (Oxlint categories
aside), naming how many, or, with none there, while another component's run of the same tool fails on warnings; a check line commented out in a workflow or a `.sh` script CI runs (`# golangci-lint run`,
`# npm test`; never a `# run:` line, a directive such as `# shellcheck disable=SC2086`, a comment with prose words,
or a command whose program and subcommand CI still runs), or a commented `# exit 1` there (the check's failing
branch, named for the tool the block or the two lines above it name); ruff `ignore`/`extend-ignore` holding F401 or
F841 (not `per-file-ignores`), or every unused-vars rule the nearest ESLint config sets (`no-unused-vars`, the
typescript-eslint and unused-imports ones) is off outside a block whose `files` are all tests, while no tsconfig
beside it sets `noUnusedLocals`; and, where tsc in CI is credited and reaches the component, its top folders of three
or more non-test source files (TS or JS; no tool configs, e2e, bench or fixture files) that no CI tsc run checks,
as for test files above.

**Findings, 0.37 (what blocks a merge).** After the capped list (their ranking comes later), each naming a file and
line, a count and one remedy, and none where the audit cannot tell. `gate_after_merge`: every GitHub workflow that
lints, type-checks or tests runs on a push to named branches only, while another workflow does run on pull requests
(with none, `ci_triggers` says it), and no pre-commit, husky or lefthook hook config runs them: `checks run only
after code is on main`; never with another CI system, a gate-named action, a call of another workflow or a command
the audit cannot read in a pull request workflow. When an instruction file tells agents to commit, push or merge
straight to main (never a ban of it), this finding and the `ci_triggers` after-merge findings say so, citing the line.
`gate_conditional`: a lint, type-check or test tool that runs only in a job whose `if:` needs a pull request label on
every pull request path, or in a `workflow_dispatch`-only workflow named as a check (never a release or build), and in no unconditional job of a gating workflow; one
finding naming each, with its job. `gate_recorded`: a gating workflow that runs no test and compares a committed file
to a fixed value (`test "$(cat .ci-status)" = PASS`, `sha256sum -c` of a tracked file). `gate_no_test`: a workflow
named as a test, smoke, e2e or integration run whose commands are all `echo`, `grep`, `test -f` and the like, with no
action beyond checkout, setup, cache and artifacts. `unpinned_linter` now lists, in one finding, each gate tool CI
fetches at its newest version (`uvx`, `uv tool run`, `pipx run`, `pnpm dlx`, `yarn dlx`, and `npx` or `bunx` of a
package no `package.json` depends on, `@latest`, each tool once, `go install ...@latest`, golangci-lint-action `version: latest`), a
job container or `docker://` step by a moving tag (none, `latest`, a word; no digest) in a workflow that uses secrets other than `GITHUB_TOKEN`, and
each plugin marketplace `.claude/settings.json` adds with no ref; actions pinned by tag are never named. `not_in_ci`
also names a detekt config with a `<SmellBaseline>` file that no CI step runs (a gradle `check` or `build` runs it)
and a `.swiftlint.yml` no CI step runs (nor an Xcode build phase, SwiftPM plugin or Fastfile), whatever linter the
component declares. `tests_unreached`: a component whose CI pytest names paths that leave some of its test files
out (`l3.verify_in_ci` passes with `N of M test files`), with the folders not reached; and a component whose tests
sit outside the `testpaths` of the only pytest run that could reach them (a bare `pytest` started where its ini file
is): its `l3.verify_in_ci` is unknown there, never a pass. Where `l3.verify_in_ci` fails although a path-filtered
workflow's pytest runs some of the test files, `not_in_ci` says `N of M test files run in CI (...); not reached: ...`,
never "no CI workflow runs them". Test files no CI command runs are a `not_in_ci` finding whatever the component's
kind: for a `ui` or `agent-pipeline` component, whose `l3.verify_in_ci` is about verify.py, the audit reads CI for
its test suite as for any other kind (`suite_in_ci` in `audit.json`), and says nothing when it cannot tell (CI it
cannot read, or a command built from an expression such as `npm run ${{ matrix.command }}`). `agent_harness`: a CLAUDE.md or AGENTS.md that is gitignored (citing the ignore
rule), or an instruction file left untracked, while another main one is tracked (an ignored CLAUDE.md beside a
tracked AGENTS.md: commit a CLAUDE.md holding `@AGENTS.md`); a version an instruction file states as `name vN` or `name N.x` whose
major no `package.json` or `pyproject.toml` entry of that name asks for (never after "since", "at least" and the
like); and a prose ban of a command in a code span (``never run `git push --force` ``) that `.claude/settings.json`
neither denies (`Bash(<command>:*)`) nor hooks (`PreToolUse`), in a repo with a CLAUDE.md or `.claude/`.
`tracked_junk`: tracked `.DS_Store`, `Thumbs.db`, logs, `.parquet`, bytecode or swap files that a `.gitignore`
excludes, or that an instruction file's "never commit" rule names.

Rule advice is specific or absent: a failing `l1.banned_api_list`, `l1.boundaries_declared` or
`l2.custom_rules_present` gap carries `"generic": true` in `audit.json`, and is in neither Top gaps nor the
headline's Next steps, unless a finding names a concrete candidate for that component (a `prose_rule` with a
snippet, or one that negates a call or dotted name such as ``never `date.today()` ``, from the component's own
instruction file or a file outside every component when the repo has one Python or TypeScript stack; for boundaries,
a relative import across a package root in it; or a sibling's rule to extend), and never for a component with under
20 source files. The checks themselves, their results and the levels are unchanged. With no other step left the
headline says `Next steps: none; <n> rule checks fail with no concrete candidate (see --full).`

`## Already enforced here` (after Findings; `enforced` in `audit.json`) lists up to six of the repo's own guardrails
the audit saw: a script CI runs or a root package script runs whose name says imports, boundaries, architecture,
layers or cross-package plus check, lint, verify, guard, enforce or test (`scripts/check_architecture.sh`); a root
package script so named (a deps check only when its body names one of those, as `deps:check` running
`check-cross-package-paths.mjs`); depcruise, dependency-cruiser, lint-imports, madge, dpdm or tach in CI; a ratchet
CI runs (`ratchet` or betterer in the command); an import-rule test of a component whose `l3.verify_in_ci` passes (a
JS/TS one as `l1.boundaries_declared` reads it, a Go test named for imports, boundaries, layers or architecture that
imports `go/parser`, `go/build` or `golang.org/x/tools/go/packages` and reads `Imports`, a pytest so named that
imports `ast` or grimp and reads `ast.Import`); and nolintlint on in a golangci-lint config. When one of them checks
imports (all but ratchets and nolintlint), there is no `no_boundaries` finding. Then, from the audit's own checks
and only when they pass on every component (never a declared result): the linter in CI, the type checker in CI (and
configured strict), Slop Doctor's ratchet in CI, and a passing `review.codeowners`.

**Findings, 0.37 (does the guardrail bite: suppressions and checker reach).** `dead_suppression` (with the Go
nolint ones, through the same stack hook): `# noqa: CODE` comments whose every code belongs to a ruff rule family
(ruff's linter prefixes) that no linter CI or pre-commit runs selects. Read from the nearest ruff config's `select`
(ruff's default `E4, E7, E9, F` without one), `extend-select`, `ignore` (the most specific selector wins) and
`external`, a ruff command line's `--select`/`--extend-select`, and a flake8 `select`; or every coded comment when the
repo has no lint config and nothing runs ruff or flake8. Nothing when flake8 runs with no `select`, the ruff config
`extend`s another, or another tool that reads noqa codes (pycodestyle, pydocstyle, bandit, ...) runs; comments
under a folder with a lint config of its own are left out. `# type: ignore[code]` comments where CI runs pyright and
nothing runs mypy (pyright reads each as an ignore of the whole line) unless `enableTypeIgnoreComments` is false.
`eslint-disable <rule>` comments naming only rules no ESLint config turns on, only with JSON eslintrc files and no
`extends` anywhere, and no oxlint run. The bare suppression-count line (`suppressions`, no whole-file disable) is
left out of the default report (`--full` and `audit.json` keep it). `checker_reach`: a Python type checker in CI
that covers at least half the source but leaves out top folders of three or more Python files (source and tests; not docs or
hidden ones): `pyright in CI checks 3 of 7 Python folders; unchecked: tests/, scripts/ (N files)`. Also a package of
the component's own source (an `__init__.py` and a module at least) that the type checker's own config excludes,
cited at the config line: `mypy config excludes src/app/reports/ (2 source files)`; never a vendored, patched,
generated, stubs, typings, migrations, examples, docs, scripts or tests folder. `tests_unreached` also names a test
folder outside the testpaths of every CI pytest run while CI runs the component's other tests, when no CI command
names that folder (`1 of 2 test files run in CI`, cited at the `testpaths` line); only when every pytest run is read
and no unread CI command names tests.
`runner_strictness`, one per runner CI runs, for the component that owns the config or package: pytest `xfail`
marks whose arguments say nothing of `strict` while neither `xfail_strict` nor pytest's `strict = true` is set (no
`--strict-markers` finding: plugins register most markers and pytest already warns on an unknown one); jest run
with `--passWithNoTests`; a jest config key (top level of `jest.config.*`, or package.json `jest`) close to a jest
option it is not (`setupFilesAfterEach`); a Playwright config with no `forbidOnly` (informational: it follows the
repo's own gaps). `cannot_fail`: `pytest.skip(...)`/`skipTest` in a bare `except` or one catching `Exception` around
more than imports, or under `if <x>.returncode != 0` / `if not ok` (a specific error, such as `OSError` around a
symlink, is an environment probe and never counted); and test files that `importorskip` (or `find_spec(...) is None`)
a package only an optional-dependency extra provides that no CI install line installs (`pip install .[x]`,
`uv sync --extra x`, `poetry install -E x`), read through `uv.lock` so a package another installed dependency pulls
in counts as installed; nothing without a `uv.lock`, with `--all-extras`, tox, nox, hatch or pdm, or when a
requirements file, a dependency group or the main dependencies name the package. No coverage-floor finding.

**Findings, 0.37 (ranking, defaults, credit).** The headline and `## Findings` share one order (`findings.GROUPS`;
the old kind order above only picks which findings are kept): 1. a gate that cannot fail, never runs, or runs only
after the code has landed (`ci_triggers`, `not_in_ci`, `gate_after_merge`, `gate_conditional`, `gate_recorded`,
`gate_no_test`, `cannot_fail`, `tests_unreached`, a commented-out check, and among the gaps a failing in-CI check);
2. suppressions that silence nothing and checker reach (`dead_suppression`, the dead nolint line, `checker_reach`,
`partial_scope`, `inert_linter`, a lint or tsc run narrower than its component); 3. code with no tests at all
(`no_tests`) and, among the gaps, a missing linter or type checker on a component with code; 4. strictness, pins and
harness (`runner_strictness`, `strict_holes`, warnings that never fail, unused-code rules off, `unpinned_linter`,
`agent_harness`, `tracked_junk`); 5. everything else, in the old order, with `unowned_package`, `no_test_prompt`,
the suppression count and `prose_rule` (every one, outside the caps) last. An uncertain or informational finding, and anything
about a component with no code (shell scripts, docs, config: `code_files`, files of a language other than shell, is
0) is group 5. Within a group the item about the most code comes first (a finding naming no component is about all
of it), then the larger count in its headline, a finding before a gap. `Worth doing first` is the top item when it is
a finding of groups 1 to 4 (its cost class from the table when its kind has one); an optional strictness change or
a component that ships no code is never first. A finding that stands for a failing check (`covers` in `audit.json`:
a configured tool CI does not run, test files CI never runs, no tests at all) is the only place that gap shows: it is
left out of Next steps and Top gaps. Gaps of one check, detail and remedy are one headline item naming every
component. Findings of one kind that say the same thing of single components with a count (`dead_suppression`,
`runner_strictness`, `cannot_fail`, the dead nolint line) are one line: the total, then each component's count, the
largest one's remedy and evidence (`parts` keeps each text).

`gate_after_merge` also fires when an agent instruction file tells agents to commit, push or merge straight to the
default branch (never a ban of it, nor a sentence about force-pushes, releases, hotfixes or tags) and no pre-commit,
husky or lefthook hook config runs lint, type checks or tests, while a GitHub workflow runs one: `nothing checks a
change before it is on main ...: add a pre-push hook running <the CI gate commands>`, citing the instruction line;
it stands for the after-merge `ci_triggers` findings, which are then left out. Such an instruction, a contributing
guide's "we do not accept pull requests", or an instruction file saying there are no pull requests or reviews (a
solo project) makes the review checks not applicable (`the repository takes no pull requests (<file>:<line>)`):
no `unowned_package` or `no_test_prompt` finding, no review-process lines in `--full`, and one line saying why. A
test file a `not_in_ci` or `no_tests` finding counts is a code file (a README or data file in a test folder is
none). A missing linter's or type checker's remedy names the tool: ruff, mypy or pyright, ESLint or oxlint, tsc,
golangci-lint, or by the component's main language clippy, ShellCheck, detekt or ktlint, SwiftLint, RuboCop. A
`prose_rule` is left out when it states a threshold (a number after a comparison: `more than 200 ms`, `under 50
lines`), when the lint config already quotes every name it bans, or when a check script CI runs (named for check, lint,
verify, guard, enforce or test) or a test file named for rules, conventions, guards, bans, boundaries or architecture
quotes every code span it names that reads as code (four characters or more: `response_model`, not `value`). A ban of an import or a global it names says `the repo breaks it now: N files (...)` or `nothing in
the repo breaks it yet`, from a search of the stack's source (none over 3000 files). A rule against a dotted call (`Never call
`sqlite3.connect`` or `No `fmt.Println` outside `cmd/``) counts the files that call it now, in Python, TypeScript
or Go source; a folder the rule exempts (`outside`, `except`, `only in` a backquoted folder) is not counted. `## Already enforced here`
leaves out an import guard whose file belongs to a component that fails `l1.boundaries_declared`.

`prose_rule` quotes the whole sentence that holds the rule word, from its list item or paragraph
joined across wrapped lines, never a fragment; a sentence over 220 characters gives none, and each sentence is quoted
once per file. An instruction file that is a symlink to another one (`.cursorrules` -> `AGENTS.md`) is read once.
Lines about process or how an agent works give none: git hooks or `--no-verify`, out-of-task or unrelated changes,
privacy, releases, "always run" or "do not run" a command, "before committing", or a code span that is a command line
(`fallow fix`); the item's lead-in (`**Commit gate.**`) counts too. A rule whose own list item names what enforces it
gives none: a test file, a CI file or a script (under `scripts/`) of the repo, "enforced by", "checked by", "fails
on", a lint rule (`no-x`, `plugin/rule`) the lint config quotes, or a Go idiom whose golangci-lint linter is on
(`t.Parallel` and paralleltest or tparallel, `package x_test` and testpackage, `time.Sleep` and forbidigo). Rules
naming a ban come first, then firm rules naming an import, package, API or file pattern (a code span that reads as
code, or those words), then other firm rules, then other rules naming one.

**Findings, 0.38 (computed precision).** A `prose_rule` (other than a named import ban, which carries its snippet)
is shown only when (a) the sentence is an instruction: its rule word opens a clause (`Never x`, `...; do not y`) or
is `must` outside a relative clause (`what must survive` describes), and it is not about running a tool (every code
span a tool: `` `mypy` must pass ``), where to write documentation (`in the README`), what an agent assumes, claims or
waits for, or what a human confirms, nor the paragraph right under a toml, yaml or json sample (the product's
documentation); (b) a code span, path or identifier it names (`fooBar`, `foo_bar`, `api0`) is found in the repo's
code or config (never its prose) or its paths; and (c) nothing enforces it: besides the 0.37 guards, a check script in
a folder named for checks (`tools/lint/x.mjs`) holding a span full of punctuation (`#[test]`, regex escapes
dropped), a test function named for a span (`pii` and `test_keys_carry_pii_segment`), or a clippy lint at warn,
deny or forbid in a Cargo.toml's `[lints]` for the Rust idiom it names (a bare `#[allow]` and `allow_attributes`,
`.unwrap()` and `unwrap_used`). A gofmt line in a step that also captures gofmt's output, exits non-zero, tests a
string (`test -z`, `[ -n`) or runs `git diff --exit-code` is a gate, not "gates nothing". The ESLint warn-rule
finding names no component the flat config's `files` leave out (a `tseslint.config({...}, ...)` call is read like
an array). The missing-linter remedy's language breaks a tie toward code over a build script, then by name, never
by hash order. A gitignored CLAUDE.md or AGENTS.md is no `agent_harness` finding when its ignore line sits in a block
with a comment; otherwise the finding is informational (group 5).

**Checks, 0.38 (computed precision).** `l2.linter_configured`: an ESLint flat config written as a
`tseslint.config({...}, ...)` call is read like an array, so blocks whose `files` match none of a component's sources
configure no linter for it; `helm lint` and `ct lint` lint charts, never a code stack's component. `l3.verify_in_ci`:
a run whose pytest `--ignore` / `--ignore-glob`, vitest `test.exclude` or jest `testPathIgnorePatterns` leaves out
every test file of the component earns it no pass from that run; a component whose only tests follow another naming
(`scripts/test-links.mjs`, `x_test.sh`) and assert something is unknown, not na. A generic-stack C/C++ component whose
sources a Dockerfile or Makefile compiles by name has that compiler as its type checker (strict with `-Werror`), so
`l2.typechecker_in_ci` is scored. Review checks: a contributing guide refusing outside or community pull requests
makes only `review.pr_template` not applicable (no template advice); all four are not applicable only when the team
itself works without pull requests (an instruction file says so, or the guide turns them off naming no outsiders) and
no pull request template, CODEOWNERS file or pull request check job says otherwise; an instruction to push straight
to the default branch always counts.

**Findings, 0.37 (the gap hunt).** The audit skill's hunt step (step 4 of `/slop-dr:audit`) has the agent read the
repository for gates that do not bite, in ten classes: a checks that run too late or only by choice, b tests no CI
command selects, c steps that cannot fail, d configured tools nothing runs, e partial reach, f unguarded expected
files and check scripts, g path filters that skip, h untested versions and unpinned tools, i prose rules nothing
checks, j no end-to-end run. It records each in `.slop-dr/hunt.json` with file:line evidence, a count, one remedy,
an effort (S, M, L) and a confidence (certain, likely); the format is under [the gap hunt](commands.md#the-gap-hunt).
Each audit re-checks every entry's evidence as it re-checks a declaration (file listed, line in range, each
backquoted snippet within 3 lines) and never shows one whose evidence does not resolve: it lists it, with why,
under `## Hunt entries not shown`. A valid entry is a `hunt` finding ranked in the groups above: classes a to d in
group 1, e in group 2, f to h in group 4 (group 2 when certain and about 10 or more), i and j last and never first.
It ends `(from the hunt: <confidence>, effort <effort>)`, can be `Worth doing first (<effort>)`, and is merged into
a computed finding of the same group that cites the same file within 3 lines (`; also from the hunt: <claim>`). A dry
run, which writes nothing, holds no entries and says so in the line above `Not shown:`. An entry citing a file
that changed after `.slop-dr/hunt.json` was last committed (committed later, or edited and not yet committed) may
be fixed: it reads `(from the hunt; re-check)`, ranks last and never leads, even when `lead.json` picks it; a hunt
file not yet committed is taken as fresh. Known limit: the hunt is the
agent's reading, so its quality is the model's; the audit checks that the evidence exists, not that the claim is
right. Hunt entries never change a check or a level.

**Findings, 0.38 (ranking and the lead).** Within a group the larger count comes first (tests, files or comments
the fact covers, a hunt entry's `count` alike), then the more code, then the smaller hunt effort; `Worth doing
first` is the top item whatever its effort, with its cost label (never an `untested_release`, which is group 1
since 0.38 and may be a next step). A configured-but-unrun auxiliary tool (knip and other unused-code finders,
commitlint, formatters, spell checkers) is group 4; tests of examples, samples, demos, templates, benchmarks, docs
or vendored code are group 5, read from the finding's first clause. `N test files, never run in CI` and `<tool>
configured but not run in CI` for several components are one line with the total (`13 components (a, b and more):
49 test files, never run in CI`), ranked by it. A component holding half the repository's code or more with no type
checker config at all leads when every group 1 and 2 item is about less code, and else is the headline's third item
at the latest. A `gate_conditional` naming one check is left out when the workflow explains its condition (a
comment beside the `if:` naming cost, an optional or opt-in run, a benchmark; or a benchmark or perf job or
workflow name, `bite_rank.deliberate`, which the hunt shares). New findings (`bite_rank`): a pull request workflow
job whose step exits 1 without a label, with test or check jobs that need it (`N test and check jobs in ci.yml run
only with the run-ci label`, `gate_conditional`, group 1); semgrep run without `--error` (not `semgrep ci`) and
zizmor-action without `advanced-security: false` (`cannot_fail`, group 1, no longer "not graded");
`unreasoned_suppression` (group 2): 25 or more bare `# noqa`, `# type: ignore` without a code, `eslint-disable`
without a `--` description or `#[allow]` without `reason =` in the team's own source (tests, examples, docs,
scripts, vendored and generated files aside), naming per kind the rule that would demand a reason (ruff PGH004 and
PGH003, mypy `ignore-without-code`, `eslint-comments/require-description`, clippy
`allow_attributes_without_reason`), only where the repo has that linter and no config or CI line names the rule.

**Findings, 0.37 (defects the gate found).** `cannot_fail` skips count only when the call the `try` (or the result
the `returncode`/`not ok` test reads) guards is the project's own code: a name the test imports from the
component's own packages, its console script or `python -m <package>` in a subprocess, or its CLI in `invoke`. A
probe of the environment (any other call: an import, `shutil.which`, `docker info`, a service), a fixture, a
`skip_`/`require_`/`has_`/`check_` helper or `setUp`, and a skip whose message says "not available", "requires",
"permission" and the like are never counted; the finding is group 4 unless three or more files show it. The extras
skip finding also reads Dockerfiles and Containerfiles (continued lines joined), and says nothing when CI builds or
runs a container whose build file is not in the repo. Ruff selectors match by ruff's own rule: a selector names the
longest linter prefix it starts with and selects only that linter's codes (`B` never selects `BLE`, `E` never `EM`;
`C` and `T` are ruff's two aggregates), and a `noqa` code that `per-file-ignores` or `extend-per-file-ignores`
already ignores for the comment's file (a pattern on the path, a folder above it, or a slash-free base name) counts
as dead too. A headline step for a declared result names the check and the first file its evidence cites
(`npm-a, npm-b: linter in CI fails (declared) (ci.yml:30)`), never the bare result; a `not run in CI` finding takes
its tool from the first known tool the declared evidence names, and is left out when the configured check fails.
Within group 1, most of a suite never running (`N of M test files run` with N under a tenth of M or a hundred or
more not run, or a hundred or more test files never run) comes first; pre-commit hooks that only format or tidy
files (whitespace, end of file, ruff-format, black, prettier ...) not mirrored in CI are group 5 and the last line
of the order (`pre-commit formatting hooks run in no CI workflow`): never `Worth doing first`, not even as a
`lead.json` pick, and they do not stop the `Lint, types and tests gate every component in CI.` line. The "N of M test files run" remedy names the CI pytest command and the
command to add (`add a CI step running pytest tests/integration`), and the line is left out when a CI pytest run
selects by marker or keyword (`-m`, `-k`), a plugin (`-p x`, not `-p no:x`), `--deselect` or an expression or
variable. A gate line of group 1 is never cut by the per-kind or total cap. `configs not run` findings ignore a
declared result's evidence when deciding whether the checker is already the credited one. One reader
(`bite_gate.no_prs_said`) decides "the team takes no pull requests" for the review checks and `gate_after_merge`:
a solo project, "no pull requests/PRs" said outright, "skip the PR workflow", or an instruction to commit, push or
merge directly or straight to the default branch, also after a bolded lead-in (`**Skip the PR workflow** - ...`).
A file is a test file for these counts only when it holds a test (a pytest or unittest function or class, a JS
`test(`/`it(`/`describe(`, a Go `Test`/`Benchmark`/`Fuzz` func, a Rust `#[test]`); also for the `N of M test files`
share in `l3.verify_in_ci`'s detail. `checker_reach` leaves out folders every checker's own config excludes (mypy
`exclude`, pyright `exclude`/`ignore`) and names every unchecked folder; the pyright `type: ignore[...]` finding
counts only comments in files pyright's config reads, and says how many more sit in files it leaves out when they are
most. An Oxlint `ignorePatterns` written as a name the vite-plus config binds to an array is read, gitignore style:
the last matching pattern decides, a `!` pattern takes a path back, never one under a folder left out; a component
those patterns leave out entirely has no Oxlint config (`l2.linter_configured`). A Python test named for its subject
(not for rules) counts for `l2.custom_rules_present` when it walks the component's own source (folders holding at
least half of it), checks a named construct (`isinstance(node, ast.X)` and a `.id`/`.attr`/`.name` comparison) and
asserts none was found (`assert not found`, `== []`, `len(...) == 0`), with the fixture and temporary-folder
exclusions kept.

**Checks, after 0.39 (judged round).** `l1.banned_api_list`, `l2.custom_rules_present`, `l1.boundaries_declared` (Go):
a golangci-lint config above a component's own `go.mod` counts only through a golangci-lint run in that module; with
CI read and no such run seen (golangci-lint only in a continue-on-error job, or only in a local recipe), they are
unknown. `l3.verify_in_ci`: a test run whose working directory the audit cannot place at all (`${{ matrix.dir }}` from
a matrix built at run time) is credited to no component and makes the check unknown; a pytest run whose named paths
hold none of the component's files (a path outside the file list, an excluded `docs/` test) runs none of its tests.
`l2.typechecker_in_ci`: `tsup-node` is tsup. `l2.typechecker_strict`: mypy overrides that turn strict on for every
file of the package the nearest `pyproject.toml`'s `[project] name` names (a folder of that import name holding
`__init__.py`) are strict for the component; the detail says its other files (tests, examples) are not, and an
override relaxing strict is judged on the package's files.

## Adopting Slop Doctor

Some gaps are about adopting Slop Doctor itself, not about the repo: `l1.suppressions_ratcheted`,
`l2.ratchet_in_ci`, every `l3.*` check, and the observed `review.tier_in_ci`. In `audit.json`
each gap carries `"adoption": true` or `false`, and `config_committed` says whether git tracks
`.slop-dr/config.json`.

Until the config is committed (always, in a dry run), these gaps are listed apart, under
`## Adopting Slop Doctor` after Top gaps, with a failing `review.tier_in_ci` numbered after them. They are then in
neither the headline's next steps nor Top gaps, and `review.tier_in_ci` leaves Review process.
With no finding, no other gap, and no unknown check, the headline says `Next steps: none
outside Adopting Slop Doctor.` Once
the config is committed, they join Top gaps as usual.

`## Adopting Slop Doctor` is shown only with `--full`, as are (since 0.36, whether or not the config is committed)
the Guardrails table, Next steps, `## Review process (observed)`, `## Since the last audit`, `## What can be
exercised`, `## Code outside its component's stack` and Metrics: the report ends with `Not shown: the Guardrails
table and its next steps, <n> adoption steps, <m> review-process checks and the metrics (see audit.json, or
--full).` This holds for every repo alike, never by its authors or team size. A failing `review.codeowners` (when the
team uses pull requests) is named on a line of its own just above: `CODEOWNERS (`review.codeowners`, observed): <detail>.` `audit.json` keeps everything, and
`slopdr audit --full` (or `--dry-run --full`) shows the sections and every metric. The
`unowned_package` and `no_test_prompt` findings stay under Findings.

## Other sections of the report

| Section | Shown when | What it says |
|---|---|---|
| Warnings | There is one | Problems that are not scored: a config drafted anew while `.slop-dr/baseline/` or `.slop-dr/ledger/` holds files of an earlier adoption (the old config was likely deleted: restore it from git); a ratchet that runs only on pull requests while other workflows run on push; CI jobs that are conditional (`if:`), which count but whose passes are marked `(in a conditional job)`, while a job whose condition is false or names only another event does not count; steps or jobs marked `continue-on-error`, workflows that run only on manual or scheduled triggers, and workflows that run only on other events (`1 workflow runs on issues, not on push or pull request, and is not counted: <file>`, one line per set of events; a workflow whose only push is of tags: `1 workflow runs only on pushed tags (a release, after the merge) and is not counted: <file>`), which are not counted; a verification skill that is git-ignored; a component whose stack has no adapter; an `exclude` glob or a component `paths` glob that matches no file in the repository (`Component 'web' "paths" glob 'web/src/**' matches no file in the repository; check its spelling.`), usually a typo or a moved folder. |
| Next steps | With `--full` (the rows below Declared too): a layer is below 3 and a check in it fails | For each layer, the failing checks at the lowest failing rung, such as `svc layer 2 -> level 1: l2.typechecker_configured`. Components that need the same step share one line, as in `api, web layer 1 -> level 1: l1.banned_api_list`. For a component whose only scored layer 3 check is `l3.verify_in_ci`, the line reads `svc layer 3: l3.verify_in_ci (tests not run in CI)`. When an unknown check sits at or below that rung, the line reads `svc layer 2: l2.typechecker_configured (the level stays at 0 until the checks under Could not tell are settled)`. A layer held only by unknown checks has no line. Observed checks are left out. |
| Could not tell | A scored check is `unknown` | One line per check with why and how to tell the audit, then a note that they hold the level but are not failures. See [Could not tell](#could-not-tell). |
| Declared | The config has a `declared` entry | One line per declaration with its status and evidence. See [Declared](#declared). |
| Review process (observed) | With `--full` | One line per observed check, as ``- `review.codeowners` (observed): fail: <detail>. <remedy>``, then a note that observed checks do not affect the levels. See [review process](#review-process-observed). |
| Since the last audit | Something changed | Each cell whose counts or level moved, and each check that newly passes or newly fails, compared with the last audit that differed, and the commit that audit was made at; never with an audit made at a commit that is not HEAD or an ancestor of it (one from another branch). Components that are new or gone are listed once as such, not as regressions; a check that was absent or not applicable before (a kind was set, a tool configured) is `- now applicable (<result>): <component> <id>`, not newly failing. A rule check (`l1.banned_api_list`, `l1.boundaries_declared`, `l2.custom_rules_present`) that newly fails is shown in the headline and Top gaps even when no finding names a candidate for it. An observed check is never listed as newly passing or failing; a change in its result shows as `- observed: <id> <before> -> <after>` (with the component name first for a per-component check). An audit written before 0.6.0 has no review results, so the first 0.6.0 run shows no observed changes. Re-running with nothing new keeps showing it. |
| What can be exercised | A component has well-formed maps | How many mapped behaviours can be exercised in the standard setup, and how many cannot, by reason code. It comes from the `unreachable:` list in each map file and does not change a level. |
| Code outside its component's stack | There is any | Per component, the count of code files, by extension, that its stack does not read, such as Kotlin files inside a Python component. Give that code its own component. |

`audit.json` carries the same as `warnings`, `review_process`, `changes` (with an `observed`
list of `{component, id, before, after}`, where `component` is `null` for a repo-wide check),
`unsupported`, and a `reachable` object per component. It also has `findings`, a list of
`{kind, component, text, headline, evidence}` in rank order (`component` is `null` when a
finding names several or none; `headline` is the short form the report's headline shows),
`declared` (see [Declared](#declared)), and `config_committed`.

## Observed suppression patterns

The stack adapters' suppression patterns for test skips, expected failures, focused tests, and
retries are marked `"observed": true`. The ratchet lists their new hits under `OBSERVED` and
never fails on them (see [`check.py`](commands.md#checkpy)), and the audit leaves them out of
the suppression-comments metric and out of `l1.suppressions_ratcheted`.

They stay observed by default: unlike a `# noqa`, a skip or an expected failure is often the
right call (a platform `skipif`, an optional dependency), so failing every new one would fail
ordinary pull requests in most repos. A repo whose own rule forbids them (`never skip a test`)
names the patterns in the config's [`enforce_patterns`](configuration.md#top-level-keys), for
example `["test-skip-py", "test-xfail-py"]`, after baselining the existing hits; the ratchet
then fails on each new one, as it does for the other patterns. A pattern named there counts like
the others everywhere: in the suppression-comments metric, in `l1.suppressions_ratcheted` (its
hits need a baseline), in the suppression hot spots, and in `slopdr vendor`'s notes and upgrade
baselines; `slopdr garden` no longer lists it under Observed.

| Pattern | Files | Catches |
|---|---|---|
| `test-skip-py` | `*.py` | `pytest.skip(`, `pytest.mark.skip`, `pytest.mark.skipif` (with or without `@`), `@unittest.skip`, `skipIf`, `skipUnless`, bare `@skip...`, `.skipTest(`, `raise SkipTest` |
| `test-xfail-py` | `*.py` | `pytest.mark.xfail`, `pytest.xfail(`, `@expectedFailure` |
| `test-retry-py` | `*.py` | `pytest.mark.flaky`, `@flaky`, `--reruns` |
| `test-retry-py-config` | `pytest.ini`, `pyproject.toml`, `setup.cfg`, `tox.ini` | `--reruns`, and a `reruns =` line |
| `test-skip-js` | `*.ts`, `*.tsx`, `*.js`, `*.jsx`, `*.mjs`, `*.cjs`, `*.mts`, `*.cts` | `.skip`, `.skipIf`, `.fixme` on `it`, `test`, `describe`, `context`, `suite`; `xit(`, `xdescribe(`, `xtest(` |
| `test-only-js` | the same | `.only` on `it`, `test`, `describe`, `context`, `suite`; `fit(`, `fdescribe(` |
| `test-retry-js` | the same | `jest.retryTimes(`, `this.retries(`, `.configure({ ... retries:` |
| `test-retry-js-config` | `playwright.config.*`, `vitest.config.*`, `jest.config.*`, `cypress.config.*` | `retries:`, `retry:` |
| `test-skip-rs` | `*.rs` | `#[ignore` |
| `test-skip-go` | `*_test.go` | `t.`, `b.`, or `tb.` followed by `Skip(`, `Skipf(`, `SkipNow(` |

A comment line that mentions one of these (`# pytest.skip(...)`) also counts. Not caught:
vitest's per-test `{ retry: N }` option, retry flags in `package.json` scripts, a Go test whose
`*testing.T` has another name, and `it.todo`, which is left out on purpose.

## Metrics

| Metric | How it is computed |
|---|---|
| Suppression comments | Lines matching the suppression patterns of the stacks in use, outside `.slop-dr/`. The generic stack counts `ast-grep-ignore`, Kotlin and Java `@Suppress`, Rust `#[allow(...)]` and `#[expect(...)]`, Swift `swiftlint:disable`, Go `//nolint`, and `# shellcheck disable`. Observed patterns are not counted. Four kinds of hit are not counted. Type-test files, because their `@ts-expect-error` lines are assertions: `*.test-d.*` (`.ts`, `.tsx`, `.js`, and the like), a JS or TS test file named for types: `type` or `types` starts the name or a word of it just before `.test.` (`types.test.ts`, `api-types.test.ts`, `middlewareTypes.test.tsx`; not `prototype.test.ts`), files in a `dts-test/`, `type-tests/`, `types-tests/`, `test/types/`, or `tests/types/` folder, a JS or TS test file in any `type` or `types` folder, and any JS or TS test file (by the test-file names of `l3.verify_in_ci`) that uses `expectTypeOf`, `assertType`, `expectType`, or `expectError` and calls no `describe(`, `it(`, or `test(`. In any JS or TS test file, a `@ts-expect-error` or `@ts-ignore` whose next code line uses one of those type assertions is not counted either. Test data, under `__fixtures__/`, `testdata/`, `test/data/`, `tests/data/`, `test/fixtures/`, or `tests/fixtures/` at any depth. A Rust hit inside a `quote!` or `quote_spanned!` body: proc-macro output the crate emits for its users. And a hit whose every match on its line sits inside a one-line string literal; a `#`, `//`, or `/*` before the match starts a comment, so that hit still counts. A match inside a multi-line string or docstring still counts. This also holds for the per-component counts, `l1.suppressions_ratcheted`, and the `suppressions` hot-spot finding. The vendored ratchet (`check.py`) still counts all of them, so the ratchet's suppression baseline includes them. |
| Prose instruction lines | Bullet and numbered list lines, outside fenced code blocks, in the agent instruction files: every `CLAUDE.md`, and every `AGENTS.md` in any case (`Agents.md`, `agents.md`), at any depth; `.github/copilot-instructions.md`, `.cursorrules`, and `.windsurfrules`; and every file under `.claude/rules/` and `.cursor/rules/`. It counts list lines, not rules, so descriptive bullets are included. |
| Ledger entries | Files in `.slop-dr/ledger/`. |
| Ledger share at rung 1 to 3 | The share of ledger entries enforced by a type, a rule, or a helper with a rule. |
| Revert rate | The share of the last `revert_window` commits on `origin/HEAD` (else `HEAD`) that are reverts: a `This reverts commit <sha>` line whose sha is an ancestor of the reverting commit (`git merge-base --is-ancestor`), or a `Revert "..."` subject with no `This reverts commit` line at all. A squash-merged pull request whose body keeps the line for a commit squashed away, or for one on a side branch, counts as no revert, whatever its subject. `audit.md` shows the repo's figure; `audit.json` also has one per component. On a shallow clone, the history metrics read `(shallow clone: <n> commits read)` in place of `(last <n>)`, and `audit.json` has `metrics.shallow_commits` with the commits read (`null` when the clone is not shallow). |
| Reverts answered | Over the same commits, the reverts with a `This reverts commit <sha>` line that names an ancestor, as above, and how many of them a ledger entry answers. An entry answers a revert when its `source_ref` holds a 7 to 40 hex token that is a prefix of the revert commit or of the reverted commit; when the revert line gives the reverted commit as a short sha, a longer token starting with it counts too. Any entry counts, whatever its rung. `audit.md` shows `Reverts answered by a ledger entry (last N): m of n`; `audit.json` has `reverts_answered` with `reverts` and `answered`. A `Revert "..."` subject with no `This reverts commit` line counts toward the revert rate but not here, so the two counts can differ. It changes no level. To answer a revert, encode its correction with `--source-ref <sha>`; [`slopdr harvest`](commands.md#slopdr-harvest) lists the reverts and whether each is answered. |
| Verified commits | Over the last `revert_window` commits on `HEAD`, merge commits left out (a merge still uses one place in the window): how many carry a `Slop-Dr-Verified: proven` trailer whose `tree=` is the commit's own tree. `audit.md` shows `Verified commits (last N): m of n carry proven evidence for their own tree (k stamped; merge commits skipped)`, where `k` counts any trailer line; `audit.json` has `verified_commits` with `commits`, `stamped` (any trailer line), `matching` (any result, own tree), `proven` (result `proven`, own tree), and `none` (trailers whose result is `none`). When a message has several trailer lines, the last counts. See [the trailer](verification.md#the-commit-trailer). It changes no level. |

## What the audit does not tell you

- Whether a configured rule is a good rule.
- Whether a `verify` command is a real end-to-end suite or only a type check. `verify.e2e` is the team's own declaration.
- Whether a CI job that runs a tool passes.
- Whether a tool declared in `tools` is set up well. It only checks that CI runs it.
- Whether a `declared` result is right. It only checks that the file, the line, and the quoted
  text are still there.
- Whether model settings other than the model names are pinned.
- Whether a suppression comment still suppresses anything. Dead ones are counted too.
- Anything about code quality. Record that kind of finding in `.slop-dr/judgement.md`.
