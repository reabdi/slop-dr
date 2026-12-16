# Architecture

This page is for people changing Slop Doctor itself.

## The split that explains everything

Slop Doctor is half prose and half scripts, and the line between them is deliberate.

- **Scripts decide anything that must be the same every time**: the audit's levels, whether CI
  fails, which behaviours a change touches, whether a change is "proven".
- **Skills (prose) guide anything that needs judgement or a conversation**: what a correction
  really means, which rung fits, how to wrap an unfamiliar eval harness, how to drive a screen.

When you are unsure where something belongs: if an agent could get it wrong twice in a row, it
belongs in a script. This is the plugin applying its own rule to itself.

## Layout

```text
.claude-plugin/
  plugin.json          plugin manifest (name, version)
  marketplace.json     lets the repo act as its own marketplace
skills/
  audit/ encode/ verify-init/ prove/ garden/   one SKILL.md each: the slash commands
hooks/
  hooks.json           registers the hook
  prose_nudge.py       the reminder after an instruction file is edited
bin/slopdr             entry point for the CLI from a checkout or the installed plugin
pyproject.toml         packaging: the `slopdr` console script, for pip and uvx
slopdr/                the Python package (standard library only)
adapters/
  stacks/<name>/       language adapters
  components/<kind>/   component-kind adapters
templates/             the CI workflows and pull request section copied into target repos
evals/                 `claude plugin eval` cases for the newcomer path, on an invented fixture repo
tests/                 unit tests and fixture repos
docs/                  this documentation
```

## The Python package

| Module | Responsibility |
|---|---|
| `__main__.py` | The `slopdr` CLI: argument parsing and exit codes only. |
| `config.py` | Load, validate, draft, and write `config.json`; match paths to components. |
| `audit.py` | Run every check, compute levels, rank gaps, compute metrics, write the reports. |
| `adapters/` | Load adapters; the `Check` type; turn a stack's facts into the standard checks. One module per job: `core` (loading, roots), `shell` (command parsing), `scripts`, `github` and `ci_systems` (CI config readers), `ci_files`, `reach`, `packages`, `inert`, `runners` and `make` (task runners), `follow`, `evidence`, `testing`, `opaque`, `standard`; `__init__` re-exports every name. |
| `maps.py` | Parse and validate map files; compute coverage; match changed paths to maps. |
| `gitstats.py` | Revert rates and verified-commit stamps from git history. |
| `ledger.py` | Write ledger entries. |
| `vendor.py` | Copy the standalone scripts and their data into a target repo; write, stamp, and upgrade the two workflows, keeping each one's "your steps" block; draft install steps for a new workflow. |
| `remove.py` | `slopdr remove`: list, and with `--yes` delete, what Slop Doctor added. Reads the config leniently, so a broken one can still be removed. |
| `data.py` | Where `adapters/` and `templates/` are: bundled in an installed wheel as `slopdr/_data/`, else beside the package in a checkout. Also the `console()` entry point of the `slopdr` console script. |
| `prove.py` | `prove plan`, `prove summary`, and `prove status`: the computed result line, the git tree the evidence exercised, and the commit trailer. |
| `harvest.py` | `slopdr harvest`: reverts and resolved review threads as candidate checks. Reads only; writes nothing. |
| `garden.py` | `slopdr garden`: runs the audit, then reports what has decayed (levels against the committed `levels.json`, baselines, maps, ledger, instruction files, vendored scripts, observed results). Changes nothing it reports on. |
| `scorecard.py` | `slopdr scorecard`: scores the audit against hand-checked answer keys kept outside the repo, and writes a starting key with `--write-key`. For maintainers. |
| `jsonc.py` | A small reader for JSON with comments, used only to read other tools' config files. |
| `check.py` | **Standalone.** The ratchet. |
| `verify.py` | **Standalone.** The verification runner. |
| `tier.py` | **Standalone.** The risk tier: how many people a change needs, and why. |

### The standalone scripts

`check.py`, `verify.py`, and `tier.py` are copied into target repos as `.slop-dr/bin/check.py`,
`.slop-dr/bin/verify.py`, and `.slop-dr/bin/tier.py` and run there in CI, with no plugin and
nothing installed. So they:

- import only the standard library;
- import nothing from the `slopdr` package;
- find the repo root from their own location;
- may load `check.py` from their own folder (`verify.py` and `tier.py` do, for the config's key rules and, in
  `tier.py`, the guarded config files), since the three are always vendored together.

The rest of the package may import them (the audit reuses `check.list_files`, for example), but
never the other way round. `verify.py` therefore carries its own copy of the verification
defaults, and a test asserts the copy matches `config.py`. `tier.py` likewise carries its own
copy of the path-glob matching and the longest-glob ownership rule, and its own reading of the
`tier` block; it reads the config, `levels.json`, and the history from the base ref with `git`, and the reviews
from GitHub with `urllib`.

The vendored `VERSION` file is the plugin version plus a hash of the three scripts, so a target
repo can tell when its copies are out of date even between releases.

