"""Semgrep rule files CI runs, and the gitignore-style path patterns Semgrep's rule `paths` and ty's `src.exclude`
use. Shared by the stack adapters."""
import fnmatch
import posixpath
import re
import shlex
from pathlib import Path

from slopdr.adapters import AST_GREP_LANGUAGES

ANY_LANGUAGE = {"generic", "regex", "none"}
CONFIG_FLAGS = ("--config", "-c", "-f")
LAUNCHERS = {"sudo", "env", "exec", "uvx", "pipx", "uv", "run", "tool", "python", "python3", "-m"}  # before `semgrep`
DEFAULTS = (".semgrep.yml", ".semgrep.yaml", ".semgrep")  # read when a semgrep command names no --config


def glob_hit(pattern: str, path: str) -> bool:
    """A gitignore-style pattern matches the path or a directory above it: a leading `/` or a `/` inside anchors it
    to the root, else it matches at any depth. ponytail: fnmatch's `*` also crosses `/`, so a pattern can match a
    little more than gitignore would; a real gitignore matcher if that ever matters."""
    p = pattern.strip()
    if p.startswith("**/"):
        p, anchored = p[3:], False
    else:
        anchored = p.startswith("/") or "/" in p.strip("/")
    p = p.strip("/")
    parts = path.split("/")
    return bool(p) and any(fnmatch.fnmatchcase(prefix, p) or (not anchored and fnmatch.fnmatchcase(prefix, "*/" + p))
                           for prefix in ("/".join(parts[:k]) for k in range(1, len(parts) + 1)))


def _words(segment: str) -> list[str]:
    try:
        return shlex.split(segment)
    except ValueError:
        return segment.split()


def _configs(cmd: str) -> list[str] | None:
    """The --config values of a semgrep command (DEFAULTS when it names none), or None when it runs no semgrep."""
    words = _words(cmd)
    at = next((i for i, w in enumerate(words) if posixpath.basename(w) == "semgrep"), None)
    if at is None or not all(w in LAUNCHERS or re.fullmatch(r"\w+=\S*", w) for w in words[:at]):
        return None
    out, args = [], words[at + 1:]
    for i, word in enumerate(args):
        flag, eq, value = word.partition("=")
        if flag in CONFIG_FLAGS:
            out.append(value if eq else (args[i + 1] if i + 1 < len(args) else ""))
    return out or list(DEFAULTS)


def _flow_or_block(lines: list[str], key: str) -> list[str]:
    """The items of `key:` in a rule's lines: a flow list `[a, b]`, a scalar, or the `- item` lines below it."""
    for i, line in enumerate(lines):
        m = re.match(rf"(\s*)(?:-\s+)?{key}:\s*(.*?)\s*(#.*)?$", line)
        if not m:
            continue
        value, col = m[2], len(m[1])
        if value.startswith("["):
            return [v.strip().strip("'\"") for v in value.strip("[]").split(",") if v.strip()]
        if value:
            return [value.strip("'\"")]
        out = []
        for nxt in lines[i + 1:]:
            if nxt.strip() and len(nxt) - len(nxt.lstrip()) <= col and not nxt.lstrip().startswith("-"):
                break
            if item := re.match(r"\s*-\s+(.+?)\s*(#.*)?$", nxt):
                out.append(item[1].strip("'\""))
            elif nxt.strip():
                break
        return out
    return []


def _rules(text: str) -> list[list[str]]:
    """Each rule of a Semgrep config as its lines (an item of the top-level `rules:` list starting `- id:`)."""
    rules, current, col = [], None, None
    for line in text.splitlines():
        m = re.match(r"(\s*)-\s+id:", line)
        if m and (col is None or len(m[1]) == col):
            col, current = len(m[1]), [line]
            rules.append(current)
        elif current is not None and line.strip() and len(line) - len(line.lstrip()) <= (col or 0) \
                and not line.lstrip().startswith("#"):
            current = None
        elif current is not None:
            current.append(line)
    return rules


def _reaches(rule: list[str], owned: list[str]) -> bool:
    """A rule's languages and `paths` include/exclude let it scan some owned file."""
    langs = [lang.lower() for lang in _flow_or_block(rule, "languages")]
    anything = bool(ANY_LANGUAGE & set(langs))
    exts = tuple(e for lang in langs for e in AST_GREP_LANGUAGES.get(lang, ()))
    include, exclude = _flow_or_block(rule, "include"), _flow_or_block(rule, "exclude")
    return any((anything or f.endswith(exts)) and (not include or any(glob_hit(p, f) for p in include))
               and not any(glob_hit(p, f) for p in exclude) for f in owned if exts or anything)


def semgrep_rules(repo: Path, files: list[str], runs: list[tuple[str, str, str | None]], owned: list[str]) -> list[str]:
    """The repo's Semgrep config files a CI command runs (named by --config, a file or a directory of .yml/.yaml,
    relative to the step's working directory, then the repo root) with a rule that can scan an owned file."""
    named = set()
    for _, cmd, cwd in runs:
        for value in _configs(cmd) or []:
            for base in (cwd or ".", "."):
                p = posixpath.normpath(posixpath.join(base, value))
                named.update(f for f in files if f == p or (f.startswith(p + "/") and f.endswith((".yml", ".yaml"))))
    out = []
    for f in sorted(named):
        try:
            text = (Path(repo) / f).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if any(_reaches(rule, owned) for rule in _rules(text)):
            out.append(f)
    return out
