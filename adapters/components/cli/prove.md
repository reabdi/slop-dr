# CLI component: proving a change

Use this for each changed component with `"kind": "cli"` in `plan.json`. The plan gives you the
evidence directory (`evidence_dir`), and for each component the map files that match its changed
files, and the entries in each: one entry per command. The skill at
`.claude/skills/verify-<component>/SKILL.md` says how the tool is invoked and how to read a
failure; read it first. Run every command from the repository root. Below, `<evidence dir>` is
the plan's `evidence_dir` and `<cli>` is the skill's invocation of the tool from another directory (it uses `$repo`).

## 1. Read the deterministic results first

The prove skill has already run `verify.py doctor` and `verify.py ci --evidence <evidence dir>`
for every component. For this one, `ci` ran the golden suite (`verify`), each `snapshot:<name>`
entry, and the scripted cases (`cases`). Read its lines before you drive anything:

- `fail <component> snapshot:<name>`: the interface changed. When the change meant to rename a
  flag, add a command, or reword help text, regenerate the snapshot file with the skill's command
  and commit it with the change, so the reviewer sees the new interface as a diff; then run
  `slopdr prove plan` and the prove skill's `ci` step again, because the plan was made before the
  edit. When it did not mean to, the change broke the interface: tell the
  person.
- `fail <component> cases`: each failing case id with the parts that differ (`exit`, `stdout`,
  `stderr`, `creates`, `timeout`). For a component that is not sensitive, the diff is in
  `<evidence dir>/cases/<case id>.diff`. When the change meant that output, update the case's
  expected file, commit it, say so to the person, and re-plan and re-run `ci` as above; otherwise
  it is a regression.

Never loosen a case's expected output, exit code or `normalize` rules just to make it pass, and
never update the golden suite's snapshots: when the suite's output changed on purpose, tell the
person, who runs its update command.

## 2. Drive each planned entry

For every entry in the plan's `maps` for this component, open its map file and compare the entry
with the change first. When the change alters what the command does (a new flag, a different
output, a new file written, a removed subcommand), update the entry and its "Driving it" steps in
the same change, tell the person, and drive the new behaviour. When the change adds a command no
entry describes, add an entry. When the map's frontmatter lists the entry under `unreachable`,
record it as `unreachable` with that reason code without running it (step 3), unless this machine
does have what it needs.

Drive every other entry in a scratch directory, never in the repository, so nothing the command
writes ends up in a commit:

```bash
repo="$PWD" scratch="$(mktemp -d)"
(cd "$scratch" && HOME="$scratch" <cli> <args> > out.txt 2> err.txt; echo "exit $?" > exit.txt)
```

For each entry:

- Run the invocation that shows the change working, with the input and starting files the map
  describes, and check the exit code, the output, and the files written against what the map says.
- Run one bad invocation the change can affect (a bad argument, a missing flag, malformed input)
  and check it exits non-zero with a message, not a traceback.
- When the change touches the command's arguments, run `<cli> <command> --help` and check the
  change shows.
- Name the cases and golden tests that pin the entry, from the map's "How to run it", and whether
  each passed in step 1. When a behaviour you checked by hand has no case or test, say so: it is a
  gap the scaffold's harden step closes.
- For a component that is not sensitive, copy the run's `out.txt`, `err.txt` and `exit.txt` into
  the evidence directory as `<entry>-<state>.out`, `<entry>-<state>.err` and `<entry>-<state>.exit`,
  where `<state>` is a short word such as `success` or `bad-flag`. For a sensitive component,
  keep them only in the scratch directory and write only the exit code to the evidence directory.

When the change also touches files the plan lists under `unmapped`, run what those files affect if
you can find the command, and tell the person what you ran.

## 3. Record what happened

Write `<evidence dir>/exercised.json`: a JSON list with one object per planned entry.

```json
[{"component": "mytool", "map": "init.md", "entry": "init",
  "status": "exercised", "observed": "init --name demo exits 0 and writes demo/config.toml; init without --name exits 2 naming the flag; cases init-creates-config and init-without-name-fails pass",
  "artifacts": ["init-success.out", "init-success.exit", "init-bad-flag.err", "init-bad-flag.exit"], "reason": ""}]
```

- `map` is the map file's basename; `entry` is the command as the map names it; `artifacts` are
  file names inside the evidence directory.
- `status` is `exercised` when you ran it and checked the result, `unreachable` when you could not
  run it here, or `skipped` when you chose not to. The last two need a `reason` and a
  `reason_code`: `needs_backend` (a server or API that is not running here), `needs_account`
  (credentials this machine lacks), `needs_data` (input or state that does not exist here and
  cannot be invented safely), `needs_hardware` (a device), `native_only`, `driver_limit` (the
  command is interactive: a prompt or a TUI), `out_of_scope` (the change cannot affect it), or
  `other`. Use the code the map declares for an entry it lists under `unreachable`.
- `observed` says in a sentence what ran and what it gave: exit codes, which files were written,
  which cases passed. When a path you were asked to check was left out, say which and why.
- If the command did not behave as the map says, record it as exercised, say what happened, and
  tell the person: that is a finding.

When you find an entry unreachable that its map does not list under `unreachable`, add it to the
list with the same reason code in the same change. If you edited a map file in step 2 or here,
commit the edit and run `slopdr prove plan` again before you write this file.

Record every planned entry, including ones you could not run; one with no record shows up in the
summary as `no record`.

## What may leave the evidence folder

Every component is sensitive unless its `sensitive` flag in the config is false.

- **Sensitive:** only case ids, command names, flag names, exit codes, the parts that differed,
  counts, and file paths may appear in your replies, commits, the pull request, map files, and
  `exercised.json`. The tool's output, its error messages, the expected output files' content and
  any diff stay out: describe them in words, such as "prints the new summary line and exits 0".
  `verify.py` writes no case diff for such a component; do not write one yourself.
- **Not sensitive:** the run files and `cases/<case id>.diff` may be quoted in the pull request
  when they show the change, a few lines at a time.

## 4. Clean up

Remove each scratch directory you made (`rm -rf "$scratch"`). Nothing the tool wrote may be left
in the repository: `git status --short` must show only the changes you meant to make.
