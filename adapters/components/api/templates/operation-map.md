---
paths:
  - "{{component root}}/{{path to the handlers, routes, or schemas for this resource}}/**"
# Operations the standard setup cannot exercise, as "  - <operation>: <reason code>" lines under "unreachable:"; [] for none.
unreachable: []
---
# {{Resource or operation group name}}

## Operations
- {{operation}}: {{what the operation does, in one sentence: method, path template, and the success and error statuses the contract gives}}

## How to call it
{{Who calls this operation and from where: the client, page, job, or other service. What must be
true first: the login or token, the records that must exist, the feature flag. Name the
environment variables that hold credentials; never write a credential here.}}

## Driving it
{{One request file per path to check, in `.claude/skills/verify-{{component}}/requests/`, with
invented values only. Then, from the repository root:}}

```bash
python3 .claude/skills/verify-{{component}}/call.py .claude/skills/verify-{{component}}/requests/{{operation}}-ok.json
python3 .claude/skills/verify-{{component}}/call.py .claude/skills/verify-{{component}}/requests/{{operation}}-invalid.json
```

{{What each exchange should show: the status, the response body's key paths, and the side effect
to check with a second request (a GET after a POST, a 404 after a DELETE).}}

## What usually misleads
{{What makes this operation look right when it is not: a 200 with an error in the body, a field
the contract marks required that the code omits on one path, a cached response, a redirect to a
login page, validation that only the client does.}}
