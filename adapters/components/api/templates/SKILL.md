---
name: verify-{{component}}
description: Checks the {{component}} API against its committed contract and calls it the way a client does, recording each request and response as evidence. Use after changing anything under {{paths}}, before calling the change done or opening a pull request.
---

# Verify {{component}}

This skill checks the {{component}} API in two ways. The deterministic checks run the repo's own
tests and compare the contract with the code. The driver, `call.py` in this directory, then sends
real requests to a running server and records each exchange. Tests show the code matches the
tests. The exchanges show a client gets what the contract promises.

Run every command from the repository root. Below, `call` is shorthand for
`python3 .claude/skills/verify-{{component}}/call.py`.

## Handling data

{{If the component is not sensitive, replace this section with: "This component is not
sensitive: exchanges record bodies in full." Delete this note either way.}}
This component is marked sensitive in `.slop-dr/config.json`. Responses may carry real records.

- `call` records each body as its shape only: key paths and JSON types, never values.
- Request files hold invented values only. Never copy a real record into one.
- Credentials come from environment variables, written `${NAME}` in a header value. Never put a
  token in a request file, a map, a commit, or your reply.
- When you run the server or its tests directly, keep their output in `.slop-dr/evidence/`, which
  git ignores. Read exit codes and counts. Name operations by method and path template only.

## How to launch

1. Start the server: `{{start command}}`. It is ready when `{{ready signal}}`. It serves
   `{{base url}}`, the `baseUrl` in `call.config.json`.
2. Check it: `python3 .slop-dr/bin/verify.py doctor --component {{component}}`. It must exit 0.
   It runs `{{doctor command}}`. If it fails, fix what it names before you call anything:
   evidence from a dead or stale server proves nothing.
3. Restart the server after every source change, unless it reloads on its own.

## Commands

| Command | What it does |
|---|---|
| `python3 .slop-dr/bin/verify.py ci --component {{component}}` | runs the tests (`commands.verify`) and the drift check (`commands.drift` or a snapshot of the contract) |
| `python3 .slop-dr/bin/verify.py doctor --component {{component}}` | checks the server is up and current |
| `call <request file> [--evidence <dir>]` | sends one request and writes `<dir>/{{component}}/exchanges/<id>.json` (`<id>-2.json` and so on when it exists, never overwriting); `<dir>` defaults to `.slop-dr/evidence` |

`call` exits 0 when the status is one the request file expects, 1 when it is not, and 2 when the
request file is wrong or no response came back. It never follows a redirect, so a 302 is
recorded as 302.

A request file is JSON. Only `method` and `path` are required:

```json
{"id": "pets-create-ok", "method": "POST", "path": "/pets/{id}", "params": {"id": 7},
 "query": {"limit": 2}, "headers": {"Authorization": "Bearer ${API_TOKEN}"},
 "body": {"name": "Rex"}, "expect": 201}
```

`path` is the contract's path template. `params` fills it. `expect` is a status or a list of
statuses. Request files live in `.claude/skills/verify-{{component}}/requests/`.

## Proof bar

A change counts as verified only when all of these hold:

- **`verify.py ci` passes.** The tests pass and the contract has not drifted from the code.
- **`doctor` passes first.** A request to a dead or stale server proves nothing.
- **Call the operation as a client does.** Go through the public route, with the same kind of
  credentials. Do not call handler functions directly.
- **Check the success and the error paths.** Send one valid request and at least one the
  contract says must fail: a missing required field, a bad id, no credentials.
- **Check the side effect.** After a write, read the result back with a second request.
- **Compare with the contract.** The status and the body's key paths must match what the
  contract declares for that operation.
- **Name every path you could not exercise, and why.** A path left out looks the same as one
  that passed.

## Reading a failure

- `fail {{component}} verify`: a test failed. Read the test output in your terminal.
- `fail {{component}} drift`, or `fail {{component}} snapshot:<name>`: the contract the code
  produces today differs from the committed one. If the change meant to alter the API, update the
  committed contract as a reviewed part of the change. If not, the code broke the contract.
- `call` exits 1: the status differs from `expect`. Read the exchange file before you change
  anything. Change `expect` only when the contract says the new status is right.

Never skip, sleep on, or retry a failing or flaky test to get a pass, and never loosen an
expected status or schema to match what the server did; find the cause, or delete the test and
record why in the pull request. When three fix rounds have not made it pass, stop and hand the
decision to the person, with what you tried in each round and what it showed.

## When the contract changes

The committed contract is reviewed like code. Regenerate it with `{{contract command}}`, read
the diff, and commit it with the change that caused it. Never regenerate it only to make a drift
check pass.
{{If the API has no committed contract (no OpenAPI, GraphQL or protobuf file the repo keeps), replace this
section's text with: "This API has no committed contract yet, so no check compares the code with one: the tests
and the exchanges `call` records are what show a change keeps its behaviour. Describe a changed request or response
in the pull request." Then make every other sentence about a contract true for an API without one:
- the description at the top: "Checks the {{component}} API by calling it the way a client does, recording each
  request and response as evidence." and the rest as it is;
- the introduction: delete "and compare the contract with the code", and end the last sentence "a client gets what
  the code says it should";
- the `verify.py ci` row: "runs the tests (`commands.verify`)";
- the request file: "`path` is the route's path template, as the router declares it";
- the proof bar: "The tests pass." for the first item, "at least one that must fail" in the error-path item, and the
  "Compare with the contract" item replaced by "**Compare with the code.** The status and the body's key paths
  must match what the operation's handler returns, read from its source.";
- "Reading a failure": delete the drift item, and end the `call` item "Change `expect` only when the person agrees
  the new status is right."
Delete this note either way.}}

## Operation map

The `references/` directory holds one map file per resource or operation group. Each lists the
operations, how a client reaches them, the request files that drive them, and what usually
misleads. Read the map for the area you changed before you call anything.

A map's frontmatter lists under `unreachable` the operations the standard setup cannot exercise,
each with its reason code. It is the only place that says so. When an operation turns out to be
unreachable and is not listed, add it to the list in the same change.

## Cleanup

Stop the server if you started it. Exchange files stay in `.slop-dr/evidence/`, which git ignores.
