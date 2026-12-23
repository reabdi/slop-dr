# Contributing to Slop Doctor

Thank you for considering it. This page says what kinds of contribution help most, how to set
up, and what a change needs before it can be merged.

## What helps most right now

Slop Doctor is young. It has been run on test fixtures and a few real repositories, and read-only on a few hundred public ones. In rough order
of value:

1. **Field reports.** Run it on a real repo and tell us what happened. This is the single most
   useful thing you can do, and it needs no code.
2. **Fixes for things a field report found**, each with a test that would have caught it.
3. **Adapters** for a language or a component kind you use.
4. **Documentation** fixes, especially where the docs and the behaviour disagree.

New commands and large features should start as an issue, so the design can be discussed
before anyone writes code. See the [roadmap](docs/roadmap.md) for what is and is not planned.

## Field reports

A field report answers one question: when Slop Doctor met a real repo, where was it wrong?

Run it on a scratch copy or a branch, then open an issue with the "Field report" template. The
most valuable things to record:

- **False passes.** A check passed, or a level was reached, and you know the guardrail is not
  really there. These matter most, because a tool that overstates trust is worse than none.
- **False fails.** A check failed for something the repo does have.
- **Places the agent got stuck or guessed** while following a skill, and what the instructions
  said at that point.
- **Before and after.** The audit's Guardrails table and metrics before you started and after you
  finished. Paste the tables; they contain no source code.
- **A rule you encoded**, in one line, and whether it has caught anything since.
- **Your verdict.** Would you keep it in this repo? Why, or why not?

### Keep private things private

Never paste source code, tool output, case data, screenshots, or `.slop-dr/evidence/` contents
from a private repo into an issue. The Guardrails table, check ids, counts, and your own
description are enough. If a problem can only be shown with code, reduce it to a small invented
example.

## Turning a report into a change

This project follows its own rule: **a correction becomes a check, not a note.**

When something is found to be wrong, the fix is not finished until a test fails without it.
For most fixes that means:

1. Reduce the problem to the smallest invented repo that shows it. Add it as an inline file
   dictionary in the test, or extend a fixture in `tests/fixtures/`.
2. Write the test and watch it fail.
3. Make it pass.
4. If the problem was in a skill's or scaffold's wording, fix the wording, and where it can be
   checked mechanically, add an assertion to `tests/test_skills.py`.

A fix to prose alone is sometimes all that is possible. Say so in the pull request and
describe how you checked it: usually by having a fresh agent session follow the skill on a
scratch repo.

## Setting up

You need Python 3.11 or newer and git. There is nothing to install.

```bash
git clone https://github.com/reabdi/slop-dr.git
cd slop-dr
python3 -m unittest discover -s tests -t .
```

To try your working copy as a plugin, start Claude Code with it:

```bash
claude --plugin-dir /path/to/slop-dr
```

then run `/slop-dr:audit` in a scratch repo. Use a throwaway clone, never a repo you care
about on its main branch.

CI runs the suite on Linux with Python 3.11 to 3.14 and on macOS with Python 3.11 (pull requests only), plus the
browser test and the manifest check, on every pull request. Windows is not in CI yet (the suite
does not pass there natively; use WSL). To run the last two yourself:

```bash
claude plugin validate .        # the plugin manifest
SLOPDR_PLAYWRIGHT_DIR=/path/with/node_modules \
  python3 -m unittest tests.test_ui_adapter     # the browser test, skipped otherwise
```

### This repo's own ratchet

Slop Doctor runs its own ratchet on itself. `.slop-dr/config.json` has one component,
`plugin`, an `exclude` for the fixture repos (`tests/fixtures/**`, `evals/fixtures/**`, which
hold deliberate violations), and one check entry, `ruff check`, configured by `ruff.toml`, with
the existing violations recorded in `.slop-dr/baseline/`. The `slop-dr` workflow installs
`ruff==0.17.5` in its "your steps" block and runs it on every pull request and push to `main`; a new Ruff violation or
a new suppression comment fails it. To run it locally:

