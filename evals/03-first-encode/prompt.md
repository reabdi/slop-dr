---
max_turns: 60
timeout_seconds: 1500
allowed_tools: [Skill, Bash, Read, Glob, Grep, Write, Edit]
---
I keep telling the agent not to call `requests` directly: HTTP calls go through `app.http_client.get`. Make it a check with Slop Doctor.

I can't answer questions during this run, so decide for me: if the repo needs adopting first, accept the drafted config as it is, and go ahead with the rule, examples, and scope you propose.
