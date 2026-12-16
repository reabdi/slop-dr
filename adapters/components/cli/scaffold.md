# CLI component: setting up verification

Use this for each component with `"kind": "cli"` in `.slop-dr/config.json`: a command-line tool
that a person or a script runs with arguments, input, environment and starting files, and that
answers with output, an exit code, and files it writes. Below, `<component>` is the component's
`name` in the config, and every command runs from the repository root. The templates named below
are in the `templates/` directory beside this file.

The goal is that every command's observable result is pinned, so a change shows as a diff. You
will assess what the repo already pins, wrap its existing golden suite as it is, add a `--help`
snapshot and scripted cases only where nothing pins them yet, and then measure and harden one gap
at a time. The audit's `l3.cli_*` checks grade the result from committed files only:

| Check | Rung | Passes when |
|---|---|---|
| `l3.cli_runs_present` | 1 | a test file shows a snapshot or golden signal, or at least one valid scripted case exists |
| `l3.cli_interface_snapshot` | 2 | a `verify.snapshots` entry, or `commands.drift`, is set |
| `l3.cli_cases_valid` | 2 | every case file in `verify.cases_dir` passes the runner's rules and its expected output file is tracked (not applicable without `verify.cases_dir`) |
| `l3.cli_error_cases` | 3 | a case expects a non-zero exit, or a test asserts one |
| `l3.cli_stable` | 3 | `measured.json` shows 3 or more `ci` runs with nothing unstable |
| `l3.cli_sabotage_caught` | 3 | every recorded sabotage mutation was caught |

## What holds throughout

**The existing suite stays as it is.** Golden files, snapshots (`__snapshots__/`, `*.snap`,
`*.trycmd`, `*.txtar`, `*.bats`), expected-output folders and the tests that compare them are the
team's work and encode decisions you cannot see. Never edit, regenerate, reformat, or re-record
them, and never run a suite's update mode (`--snapshot-update`, `--force-regen`, `-u`,
`TRYCMD=overwrite`, `UPDATE_SNAPSHOTS=1`). You add files next to them: a snapshot entry, case
files, a skill. When something in the suite looks wrong, report it to the person rather than
fixing it.

**A drift command writes no tracked file.** It generates into a temporary folder (`mktemp -d`)
and compares that with the committed file, failing on a difference. A step that regenerates in
place, then diffs, rewrites the team's files on every `verify.py ci` run. Four seen in real repos:
pipx's `tox -e man` rewrites `docs/man/pipx.1.rst`; authentik's `make gen-build` rewrites
`schema.yml` and writes a database; medusa's `medusa-oas` writes the committed specs; twenty's
migration generator writes a new migration and edits a constant. Read the command and what it
calls before you register it; when it writes tracked files, wrap it so it writes to the temporary
folder, or register nothing and tell the person. In CI the same step is fine (the checkout is
thrown away), and the audit credits a CI job that regenerates and runs `git diff --exit-code` on
the result in the same job.

**Edits to existing files wait for consent.** A harden step that changes a file the team already
has (a dependency manifest, a lockfile, route annotations, a regenerated client or contract) says
which files it changes and waits for the person's yes before it touches them.

**Output stays where it is.** Whether the component is sensitive is its `sensitive` flag in the
config (true by default); treat it as sensitive unless the flag is false. A sensitive tool's
output may show confidential data. For such a component:

- When you run the tool or its suite directly, send the output to a file under
  `.slop-dr/evidence/` (git ignores it; `mkdir -p .slop-dr/evidence` first) and read only what you
  need. Talk about runs by case id, command name, exit code and counts.
- Every case you write is invented from scratch: made-up names, values and files. A real input
  file with a few values changed is not invented; do not produce one.
- `verify.py` already prints only case ids and the parts that differ for this component, and
  writes no diff.

## A partial setup is fine

When a step cannot be done today, register what does work, leave the rest unset, and tell the
person which audit check stays a gap and why. The audit shows what remains.