```bash
pip install ruff==0.17.5
python3 .slop-dr/bin/check.py check
```

`.slop-dr/bin/` is this repo's vendored copy of the scripts. After a change to
`slopdr/check.py`, `slopdr/verify.py`, `slopdr/tier.py`, a normalizer under `adapters/stacks/*/normalizers/`, an
adapter's `suppressions` patterns, or the version, run

```bash
bin/slopdr vendor --repo .
```

and commit `.slop-dr/bin/` with the change. `tests/test_dogfood.py` fails when the folder
differs from what that command would write. When `bin/slopdr audit --repo .` changes
`.slop-dr/levels.json`, commit that too: the tier reads it from the base branch.

[Architecture](docs/architecture.md) explains how the code is laid out, and
[writing adapters](docs/adapters.md) covers adapters.

## Rules for changes

These come from the project's [design rules](docs/architecture.md#design-rules). A change that
breaks one needs a very good reason.

- **Standard library only.** No runtime or test dependencies.
- **`check.py`, `verify.py`, and `tier.py` stay standalone.** They import nothing from the package, because
  they are copied into other repos; `verify.py` and `tier.py` may load the `check.py` copied beside them.
- **The audit stays static.** Audit code reads files. It never runs a tool, a test, or a model.
- **A failure to run is never a pass.** Errors exit 2 and are reported as errors.
- **Nothing sensitive is printed.** For a sensitive component, scripts print only counts, ids,
  paths, config command lines, and values from fixed lists.
- **No content from private repos**, in code, fixtures, tests, docs, or commit messages.
  Fixtures are invented.
- **Language and component knowledge goes in adapters**, not in the core.
- **Skills name only commands that exist**, and say what to do, in order, with the exact
  command lines.

## Pull requests

Every change reaches `main` through a pull request with green CI, including changes from
people with write access. Work on a branch; do not push to `main` and do not force-push it.
A ruleset on `main` enforces the pull request and the green CI.

A pull request is ready when:

