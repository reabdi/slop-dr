"""Commands the audit cannot read through, unread linters, type-check builds and runner skips."""
import fnmatch
import json
import posixpath
import re
from functools import cache
from pathlib import Path

from slopdr.adapters.ci_files import _wf_name, turbo_skips_root, workflows
from slopdr.adapters.core import component_roots, in_dir, load_adapters, owned_files
from slopdr.adapters.evidence import TEMPLATE
from slopdr.adapters.follow import (
    _classify,
    _could_reach,
    _pm_target,
    _tsup,
    follow_scripts,
    task_runs,
)
from slopdr.adapters.github import FIX_FLAG, _inferred, shown
from slopdr.adapters.inert import (
    FORMAT_CHECK,
    FORMATTERS,
    _inert,
    _past_xargs,
    formats_only,
)
from slopdr.adapters.packages import _package_json
from slopdr.adapters.reach import (
    JS,
    KNOWN_TOOLS,
    TEST_RUNNERS,
    TSC_WRAPPERS,
    _glob_free,
    _under,
    command_reaches,
)
from slopdr.adapters.runners import DOCKER_RUNS
from slopdr.adapters.scripts import (
    LOST,
    LOST_NOTE,
    SCRIPT_DEPTH,
    _dirs,
    _listed,
    _repo_of,
    _script,
    known_dir,
    unread_dir,
)
from slopdr.adapters.shell import (
    _bare,
    ran,
    runs_any,
    runs_token,
    segments,
    stages,
    tool_at,
    words_of,
)
from slopdr.adapters.testing import (
    NODE_VALUED,
    VITEST_CONFIGS,
    test_files,
    vitest_scope,
)


def vacuous_checks(repo: Path, files: list[str]) -> list[tuple[str, str, str]]:
    """(workflow, check, fix) for each formatter check a job runs after a step of the same job rewrote the files
    with that formatter (`prettier --write`, then `prettier --check`): the check can never fail. Package
    scripts, make targets and scripts are followed. ponytail: formatters only; a linter's --fix leaves what it
    cannot fix, so its later check still gates"""
    out = []
    for name, wf in workflows(repo, files):
        for job, *_ in wf.get("jobs", []):  # pre-commit.ci has no jobs
            fixed: dict[str, str] = {}
            for cmd, cwd in job:
                for leaf, _ in follow_scripts(repo, [(cmd, cwd)], files=files):
                    for seg in segments(leaf):
                        tool = next((f for f in FORMATTERS if runs_token(seg, f)), None)
                        if tool is None:
                            continue
                        check = FORMAT_CHECK.search(seg)
                        # prettier and biome write only when told; black, isort, ruff format, oxfmt unless checking
                        if FIX_FLAG.search(seg) or re.search(r"(?<![\w-])-w(?![\w-])|\bdprint\s+fmt\b", seg) or (
                                tool in ("black", "isort", "ruff format", "oxfmt") and not check):
                            fixed.setdefault(tool, cmd)
                        elif check and tool in fixed:
                            out.append((_wf_name(name), cmd, fixed[tool]))
    return list(dict.fromkeys(out))


# Programs of one language's toolchain, with the file endings they lint and
# type-check. One the audit cannot read holds no lint or type check of a component with no such file (a Go linter
# action is no type checker of the TypeScript frontend). Its tests may still run another language's files (say,
# Go tests run the shell scripts), so for the tests it only ranks last. Subcommands that run any program are left
# out, and so are Maven, Gradle and dotnet, whose builds often run a frontend's npm scripts.
_GO = (".go",)
BOUND_TOOLS = {**dict.fromkeys(("go", "gotestsum", "golint", "staticcheck", "govulncheck", "gofmt", "goimports", "custom-gcl"), _GO),
               "cargo": (".rs",), **dict.fromkeys(("gem", "rubocop", "rspec"), (".rb",)),
               **dict.fromkeys(("composer", "phpunit", "phpstan", "psalm", "phpcs"), (".php",))}
UNBOUND_SUBCOMMANDS = {"run", "generate", "tool", "xtask", "make", "x", "exec", "tauri", "run-script"}
BOUND_AWAY = 3  # the rank of such a command for a component with no file of its language
TESTS_ONLY = 4  # a test run whose reach the audit cannot read: it may hold the tests, never a lint or type check
POINTS_AWAY = 5  # a command whose program and arguments name only other components' paths: it holds no check here
AWAY_WHY = {BOUND_AWAY: "run another language's tools", POINTS_AWAY: "name only other components' paths"}