| What you could not do | What to register | Gaps that remain |
|---|---|---|
| A `--help` snapshot (the tool has no help output, or it is not stable even with the fixes in step 3) | the suite and any cases | `l3.cli_interface_snapshot` |
| Scripted cases (the person does not want them, or the tool is interactive: prompts, a TUI) | the suite and the snapshot | `l3.cli_runs_present` if the suite has no golden signal; `l3.cli_error_cases` if no test asserts a non-zero exit |
| An error case (every bad argument exits 0 or crashes today) | the success cases | `l3.cli_error_cases`; report the behaviour as a finding |
| Run the tool from a temporary directory (it needs a service, a device, or a checkout) | the suite and the snapshot | the cases it would have had |
| Measure (no time, or the suite takes too long to run three times) | everything else | `l3.cli_stable`, `l3.cli_sabotage_caught` |

## 1. Assess what already exists

Find out how the tool is pinned today, changing nothing. Report what you find before you change
anything.

- **How the tool is invoked.** Read the entry points: `[project.scripts]` in `pyproject.toml`,
  `bin` in `package.json`, `cmd/` or `main.go`, `[[bin]]` in `Cargo.toml`, a `bin/` script. Note
  the exact command a person runs from the repository root, such as `uv run mytool`,
  `node bin/cli.js`, or `cargo run -q --`. List the commands and subcommands from its top-level
  `--help`.
- **A golden or snapshot suite.** Look for `syrupy`, `pytest-snapshot`, `snapshottest`,
  `pytest-regressions`, `approvaltests`, Jest or Vitest `toMatchSnapshot`, `trycmd`, `snapbox`,
  `testscript` (`*.txtar`), `bats` (`*.bats`), click or typer `CliRunner`, and expected-output
  folders such as `tests/expected/` or `testdata/`. Note the exact command the team runs and
  which commands it reaches.
- **Help text already pinned.** Search the suite's snapshots and goldens for the tool's usage
  line (`usage:` or `Usage:`). Help text the suite already snapshots counts; step 3 adds no second
  snapshot for it. The audit credits such a suite for `l3.cli_interface_snapshot` when a snapshot
  test runs `--help` or reads the usage (commitizen's `file_regression` of each command's `--help`,
  npm's `t.matchSnapshot(npm.usage)`).
- **Error paths.** Look for tests that assert a non-zero exit: `exit_code != 0`,
  `exit_code == 2`, `.returncode`, `assert run_cli([...]) == 1`, `t.equal(process.exitCode, 1)`,
  `assert_failure`, `code(2)`, `[exitcode: 1]`, testscript's `! exec`. `pytest.raises(SystemExit)`
  around `--help` or `--version` is not one: those exit 0.
- **The audit's view.** Run the audit with the CLI path the verify-init skill gives, then print
  this component's rows:

  ```bash
  slopdr audit --repo .
  python3 -c 'import json,sys; [print(k["id"], k["result"], k["detail"]) for c in json.load(open(".slop-dr/audit.json"))["components"] if c["name"] == sys.argv[1] for k in c["checks"] if k["id"].startswith("l3.cli_")]' <component>
  ```

  An `unknown` row means the asset scan could not read some test files (Go, Rust, shell). Read
  them yourself. When one pins the tool's output or asserts a non-zero exit, tell the person; they
  settle the row with a `declared` entry (see `/slop-dr:audit`), pointing at the file and line.

Report to the person, as a short table: each command, whether the suite pins its output, whether
it pins an error path, and whether its help is snapshotted. The commands with no pin at all are
the candidates for step 4. Do not run a sensitive tool's suite to find out; read it.

## 2. Wrap the existing suite

Register the repo's commands exactly as the team runs them, in the component's entry in
`.slop-dr/config.json`. `templates/component.json` shows a whole entry.

- `commands.doctor`: a quick command that succeeds only when the tool is built and starts, such
  as `uv run mytool --version` or `node bin/cli.js --help`. Every component needs one; `prove`
  runs it before it trusts any evidence (`l3.doctor_command`).
- `commands.verify`: the golden suite's command from step 1, as it is (`uv run pytest tests/cli`,
  `npm test -- cli`, `cargo test --test cli`). When there is no golden suite, use the tool's unit
  tests if it has any; `/slop-dr:prove` cannot reach `proven` for this component without
  `commands.verify`.
