# TypeScript stack: types first, then ESLint, then ast-grep

Pick the first option that can express the guardrail.

The audit reads ESLint, Oxlint, Biome, and xo as linters and `tsc` (a `tsconfig.json`) as the type
checker; in CI, `vue-tsc`, `ngc`, and `svelte-check` count as running it. It follows package
scripts and Nx, turbo, and npm-run-all targets to the tools they run. Strict mode counts only
when no strict-family flag is switched back off along the `extends` chain, at every path root
of the component. From TypeScript 6.0 a config that never sets `strict` counts as strict, and
an `extends` that names a workspace package is read from that package. An `extends` package
outside the repository (in `node_modules`) is not read: when no file read sets `strict`, strict
is unknown, and a `declared` entry settles it. Biome counts only when
its file filters leave in some of the component's files. A vite-plus `lint` block in
`vite.config.*` counts as an Oxlint config, and `vp lint` and `vp check` as running Oxlint. The
nearest ESLint config is read with the configs it extends or imports by relative path, and,
for a legacy `.eslintrc` without `root: true`, the next one up. Encode rules in ESLint or
ast-grep: the ratchet has no Oxlint, Biome, or xo normalizer.

A tsconfig covers only the files its `files`, `include`, and `exclude` leave in, after
`extends`, and `.js` files only with `allowJs` or `checkJs`; `tsc --noCheck` checks nothing.
Plain `tsc` on a solution config (`references`) checks no referenced project: run `tsc -b` in
CI so the audit credits them.
An ESLint config whose global ignores leave out all of a component's files gives it no linter.
A `no-restricted-*` rule counts only when it is on and has at least one entry. A plugin whose
rules are defined in the config, or imported from a relative path, counts as custom rules.

Checked against ESLint 10.15 (legacy config: ESLint 8.57), eslint-plugin-import 2.32, and
TypeScript 5.9, 6.0 and 7.0.

## Option A (rung 1): make the bad form fail to compile

Change a type or an API so the bad form is a type error: narrow a parameter type, make a
constructor private behind a factory, stop exporting the raw helper, use a branded type.
`tsc` then enforces the rule with no lint config at all.

## Option B (rung 2): an ESLint rule

Use one of the built-in restriction rules, each with a custom `message`:

- `no-restricted-imports` (modules and named imports)
- `no-restricted-syntax` (AST selectors)
- `no-restricted-globals`
- `no-restricted-properties`

Add to the existing ESLint config; never replace it or reformat it.

A stock ESLint rule also fits here when one expresses the correction exactly (for example
`eqeqeq` or `no-console`): turn it on in the existing config. Its message cannot be changed, so it
cannot name the replacement; when the correction needs to name one, use a `no-restricted-*` rule
with a `message`, or an ast-grep rule.

A global `no-restricted-imports` entry is a banned API, not a module boundary. The audit counts
a boundary from dependency-cruiser, ESLint `no-restricted-paths` (from `eslint-plugin-import`),
`eslint-plugin-boundaries`, or a `no-restricted-imports` (or `n/no-restricted-import`) rule in a block whose `files` names a
directory and that forbids another in-repo package or directory. When the rule is a boundary,
use one of those, for example:

```js
{
  rules: {
    "import/no-restricted-paths": ["error", {
      zones: [{
        target: "./src/ui",
        from: "./src/db",
        message: "UI code must not touch the database. Call the matching function in src/api/ instead, which handles auth and caching.",
      }],
    }],
  },
},
```

## Option C (rung 2): an ast-grep rule

When neither of the above can express it, write an ast-grep rule as the generic stack's
`scaffold.md` describes (`adapters/stacks/generic/scaffold.md`).

## The message says how to fix the root cause

Every rule's `message` must tell the reader what to do instead, naming the replacement.
The message is what an agent sees when the rule fires.

- Bad: `Do not import axios.`
- Good: `Use the shared client from src/lib/http.ts; it adds auth headers, retries, and timeouts.`

