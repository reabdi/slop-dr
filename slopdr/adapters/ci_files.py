"""Find a repository's workflows, Vercel/turbo CI, pre-commit.ci, and the CI systems the audit does not read."""
import posixpath
import re
import subprocess
from functools import cache
from pathlib import Path

from slopdr import jsonc
from slopdr.adapters.ci_systems import (
    BUILDKITE,
    GITLAB,
    parse_buildkite,
    parse_circleci,
    parse_gitlab,
    parse_woodpecker,
    woodpecker_files,
)
from slopdr.adapters.core import _per_list
from slopdr.adapters.github import _paths_match, parse_workflow
from slopdr.adapters.scripts import _listed, _repo_of, _script
from slopdr.adapters.shell import PUSH_OR_PR, runs_token

# Parsed workflows by content: the audit asks for the workflows once per component, and a large repo has many.
_PARSED: dict[str, dict] = {}


@cache
def _own_slug(repo: Path) -> str | None:
    """The `owner/name` of the repo's origin remote on GitHub (lowercase), from .git/config; None without one.
    ponytail: a worktree's `.git` file is not followed"""
    try:
        text = (Path(repo) / ".git" / "config").read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return None
    section = re.search(r"""(?ms)^\[remote "origin"\](.*?)(?=^\[|\Z)""", text)
    m = section and re.search(r"(?m)^\s*url\s*=\s*\S*github\.com[/:]([\w.-]+/[\w.-]+?)(?:\.git)?/?\s*$", section[1])
    return m[1].lower() if m else None


_WORKFLOWS: dict[int, tuple[list[str], dict]] = {}


def workflows(repo: Path, files: list[str]) -> list[tuple[str, dict]]:
    """Read once per file list (each component asks several times); a new list each call."""
    store = _per_list(_WORKFLOWS, files, dict)
    if str(repo) not in store:
        store[str(repo)] = _workflows(repo, files)
    return list(store[str(repo)])


def _workflows(repo: Path, files: list[str]) -> list[tuple[str, dict]]:
    names = sorted(f for f in files if f.startswith(".github/workflows/")
                   and re.fullmatch(r"\.github/workflows/[^/]+\.ya?ml", f)) + [
        CIRCLECI] * (CIRCLECI in files) + [f for f in BUILDKITE if f in files][:1]
    out = []
    for f in woodpecker_files(files):
        out += [(f + label, wf) for label, wf in _woodpecker(repo, f) or []]
    if GITLAB in files:
        out += [(GITLAB + label, wf) for label, wf in (_gitlab(repo) or ([], False))[0]]
    slug = _own_slug(repo)
    for f in names:
        text = (Path(repo) / f).read_text(encoding="utf-8-sig", errors="replace")
        if slug and slug in text.lower():
            # A call of this repo's own workflow by full ref is a local call
            text = re.sub(rf"""(\buses:\s*['"]?){re.escape(slug)}/(\.github/workflows/[^@\s'"]+)@[^\s'"#]+""",
                          r"\1./\2", text, flags=re.IGNORECASE)
        if text not in _PARSED:
            if len(_PARSED) > 512:  # one audit never needs this many; keep memory bounded across many audits
                _PARSED.clear()
            _PARSED[text] = (parse_circleci if f == CIRCLECI else parse_buildkite if f in BUILDKITE
                             else parse_workflow)(text)
        out.append((f, _PARSED[text]))
    # pre-commit.ci runs the hooks on every pull request as a GitHub App, so no workflow shows it. Its settings
    # live in a top-level `ci:` section of the root .pre-commit-config.yaml, which is the sign the repo uses it.
    # Without one, a link or badge to pre-commit.ci in the README or the docs is that sign, unless a workflow runs
    # pre-commit itself (that run is read instead).
    if ".pre-commit-config.yaml" in files:
        config = (Path(repo) / ".pre-commit-config.yaml").read_text(encoding="utf-8-sig", errors="replace")
        if re.search(r"(?m)^ci:", config):
            out.append(("pre-commit.ci", PRE_COMMIT_CI))
        elif not runs_pre_commit(out) and (badge := pre_commit_ci_badge(repo, files)):
            out.append((f"pre-commit.ci runs the hooks (badge in {badge})", PRE_COMMIT_CI))
        elif not runs_pre_commit(out) and (bot := pre_commit_ci_commits(repo)):
            out.append(((f"pre-commit.ci runs the hooks ({bot} pre-commit-ci[bot] commits in the last "
                         f"{BOT_WINDOW})"), PRE_COMMIT_CI))
    if (tagged := turbo_ci(repo, files)) is not None:
        out.append(tagged)
    return out


# Vercel CI runs every turbo task tagged `ci` on each change (vercel.com/docs/ci). The tag alone does not show
# the repo uses it: a workflow or a README, CONTRIBUTING or docs page must say "Vercel CI" too.
VERCEL_CI = re.compile(r"\bVercel CI\b")


