"""List, and with --yes delete, what Slop Doctor added to a repository."""
import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path, PurePosixPath

from slopdr.check import _config_tool, list_files
from slopdr.config import CONFIG_PATH, repo_problem
from slopdr.vendor import (
    HEADING,
    PR_TEMPLATE,
    PR_TEMPLATES,
    SECTION,
    TIER_WORKFLOW,
    WORKFLOW,
    _exists_exactly,
)

SHOWN = 10  # files listed as lost before the rest are counted
# the audit's ignored outputs, which any later audit writes again: nothing is lost with them
REMADE = {".slop-dr/audit.json", ".slop-dr/audit.md", ".slop-dr/audit.prev.json"}


def _skill_dirs(repo: Path) -> list[str]:
    # A broken config still leaves .slop-dr/ and the workflows to remove, so it is read leniently.
    try:
        components = json.loads((repo / CONFIG_PATH).read_text()).get("components", [])
    except (OSError, ValueError, AttributeError):
        return []
    names = [c.get("name") for c in components if isinstance(c, dict)]
    # a name holding a path separator could point outside .claude/skills/
    return [f".claude/skills/verify-{n}/" for n in names
            if isinstance(n, str) and n and "/" not in n and "\\" not in n]


def added(repo: Path) -> list[str]:
    """What Slop Doctor added and remove deletes; folders end with a slash."""
    found = [".slop-dr/", WORKFLOW, TIER_WORKFLOW, *_skill_dirs(repo)]
    return [rel for rel in found if (repo / rel.rstrip("/")).exists() or (repo / rel.rstrip("/")).is_symlink()]


def not_in_git(repo: Path, paths: list[str]) -> list[str]:
    """`<file> (<why>)` for each file under paths whose content git cannot give back: untracked, ignored, or with
    uncommitted changes."""
    if not paths:
        return []
    proc = subprocess.run(["git", "-C", str(repo), "status", "--porcelain=v1", "-z", "--untracked-files=all",
                           "--ignored=traditional", "--", *paths], capture_output=True, check=False)
    entries = proc.stdout.decode("utf-8", "surrogateescape").split("\0") if proc.returncode == 0 else []
    out, skip = [], False
    for e in entries:
        if skip or len(e) < 4:  # a rename's second field is its old name
            skip = False
            continue
        code, rel = e[:2], e[3:]
        skip = "R" in code or "C" in code
        why = {"??": "untracked", "!!": "ignored by git"}.get(code, "uncommitted changes")
        if code == "!!" and rel in REMADE:
            continue
        if (repo / rel).is_file():  # a deletion is not lost
            out.append(f"{rel} ({why})")
    return sorted(out)


def _templates(repo: Path) -> tuple[list[str], list[str], list[str]]:
    """Pull request templates: (written whole by vendor, with vendor's section appended as it wrote it, with an
    evidence section edited since)."""
    whole, appended, by_hand = [], [], []
    created, section = PR_TEMPLATE.read_text() + SECTION.read_text(), SECTION.read_text()
    for rel in PR_TEMPLATES:
        if not _exists_exactly(repo, rel):
            continue
        text = (repo / rel).read_text(errors="replace")
        if text == created:
            whole.append(rel)
        elif text.endswith("\n\n" + section) and text[:-len(section)].strip():
            appended.append(rel)
        elif any(line.startswith(HEADING) for line in text.splitlines()):
            by_hand.append(rel)
    return whole, appended, by_hand


def _checks(repo: Path) -> list[dict]:
    try:
        checks = json.loads((repo / CONFIG_PATH).read_text()).get("checks", [])
    except (OSError, ValueError, AttributeError):
        return []
    return [c for c in checks if isinstance(c, dict)] if isinstance(checks, list) else []


def _lives_in_slopdr(repo: Path, tool: str, rule: str, checks: list[dict]) -> bool:
    """Whether a rule is gone with .slop-dr/: an ast-grep rule under .slop-dr/rules/, or a checker script under
    .slop-dr/ that is the rule itself (a wrapper such as the clippy one only runs a rule your config holds)."""
    entries = [c for c in checks if c.get("tool") == tool]
    if any(c.get("format") == "ast_grep" for c in entries):
        ids = re.compile(rf"^\s*id:\s*['\"]?{re.escape(rule)}['\"]?\s*$", re.MULTILINE)
        return any(ids.search(f.read_text(errors="replace")) for f in (repo / ".slop-dr" / "rules").glob("*")
                   if f.is_file())
    return bool(entries) and all(".slop-dr/" in str(c.get("command")) and _config_tool(c) is None
                                 for c in entries)


SKIP_WORDS = re.compile(r"ignore|disable|allow|skip|exclude|-A\b")


def _skipped_in(repo: Path, rule: str) -> str | None:
    """`<workflow>:<line>` of the first step of the repo's own CI that names the rule to skip it."""
    word = re.compile(rf"(?<![\w-]){re.escape(rule)}(?![\w-])")
    for wf in sorted((repo / ".github" / "workflows").glob("*.y*ml")):
        rel = wf.relative_to(repo).as_posix()
        if rel in (WORKFLOW, TIER_WORKFLOW):
            continue
        for n, line in enumerate(wf.read_text(errors="replace").splitlines(), 1):
            if word.search(line) and SKIP_WORDS.search(line):
                return f"{rel}:{n}"
    return None