def _points_away(seg: str, cwd: str | None, holds, known: set[str]) -> bool:
    """The command (`go run ./tools/testslice -n "$SHARDS" ./internal/workbench`) runs at the
    root or in a folder without the component's files, and names at least two repository paths (a word with a `/`:
    its program and what it runs on), none of which holds one of them. A shell variable outside an option's value
    could name anything, so it keeps the command. ponytail: the words, not what the program does with them"""
    d = posixpath.normpath(cwd or ".")
    if "$" in d or d != "." and holds(d):
        return False
    words, paths = _bare(words_of(seg)), 0
    for i, w in enumerate(words):
        if w.startswith("-"):
            continue
        if "$" in w or "`" in w:
            if i and words[i - 1].startswith("-") and "=" not in words[i - 1]:
                continue  # an option's value (`-n "$SHARDS"`)
            return False
        if "/" not in w:
            continue
        p = posixpath.normpath(posixpath.join(d, _glob_free(w)))
        if p.startswith("..") or p not in known:
            continue
        if holds(p):
            return False
        paths += 1
    return paths >= 2


def _bound_away(seg: str, owned: list[str]) -> bool:
    """A command of one language's toolchain (BOUND_TOOLS, by its first word after launchers), run for a component
    that owns no file of that language."""
    for words, via in stages(seg):
        words = _past_xargs(words)
        if not words:
            return False
        name = "cargo" if via == "cargo" else posixpath.basename(words[0])
        sub = words[0] if via == "cargo" else next((w for w in words[1:] if not w.startswith(("-", "+"))), "")
        if (ends := BOUND_TOOLS.get(name)) and sub not in UNBOUND_SUBCOMMANDS:
            return not any(f.endswith(ends) for f in owned)
    return False


BACKGROUND = re.compile(r"(?<!&)&\s*$")


