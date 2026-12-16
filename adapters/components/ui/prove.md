# UI component: proving a change

Use this for each changed component with `"kind": "ui"` in `plan.json`. The plan gives you the
evidence directory (`evidence_dir`), and for each component the map files that match its changed files, and the entries in each.
The skill at `.claude/skills/verify-<component>/SKILL.md` says how to start the app and lists
the driver commands; read it first, including its proof bar, which is the standard this
evidence must meet. Run every command from the repository root. Below, `control` is
`node .claude/skills/verify-<component>/control.mjs` and `<evidence dir>` is the plan's
`evidence_dir`.

## 1. Start and check

1. Start the app the way the skill's "How to launch" section says. When it is already running
   and was not rebuilt after the last source change, rebuild or restart it, because a stale build
   gives evidence about old code.
2. `control launch`
3. `control doctor`, which must exit 0. If it exits 1, fix what it reports and run it again. Do
   not drive anything until it passes, because evidence from an unreachable or stale app proves
   nothing about this change.
   - `freshness: STALE (...)` is a readiness failure: rebuild or restart the app, then run
     `doctor` again. Never work around it by editing or removing the `freshness` setting.
   - `freshness: not checked; ...` means no check is configured: restart the app, or
     confirm it rebuilt, after the last source change.

When the first entry you drive does not show the change, suspect a stale build: restart the app,
drive it again, and only then record what you saw.

## 2. Drive each planned entry

For every entry in the plan's `maps` for this component, open its map file (the plan gives the
path) and compare the entry with the change first. When the change alters what the entry says
happens, update the entry and its "Driving it" steps to the new behaviour in the same change, tell
the person, and drive the new behaviour: a map that describes the old behaviour sends the next
agent to check the wrong thing. When the change adds behaviour no entry describes, add an entry.
When the map's frontmatter lists the entry under `unreachable`, record it as `unreachable` with
that reason code without driving it (step 3), unless this machine does have what it needs; then
drive it as usual. Drive every other entry as its "Driving it" section says:

- Reach it through each entry point in "How to get to it" that the change can affect, not only
  the most direct one.
- Drive the paths the entry has among success, cancel, error, and empty, where the change can
  affect them.
- Check what the map says happens on reload, or on leaving and returning: the result is kept, or
  it resets. Some results are meant to reset, so check against the map rather than expecting the
  result to survive.
- After each action that matters, run `control wait-settle`, then read the end state with
  `control eval` or `control snapshot`, and check the side effect the map names.
- Save screenshots inside the evidence directory as `<entry>-<state>.png`, where `<state>` is a
  short word of your choosing for what the screenshot shows:
  `control screenshot <evidence dir>/<entry>-<state>.png`, for example
  `.slop-dr/evidence/my-branch/reveal-message-success.png`.

When the change also touches files the plan lists under `unmapped`, drive what those files
affect if you can find it from the user's side, and tell the person what you drove; the
summary lists those files under "Not covered by any map" either way.

## 3. Record what happened

Write `<evidence dir>/exercised.json`: a JSON list with one object per planned entry.

```json
[{"component": "web", "map": "panel.md", "entry": "reveal-message",
  "status": "exercised", "observed": "message shown after click; hidden again after reload, as the map says",
  "artifacts": ["reveal-message-success.png"], "reason": ""}]
```

- `map` is the map file's basename; `artifacts` are file names inside the evidence directory.
- `status` is `exercised` when you drove it and saw the expected end state, `unreachable` when
  you could not get to it (for example it needs an account or data this machine lacks), or
  `skipped` when you chose not to drive it. The last two need a `reason` and a `reason_code`,
  and so does every path you left out of an exercised entry: put that in `observed`, such as
  "success and reload checked; error path not reachable without a failing server".
- `reason_code` is one of: `needs_backend` (a server or API that is not running here),
  `needs_account` (a login or role this machine has no credentials for), `needs_data` (records
  or state that do not exist here), `needs_hardware` (a microphone, camera, paired device, or other device
  this machine lacks), `native_only` (behaviour that exists only in a native build, such as a
  secure store or device discovery that does nothing in the web build), `driver_limit` (the driver cannot do it: it cannot stub a network response or
  catch a state shorter than a command round trip), `out_of_scope` (the change cannot affect the
  entry), or `other`. The map's `unreachable` list gives the code for entries known to be
  unreachable. The summary shows the code for every component and the `reason` text only for a
  component that is not sensitive, so the code must be the true one.
- `observed` says what you saw, in a sentence. If an entry did not behave as the map says,
  record it as exercised, say what actually happened, and tell the person: that is a finding,
  not a failure to record.

When you find an entry unreachable that its map does not list under `unreachable`, add it to the
list, with the same reason code, in the same change, so the next run and the audit know.

Record every planned entry, including ones you could not drive. An entry with no record shows up
in the summary as `no record`, which tells the reviewer nothing about why.

If you edited a map file in step 2 or 3, commit the edit and run `slopdr prove plan` again before you
write this file: the plan was made before the edit, so its entries and its list of Slop Doctor
files changed are out of date.

The summary opens with a result line, `**Result: proven.**` only when every planned entry was
exercised and the doctor and deterministic checks passed; `**Result: partly proven.**` when the
only entries not exercised are ones the map declares unreachable, recorded with the declared code,
and at least one entry was exercised; otherwise `**Result: not proven.**` with its reasons. Quote
it in your report, and never call a `not proven` result proven.

## Page text from a sensitive component

For a sensitive component, the driver's `snapshot`, `eval`, and `doctor` output can contain page
text that shows records (`doctor` prints the page title). You may read it to drive the entries.
When it is long, send it to a file inside the evidence directory and read the file, for example
`control snapshot > <evidence dir>/<entry>-snapshot.txt`. Never copy page text into your replies,
commit messages, map files, or `exercised.json`; describe what you saw in words, such as "the
message appears after the click and is hidden again after a reload".

## 4. Clean up

Run `control close`, including when a step failed, so no browser is left running. Stop the app
if you started it.
