#!/usr/bin/env python3
"""PostToolUse hook: after an edit to a rules file, suggest encoding the rule as a check."""
import json
import os
import sys

# the instruction files garden counts, compared lowercased; REVIEW.md is left out because encode itself writes it
NAMES = {"claude.md", "claude.local.md", "agents.md", ".cursorrules", ".windsurfrules"}
DIRS = ("/.claude/rules/", "/.cursor/rules/")
FILES = ("/.github/copilot-instructions.md",)
MESSAGE = (
    "A rules file was just edited. Rules written as prose are easy to miss and cannot be enforced. "
    "If this change records a correction, consider /slop-dr:encode to turn it into a deterministic "
    "check and remove the prose."
)


def main():
    try:
        path = json.loads(sys.stdin.read())["tool_input"]["file_path"]
        if not isinstance(path, str):
            return
    except Exception:  # any bad input means no nudge; the hook must never break an edit
        return
    path = "/" + path.replace("\\", "/")  # a relative path matches as an absolute one would
    if os.path.basename(path).lower() in NAMES or any(d in path for d in DIRS) or path.endswith(FILES):
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": MESSAGE}}))


if __name__ == "__main__":
    main()