## Keep fixtures out of the repo's own checks

The ratchet ignores `.slop-dr/`, but the repo's own `eslint .` with a flat config does not, so a
committed bad fixture would fail the team's existing CI. Before committing fixtures, exclude
`.slop-dr` where needed:

- ESLint flat config (`eslint.config.*`): add a global ignores object as its own array entry,
  `{ ignores: [".slop-dr/", ".claude/skills/verify-*/"] }`. The second pattern keeps out the
  driver `/slop-dr:verify-init` copies into the repo (`control.mjs`), which is Slop Doctor's code
  and not written to the team's rules. Legacy config (`.eslintrc*`, `package.json` `eslintConfig`):
  nothing to add, because it ignores folders whose names start with `.` by default.
- `tsconfig.json`: nothing to add. Its `include` wildcards, the default `**/*` too, skip folders
  whose names start with `.`, so `tsc` never reads `.slop-dr/`. Do not add `".slop-dr"` to
  `exclude`: the fixture `tsconfig.json` below would inherit it and find no input (TS18003).

The proof commands then need one change each to still check a fixture by explicit path:

- ESLint skips an ignored file even when it is named on the command line, and only warns
  `File ignored because of a matching ignore pattern` (legacy config: `File ignored by
  default`). Add `--no-ignore` to the proof command:
  `npx eslint --no-ignore --format json .slop-dr/rules/fixtures/<rule-name>/bad.ts`. With
  `--stdin --stdin-filename <a path inside the rule's scope>`, the file name is outside
  `.slop-dr/`, so nothing else is needed.
- `tsc` given a file name does not use `tsconfig.json`: TypeScript 5 ignores it completely, so
  the fixture would be checked without the repo's compiler options, and TypeScript 6 and later
  refuse with error TS5112. Instead put a `tsconfig.json` in the fixture folder that extends the
  one covering the component (here the root one, four folders up), includes only the fixture
  folder, and clears any inherited `exclude`, and run `tsc -p` on it:

  ```json
  {"extends": "../../../../tsconfig.json", "compilerOptions": {"noEmit": true}, "include": ["*.ts"], "exclude": []}
  ```

  ```bash
  npx tsc -p .slop-dr/rules/fixtures/<rule-name>/tsconfig.json --pretty false
  ```

  One run checks both files: the output must name `bad.ts` with the expected error and must not
  name `good.ts`.

## Add the checks to config

Add these entries to the `checks` list in `.slop-dr/config.json` once each, with `cwd` set to a
directory that contains every file the tool has to read: the component's root when the component
is one folder, else the repository root `"."` (then point `tsc` at the component's config with
`-p <path>/tsconfig.json`):

```json
{"tool": "eslint", "format": "eslint", "command": "npx eslint . --format json", "cwd": "."}
{"tool": "tsc", "format": "tsc", "command": "npx tsc --noEmit --pretty false", "cwd": "."}
```

That `tsc` entry needs a `tsconfig.json` in its `cwd`. A workspace with one tsconfig per package
and none at the root (only a `tsconfig.base.json`) gets one `tsc` entry per package tsconfig,
each with its own `tool` name, since baselines are named after `tool`:
`{"tool": "tsc-api", "format": "tsc", "command": "npx tsc --noEmit --pretty false -p packages/api/tsconfig.json", "cwd": ".", "paths": ["packages/api/**"]}`.

The ratchet runs each command in a plain shell, where `node_modules/.bin` is not on PATH, so a
bare `eslint` or `tsc` is not found in CI (or finds some other copy on this machine). Run them
through the package manager the repo uses: `npx` with npm, `pnpm exec` with pnpm, `yarn` with
Yarn. The workflow must install the packages first (`npm ci`, `pnpm install --frozen-lockfile`,
`yarn install --immutable`); `slopdr vendor` drafts that step from the lockfile when a check
entry's command starts with `npx`, `pnpm`, `yarn` or another Node runner.