def _tagged_ci(path: str, text: str) -> list[str]:
    try:
        tasks = jsonc.loads(text).get("tasks")
    except (ValueError, AttributeError):
        return []
    return [t for t, spec in (tasks.items() if isinstance(tasks, dict) else ())
            if isinstance(spec, dict) and "ci" in (spec.get("tags") or [])]


def turbo_ci(repo: Path, files: list[str]) -> tuple[str, dict] | None:
    """Vercel CI as a workflow run on pull requests: per turbo.json, its tasks tagged `ci`, a root task (`//#x`)
    as the root package's script x, a task in a package's own turbo.json as that package's script, and the root
    turbo.json's other tasks as `turbo run` over the workspace; None when no task is tagged or nothing names
    Vercel CI."""
    memo = _per_list(_TURBO, files, dict)
    if str(repo) not in memo:
        memo[str(repo)] = _turbo_ci(repo, files)
    return memo[str(repo)]


_TURBO: dict = {}
_TURBO_ROOT: dict = {}


def turbo_skips_root(repo: Path, files: list[str], task: str) -> bool:
    """`turbo run <task>` runs no root package.json script for the task: in a workspace it runs a task only in the
    packages whose package.json has that script, and the root's only as a root task, `//#<task>` in the root
    turbo.json (turborepo.com, "Root tasks"; with no `//#lint`, the root `lint` never runs). False in a
    single-package repo (no other package.json: its tasks are the root's) and when turbo.json cannot be read."""
    memo = _per_list(_TURBO_ROOT, files, dict)
    if str(repo) not in memo:
        tasks = None
        if "turbo.json" in _listed(files) and any(
                posixpath.basename(f) == "package.json" and f != "package.json" and "node_modules" not in f.split("/")
                for f in files):
            try:
                data = jsonc.loads("\n".join(_script(repo, "turbo.json")[0] or []))
                got = data.get("tasks", data.get("pipeline")) if isinstance(data, dict) else None
                tasks = set(got) if isinstance(got, dict) else None
            except ValueError:
                pass
        memo[str(repo)] = tasks
    return memo[str(repo)] is not None and f"//#{task}" not in memo[str(repo)]


def _turbo_ci(repo: Path, files: list[str]) -> tuple[str, dict] | None:
    configs = sorted(f for f in files if posixpath.basename(f) == "turbo.json" and "node_modules/" not in f)
    tagged = {f: got for f in configs if (got := _tagged_ci(f, "\n".join(_script(repo, f)[0] or [])))}
    if not tagged:
        return None
    docs = [f for f in files if re.fullmatch(r"\.github/workflows/[^/]+\.ya?ml", f) or posixpath.basename(
        f).upper().startswith(("README", "CONTRIBUTING")) and f.count("/") <= 1 or re.match(
        r"(?:docs?|contributing|\.github)/[^/]+\.md$", f)]
    if not any(VERCEL_CI.search("\n".join(_script(repo, f)[0] or [])) for f in docs):
        return None
    runs, fanned = [], []
    for f, tasks in tagged.items():
        d = posixpath.dirname(f) or "."
        for t in tasks:
            if t.startswith("//#"):
                runs.append((f"npm run {t[3:]}", None))
            elif "#" in t:  # `pkg#task`: one package's task, not read here
                continue
            elif d == ".":
                fanned.append(t)
            else:
                runs.append((f"npm run {t}", d))
    if fanned:
        runs.insert(0, ("turbo run " + " ".join(fanned), None))
    # Vercel also builds each pull request's preview with a project's vercel.json buildCommand (apps/docs: next build)
    for f in files:
        if posixpath.basename(f) == "vercel.json":
            try:
                build = jsonc.loads("\n".join(_script(repo, f)[0] or [])).get("buildCommand")
            except (ValueError, AttributeError):
                continue
            if isinstance(build, str) and build.strip():
                runs.append((build, None if posixpath.dirname(f) in ("", ".") else posixpath.dirname(f)))
    wf = {**PRE_COMMIT_CI, "commands": [c for c, _ in runs], "runs": runs}
    return f"Vercel CI runs the turbo tasks tagged ci ({', '.join(tagged)})", wf


BOT_WINDOW = 200


