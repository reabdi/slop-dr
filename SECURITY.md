# Security

## What counts

Report privately, not in a public issue:

- **A leak past the `sensitive` flag.** Any case where a Slop Doctor script printed, wrote, or
  committed content from a sensitive component that it should have withheld: tool output, case
  content, record values, free text, or screenshots in a log, a summary, a pull request, or a
  committed file.
- **A false pass in CI.** Any way to make `check.py` or `verify.py` exit 0 when a tool failed
  to run, when violations exceed the baseline, or when a baseline grew.
- **Command or path handling.** Any way that a file in a target repo, other than the commands
  its owners wrote into `.slop-dr/config.json`, can make the scripts run a command or write
  outside the repo.

## What to expect of the tool

It helps to know what Slop Doctor does and does not defend against.

- The commands in `.slop-dr/config.json` are run through the shell, in CI and locally. The
  config is trusted in the same way a Makefile or a workflow file is. Review changes to it in
  pull requests as you would review those.
- The `sensitive` flag limits what Slop Doctor's own scripts print and write. It cannot stop a
  command you registered from sending data elsewhere, and an agent that drives a sensitive
  interface still sees it.
- The vendored scripts in `.slop-dr/bin/` are code in your repo. Review updates to them.

## How to report

Use GitHub's private vulnerability reporting on this repository (the "Report a vulnerability"
button under the Security tab). Please include the plugin version, what you ran, and what you
saw, with any real data replaced by invented values.

Only the latest release is supported.
