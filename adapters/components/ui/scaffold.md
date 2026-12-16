# UI component: setting up verification

Use this for a component with `"kind": "ui"` in `.slop-dr/config.json`. The goal is a
project-local skill at `.claude/skills/verify-<component>/` that lets any agent launch the
interface, drive it like a user, and collect evidence, without writing browser tooling each
time. The templates named below are in the `templates/` directory beside this file. Run every
command from the root of the target repository.

## 1. Find out what already exists

Look before adding anything, because wrapping what the team already runs keeps one source of
truth.

- **End-to-end suite.** Look for `playwright.config.*`, `cypress.config.*`, `cypress/`,
  `e2e/`, and `test:e2e` or `e2e` scripts in each `package.json`. Note the exact command the
  team runs, for example `npx playwright test` or `npm run test:e2e`.
- **How the app starts locally.** Read the `dev` or `start` scripts in `package.json`, the
  README, and any `docker-compose.yml`. Note the start command, the URL it serves (often
  `http://localhost:3000/` or `http://localhost:5173/`), and what it prints when it is ready.
  Some apps have nothing to start: they are opened from a file, such as `web/index.html`, with no
  server. In that case note the entry file's path from the repository root; there is no start
  command and no ready signal.
  When the dev server picks another port if its usual one is taken (Vite does), the start
  command must fix the port and fail when it is taken, so `baseUrl` cannot silently point at
  another server. For Vite, add `--port <n> --strictPort`, for example
  `npm --prefix client-web run dev -- --port 5173 --strictPort`.
- **Whether the app rebuilds on change, and how `doctor` checks freshness.** A server that
  serves a build older than the source gives evidence about old code. Find out whether the start
  command rebuilds when a source file changes. Check it does not turn watching off: some tools stop
  watching when an environment variable such as `CI=1` is set, or with a flag such as
  `--no-watch`. To tell, start the app, change a visible string in a source file, and reload the
  page: the new string must show without a restart. Undo the change afterwards. Then choose the
  `freshness` setting for `control.config.json` with the person (step 3 writes it):
  - The dev server rebuilds on change (the check above passed): `{"mode": "watch"}`. `doctor`
    then prints `freshness: not checked (declared: the app rebuilds on change)`.
  - The app is built and then served, such as a `dist/` folder: `{"mode": "stamp", "file":
    "<build output>", "sources": ["<source dir>", ...]}`, with `file` a file every build writes,
    such as `"web/dist/index.html"`, and `sources` the directories the build reads, such as
    `["web/src"]`. Paths are relative to the repository root.
  - The server does not rebuild and serves the source as it was when it started: make the start
    command touch a stamp file first, and use that file:
    `mkdir -p .slop-dr/evidence && touch .slop-dr/evidence/.app-started && <start command>`, with
    `{"mode": "stamp", "file": ".slop-dr/evidence/.app-started", "sources": ["<source dir>"]}`.
    The app must be restarted after every source change; `doctor` fails until it is.
  - An app opened from a file needs no setting: `doctor` prints `freshness: fresh (the page is
    read from disk)`.

  With `stamp`, `doctor` fails with `freshness: STALE (...)` when any file under `sources`
  (outside `node_modules` and dot-directories) was modified after `file`, or `file` does not
  exist. Without a setting, `doctor` prints `freshness: not checked`, so prefer one.
- **Stable selectors.** Search the component's source for `data-testid`, `data-test`,
  `data-cy`, and `aria-label`. Note which convention is used, so the maps use it too. If there
  are none, use roles with names and visible text, and list that under each map's Gotchas.

**React Native through Expo web.** The driver drives a browser, so for a React Native app it drives
the Expo web target. That target needs its own dependencies (usually `react-dom` and
`react-native-web`); check whether the app already builds for web before proposing them. Native
modules do nothing on web, so an entry that depends on one (a secure store, device discovery,
Bluetooth) gets the reason code `native_only`; keep `needs_hardware` for an entry that needs a
paired device or a sensor this machine lacks. Selectors use the components' `testID` props, which
render as `data-testid`, so `[data-testid="..."]` finds them.

**Ask before adding a dependency.** Ask the person before you add any dependency other than
`playwright` (step 3 covers that one), because it changes their build and their lock file. List
every dependency you added, with its version and the `package.json` it went into, in your report.

