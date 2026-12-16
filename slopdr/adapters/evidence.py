"""What CI runs: the gating workflows' commands, the in-CI evidence for a check, diff gates, unfollowed runs."""
import posixpath
import re
from pathlib import Path

from slopdr.adapters.ci_files import (
    PUBLISH,
    PUBLISH_ACTION,
    _wf_name,
    gates,
    with_callees,
    workflow_sees,
    workflows,
)
from slopdr.adapters.ci_systems import _with_inputs
from slopdr.adapters.core import owned_files
from slopdr.adapters.follow import _classify, _could_reach, follow_scripts, task_runs
from slopdr.adapters.github import FAILS, FIX_FLAG, _gate_sees, shown
from slopdr.adapters.inert import _shebang_harmless
from slopdr.adapters.make import RUNNER, TURBO_DRY, _make_readable, _nx_inert
from slopdr.adapters.packages import _package_dirs, _package_scripts
from slopdr.adapters.reach import CONDITIONAL, HEADER, JS, _under
from slopdr.adapters.runners import DOCKER_RUNS, _task_read
from slopdr.adapters.scripts import (
    _dirs,
    _in_repo_script,
    _listed,
    _resolve,
    _script,
    script_path,
)
from slopdr.adapters.shell import (
    PACKAGE_MANAGERS,
    PUSH_OR_PR,
    PYTHON,
    runs_token,
    segments,
    stages,
)


def _selected(repo: Path, files: list[str], component: dict | None, owned: list[str] | None,
              skipped: bool = False) -> list[tuple[str, dict]]:
    """Every workflow that gates a change when component is None, else those that run for the component's files;
    with the workflows they call, which run for the same components. Each run is followed into the in-repo
    scripts it runs. skipped: instead the workflows that gate changes but whose push and pull request
    `paths:` filters match none of the component's files, with what they call and nothing already selected."""
    mine = None if component is None else owned_files(files, component, owned)
    named = workflows(repo, files)
    direct = {name for name, wf in named if (gates(wf) if mine is None else workflow_sees(wf, mine))}
    chosen, sure = with_callees(named, direct), with_callees(named, direct, conditional=False)
    if skipped:
        direct = {name for name, wf in named if mine is not None and gates(wf) and not workflow_sees(wf, mine)}
        chosen, sure = with_callees(named, direct) - chosen, with_callees(named, direct, conditional=False) - chosen
        if not chosen:
            return []
    # a called workflow's `${{ inputs.x }}`, as its chosen callers pass them
    given: dict[str, list[dict[str, str]]] = {}
    for name, wf in named:
        if name in chosen:
            for callee, values in wf.get("call_inputs", {}).items():
                given.setdefault(callee, []).extend(values)
    # A job that runs only on a deploy, tag or manual condition gates no change
    named = [(name, {**wf, "conditional_runs": [r for dep, job in wf["deploy_jobs"] if not dep for r in job],
                     "gated": [g for g, (dep, _) in zip(wf["gated"], wf["deploy_jobs"], strict=True) if not dep]
                     if wf.get("gated") else []} if wf.get("deploy_jobs") else wf) for name, wf in named]
    if mine is not None:  # a job gated on a paths filter that matches none of the component's files never runs for it
        named = [(name, {**wf, "conditional_runs": [r for gate, job in wf["gated"] if _gate_sees(
            repo, _listed(files), gate, mine) for r in job]} if wf.get("gated") else wf) for name, wf in named]
    named = [(name, _with_inputs(wf, given.get(name, []))) for name, wf in named]
    # every job of a workflow that only conditional jobs call runs conditionally
    out = [(name, wf if name in sure else {**wf, "runs": [], "conditional_runs": wf["runs"] + wf["conditional_runs"]})
           for name, wf in named if name in chosen]
    # the workflow most likely to be the gate first, so the evidence names it (design E)
    return sorted(((name, _gating(repo, files, wf, name in sure)) for name, wf in out), key=lambda n: _rank(n[1]))


