# Generic stack: ast-grep rules

Use this stack for any language ast-grep parses. Each guardrail is one ast-grep rule.

Besides ast-grep, the audit reads clippy and `cargo check` for Rust (a `Cargo.toml`), checkstyle
through Maven or Gradle for Java, and lintr (a `.lintr`) for R. A Semgrep config CI runs
counts as a banned-API list and as custom rules. Declare any other linter or compiler in the
component's `tools`.

Checked against ast-grep 0.51.3.

## Install ast-grep

ast-grep is published to npm as `@ast-grep/cli`, which puts `ast-grep` on PATH. Pin one version
and use it both here, to make the baseline, and in CI, because another version can report
different matches:

```bash
npm install -g @ast-grep/cli@0.51.3
ast-grep --version
```

Without a global install, put it in a folder outside the repository and add that folder's
`node_modules/.bin` to PATH: `npm install --prefix <folder> @ast-grep/cli@0.51.3`. In CI, the
`slop-dr.yml` workflow needs the same line, `- run: npm install -g @ast-grep/cli@<version>`, in its
"your steps" block. `slopdr vendor` drafts it when it creates the workflow with the `ast-grep`
check entry already in the config and `ast-grep` on this machine's PATH, and otherwise leaves a
`# slop-dr: TODO` line for it. When the workflow already exists, vendor does not edit your block:
it prints a note with the line to add.

## Where rules live

One rule per file at `.slop-dr/rules/<rule-id>.yml`. The file's `id` equals `<rule-id>`.

```yaml
id: no-raw-timeout
language: TypeScript
severity: error
message: Use the shared scheduler from src/lib/schedule.ts so timers are cancelled on shutdown.
rule:
  pattern: setTimeout($$$ARGS)
```

When the rule bans an API, an import, or a call, as this one does, add this top-level block to
the rule file, because the audit counts only marked rules as a banned-API list:

```yaml
metadata:
  slop-dr: banned-api
```

Do not mark a rule that enforces naming, placement, or a required argument; it bans nothing.

## The message says how to fix the root cause

Every rule's `message` must tell the reader what to do instead, naming the replacement
(the helper, module, or pattern to use). "Do not use setTimeout" is not enough; say which
scheduler to call and why. The message is what an agent sees when the rule fires.

## Add the check to config

`ast-grep scan` needs an `sgconfig.yml` at the repository root that points at the rules;
create it if missing:

```yaml
ruleDirs:
  - .slop-dr/rules
```

Add this entry to the `checks` list in `.slop-dr/config.json` once:

```json
{"tool": "ast-grep", "format": "ast_grep", "command": "ast-grep scan --json", "cwd": "."}
```

`cwd` must be a directory that contains every file the tool has to read: the component's root
when the component is one folder, else the repository root `"."`. For ast-grep keep `"."`: its
rules are scoped by their own `files:` globs, and `sgconfig.yml` is at the repository root.

## Cross-file and structural rules

A rule such as "every module has a test file" or "new files of kind X live in folder Y" looks at
more than one file or at where files are, so no lint rule can express it. Write a checker script
instead; it is rung 2 like a lint rule:

- A small script that uses only the Python standard library, committed in the repo, for example
  `.slop-dr/checkers/tests_exist.py`. It prints a JSON list of objects with the keys
  `"rule", "path", "line", "message"` (an empty list when nothing is wrong), with `path`
  relative to the entry's `cwd` and `line` 1 when the finding is about a whole file. Each
  `message` names the fix, such as `add tests/test_<module>.py`, and never includes file
  content, because the ratchet prints it.
- Register it once as a check entry with `"format": "generic"`, and list the globs of the files
  it examines in `"paths"`, so the audit credits only the components it really covers:

  ```json
  {"tool": "test-files", "format": "generic", "command": "python3 .slop-dr/checkers/tests_exist.py", "cwd": ".", "paths": ["src/**", "tests/**"]}
  ```

- Prove it like any rule: create a bad state (a module with no test file) and run the script,
  which must report it; then a good state (add the test file), which must report nothing for it.
  Delete what you created for the proof, and leave `--bad` and `--good` out of the ledger entry.