## 2. Wrap the existing end-to-end suite

`commands.verify` is the deterministic check CI runs for this component.

When an end-to-end suite exists, set `commands.verify` in the component's entry in
`.slop-dr/config.json` to the exact command from step 1, for example
`"verify": "npm run test:e2e"`. Do not write a new suite: a second suite drifts from the first
and the team will stop trusting both. Because the suite drives the app, also set `"e2e": true` in
the component's `verify` settings (inside its existing `verify` object when it has one):

```json
"commands": {"verify": "npm run test:e2e", "doctor": "..."},
"verify": {"e2e": true}
```

When there is no end-to-end suite, `commands.verify` can be any deterministic check the person
agrees to, such as the unit tests or a build. Be plain with them about what that means: the audit
check `l3.ui_verify_command` passes for a weaker stand-in all the same, so the audit no longer
shows that nothing drives the interface in CI. Tell them in a sentence what the command checks and
what it does not (for example "the unit tests run; no test opens the page in a browser"). Leave
`e2e` out of the `verify` settings for a stand-in, and tell them that layer 3 stays at level 2
until an end-to-end suite exists. Never set `"e2e": true` for a stand-in: it is how the audit
tells an interface that CI drives from one that is only scaffolded. If they do not want a
stand-in, leave `commands.verify` unset; the audit reports it as a gap, and adding a suite is a
separate piece of work for them to plan.

## 3. Install the driver

1. Create `.claude/skills/verify-<component>/` and copy `templates/control.mjs` and
   `templates/control.config.json` into it, as they are. The driver is Slop Doctor's code, not
   written to the team's lint rules: when the repo has an ESLint flat config (`eslint.config.*`)
   that the team's lint runs over the repository root, add `".claude/skills/verify-*/"` to its
   global ignores (`{ ignores: [".claude/skills/verify-*/"] }` as its own array entry, or in the
   one it has), and when `prettier --check` runs over the root, add the same line to
   `.prettierignore`. A config in a subfolder, run from there (`web/eslint.config.js` with
   `eslint .` in `web/`), never reaches `.claude/` and needs nothing; an entry there would match
   nothing. verify-init's step 8 runs the team's own lint to confirm it.
2. Edit `control.config.json`: set `baseUrl` to the URL from step 1, and `freshness` to the
   setting chosen in step 1, for example:

   ```json
   {"baseUrl": "http://localhost:4173/", "port": 9333,
    "freshness": {"mode": "stamp", "file": "web/dist/index.html", "sources": ["web/src"]}}
   ```

   For an app opened from a file, set `baseUrl` to the entry file's path from the repository root
   instead, such as `"web/index.html"`; the driver turns it into a `file://` URL when it runs, so
   the committed config holds no path that only works on this machine. Keep `port` at `9333`; it is the browser's
   remote debugging port. When another checkout on the same machine already runs a browser on it,
   set `SLOPDR_UI_PORT` to a free port in that shell (`SLOPDR_UI_PORT=9334 node
   .claude/skills/verify-<component>/control.mjs launch`, and the same variable for later commands
   in that shell) rather than change the committed config.
3. The driver needs the `playwright` npm package, version 1.49 or newer. It looks for it in this
   order: in `node_modules` directories above the driver (that is, at the repository root), then
   in the directory named by `"playwrightFrom"` in `control.config.json`, then in the directory
   the driver is run from. Check each `package.json` first; it may already be there. When
   Playwright is a dependency of a sub-package, such as `client-web/package.json`, set
   `"playwrightFrom"` to that directory, relative to the repository root, rather than installing
   a second copy at the root:

   ```json
   {"baseUrl": "http://localhost:5173/", "port": 9333, "playwrightFrom": "client-web"}
   ```

   If it is in neither place, ask the person before adding it, because it changes their
   dependencies. With their agreement, run `npm install --save-dev playwright` in the repository
   root, or in the sub-package and set `playwrightFrom` (use the repo's own package manager if it
   has a lock file for one, such as `pnpm add -D playwright` or `yarn add -D playwright`).

   Each Playwright version drives one specific Chromium build, so check that build is present.
   In the directory that holds Playwright, run:

   ```bash
   npx playwright install --dry-run chromium
   ```

   It downloads nothing and prints, for each browser, the build it wants and its
   `Install location`. When the `chromium-<build>` location does not exist, run
   `npx playwright install chromium` in the same directory. When the machine is offline, the
   download fails: tell the person which build is missing, and list the builds already cached
   (`ls ~/.cache/ms-playwright` on Linux, `~/Library/Caches/ms-playwright` on macOS,
   `%LOCALAPPDATA%\ms-playwright` on Windows). Ask whether to install it once online, or to pin
   the Playwright version that wants a cached build. When the build is missing, `control launch`
   exits 2 and names the path it expected.

   When the app needs extra Chromium flags, list them in `"chromiumArgs"`; the driver adds them
   at launch. For example, for an app that asks for the microphone, a fake device and an
   automatic permission grant:

   ```json
   "chromiumArgs": ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"]
   ```