def _rank(wf: dict) -> tuple:
    """How likely a workflow is to be the gate a change waits on, best first: run on pull requests, not on pushed
    tags only, not a release, not limited to some paths, and running the most commands without a job condition.
    Read from its triggers and resolved commands, never from its name."""
    cmds = [cmd for cmd, _ in wf["runs"]]
    publishes = any(PUBLISH_ACTION.match(c) or any(runs_token(c, p) for p in PUBLISH) for c in cmds)
    return (bool(wf["triggers"]) and not any(t in wf["triggers"] for t in PUSH_OR_PR if t != "push"),
            wf.get("tag_only", False), publishes, bool(_filter_note(wf)), -len(set(cmds)))


def _gating(repo: Path, files: list[str], wf: dict, sure: bool) -> dict:
    """The workflow with each run followed into the in-repo scripts it runs; a job that commits what it changed
    counts only when none of its runs (followed too) rewrites the files: an autofix job is no gate."""
    runs, conditional = wf["runs"], wf["conditional_runs"]
    for job, cond in wf.get("committing", []):
        if not any(FIX_FLAG.search(cmd) for cmd, _ in follow_scripts(repo, job, files=files)):
            runs, conditional = (runs, conditional + job) if cond or not sure else (runs + job, conditional)
    return {**wf, "runs": follow_scripts(repo, runs, files=files),
            "conditional_runs": follow_scripts(repo, conditional, files=files)}


def unread_scripts(repo: Path, runs: list[tuple[str, str, str | None]]) -> list[str]:
    """Why CI may run a tool the audit cannot see: one reason per in-repo script a CI command runs that the audit
    cannot read (missing, binary, or too long)."""
    out = []
    for wf, cmd, cwd in runs:
        if (cmd, cwd) in DOCKER_RUNS:
            continue  # an image build's RUN is evidence only
        if (path := script_path(cmd)) and (p := _resolve(cwd, path)) and _in_repo_script(repo, path, p):
            lines, why = _script(repo, p)
            if lines is None and not _shebang_harmless(repo, set(), p):
                out.append(f"CI runs {p} ({wf}: {cmd}), which the audit cannot read ({why})")
    return list(dict.fromkeys(out))


def ci_text(repo: Path, files: list[str], component: dict | None = None, owned: list[str] | None = None) -> str:
    """The commands CI runs: every workflow's when component is None, else those of the workflows that run
    for the component's files."""
    # each workflow's commands follow a header line naming the file, which mentions() does not search; those of
    # its conditional jobs follow a second header, marked
    return "".join(f"{HEADER}{mark}{_wf_name(name)}{_filter_note(wf)}\n" + "".join(cmd + "\n" for cmd, _ in runs)
                   for name, wf in _selected(repo, files, component, owned)
                   for mark, runs in (("", wf["runs"]), (CONDITIONAL, wf["conditional_runs"])) if runs or not mark)


def _filter_note(wf: dict) -> str:
    """"\t(runs only when ... change)" when every push and pull request trigger of the workflow has a path filter."""
    for key, say in (("triggers", "{} change"), ("ignored", "files outside {} change")):
        got = [wf.get(key, {}).get(t) for t in PUSH_OR_PR if t in wf["triggers"]]
        if got and all(got):
            return f"\t(runs only when {say.format(', '.join(dict.fromkeys(g for gs in got for g in gs)))})"
    return ""


def ci_runs(repo: Path, files: list[str], component: dict | None = None,
            owned: list[str] | None = None, skipped: bool = False) -> list[tuple[str, str, str | None]]:
    """(workflow file name, command, working directory or None) of each command in ci_text; skipped: of the
    workflows a `paths:` filter keeps from running for the component's files instead (see _selected)."""
    out = [(_wf_name(name), cmd, cwd) for name, wf in _selected(repo, files, component, owned, skipped)
           for cmd, cwd in wf["runs"] + wf["conditional_runs"]]
    if component is not None and not skipped:
        if len(_RUNS_OWNED) > 64:  # drop the oldest: clearing all lost the runs a caller still held (flaky test)
            del _RUNS_OWNED[next(iter(_RUNS_OWNED))]
        _RUNS_OWNED[id(out)] = (out, owned_files(files, component, owned))
    return out