def opaque_commands(repo: Path, files: list[str], runs: list[tuple[str, str, str | None]],
                    owned: list[str] | None, tokens: list[str], followed: list[str] | None = None,
                    bodies: list[tuple[str, str, str | None]] = ()) -> list[tuple[str, str, int]]:
    """(workflow, command, rank) of each command a counted CI job runs, directly or through what the audit followed
    (scripts, make recipes, package scripts, local actions; bodies: script bodies a stack adapter followed), that
    is neither a known tool, a followed wrapper, nor inert, and whose working directory could reach the
    component's files. Rank 0: the command reaches the component's files (its working directory or a path argument
    under it), 1: in a workflow where some command does, 2: the rest, BOUND_AWAY: a command of another language's
    toolchain (no lint or type check of this component), POINTS_AWAY: one whose paths are all other components'
    (_points_away; it holds no check of this one); listed by rank: the real blocker first.
    A command sent to the background in a step that never waits for
    it cannot fail the step, so it holds nothing."""
    listed = _listed(files)
    dirs = _dirs(files)
    todo = [(wf, cmd, cwd, SCRIPT_DEPTH, True) for wf, cmd, cwd in runs] + [
        (wf, body, cwd, SCRIPT_DEPTH, False) for wf, body, cwd in bodies]
    seen, out, near, known, tests_only, away = set(), [], set(), listed | dirs, [], []
    holds = _holds(owned) if owned is not None else None  # asked per segment and word
    # shell functions a workflow's steps define: a call runs the body, whose commands are read on their own
    funcs: dict[str, set[str]] = {}
    for wf, cmd, _ in runs:
        funcs.setdefault(wf, set()).update(re.findall(r"(?m)^\s*(?:function\s+)?([A-Za-z_][\w-]*)\s*\(\)", cmd))
    # ponytail: a `wait` anywhere in the workflow keeps its background commands (runs are lines, not steps)
    waits = {wf for wf, cmd, _ in [*runs, *bodies] if re.search(r"(?<![\w-])wait(?![\w-])", cmd)}
    while todo:
        wf, cmd, cwd, depth, top = todo.pop(0)
        if (cmd, cwd) in DOCKER_RUNS:
            continue  # an image build's RUN: evidence of a check, never a command that makes one unknown
        for seg in segments(cmd):
            if (seg, cwd) in seen:
                continue
            seen.add((seg, cwd))
            if (words := _bare(words_of(seg))) and words[0] in funcs.get(wf, ()):
                continue
            if BACKGROUND.search(seg) and wf not in waits:
                continue
            touches = owned is not None and _touches(seg, cwd, holds, known)
            near |= {wf} if touches else set()
            kind, inner = _classify(repo, listed, seg, cwd, tokens, followed or [], top)
            # Slop Doctor's own runners act on the checkout wherever they start: the ratchet runs its checks from
            # the repo root (followed), the tier runs nothing of the repo's
            if cwd == LOST and ".slop-dr/bin/" not in seg:
                # A command run after `cd "$VAR"` the audit cannot resolve reaches a
                # component it cannot name: credited to none, and no in-CI check is failed over it
                if kind != "inert":
                    out.append((True, wf, _inferred(f"{seg} #{LOST}", seg, LOST_NOTE)))
            elif kind == "opaque" and _could_reach(_pm_target(repo, listed, seg, cwd), owned, dirs):
                if owned and not touches and _points_away(seg, cwd, holds, known):
                    away.append((wf, seg))
                else:
                    out.append((not touches, wf, seg))
            elif owned and unread_dir(cwd) and any(runs_token(seg, r) and any(f.endswith(e) for f in owned)
                                                   for r, e in TEST_RUNNERS):
                tests_only.append((wf, seg))  # a test run in a folder the audit cannot place (test_gate)
            elif owned and (view := tool_at(seg, "vitest")) and cwd != LOST and test_files(owned) and holds(
                    known_dir(posixpath.normpath(cwd or "."))) and vitest_scope(repo, listed, view, cwd, owned) is None:
                tests_only.append((wf, seg))  # which projects it runs is not read
            elif owned and (view := tool_at(seg, "node --test")) and test_files(owned) and _built_tests(
                    view, cwd, known, holds, owned):
                tests_only.append((wf, seg))
            if depth > 1:
                todo += [(wf, c, d, depth - 1, False) for c, d in inner]
    ranked = sorted(dict.fromkeys(out), key=lambda o: (o[0], o[1] not in near))  # stable: CI order within a rank
    best = {}
    for far, wf, seg in ranked:
        best.setdefault((wf, seg), BOUND_AWAY if owned is not None and _bound_away(seg, owned)
                        else int(far) + (wf not in near))
    tests_only = [(wf, seg, TESTS_ONLY) for wf, seg in dict.fromkeys(tests_only) if (wf, seg) not in best]
    return sorted([(wf, seg, rank) for (wf, seg), rank in best.items()] + tests_only + [
        (wf, seg, POINTS_AWAY) for wf, seg in dict.fromkeys(away) if (wf, seg) not in best],
        key=lambda o: o[2] in (BOUND_AWAY, POINTS_AWAY))


def _built_tests(view: list[str], cwd: str | None, known: set[str], holds, owned: list[str]) -> bool:
    """`node --test dist/test/*.test.js` run in the component's folder: every path it names is missing from the
    checkout, so it runs files a build writes (tsc's output of the component's tests), which the audit cannot map
    back to their sources. Its tests may be these: unknown, not "never run"."""
    d = posixpath.normpath(cwd or ".")
    if "$" in d or not holds(d) or d == "." and "package.json" not in owned:
        return False
    args = [w.strip("'\"") for i, w in enumerate(view[2:], 2) if not w.startswith("-") and view[i - 1] not in NODE_VALUED]
    # a path whose glob-free part is no tracked file or folder holds no tracked file
    return bool(args) and not any("$" in a or posixpath.normpath(posixpath.join(d, _glob_free(a))) in known
                                  for a in args)


def _holds(owned: list[str]):
    """holds(p): some owned file is under p (_under), by one set of every owned file and the directories above."""
    below = set(owned)
    for f in owned:
        i = f.find("/")
        while i != -1:
            below.add(f[:i])
            i = f.find("/", i + 1)
    return lambda p: bool(owned) and (p == "." or p in below)


def _touches(seg: str, cwd: str | None, holds, known: set[str]) -> bool:
    """A command reaches the component's files by where it runs (a directory below the root holding some) or by a
    word naming a path of the repo under which some are. holds(p): some owned file is under p."""
    d = posixpath.normpath(cwd or ".")
    if "$" not in d and d != "." and holds(d):
        return True
    for w in words_of(seg)[1:]:
        for base in ({d, "."} if "$" not in d else {"."}):
            p = posixpath.normpath(posixpath.join(base, _glob_free(w)))
            if p != "." and not p.startswith("..") and p in known and holds(p):
                return True
    return False