The same `"paths"` key belongs on the entry of any other tool no stack adapter lists.

## Rust: clippy

clippy comes with the Rust toolchain and needs no config file to run. The audit's linter checks
want it in CI; add a step to the workflow that already builds or tests the crate:

```yaml
- run: cargo clippy --all-targets --locked -- -D warnings
```

`--all-targets` lints tests, examples, and benches too; `-D warnings` makes any warning fail the
step. Turn on the lints a correction needs in `Cargo.toml` (Rust 1.74 and later), so every
`cargo clippy` run, local or CI, uses them:

```toml
[lints.clippy]
unwrap_used = "warn"
```

`"warn"`, not `"deny"`: the step's `-D warnings` already fails on it, and the ratchet below
needs a warning (a denied lint stops clippy at the first target that fails).

and, when the lint should spare test code, `allow-unwrap-in-tests = true` (or
`allow-expect-in-tests`) in `clippy.toml`. A ban of named functions or methods with your own
message goes in `clippy.toml` as `disallowed-methods`; the audit counts a non-empty
`disallowed-methods` list as a banned-API list, and does not count `[lints.clippy]` lints:

```toml
disallowed-methods = [
  { path = "std::env::var", reason = "Read settings through config::Settings so defaults and validation apply." },
]
```

**A lint with existing violations.** `-D warnings` in the team's own step fails on every
existing violation, and clippy has no baseline. The ratchet does, but it has no clippy format:
register clippy through a small checker script that turns its JSON output into the list the
ratchet reads. Save this as `.slop-dr/checkers/clippy.py`:

```python
"""Run `cargo clippy` and print its diagnostics as the list of {rule, path, line, message} the ratchet reads.
Standard library only. Extra arguments go to clippy after `--`, for example `-W clippy::unwrap_used`."""
import json
import os
import subprocess
import sys

command = ["cargo", "clippy", "--all-targets", "--locked", "--quiet", "--message-format", "json", "--", *sys.argv[1:]]
proc = subprocess.run(command, capture_output=True, text=True)
found = {}
for line in proc.stdout.splitlines():
    try:
        event = json.loads(line)
    except ValueError:
        continue
    diag = event.get("message") if event.get("reason") == "compiler-message" else None
    code = ((diag or {}).get("code") or {}).get("code")
    span = next((s for s in (diag or {}).get("spans", []) if s.get("is_primary")), None)
    if code and span and not os.path.isabs(span["file_name"]):
        # --all-targets reports a library's lints once per target; count each place once
        found[(code, span["file_name"], span["line_start"], span["column_start"])] = {
            "rule": code, "path": span["file_name"], "line": span["line_start"],
            # the lint name only: clippy's own text can quote the code, and the ratchet prints this
            "message": f"{code}: run `cargo clippy --all-targets` to see it"}
print(json.dumps(list(found.values())))
if proc.returncode != 0 and not found:
    sys.stderr.write(proc.stderr[-2000:])
    sys.exit(1)  # the build failed with nothing to report: a tool failure, never a clean run
```

Register it, with `cwd` the folder holding `Cargo.toml` (`"."` for a crate at the root) and
`paths` the crate's Rust files:

```json
{"tool": "clippy", "format": "generic", "command": "python3 .slop-dr/checkers/clippy.py", "cwd": ".", "paths": ["src/**", "tests/**"]}
```

Each lint is its own rule id (`clippy::unwrap_used`), so `check.py baseline --tool clippy --rule
clippy::unwrap_used` baselines one lint. It reports every lint that is on (rustc's own warnings
too), so on first adoption baseline the rest with `--tool clippy`. Prove it as any rule: add one
new violation, see `check.py check` print `NEW VIOLATIONS clippy <lint>` and exit 1, then remove
it. Then make the team's own clippy step stop failing on the baselined lint, as encode's step 5
says ("A baseline and the team's own lint step"): fix the existing violations, or let that step
allow the lint after `-D warnings` (`cargo clippy --all-targets -- -D warnings -A
clippy::unwrap_used`), so only the ratchet fails on new ones. A lint that goes through the ratchet
must be `"warn"`, not `"deny"`, in `Cargo.toml`: a denied lint stops clippy at the first target
that fails, and the targets after it (the tests, when the library fails) are never read.

