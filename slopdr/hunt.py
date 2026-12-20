"""The gap hunt. The agent running the audit skill reads the repository for gates that do not bite and records
each in `.slop-dr/hunt.json`; the audit validates every entry's evidence the way it re-checks declarations (the file
is listed, the line exists, each backquoted snippet is within DECLARED_WINDOW lines of it), ranks the valid ones with
the computed findings (findings.rank) and records the rest with why. The audit can check that the evidence exists,
not that the claim is right: the hunt is the agent's reading.

The file is a JSON list of entries, each an object with exactly these keys:
  class       "a" .. "j" (the skill's checklist)
  component   a component name from the config, or null for the whole repository
  claim       what does not bite, in one sentence, its count first where countable
  evidence    a list of `<path>:<line> \\`snippet\\`` strings (hops joined by ` → ` as in a declaration)
  count       an integer, or null when nothing is countable
  remedy      the one change that makes it bite
  effort      "S" (under 30 minutes), "M" (half a day) or "L" (more)
  confidence  "certain" or "likely"

The lead: the same agent then names what the report leads with, in `.slop-dr/lead.json`: a JSON list of at
most three objects with exactly the keys `item` (the first words of a `## Findings` line as the report prints it, or
`<component> <check id>` for a Top gap) and `why` (one sentence). The audit shows the picks it can match to a line as
the headline, in the file's order, and falls back to its own order (findings.rank) for the rest. A fixed order by
count or code size failed to carry over to unseen repositories twice; the agent has read this one.

Prose rules set aside: the audit cannot tell an instruction about code from one about how an agent behaves
at run time, or see the test that already enforces a rule; the agent can. `.slop-dr/aside.json` is a JSON list of
objects with exactly the keys `line` (the `<path>:<line>` a prose-rule line of the report ends with) and `why` (one
sentence). Only prose-rule lines can be set aside; the report lists each with its reason.
"""
import json
import re
from pathlib import Path

from slopdr import bite_rank, config, findings

HUNT_FILE = ".slop-dr/hunt.json"
KEYS = ("class", "claim", "component", "confidence", "count", "effort", "evidence", "remedy")
# the report's group per class (findings.GROUPS): a-d gates that never run or cannot fail, e reach holes, f-h
# runner-level advice, i-j last
GROUP = {"a": 1, "b": 1, "c": 1, "d": 1, "e": 2, "f": 4, "g": 4, "h": 4, "i": 5, "j": 5}
EFFORT = {"S": "under 30 minutes", "M": "half a day", "L": "more than half a day"}
LARGE = 10  # ponytail: a certain f-h entry about this many files or more ranks with the reach holes (group 2)
MAX = 10
NOT_DONE = ("The gap hunt has not been done: a dry run writes nothing, so it holds no hunt entries. After adopting, "
            "the audit skill's hunt step reads the repository for gates that do not bite (checks that run only after "
            "the merge, tests no CI command selects, steps that cannot fail) and records them in .slop-dr/hunt.json.")


def _invalid(e, comps: set[str]) -> str | None:
    """Why an entry is malformed, or None."""
    if not isinstance(e, dict) or sorted(e) != sorted(KEYS):
        extra = sorted(set(e) ^ set(KEYS)) if isinstance(e, dict) else []
        return f"an entry must be an object with exactly the keys {', '.join(KEYS)}" + (
            f" (not {json.dumps(extra[0])})" if extra else "")
    if e["class"] not in GROUP:
        return f"class must be one of {', '.join(GROUP)}"
    if e["component"] is not None and e["component"] not in comps:
        return f"component {e['component']!r} is not in {config.CONFIG_PATH}"
    for key in ("claim", "remedy"):
        if not isinstance(e[key], str) or not e[key].strip():
            return f"{key} must be a sentence"
    if e["count"] is not None and (not isinstance(e["count"], int) or isinstance(e["count"], bool) or e["count"] < 0):
        return "count must be a whole number or null"
    if e["effort"] not in EFFORT:
        return "effort must be S, M or L"
    if e["confidence"] not in ("certain", "likely"):
        return "confidence must be certain or likely"
    ev = e["evidence"]
    if not isinstance(ev, list) or not ev or not all(isinstance(x, str) for x in ev):
        return "evidence must be a list of `<path>:<line> \\`snippet\\`` strings"
    for x in ev:
        if config.ESCAPED_TICK in x:
            return f"evidence {x!r}: {config.ESCAPED_WHY}"
        if not config.EVIDENCE.match(x) or not all(config.snippets(h) for h in config.hops(x)):
            return f"evidence {x!r} must start with <path>:<line> and quote what the line says in backquotes"
    return None