# Words in a command that suggest it runs the check: the tests, else a linter, type checker or boundary check.
# ponytail: a word list over the command text, not what the command runs
CHECK_WORDS = {"tests": re.compile(r"(?<![a-z0-9])(?:tests?|check|ci|pytest)(?![a-z0-9])", re.IGNORECASE),
               None: re.compile(r"(?<![a-z0-9])(?:lint\w*|types?|typecheck|typing|check|ci)(?![a-z0-9])", re.IGNORECASE)}
BUILD_OR_PUBLISH = re.compile(r"(?<![\w-])(?:build|publish|release|deploy|upload|pack)(?![\w-])")
# a publish or release step, also inside a target or workflow name (`nx-release-publish`, `release-packages.yml`)
PUBLISH_STEP = re.compile(r"(?<![a-z])(?:publish|release)(?![a-z])", re.IGNORECASE)
# shell plumbing that runs no check, never a reason's evidence (Windows `Add-Content` hosts-file lines)
PLUMBING = re.compile(r"\s*(?:Add-Content|Set-Content|Out-File|Write-Host|Write-Output|echo|printf|export|cat)(?![\w-])",
                      re.IGNORECASE)


# For the tests, a step naming a test runner (`cargo llvm-cov`, `tox run`) is named before the rest
NAMES_RUNNER = re.compile(r"(?<![\w-])(?:" + "|".join(
    re.escape(r).replace(r"\ ", r"\s+") for r in [r for r, _ in TEST_RUNNERS] + ["tox", "nox", "cargo hack"])
    + r")(?![\w-])")


def opaque_reason(opaque: list[tuple[str, str, int]], what: str) -> str:
    """Why an "in CI" check is unknown: up to three of the opaque commands, by workflow. Those that reach the
    component (by rank) and whose words suggest the check come first, a publish or release step last; unrendered
    template text, shell plumbing (echo, export, Add-Content) and build or publish commands are not named."""
    words = CHECK_WORDS.get(what, CHECK_WORDS[None])
    left = [(wf, cmd, rank) for wf, cmd, rank in opaque if not TEMPLATE.search(cmd) and not PLUMBING.match(cmd)
            and (words.search(cmd) or not BUILD_OR_PUBLISH.search(cmd))]
    tools = {_bare(words_of(t))[0] for t in KNOWN_TOOLS} - {"tap", "python", "python3", "npm", "yarn", "pnpm", "bun",
                                                              "node", "go", "cargo", "mvn", "gradle", "gradlew"}

    def deciding(cmd: str) -> bool:  # it names the check or a check tool: the step that could settle it
        return bool(words.search(cmd)) or bool(tools & {posixpath.basename(w) for w in words_of(cmd)})
    # the commands that could decide the check first (dozens of setup steps can hide the one that
    # settles it), then by rank; stable: CI order within each
    runner = NAMES_RUNNER if what == "tests" else None
    left.sort(key=lambda o: (bool(PUBLISH_STEP.search(f"{o[0]}: {o[1]}")), o[2] == BOUND_AWAY,
                             not (runner and runner.search(o[1])), not deciding(o[1]), o[2]))
    if not left:
        wfs = ", ".join(dict.fromkeys(wf for wf, *_ in opaque))
        return f"CI runs commands the audit cannot read, which could run the {what} (build, publish, setup or templated steps in {wfs})"
    named = "; ".join(f"{wf}: {shown(cmd)}" for wf, cmd, _ in left[:3])
    rest = left[3:]
    more = "" if not rest else f"; and {len(rest)} more" if any(deciding(c) for _, c, _ in rest) else \
        f"; and {len(rest)} other steps that name no check"
    return f"CI runs commands the audit cannot read, which could run the {what} ({named}{more})"



def below_root(component: dict, files: list[str], owned: list[str] | None, names) -> list[str]:
    """Directories strictly below a component's roots that hold a file whose name `names` accepts, among the
    component's own files: a hand-written component over several packages that each carry their own config."""
    roots = component_roots(component)
    out = set()
    for f in owned_files(files, component, owned):
        d, _, name = f.rpartition("/")
        if d and names(name) and all(d != r for r in roots) and any(r == "." or d.startswith(r + "/") for r in roots):
            out.add(d)
    return sorted(out)


