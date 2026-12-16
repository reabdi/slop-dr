"""Revert rates from git history: how often recent commits were reverted, per component."""
import json
import re
import subprocess
from pathlib import Path

from slopdr.config import _wild, path_matches

REVERTS = re.compile(r"This reverts commit ([0-9a-f]{7,40})")
# (result, tree) of a `Slop-Dr-Verified: <result> tree=<hash>` line; `Slop-Dr-Verified: none` has no tree
STAMP = re.compile(r"^Slop-Dr-Verified:[ \t]*(\S+)(?:[ \t]+tree=([0-9a-f]+))?[ \t]*$", re.MULTILINE)


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-c", "core.quotePath=false", *args], cwd=repo, capture_output=True,
                          text=True, encoding="utf-8", errors="replace")


def _rate(hits: int, total: int) -> float | None:
    return round(hits / total, 4) if total else None


def _paths(repo: Path, sha: str) -> list[str] | None:
    proc = _git(repo, "diff-tree", "--root", "-r", "--name-only", "--no-commit-id", f"{sha}^{{commit}}")
    return proc.stdout.splitlines() if proc.returncode == 0 else None


def _reverted(repo: Path, sha: str, message: str) -> str | None:
    """The first `This reverts commit <sha>` target that is an ancestor of `sha`; a squash-merged PR naming a commit
    squashed away (missing, or on a side branch) reverts nothing on the main line."""
    return next((t for t in REVERTS.findall(message)
                 if _git(repo, "merge-base", "--is-ancestor", t, sha).returncode == 0), None)


def _matcher(components: list[dict]):
    """path -> the indices of the components it matches (path_matches on their paths), their literal `dir/**`
    globs looked up by folder (797 components times every touched path)."""
    every, folders, rest = set(), {}, []
    for i, c in enumerate(components):
        other = []
        for g in c["paths"]:
            if g == "**":
                every.add(i)
            elif g.endswith("/**") and not _wild(g[:-3]):
                folders.setdefault(g[:-3], set()).add(i)
            else:
                other.append(g)
        if other:
            rest.append((i, other))

    def match(p: str) -> set[int]:
        out = set(every)
        j = p.find("/")
        while j != -1:
            out |= folders.get(p[:j], set())
            j = p.find("/", j + 1)
        return out | {i for i, globs in rest if i not in out and path_matches(p, globs)}
    return match


def revert_stats(repo: Path, window: int, components: list[dict]) -> dict:
    names = [c["name"] for c in components]
    ref = "origin/HEAD" if _git(repo, "rev-parse", "--verify", "--quiet", "origin/HEAD^{commit}").returncode == 0 else "HEAD"
    log = _git(repo, "log", f"-n{window}", "--name-only", "--format=%x01%H%x02%B%x03", ref)
    commits = []  # (sha, subject + body, touched paths)
    if log.returncode == 0:
        for chunk in log.stdout.split("\x01")[1:]:
            sha, rest = chunk.split("\x02", 1)
            message, touched = rest.split("\x03", 1)
            commits.append((sha, message, [p for p in touched.splitlines() if p]))

    reverts = 0
    touching = dict.fromkeys(names, 0)
    reverted = dict.fromkeys(names, 0)
    match = _matcher(components)
    for sha, message, touched in commits:
        for i in set().union(*map(match, touched)):
            touching[components[i]["name"]] += 1
        target = _reverted(repo, sha, message)
        # A subject-only `Revert "..."` (no sha line) still counts, attributed to its own paths.
        if not (target or (message.startswith('Revert "') and not REVERTS.search(message))):
            continue
        reverts += 1
        attributed = _paths(repo, target) if target else None
        if attributed is None:
            attributed = touched
        for i in set().union(*map(match, attributed)):
            reverted[components[i]["name"]] += 1

    return {
        "window": len(commits),
        "repo_rate": _rate(reverts, len(commits)),
        "by_component": {n: _rate(reverted[n], touching[n]) for n in names},
    }


def stamp_stats(repo: Path, window: int) -> dict:
    """Over the last `window` commits on HEAD (merges skipped): how many carry a Slop-Dr-Verified trailer, how many
    of those name the commit's own tree, how many of those say `proven`, and how many say `none`. The last trailer
    line in a message counts."""
    log = _git(repo, "log", f"-n{window}", "--format=%x01%T%x02%P%x02%B", "HEAD")
    stats = {"commits": 0, "stamped": 0, "matching": 0, "proven": 0, "none": 0}
    if log.returncode != 0:
        return stats
    for chunk in log.stdout.split("\x01")[1:]:
        tree, parents, message = chunk.split("\x02", 2)
        if len(parents.split()) > 1:
            continue
        stats["commits"] += 1
        stamps = STAMP.findall(message)
        if stamps:
            result, stamped_tree = stamps[-1]
            stats["stamped"] += 1
            stats["matching"] += stamped_tree == tree
            stats["proven"] += stamped_tree == tree and result == "proven"
            stats["none"] += result == "none"
    return stats


HEX = re.compile(r"\b[0-9a-f]{7,40}\b")


def reverts(repo: Path, window: int) -> list[dict]:
    """The revert commits among the last `window` commits on origin/HEAD (else HEAD), newest first, with the reverted commit's files
    ([] when that commit is not in this repo)."""
    # The same branch revert_stats reads, so the two counts describe the same history.
    ref = "origin/HEAD" if _git(repo, "rev-parse", "--verify", "--quiet", "origin/HEAD^{commit}").returncode == 0 else "HEAD"
    log = _git(repo, "log", f"-n{window}", "--format=%x01%H%x02%B", ref)
    found = []
    for chunk in log.stdout.split("\x01")[1:] if log.returncode == 0 else []:
        sha, message = chunk.split("\x02", 1)
        target = _reverted(repo, sha, message)
        if target:
            show = _git(repo, "show", "--name-only", "--format=", f"{target}^{{commit}}")
            files = sorted(p for p in show.stdout.splitlines() if p) if show.returncode == 0 else []
            found.append({"revert": sha, "reverts": target, "files": files})
    return found


def answered(found: list[dict], ledger_entries: list) -> set[str]:
    """The revert shas some ledger entry answers: its `source_ref` holds a 7 to 40 hex token naming the revert or
    the reverted commit by prefix (the reverted commit may itself be written as a prefix)."""
    tokens = {t for e in ledger_entries if isinstance(e, dict) and isinstance(e.get("source_ref"), str)
              for t in HEX.findall(e["source_ref"].lower())}
    return {r["revert"] for r in found for t in tokens
            if r["revert"].startswith(t) or r["reverts"].startswith(t) or t.startswith(r["reverts"])}


def ledger_entries(repo: Path) -> list[dict]:
    """The readable `.slop-dr/ledger/*.json` entries, in file name order; unreadable ones are skipped."""
    entries = []
    for path in sorted((Path(repo) / ".slop-dr/ledger").glob("*.json")):
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            entries.append(data)
    return entries
