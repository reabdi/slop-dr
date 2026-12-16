# API component: proving a change

Use this for each changed component with `"kind": "api"` in `plan.json`. The plan gives the
evidence directory (`evidence_dir`), and for each component the map files that match its changed
files, with the operations in each. Read `.claude/skills/verify-<component>/SKILL.md` first. It
says how to start the server and how to write a request file, and its proof bar is the standard
this evidence must meet. Run every command from the repository root. Below, `call` is
`python3 .claude/skills/verify-<component>/call.py` and `<evidence dir>` is the plan's
`evidence_dir`.

## What may leave the evidence folder

The component is sensitive unless the plan says `"sensitive": false`. For a sensitive component:

- Exchange files stay in `<evidence dir>`, which git ignores. `call` writes each body as its shape
  only, but keep the files there anyway.
- Your replies, commits, maps, and `exercised.json` may name operations by method and path
  template, statuses, counts, and key paths from a shape, such as `$.items[].id`. Nothing else.
- Never quote a body, a header value, a query value, or a server log line. Describe what you saw
  in words, such as "201, and the GET after it returns the new pet".
- Request files hold invented values only. Credentials come from environment variables.

For a component that is not sensitive, exchanges record bodies in full. You may quote them.

## 1. Check the map still describes the change

For each operation in the plan's `maps`, read its entry in the map and the change. Decide whether
the change alters what the entry says: a new status, a field added or removed, a new required
input, an operation added or removed. When it does, update the entry and its request files in the
same change, tell the person, and check the new behaviour. A map that describes the old behaviour
sends the next agent to check the wrong thing. When the change adds an operation no entry
describes, add an entry.

## 2. Deterministic checks

```bash
python3 .slop-dr/bin/verify.py ci --component <component> --evidence <evidence dir>
```

It runs the tests and the drift check, and writes `<evidence dir>/verify.json`, which the
summary reads. It must exit 0.

- `fail <component> drift` or `fail <component> snapshot:<name>`: the code no longer produces the
  committed contract. When the change meant to alter the API, regenerate the contract with the
  skill's "When the contract changes" command, read the diff, and commit it in this change. When
  it did not, the change broke the contract: tell the person.
- `fail <component> verify`: a test failed. Find the cause. Change a test's expectation only when
  the person confirms the new behaviour is intended.

## 3. Start the server and check it

1. Start the server as the skill's "How to launch" section says. If it was already running and
   does not reload on change, restart it: a stale server gives evidence about old code.
2. `python3 .slop-dr/bin/verify.py doctor --component <component>` must exit 0. Do not call
   anything until it does.

When the first call does not show the change, suspect a stale server: restart it and call again
before you record a failure.

## 4. Call each planned operation

For every operation in the plan's `maps` for this component, open its map file. When the map's
frontmatter lists the operation under `unreachable`, record it as `unreachable` with that reason
code without calling it (step 5), unless this machine does have what it needs; then call it as
usual. Call every other operation as its "Driving it" section says:

```bash
call .claude/skills/verify-<component>/requests/<operation>-ok.json --evidence <evidence dir>
```

- Send the success path and at least one error path the contract declares: a missing required
  field, a bad id, no credentials. Write a new request file when the change needs one, with
  invented values.
- After a write, read the result back with a second request and check it.
- Compare each exchange with the contract: the status, and the key paths of the response body.
- Each call writes `<evidence dir>/<component>/exchanges/<id>.json`, or `<id>-2.json` and so on
  when the same request already ran, and prints the path. That path, relative to the evidence
  directory, is the artifact.
- `call` exits 1 when the status is not one `expect` names. That is a finding, not a reason to
  change `expect`. Read the exchange and decide whether the code or the request file is wrong.

When the change also touches files the plan lists under `unmapped`, call the operations those
files serve if you can find them, and tell the person what you called. The summary lists those
files under "Not covered by any map" either way.

## 5. Record what was exercised

Write `<evidence dir>/exercised.json`: one object per planned operation.

```json
[{"component": "pets", "map": "pets.md", "entry": "create-pet",
  "status": "exercised", "observed": "POST /pets: 201 with $.id; 422 without $.name; GET /pets/{id} returns it",
  "artifacts": ["pets/exchanges/create-pet-ok.json", "pets/exchanges/create-pet-invalid.json"], "reason": ""}]
```

- `map` is the map file's basename. `artifacts` are paths inside the evidence directory.
- `status` is `exercised` when you called it and compared the result, `unreachable` when you
  could not reach it, or `skipped` when you chose not to call it. The last two need a `reason`
  and a `reason_code`. So does every path you left out of an exercised entry: say so in
  `observed`, such as "success checked; the 409 path needs two clients at once".
- `reason_code` is one of: `needs_backend` (a database or service that is not running here),
  `needs_account` (no credentials for it here), `needs_data` (records that do not exist here),
  `needs_hardware`, `native_only`, `driver_limit` (the driver cannot call it: a streaming,
  WebSocket, or gRPC operation), `out_of_scope` (the change cannot affect it), or `other`. The
  summary shows the code for every component and the `reason` text only for a component that is
  not sensitive, so the code must be the true one.
- When an operation did not behave as the map or the contract says, record it as exercised, say
  what happened, and tell the person. That is a finding.

When you find an operation unreachable that its map does not list under `unreachable`, add it to
the list, with the same reason code, in the same change.

Record every planned operation, including ones you could not call. An operation with no record
shows up in the summary as `no record`, which tells the reviewer nothing.

If you edited a map or a request file in step 1 or 4, commit the edit and run `slopdr prove plan`
again before you write this file. The plan was made before the edit, so it is out of date.

## 6. Report

Tell the person the result of `verify.py ci` and `doctor`, which operations you called and on
which paths, any status or field that differed from the contract, and any operation you could
not call, with its code.

The summary opens with a result line. `**Result: proven.**` only when every planned operation was
exercised and the doctor and deterministic checks passed. `**Result: partly proven.**` when the
only operations not exercised are ones the map declares unreachable, recorded with the declared
code, and at least one was exercised. Otherwise `**Result: not proven.**` with its reasons. Quote
it in your report, and never call a `not proven` result proven.

## 7. Clean up

Stop the server if you started it. Leave the exchange files in the evidence directory.