# Linters CI may run that no stack adapter reads yet (StandardJS: standardjs.com; dprint: dprint.dev), and a package
# script named lint: either may lint the component with config the audit cannot see.
UNREAD_LINTERS = ["standard"]
LINT_SCRIPTS = ["npm run lint", "pnpm lint", "pnpm run lint", "yarn lint", "yarn run lint", "bun run lint"]


def _formatter_script(seg: str, cwd: str | None, files: list[str] | None) -> str | None:
    """The formatter commands a task runner command the audit reads resolves to, when they are all it runs besides
    inert commands (`"lint": "oxfmt --check"`), else None."""
    repo = None if files is None else _repo_of(files)
    if repo is None or (inner := task_runs(repo, _listed(files), seg, cwd)) is None:
        return None
    runs = [s for c, _ in follow_scripts(repo, inner, files=files) for s in segments(c)]
    # the runner commands themselves (`pnpm run fmt`) were followed; judge what they resolved to
    leaves = [s for s in runs if task_runs(repo, _listed(files), s, None) is None]
    fmts = [s for s in leaves if formats_only(s)]
    return "; ".join(dict.fromkeys(fmts)) if fmts and all(s in fmts or _inert(words_of(s)) for s in leaves) else None


def formatter_lint(runs: list[tuple[str, str, str | None]] | None, owned: list[str] | None,
                   files: list[str] | None) -> str | None:
    """"`<command>` (<workflow>) runs only a formatter (`<formatter>`)" for the first CI lint package script that
    could reach the component's files and runs only formatters, else None."""
    for wf, cmd, cwd in runs or []:
        for seg in segments(cmd):
            if any(runs_token(seg, t) and (owned is None or files is None or command_reaches(seg, cwd, t, owned, files))
                   for t in LINT_SCRIPTS) and (fmt := _formatter_script(seg, cwd, files)):
                return f"{shown(seg)} ({wf}) runs only a formatter (`{fmt}`)"
    return None


def _runs_known_tool(seg: str, cwd: str | None, files: list[str] | None) -> bool:
    """A task runner command the audit reads runs, among what it resolves to, a tool the audit knows."""
    repo = None if files is None else _repo_of(files)
    if repo is None or (inner := task_runs(repo, _listed(files), seg, cwd)) is None:
        return False
    return any(runs_token(c, t) for c, _ in follow_scripts(repo, inner, files=files) for t in KNOWN_TOOLS)


def unread_linter(runs: list[tuple[str, str, str | None]] | None, owned: list[str] | None,
                  files: list[str] | None) -> str | None:
    """"<command> (<workflow>)" of the first CI command that runs a linter the audit does not read, or a lint package
    script (for a component with JavaScript or TypeScript files), and could reach the component's files, else
    None."""
    tokens = UNREAD_LINTERS + (LINT_SCRIPTS if any(f.endswith(JS) for f in owned or []) else [])
    for wf, cmd, cwd in runs or []:
        for seg in segments(cmd):
            # a lint script the audit read through that runs a tool it knows was judged by that tool
            if any(runs_token(seg, t) and (owned is None or files is None or command_reaches(seg, cwd, t, owned, files))
                   and not (t in LINT_SCRIPTS and (_runs_known_tool(seg, cwd, files)
                                                   or _formatter_script(seg, cwd, files))) for t in tokens):
                return f"{shown(seg)} ({wf})"
    return None


def _wrapper_runs(repo: Path, files: list[str], runs: list[tuple[str, str, str | None]], owned: list[str]) -> list[str]:
    """The CI commands that run a TSC_WRAPPERS command on the component's files, themselves or through the scripts
    and task runners they run."""
    return list(dict.fromkeys(cmd for _, cmd, cwd in runs if any(
        runs_token(c, t) and command_reaches(c, d, t, owned, files) and not (t.startswith("nest ") and _nest_swc(repo, c, d))
        for c, d in follow_scripts(repo, [(cmd, cwd)], files=files) for t in TSC_WRAPPERS)))