def advisory_runs(repo: Path, files: list[str], component: dict,
                  owned: list[str] | None = None) -> list[tuple[str, str, str | None]]:
    """(workflow file name, command, working directory or None) of each run of a job or step marked
    continue-on-error in the workflows that run for the component's files: it runs, and never fails the build."""
    return [(_wf_name(name), cmd, cwd) for name, wf in _selected(repo, files, component, owned)
            for cmd, cwd in wf.get("advisory_runs", [])]


def ci_evidence(repo: Path, files: list[str], component: dict, patterns: list[str],
                service_db: bool = False, same_job: bool = False) -> str | None:
    """Evidence that CI runs, for this component, a command matching one of patterns, else None. For the adapters'
    drift and migrate checks (`makemigrations --check`, `git diff --exit-code -- <contract>`, `alembic upgrade`).

    ci_evidence(repo, files, component, patterns, service_db=False, same_job=False) -> str | None
      repo, files: the audit's repository and file list (what a component adapter's `checks` receives);
      component: the component dict; patterns: regular expressions, each searched (re.search) in every simple
      command a counted job of a workflow that runs for the component's files runs, after following in-repo
      scripts, local actions, make, mise, tox, poe and package scripts; service_db: only jobs that declare
      `services:` or start containers (`docker compose up`: a database the command can run against) count;
      same_job: every pattern must match, in order, in one job (a regenerate step, then `git diff --exit-code`).
    Returns "<workflow file>: <command>" for the first match, the workflow most likely to gate first, with
    " (in a conditional job)" appended when only a job with an `if:` runs it, e.g.
    "ci.yml: python app/manage.py makemigrations --check"; with same_job the matched commands are joined
    with " then ". Pre-commit.ci counts as a workflow."""
    owned = owned_files(files, component)
    found = []
    for name, wf in _selected(repo, files, component, owned):
        # a workflow only conditional jobs call runs every job conditionally (_selected moved all its runs there)
        late = not wf["runs"]
        for job, cond, svc, *raw in wf.get("jobs", [(wf["runs"], False, False)]):
            followed = follow_scripts(repo, job, files=files)
            segs = [seg for cmd, _ in followed for seg in segments(cmd)]
            if service_db and not (svc or any(COMPOSE_UP.search(seg) for seg in segs)):
                continue
            # a diff counts only where a difference fails the job (not `|| true`, not an `if` that only echoes)
            texts = (raw[0] if raw else []) + _followed_texts(repo, files, followed)
            segs = [seg for seg in segs if not DIFF_SEG.search(seg) or any(_diff_gates(t, seg) for t in texts)]
            if same_job:
                hits, i = [], 0
                for pat in patterns:
                    i = next((n for n in range(i, len(segs)) if re.search(pat, segs[n])), None)
                    if i is None:
                        break
                    hits.append(segs[i])
                    i += 1
                if i is not None:
                    found.append((cond or late, f"{_wf_name(name)}: {' then '.join(hits)}"))
            else:
                found += [(cond or late, f"{_wf_name(name)}: {seg}") for seg in segs
                          if any(re.search(p, seg) for p in patterns)]
    if not found:
        return None
    cond, where = min(found, key=lambda f: f[0])  # an unconditional job first, then ci_runs' order
    return where + (" (in a conditional job)" if cond else "")


def diff_gate(paths: list[str] | None = None) -> str:
    """A pattern for `git diff --exit-code` (or `--quiet`, or `git status --porcelain`) over the whole tree, or,
    with paths, over one of them or a folder above one (`git diff --exit-code -- schema.yml blueprints/`)."""
    whole = r"\s*(?:--?[\w-]+(?:=\S+)?\s*)*(?:--\s*)?(?:\.\s*)?(?:;|$|\)|\|)"
    if not paths:
        return r"\bgit\s+(?:-C\s+\S+\s+)?(?:diff\b(?=.*--(?:exit-code|quiet)\b)|status\s+--porcelain\b)"
    dirs = {d for p in paths for d in [p] + [p[:i] for i in range(len(p)) if p[i] == "/"]}
    named = "|".join(re.escape(d) for d in sorted(dirs - {""}, key=len, reverse=True))
    return (rf"\bgit\s+(?:-C\s+\S+\s+)?diff\b(?=.*--(?:exit-code|quiet)\b)"
            rf"(?:.*\s[\"']?(?:\./)?(?:{named})/?[\"']?(?:\s|$)|{whole})")


