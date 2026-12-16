## What was wrong, or what is new

## What changed

## How it was checked and tested

<!-- Tests added, commands run, and for a skill or scaffold change, what a fresh agent session did with it. -->

## Risk

<!-- What could break, and in which components (audit, ratchet, verification runner, prove, skills, adapters). -->

## How to revert

<!-- Usually "revert this commit". Say so if a revert also needs a config, baseline, or vendored-file change in target repos. -->

## Effect on audit output

<!-- If this changes what the audit reports, paste the Guardrails table for the affected fixture before and after. Otherwise write "none". -->

## Checklist

- [ ] `python3 -m unittest discover -s tests -t .` passes
- [ ] A bug fix has a test that fails without it; new behaviour has a test
- [ ] Reference docs match the code (`docs/audit-checks.md`, `docs/configuration.md`, `docs/commands.md`)
- [ ] `CHANGELOG.md` has a line under "Unreleased"
- [ ] Nothing from a private repo is in the code, fixtures, tests, or this description
