# Python stack: guardrails

Extend the project's existing configuration (`pyproject.toml`, `ruff.toml`, `setup.cfg`,
`mypy.ini`, `.mypy.ini`, `pyrightconfig.json`, `ty.toml`, `.importlinter`). Do not add a second config file for
a tool that is already configured, and do not switch linters or type checkers.

The audit reads Ruff, flake8, and pylint as linters, mypy, pyright, basedpyright (strict with
`typeCheckingMode` `"strict"` or `"all"`), `ty` (no strict mode), and pyrefly (strict with `preset` `"strict"` or `"all"`) as type checkers, and import-linter for boundaries. A mypy override that switches a
strict flag off for a component's modules turns its strict check off. mypy is strict with
`strict = true`, with every `--strict` flag set one by one, or with `--strict` where CI, a
`make` target CI runs, or a pre-commit hook runs mypy, or when mypy overrides that turn strict
on cover all of the component's modules. flake8 config is read from `.flake8`, `setup.cfg`,
`tox.ini`, and `[tool.flake8]` in `pyproject.toml`. It reads ty's
`src.include` and `src.exclude` as its scope, and the nox sessions a CI command selects, with
the noxfile's own helper functions they call. A tox or nox env named by `${{ matrix.x }}`
takes each value of the job's matrix. A
pygrep-hooks `python-no-*` hook counts as a banned-API list, a `repo: local` hook with
`language: pygrep` as both a banned-API list and custom rules, and so does a Semgrep config CI
runs. A local pygrep hook over all text files (`types: [text]`) counts only as custom rules. A
Ruff `banned-api` table or `banned-module-level-imports` list does not count for files whose
`per-file-ignores` turn `TID251` or `TID253` off (a `!` pattern turns it off for the files it
does not match). A mypy config with `ignore_errors = true` in its top section, or a pyright or
basedpyright `typeCheckingMode = "off"`, counts as no type checker. A pre-commit hook that
states an `entry` is judged by what the entry runs, not by its id. A pre-commit hook with
`pass_filenames: false` reaches only the paths its `entry` and `args` name.

Checked against Ruff 0.17.5, mypy 2.4.1 (and 1.11, 1.18), pyright 1.1.414 (and 1.1.400-1.1.413),
import-linter 2.17.

## Pick the strongest guardrail, in this order

The options are lettered; the rung in brackets is the encode rung each one implements.

A. **Make the bad form fail type checking (rung 1).** Change a type or an API so the mistake no
   longer type-checks: a `NewType` for an ID, a narrower parameter type, a removed overload, a
   function that only accepts the validated object. mypy or pyright then reports it with no new
   rule.