def _where(evidence: str) -> list[tuple[str, int | None]]:
    """(path, line) of each `<path>:<line>` an evidence text names; a bare path that looks like a file, line None."""
    out = [(m[1], int(m[2])) for m in re.finditer(r"([\w./-]+\.[\w-]+|[\w./-]+/[\w.-]+):(\d+)", evidence)]
    return out or [(p, None) for p in re.findall(r"(?<![\w/])([\w.-]+(?:/[\w.-]+)*\.[A-Za-z]\w*)\b", evidence)]


def _same(f: dict, hunted: dict) -> bool:
    """A computed finding about the same fact: the same group, and a cited line the hunt cites too (or the one beside
    it). Never on the file alone or on a line nearby: two rules a few lines apart in one instruction file, or two
    facts about one config file, are two lines (a console ban was once merged into the rule above it)."""
    if f["kind"] in ("hunt", "security_scans") or findings.group(f) != findings.group(hunted):
        return False
    mine = [(m[1], int(m[2])) for x in hunted["hunt"] for m in [config.EVIDENCE.match(h) for h in config.hops(x)]]
    return any(p == q and n is not None and abs(n - k) <= 1
               for p, n in _where(f.get("evidence") or "") for q, k in mine)


def _deliberate(repo: Path, e: dict) -> str | None:
    """Why a class a entry's condition is deliberate, read from the first workflow line it cites (bite_rank), or
    None."""
    for x in e["evidence"]:
        m = config.EVIDENCE.match(x)
        if m and m[1].startswith(".github/workflows/"):
            return bite_rank.deliberate(findings._read(repo, m[1]), int(m[2]))
    return None


def _finding(e: dict) -> dict:
    name = e["component"]
    head = f"{name}: {e['claim']}" if name else e["claim"]
    big = e["count"] is not None and e["count"] >= LARGE and e["confidence"] == "certain"
    group = 2 if GROUP[e["class"]] == 4 and big else GROUP[e["class"]]
    group = bite_rank.regroup({"headline": head}) or group  # an auxiliary tool group 4, an example suite 5
    return {"kind": "hunt", "class": e["class"], "component": name, "components": [name] if name else [],
            "headline": f"{head} (from the hunt)",
            "text": f"{head.rstrip('.')}: {e['remedy']} (from the hunt: {e['confidence']}, effort {e['effort']})",
            "evidence": ", ".join(config.EVIDENCE.match(x)[0].strip() for x in e["evidence"]),
            "hunt": e["evidence"], "count": e["count"], "effort": e["effort"], "group": group,
            # i-j (prose rules, an end-to-end test) come last and never lead
            **({"informational": True} if group == 5 else {})}


def apply(repo: Path, listed: set[str], result: dict) -> tuple[list[dict], list[dict]]:
    """(the findings with the valid hunt entries ranked in, one record per entry: "shown", "merged", "stale",
    "invalid" or "dropped", with why). No hunt file: the findings unchanged and no records."""
    path = Path(repo) / HUNT_FILE
    found = result.get("findings", [])
    if not path.is_file():
        return found, []
    try:
        entries = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except ValueError as err:
        return found, [{"status": "invalid", "why": f"{HUNT_FILE} is not JSON ({err})"}]
    if not isinstance(entries, list):
        return found, [{"status": "invalid", "why": f"{HUNT_FILE} must hold a list of entries"}]
    from slopdr.audit import _stale  # audit imports this module
    comps = {c["name"] for c in result["components"]}
    records, new = [], []
    for i, e in enumerate(entries):
        why = _invalid(e, comps)
        claim = e.get("claim") if isinstance(e, dict) else None
        if why:
            records.append({"entry": i + 1, "claim": claim, "status": "invalid", "why": why})
            continue
        if stale := next(filter(None, (_stale(repo, listed, x, "hunt") for x in e["evidence"])), None):
            records.append({"entry": i + 1, "claim": claim, "status": "stale", "why": stale})
            continue
        if e["class"] == "a" and (why := _deliberate(repo, e)):  # the audit's own reader
            records.append({"entry": i + 1, "claim": claim, "status": "deliberate", "why": why})
            continue
        if len(new) == MAX:
            records.append({"entry": i + 1, "claim": claim, "status": "dropped", "why": f"more than {MAX} entries"})
            continue
        f = _finding(e)
        if twin := next((g for g in found if _same(g, f)), None):  # one line for one fact
            twin["text"] = f"{twin['text']}; also from the hunt: {e['claim']}"
            twin["hunt"] = twin.get("hunt", []) + e["evidence"]
            records.append({"entry": i + 1, "claim": claim, "status": "merged", "why": twin["headline"]})
            continue
        if moved := _changed_since(repo, [m[1] for x in e["evidence"] for h in config.hops(x)
                                          if (m := config.EVIDENCE.match(h))]):
            # its snippets still exist, but the change may have fixed it: shown with a warning, never leading
            what = ", ".join(dict.fromkeys(moved))
            f["text"] += f"; {what} changed after the hunt recorded this: re-check it, then update {HUNT_FILE}"
            f["headline"] = f["headline"].replace("(from the hunt)", "(from the hunt; re-check)")
            f["informational"] = True
        new.append(f)
        records.append({"entry": i + 1, "claim": claim, "status": "shown"})
    if not new:
        return found, records
    tail = [f for f in found if f["kind"] == "security_scans"]  # named last, as findings.collect leaves it
    code = {c["name"]: c.get("code_files", 0) for c in result["components"]}
    return findings.rank([f for f in found if f["kind"] != "security_scans"] + new, code) + tail, records


