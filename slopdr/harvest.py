"""`slopdr harvest`: reverts and resolved review threads listed as candidate checks. It never writes a rule."""
import argparse
import json
import subprocess
import sys
from pathlib import Path

from slopdr import config, gitstats

WITHHELD = "(comment withheld: sensitive component)"
QUERY = """query($owner: String!, $name: String!, $prs: Int!) {
  repository(owner: $owner, name: $name) {
    pullRequests(states: MERGED, first: $prs, orderBy: {field: UPDATED_AT, direction: DESC}) {
      nodes { number reviewThreads(first: 100) { nodes { isResolved path comments(first: 1) { nodes { body } } } } }
    }
  }
}"""


class GhError(Exception):
    pass


def gh(repo: Path, args: list[str]) -> str:
    """stdout of `gh <args>` run in repo; tests replace this function."""
    try:
        proc = subprocess.run(["gh", *args], cwd=repo, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=120, check=False)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise GhError(f"gh: {e}") from None
    if proc.returncode != 0:
        lines = proc.stderr.strip().splitlines()
        raise GhError(lines[0] if lines else f"gh exited {proc.returncode}")
    return proc.stdout


def _dir(path: str) -> str:
    return path.rsplit("/", 1)[0] if "/" in path else "."


def _threads(repo: Path, prs: int, comps: list[dict]) -> list[dict]:
    owner, name = json.loads(gh(repo, ["repo", "view", "--json", "nameWithOwner"]))["nameWithOwner"].split("/", 1)
    data = json.loads(gh(repo, ["api", "graphql", "-f", f"query={QUERY}", "-F", f"owner={owner}",
                                "-F", f"name={name}", "-F", f"prs={prs}"]))
    threads = []
    for pr in data["data"]["repository"]["pullRequests"]["nodes"]:
        for t in pr["reviewThreads"]["nodes"]:
            if not t["isResolved"]:
                continue
            comp = config.component_for(t["path"], comps)
            first = t["comments"]["nodes"]
            open_owner = comp is not None and comp.get("sensitive") is False
            threads.append({"pr": pr["number"], "path": t["path"],
                            "comment": (first[0]["body"] if first else "") if open_owner else None})
    return sorted(threads, key=lambda t: (t["pr"], t["path"]))


def harvest(repo: Path, github: bool, prs: int) -> dict:
    try:
        cfg = config.load_config(repo)
    except config.ConfigError:
        cfg = {"components": [], "revert_window": config.TOP_DEFAULTS["revert_window"]}
    found = gitstats.reverts(repo, cfg["revert_window"])
    answered = gitstats.answered(found, gitstats.ledger_entries(repo))
    by_dir: dict[str, set[str]] = {}
    for r in found:
        for f in r["files"]:
            by_dir.setdefault(_dir(f), set()).add(r["reverts"])
    result = {
        "window": cfg["revert_window"],
        "reverts": [dict(r, answered=r["revert"] in answered) for r in found],
        "revert_areas": [{"dir": d, "commits": sorted(s)} for d, s in sorted(by_dir.items()) if len(s) > 1],
        "threads": None, "thread_areas": [], "threads_error": None,
    }
    if github:
        try:
            threads = _threads(repo, prs, cfg["components"])
        except GhError as e:
            result["threads_error"] = str(e)
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            result["threads_error"] = f"unexpected gh output: {type(e).__name__}"
        else:
            pr_dirs: dict[str, set[int]] = {}
            for t in threads:
                pr_dirs.setdefault(_dir(t["path"]), set()).add(t["pr"])
            result["threads"] = threads
            result["thread_areas"] = [{"dir": d, "pull_requests": sorted(s)}
                                      for d, s in sorted(pr_dirs.items()) if len(s) > 1]
    return result


def _text(result: dict, github: bool) -> str:
    out = [f"Reverts (last {result['window']} commits)", ""]
    out += [f"revert {r['revert'][:12]} reverts {r['reverts'][:12]}: {len(r['files'])} files, "
            f"answered: {'yes' if r['answered'] else 'no'}" for r in result["reverts"]] or ["no reverts"]
    out += [f"area {a['dir']}/: {len(a['commits'])} reverted commits ({', '.join(c[:12] for c in a['commits'])})"
            for a in result["revert_areas"]]
    if github:
        out += ["", "Review threads", ""]
        if result["threads_error"] is not None:
            out.append(f"review threads: not read ({result['threads_error']})")
        else:
            for t in result["threads"]:
                body = t["comment"] if t["comment"] is not None else WITHHELD
                out += [f"thread #{t['pr']} {t['path']}"] + [f"    {line}" for line in body.splitlines() or [""]]
            out += [f"area {a['dir']}/: threads from {len(a['pull_requests'])} pull requests "
                    f"({', '.join(f'#{n}' for n in a['pull_requests'])})" for a in result["thread_areas"]]
            if not result["threads"]:
                out.append("no resolved review threads")
    return "\n".join(out)


def cli(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="slopdr harvest", description="List reverts and resolved review threads "
                                     "as candidate checks.")
    parser.add_argument("--repo", default=".")
    parser.add_argument("--github", action="store_true", help="also read resolved review threads through gh")
    parser.add_argument("--prs", type=int, default=50, help="merged pull requests to read (default 50)")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if not 1 <= args.prs <= 100:
        parser.error("--prs must be 1 to 100")
    if problem := config.repo_problem(Path(args.repo)):  # the same refusal as every other command
        print(f"slopdr: {problem}", file=sys.stderr)
        return 2
    result = harvest(Path(args.repo), args.github, args.prs)
    print(json.dumps(result, sort_keys=True, indent=2) if args.json else _text(result, args.github))
    return 0
