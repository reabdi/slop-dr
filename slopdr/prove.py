"""prove: plan which mapped behaviours a change touches, and summarise the evidence for review."""
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from slopdr.adapters import ADAPTERS_ROOT, load_adapters, load_component_adapters
from slopdr.audit import NOT_SOURCE
from slopdr.check import list_files
from slopdr.config import component_for, load_config, path_matches
from slopdr.findings import test_file
from slopdr.maps import load_maps, maps_for

EVIDENCE_ROOT = ".slop-dr/evidence"
# Slop Doctor's own files: listed for the reviewer, never assigned to a component or counted as a map gap.
TOOLING_PREFIXES = (".slop-dr/", ".claude/skills/verify-")
# Paths exclude can never hide from the plan: the guardrails themselves and the workflows that run them.
NEVER_EXCLUDED = (*TOOLING_PREFIXES, ".github/workflows/")
RECORD_STATUSES = ("exercised", "unreachable", "skipped")
TRAILER_RESULTS = ("proven", "partly-proven", "not-proven", "nothing-to-verify")
RESULT_STATUSES = ("pass", "fail", "error", "skipped")
# Why an entry was not exercised, from a fixed list so it can be shown even for a sensitive component.
REASON_CODES = ("needs_backend", "needs_account", "needs_data", "needs_hardware", "native_only",
                "driver_limit", "out_of_scope", "other")
# Identifiers printed for a sensitive component must look like identifiers; anything else is withheld.
IDENT = re.compile(r"[A-Za-z0-9._:\[\]-]{1,80}")
ANSWER_STATUSES = ("answered", "not_applicable")
QUESTION_FILES = 10  # matched files listed per question; the rest are only counted


# ---------------------------------------------------------------- git

def _git(repo: Path, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, env=env)
    except OSError as e:
        raise ValueError(f"git could not be run: {e}") from None


def _names(proc: subprocess.CompletedProcess, what: str) -> set[str]:
    if proc.returncode != 0:
        raise ValueError(f"git {what} failed: {proc.stderr.decode('utf-8', 'replace').strip()}")
    return {n for n in proc.stdout.decode("utf-8", "surrogateescape").split("\0") if n}


def changed_files(repo: Path, base: str | None) -> tuple[str, list[str]]:
    repo = Path(repo)
    top = _git(repo, "rev-parse", "--show-toplevel")
    if top.returncode != 0:
        raise ValueError(f"{repo}: not a git repository")
    if Path(top.stdout.decode().strip()).resolve() != repo.resolve():
        raise ValueError(f"{repo}: not the root of a git repository")
    if base is None:
        base = "origin/HEAD" if _git(repo, "rev-parse", "--verify", "--quiet", "origin/HEAD").returncode == 0 else "HEAD"
    if _git(repo, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}").returncode != 0:
        raise ValueError(f"base ref {base!r} does not exist")
    mb = _git(repo, "merge-base", base, "HEAD")
    if mb.returncode != 0:
        raise ValueError(f"no merge base between {base!r} and HEAD")
    merge_base = mb.stdout.decode().strip()
    names = (_names(_git(repo, "diff", "-M", "--name-only", "-z", merge_base, "HEAD"), "diff")
             | _names(_git(repo, "diff", "-M", "--name-only", "-z", "HEAD"), "diff")
             | _names(_git(repo, "ls-files", "-z", "--others", "--exclude-standard"), "ls-files"))
    return base, sorted(n for n in names if not n.startswith(EVIDENCE_ROOT + "/"))