def _changed_since(repo: Path, cited: list[str]) -> list[str]:
    """The cited files changed after the hunt file was last committed: committed later, or edited and not yet
    committed. None while the hunt file itself is uncommitted (that hunt is the fresh one) or outside git."""
    from slopdr.gitstats import _git
    status = _git(repo, "status", "--porcelain", "--", HUNT_FILE, *cited)
    if status.returncode != 0:
        return []
    dirty = {line[3:].split(" -> ")[-1].strip('"') for line in status.stdout.splitlines()}
    if HUNT_FILE in dirty:
        return []

    def when(p: str) -> int:
        out = _git(repo, "log", "-1", "--format=%ct", "--", p).stdout.strip()
        return int(out) if out.isdigit() else 0
    hunted = when(HUNT_FILE)
    return [p for p in cited if hunted and (p in dirty or when(p) > hunted)]


LEAD_FILE = ".slop-dr/lead.json"
LEAD_MAX = 3
LEAD_MIN = 20  # ponytail: characters that name one line; shorter picks match by luck
GAP_PICK = re.compile(r"(.+?) (l\d\.[a-z_]+)\b")


def _norm(text: str) -> str:
    """A report line or a pick as compared: no list marker, bold or code marks, one space, lower case."""
    return re.sub(r"\s+", " ", re.sub(r"[*`]", "", re.sub(r"^\s*(?:[-*]|\d+\.)\s+", "", text))).strip().lower()


def read_lead(repo: Path) -> list[dict]:
    """One record per pick in the lead file: {"item", "why"}, with "invalid" (why it is) on a malformed one. No file:
    none."""
    path = Path(repo) / LEAD_FILE
    if not path.is_file():
        return []
    try:
        picks = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except ValueError as err:
        return [{"item": None, "invalid": f"{LEAD_FILE} is not JSON ({err})"}]
    if not isinstance(picks, list):
        return [{"item": None, "invalid": f"{LEAD_FILE} must hold a list of picks"}]
    out = []
    for i, p in enumerate(picks):
        if not isinstance(p, dict) or sorted(p) != ["item", "why"] or not all(
                isinstance(p[k], str) and p[k].strip() for k in p):
            out.append({"item": p.get("item") if isinstance(p, dict) and isinstance(p.get("item"), str) else None,
                        "invalid": "a pick must be an object with exactly the keys item and why, each a sentence"})
        elif i >= LEAD_MAX:
            out.append({"item": p["item"], "invalid": f"more than {LEAD_MAX} picks"})
        elif len(_norm(p["item"])) < LEAD_MIN and not GAP_PICK.fullmatch(_norm(p["item"])):
            out.append({"item": p["item"], "invalid": f"item must give {LEAD_MIN} characters or more of the line, or "
                                                      f"`<component> <check id>` for a Top gap"})
        else:
            out.append({"item": p["item"], "why": p["why"]})
    return out


def _names(want: str, kind: str, item: dict) -> bool:
    """Whether a normalised pick names this finding or gap."""
    if kind == "gap":
        m = GAP_PICK.match(want)
        return bool(m) and m[2] == item["id"] and m[1] in [
            n.lower() for n in item.get("components") or [item["component"]]] + [item["component"].lower()]
    head, text = _norm(item.get("headline") or ""), _norm(item.get("text") or "")
    bare = head.removesuffix(" (from the hunt)")
    return len(want) >= LEAD_MIN and (head.startswith(want) or text.startswith(want) or want.startswith(bare) and bool(bare))


def _matched(result: dict, items: list[tuple[str, dict]]) -> list[tuple[dict, tuple[str, dict] | None]]:
    """Each valid pick with the first item it names that no earlier pick took, or None."""
    out, taken = [], []
    for r in result.get("lead", []):
        if "invalid" in r:
            continue
        hit = next((it for it in items if not any(it[1] is t[1] for t in taken) and _names(_norm(r["item"]), *it)),
                   None)
        if hit:
            taken.append(hit)
        out.append((r, hit))
    return out