- `commands.drift`: only when the repo already runs a check that its interface matches a
  committed description (a generated man page or docs page compared in CI), and only when that
  check writes no tracked file (see above: pipx's `tox -e man` rewrites the man page). It counts
  for `l3.cli_interface_snapshot`.

Keep the file strict JSON (`python3 -m json.tool .slop-dr/config.json >/dev/null`).

## 3. Snapshot the interface

Skip this step when the suite already snapshots the help of every command (step 1); the audit
credits that suite, and step 8 sends you back here only for the commands it misses. Otherwise add
one `verify.snapshots` entry: `{"name", "command", "file"}`. `verify.py ci` runs `command` from
the repository root through the shell and passes when it exits 0 and prints exactly the committed
`file` (line endings normalised). `verify.py` never writes `file`; you write it once now, and a
person updates it as a reviewed change whenever the interface changes on purpose.

Make the command print the help of every command, each under a header line, as in
`templates/component.json`:

```json
{"name": "help",
 "command": "for c in '' init check; do echo \"== mytool $c --help\"; COLUMNS=80 NO_COLOR=1 TERM=dumb uv run mytool $c --help; done",
 "file": ".slop-dr/verify/<component>/help.txt"}
```

List every command and subcommand from step 1; one entry for all is easier to review than one
per command. `COLUMNS=80`, `NO_COLOR=1` and `TERM=dumb` stop the output changing with the
terminal: argparse, click, typer and rich wrap to the terminal width and colour their output when
they think a person is watching. When the help prints a version, a date, or an absolute path,
pipe it through `sed` in the command to replace that part with a fixed word. argparse's help
changes between Python versions (3.10 says `options:` where 3.9 says `optional arguments:`, and
3.13 reflows usage lines): when CI runs several versions, pin the snapshot's interpreter in the
command (`uv run --python 3.12 mytool`), or normalise the changing words with `sed`, as commitizen
keeps one snapshot per version.

Write the file by running the entry's command as the runner does, then check the entry passes
twice in a row. This regenerate command, with `<component>` and the entry name filled in, is also
the skill's `{{snapshot regenerate command}}` (step 6):

```bash
mkdir -p .slop-dr/verify/<component>
python3 -c 'import json,subprocess,sys; c=[c for c in json.load(open(".slop-dr/config.json"))["components"] if c["name"]==sys.argv[1]][0]; e=[e for e in c["verify"]["snapshots"] if e["name"]==sys.argv[2]][0]; open(e["file"],"w",newline="\n").write(subprocess.run(e["command"],shell=True,capture_output=True,text=True,check=True).stdout)' <component> help
python3 .slop-dr/bin/verify.py ci --component <component>
python3 .slop-dr/bin/verify.py ci --component <component>
```

Both must print `pass <component> snapshot:help`. Read the file before you commit it: it must
hold the help of every listed command, and no error message.

## 4. Add scripted cases where nothing pins a command

Scripted cases are for commands the golden suite does not reach. When the suite pins every
command, skip this step. Otherwise show the person the list of unpinned commands from step 1 and
add cases only for the ones they agree to. Never add a case for a command the suite already pins:
two pins of the same output drift apart.

A case is one JSON file in `verify.cases_dir`; its file name, without `.json`, is the case id. Use
`.slop-dr/verify/<component>/cases` unless the repo has a better place. Expected output files go
under `expected/` in the same folder (JSON there is not read as a case). Copy the examples from
`templates/cases/` and change them; they pass the runner's rules as they are:

- `init-creates-config.json`: a success, with its output compared to `expected/init-creates-config.out`,
  a file it must create, and a `normalize` rule for a timestamp.
- `init-without-name-fails.json`: a missing flag, expecting exit 2 and a message naming the flag.
- `check-rejects-bad-input.json`: bad input from a starting file, expecting exit 1.
- `check-reads-stdin.json`: input on stdin, checking only that the output contains a word.

The keys, all optional except `args`:

| Key | Meaning |
|---|---|
| `args` | the arguments, a list of strings, appended to `commands.cli` |
| `stdin` | text sent on standard input (default: none) |
| `env` | extra environment variables, names to strings |
| `files` | starting files, relative path to text, written into the working directory first |
| `exit` | the expected exit code (default 0) |
| `stdout`, `stderr` | an expected output file, relative to the cases folder, compared exactly |
| `stdout_text`, `stderr_text` | the expected output inline, compared exactly (give a stream as a file or as text, not both) |
| `stdout_contains`, `stderr_contains` | strings the output must contain |
| `creates` | paths, relative to the working directory, that must exist afterwards |
| `normalize` | `[pattern, replacement]` pairs (Python regular expressions, multiline), applied to the expected and the actual output |
| `timeout` | seconds before the run is killed and the case fails (default 60) |

A stream with no key is not compared. Any other key makes the case invalid.

Set `commands.cli` to how the runner invokes the tool, and `verify.cases_dir` to the folder. Each
case runs without a shell, in a fresh temporary directory, with `HOME` and `TMPDIR` inside it,
`TZ=UTC`, and the `C.UTF-8` locale; of the caller's environment only `PATH` is kept (on Windows
also `SYSTEMROOT`, `COMSPEC`, `PATHEXT`, `WINDIR`). So:

- The working directory is not the repository. Write `{repo}` where the command needs the
  repository's path: `uv run --project {repo} mytool`, `node {repo}/bin/cli.js`,
  `env PYTHONPATH={repo}/src python3 -m mytool`. A program path with a `/`, such as
  `bin/mytool`, is resolved against the repository for you. `cargo run` needs
  `--manifest-path {repo}/Cargo.toml`.
- No shell: no pipes, `&&`, or `$VAR` in `commands.cli` or `args`.
- Anything the tool reads from `HOME` or the environment (a config, a credentials file, a token,
  `CARGO_HOME`, `RUSTUP_HOME`) is absent unless a case's `files` or `env` provides it.
- Go: `go run {repo}/cmd/mytool` fails there (`go.mod file not found in current directory`), and
  `GOCACHE`, `GOPATH`, `GOFLAGS`, and `GOTOOLCHAIN` are dropped, so every case would build from a
  cold cache. Build the binary once instead and point `commands.cli` at it: a small committed
  wrapper such as `.slop-dr/verify/<component>/mytool`, a shell script that runs
  `(cd "$(dirname "$0")/../../.." && go build -o "${TMPDIR:-/tmp}/mytool" ./cmd/mytool) &&
  exec "${TMPDIR:-/tmp}/mytool" "$@"` under a `#!/bin/sh` line, made executable (`chmod +x`,
  committed with the bit), with `commands.cli` set to that path. Keep the parentheses: they
  confine the `cd` to the build, so the tool runs in the case's temporary directory, where its
  `files` are and its `creates` are looked for, and never in the repository. It still builds once
  per case, from an empty cache when `GOCACHE` is unset; when that is too slow, build to a fixed
  path in a step before the runner (`go build -o bin/mytool ./cmd/mytool`, both locally and in the
  workflow) and set `commands.cli` to `bin/mytool`.

Writing each case:

1. Run the command by hand the same way, in a scratch directory, with `<command>` being
   `commands.cli` with `{repo}` written as `"$repo"`, and read what it does:
   `repo="$PWD" scratch="$(mktemp -d)" && (cd "$scratch" && env -i PATH="$PATH" HOME="$scratch" <command> <args>; echo "exit $?")`.
   For a sensitive tool, send the output to a file under `.slop-dr/evidence/`.
2. Decide with the person that this output is the intended one. A case pins behaviour; pinning a
   bug makes the next fix look like a regression.
