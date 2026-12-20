"""slopdr garden: what has decayed since the guardrails were set up. It reports and changes nothing.

Lines print ids, paths, counts, and fixed texts, never source lines or tool messages. The one
exception is an instruction-file rule candidate, which prints its line: instruction files are
prose the team wrote for agents, not source code, and the line is what the person must judge.
"""
import hashlib
import json
import re
import subprocess
from pathlib import Path

from slopdr import VERSION, audit, check, config, findings, gitstats, ledger, maps, vendor
from slopdr.adapters import load_adapters, load_component_adapters


def _git(repo: Path, *args: str) -> str | None:
    proc = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, errors="replace", check=False)
    return proc.stdout if proc.returncode == 0 else None


def _side(entry: dict | None, layer: str) -> dict | None:
    if not isinstance(entry, dict):
        return None
    try:
        return {"level": entry["levels"][layer], "progress": list(entry["progress"][layer])}
    except (KeyError, TypeError):
        return None


def levels(committed: dict | None, result: dict) -> dict:
    if committed is None:
        return {"committed": False, "changes": []}
    before = committed.get("components") if isinstance(committed.get("components"), dict) else {}
    after = {c["name"]: c for c in result["components"]}
    changes = []
    for name in sorted(set(before) | set(after)):
        for layer in ("1", "2", "3"):
            b, a = _side(before.get(name), layer), _side(after.get(name), layer)
            if a != b:
                # an honest kind's tests-only layer 3 reads as whether the tests run in CI, as in the audit report
                tests = audit._tests_only(after[name]) if layer == "3" and name in after else None
                changes.append({"component": name, "layer": int(layer), "before": b, "after": a,
                                **({"tests": tests} if tests else {})})
    return {"committed": True, "changes": changes}


def baselines(repo: Path) -> list[dict]:
    """The baselines, or [{"error": <message naming the file>}] when one cannot be read."""
    try:
        # the loader's message for a JSON syntax error does not name the file, so each file is parsed first
        for f in sorted(check.baseline_dir(repo).glob("*.json")):
            try:
                json.loads(f.read_text())
            except ValueError as e:
                return [{"error": f"baseline {f.name} is not valid JSON: {e}"}]
        found = check.load_baselines(repo)
    except (ValueError, OSError) as e:
        return [{"error": str(e)}]
    rows = [{"tool": tool, "rule": rule, "total": data["total"],
             "top": [{"path": p, "count": n} for p, n in sorted(data["paths"].items(), key=lambda x: (-x[1], x[0]))[:3]]}
            for (tool, rule), data in found.items()]
    return sorted(rows, key=lambda r: (-r["total"], r["tool"], r["rule"]))


def _commits_since(repo: Path, map_file: str, globs: list[str]) -> int:
    last = (_git(repo, "log", "-1", "--format=%H", "--", map_file) or "").strip()
    if not last:
        return 0  # never committed: nothing to drift from
    log = _git(repo, "log", "--format=%x00", "--name-only", f"{last}..HEAD") or ""
    # each commit's block starts with a NUL line, then the files it changed
    return sum(any(f and f != map_file and config.path_matches(f, globs) for f in block.splitlines())
               for block in log.split("\0")[1:])


def maps_section(repo: Path, files: list[str], cfg: dict) -> dict:
    comp_adapters = load_component_adapters()
    unmatched, drifted = [], []
    for comp in sorted(cfg["components"], key=lambda c: c["name"]):
        adapter = comp_adapters.get(comp["kind"])
        if adapter is None:
            continue
        for m in maps.load_maps(repo, files, comp, adapter.meta["map_headings"]):
            unmatched += [{"map": m.file, "glob": g} for g in m.paths if not any(config.path_matches(f, [g]) for f in files)]
            n = _commits_since(repo, m.file, list(m.paths)) if m.paths else 0
            if n:
                drifted.append({"map": m.file, "commits": n})
    return {"unmatched_globs": unmatched, "drifted": drifted}