def missing_command(repo: Path, files: list[str], cmd: str) -> str | None:
    """What a configured command (commands.drift) runs that does not exist, else None: an in-repo script or Python
    file git does not list, or a package script no package.json at the root defines. ponytail: a program on PATH,
    a make target and a task are taken as they are."""
    listed = _listed(files)
    for seg in segments(cmd):
        path = script_path(seg)
        for words, _ in stages(seg):
            if not path and PYTHON.fullmatch(words[0]) and len(words) > 1 and words[1].endswith(".py"):
                path = words[1]
        if path and (p := _resolve(None, path)) and ("/" in path or path.endswith((".sh", ".py"))) and p not in listed:
            return p
        words = (stages(seg) or [([""], "")])[0][0]
        if posixpath.basename(words[0]) in PACKAGE_MANAGERS and _package_scripts(
                repo, listed, words, None, strict=True) == [("true", None)]:
            return seg
    return None


DIFF_SEG = re.compile(r"\bgit\s+(?:-C\s+\S+\s+)?(?:diff|status)\b")
TASK_FILES = ("Makefile", "makefile", "GNUmakefile", "package.json", "justfile", "tox.ini", "pyproject.toml",
              "mise.toml", ".mise.toml")


def _followed_texts(repo: Path, files: list[str], followed: list[tuple[str, str | None]]) -> list[str]:
    """The texts the followed commands may come from, read whole for `if` and `||`: the in-repo scripts they run
    and the task files (Makefile, package.json, ...) that hold a git diff."""
    paths = {p for cmd, cwd in followed if (path := script_path(cmd)) and (p := _resolve(cwd, path))}
    if any(DIFF_SEG.search(cmd) for cmd, _ in followed):
        paths |= {f for f in files if posixpath.basename(f) in TASK_FILES}
    out = []
    for p in sorted(paths):
        lines, _ = _script(repo, p)
        if lines is not None:
            out.append("\n".join(lines))
    return out


def _diff_gates(text: str, seg: str) -> bool:
    """Some occurrence of the diff command seg in a shell text fails the job on a difference: as a bare command,
    before `|| exit 1` (or `false`), or as an `if` condition whose difference branch exits non-zero (`if ! git diff
    --quiet; then ... exit 1; fi`, or the `else` of `if git diff --quiet`). Not in an `&&` list that more commands
    follow, not negated with `!` outside an `if`, not before `|| true`. ponytail: the first `fi` closes the `if`."""
    core = re.sub(r"^\s*(?:(?:if|elif|then|else|do|!)\s+)*", "", seg)  # a segment keeps `if !` before it
    for m in re.finditer(re.escape(core), text):
        line = text[:m.start()].rsplit("\n", 1)[-1]
        after = text[m.end():]
        if c := re.search(r"(?:^|[;&|(]\s*|\s)(?:if|elif)\s+(!\s+)?$", line):
            body = re.match(r"[^\n;]*[;\n]\s*then\b(.*?)(?:\bfi\b|$)", after, re.DOTALL)
            if body:
                then, _, other = body[1].partition("else")
                if FAILS.search(then if c[1] else other):
                    return True
            continue
        if re.search(r"(?:^|[;&|]\s*)!\s*$", line):
            continue
        if nxt := re.match(r"\s*(\|\||&&)", after):
            rest = after[nxt.end():].split("\n", 1)
            if nxt[1] == "||":
                if re.match(r"\s*(?:\{\s*)?(?:[^;}\n]*;\s*)*?(?:exit\s+[1-9]|false\b)", rest[0]):
                    return True
                continue
            if len(rest) > 1 and rest[1].strip():
                continue
        return True
    return False


COMPOSE_UP = re.compile(r"\bdocker(?:-compose|\s+compose)\b.*\s(?:up|run)\b")


# The component files each ci_runs list was made for, by the list's identity: unfollowed() is handed only the runs.
# ponytail: identity-keyed side table like _EXPANDED, because audit.py calls unfollowed() with a fixed signature
_RUNS_OWNED: dict[int, tuple[list, list[str]]] = {}


