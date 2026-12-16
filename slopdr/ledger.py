"""Record a human correction that was turned into an enforced check."""
import json
import re
from pathlib import Path

from slopdr.config import CONFIG_PATH, load_config

SOURCES = ("typed", "pr-comment", "revert", "prose")


def add_entry(repo: Path, *, correction: str, source: str, rung: int, tool: str | None, rule: str | None,
              baseline_count: int, fixtures: dict | None, prose_removed: str | None, date: str,
              component: str | list[str] | None = None, subject: str | None = None, source_ref: str | None = None,
              trigger: dict | None = None, question: str | None = None) -> Path:
    if source not in SOURCES:
        raise ValueError(f"source must be one of {', '.join(SOURCES)}, not {source!r}")
    if not isinstance(rung, int) or isinstance(rung, bool) or not 1 <= rung <= 5:
        raise ValueError(f"rung must be 1 to 5, not {rung!r}")
    if (trigger is None) != (question is None):
        raise ValueError("a trigger and a question must be given together")
    if trigger is not None:
        _check_trigger(trigger, question, rung)
    if not correction.strip():
        # check.py prints it under each violation of the rule, as the instruction to follow
        raise ValueError("correction must not be empty")
    for key, rel in (fixtures or {}).items():
        if not (Path(repo) / rel).is_file():
            raise ValueError(f"--{key} {rel}: no such file in the repository")
    if isinstance(component, list):
        # one component is stored as a string, as before; several as a sorted list without duplicates
        names = sorted(set(component))
        component = names[0] if len(names) == 1 else names or None
    if component is not None and (Path(repo) / CONFIG_PATH).exists():
        # the audit credits a component by its ledger entries, so a misspelled name must not be recorded
        known = {c["name"] for c in load_config(repo)["components"]}
        unknown = [n for n in ([component] if isinstance(component, str) else component) if n not in known]
        if unknown:
            raise ValueError(f"component {unknown[0]!r} is not in {CONFIG_PATH}; "
                             f"its components are: {', '.join(sorted(known)) or 'none'}")
    slug = re.sub(r"[^a-z0-9]+", "-", " ".join(correction.split()[:6]).lower()).strip("-") or "correction"
    folder = Path(repo) / ".slop-dr" / "ledger"
    folder.mkdir(parents=True, exist_ok=True)
    stem, n = f"{date}-{slug}", 1
    while (folder / f"{stem}.json").exists():
        n += 1
        stem = f"{date}-{slug}-{n}"
    entry = {"id": stem, "correction": correction, "source": source, "rung": rung, "tool": tool, "rule": rule,
             "baseline_count": baseline_count, "fixtures": fixtures, "prose_removed": prose_removed, "date": date,
             "component": component, "subject": subject, "source_ref": source_ref,
             "trigger": trigger, "question": question}
    path = folder / f"{stem}.json"
    path.write_text(json.dumps(entry, sort_keys=True, indent=2) + "\n")
    return path


def _check_trigger(trigger, question, rung) -> None:
    if rung != 5:
        raise ValueError(f"a trigger and a question need rung 5, not {rung!r}")
    paths = trigger.get("paths") if isinstance(trigger, dict) else None
    if not isinstance(paths, list) or not paths or not all(isinstance(g, str) and g for g in paths):
        raise ValueError("trigger paths must be a non-empty list of non-empty globs")
    added = trigger.get("added")
    if added is not None:
        if not isinstance(added, str):
            raise ValueError("trigger added must be a regular expression")
        try:
            re.compile(added)
        except re.error as e:
            raise ValueError(f"trigger added is not a valid regular expression: {e}") from None
    if not isinstance(question, str) or not question.strip():
        raise ValueError("question must not be empty")
