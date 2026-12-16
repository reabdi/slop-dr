---
paths:
  - "{{component root}}/{{path to the code for this command group}}/**"
# Commands the standard setup cannot exercise, as "  - <command>: <reason code>" lines under "unreachable:"; [] for none.
unreachable: []
---
# {{Command group name}}

## Commands
- {{command}}: {{what it does, in one sentence: what it reads, what it prints, which files it writes}}

## How to run it
{{The exact invocation from the repository root, as commands.cli gives it, for example
`uv run --project . mytool init --name demo`. Say what each command needs first: an input file, a
config in HOME, an environment variable, a network service. Name the committed case ids and the
golden tests that pin each command, for example "init-creates-config (success),
init-without-name-fails (missing flag)". A command with no case and no golden test is a gap; say
so here.}}

## Driving it
{{The commands that exercise this group, from the repository root:}}

```bash
python3 .slop-dr/bin/verify.py ci --component {{component}}
```

{{Then, for each command above: the run that shows the change working (arguments, input, starting
files), what a correct run prints and exits with, which files it writes, and one bad run (a bad
argument or bad input) with the non-zero exit and the message it gives. Run these in a scratch
directory, never in the repository.}}

## What usually misleads
{{What makes a run look right or wrong when it is not: output that changes with the terminal
width, colour codes, the date, the time zone, the locale, absolute paths or the order of a
directory listing; a command that reads a config from HOME; a message printed on stdout in one
version and stderr in another; a crash that still exits 0. Say how each one shows in the verify
output (the case id and the part that differs, such as `stdout` or `exit`) and which `normalize`
rule handles it.}}