def lead_picks(result: dict, items: list[tuple[str, dict]]) -> list[tuple[str, dict]]:
    """The (kind, item) pairs of the report's ranked list the agent picked to lead, in its order; formatting hooks
    never lead (findings.cosmetic)."""
    return [hit for _, hit in _matched(result, items) if hit and not findings.cosmetic(hit[1])
            and not (hit[1].get("kind") == "hunt" and hit[1].get("informational"))]


def lead_not_shown(result: dict, items: list[tuple[str, dict]]) -> list[str]:
    """The report's lines for picks the audit did not show: malformed, or naming no line of this report (the gap was
    closed, or its count changed)."""
    bad = [(r, r["invalid"]) for r in result.get("lead", []) if "invalid" in r] + [
        (r, "no line of this report starts with it (if the item was fixed, remove the pick)")
        for r, hit in _matched(result, items) if hit is None]
    if not bad:
        return []
    return ["", "## Lead picks not shown", ""] + [
        f"- {json.dumps(r['item']) if r['item'] else LEAD_FILE}: {why}" for r, why in bad] + [
        "", f"_Pick again from this report's lines in {LEAD_FILE}, or remove the pick; the rest of the headline "
            f"follows the audit's own order._"]


ASIDE_FILE = ".slop-dr/aside.json"


def set_aside(repo: Path, result: dict) -> tuple[list[dict], list[dict]]:
    """(the findings without the prose-rule lines the agent set aside, one record per entry: {"line", "why"} and
    the "text" of the line it removed, or "invalid" with why). No file: the findings unchanged and no records."""
    found = result.get("findings", [])
    path = Path(repo) / ASIDE_FILE
    if not path.is_file():
        return found, []
    try:
        entries = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except ValueError as err:
        return found, [{"line": None, "invalid": f"{ASIDE_FILE} is not JSON ({err})"}]
    if not isinstance(entries, list):
        return found, [{"line": None, "invalid": f"{ASIDE_FILE} must hold a list of entries"}]
    records = []
    for e in entries:
        if not isinstance(e, dict) or sorted(e) != ["line", "why"] or not all(
                isinstance(e[k], str) and e[k].strip() for k in e):
            records.append({"line": e.get("line") if isinstance(e, dict) and isinstance(e.get("line"), str) else None,
                            "invalid": "an entry must be an object with exactly the keys line and why"})
            continue
        # the cited place, whole: AGENTS.md:12 is not AGENTS.md:127, nor docs/AGENTS.md:12
        at = re.compile(r"(?<![\w./-])" + re.escape(e["line"].strip()) + r"(?!\d)")
        hit = next((f for f in found if f["kind"] == "prose_rule" and at.search(f.get("evidence") or "")), None)
        if hit is None:
            records.append({"line": e["line"], "invalid": "no prose-rule line of this report cites it"})
            continue
        found = [f for f in found if f is not hit]
        records.append({"line": e["line"], "why": e["why"], "text": hit["text"]})
    return found, records


def aside_lines(result: dict) -> list[str]:
    """The report's section for the prose rules the agent set aside, and for entries that matched nothing."""
    recs = result.get("aside", [])
    if not recs:
        return []
    done = [r for r in recs if "invalid" not in r]
    out = []
    if done:
        out += ["", "## Prose rules set aside", ""] + [f"- {r['line']}: {r['why']}" for r in done] + [
            "", f"_The agent that read this repository set these aside in {ASIDE_FILE}; remove an entry to see "
                f"the line again._"]
    if bad := [r for r in recs if "invalid" in r]:
        out += ["", "## Set-aside entries not applied", ""] + [
            f"- {json.dumps(r['line']) if r['line'] else ASIDE_FILE}: {r['invalid']}" for r in bad]
    return out


def not_shown(result: dict) -> list[str]:
    """The report's lines for hunt entries the audit did not show, so the agent fixes or removes them."""
    bad = [r for r in result.get("hunt", []) if r["status"] in ("invalid", "stale", "dropped")]
    if not bad:
        return []
    return ["", "## Hunt entries not shown", ""] + [
        f"- {'entry ' + str(r['entry']) if 'entry' in r else HUNT_FILE}"
        + (f" ({r['claim']})" if r.get("claim") else "") + f": {r['status']}, {r['why']}" for r in bad] + [
        "", (f"_A stale entry is never shown: its cited line or snippet is gone, which may mean the gap was fixed. "
             f"Remove the entry then, else fix its citation in {HUNT_FILE}. An invalid or dropped entry needs fixing "
             f"or removing._")]