4. Set `commands.doctor` in the component's entry to
   `node .claude/skills/verify-<component>/control.mjs doctor`.
5. Check the driver loads: `node .claude/skills/verify-<component>/control.mjs --help` exits 0.

`.slop-dr/config.json` must stay strict JSON, because the CI script reads it with a plain JSON
parser.

## 4. Write the skill

Copy `templates/SKILL.md` to `.claude/skills/verify-<component>/SKILL.md` and fill it in:

- The values to fill in are written in double braces, such as `{{component}}`. Text in angle
  brackets, such as `<selector>` in the command table, stays as it is.
- Replace `{{component}}` with the component's name and `{{paths}}` with its `paths` globs.
- Under "How to launch", replace `{{start command}}` and `{{ready signal}}` with what you found
  in step 1; for a stamp file, the start command includes the `touch`. Replace `{{rebuild}}`
  with what step 1 found: that the app rebuilds when a source file changes, that it is built and
  must be rebuilt after a source change, or that it does not rebuild (name the reason, such as
  `CI=1` turning watching off) and must be restarted after every source change, before anything is
  driven. For an app opened from
  a file, replace that whole first item with one saying there is nothing to start: the driver
  opens the entry file named by `baseUrl` directly, and a reload picks up a change.
- Check that nothing is left to fill in. This must print nothing:

  ```bash
  grep -n '{{' .claude/skills/verify-<component>/SKILL.md
  ```
- Keep every section: How to launch, Commands, Proof bar, Driving conventions, Feature map,
  Cleanup. The audit checks for the `## Proof bar` heading (`l3.ui_proof_bar`), and the agents
  that use the skill rely on the rest.
- Add repo-specific facts where they help, such as test accounts to log in with or a seed
  command for sample data. Do not weaken the proof bar.
- Add these two items, word for word, at the end of the "Proof bar" list:

  ```markdown
  - **Never skip, sleep on, or retry a failing or flaky test to get a pass;** find the cause, or
    delete the test and record why in the pull request.
  - **Three fix rounds, then a person decides.** When three fix rounds have not made a check or
    an entry pass, stop and hand the decision to the person, with what you tried in each round and
    what it showed.
  ```

## 5. Write the feature map

The map tells a future agent what to drive for a change, without reading source.

1. List the component's source areas: the features a user can see, and the files that hold
   each. The audit's check `l3.maps_cover_paths` counts only files that match the component's
   stack's source globs (for a TypeScript component, `.ts`, `.tsx`, `.js`, `.jsx`, `.mjs`, and
   `.cjs` files), so for a TypeScript component `web/index.html` does not count, while
   `web/vite.config.ts` does. It passes only when every such file, apart from those
   `verify.coverage_exclude` names, is matched by the `paths` of some well-formed map; its
   detail says how many are (`<m> of <n>`) and names the first unmatched ones. Exclude files
   no behaviour lives in (build config, generated code) rather than mapping them.
2. For each area, copy `templates/feature-map.md` to
   `.claude/skills/verify-<component>/references/<area>.md`.
3. Set `paths` to the quoted source globs for that area, such as `"web/src/panel/**"`. When
   `src/` is flat, with each feature in its own files rather than its own directory, list the
   feature's individual files instead, such as `"web/src/Panel.tsx"` and `"web/src/panel.css"`:
   a glob over the whole of `src/` would plan every entry for any change.
4. Under "Sub-features", write one entry per behaviour a user can see, as
   `- <entry-name>: <sentence>`. Name behaviours, not functions or files: `reveal-message`,
   not `handleClick`. Keep entry names short, lowercase, and hyphenated; `prove` refers to them
   by name.
