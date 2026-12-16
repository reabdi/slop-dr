---
name: verify-{{component}}
description: Drives the {{component}} user interface in a real browser to check that a change works, and collects screenshots and page state as evidence. Use after changing anything under {{paths}}, before calling the change done or opening a pull request.
---

# Verify {{component}}

This skill runs the {{component}} interface the way a user does and records what happened. Tests
tell you the code does what the tests say; this tells you a person can actually use the change.
Every action goes through one reusable driver, `control.mjs` in this directory, so you never
need to write browser tooling yourself.

Run every command from the repository root. Below, `control` is shorthand for
`node .claude/skills/verify-{{component}}/control.mjs`.

## How to launch

1. Start the app: `{{start command}}`. It is ready when `{{ready signal}}`. The command fixes the
   port and fails when it is taken (for Vite, `--port <n> --strictPort`), so `baseUrl` cannot
   point at another server. {{rebuild}}
2. Start the browser: `control launch`. Add `--headed` if a person wants to watch. When the app
   has not finished its first build, `launch` exits 1 with the browser still running: wait for
   the ready signal, then run `control open /`.
3. Check the setup: `control doctor`. It must exit 0. It prints whether the browser is
   reachable, whether `baseUrl` (set in `control.config.json`) responds, whether the app is
   fresh, and which page is open. If it exits 1, fix what it names before driving anything:
   evidence from a dead server or a stale build proves nothing.
4. Read its `freshness:` line, which `freshness` in `control.config.json` controls:
   - `freshness: fresh (...)`: the app was built or started after the last source change, or the
     page is read straight from disk.
   - `freshness: STALE (...)`: a source file changed after the app was built or started, and
     `doctor` exits 1. Rebuild or restart the app as step 1 says, then run `doctor` again. Do not
     drive a stale app, and do not edit or remove the `freshness` setting to get past it: that
     only hides that the evidence would be about old code.
   - `freshness: not checked (declared: the app rebuilds on change)`: the dev server rebuilds on
     its own. Reload the page after each source change.
   - `freshness: not checked; ...`: nothing is configured, so the driver cannot tell which build
     the app is serving. Restart the app, or confirm it rebuilt, after the last source change and
     before you drive anything.

   When the first entry you drive does not show the change, suspect a stale build: restart the
   app and drive it again before you record a failure.

A command that cannot connect to the browser exits 1 within seconds and says so; run
`control close`, then `control launch`.

## Commands

| Command | What it does |
|---|---|
| `control launch [--headed]` | start Chromium and open `baseUrl`; it keeps running between commands |
| `control doctor` | report browser, `baseUrl`, freshness, and current page; exit 1 when the browser or `baseUrl` is unreachable or the app is stale |
| `control open <path>` | go to a path, resolved against `baseUrl`; `control open /` goes to the start page, which for an app opened from a file is the entry file itself |
| `control click <selector>` | click an element |
| `control type <selector> <text>` | fill a field, replacing its value |
| `control press <chord>` | press a key or chord, such as `Enter` or `Control+K` |
| `control wait-settle` | wait for network idle and 500 ms without DOM changes, at most 10 s |
| `control snapshot` | print the accessibility tree as indented text |
| `control eval <js>` | evaluate an expression in the page and print the JSON result |
| `control screenshot <file>` | save a PNG; the file must be under `.slop-dr/evidence/` |
| `control close` | close the browser and remove the driver state |

Commands other than `launch` and `doctor` exit 2 with `no browser: run launch first` when no
browser is running. They act on the most recently opened tab.

`control.config.json` holds `baseUrl` and `port` (the environment variable `SLOPDR_UI_PORT`
replaces `port` for one shell, when another checkout's browser holds it), and optionally `playwrightFrom` (the directory,
relative to the repository root, whose `node_modules` has Playwright), `chromiumArgs` (extra
Chromium flags added at launch), `launchTimeoutMs` (how long `launch` waits for Chromium, default
60000), and `freshness` (how `doctor` tells whether the app is current).

The driver's known limits:

- It cannot stub network requests, so a path that depends on a backend response needs the backend.
- It cannot capture a transient state shorter than a command round trip, such as a brief spinner.

An entry blocked by one of these is declared in its map's `unreachable` list with the reason code
`driver_limit`.

## Proof bar

A change counts as verified only when the evidence meets all of these:

- **Run `doctor` first, on a current build.** Its output belongs in the evidence, because it
  shows the browser and the app were live when you drove them, and its `freshness:` line shows
  whether the build was checked. A `STALE` line is a failure to fix before driving. When it says
  `not checked`, restart the app, or confirm it rebuilt, after the last source change.
- **Drive the real user path.** Reach the feature the way a user does, by clicking and typing
  from a page a user would start on. Calling internal functions with `eval`, or opening a deep
  link the user never sees, skips the part most likely to be broken.
- **Show the trigger and the stable end state.** Take a screenshot or snapshot right after the
  action that matters, then `wait-settle` and capture the final state. A spinner or a half-drawn
  list is not an end state.
- **Verify side effects, not only pixels.** After the path runs, read the state it should have
  changed: reload the page, or leave and return, and check the result is kept or reset as the
  map says, or use `eval` to read storage or the value the server returned. A screen that looks
  right can still have saved nothing.
- **Name every path you could not exercise, and why.** A path left out silently looks the same
  as a path that passed. Say which entry, which path (success, cancel, error, empty, or
  reload), and the reason, such as "needs a paid account" or "no way to force a 500 here".

## Driving conventions

- Use the selectors listed in each map's "Driving it" section. Prefer, in order: test ids
  (`[data-testid="..."]`), roles with names (`role=button[name="Save"]`), visible text
  (`text=Save`). Avoid layout selectors such as `div > div:nth-child(3)`; they break on any
  restyle and then the failure says nothing about the change.
- Run `control wait-settle` after every action that loads data or animates, before you read or
  capture anything.
- Use `control snapshot` to find out what is on the page and how it is labelled; use
  screenshots for evidence a person will look at.
- Save evidence under the evidence directory for the current change (`/slop-dr:prove` gives its
  path), with screenshots named `<entry>-<state>.png`, where `<state>` is a short word for what
  it shows, such as `reveal-message-success.png`.
- If this component is marked sensitive in `.slop-dr/config.json`, the output of `snapshot`,
  `eval`, and `doctor` can contain page text that shows records (`doctor` prints the page title).
  You may read it to do your work. When it is long, send it to a file in the evidence directory,
  such as `control snapshot > <evidence dir>/<entry>-snapshot.txt`, and read the file. Never copy
  page text into replies, commit messages, map files, or `exercised.json`; describe what you saw
  in words.

## Feature map

The `references/` directory holds one map file per feature area. Each lists the behaviours in
that area, how a user reaches them, how to drive them with `control`, and what usually misleads.
Read the map for the area you changed before driving it.

A map's frontmatter lists under `unreachable` the entries that cannot be exercised in the standard
setup, each with its reason code. It is the only place that says so. `/slop-dr:prove` records
those entries as `unreachable` with that code without driving them, unless this machine has what
they need. When an entry turns out to be unreachable and is not listed, add it to the list in the
same change.

## Cleanup

Run `control close` when you are done, including when a step failed, so no browser is left
running. If it prints `no browser: run launch first`, nothing was running and there is nothing to
clean up. Stop the app if you started it.
