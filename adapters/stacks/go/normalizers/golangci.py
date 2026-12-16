"""Normalize golangci-lint JSON output (v2 `run --output.json.path=stdout`, v1 `run --out-format=json`). Standard
library only: copied alone into repositories."""
import json


def normalize(stdout: str) -> list[dict]:
    # v2 prints a text summary line after the JSON document: read the first JSON value only
    data, _ = json.JSONDecoder().raw_decode(stdout.lstrip())
    return [{"rule": d["FromLinter"], "path": d["Pos"]["Filename"], "line": d["Pos"]["Line"], "message": d["Text"]}
            for d in data.get("Issues") or []]