def tree_hash(repo: Path) -> str:
    """The git tree of the working tree as it is: tracked and untracked-not-ignored files, uncommitted edits
    included, the evidence folder left out. Built in a temporary index and a temporary object store, so nothing
    under .git is written: a sandbox that mounts .git read-only (Codex does) can still run it."""
    with tempfile.TemporaryDirectory(prefix="slopdr-index-") as tmp:
        objects = _git(repo, "rev-parse", "--path-format=absolute", "--git-path", "objects")
        if objects.returncode != 0:
            raise ValueError(f"git rev-parse failed: {objects.stderr.decode('utf-8', 'replace').strip()}")
        real = objects.stdout.decode().strip()
        alternates = os.pathsep.join(filter(None, [real, os.environ.get("GIT_ALTERNATE_OBJECT_DIRECTORIES")]))
        (Path(tmp) / "objects").mkdir()
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(tmp) / "index"),
               "GIT_OBJECT_DIRECTORY": str(Path(tmp) / "objects"), "GIT_ALTERNATE_OBJECT_DIRECTORIES": alternates}
        has_head = _git(repo, "rev-parse", "--verify", "--quiet", "HEAD^{commit}").returncode == 0
        # When the evidence folder is not ignored, the exclude keeps it (screenshots, run output) from being hashed
        # into the object store. When it is, naming it at all makes `git add` fail, so it is not named.
        ignored = _git(repo, "check-ignore", "-q", f"{EVIDENCE_ROOT}/probe").returncode == 0
        steps = [("read-tree", "HEAD") if has_head else ("read-tree", "--empty"),
                 ("add", "-A") if ignored else ("add", "-A", "--", ".", f":(exclude){EVIDENCE_ROOT}"),
                 # Evidence committed by mistake is still left out.
                 ("rm", "-r", "-q", "--cached", "--ignore-unmatch", "--", EVIDENCE_ROOT),
                 ("write-tree",)]
        for step in steps:
            proc = _git(repo, *step, env=env)
            if proc.returncode != 0:
                raise ValueError(f"git {step[0]} failed: {proc.stderr.decode('utf-8', 'replace').strip()}")
        return proc.stdout.decode().strip()


def trailer(result: str, tree: str) -> str:
    if result not in TRAILER_RESULTS:
        raise ValueError(f"trailer result must be one of {', '.join(TRAILER_RESULTS)}")
    return f"Slop-Dr-Verified: {result} tree={tree}"


def evidence_dir(repo: Path) -> Path:
    proc = _git(repo, "symbolic-ref", "--quiet", "--short", "HEAD")
    branch = proc.stdout.decode().strip() if proc.returncode == 0 else ""
    return Path(EVIDENCE_ROOT) / (re.sub(r"[^A-Za-z0-9._-]", "-", branch) if branch else "detached")


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


# ---------------------------------------------------------------- plan