def _vitest_typechecks(repo: Path, listed: frozenset[str], view: list[str], cwd: str | None) -> bool:
    """A vitest run type-checks (`vitest typecheck`, `--typecheck`, or a config with `typecheck: { enabled:
    true }` in a project the run selects, such as `types`): vitest runs tsc over its type tests, failing on
    a type error. ponytail: a regex over the config; a `--project` is matched by the `name:` before the block"""
    if view[1:2] == ["typecheck"] or any(w == "--typecheck" or w.startswith("--typecheck=") and not w.endswith(
            "=false") for w in view):
        return True
    if "$" in (cwd or ""):
        return False
    config = next((w.partition("=")[2] or (view[i + 1] if i + 1 < len(view) else "")
                   for i, w in enumerate(view) if w.partition("=")[0] in ("--config", "-c")), None)
    d = posixpath.normpath(cwd or ".")
    path = next((p for p in ([posixpath.normpath(posixpath.join(d, config))] if config else
                             [in_dir(d, n) for n in VITEST_CONFIGS]) if p in listed), None)
    lines, _ = _script(repo, path) if path else (None, "")
    text = re.sub(r"(?m)^\s*//.*$", "", "\n".join(lines or []))
    on = [m.start() for m in re.finditer(r"\btypecheck\s*:\s*\{[^{}]*\benabled\s*:\s*true\b", text)]
    if p := re.search(r"\bprojects\s*:\s*\[", text):
        # with `projects`, the root's test options reach no project: only a typecheck inside the list counts
        depth, end = 0, len(text)
        for i in range(p.end() - 1, len(text)):
            depth += {"[": 1, "]": -1}.get(text[i], 0)
            if depth == 0:
                end = i
                break
        on = [at for at in on if p.end() < at < end]
    picked = [w.partition("=")[2] or (view[i + 1] if i + 1 < len(view) else "")
              for i, w in enumerate(view) if w.partition("=")[0] == "--project"]
    if not on or not picked:
        return bool(on)
    names = [(m.start(), m[2]) for m in re.finditer(r"""\bname\s*:\s*(['"`])([^'"`]*)\1""", text)]
    return any(n in picked for at in on for n in [max(((p, n) for p, n in names if p < at), default=(0, ""))[1]])


def _vitest_tc_runs(repo: Path, files: list[str], runs: list[tuple[str, str, str | None]], owned: list[str]) -> list[str]:
    """The CI commands that run a type-checking vitest (_vitest_typechecks) where it reaches the component's
    files, themselves or through the scripts and task runners they run."""
    listed = _listed(files)
    return list(dict.fromkeys(cmd for _, cmd, cwd in runs if any(
        (view := tool_at(seg, "vitest")) and _vitest_typechecks(repo, listed, view, d)
        and command_reaches(seg, d, "vitest", owned, files)
        for c, d in follow_scripts(repo, [(cmd, cwd)], files=files) for seg in segments(c))))


def _nest_swc(repo: Path, cmd: str, cwd: str | None) -> bool:
    """Nest builds with swc, which checks no types (`-b swc`, or nest-cli.json naming swc where it runs, or a
    directory the audit cannot tell)."""
    if "--type-check" in cmd:
        return False
    if re.search(r"(?:-b|--builder)[=\s]+swc", cmd) or cwd and "$" in cwd:
        return True
    lines, _ = _script(repo, in_dir(posixpath.normpath(cwd or "."), "nest-cli.json"))
    return "swc" in "\n".join(lines or [])


def dts_builds(repo: Path, files: list[str], runs: list[tuple[str, str, str | None]],
               owned: list[str]) -> list[tuple[str, str, str, list[str]]]:
    """(workflow, command, what it type-checks, the entries left out) of each tsup or tsdown build CI runs, itself
    or through the scripts and task runners it runs, in a directory holding some of the component's files."""
    out = []
    for wf, cmd, cwd in runs:
        for c, d in follow_scripts(repo, [(cmd, cwd)], files=files):
            for seg in segments(c):
                for words, _ in stages(seg):
                    if (got := _tsup(repo, _listed(files), words, d)) and any(
                            _under(f, posixpath.normpath(d or ".")) for f in owned):
                        out.append((wf, seg, *got))
    return list(dict.fromkeys((wf, seg, kind, tuple(left)) for wf, seg, kind, left in out))


# the published pre-commit hooks of the linters the stacks know, by their repo
LINTER_HOOK_REPO = re.compile(r"(?m)^\s*-?\s*repo:\s*['\"]?https?://github\.com/(?:PyCQA/(flake8)|astral-sh/(?:(ruff)-pre-commit)"
                              r"|(?:PyCQA|pylint-dev)/(pylint))\b")


def _hook_text(repo: Path) -> str:
    lines, _ = _script(repo, ".pre-commit-config.yaml")
    return "\n".join(lines or [])


