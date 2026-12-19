# Rust stack: guardrails

Rust's guardrails are clippy and the compiler. Extend what the crate already has: its
`clippy.toml` (or `.clippy.toml`), its `[lints]` table in `Cargo.toml` (or the workspace's
`[workspace.lints]`, which a crate takes with `[lints] workspace = true`), and the CI job that
already builds or tests it. Do not add a second clippy.toml beside an existing one.

What the audit reads:

- **Linter**: clippy, configured by a `clippy.toml` or a `[lints.clippy]` table at or above the
  crate, or run in CI on the crate (`cargo clippy`, or a clippy action with its `args`). rustfmt
  formats; it is no linter.
- **Type checker**: the compiler, for every crate cargo builds. In CI, `cargo check`, `build`,
  `test`, `clippy`, `nextest run`, `cross`, or a Tauri build (`tauri build`, `npm run tauri
  build`, the tauri-action) compiles the crates it selects. cargo's package flags
  (`--workspace`, `-p`, `--exclude`, `--manifest-path`) and target flags (`--lib`, `--bins`,
  `--tests`, `--benches`, `--examples`, `--all-targets`) decide which: `cargo clippy --workspace
  --tests` never builds a crate whose only target is a `[[bench]]`. A workflow run only on a tag,
  by hand or on a schedule gates no change and does not count.
- **Strict**: warnings are errors, so an ignored `Result`, unreachable code or a deprecated call
  fails the build: `-D warnings` on a CI cargo step that reaches the crate (`cargo clippy --
  -D warnings`, or `RUSTFLAGS: -Dwarnings` in the workflow), `rustflags` in a
  `.cargo/config.toml`, or `#![deny(warnings)]` in the crate root. Rust's type checking has no
  lax mode, so this is the switch that makes it stricter.
- **Banned-API list**: a non-empty `disallowed-methods`, `disallowed-types` or
  `disallowed-macros` in the crate's clippy.toml, but only while that lint fails a build: the
  `clippy::disallowed_*` lints only warn by default, so they count with a deny level
  (`[lints.clippy] disallowed_methods = "deny"`, `#![deny(clippy::disallowed_methods)]`) or with
  `-D warnings` on a CI clippy run. A crate that allows `clippy::all`, `clippy::style` or
  `warnings` switches them off. cargo-deny's `[bans] deny` list counts when CI runs `cargo deny
  check` (all checks, or `bans`).
- **Project rules**: the disallowed lists above, dylint libraries (`[workspace.metadata.dylint]`
  or a `dylint.toml`) run by `cargo dylint` in CI, and ast-grep rules (the generic scaffold).
- **Boundaries**: not read. A crate reaches only the crates its `Cargo.toml` names; split code
  into crates to fence it.

## Pick the strongest guardrail, in this order

A. **Make the bad form fail to compile (rung 1).** A newtype for an ID, a private constructor, a
   `pub(crate)` item, a type state, or a separate crate the wrong caller does not depend on. The
   compiler then rejects the mistake with no new rule.

B. **A clippy lint or a disallowed list (rung 2).** Turn on a stock lint in `[lints.clippy]`, or
   ban named APIs with your own message in `clippy.toml`:

   ```toml
   disallowed-methods = [
     { path = "std::env::var", reason = "Read settings through config::Settings so defaults and validation apply." },
   ]
   ```

   and make it fail: `-D warnings` on the CI clippy step, or `disallowed_methods = "deny"` in
   `[lints.clippy]` when no step denies warnings.

C. **An ast-grep rule (rung 2)** for a shape clippy cannot express, as the generic stack's
   scaffold.md describes, with `language: Rust`.

## The message says how to fix the root cause

Every `reason` in a disallowed list names what to use instead and why. The message is what an
agent sees when clippy reports the call.

## Clippy in CI and in the ratchet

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
message goes in `clippy.toml` as `disallowed-methods` (B above); the audit counts that list as a
banned-API list while a build fails on it, and does not count stock `[lints.clippy]` lints.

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