def plan(repo: Path, base: str | None = None) -> dict:
    repo = Path(repo)
    cfg = load_config(repo)
    base, changed = changed_files(repo, base)
    # Slop Doctor's own files and workflows are always reported, whatever `exclude` says.
    changed = [f for f in changed if f.startswith(NEVER_EXCLUDED) or not path_matches(f, cfg["exclude"])]
    owned: dict[str, list[str]] = {}
    unowned, tooling = [], []
    for f in changed:
        if f.startswith(TOOLING_PREFIXES):
            tooling.append(f)
            continue
        comp = component_for(f, cfg["components"])
        if comp is None:
            unowned.append(f)
        else:
            owned.setdefault(comp["name"], []).append(f)

    adapters = load_component_adapters()
    stacks = load_adapters()
    files = list_files(repo)
    components = []
    for comp in sorted(cfg["components"], key=lambda c: c["name"]):
        paths = owned.get(comp["name"])
        if not paths:
            continue
        adapter = adapters.get(comp["kind"])
        maps, malformed, unmapped, uncounted, instructions = [], [], paths, [], None
        if adapter is not None:
            map_files = load_maps(repo, files, comp, adapter.meta["map_headings"])
            hit = maps_for(paths, map_files)
            by_file = {m.file: m for m in map_files}
            maps = [{"file": f, "matched": matched, "entries": sorted(set(by_file[f].entries)),
                     "unreachable": dict(sorted(by_file[f].unreachable.items()))}
                    for f, matched in hit["matched"].items()]
            malformed = sorted(m.file for m in map_files if m.errors)
            # Files the audit leaves out of map coverage (excluded, tests, or not the stack's source) are not a map
            # gap here either: the same rules as l3.maps_cover_paths.
            stack = stacks.get(comp["stack"])
            globs = stack.meta["source_globs"] if stack else ["*"]
            unmapped = [f for f in hit["unmapped"] if not path_matches(f, comp["verify"]["coverage_exclude"])
                        and path_matches(f.rsplit("/", 1)[-1], globs) and not test_file(f)
                        and (globs != ["*"] or not NOT_SOURCE.search(f))]
            # Still listed in the summary, so a change made only of such files is not shown as fully covered.
            uncounted = [f for f in hit["unmapped"] if f not in unmapped]
            prove_md = adapter.path / "prove.md"
            if prove_md.is_file():
                instructions = prove_md.relative_to(ADAPTERS_ROOT.parent).as_posix()
        components.append({"name": comp["name"], "kind": comp["kind"], "sensitive": comp["sensitive"],
                           "changed": paths, "maps": maps, "malformed_maps": malformed,
                           "unmapped": unmapped, "uncounted": uncounted, "commands": comp["commands"],
                           "instructions": instructions})

    ev = evidence_dir(repo)
    questions, ledger_errors = _questions(repo, base, changed)
    result = {"version": 1, "base": base, "evidence_dir": ev.as_posix(), "components": components,
              "unowned": unowned, "tooling": tooling, "tree": tree_hash(repo), "questions": questions}
    if ledger_errors:
        result["ledger_errors"] = ledger_errors
    _write(repo / ev / "plan.json", json.dumps(result, indent=2, sort_keys=True) + "\n")
    return result


def _trigger(e) -> dict | None:
    """A ledger entry's id, question, globs and compiled `added` regex; None when the trigger is malformed."""
    if not isinstance(e, dict) or not isinstance(e.get("id"), str) or not isinstance(e.get("question"), str):
        return None
    t = e["trigger"] if isinstance(e["trigger"], dict) else {}
    paths, added = t.get("paths"), t.get("added")
    if not isinstance(paths, list) or not paths or not all(isinstance(g, str) and g for g in paths):
        return None
    try:
        added = None if added is None else re.compile(added)
    except (re.error, TypeError):
        return None
    return {"id": e["id"], "question": e["question"], "paths": paths, "added": added}


def _triggers(repo: Path) -> tuple[list[dict], list[str]]:
    """The ledger entries that carry a trigger, and the names of the entries that could not be read."""
    entries, errors = [], []
    for file in sorted((repo / ".slop-dr" / "ledger").glob("*.json")):
        try:
            e = json.loads(file.read_text())
        except (OSError, ValueError):
            e = None
        if isinstance(e, dict) and e.get("trigger") is None:
            continue
        t = _trigger(e)
        if t is None:
            errors.append(file.name)
        else:
            entries.append(t)
    return entries, errors


def _added_lines(repo: Path, merge_base: str, path: str, untracked: set[str]) -> list[str]:
    """Lines the change adds to `path`: every line of an untracked file; none for a binary or undecodable one."""
    if path in untracked:
        try:
            data = (repo / path).read_bytes()
        except OSError:
            return []
        if b"\0" in data:
            return []
    else:
        proc = _git(repo, "diff", "-U0", "--no-color", merge_base, "--", f":(literal){path}")
        if proc.returncode != 0:
            return []
        # git prints no `+` lines for a binary file, so it never matches.
        data = b"\n".join(ln[1:] for ln in proc.stdout.split(b"\n") if ln.startswith(b"+") and not ln.startswith(b"+++"))
    try:
        return data.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        return []