def encode_left(repo: Path, yes: bool = False) -> list[str]:
    """What encode changed, from the ledger: prose it deleted, and where each rule it added lives once .slop-dr/
    is gone."""
    out, checks = [], _checks(repo)
    for f in sorted((repo / ".slop-dr" / "ledger").glob("*.json")):
        try:
            e = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(e, dict):
            continue
        said = f" ({json.dumps(e['correction'])})" if isinstance(e.get("correction"), str) else ""
        if isinstance(e.get("prose_removed"), str) and e["prose_removed"]:
            out.append(f"left in place: {e['prose_removed']}: encode deleted a prose rule from it{said}; "
                       "restore it by hand if you want it back")
        if not (isinstance(e.get("tool"), str) and e["tool"] != "suppressions" and isinstance(e.get("rule"), str)):
            continue
        tool, rule = e["tool"], e["rule"]
        if _lives_in_slopdr(repo, tool, rule, checks):
            out.append(f"{'deleted' if yes else 'would delete'} with .slop-dr/: {tool} rule {rule}{said}; it lives "
                       "there, so nothing enforces it afterwards")
        elif skip := _skipped_in(repo, rule):
            out.append(f"left in place: {tool} rule {rule}{said}, in your own config, but {skip} skips it, since "
                       "the ratchet enforced it; with the ratchet gone nothing does: remove the skip, or the rule")
        else:
            out.append(f"left in place: {tool} rule {rule}{said}, in your own config: it keeps working wherever "
                       f"your own checks run {tool}; delete it by hand if you no longer want it")
    return out


def names_slopdr(repo: Path, gone: list[str]) -> list[str]:
    """`<file>:<line>` for each line of a tracked file that still names .slop-dr/ once the gone paths are deleted:
    an sgconfig.yml ruleDirs entry, a linter's exclude, a Makefile target."""
    out = []
    for rel in list_files(repo):
        if any(rel == g.rstrip("/") or rel.startswith(g) for g in gone) or rel in PR_TEMPLATES:
            continue
        path = repo / rel
        try:
            if path.stat().st_size > 1_000_000 or b".slop-dr" not in (data := path.read_bytes()):
                continue
            text = data.decode("utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        out += [f"{rel}:{n}" for n, line in enumerate(text.splitlines(), 1) if ".slop-dr" in line]
    return out


def cli(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="slopdr remove", description="remove what Slop Doctor added")
    parser.add_argument("--repo", type=Path, default=Path("."))
    parser.add_argument("--yes", action="store_true", help="delete; without it, only list")
    args = parser.parse_args(argv)
    repo = args.repo
    if problem := repo_problem(repo):
        print(f"slopdr: {problem}", file=sys.stderr)
        return 2
    paths = added(repo)
    whole, appended, by_hand = _templates(repo)
    lost = not_in_git(repo, [p.rstrip("/") for p in paths + whole])
    left = encode_left(repo, args.yes)  # read before .slop-dr/ goes
    naming = names_slopdr(repo, paths)
    verb = "removed" if args.yes else "would remove"
    for rel in lost[:SHOWN]:
        print(f"{'deleted' if args.yes else 'would delete'}, not recoverable from git: {rel}")
    if len(lost) > SHOWN:
        print(f"{'deleted' if args.yes else 'would delete'}, not recoverable from git: {len(lost) - SHOWN} more files")
    for rel in paths:
        path = repo / rel.rstrip("/")
        if args.yes:
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink()
        print(f"{verb}: {rel}")
    for rel in whole:
        if args.yes:
            (repo / rel).unlink()
        print(f"{verb}: {rel} (slopdr vendor --pr-template wrote it whole)")
    for rel in appended:
        if args.yes:
            text = (repo / rel).read_text()
            (repo / rel).write_text(text[:-len(SECTION.read_text()) - 2] + "\n")  # vendor joined them with one blank line
        print(f"{verb}: {rel}: its {HEADING} section")
    for rel in by_hand:
        print(f"edit by hand: {rel}: delete its {HEADING} section")
    if args.yes:
        for rel in (".claude/skills", ".claude"):  # left empty once the verify skills are gone
            try:
                (repo / rel).rmdir()
            except OSError:
                pass
    for line in left:
        print(line)
    for where in naming[:SHOWN]:
        print(f"left in place: {where} names .slop-dr/; edit it by hand (an sgconfig.yml ruleDirs entry left "
              "pointing at nothing stops ast-grep)" if PurePosixPath(where.rsplit(":", 1)[0]).name.startswith("sgconfig.")
              else f"left in place: {where} names .slop-dr/; edit it by hand if it should not")
    if len(naming) > SHOWN:
        print(f"left in place: {len(naming) - SHOWN} more lines name .slop-dr/")
    if not paths and not whole and not appended and not by_hand:
        print("nothing to remove")
    return 0