GitHub's Ubuntu runners have `cargo` and clippy, but at the runner image's stable version, and
each clippy release adds lints, so the ratchet's counts can differ from the team's step. Use the
toolchain the repo already uses, as encode's step 5 says: a `rust-toolchain.toml` at the root is
picked up by `cargo` on its own; otherwise put the same toolchain step the repo's CI uses (for
example `dtolnay/rust-toolchain` at the version it names, with `components: clippy`) in
`slop-dr.yml`'s "your steps" block. `--locked` in the script makes clippy fail, rather than
rewrite `Cargo.lock`, when the lock file is out of date.

## Prove each rule with fixtures

Before committing a rule, add two files under `.slop-dr/rules/fixtures/<rule-id>/`:

- a bad file that the rule must flag (for example `bad.ts`), and
- a good file showing the fix from the `message`, which the rule must not flag (for example `good.ts`).

Run `ast-grep scan --rule .slop-dr/rules/<rule-id>.yml .slop-dr/rules/fixtures/<rule-id>/` and
confirm it reports the bad file and not the good one. To keep committed fixtures from failing
CI, ast-grep needs nothing: it runs through the ratchet's check entry, and the ratchet ignores
every path under `.slop-dr/`. Some of the repo's own linters read the fixtures (Ruff, ESLint
with a flat config), so exclude `.slop-dr` from them as the Python and TypeScript scaffolds say.

### Rules scoped to paths

A rule with `files:` only matches files its globs cover, so a scope such as `src/**` never
matches a fixture in `.slop-dr/rules/fixtures/` (an `ignores:`-only rule still does). To prove a
rule the fixture folder is outside of:

1. Create the bad and good files inside the scope, for example `src/jobs/bad_example.ts` and
   `src/jobs/good_example.ts`.
2. Run `ast-grep scan --rule .slop-dr/rules/<rule-id>.yml` from the repository root and confirm
   it reports the bad file and not the good one.
3. Delete both files, and leave `--bad` and `--good` out of the ledger entry.

Two traps:

- `*` in a `files:` or `ignores:` glob crosses `/`, so `src/*.ts` also matches
  `src/jobs/run.ts`. Check the rule's hit list for files deeper than you meant, and add an
  `ignores:` entry such as `src/*/**` when you mean only the top folder.
- An empty file produces no match for a rule that has only `kind:` (for example
  `kind: program`), so give the bad file at least one line of code.

## Check that the rule is complete

A fixture proof shows the rule fires, not that it finds every violation. Before accepting the
rule, run it on the whole repo and run a plain text search for the same idea:

```bash
ast-grep scan --rule .slop-dr/rules/<rule-id>.yml
git grep -n '<a text pattern for the same mistake>'
```

Compare the counts. Explain every file the text search finds and the rule misses (a different
call form, a string template, an alias), and fix the rule or tell the person why the miss is
correct. A rule that silently misses real violations lets them through CI.

Language notes:

- Kotlin and Java: a method call on an object needs the receiver in the pattern.
  `$RECV.send($$$ARGS)` matches `client.send(x)`; `send($$$ARGS)` does not.
- `$` followed by an upper-case letter or `_` starts a metavariable in a pattern, so code that
  uses `$` that way (a Kotlin template `"$ID"`, a Swift `$Binding`) does not match as written:
  `"$ID"` matches any string. `$` followed by `{`, a digit, or a lower-case letter
  (`"${user.id}"`, `$0`, `$binding`) is matched as written. For the first kind, match the call
  with a metavariable and put a `regex:` constraint on its text instead, and put such code in the
  bad fixture so the proof covers it.
- When a pattern matches nothing, see how ast-grep parses it:
  `ast-grep run --pattern '<pattern>' --lang <language> --debug-query=ast <file>`. `ERROR`
  nodes in the output mean the pattern does not parse as you meant.

Slop Doctor counts `ast-grep-ignore` comments, and adding one fails CI. Resolve a finding by
fixing the code or by adjusting the rule.