3. Write the expected output file from that run, or the inline text, or the strings that must
   appear. Prefer an exact comparison; use `_contains` only for output that is long and changes
   for reasons the command does not control.
4. Add a `normalize` rule for each part that changes between runs: a date, a duration, a version,
   a random id, the temporary directory's path (`[^\s]*/slopdr-case-[^/\s]+` to `<tmp>`). A rule
   applies to expected and actual output alike, so write the replacement in the expected file.

Every command you add cases for gets at least one **error case**: a bad argument, a missing
required flag, a missing or malformed input file. It expects a non-zero `exit` (the exact code the
tool gives, usually 1 or 2) and a `stderr_contains` that names what was wrong. When the tool exits
0 on bad input, or crashes with a traceback, that is a finding about the tool: tell the person, and
do not write a case that pins it.

Commit the case files and every expected output file together; a case whose expected file is not
tracked fails `l3.cli_cases_valid`.

## 5. Check the runner

```bash
python3 .slop-dr/bin/verify.py doctor --component <component>
python3 .slop-dr/bin/verify.py ci --component <component> --evidence .slop-dr/evidence/setup
```

Each prints one line per step, `<status> <component> <step>`: `pass`, `fail`, `error`, or
`skipped`. Both must exit 0 before you go on. `ci` has a `verify` line, a `snapshot:<name>` line
per entry, and a `cases` line with `<passed>/<total> cases passed` when `verify.cases_dir` is set.

- `fail ... cases`: the lines below name each failing case and the parts that differ (`exit`,
  `stdout`, `stderr`, `creates`, `timeout`). For a component that is not sensitive, the diff is in
  `.slop-dr/evidence/setup/cases/<case id>.diff`. Fix the case when it was written wrong; when the
  tool is wrong, that is a finding for the person.
- `error ... cases` with `could not start`: `commands.cli` does not name a program that runs from
  a temporary directory; see step 4.
- `error ... cases` with `invalid case files`: each line names a case and the problem key.
- A case that passes once and fails the next time needs a `normalize` rule (step 4), not a
  retry.

Fix and run again, for at most three fix rounds; then stop and hand the decision to the person,
with what you tried in each round.

## 6. Write the skill and the command map

Install `templates/SKILL.md` as `.claude/skills/verify-<component>/SKILL.md` and fill in its
placeholders, the values in double braces: `{{component}}`, `{{paths}}`, `{{cli command}}` (the
command a person runs from the repository root, without `{repo}`), `{{scratch cli command}}`
(`commands.cli` with `{repo}` written as `"$repo"`), `{{doctor command}}`,
`{{verify command}}`, `{{snapshot file}}`, `{{cases dir}}`, `{{snapshot regenerate command}}`
(step 3) and `{{golden update command}}` (the suite's own update command, which only the person
decides to run). Follow each note in double braces, then delete it. Text in angle brackets stays as
it is. Check that nothing is left; this must print nothing:

```bash
grep -n '{{' .claude/skills/verify-<component>/SKILL.md
```

Then write one map per command group at `.claude/skills/verify-<component>/references/<group>.md`,
from `templates/command-map.md`. A group is what the tool already groups (`remote add`,
`remote remove` under `remote`), or one file for a tool with few commands.

- `paths` lists globs for the code of those commands, quoted, each matching at least one tracked
  file. Together the maps should cover the component's source (`l3.maps_cover_paths`).
- Under `## Commands`, one list item per command, named as a user types it (`init`, `remote add`),
  then a colon and what it does.
- "How to run it" names the cases and golden tests that pin each command, by case id or test name.
- Declare under `unreachable` each command the standard setup cannot run, as
  `<command>: <reason code>`, the code one of `needs_backend`, `needs_account`, `needs_data`,
  `needs_hardware`, `native_only`, `driver_limit`, `out_of_scope`, or `other`; leave
  `unreachable: []` when every command can be run. An interactive command (a prompt, a TUI) is
  `driver_limit`.

## 7. Measure

Commit steps 2 to 6 first: the sabotage runs below check out only committed files.