def _rule_ids(repo: Path, files: list[str]) -> set[str]:
    ids = set()
    for f in files:
        if f.endswith((".yml", ".yaml")):
            text = (repo / f).read_text(encoding="utf-8", errors="replace")
            ids.update(m.group(1) for m in re.finditer(r"""^id:\s*['"]?([^'"\s#]+)""", text, re.MULTILINE))
    return ids


def ledger_section(repo: Path, files: list[str], cfg: dict) -> list[dict]:
    tools = {e.get("tool") for e in cfg["checks"] if isinstance(e, dict)} if isinstance(cfg["checks"], list) else set()
    rule_ids = None
    out, cache = [], {}
    for e in gitstats.ledger_entries(repo):
        eid, tool = str(e.get("id")), e.get("tool")
        ref = ledger.resolve_ref(repo, e, cache)
        if ref and ref["status"] in ("moved", "gone"):
            out.append({"entry": eid, "problem": f"source_{ref['status']}", "ref": e["source_ref"],
                        "path": ref["path"], "line": ref["line"]})
        if isinstance(tool, str) and tool != check.SUPPRESSIONS_TOOL and tool not in tools:
            out.append({"entry": eid, "problem": "no_check_entry", "tool": tool})
        # a rule the entry records, switched off since in the config of a component it names (ruff, ESLint,
        # a golangci-lint linter)
        names = e.get("component") if isinstance(e.get("component"), list) else [e.get("component")]
        named = [c for c in cfg["components"] if c["name"] in names]
        if tool in ("ruff", "eslint", "golangci-lint", "clippy") and isinstance(e.get("rule"), str) and named \
                and not any(findings.ledger_credits(repo, files, c, e, tools) for c in named):
            # a depguard rule still on whose `files` globs match nothing is not "switched off"
            nowhere = tool == "golangci-lint" and e["rule"].split(":")[0].strip().lower() == "depguard" and any(
                findings._golangci_on(repo, files, c, e["rule"], globs=False) for c in named)
            out.append({"entry": eid, "problem": "rule_nowhere" if nowhere else "rule_off", "tool": tool,
                        "rule": e["rule"]})
        if tool == "ast-grep" and isinstance(e.get("rule"), str):
            rule_ids = _rule_ids(repo, files) if rule_ids is None else rule_ids
            if e["rule"] not in rule_ids:
                out.append({"entry": eid, "problem": "rule_file_gone", "rule": e["rule"]})
        trigger = e.get("trigger")
        for g in trigger.get("paths", []) if isinstance(trigger, dict) else []:
            if isinstance(g, str) and not any(config.path_matches(f, [g]) for f in files):
                out.append({"entry": eid, "problem": "trigger_matches_nothing", "glob": g})
    return out


def instruction_files(repo: Path, files: list[str], cfg: dict) -> dict:
    garden = cfg.get("garden") if isinstance(cfg.get("garden"), dict) else {}
    budget = garden.get("instruction_line_budget", 200)
    # REVIEW.md bullets encode wrote from a ledger entry are already a check or a question, not a candidate
    encoded = {findings.norm(e.get(k)) for e in gitstats.ledger_entries(repo) for k in ("correction", "question")} - {""}
    chosen, total, candidates = findings.instruction_rules(repo, files, encoded)
    # a wrapped bullet is cited once, at its first line, with its text from there (not a continuation line cut
    # mid-sentence)
    items, texts = {}, {}
    for c in candidates:
        lines = texts.setdefault(c["file"], (repo / c["file"]).read_text(encoding="utf-8", errors="replace").splitlines())
        start = findings.item_start(lines, c["line"] - 1)
        if not findings.PROSE_MARKER.match(lines[start].strip()):  # a plain paragraph: each line as it is
            items.setdefault((c["file"], c["line"] - 1), c)
            continue
        items.setdefault((c["file"], start), {"file": c["file"], "line": start + 1, "text": findings.cut_line(
            lines[start].strip() + " " + " ".join(lines[j].strip() for j in range(start + 1, c["line"])))
            if start != c["line"] - 1 else c["text"]})
    # a line a ledger entry's source_ref cites is answered: encode turned it into that entry (found by its text when
    # the entry recorded it and the line moved)
    cache: dict = {}
    answered = {f"{r['path']}:{r['line']}" for e in gitstats.ledger_entries(repo)
                if (r := ledger.resolve_ref(repo, e, cache)) and r["status"] != "gone"}
    return {"files": len(chosen), "lines": total, "budget": budget,
            "candidates": [c for c in items.values() if f"{c['file']}:{c['line']}" not in answered]}


