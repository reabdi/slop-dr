---
name: verify-web
description: Drives the web user interface in a real browser to check that a change works, and collects screenshots and page state as evidence. Use after changing anything under `web/**`, before calling the change done or opening a pull request.
---

# Verify web

This skill runs the web interface the way a user does and records what happened. Tests
tell you the code does what the tests say; this tells you a person can actually use the change.
Every action goes through one reusable driver, `control.mjs` in this directory, so you never
need to write browser tooling yourself.

Run every command from the repository root. Below, `control` is shorthand for
`node .claude/skills/verify-web/control.mjs`.

## How to launch

1. Start the app: nothing to start; `web/index.html` is a static page opened from disk. It is always ready.
2. Start the browser: `control launch`. Add `--headed` if a person wants to watch.
3. Check the setup: `control doctor`. It must exit 0. It prints whether the browser is
   reachable, whether `baseUrl` (set in `control.config.json`) responds, and which page is open.
   If it exits 1, fix what it names before driving anything: evidence from a stale build or a
   dead server proves nothing.

## Commands

| Command | What it does |
|---|---|
| `control launch [--headed]` | start Chromium and open `baseUrl`; it keeps running between commands |
| `control doctor` | report browser, `baseUrl`, and current page; exit 1 when either is unreachable |
| `control open <path>` | go to a path, resolved against `baseUrl` |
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

## Proof bar

A change counts as verified only when the evidence meets all of these:

- **Run `doctor` first.** Its output belongs in the evidence, because it shows the browser and
  the app were live and current when you drove them.
- **Drive the real user path.** Reach the feature the way a user does, by clicking and typing
  from a page a user would start on. Calling internal functions with `eval`, or opening a deep
  link the user never sees, skips the part most likely to be broken.
- **Show the trigger and the stable end state.** Take a screenshot or snapshot right after the
  action that matters, then `wait-settle` and capture the final state. A spinner or a half-drawn
  list is not an end state.
- **Verify side effects, not only pixels.** After the path runs, read the state it should have
  changed: reload the page and check the change persisted, or use `eval` to read storage or the
  value the server returned. A screen that looks right can still have saved nothing.
- **Name every path you could not exercise, and why.** A path left out silently looks the same
  as a path that passed. Say which entry, which path (success, cancel, error, empty,
  persistence), and the reason, such as "needs a paid account" or "no way to force a 500 here".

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
  path), with names that say what they show, such as `reveal-message-after-click.png`.

## Feature map

The `references/` directory holds one map file per feature area. Each lists the behaviours in
that area, how a user reaches them, how to drive them with `control`, and what usually misleads.
Read the map for the area you changed before driving it.

## Cleanup

Run `control close` when you are done, including when a step failed, so no browser is left
running. If it prints `no browser: run launch first`, nothing was running and there is nothing to
clean up. Stop the app if you started it.