def pre_commit_ci_commits(repo: Path) -> int:
    """How many of the last BOT_WINDOW commits pre-commit.ci's bot authored: the app commits its autofixes and
    hook updates, so its commits show it runs the hooks when no `ci:` block or badge does."""
    try:
        log = subprocess.run(["git", "log", f"-n{BOT_WINDOW}", "--format=%an"], cwd=repo, check=False, capture_output=True,
                             text=True, encoding="utf-8", errors="replace", timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return 0
    return sum(line.strip() == "pre-commit-ci[bot]" for line in log.splitlines())


PRE_COMMIT_CI_LINK = re.compile(r"https?://(?:results\.)?pre-commit\.ci\b")
DOC_DIRS = ("", ".github/", "docs/", "doc/")


def runs_pre_commit(named: list[tuple[str, dict]]) -> bool:
    """A workflow that gates a change runs pre-commit (or prek)."""
    return any(gates(wf) and any(runs_token(cmd, "pre-commit") for cmd in wf["commands"]) for _, wf in named)


def pre_commit_ci_badge(repo: Path, files: list[str]) -> str | None:
    """The first README, CONTRIBUTING or docs page (at the root, in .github/, docs/ or doc/, not deeper) that links
    to pre-commit.ci, else None."""
    for f in files:
        d, _, name = f.rpartition("/")
        if (d + "/" if d else "") in DOC_DIRS and (name.upper().startswith(("README", "CONTRIBUTING")) or d and
                                                   name.endswith((".md", ".rst", ".txt"))):
            try:
                if PRE_COMMIT_CI_LINK.search((Path(repo) / f).read_text(encoding="utf-8-sig", errors="replace")):
                    return f
            except OSError:
                continue
    return None


def _wf_name(name: str) -> str:
    """How a workflow is named in details: its file name; pre-commit.ci's entry as it is."""
    return posixpath.basename(name) if name.startswith(".github/") else name


# pre-commit.ci, as the audit sees it: it runs on pull requests and runs every hook.
PRE_COMMIT_CI = {"commands": ["pre-commit run --all-files"], "runs": [("pre-commit run --all-files", None)],
                 "conditional_runs": [], "committing": [], "triggers": {"pull_request": None}, "conditional": 0,
                 "continue_on_error": 0, "calls": [], "conditional_calls": []}


def gates(wf: dict) -> bool:
    """A workflow can gate a change unless its triggers were read and none is a push or a pull request
    (manual, scheduled, or other events only), or its only push is of tags (a release: an npm-publish workflow)."""
    return (not wf["triggers"] or any(t in wf["triggers"] for t in PUSH_OR_PR)) and not wf.get("tag_only", False)


def workflow_sees(wf: dict, owned: list[str]) -> bool:
    """A workflow counts for a component when it gates changes, unless its push and pull request triggers all
    carry `paths:` filters that match none of the component's files."""
    if not gates(wf):
        return False
    # a push of tags runs after the merge, on whatever the tag points at: no pre-merge gate, so the pull request's
    # path filter decides (a pull request on microvm/** and release tags credits no other Go module)
    triggers = {t: g for t, g in wf["triggers"].items() if not (t == "push" and wf.get("tag_push"))}
    filtered = [globs for globs in triggers.values() if globs]
    if not filtered or any(triggers.get(t, []) is None for t in PUSH_OR_PR):
        return True
    return any(_paths_match(globs, owned) for globs in filtered)


def with_callees(named: list[tuple[str, dict]], chosen: set[str], conditional: bool = True) -> set[str]:
    """The chosen workflows plus every local workflow their counted jobs call (with conditional False, only what
    their unconditional jobs call), transitively."""
    calls = {name: wf["calls"] + (wf["conditional_calls"] if conditional else []) for name, wf in named}
    todo, chosen = list(chosen), set(chosen)
    while todo:
        for callee in calls[todo.pop()]:
            if callee in calls and callee not in chosen:
                chosen.add(callee)
                todo.append(callee)
    return chosen


# Publishing steps: a workflow that publishes is a release workflow, not the gate a change waits on.
PUBLISH_ACTION = re.compile(r"(?:pypa/gh-action-pypi-publish|changesets/action|softprops/action-gh-release)@")
PUBLISH = ["npm publish", "pnpm publish", "yarn publish", "yarn npm publish", "twine upload", "uv publish",
           "poetry publish", "flit publish", "hatch publish", "cargo publish", "changeset publish", "semantic-release"]


# Other CI systems' config, by file or directory (a trailing `/`): the audit reads none of it.
OTHER_CI = (".circleci/", ".gitlab-ci.yml", "azure-pipelines.yml", ".travis.yml", "Jenkinsfile", ".buildkite/",
            "bitbucket-pipelines.yml", ".drone.yml", "appveyor.yml", ".appveyor.yml", ".woodpecker.yml",
            ".woodpecker.yaml", ".woodpecker/")


CIRCLECI = ".circleci/config.yml"  # read as a workflow (parse_circleci)


def other_ci(files: list[str], repo: Path | None = None) -> str | None:
    """Why the audit cannot see all of CI when the repo configures a CI system other than GitHub Actions (or the
    CircleCI config, Buildkite pipeline, Woodpecker pipelines or GitLab CI file it reads), else None. repo: where
    to read the Buildkite, Woodpecker and GitLab files; without it (and when no script was followed for this file
    list before) the pipeline counts as not read."""
    found = []
    for name in OTHER_CI:
        if name == ".circleci/" and CIRCLECI in files:
            continue
        inside = sorted(f for f in files if f.startswith(name)) if name.endswith("/") else [name] * (name in files)
        if name == ".buildkite/":
            # pipeline.yml is read; cache.yml (Buildkite Cache), scripts and hooks define no
            # CI; any other pipeline file there is still CI the audit does not read
            inside = [f for f in inside if re.fullmatch(r"\.buildkite/[^/]+\.ya?ml", f)
                      and posixpath.basename(f) not in ("cache.yml", "cache.yaml")]
            # a pipeline.yml the audit finds no command step in (one uploaded while the build runs) is not read
            repo = repo or _repo_of(files)
            read = next((f for f in BUILDKITE if f in inside), None)
            if read and repo is not None and parse_buildkite((Path(repo) / read).read_text(
                    encoding="utf-8", errors="replace"))["runs"]:
                inside = [f for f in inside if f not in BUILDKITE]
        if name == GITLAB and inside and (got := _gitlab(repo or _repo_of(files))) is not None and got[1]:
            inside = []  # every job read
        if name in (".woodpecker.yml", ".woodpecker.yaml", ".woodpecker/"):
            # The pipelines parse_woodpecker reads are read; scripts beside them are no pipeline
            repo = repo or _repo_of(files)
            inside = [f for f in inside if f in woodpecker_files(files) and (repo is None or _woodpecker(repo, f) is None)]
        if inside:
            found.append(f"{name}config.yml" if f"{name}config.yml" in inside else inside[0])
    if not found:
        return None
    return f"{', '.join(found)} define{'s' * (len(found) == 1)} CI the audit does not read"


def _gitlab(repo: Path | None) -> tuple[list[tuple[str, dict]], bool] | None:
    """parse_gitlab of the repo's .gitlab-ci.yml (local includes read from the repo), or None when it does not
    parse."""
    def read(path: str) -> str | None:
        try:
            return (Path(repo) / path).read_text(encoding="utf-8-sig", errors="replace")
        except (OSError, TypeError):
            return None
    text = read(GITLAB)
    if text is None:
        return None
    key = "\0gitlab\0" + text
    if key not in _PARSED:
        try:
            _PARSED[key] = parse_gitlab(text, read)
        except (ValueError, RecursionError):
            _PARSED[key] = None
    return _PARSED[key]


def _woodpecker(repo: Path | None, f: str) -> list[tuple[str, dict]] | None:
    """The workflows parse_woodpecker reads from the pipeline f, or None when it is not read."""
    try:
        text = (Path(repo) / f).read_text(encoding="utf-8-sig", errors="replace")
    except (OSError, TypeError):
        return None
    key = "\0woodpecker\0" + text
    if key not in _PARSED:
        try:
            _PARSED[key] = parse_woodpecker(text)
        except (ValueError, RecursionError):
            _PARSED[key] = None
    return _PARSED[key]


# An in-CI check CI may run through a command the audit does not follow: try "tools" first (re-checked on every
# audit), declare only what is still unknown.
FOLLOW_REMEDY = ("When CI runs it through a command the audit does not follow, name that command in this component's "
                 "\"tools\" and re-run; if it is still unknown, settle it with a \"declared\" entry (see /slop-dr:audit).")
PRE_COMMIT_CI_WHY = ("a .pre-commit-config.yaml hook runs the {} and no workflow runs pre-commit: it may run on "
                     "pre-commit.ci, which is configured outside the repository")
PRE_COMMIT_CI_REMEDY = ("Check whether pre-commit.ci runs this repository's hooks on pull requests (its app settings, "
                        "or [pre-commit.ci] commits); a `ci:` section in .pre-commit-config.yaml or a pre-commit.ci "
                        "badge in the README lets the audit see it, else settle it with a \"declared\" entry.")
BOUNDARY_ENTRY_WHY = ("the module boundary is settled by a \"declared\" entry (l1.boundaries_declared), so the audit "
                      "did not read which tool checks it and cannot tell whether CI runs that check")
BOUNDARY_ENTRY_HOW = ("Settle it with a \"declared\" entry for l1.boundaries_in_ci citing the CI line that runs the "
                      "check behind that boundary (the lint step, for a lint rule), or the line showing it does not "
                      "run (see /slop-dr:audit).")
OTHER_CI_REMEDY = ("The audit reads only GitHub Actions workflows (and .circleci/config.yml, "
                   ".buildkite/pipeline.yml, Woodpecker pipelines, .gitlab-ci.yml and pre-commit.ci): "
                   "check by hand whether that CI runs the {} on this component's files.")
