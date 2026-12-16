# Go stack: guardrails

Extend the module's existing golangci-lint config (`.golangci.yml`, `.golangci.yaml`,
`.golangci.toml` or `.golangci.json`, at or above the module). Do not add a second config, and
do not switch linters.

The audit reads golangci-lint v1 and v2 configs: the linters they turn on (`linters.default`
or `disable-all`/`enable-all`, `enable`, `disable`), depguard `rules` with a `deny` list (a
banned-API list, and a boundary when it denies one of the module's own packages to the files
its `files` globs name), forbidigo `forbid` (a banned-API list), gocritic ruleguard rules and
module plugins (`custom`). Those count as project-specific rules. `go vet` and staticcheck run
in CI count as the linter when no config is found, or when nothing in the repo runs golangci-lint (a
`go install` of it runs nothing). A config only a local `make lint` runs is reported as not run in CI. The Go compiler is the type checker: `go
build`, `go vet` or `go test` in CI on the module type-checks it. Go has no strict mode. CI runs
golangci-lint through `golangci-lint run`, `go tool golangci-lint run`, `go run
<golangci-lint package> run`, the `golangci/golangci-lint-action`, or an in-repo Go program run
by `go run` that is handed the golangci-lint package in an environment variable.

Checked against golangci-lint 2.16.0 with Go 1.27. golangci-lint v1 cannot analyse code built
with a current Go (it stops with `export data version 5 is greater than maximum supported
version`), so use v2.

## Install golangci-lint

Pin one v2 version and use it both here, to make the baseline, and in CI:

```bash
go install github.com/golangci/golangci-lint/v2/cmd/golangci-lint@v2.16.0
golangci-lint --version
```

`go install` builds it from source with the Go on your PATH, and golangci-lint needs a newer Go to
build than many repos' `go.mod` names (v2.16.0 needs Go 1.26; an older Go builds it only by
downloading a newer toolchain, and not at all with `GOTOOLCHAIN=local`). The project's install
script, or a release binary, at the same version avoids that.

A repo whose config is still v1 (no `version: "2"` line; settings under `linters-settings:`) must
be migrated first, because v2 refuses a v1 config: run `golangci-lint migrate` in the folder that
holds it, review the result with the person (it drops the file's comments), and delete the
`.golangci.bck.yml` copy it leaves, or it is a second config next to the real one. That migration
is its own change, before the rule. Run `golangci-lint run ./...` after migrating: a v1 config
that turned depguard on with no `rules` gets depguard's default rule, `Main`, which allows only
the standard library, so every other import is reported (`is not allowed from list 'Main'`).
Give depguard the rules the team meant, or turn it off, in that same change.

In CI, `actions/setup-go` and an install of the prebuilt binary at the same version go in
`slop-dr.yml`'s "your steps" block, not `go install`, which would build golangci-lint from source
on every run with the repo's Go. When the golangci-lint check entry is in the config,
`slopdr vendor` copies the `actions/setup-go` step from the repo's other workflows (else it uses
`go-version-file: go.mod`), and drafts the install the same way those workflows do it:
`golangci/golangci-lint-action` (v6 or later) with `install-only: true` and `version: v<version>`,
or their `install.sh` line. When they have neither, it leaves a `# slop-dr: TODO` line naming
both. A check entry added after `slop-dr.yml` exists gets no drafted step: `vendor` then prints a
note that the workflow installs nothing for it.

## Pick the strongest guardrail, in this order

A. **Make the bad form fail to compile (rung 1).** An unexported constructor, a distinct type for
   an ID (`type UserID string`), an `internal/` package the wrong importer cannot reach. The
   compiler then rejects the mistake with no new rule.

B. **depguard and forbidigo (rung 2).** Ban an import with a depguard rule, scoped by `files`
   when it is a layer boundary, and give every entry a `desc` that names the replacement:

   ```yaml
   linters:
     enable: [depguard, forbidigo]
     settings:
       depguard:
         rules:
           handlers:
             files: ["**/internal/http/**/*.go"]
             deny:
               - pkg: example.com/app/internal/store
                 desc: handlers call the service layer in internal/service, never the store
       forbidigo:
         forbid:
           - pattern: '^time\.Sleep$'
             msg: use clock.After from internal/clock so tests can control time
   ```


C. **An ast-grep rule (rung 2)** for a call shape depguard and forbidigo cannot express, as the
   generic stack's scaffold.md describes, with `language: Go`.

## The message says how to fix the root cause

Every `desc` and `msg` names what to use instead and why. The message is what an agent sees.

## Add the check to config

Add this entry to the `checks` list in `.slop-dr/config.json` once, with `cwd` the module's
directory (the one holding `go.mod`):

```json
{"tool": "golangci-lint", "format": "golangci", "command": "golangci-lint run --path-mode=abs --output.json.path=stdout --output.text.path=stderr ./...", "cwd": "."}
```

`--path-mode=abs` makes it print absolute paths, which the ratchet turns into paths from the
repository root. Without it, v2 prints paths relative to the folder of the config it found, so a
nested module (a `cwd` below the root config) is recorded under a doubled path such as
`tools/x/tools/x/main.go`. A nested module needs its own entry, with its own `tool` name
(`golangci-lint-tools-x`) and `cwd`, because `./...` from the root stops at its `go.mod`. When the
repo has a `go.work` that does not list that module, start its command with `GOWORK=off`, or Go
refuses to build it (`directory prefix . does not contain modules listed in go.work`); the same
goes for any CI job you add with `working-directory:` set to such a module.

**Build tags.** golangci-lint, like `go build`, skips files behind a `//go:build` tag it is not
given. When CI builds or tests with `-tags <tag>` (an `integration` suite), set the same tags in
the config, so the rule reaches those files too, and the audit stops reporting them as never
linted:

```yaml
run:
  build-tags: [integration]
```

## Prove each rule

Put a file that breaks the rule and one that follows it in a package the rule reaches, run
`golangci-lint run ./<that package>/...`, confirm only the bad file is reported, then delete
both. depguard `files` globs match the absolute path: `**/cart/*.go` matches `cart/a.go`,
`**/cart/**/*.go` does not.

## CI

Run `golangci-lint run` (or the `golangci/golangci-lint-action`) in a workflow that runs on pull
requests for the module's files, and `go test ./...`, which also type-checks it.

**After a baseline.** The team's own `golangci-lint run` step knows nothing of the ratchet's
baseline, so a rule baselined above 0 turns that step red. golangci-lint has its own way to report
only what a change adds: `only-new-issues: true` on `golangci/golangci-lint-action`, or
`--new-from-rev=<base ref>` on the command (the checkout needs the base commit, `fetch-depth: 0`).
Either keeps the team's step green on the baselined lines and red on new ones, alongside the
ratchet. The encode skill's step 5 ("A baseline and the team's own lint step") gives the other
choices; this is the Go form of its second one.

Slop Doctor counts `//nolint` comments (`// nolint` too, which golangci-lint also honours); adding one
fails the ratchet. Turn on `nolintlint` with
`require-explanation` and `require-specific` so the ones that stay name their linter and reason.