NX_FILTERS = ("-p", "--projects", "--project", "--exclude")
PNPM_VALUED = ("--workspace-concurrency", "--reporter", "-C", "--dir", "--resume-from")


@cache
def _ts_invocations():
    """The typescript stack's Nx and turbo reader, or None."""
    ts = load_adapters().get("typescript")
    return getattr(ts.module, "_invocations", None) if ts else None


def _runner_targets(seg: str) -> list[tuple[str, list[str] | None, str]]:
    """(target, package filters, the runner as written) of each workspace task runner run in a simple command: Nx
    affected or run-many, turbo, and pnpm -r / --filter. Filters are `./`-path globs, `!` before one that leaves
    packages out ([] for every package), or None when the run selects packages in a way not read here (Nx -p or
    --exclude, a name or `...` filter)."""
    out = []
    words = words_of(seg)
    filters: list[str] | None = []
    for i, w in enumerate(words):
        flag, eq, value = w.partition("=")
        if flag in ("--filter", "-F"):
            value = value if eq else (words[i + 1] if i + 1 < len(words) else "")
            bang = "!" if value.startswith("!") else ""
            value = value[len(bang):]
            filters = filters + [bang + value[2:]] if filters is not None and value.startswith("./") and \
                "..." not in value else None
        elif flag in NX_FILTERS:
            filters = None
    if (invocations := _ts_invocations()) is not None:
        out += [(t, filters, text) for text, targets, project, _ in invocations(seg) if project is None
                for t in targets]
    if pnpm := ran(seg, {"pnpm"}):
        rest, recursive, target, i = pnpm[1:], False, None, 0
        while i < len(rest) and target is None:
            w = rest[i]
            i += 1
            flag, eq, _ = w.partition("=")
            if flag in ("-r", "--recursive"):
                recursive = True
            elif flag in ("--filter", "-F") + PNPM_VALUED:
                i += not eq
            elif not w.startswith("-") and w != "run":
                target = w
        if target and (recursive or filters != []):
            out.append((target, filters, seg.strip()))
    return out


def runner_skip(repo: Path, files: list[str], component: dict, texts: list[str], tokens: list[str]) -> str | None:
    """Why CI decidably runs no tool of a kind on the component (usefulness design A): a workspace task runner a CI
    command or a script it reaches runs a target in each package that has it as a package.json script, some other
    package's target runs one of the tool tokens, and none of the component's packages has that script (nor, for
    Nx, a project.json or plugin that could define it). None when no such run is found."""
    listed = set(files)
    mine = [d for d in component_roots(component) if d != "." and in_dir(d, "package.json") in listed]
    if not mine:
        return None
    pkgs = {posixpath.dirname(f): _package_json(repo, f) for f in files
            if posixpath.basename(f) == "package.json" and "node_modules" not in f.split("/")}
    nx = _script(repo, "nx.json")[0] if "nx.json" in listed else None
    for text in texts:
        for seg in segments(text):
            for target, filters, written in _runner_targets(seg):
                quoted = json.dumps(target)
                # `--filter='!./examples/**'` alone selects every other package (a lint:packages script)
                keep = [g for g in filters or [] if not g.startswith("!")]
                drop = [g[1:] for g in filters or [] if g.startswith("!")]
                if filters is None or not any((not keep or any(fnmatch.fnmatch(d, g) for g in keep))
                                              and not any(fnmatch.fnmatch(d, g) for g in drop) for d in mine):
                    continue
                if any(target in pkgs.get(d, {}) or quoted in "\n".join(_script(repo, in_dir(d, "package.json"))[0]
                                                                         or []) for d in mine):
                    continue
                # Nx also runs targets a project.json defines or a plugin infers (by default names, too);
                # targetDefaults only configure targets a project has
                if ran(written, {"nx"}) and (nx and '"plugins"' in "\n".join(nx)
                                             or any(in_dir(d, "project.json") in listed for d in mine)):
                    continue
                # turbo runs the root's script only as a `//#` root task
                root_out = ran(written, {"turbo"}) and turbo_skips_root(repo, files, target)
                holders = sorted(d or "." for d, s in pkgs.items() if d not in mine and target in s and not (
                    d == "" and root_out) and runs_any(s[target], tokens))
                if holders:
                    more = f" and {len(holders) - 1} more" if len(holders) > 1 else ""
                    return (f"CI runs `{written}`, which runs {target} in each package that has that script "
                            f"({holders[0]}{more}); {mine[0]} has no {target} script")
    return None
