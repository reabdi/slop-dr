"""Map files: parse, validate, and measure how much of a component they cover."""
import re
from dataclasses import dataclass, field
from pathlib import Path

from slopdr.config import path_matches

NEVER_SOURCE = (".slop-dr/", ".claude/", ".github/")
REASONS = ("needs_backend", "needs_account", "needs_data", "needs_hardware", "driver_limit", "native_only",
           "out_of_scope", "other")


@dataclass(frozen=True)
class MapFile:
    file: str
    paths: tuple[str, ...]
    headings: tuple[str, ...]
    entries: tuple[str, ...]
    errors: tuple[str, ...]
    unreachable: dict[str, str] = field(default_factory=dict)  # entry name -> reason code


def skill_dir(component: dict) -> str:
    return f".claude/skills/verify-{component['name']}"


def _block(front: list[str], key: str) -> list[str] | None:
    """The items of a top-level block list `key:`, or None when the key is absent."""
    for i, line in enumerate(front):
        if line.rstrip() in (f"{key}:", f"{key}: []"):
            items = []
            for item in front[i + 1:]:
                if item.lstrip().startswith("#"):
                    continue
                m = re.fullmatch(r"\s+-\s+(.*?)\s*", item)
                if not m:
                    break
                items.append(_unquote(m.group(1)))
            return items
    return None


def _unquote(value: str) -> str:
    return value[1:-1] if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'" else value


def _parse_unreachable(front: list[str], entries: list[str], errors: list[str]) -> dict[str, str]:
    found = {}
    for item in _block(front, "unreachable") or []:
        name, sep, code = (part.strip() for part in item.partition(":"))
        name, code = _unquote(name), _unquote(code)
        if not sep or not name or not code:
            errors.append(f'The unreachable item "{item}" is not in the form "<entry name>: <reason code>".')
        elif name not in entries:
            errors.append(f'The unreachable item "{name}" is not an entry of this map.')
        elif code not in REASONS:
            errors.append(f'The unreachable item "{name}" has an unknown reason code "{code}"; '
                          f'use one of: {", ".join(REASONS)}.')
        else:
            found[name] = code
    return found


def _parse_paths(front: list[str], errors: list[str]) -> list[str]:
    paths = _block(front, "paths")
    if paths is None:
        errors.append("The frontmatter has no paths key; a block list is required.")
        return []
    if not paths:
        errors.append("The paths list is empty.")
    return paths


def parse_map(text: str, file: str, required_headings: list[str]) -> MapFile:
    lines = text.splitlines()
    errors: list[str] = []
    paths: list[str] = []
    front: list[str] = []
    body = lines
    if not lines or lines[0].rstrip() != "---":
        errors.append("The frontmatter is missing.")
    else:
        end = next((i for i in range(1, len(lines)) if lines[i].rstrip() == "---"), None)
        if end is None:
            errors.append("The frontmatter is unterminated.")
            body = lines[1:]
        else:
            front = lines[1:end]
            paths = _parse_paths(front, errors)
            body = lines[end + 1:]

    # Lines inside a fenced code block, fence lines included, are neither headings nor entries.
    fenced, inside = set(), False
    for i, line in enumerate(body):
        if line.startswith(("```", "~~~")):
            inside = not inside
            fenced.add(i)
        elif inside:
            fenced.add(i)

    h2 = [(i, line[3:].strip()) for i, line in enumerate(body) if line.startswith("## ") and i not in fenced]
    headings = tuple(t for _, t in h2)

    positions = []
    for req in required_headings:
        pos = next((k for k, (_, t) in enumerate(h2) if t.startswith(req)), None)
        if pos is None:
            errors.append(f'The required heading "{req}" is missing.')
        else:
            positions.append(pos)
    if positions != sorted(positions):
        errors.append("The required headings are out of order.")

    entries = []
    first = next((k for k, (_, t) in enumerate(h2) if required_headings and t.startswith(required_headings[0])), None)
    if first is not None:
        start = h2[first][0] + 1
        stop = h2[first + 1][0] if first + 1 < len(h2) else len(body)
        for i in range(start, stop):
            line = body[i]
            if line.startswith(("- ", "* ")) and i not in fenced:
                entries.append(line[2:].split(":", 1)[0].strip())
        if not entries:
            errors.append(f'There are no entries under "{required_headings[0]}".')

    unreachable = _parse_unreachable(front, entries, errors)
    return MapFile(file, tuple(paths), headings, tuple(entries), tuple(errors), unreachable)


def load_maps(repo: Path, files: list[str], component: dict, required_headings: list[str]) -> list[MapFile]:
    prefix = skill_dir(component) + "/references/"
    result = []
    for f in sorted(files):
        if not f.startswith(prefix) or not f.endswith(".md") or f.rsplit("/", 1)[-1] == "README.md":
            continue
        try:
            text = (Path(repo) / f).read_text(encoding="utf-8")
        except UnicodeDecodeError:
            result.append(MapFile(f, (), (), (), ("The map file is not valid UTF-8.",)))
            continue
        result.append(parse_map(text, f, required_headings))
    return result


def coverage(files: list[str], component: dict, source_globs: list[str], map_files: list[MapFile],
             exclude: list[str] | None = None) -> dict:
    good = [m for m in map_files if not m.errors]
    sources, uncovered = 0, []
    excluded = 0
    for f in files:
        if f.startswith(NEVER_SOURCE) or not path_matches(f, component["paths"]):
            continue
        if not path_matches(f.rsplit("/", 1)[-1], source_globs):
            continue
        if exclude and path_matches(f, exclude):
            excluded += 1
            continue
        sources += 1
        if not any(path_matches(f, list(m.paths)) for m in good):
            uncovered.append(f)
    return {"files": sources, "matched": sources - len(uncovered), "uncovered_files": sorted(uncovered),
            "excluded": excluded}


def maps_for(paths: list[str], map_files: list[MapFile]) -> dict:
    good = [m for m in map_files if not m.errors]
    matched: dict[str, list[str]] = {}
    unmapped = []
    for p in sorted(paths):
        hits = [m.file for m in good if path_matches(p, list(m.paths))]
        for file in hits:
            matched.setdefault(file, []).append(p)
        if not hits:
            unmapped.append(p)
    return {"matched": dict(sorted(matched.items())), "unmapped": unmapped}