def _questions(repo: Path, base: str, changed: list[str]) -> tuple[list[dict], list[str]]:
    """The triggered questions the change raises, and the ledger files that could not be read."""
    entries, errors = _triggers(repo)
    if not entries:
        return [], errors
    merge_base = _git(repo, "merge-base", base, "HEAD").stdout.decode().strip()
    untracked = _names(_git(repo, "ls-files", "-z", "--others", "--exclude-standard"), "ls-files")
    added: dict[str, list[str]] = {}  # ponytail: one git diff per file an `added` trigger matches; batch if slow
    questions = []
    for e in entries:
        files = [f for f in changed if path_matches(f, e["paths"])]
        if e["added"] is not None:
            for f in files:
                if f not in added:
                    added[f] = _added_lines(repo, merge_base, f, untracked)
            files = [f for f in files if any(e["added"].search(ln) for ln in added[f])]
        if files:
            questions.append({"id": e["id"], "question": e["question"], "files": files[:QUESTION_FILES],
                              "files_total": len(files)})
    return sorted(questions, key=lambda q: q["id"]), errors


# ---------------------------------------------------------------- summary

def _read_json(path: Path, required: bool):
    try:
        text = path.read_text()
    except FileNotFoundError:
        if required:
            raise ValueError(f"{path.name}: not found; run `slopdr prove plan` first") from None
        return None
    try:
        return json.loads(text)
    except ValueError as e:
        raise ValueError(f"{path.name}: invalid JSON: {e}") from None


def _need(ok: bool, msg: str) -> None:
    if not ok:
        raise ValueError(msg)


def _strs(x) -> bool:
    return isinstance(x, list) and all(isinstance(s, str) for s in x)


def _check_plan(p) -> None:
    _need(isinstance(p, dict) and p.get("version") == 1 and _strs(p.get("unowned"))
          and _strs(p.get("tooling", []))
          # Optional: a plan written before plans recorded the tree has none.
          and isinstance(p.get("tree", ""), str)
          and isinstance(p.get("evidence_dir"), str) and isinstance(p.get("components"), list),
          "plan.json: wrong shape")
    for c in p["components"]:
        _need(isinstance(c, dict) and isinstance(c.get("name"), str) and isinstance(c.get("kind"), str)
              and isinstance(c.get("sensitive"), bool) and _strs(c.get("changed")) and _strs(c.get("unmapped"))
              # Optional: a plan written before plans listed the uncounted files has none.
              and _strs(c.get("uncounted", []))
              and _strs(c.get("malformed_maps")) and isinstance(c.get("maps"), list)
              and all(isinstance(m, dict) and isinstance(m.get("file"), str) and _strs(m.get("entries"))
                      # Optional: a plan written before maps declared unreachable entries has none.
                      and isinstance(m.get("unreachable", {}), dict)
                      and all(isinstance(v, str) for v in m.get("unreachable", {}).values())
                      for m in c["maps"]),
              "plan.json: wrong shape")
    # Optional: a plan written before triggered questions has none.
    _need(isinstance(p.get("questions", []), list)
          and all(isinstance(q, dict) and isinstance(q.get("id"), str) and isinstance(q.get("question"), str)
                  and _strs(q.get("files")) and isinstance(q.get("files_total"), int) for q in p.get("questions", [])),
          "plan.json: wrong shape")


def _check_answers(answers) -> None:
    _need(isinstance(answers, list)
          and all(isinstance(a, dict) and isinstance(a.get("id"), str) and a.get("status") in ANSWER_STATUSES
                  and isinstance(a.get("answer"), str) and a["answer"].strip() for a in answers),
          "answers.json: wrong shape")


