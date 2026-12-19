# Generic stack: ast-grep rules

Use this stack for any language ast-grep parses. Each guardrail is one ast-grep rule.

Rust crates (a `Cargo.toml`) have their own stack, `rust`, whose scaffold covers clippy. Besides
ast-grep, the audit reads checkstyle through Maven or Gradle for Java, and lintr (a `.lintr`) for R. A Semgrep config CI runs
counts as a banned-API list and as custom rules. Declare any other linter or compiler in the
component's `tools`.

Checked against ast-grep 0.51.3.

## Install ast-grep

ast-grep is published to PyPI as `ast-grep-cli` and to npm as `@ast-grep/cli`; both put
`ast-grep` on PATH and carry the same version numbers. Pin one version and use it both here, to
make the baseline, and in CI, because another version can report different matches. In a Python
repo, pin it beside the other dev tools:

```bash
pip install ast-grep-cli==0.51.3      # or add ast-grep-cli==0.51.3 to requirements-dev.txt
npm install -g @ast-grep/cli@0.51.3   # the same tool from npm
ast-grep --version
```

Without a global npm install, put it in a folder outside the repository and add that folder's
`node_modules/.bin` to PATH: `npm install --prefix <folder> @ast-grep/cli@0.51.3`.

In CI, the `slop-dr.yml` workflow needs ast-grep too. When a requirements file, `pyproject.toml`
or lockfile the workflow installs already pins `ast-grep-cli`, that is enough: `slopdr vendor`
drafts nothing more and prints no note for it. Otherwise vendor drafts
`- run: pip install ast-grep-cli==<version>` in the "your steps" block when it creates the
workflow with the `ast-grep` check entry already in the config (the version pinned in the repo,
else the one on this machine's PATH), and leaves a `# slop-dr: TODO` line when it knows neither.
When the workflow already exists, vendor does not edit your block: it prints a note with the line
to add. Install it one way only, so CI does not end up with two copies.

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

## A rule with a sanctioned exception

Often one place may do what the rule bans: the clock class may read the system time, the HTTP
wrapper may import `requests`. Put the exception in the rule itself, never in a suppression
comment or a linter's per-file ignore list (a repo may forbid both):

- **A symbol.** Exempt the code inside one class or function with `not: inside:`, matched by the
  node's name. `stopBy: end` looks through every enclosing node, not only the parent:

  ```yaml
  id: no-wall-time
  language: Python
  severity: error
  message: Take a Clock from app.clock and call clock.now(); only WallClock reads the system time.
  rule:
    pattern: datetime.now($$$ARGS)
    not:
      inside:
        kind: class_definition    # function_definition for a function
        has:
          field: name
          regex: '^WallClock$'
        stopBy: end
  ```

- **A file.** Exempt whole files with the rule's own `ignores:` globs (beside `files:`), for
  example `ignores: ["app/clock.py"]`.

The exception is then part of the rule file, which the ratchet guards like the rule (an edit to
it is a `GUARDRAIL CHANGED` line), and the message can name it. Put a call inside the exempt class
in the good fixture and one outside it in the bad fixture, so the proof covers the exception. A
text pattern such as `datetime.now(...)` misses an alias (`from datetime import datetime as D`);
check for one with the text search below.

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