**Stability.** Run `ci` three times and record which steps or cases changed between runs:

```bash
python3 .slop-dr/bin/verify.py measure --component <component>
```

It prints `stability: <n> unstable of <total>` with the unstable step names and `cases:<id>`
keys, and writes `.slop-dr/verify/<component>/measured.json`. Fix each unstable case with a
`normalize` rule or a fixed input (step 4), and report an unstable suite step to the person; never
loosen an expected output to hide it.

**Sabotage.** A suite that still passes after a deliberate break protects nothing. Make each break
in a scratch `git worktree`, never in the working tree:

```bash
scratch="$(mktemp -d)/sabotage"
git worktree add --detach "$scratch" HEAD
# make one deliberate break inside "$scratch"
(cd "$scratch" && python3 .slop-dr/bin/verify.py ci --component <component>)
echo "exit $?"
git worktree remove --force "$scratch"
```

Make at least these three, each on its own:

- change one line a command prints (a word in a success message);
- flip an exit code (make an error path return 0, or a success return 1);
- rename a flag (`--name` to `--title`) in the argument parser.

Exit 1 or 2 caused by the break counts as caught: CI would fail too. Exit 0 means missed. When the
exit is 2 because of the scratch setup (a missing virtual environment or dependency), the break
was not tested yet: install what is missing inside the worktree, and run again; after three
rounds, hand it to the person.

**Before you record a miss, check that the run tested the scratch copy.** An environment from the
main tree can load the main tree's code instead of the worktree's: an editable install
(`pip install -e`, `uv sync`, `poetry install`) puts the main checkout's source on the import
path, and npm, pnpm, and Yarn workspaces link their packages to it. Inside `"$scratch"`, with the
interpreter the registered commands use, print where the code under test loads from, for example
`python3 -c 'import <package>; print(<package>.__file__)'` or
`node -p "require.resolve('<workspace package>')"`. The path must be under `"$scratch"`. When it is
under the main tree, the miss is not real: run the break again with the worktree's code first,
`PYTHONPATH="$scratch/src"` (the folder that holds the package) before the command, or an
environment installed inside the worktree (`python3 -m venv "$scratch/.venv"` and the repo's
install command, or the repo's `npm ci`), and record that result.

Record each result from the main working tree, describing the change without quoting output:

```bash
python3 .slop-dr/bin/verify.py record-sabotage --component <component> --mutation "renamed --name to --title in init" --caught
python3 .slop-dr/bin/verify.py record-sabotage --component <component> --mutation "check exits 0 on bad input" --missed
```

Run `git worktree list` at the end to confirm no scratch worktree is left. Commit `measured.json`
as its own commit after the setup commit. It records the commit `measure` ran on, which is the one
before the commit that adds the file; that is expected.

## 8. Harden, one gap at a time

Run the audit again and read the `l3.cli_*` rows (step 1). Close them in rung order, one gap per
change, each its own reviewable commit or pull request, with the person's agreement:

| Gap | How to close it |
|---|---|
| `l3.cli_runs_present` | wrap the golden suite (step 2), or add scripted cases for the unpinned commands (step 4); when it is `unknown`, the person declares it (step 1) |
| `l3.cli_interface_snapshot` | add the help snapshot (step 3). When the suite already snapshots some commands' help and the audit still fails this row, its tests did not read as a help snapshot: add a `verify.snapshots` entry for the commands the suite misses only, or have the person declare the row |
| `l3.cli_cases_valid` | fix each named case file to the format in step 4, and commit its expected output file |
| `l3.cli_error_cases` | add an error case for the most used command (step 4) |
| `l3.cli_stable` | run `measure`; fix what it names with `normalize` rules or fixed inputs |
| `l3.cli_sabotage_caught` | add the case that fails under the missed mutation (for a flipped exit code, an error case; for a renamed flag, the snapshot or a case using the flag), then run that mutation again and record it |

Every case you add changes what `ci` runs: confirm `verify.py ci` passes in the same change, and
run `measure` again after adding many.