def _check_exercised(records, planned_components: set[str]) -> None:
    _need(isinstance(records, list), "exercised.json: must be a list")
    for i, r in enumerate(records):
        where = f"exercised.json: record {i}"
        _need(isinstance(r, dict) and all(isinstance(r.get(k), str) for k in ("component", "map", "entry", "status"))
              and isinstance(r.get("observed", ""), str) and _strs(r.get("artifacts", []))
              and isinstance(r.get("reason", ""), str), f"{where}: wrong shape")
        _need(r["status"] in RECORD_STATUSES, f"{where}: status must be one of {', '.join(RECORD_STATUSES)}")
        _need(r["component"] in planned_components, f"{where}: component {r['component']!r} is not in the plan")
        _need(r["status"] == "exercised" or r.get("reason", "").strip() != "",
              f"{where}: status {r['status']} needs a non-empty reason")
        _need(r["status"] == "exercised" or r.get("reason_code") in REASON_CODES,
              f"{where}: status {r['status']} needs a reason_code, one of {', '.join(REASON_CODES)}")


def _check_verify(data, name: str = "verify.json") -> None:
    _need(isinstance(data, dict) and data.get("version") == 1 and isinstance(data.get("results"), list),
          f"{name}: wrong shape")
    for i, r in enumerate(data["results"]):
        where = f"{name}: result {i}"
        _need(isinstance(r, dict) and all(isinstance(r.get(k), str) for k in ("component", "step", "status", "detail"))
              and isinstance(r.get("cases"), list), f"{where}: wrong shape")
        _need(r["status"] in RESULT_STATUSES, f"{where}: status must be one of {', '.join(RESULT_STATUSES)}")
        for c in r["cases"]:
            _need(isinstance(c, dict) and isinstance(c.get("id"), str) and isinstance(c.get("judge"), str)
                  and all(isinstance(c.get(k), int) and not isinstance(c.get(k), bool) for k in ("runs", "passed"))
                  and _strs(c.get("failures")), f"{where}: a case has the wrong shape")


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _ident(s: str, sensitive: bool) -> str:
    return s if not sensitive or IDENT.fullmatch(s) else "(withheld)"


def _result_line(r: dict, sensitive: bool, command: str | None = None) -> str:
    line = f"- {r['status']} {_ident(r['component'], sensitive)} {_ident(r['step'], sensitive)}"
    if command:
        # The command comes from the committed config, so it is shown for a sensitive component too.
        line += f": `{_one_line(command)}`"
    cases = r["cases"]
    if cases:
        structural = [c for c in cases if c["judge"] == "structural"]
        ok = sum(c["passed"] == c["runs"] for c in structural)
        line += f": {ok}/{len(structural)} {'structural ' * (len(structural) != len(cases))}case{'s' * (len(structural) != 1)} passed"
        failing = [f"{_ident(c['id'], sensitive)}: {', '.join(_ident(f, sensitive) for f in c['failures'])}"
                   for c in sorted(cases, key=lambda c: c["id"]) if c["failures"]]
        if failing:
            line += "; failing " + "; ".join(failing)
    elif not sensitive and r["detail"].strip():
        line += f": {_one_line(r['detail'])}"
    return line


def _unready(doctor, names: set[str]) -> set[str]:
    """Components without a doctor result, or with one that did not pass."""
    results = (doctor or {"results": []})["results"]
    return {n for n in names
            if not (rs := [r for r in results if r["component"] == n]) or any(r["status"] != "pass" for r in rs)}


