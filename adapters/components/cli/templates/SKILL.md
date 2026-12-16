---
name: verify-{{component}}
description: Runs the {{component}} command-line tool's pinned runs (its golden tests, its scripted cases, and its --help snapshot) to check that a change keeps every command's arguments, output, exit code and written files as intended. Use after changing anything under {{paths}}, before calling the change done or opening a pull request.
---

# Verify {{component}}

This skill checks the {{component}} command-line tool the way a user or a script calls it. A
command's interface is its arguments, its input, its output, its exit code, and the files it
writes; each is pinned by a committed golden test, a scripted case, or the `--help` snapshot, so
a change to any of them shows as a diff.

Run every command from the repository root. The tool is invoked as `{{cli command}}`. From any
other directory it is `{{scratch cli command}}`, with `$repo` set to the repository root.

## Commands

| Command | What it does |
|---|---|
| `python3 .slop-dr/bin/verify.py doctor --component {{component}}` | checks the tool is built and starts: `{{doctor command}}` |
| `python3 .slop-dr/bin/verify.py ci --component {{component}}` | runs the golden suite (`{{verify command}}`), compares the `--help` snapshot with `{{snapshot file}}`, and runs every scripted case in `{{cases dir}}` |
| `python3 .slop-dr/bin/verify.py measure --component {{component}}` | runs `ci` three times and records which steps or cases changed between runs in `.slop-dr/verify/{{component}}/measured.json` |

Each prints one line per step, `<status> {{component}} <step>`, with the status `pass`, `fail`,
`error`, or `skipped`. Exit 0 is a pass, 1 a failure, 2 an error (a command could not start, or a
case file is invalid), which never counts as a pass. {{Delete any row or step name above that this
component does not have, and this note.}}

## Reading a failure

- `fail {{component}} snapshot:<name>`: the help output differs from the committed file. When
  the change meant to alter a flag, a command name or the help text, regenerate the file (below)
  and commit it with the change, so the reviewer sees the interface change as a diff. When it did
  not, the change broke the interface: fix the code.
- `fail {{component}} cases`: the lines below it name each failing case and the parts that differ:
  `exit`, `stdout`, `stderr`, `creates` (a file the case expects was not written), or `timeout`.
  With `--evidence <dir>`, each failing case's diff is in `<dir>/cases/<case id>.diff`. Open the
  case file in `{{cases dir}}` to see the arguments, input and starting files it ran with.
- `error {{component}} cases` with "invalid case files": a case file breaks the format; the line
  names the case and the key.
- `fail {{component}} verify`: the golden suite failed; run `{{verify command}}` for its own report.

The command map under `references/` has one file per command group: what each command does, how
to run it, which cases pin it, and what usually misleads. Open the file for the failing command
before changing code or an expected output.

Never skip, sleep on, or retry a failing or flaky test to get a pass (a case counts as a test),
and never loosen a case's expected output, exit code or `normalize` rules to match what the tool
did; find the cause, or delete the test and record why in the pull request. When three fix rounds
have not made it pass, stop and hand the decision to the person, with what you tried in each round
and what it showed.

## When the interface changes on purpose

Regenerate the help snapshot and commit it with the change:

```bash
{{snapshot regenerate command}}
```

Update or add the scripted cases for the commands you changed: one JSON file per case in
`{{cases dir}}`, with any expected output file under `{{cases dir}}/expected/`. A new command gets
at least one case that succeeds and one that gives a bad argument or bad input and expects a
non-zero exit. The golden suite's snapshots belong to the team: update them with the suite's own
command (`{{golden update command}}`) only when the person agrees the new output is intended.
{{If this component has no golden suite, delete the last sentence and this note.}}

## Running a command by hand

Run the tool in a scratch directory, never in the repository, so nothing it writes ends up in a
commit:

```bash
repo="$PWD" scratch="$(mktemp -d)" && (cd "$scratch" && HOME="$scratch" {{scratch cli command}} <args>; echo "exit $?")
```

{{If this component is sensitive, keep this paragraph: the tool's output may show confidential
data, so describe what it printed and quote nothing of it in a commit, a pull request or your
reply. Otherwise delete it, with this note.}}