5. Fill in "How to get to it", "Driving it" (the exact `control` commands and selectors), and
   "Gotchas". Keep each file short enough to run from without opening the source; a page or so.
   Keep the four headings in that order: the audit reports a map with a missing or misordered
   heading as malformed and ignores it.
6. Declare each entry the standard setup cannot exercise in the frontmatter's `unreachable`
   list: an entry that needs a backend, an account, data, or hardware the standard setup lacks,
   or that the driver cannot drive. Replace `unreachable: []` with one item per entry, as
   `<entry-name>: <reason code>`, with the code one of `needs_backend`, `needs_account`,
   `needs_data`, `needs_hardware`, `native_only`, `driver_limit`, `out_of_scope`, or `other`:

   ```yaml
   unreachable:
     - export-report: needs_account
     - scan-badge: needs_hardware
   ```

   Each name must be an entry under "Sub-features", or the audit reports the map as malformed.
   Leave `unreachable: []` when every entry can be exercised. Keep the list current when entries
   change: it is the only place that says what cannot be exercised, `prove` records these entries
   without driving them, and the audit reports the share of mapped behaviours that can be
   exercised.

Aim to cover every source file. Run the audit afterwards, with the CLI path the verify-init
skill gives:

```bash
slopdr audit --repo .
```

The files no map matches are named in the detail of the `l3.maps_cover_paths` gap, the first
five of them with a count, such as `5 of 7 source files are matched by a map; not matched:
web/vite.config.ts, web/src/list/List.tsx`: in `.slop-dr/audit.json`, and in `.slop-dr/audit.md`
under "Top gaps" when the gap is among the first ten. Add a map, or widen a map's `paths`, for
each feature they belong to. An area with
nothing a user can drive, such as server code the page never loads, or test folders, needs no
map: with the person's agreement, list its globs in `verify.coverage_exclude` in the component's
`verify` settings, and tell them what is excluded and why. Tell the person about any area you
left uncovered for another reason.

Write maps all the same for areas a user can reach but the standard setup cannot: features that
need a backend, an account, data, or hardware that is not there. Then `prove` plans their entries
and reports them as unreachable with a reason code, instead of the change looking fully covered.
Declare those entries in each map's `unreachable` list (item 6 above). The driver's known limits,
listed in the skill, are the `driver_limit` cases.

## 6. Prove the harness works

Run this once, end to end, before calling the setup done, so the first real use is not also
the first test of the driver. Below, `control` is
`node .claude/skills/verify-<component>/control.mjs`.

1. Start the app with the start command from step 1 (skip this for an app opened from a file).
2. `control launch`
3. `control doctor`, which must exit 0. Check its `freshness:` line matches the setting from
   step 1: `fresh (...)` for `stamp` or an app opened from a file, `not checked (declared: ...)`
   for `watch`. A `STALE` line means the app is older than its source: rebuild or restart it and
   run `doctor` again. If it stays `STALE` right after a rebuild or restart, `file` or `sources` is
   wrong (for example the build does not write `file`); fix the setting, not the check.
4. Drive one map entry exactly as its "Driving it" section says, ending with `control
   wait-settle` and a `control eval` or `control snapshot` that shows the end state.
5. `control screenshot .slop-dr/evidence/verify-init/<entry>-<state>.png`, where `<state>` is a
   short word for what it shows, such as `reveal-message-success.png`, and confirm the file
   exists and shows the end state.
6. `control close`, then stop the app.

If a step fails, fix the skill, the map, or `control.config.json` and run the sequence again.
After three fix rounds that do not make it pass, stop and hand the decision to the person, with
what you tried in each round. Tell the person what you ran and what each step showed.

For a sensitive component, the driver's `snapshot`, `eval`, and `doctor` output can contain page
text that shows records (`doctor` prints the page title). You may read it to do this work. When it
is long, send it to a file under the evidence directory and read the file:

```bash
mkdir -p .slop-dr/evidence/verify-init
node .claude/skills/verify-<component>/control.mjs snapshot > .slop-dr/evidence/verify-init/snapshot.txt
```

Never copy page text into your replies, commit messages, map files, or `exercised.json`; describe
what you saw in words, such as "the list shows three rows after the filter".