def _template_reaches(cmd: str, cwd: str | None, owned: list[str] | None, dirs: set[str]) -> bool:
    """A task named by a template could reach the component: the fixed directory of its `//path/...` task name
    holds some of its files (the root reaches all), else its working directory could reach them."""
    if owned is None:
        return True
    if m := re.search(r"(?<![\w:])//([\w./-]*)", cmd):
        # the path up to the template, cut back to a whole directory when the template is part of a name
        path = m[1] if cmd[m.end():m.end() + 2] != "{{" else posixpath.dirname(m[1].rstrip("/") + "x")
        prefix = posixpath.normpath(path or ".")
        return prefix == "." or any(_under(f, prefix) for f in owned)
    return _could_reach(cwd, owned, dirs)


def unfollowed(repo: Path, files: list[str], runs: list[tuple[str, str, str | None]],
               followed: list[str] | None = None, owned: list[str] | None = None) -> list[str]:
    """Why CI may run a tool the audit cannot see: one reason per CI command that runs a task runner the audit
    does not follow, or `make` with a recipe it cannot read. Runners a stack adapter resolved (`followed`, from
    facts["followed_runners"]) are left out, and so is a task named by a template that cannot reach owned (the
    component's files; by default those ci_runs made runs for)."""
    listed, out, blocked = set(files), [], set()
    if owned is None and (hit := _RUNS_OWNED.get(id(runs))) is not None and hit[0] is runs:
        owned = hit[1]
    resolved = [" ".join(r.split()) for r in followed or []]
    dirs = _dirs(files)
    for wf, cmd, cwd in runs:
        m = RUNNER.match(cmd)
        if not m or (cmd, cwd) in DOCKER_RUNS or (cwd and "$" not in cwd and (at := posixpath.normpath(cwd)) not in dirs and at != "."):
            continue  # a directory the repo does not have holds another checkout, not this repo's code
        runner = " ".join(m[1].split())
        if any(runs_token(cmd, r) for r in resolved) or runner == "turbo" and TURBO_DRY.search(cmd) or _nx_inert(cmd, m):
            continue  # followed, or a turbo dry run, which prints the task graph and runs no task
        if runner == "turbo" and owned is not None and not any(f.endswith(JS) for f in owned) and not any(
                _under(f, d) for d in _package_dirs(_listed(files)) if d != "." for f in owned):
            # turbo runs the package.json scripts of workspace packages (the root's only as `//#task`): a component
            # with no JavaScript in no package below the root (a Django api beside the pnpm workspace) is
            # reached by none. ponytail: a package script that cds into it is not read
            continue
        if runner in ("mise", "lerna run", "just", "task") and (
                task_runs(repo, listed, cmd, cwd) is not None or _classify(
                    repo, listed, cmd, cwd, [], [], False)[0] == "inert"):
            continue  # followed (or mise installing tools)
        if TEMPLATE.search(cmd):  # a task named by template text (a mise `depends`): not a command to read
            if not _template_reaches(cmd[m.end():], cwd, owned, dirs):
                continue
            out.append(f"CI runs {runner} ({wf}) on a task named by a template, which the audit does not render")
        elif runner == "task" and (blocker := next((_task_read(repo, listed, list(w), cwd)[1] for w, _ in stages(cmd)
                                                    if posixpath.basename(w[0]) == "task"), None)):
            # The task the audit cannot read is named once, not every CI command that reaches it
            if blocker not in blocked:
                blocked.add(blocker)
                out.append(f"CI runs task ({wf}: {shown(cmd, '')}), and the audit cannot read its task `{blocker}`")
        elif runner != "make":
            out.append(f"CI runs {runner} ({wf}: {shown(cmd, '')}), which the audit does not follow")
        elif not _make_readable(repo, listed, cmd[m.end():], cwd):
            out.append(f"CI runs make ({wf}: {shown(cmd, '')}), whose recipe the audit cannot read")
    return list(dict.fromkeys(out))


TEMPLATE = re.compile(r"(?<!\$)\{\{")  # unrendered template text (`{{usage.test}}`), not a `${{ }}` expression