def _verdict(p: dict, records: list, verify, doctor, planned: list, declared: dict) -> str:
    """The result line. `p["components"]` holds only the components of a kind with an adapter."""
    if not p["components"]:
        return "**Result: nothing to verify.**"
    names = {c["name"] for c in p["components"]}
    reasons = []
    ready = [r for r in (doctor or {"results": []})["results"] if r["component"] in names]
    if any(r["status"] in ("fail", "error") for r in ready):
        reasons.append("readiness failed")
    elif unchecked := sorted(_unready(doctor, names)):
        reasons.append(f"readiness not checked for {', '.join(unchecked)}")
    ran = [r for r in (verify or {"results": []})["results"] if r["component"] in names]
    # A skipped verify step means no commands.verify: the component's own tests never ran, so it caps at partly.
    no_tests = {r["component"] for r in ran if r["step"] == "verify" and r["status"] == "skipped"}
    # A component where no deterministic step passed at all is not proven, skipped verify or not; the cap is for
    # one whose other steps (an agent pipeline's replay) passed while its own tests never ran.
    not_run = sorted(names - {r["component"] for r in ran if r["status"] == "pass"})
    caps = [f"{n}: no commands.verify registered, so its tests did not run" for n in sorted(no_tests - set(not_run))]
    if any(r["status"] in ("fail", "error") for r in ran):
        reasons.append("deterministic verification failed")
    elif not_run:
        reasons.append(f"deterministic verification not run for {', '.join(not_run)}")
    done = {(r["component"], r["map"], r["entry"]) for r in records if r["status"] == "exercised"}
    # Reason codes come from a fixed list, so the breakdown is safe for a sensitive component.
    code = {(r["component"], r["map"], r["entry"]): r["reason_code"] for r in records if r["status"] != "exercised"}
    missing_keys = [key for key in planned if key not in done]
    missing = [code.get(key, "no record") for key in missing_keys]
    counts = ", ".join(f"{missing.count(c)} {c}" for c in sorted(set(missing)))
    if missing:
        noun = "entry" if len(missing) == 1 else "entries"
        reasons.append(f"{len(missing)} planned {noun} not exercised ({counts})")
    unreachable = {(r["component"], r["map"], r["entry"]): r["reason_code"]
                   for r in records if r["status"] == "unreachable"}
    only_declared = (missing and len(missing_keys) < len(planned)
                     and all(key in declared and unreachable.get(key) == declared[key] for key in missing_keys))
    unmapped = sum(len(c["unmapped"]) for c in p["components"])
    if unmapped:
        reasons.append(f"{unmapped} changed file{'s' * (unmapped != 1)} not covered by any map")
    malformed = sum(len(c["malformed_maps"]) for c in p["components"])
    if malformed:
        reasons.append(f"{malformed} malformed map{'s' * (malformed != 1)}")
    if not planned:
        reasons.append("no planned entries")
    if only_declared and len(reasons) == 1:
        # Nothing but entries the map declares unreachable, recorded with the declared code, stands in the way.
        verb = "was" if len(missing) == 1 else "were"
        caps.insert(0, "Every planned entry that can be exercised was exercised; "
                       f"{len(missing)} declared unreachable {verb} not ({counts})")
        reasons = []
    if reasons:
        return "**Result: not proven.** " + "; ".join(reasons + caps)
    if caps:
        return "**Result: partly proven.** " + "; ".join(caps) + ("." if only_declared else "")
    return "**Result: proven.**"


def status(repo: Path) -> tuple[int, str]:
    """(exit code, line): whether the plan's tree is the working tree as it is now."""
    repo = Path(repo)
    p = _read_json(repo / evidence_dir(repo) / "plan.json", required=False)
    tree = p.get("tree") if isinstance(p, dict) else None
    if not isinstance(tree, str) or not tree:
        return 1, "none"
    now = tree_hash(repo)
    return (0, f"fresh {tree[:12]}") if now == tree else (1, f"stale {tree[:12]} -> {now[:12]}")


def summary(repo: Path) -> str:
    return summary_with_trailer(repo)[0]