def vendored(repo: Path) -> dict:
    # the same digest vendor.vendor writes, so a script change without a version bump reads as stale too
    scripts = b"".join((vendor.PACKAGE / n).read_bytes() for n in ("check.py", "verify.py")) + vendor.TIER.read_bytes()
    expected = f"{VERSION}+{hashlib.sha256(scripts).hexdigest()[:8]}"
    path = repo / ".slop-dr/bin/VERSION"
    found = path.read_text(errors="replace").strip() if path.is_file() else None
    return {"found": found, "expected": expected, "stale": found is not None and found != expected}


def observed(repo: Path, files: list[str], cfg: dict, result: dict) -> list[dict]:
    rows = [{"component": None, "id": r["id"], "result": r["result"]} for r in result["review_process"]]
    rows += [{"component": c["name"], "id": k["id"], "result": k["result"]}
             for c in result["components"] for k in c["checks"] if k.get("observed")]
    adapters = load_adapters()
    stacks = sorted({c["stack"] for c in cfg["components"]} & set(adapters))
    every = [p for s in stacks for p in adapters[s].meta.get("suppressions", [])]
    enforced = config.ratcheted(every, cfg)  # an observed pattern enforce_patterns names fails the check: not observed
    patterns = sorted((p for p in every if p.get("observed") and p not in enforced), key=lambda p: p["name"])
    hits = check.scan_suppressions(repo, patterns, [f for f in files if not f.startswith(".slop-dr/")])
    rows += [{"pattern": p["name"], "found": sum(h["rule"] == p["name"] for h in hits)} for p in patterns]
    return rows


def run(repo: Path) -> dict:
    """Raises config.ConfigError for an unreadable config."""
    repo = Path(repo)
    cfg = config.load_config(repo)  # garden never drafts a config, unlike the audit
    shown = _git(repo, "show", "HEAD:.slop-dr/levels.json")  # before the audit rewrites the file
    try:
        committed = json.loads(shown) if shown is not None else None
    except ValueError:
        committed = None
    committed = committed if isinstance(committed, dict) else None
    base = baselines(repo)
    # the audit reads the baselines too and stops at an unreadable one, so levels and observed results wait
    result = None if base and "error" in base[0] else audit.run_audit(repo)
    files = [f for f in check.list_files(repo) if not config.path_matches(f, cfg["exclude"])]
    return {"levels": levels(committed, result) if result else {"committed": committed is not None, "changes": [],
                                                                 "not_read": True},
            "baselines": base, "maps": maps_section(repo, files, cfg), "ledger": ledger_section(repo, files, cfg),
            "instruction_files": instruction_files(repo, files, cfg), "vendored": vendored(repo),
            "observed": observed(repo, files, cfg, result) if result else None}


def _fmt_side(side: dict | None) -> str:
    if side is None:
        return "absent"
    level = "-" if side["level"] is None else side["level"]
    return f"level {level}, {side['progress'][0]} of {side['progress'][1]}"