B. **Ruff banned APIs and import-linter contracts (rung 2).** Ban a module or attribute with a
   `flake8-tidy-imports` `banned-api` entry that carries a `msg`:

   ```toml
   [tool.ruff.lint.flake8-tidy-imports.banned-api]
   "requests".msg = "Use app.http.client so retries, timeouts and tracing are applied."
   ```

   Make sure `TID251` is selected. A banned-API entry is not a module boundary, even one that
   bans a layer's package; the audit counts a boundary only from import-linter. For module
   boundaries, add import-linter, or when it is already present, add a contract to its existing
   config (`.importlinter` or `[tool.importlinter]`):

   ```toml
   [[tool.importlinter.contracts]]
   name = "Domain does not import the web layer"
   type = "forbidden"
   source_modules = ["app.domain"]
   forbidden_modules = ["app.web"]
   ```

   - **Existing violations.** When the code already breaks a new contract, list each existing
     violation in that contract's `ignore_imports`, one line each, as the baseline:
     `ignore_imports = ["app.domain.orders -> app.web.forms"]`. That list is the debt to burn down,
     and the ratchet does not count it, so tell the person. When one of those imports is removed,
     delete its line: `lint-imports` exits 1 with `No matches for ignored import ...` for a line
     that matches nothing.
   - **Prove the contract.** For each forbidden package, add one import of it to a module the
     contract covers, run `lint-imports`, and see it exit 1 naming that import; then remove it.
     A contract that has not been seen to fail may be checking nothing.
   - **Packages it cannot see.** import-linter reads only packages it can import under
     `root_package` (or `root_packages`). A named module it cannot find, outside those or a folder
     with no `__init__.py`, makes `lint-imports` exit 1 with `Module '<name>' does not exist.`. A
     sub-folder with no `__init__.py` inside a named package is skipped silently: its imports are
     never checked and the contract is still `KEPT`, and the output lists only a file count, not the
     packages. So check each named package's folder; this prints every folder with `.py` files and
     no `__init__.py`, and must print nothing:

     ```bash
     find <package dir> -name '*.py' -exec dirname {} \; | sort -u | while read -r d; do [ -f "$d/__init__.py" ] || echo "$d"; done
     ```

     Add an empty `__init__.py` to each folder it prints, then prove the contract again.
   - **A `src/` layout.** import-linter imports the root package, so in a `src/` layout
     `lint-imports` exits 1 with `Could not find package '<name>'` unless the package is
     installed (`pip install -e .`). Otherwise run it as `PYTHONPATH=src lint-imports`, both in the
     proof and in the Makefile target or CI step that runs it, so a contract that passes locally
     does not fail in CI.
   - **Scope.** A contract covers only the packages it names: declaring it gives no boundary to
     other components, and the audit credits only components the contract reaches.

   A stock Ruff rule also fits here when one expresses the correction exactly (for example
   `PTH` rules for `os.path`, or `T20` for `print`): select it in the existing `[tool.ruff.lint]`
   config. Its message cannot be changed, so it cannot name the replacement; when the correction
   needs to name one, use a `banned-api` entry with a `msg`, or an ast-grep rule.

   **One place may do what the ban forbids** (only the clock class reads the system time, only the
   HTTP wrapper imports `requests`). Ruff's `banned-api` cannot exempt a class or a function;
   its only exception is a `per-file-ignores` entry for the sanctioned file. When the repo
   allows that, use it. When the repo forbids ignore entries, or the exception is one class in a
   larger file, write the ban as an ast-grep rule (C) with the exception in the rule itself
   (`not: inside:` the class, or the rule's `ignores:` globs), as the generic stack's
   `scaffold.md` shows under "A rule with a sanctioned exception".

C. **An ast-grep rule (rung 2)**, for patterns neither of the above can express. Follow the generic
   stack's `scaffold.md` exactly (rule file, `sgconfig.yml`, check entry, fixtures).

## The message says how to fix the root cause

Every `msg`, contract name, and rule `message` must tell the reader what to do instead, naming
the replacement (the helper, module, or pattern to use) and why. The message is what an agent
sees when the guardrail fires.

- Bad: `"requests".msg = "Do not use requests."`
- Good: `"requests".msg = "Use app.http.client so retries, timeouts and tracing are applied."`

## Keep fixtures out of the repo's own checks

The ratchet ignores `.slop-dr/`, but the repo's own `ruff check .` does not, so a committed bad
fixture would fail the team's existing CI. `slopdr vendor` (step 6 of encode) adds `.slop-dr` to
Ruff's `extend-exclude` itself when `.slop-dr/rules/fixtures/` holds a `.py` file and the Ruff
config Ruff reads at the root (`ruff.toml`, `.ruff.toml`, or `[tool.ruff]` in `pyproject.toml`)
does not exclude it yet, and prints `added ".slop-dr" to Ruff's extend-exclude in <file>`. Commit
that change with the fixtures. When the config already sets `extend-exclude`, or one of the repo's
own check entries reads that file (its `paths` match it, as a checker that forbids ignore and
exclude entries would), vendor leaves it alone and prints a note instead. Add the entry by hand when
the team's Ruff run reaches `.slop-dr/` and the repo's rules allow it; when they forbid exclude
entries and the team lints named folders only (`ruff check src tests`), leave it out:

```toml
[tool.ruff]
extend-exclude = [".slop-dr"]
```

- Ruff: use `extend-exclude`, not `exclude`, because `exclude` replaces Ruff's default list.
  The vendored scripts in `.slop-dr/bin/` and the helpers verify-init copies into
  `.claude/skills/verify-*/` need no exclude: each starts with `# ruff: noqa`, `# flake8: noqa`,
  `# pylint: skip-file`, and `# fmt: off`, which Ruff, flake8, pylint, the Ruff formatter, and
  Black honour, unless the Ruff config selects `PGH004` (through `PGH` or `ALL`), which flags
  that line itself: then `.slop-dr` in `extend-exclude` covers them too, and add
  `".claude/skills/verify-*"` beside it. The bad fixtures carry no such line, so they do need it.
- mypy: nothing to add. When it walks a directory (`mypy .`) it skips folders whose names start
  with `.`, so it never reads `.slop-dr/`.
- pyright: its default `exclude` already skips folders whose names start with `.`. Only when the
  config sets its own `exclude`, which replaces that default before pyright 1.1.414 (from 1.1.414
  the default is kept as well), add `".slop-dr"` to that list.

The proof commands still check a fixture passed by explicit path:

- Ruff lints a file named on the command line even when `extend-exclude` matches it (unless the
  config sets `force-exclude = true`; then pass `--no-force-exclude`).
- mypy checks a file named on the command line, so `mypy <fixture>` checks the fixture.
- pyright never analyzes a file under an excluded folder, even one named on the command line,
  and its default exclude covers `.slop-dr/`: `pyright --outputjson <fixture>` reports
  `summary.filesAnalyzed` 0 there. Prove a pyright rule with the bad and good files inside the
  component's source tree instead: create them, run `pyright --outputjson <file>` on each and
  confirm `summary.filesAnalyzed` is 1, then delete both and leave `--bad` and `--good` out of
  the ledger entry.

## Add the check to config

Add the entries for the tools the component uses to the `checks` list in
`.slop-dr/config.json`, once each, with `cwd` set to a directory that contains every file the
tool has to read: the component's root when the component is one folder, else the repository
root `"."`:

```json
{"tool": "ruff", "format": "ruff", "command": "ruff check --output-format json .", "cwd": "."}
{"tool": "mypy", "format": "mypy", "command": "mypy .", "cwd": "."}
{"tool": "pyright", "format": "pyright", "command": "pyright --outputjson", "cwd": "."}
```

Slop Doctor counts `# noqa`, `# type: ignore`, and `# pyright: ignore` comments, and adding one
fails CI. Resolve a finding by fixing the code or by adjusting the rule.

A `# noqa` comment that names a rule which is not enabled suppresses nothing. Ruff's `RUF100`
reports these unused suppressions; removing them lowers the suppression baseline, so it is a
cheap first win when adopting Ruff.