- [ ] the test suite passes (`python3 -m unittest discover -s tests -t .`);
- [ ] new behaviour has a test, and a bug fix has a test that fails without the fix;
- [ ] `claude plugin validate .` passes, if you touched the manifest, skills, or hooks;
- [ ] `.slop-dr/bin/` is re-vendored, if you touched the scripts, normalizers, or patterns
      ([see above](#this-repos-own-ratchet));
- [ ] the docs are updated when behaviour, a command, a config key, or a check changed
      (`docs/audit-checks.md`, `docs/configuration.md`, and `docs/commands.md` are reference
      pages and must match the code);
- [ ] `CHANGELOG.md` has a line under "Unreleased";
- [ ] the description says what was wrong, what changed, and how you checked it.

Keep pull requests to one concern. A fix and an unrelated refactor are two pull requests.

Reviewers: read [REVIEW.md](REVIEW.md) first. It says what failure looks like in this repo,
what to skip, and how to report findings.

If your change alters what the audit reports for a repo, show it: paste the Guardrails table for
the affected fixture before and after. A reviewer should be able to see the effect without
running anything.

### Changes to skills and scaffolds

Skills are instructions for an agent, and they fail in ways tests do not catch. For anything
more than a wording fix, have a fresh agent session, with no knowledge of your change, follow
the edited skill on a scratch repo, and say in the pull request what it did. If it guessed,
hesitated, or went wrong, the instructions are not done.

For the newcomer path (dry run, first audit, first encode), `evals/` holds a
`claude plugin eval` suite that does this for you: three cases on an invented fixture repo,
`evals/fixtures/newcomer-repo`. From the plugin root, run one case:

```bash
claude plugin eval . --case dry-run --runs 1 --scaffold --allow-tools Bash --no-publish
```

The cases are `dry-run`, `first-audit`, and `first-encode`. Each run calls a model and costs
money. Evals that grant Bash refuse to run on a machine whose `~/.docker` folder holds a
symbolic link (a Claude Code sandbox rule); run them elsewhere. The cases have been checked for
format but not yet run, so treat a first failure as possibly the case's fault.

### Commit messages

Use a short prefix (`feat:`, `fix:`, `docs:`, `test:`, `refactor:`) and say what changed and
why. One logical change per commit.

## Before a release

This section is for maintainers; contributors can skip it. Maintainers check the audit's own
accuracy against hand-checked **answer keys** before each release. A key lists, for one real repository, the expected result of each check a person has
verified by hand. Keys for private repos stay on the maintainer's machine, outside this repo;
never commit one.

To write a key, let the current audit draft it, then correct it by hand:

```bash
bin/slopdr scorecard --write-key ~/slop-dr-keys/<repo>.json --repo /path/to/clone
```

It refuses to overwrite an existing file. Open the key and check every entry against the repo
itself: change a `pass` the guardrail does not earn to `fail`, a wrong `fail` to `pass`, and
delete any entry you have not checked. A key that only copies the audit's results proves
nothing. The format is in [`slopdr scorecard`](docs/commands.md#slopdr-scorecard).

Before tagging a release, score every key you hold:

```bash
bin/slopdr scorecard --key ~/slop-dr-keys/a.json --key ~/slop-dr-keys/b.json
```

Expect no false passes; the command exits 1 when there is one, because a tool that overstates
trust is worse than none. Each false pass, false fail, or keyed check now `missing` is either a
defect in the audit or a wrong entry in the key: say which in the release's pull request, and
fix the key, or fix the audit with a test that fails without the fix. Use a clone you can throw away, since
the audit rewrites the repo's `.slop-dr/` audit files.

The keys cover only the repos they were written for, so they are not the whole story.
[Field reports](#field-reports) from repos nobody keyed are the held-out evidence: a wrong
result found there is the one the keys could not have caught. Each one should become a test
first, and, where it fits, a corrected entry in a key.

## Releasing

A release is a version bump on `main`, a tag, and a GitHub Release. In order:

1. **The suite is green on every CI job**: Linux on each Python, macOS, the browser
   test, and the manifest check.
2. **The scorecard passes on the answer keys you hold** (see [above](#before-a-release)): no
   false passes. Explain any false fail or missing check in the release's pull request.
3. **Bump the version** in `slopdr/__init__.py` and `.claude-plugin/plugin.json`, and in the two
   tests that pin it (`tests/test_skills.py`, `tests/test_cli.py`). `pyproject.toml` reads it
   from `slopdr/__init__.py`.
4. **Re-vendor this repo**: `bin/slopdr vendor --repo .`. With only the version changed,
   `git diff .slop-dr/bin` shows only `VERSION`. Run `bin/slopdr audit --repo .` and commit
   `.slop-dr/levels.json` if it changed.
5. **Write the changelog entry**: move "Unreleased" under `## <version>`, with Added, Changed,
   Fixed, and Upgrade notes (what target repos must do: re-vendor, hand edits).
6. **Merge the release pull request**, then on `main` create the tag:

   ```bash
   claude plugin tag .
   ```

   It checks that `plugin.json` and the marketplace entry agree and creates the
   `slop-dr--v<version>` tag. `--dry-run` shows what it would tag; `--push` pushes it.
7. **Publish a GitHub Release** for that tag, with the changelog entry as its notes:

   ```bash
   gh release create slop-dr--v<version> --title "<version>" --notes-file <entry.md>
   ```

## Reporting bugs

Use the "Bug report" template. Include the plugin version (`.slop-dr/bin/VERSION` in the
target repo, or `slopdr version`), your Python version, the command, and what you expected.
Reduce it to an invented example where you can.

## Conduct

This project follows a [code of conduct](CODE_OF_CONDUCT.md).

## Security

Please do not open a public issue for a security problem, or for any case where Slop Doctor
printed or wrote something it should have withheld. See [SECURITY.md](SECURITY.md).

## Licence

By contributing you agree that your contribution is licensed under the
[MIT licence](LICENSE).