def summary_with_trailer(repo: Path) -> tuple[str, str]:
    """summary.md's text, and the `trailer: ...` line that offers a commit trailer for the exercised tree."""
    repo = Path(repo)
    ev = repo / evidence_dir(repo)
    p = _read_json(ev / "plan.json", required=True)
    _check_plan(p)
    comps = {c["name"]: c for c in p["components"]}
    # Evidence the agent writes for a plan: a file older than the current plan was written for an earlier one.
    plan_time = (ev / "plan.json").stat().st_mtime_ns
    ignored = sorted(n for n in ("answers.json", "exercised.json")
                     if (ev / n).is_file() and (ev / n).stat().st_mtime_ns < plan_time)

    def agent_json(name: str):
        return None if name in ignored else _read_json(ev / name, required=False)

    adapter_kinds = set(load_component_adapters())
    unverifiable = [c for c in p["components"] if c["kind"] not in adapter_kinds]
    records = agent_json("exercised.json")
    records = [] if records is None else records
    _check_exercised(records, set(comps))
    verify = _read_json(ev / "verify.json", required=False)
    if verify is not None:
        _check_verify(verify)
    live = _read_json(ev / "verify-live.json", required=False)
    if live is not None:
        _check_verify(live, "verify-live.json")
    doctor = _read_json(ev / "verify-doctor.json", required=False)
    if doctor is not None:
        _check_verify(doctor, "verify-doctor.json")

    def sensitive(name: str) -> bool:
        # Components not in the plan are treated as sensitive: their setting is unknown here.
        return name not in comps or comps[name]["sensitive"] is not False

    def command(r: dict, step: str) -> str | None:
        cmds = comps[r["component"]].get("commands") if r["component"] in comps and r["step"] == step else None
        cmd = cmds.get(step) if isinstance(cmds, dict) else None
        return cmd if isinstance(cmd, str) and cmd.strip() else None

    planned = sorted((c["name"], m["file"].rsplit("/", 1)[-1], e)
                     for c in p["components"] for m in c["maps"] for e in m["entries"])
    declared = {(c["name"], m["file"].rsplit("/", 1)[-1], e): code
                for c in p["components"] for m in c["maps"] for e, code in m.get("unreachable", {}).items()}
    unready = _unready(doctor, set(comps))
    # Components of a kind with no adapter cannot be verified here: they are listed and leave the verdict alone.
    verdict = _verdict({**p, "components": [c for c in p["components"] if c not in unverifiable]},
                       records, verify, doctor, planned, declared)
    questions = p.get("questions", [])
    given = agent_json("answers.json")
    if given is not None:
        _check_answers(given)
    given = {a["id"]: a for a in given or []}
    unanswered = sum(q["id"] not in given for q in questions)
    if unanswered:
        reason = f"{unanswered} triggered question(s) unanswered"
        verdict = (f"{verdict}; {reason}" if verdict.startswith("**Result: not proven.** ")
                   else f"**Result: not proven.** {reason}")
    tree = p.get("tree") or None
    out = ["## Verification evidence", "", verdict, "",
           f"Exercised tree: {tree[:12]}" if tree else "Exercised tree: not recorded (run `slopdr prove plan` again)."]
    tree_stale = bool(tree) and tree_hash(repo) != tree
    if tree_stale:
        out.append("Warning: the code changed after the plan was made; this evidence is stale.")
    out += [f"Ignored {n}: written before the current plan." for n in ignored]
    out += ["", "### Changed components"]
    out += [f"- {c['name']} ({c['kind']}): {len(c['changed'])} changed file{'s' * (len(c['changed']) != 1)}"
            for c in p["components"]] or ["None."]
    if unverifiable:
        out += ["", "### Not verifiable here"] + [f"- {c['name']} ({c['kind']})" for c in unverifiable]

    out += ["", "### Readiness"]
    if doctor is None:
        out.append("Not checked.")
    else:
        results = sorted(doctor["results"], key=lambda r: (r["component"], r["step"], r["status"]))
        out += [_result_line(r, sensitive(r["component"]), command(r, "doctor")) for r in results] or ["No results."]

    out += ["", "### Deterministic verification"]
    if verify is None:
        out.append("Not run.")
    else:
        results = sorted(verify["results"], key=lambda r: (r["component"], r["step"], r["status"]))
        out += [_result_line(r, sensitive(r["component"]), command(r, "verify")) for r in results] or ["No results."]
    if live is not None:
        results = sorted(live["results"], key=lambda r: (r["component"], r["step"], r["status"]))
        out += ["- live: " + _result_line(r, sensitive(r["component"]))[2:] for r in results]

    exercised, not_exercised = [], []
    recorded = set()
    for r in sorted(records, key=lambda r: (r["component"], r["map"], r["entry"], r["status"])):
        key = (r["component"], r["map"], r["entry"])
        recorded.add(key)
        hidden = sensitive(r["component"])
        in_plan = key in planned
        label = f"{r['component']} / {_ident(r['map'], hidden and not in_plan)} / " \
                f"{_ident(r['entry'], hidden and not in_plan)}" + ("" if in_plan else " (not in plan)")
        if r["status"] == "exercised":
            if r["component"] in unready:
                label += " (readiness did not pass; this evidence may be about a stale or unready build)"
            if not hidden:
                if r.get("observed", "").strip():
                    label += f": {_one_line(r['observed'])}"
                if r.get("artifacts"):
                    label += f" (artifacts: {', '.join(sorted(r['artifacts']))})"
            exercised.append(f"- {label}")
        else:
            if key in declared:
                label += " (declared unreachable)"
            line = f"- {label}: {r['status']} ({r['reason_code']})"
            not_exercised.append(line if hidden else f"{line}: {_one_line(r['reason'])}")
    not_exercised += [f"- {c} / {m} / {e}{' (declared unreachable)' if (c, m, e) in declared else ''}: no record"
                      for c, m, e in planned if (c, m, e) not in recorded]
    stale = sorted({r["component"] for r in records if r["status"] == "exercised" and r["component"] in unready})
    if stale:
        exercised.insert(0, f"Readiness did not pass for {', '.join(stale)}, so entries marked below may have "
                            "been driven on a stale or unready build.")
    out += ["", "### Exercised"] + (exercised or ["None."])
    out += ["", "### Not exercised"] + (not_exercised or ["None."])

    if questions:
        # Answers are the agent's words: shown only when every matched file is owned by a non-sensitive component.
        owner = {f: c["sensitive"] for c in p["components"] for f in c["changed"]}
        out += ["", "### Triggered questions"]
        for q in questions:
            a = given.get(q["id"])
            out += [f"- {q['id']}: {a['status'] if a else 'unanswered'}", f"  {_one_line(q['question'])}"]
            if a:
                shown = q["files_total"] == len(q["files"]) and all(owner.get(f) is False for f in q["files"])
                out.append(f"  {_one_line(a['answer'])}" if shown else "  (answer withheld: sensitive component)")

    uncovered, uncounted = [], []
    for c in p["components"]:
        if c in unverifiable:
            continue  # listed under "Not verifiable here": it has no maps to cover it
        uncovered += [f"- {c['name']}: {f}" for f in c["unmapped"]]
        uncovered += [f"- {c['name']}: {f} (malformed map, not used for matching)" for f in c["malformed_maps"]]
        uncounted += [f"- {c['name']}: {f}" for f in c.get("uncounted", [])]
    uncovered += [f"- no component: {f}" for f in p["unowned"]]
    out += ["", "### Not covered by any map"] + (uncovered or ["None."])
    if uncounted:  # the plan's `uncounted`: kept apart, so this list and the plan's `unmapped` agree
        out += ["", "### Changed, outside map coverage (tests, not the stack's source, or in verify.coverage_exclude)"]
        out += uncounted
    out += ["", "### Slop Doctor files changed"] + ([f"- {f}" for f in p.get("tooling", [])] or ["None."])

    out += ["", "### Evidence location",
            f"`{p['evidence_dir']}` in the repository checkout on the machine that ran `prove`; "
            "it is local to that machine."]
    text = "\n".join(out) + "\n"
    _write(ev / "summary.md", text)
    result = re.match(r"\*\*Result: ([a-z ]+)\.\*\*", verdict).group(1).replace(" ", "-")
    line = ("trailer: none (the plan records no tree; run `slopdr prove plan` again)" if not tree
            else "trailer: none (the evidence is stale; run `slopdr prove plan` again)" if tree_stale
            else f"trailer: {trailer(result, tree)}")
    return text, line
