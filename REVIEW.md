# Reviewing a pull request to Slop Doctor

Read this before reviewing. It says what failure looks like here and what to leave alone.

## What failure looks like

- **A false pass in the audit.** A check passes, or a level is reached, when the guardrail is
  not really there. This matters most: a tool that overstates trust is worse than none.
- **Output that leaks sensitive content.** For a sensitive component, scripts print only counts,
  ids, paths, config command lines, and values from fixed lists; never source lines or a tool's
  own messages.
- **A vendored script that imports outside the standard library.** `check.py` and `verify.py`
  are copied alone into other repos, so they import nothing from `slopdr` or any package.
- **Docs that disagree with code.** `docs/audit-checks.md`, `docs/configuration.md`, and
  `docs/commands.md` are reference pages and must match the code.
- **A skill that names a command, option, or output line that does not exist.**

## What to skip

- Fixtures under `tests/fixtures/` are deliberately bad repos. Do not report their violations.

## How to report

- Cite file and line for every finding. A finding without a location is not one.
- Report at most three nits; leave the rest out.
- Start the summary with a count of findings, for example "2 findings, 1 nit".
