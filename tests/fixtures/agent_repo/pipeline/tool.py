"""Deterministic stand-in for a multi-agent inspection pipeline.

  python3 pipeline/tool.py index          print the case index (SLOP_DR_SET picks the set)
  python3 pipeline/tool.py run <case>     print the case's result
  python3 pipeline/tool.py replay <case>  print the case's result from "recorded" responses

Test switches, each set to a case id: TOOL_WRONG flips C1, TOOL_UNCITED empties the evidence,
TOOL_GHOST cites a field not in the input, TOOL_CRASH exits 3, TOOL_FLAKY flips C1 on every
second `run` (counter kept under TOOL_STATE), TOOL_WRONG_REPLAY flips C1 in `replay` only,
TOOL_EXTRA_KEY adds an outcome under a key that is not a pack criterion.
"""
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FLIP = {"met": "not_met", "not_met": "met"}


def load_cases(directory):
    if directory is None or not Path(directory).is_dir():
        return []
    return [json.loads(p.read_text()) for p in sorted(Path(directory).glob("*.json"))]


def all_cases():
    return load_cases(HERE / "cases") + load_cases(os.environ.get("TOOL_LOCAL_DIR"))


def index():
    case_set = os.environ.get("SLOP_DR_SET", "committed")
    if case_set == "committed":
        cases = load_cases(HERE / "cases")
    elif case_set == "local":
        cases = load_cases(os.environ.get("TOOL_LOCAL_DIR"))
    else:
        print(f"unknown SLOP_DR_SET {case_set!r}", file=sys.stderr)
        return 2
    entries = [{k: v for k, v in c.items() if k != "input"} for c in cases]
    data = {
        "version": 1,
        "pack": json.loads((HERE / "pack.json").read_text()),
        "settings": json.loads((HERE / "settings.json").read_text()),
        "cases": sorted(entries, key=lambda e: e["id"]),
    }
    print(json.dumps(data, indent=2, sort_keys=True))
    return 0


def flaky_flip(case_id):
    state = os.environ.get("TOOL_STATE")
    if not state:
        print("TOOL_FLAKY needs TOOL_STATE", file=sys.stderr)
        sys.exit(4)
    counter = Path(state) / f"flaky-{case_id}.count"
    n = int(counter.read_text()) if counter.exists() else 0
    counter.write_text(str(n + 1))
    return n % 2 == 1


def result(mode, case_id):
    case = next((c for c in all_cases() if c["id"] == case_id), None)
    if case is None:
        print(f"no case {case_id!r}", file=sys.stderr)
        return 2
    # Like a real pipeline's debug log: it echoes the record. verify.py must never show this.
    print(f"debug: inspecting {json.dumps(case['input'])}", file=sys.stderr)
    if os.environ.get("TOOL_CRASH") == case_id:
        print(f"crashed on {case['input']['unit']['serial']}")
        return 3
    pack = json.loads((HERE / "pack.json").read_text())
    outcomes = {}
    for c in case.get("criteria", pack["criteria"]):
        evidence = case.get("expected_evidence", {}).get(c) or case["fields"][:1]
        outcomes[c] = {"outcome": case["expected"].get(c, "met"), "evidence": list(evidence)}
    first = case.get("criteria", pack["criteria"])[0]
    if os.environ.get("TOOL_WRONG") == case_id:
        outcomes[first]["outcome"] = FLIP[outcomes[first]["outcome"]]
    if mode == "replay" and os.environ.get("TOOL_WRONG_REPLAY") == case_id:
        outcomes[first]["outcome"] = FLIP[outcomes[first]["outcome"]]
    if mode == "run" and os.environ.get("TOOL_FLAKY") == case_id and flaky_flip(case_id):
        outcomes[first]["outcome"] = FLIP[outcomes[first]["outcome"]]
    if os.environ.get("TOOL_UNCITED") == case_id:
        for o in outcomes.values():
            o["evidence"] = []
    if os.environ.get("TOOL_GHOST") == case_id:
        outcomes[first]["evidence"].append("unit.ghost_field")
    if os.environ.get("TOOL_EXTRA_KEY") == case_id:
        outcomes["ZZ-LEAKED-KEY-77"] = {"outcome": "met", "evidence": []}
    print(json.dumps({"case_id": case_id, "outcomes": outcomes, "contract_errors": []}, sort_keys=True))
    return 0


def main(argv):
    if argv == ["index"]:
        return index()
    if len(argv) == 2 and argv[0] in ("run", "replay"):
        return result(argv[0], argv[1])
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