### Packaging

The plugin runs from its folder: skills call `bin/slopdr`, which puts the checkout on
`sys.path`. `pyproject.toml` also makes it an installable package, `slop-dr`, built with
hatchling, with no dependencies, `requires-python >= 3.11`, and the version read from
`slopdr/__init__.py`. Its console script `slopdr` calls `slopdr.data:console`. The wheel
force-includes `adapters/` and `templates/` as `slopdr/_data/adapters` and
`slopdr/_data/templates`, and every path to them goes through `data.data_dir`, which prefers
the bundled copy (in `site-packages`, a folder beside the package could belong to another
project). That is what makes `uvx --from git+https://github.com/reabdi/slop-dr slopdr ...`
work. `tests/test_packaging.py` builds the wheel with uv, installs it in a fresh environment,
and runs `slopdr version` and `slopdr audit --dry-run` from it; it skips without uv.

`bin/slopdr` and the three standalone scripts check the Python version before anything that
needs 3.11, and stay parseable by Python 3.8, so an old interpreter gets
`Slop Doctor needs Python 3.11 or newer (found 3.x)` and exit 2 instead of a traceback.

## How an audit runs

1. List the repo's files with git (tracked and untracked, ignoring ignored ones).
2. If there is no `config.json`, ask each stack adapter's `detect` for roots and draft one
   (see [how the config is drafted](audit-checks.md#how-the-config-is-drafted)). A dry run
   drafts it into a temporary folder instead of the repo.
3. Load and validate the config, and drop the files its `exclude` matches.
4. For each component:
   - the stack adapter's `facts` become the standard layer 1 and 2 checks;
   - the core adds its own checks (suppressions ratcheted, ratchet in CI, skill present, and the
     shared layer 3 checks);
   - the component adapter's `checks` add the kind-specific layer 3 checks.
5. Compute a level per layer, collect failing checks as gaps, and rank them.
6. Compute metrics, then write `audit.json` and `audit.md`, and `levels.json` when a level or
   count changed. A dry run writes none of them and prints the `audit.md` text instead.

Nothing in this path starts a lint tool, a test, or a model.

## How a correction becomes a check

`/slop-dr:encode` is mostly prose: the agent follows `skills/encode/SKILL.md` and the stack's
`scaffold.md`. The scripts take over at the points that must be exact: `check.py baseline`
records the violations, `slopdr vendor` installs the ratchet, `slopdr ledger add` writes the
record, and `check.py check` confirms CI will pass.

## How evidence is produced

1. `slopdr prove plan` reads the git diff and the map files and writes `plan.json`: the
   changed components, the map entries to exercise, and the changed files no map covers.
2. `verify.py doctor` and `verify.py ci` write their results next to it.
3. The agent exercises each entry, following the component adapter's `prove.md`, and writes
   `exercised.json`.
4. `slopdr prove summary` validates all of these and writes `summary.md`. The result line is
   computed here. The agent cannot choose it.

## Design rules

These are the constraints a change should not break.

- **A failure to run is never a pass.** A tool that crashes, is missing, or prints something
  unreadable exits 2. No path may turn that into zero violations or a skipped step.
- **The audit is static and deterministic.** Same repo state, same result.
- **Credit needs evidence for that component.** A component passes a CI check only when
  something in CI actually covers it, not because the repo has a workflow.
- **Sensitive by default.** Anything a script prints or writes for a sensitive component is a
  count, an id, a path, a config command line, or a value from a fixed list. Text chosen by a
  tool's output or a model never reaches a log, a summary, or a committed file.
- **Wrap, never rewrite.** Slop Doctor registers and hardens the suites a repo has. It does not
  replace them.
- **Plain files in the target repo.** Everything installed keeps working with the plugin
  removed.
- **No dependencies.** The Python code uses the standard library only.
- **The core knows no language and no component kind.** That knowledge goes in an adapter.

## Tests

```bash
python3 -m unittest discover -s tests -t .
```

The suite uses only the standard library. Tests build throwaway git repos in a temporary
directory, either from inline file dictionaries or from the fixture repos in `tests/fixtures/`:

| Fixture | Shows |
|---|---|
| `ts_repo` | A TypeScript component |
| `py_repo` | A Python component |
| `mixed_repo` | A Python service and a TypeScript app in one repo |
| `ui_repo` | A `ui` component with a verification skill and maps |
| `agent_repo` | An `agent-pipeline` component with a deterministic stand-in for a model pipeline |

One test drives a real browser and is skipped unless you point it at a Playwright install:

```bash
SLOPDR_PLAYWRIGHT_DIR=/path/to/dir/with/node_modules python3 -m unittest tests.test_ui_adapter
```

`tests/test_skills.py` checks the skills and scaffolds themselves: that each has frontmatter,
covers the points it must, and names no slash command that does not exist. It also pins the
version string, so update that test when you bump the version.

Validate the plugin manifest with `claude plugin validate .`.
