"""Normalize `pyright --outputjson` output. Standard library only: copied alone into repositories."""
import json


def normalize(stdout: str) -> list[dict]:
    return [
        {"rule": d.get("rule", "pyright"), "path": d["file"], "line": d["range"]["start"]["line"] + 1,
         "message": d["message"]}
        for d in json.loads(stdout).get("generalDiagnostics", [])
        if d.get("severity") == "error"
    ]