LEDGER_TEXT = {"no_check_entry": "tool {tool} has no check entry in the config, so the ratchet never runs it; add "
                                 "one to `checks` in .slop-dr/config.json (a tool with no normalizer, such as "
                                 "import-linter, runs as a `generic` wrapper that reports the entry's rule)",
               "rule_file_gone": "ast-grep rule {rule} has no rule file",
               "trigger_matches_nothing": "trigger path {glob} matches no file",
               "source_moved": "source_ref {ref} moved to line {line}; set it to {path}:{line}",
               "source_gone": "source_ref {ref}: no line of {path} holds the text it cited, so the rule was "
                              "reworded or deleted; point source_ref at the reworded line and drop source_hash, or, "
                              "when the prose is gone, set prose_removed to {path}",
               "rule_off": "{tool} rule {rule} is no longer switched on in the config, so nothing enforces it",
               "rule_nowhere": "{tool} rule {rule}: its `files` globs match no file (depguard matches absolute paths; "
                               "start a glob with `**/`), so nothing enforces it"}


def render(report: dict) -> str:
    lv, mp, ins, vend = report["levels"], report["maps"], report["instruction_files"], report["vendored"]
    level_lines = [f"- {c['component']} layer {c['layer']}: {_fmt_side(c['before'])} -> "
                   + (audit.TESTS_CELL[c["tests"]] if "tests" in c else _fmt_side(c["after"])) for c in lv["changes"]]
    not_read = "- not read: the audit cannot run until the baseline is fixed"
    if not lv["committed"]:
        level_lines = ["- no committed levels.json at HEAD; commit the one the audit writes"]
    if lv.get("not_read"):
        level_lines = [not_read]
    base_lines = []
    for b in report["baselines"]:
        if "error" in b:
            base_lines.append(f"- baselines unreadable: {b['error']}")
            continue
        base_lines.append(f"- {b['tool']} {b['rule']}: {b['total']}")
        base_lines += [f"  - {t['path']}: {t['count']}" for t in b["top"]]
    map_lines = [f"- {u['map']}: {u['glob']} matches no file" for u in mp["unmatched_globs"]]
    map_lines += [f"- {d['map']}: {d['commits']} commit{'s' * (d['commits'] != 1)} to its files since the map changed"
                  for d in mp["drifted"]]
    ledger_lines = [f"- {e['entry']}: " + LEDGER_TEXT[e["problem"]].format(**e) for e in report["ledger"]]
    ins_lines = []
    if ins["files"]:
        over = ins["lines"] - ins["budget"]
        ins_lines.append(f"- {ins['lines']} line{'s' * (ins['lines'] != 1)} in {ins['files']} "
                         f"file{'s' * (ins['files'] != 1)}, budget {ins['budget']}"
                         + (f": over by {over}" if over > 0 else ""))
        ins_lines += [f"- {c['file']}:{c['line']}: {c['text']}" for c in ins["candidates"]]
    vend_lines = []
    if vend["found"] is None:
        vend_lines = [f"- not vendored (no .slop-dr/bin/VERSION); plugin {vend['expected']}"]
    elif vend["stale"]:
        vend_lines = [f"- {vend['found']}, plugin {vend['expected']}: stale: re-run slopdr vendor"]
    obs_lines = [not_read] if report["observed"] is None else []
    for o in report["observed"] or []:
        if "pattern" in o:
            obs_lines.append(f"- pattern {o['pattern']}: {o['found']} found")
        else:
            obs_lines.append(f"- {o['component'] + ' ' if o['component'] else ''}{o['id']}: {o['result']}")
    out = ["# Slop Doctor garden"]
    for heading, lines in (("Levels", level_lines), ("Baselines", base_lines), ("Maps", map_lines),
                           ("Ledger", ledger_lines), ("Instruction files", ins_lines),
                           ("Vendored scripts", vend_lines), ("Observed", obs_lines)):
        out += ["", f"## {heading}", "", *(lines or ["nothing to report"])]
    return "\n".join(out) + "\n"
