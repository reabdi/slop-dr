"""`slopdr scorecard`: audit results against hand-checked answer keys kept outside the repo."""
import argparse
import json
import sys
from pathlib import Path

from slopdr import audit, config

COUNTS = ("false_passes", "false_fails", "missing", "unkeyed", "unknown")


class BadKey(Exception):
    pass


def _results(repo: Path) -> dict[str, str]:
    """`<component> <check id>` -> pass/fail/unknown for every non-na check, observed ones included."""
    return {f"{c['name']} {k['id']}": k["result"] for c in audit.run_audit(repo)["components"]
            for k in c["checks"] if k["result"] != "na"}


def load_key(path: Path) -> tuple[Path, dict[str, str]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        raise BadKey("cannot read") from None
    except (ValueError, UnicodeDecodeError):
        raise BadKey("not valid JSON") from None
    if not isinstance(data, dict) or data.get("version") != 1:
        raise BadKey("version must be 1")
    if not isinstance(data.get("repo"), str):
        raise BadKey("repo must be a path")
    # a relative repo path is read from the key file's directory, not the working directory
    repo = path.parent / data["repo"]
    if not repo.is_dir():
        raise BadKey("repo is not a directory")
    expected = data.get("expected")
    if not isinstance(expected, dict):
        raise BadKey("expected must be an object")
    for k, v in sorted(expected.items()):
        if len(k.split()) != 2 or k != " ".join(k.split()):
            raise BadKey(f"{k}: key must be '<component> <check id>'")
        if v not in ("pass", "fail"):
            raise BadKey(f"{k}: expected pass or fail")
    return repo, expected


def score(repo: Path, expected: dict[str, str]) -> dict:
    actual = _results(repo)
    return {
        "name": repo.resolve().name,
        "keyed": len(expected),
        "false_passes": sorted(k for k, v in expected.items() if v == "fail" and actual.get(k) == "pass"),
        "false_fails": sorted(k for k, v in expected.items() if v == "pass" and actual.get(k) == "fail"),
        "missing": sorted(k for k in expected if k not in actual),
        "unkeyed": sorted(k for k in actual if k not in expected),
        # the audit said it cannot tell: neither a false pass nor a false fail
        "unknown": sorted(k for k in expected if actual.get(k) == "unknown"),
    }


def _line(label: str, counts: dict) -> str:
    return (f"{label}: keyed {counts['keyed']}, false passes {counts['false_passes']}, false fails "
            f"{counts['false_fails']}, missing {counts['missing']}, unkeyed {counts['unkeyed']}, "
            f"unknown {counts['unknown']}")


def _text(repos: list[dict], total: dict, list_unkeyed: bool) -> str:
    out = []
    for r in repos:
        out.append(_line(r["name"], dict(r, **{c: len(r[c]) for c in COUNTS})))
        out += [f"  false pass: {k}" for k in r["false_passes"]]
        out += [f"  false fail: {k}" for k in r["false_fails"]]
        out += [f"  missing: {k}" for k in r["missing"]]
        out += [f"  unknown: {k}" for k in r["unknown"]]
        if list_unkeyed:
            out += [f"  unkeyed: {k}" for k in r["unkeyed"]]
    out.append(_line("total", total))
    return "\n".join(out)


def _fail(path, reason: str) -> int:
    print(f"slopdr scorecard: {path}: {reason}", file=sys.stderr)
    return 2


def _write_key(path: Path, repo: Path) -> int:
    if not repo.is_dir():
        return _fail(repo, "not a directory")
    try:
        # a key holds pass or fail: a check the audit cannot tell is left for the person to key by hand
        expected = {k: v for k, v in _results(repo).items() if v != "unknown"}
    except config.ConfigError as e:
        return _fail(repo, str(e))
    text = json.dumps({"version": 1, "repo": str(repo.resolve()), "expected": expected}, sort_keys=True, indent=2)
    try:
        with path.open("x", encoding="utf-8") as f:  # "x": never overwrite a key someone corrected by hand
            f.write(text + "\n")
    except FileExistsError:
        return _fail(path, "exists; not overwritten")
    except OSError as e:
        return _fail(path, f"cannot write ({e.strerror})")
    print(f"{path}: {len(expected)} checks; correct each by hand before scoring")
    return 0


def cli(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="slopdr scorecard", description="Score the audit against hand-checked "
                                     "answer keys: false passes, false fails, missing and unkeyed checks.")
    parser.add_argument("--key", action="append", type=Path, default=[], help="answer key file (repeatable)")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--list-unkeyed", action="store_true", help="print the unkeyed checks too")
    parser.add_argument("--write-key", type=Path, metavar="FILE",
                        help="write a key from the current audit of --repo (refuses to overwrite)")
    parser.add_argument("--repo", action="append", type=Path, default=[], help="repository for --write-key")
    args = parser.parse_args(argv)
    if args.write_key is not None:
        if args.key or len(args.repo) != 1:
            parser.error("--write-key takes exactly one --repo and no --key")
        return _write_key(args.write_key, args.repo[0])
    if args.repo:
        parser.error("--repo goes only with --write-key; a key names its own repository")
    if not args.key:
        parser.error("give --key (repeatable), or --write-key with one --repo")
    keys = []
    for path in args.key:  # validate every key before auditing any repo
        try:
            keys.append(load_key(path))
        except BadKey as e:
            return _fail(path, str(e))
    repos = []
    for path, (repo, expected) in zip(args.key, keys):
        try:
            repos.append(score(repo, expected))
        except config.ConfigError as e:
            return _fail(path, f"audit failed: {e}")
    total = {"keyed": sum(r["keyed"] for r in repos), **{c: sum(len(r[c]) for r in repos) for c in COUNTS}}
    if args.json:
        print(json.dumps({"repos": repos, "total": total}, sort_keys=True, indent=2))
    else:
        print(_text(repos, total, args.list_unkeyed))
    return 1 if total["false_passes"] else 0
