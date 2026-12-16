"""Normalize `eslint --format json` output. Standard library only: copied alone into repositories."""
import json


def normalize(stdout: str) -> list[dict]:
    return [
        {"rule": m["ruleId"] or "eslint-fatal", "path": f["filePath"], "line": m.get("line") or 0, "message": m["message"]}
        for f in json.loads(stdout)
        for m in f["messages"]
    ]
