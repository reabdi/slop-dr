"""Follow a CI command through scripts and task runners to the commands it finally runs."""
import json
import posixpath
import re
import shlex
from pathlib import Path

from slopdr.adapters.core import _per_list, ancestors, in_dir
from slopdr.adapters.github import (
    ACTION,
    FLAKE8_ACTIONS,
    _block_style,
    _pnpm_install,
    _steps,
)
from slopdr.adapters.inert import (
    GO_STACK_TOOLS,
    INERT,
    INERT_ACTION,
    JS_SCRIPT,
    SETUP_ACTION,
    _harmless,
    _inert,
    _past_xargs,
    _py_wrapper,
    _shebang_harmless,
)
from slopdr.adapters.make import RUNNER, TURBO_DRY, _make_file, _make_runs, _nx_inert
from slopdr.adapters.packages import (
    _members,
    _package_dirs,
    _package_json,
    _package_scripts,
    _pkg,
)
from slopdr.adapters.reach import KNOWN_TOOLS, _under
from slopdr.adapters.runners import (
    DOCKER_RUNS,
    MISE_BUILTINS,
    _cargo_alias,
    _docker_build,
    _hatch,
    _just,
    _mage,
    _mise,
    _nox,
    _poe,
    _pre_commit,
    _task,
    _tox,
)
from slopdr.adapters.scripts import (
    _EXPANDED,
    LOST,
    SCRIPT_DEPTH,
    _in_repo_script,
    _listed,
    _resolve,
    _script,
    known_dir,
    script_path,
    tracked,
)
from slopdr.adapters.shell import (
    BARE_ACTIONS,
    INSTALL,
    PACKAGE_MANAGERS,
    _no_check,
    _tool_at,
    ran,
    runs_token,
    segments,
    split_commands,
    stages,
    tool_at,
)


def _script_runs(repo: Path, path: str, cwd: str | None, depth: int,
                 files: list[str] | None = None) -> list[tuple[str, str | None]]:
    """The (command, working directory) runs of a readable script, its comment and blank lines dropped, run in the
    caller's working directory until a `cd` moves it (`$(dirname "$0")` is the script's directory); each run
    followed into the scripts it runs, to depth levels."""
    lines, _ = _script(repo, path)
    if lines is None:
        return []
    here = posixpath.dirname(path) or "."
    text = "\n".join(line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#"))
    # ponytail: a script runs where its caller ran it, as bash does; not its own directory
    out = []
    for run in tracked(split_commands(text, pipes=False), cwd or ".", here):
        if not INSTALL.match(run[0]):
            out += follow_scripts(repo, [run], depth - 1, files) if depth > 1 else [run]
    return out


def follow_scripts(repo: Path, runs: list[tuple[str, str | None]], depth: int = SCRIPT_DEPTH,
                   files: list[str] | None = None) -> list[tuple[str, str | None]]:
    """The runs, each followed by the commands of the in-repo script or local composite action it runs, and (with
    files, the repo's file list) of the task runner it runs: make, mise, tox, package scripts (to depth levels)."""
    if files is None:
        return _follow_scripts(repo, runs, depth, files)
    # every component asks again for the same workflows' runs: one answer per file list (which also keeps the
    # task-runner runs read through, so a repeat changes nothing there)
    expanded = _per_list(_EXPANDED, files, dict)
    expanded["repo"] = repo
    memo = expanded.setdefault("followed", {})
    key = (str(repo), tuple(runs), depth)
    if key not in memo:
        memo[key] = _follow_scripts(repo, runs, depth, files)
    return list(memo[key])


def _follow_scripts(repo: Path, runs: list[tuple[str, str | None]], depth: int,
                    files: list[str] | None) -> list[tuple[str, str | None]]:
    out = []
    listed = None if files is None else _listed(files)
    if files is not None:
        _per_list(_EXPANDED, files, dict)["repo"] = repo
    for cmd, cwd in runs:
        start = len(out)
        out.append((cmd, cwd))
        if (path := script_path(cmd)) and (p := _resolve(cwd, path)) and _in_repo_script(repo, path, p):
            out += _script_runs(repo, p, cwd, depth, files)
        elif (steps := local_action(repo, cmd)) is not None and depth > 1:
            out += follow_scripts(repo, steps, depth - 1, files)
        elif listed is not None and depth > 1:
            for seg in segments(cmd):
                if (inner := task_runs(repo, listed, seg, cwd)) is not None:
                    # pre-commit stays a command of its own: the stacks credit its published hooks by their id
                    if not any(tool_at(seg, t) is not None for t in ("pre-commit", "prek")):
                        _per_list(_EXPANDED, files, dict).setdefault("through", set()).add((seg, cwd))
                    out += follow_scripts(repo, inner, depth - 1, files)
        if (cmd, cwd) in DOCKER_RUNS:  # what an image build's RUN runs is the image build's too
            DOCKER_RUNS.update(out[start + 1:])
    return out


LOCAL_USES = re.compile(r"[.$]/[\w./-]+")
# a job's `uses:` of a local reusable workflow: its jobs are read as the called workflow's, with the caller's triggers
LOCAL_WORKFLOW = re.compile(r"[.$]/\.github/workflows/[\w.-]+\.ya?ml")


def local_action(repo: Path, uses: str) -> list[tuple[str, str | None]] | None:
    """The (command, working directory) steps of a local action (`uses: ./path`, or `$/path`: both the repo root)
    whose action.yml is in the repo, else None."""
    if not LOCAL_USES.fullmatch(uses) or posixpath.normpath(uses[2:]).startswith(".."):
        return None
    for name in ("action.yml", "action.yaml"):
        lines, _ = _script(repo, posixpath.join(posixpath.normpath(uses[2:]), name))
        if lines is not None:
            return _steps(_block_style(lines))
    return None


PM_FILTERS = ("--filter", "-F")


def _pm_filters(words: list[str]) -> list[str]:
    """The `--filter` / `-F` values of a pnpm (or yarn, bun) command, as written."""
    out = []
    for i, w in enumerate(words):
        flag, eq, value = w.partition("=")
        if flag in PM_FILTERS:
            out.append(value if eq else words[i + 1] if i + 1 < len(words) else "")
    return out


def _expr_project(seg: str) -> bool:
    """A package-manager or vitest run whose `--project` is named by an expression (`--project
    @x/${{ matrix.package }}` from a matrix fed by a job output): the projects it runs cannot be read
    (a local action's output can leave a package out)."""
    words = ran(seg, PACKAGE_MANAGERS) or tool_at(seg, "vitest") or []
    return any("$" in (w[10:] if w.startswith("--project=") else words[i + 1] if w == "--project"
                       and i + 1 < len(words) else "") for i, w in enumerate(words))


RATCHET_BIN = re.compile(r"(?:^|/)\.slop-dr/bin/check\.py$")
CONFIG = ".slop-dr/config.json"


def is_ratchet(seg: str) -> bool:
    """The command runs the Slop Doctor ratchet's `check` (`python3 .slop-dr/bin/check.py check ...`), from any
    folder: the vendored workflow runs the base branch's copy after `cd "$RUNNER_TEMP"`, on `--repo` the checkout."""
    return any(len(words) > 2 and posixpath.basename(words[0]) in ("python", "python3") and RATCHET_BIN.search(words[1])
               and words[2] == "check" for words, _ in stages(seg))


def ratchet_runs(repo: Path, seg: str) -> list[tuple[str, str | None]] | None:
    """The (command, working directory) of each check entry in the repo's .slop-dr/config.json when the command
    runs the ratchet's `check`: check.py runs each entry's command through the shell in its `cwd` (relative to the
    repository root), exactly as a CI step would. None for any other command, or a config it cannot read."""
    if not is_ratchet(seg):
        return None
    lines, _ = _script(repo, CONFIG, shell=False)
    try:
        checks = json.loads("\n".join(lines)).get("checks") if lines is not None else None
    except (ValueError, AttributeError):
        return None
    if not isinstance(checks, list):
        return None
    return [(e["command"], None if (d := posixpath.normpath(e["cwd"])) == "." else d) for e in checks
            if isinstance(e, dict) and isinstance(e.get("command"), str) and isinstance(e.get("cwd"), str)]


def task_runs(repo: Path, listed: set[str], seg: str, cwd: str | None) -> list[tuple[str, str | None]] | None:
    """The (command, working directory) runs a simple command resolves to when it runs a task runner the audit
    reads: make (the Makefile in its directory), just, mage, mise, tox, nox, poe, hatch, a package manager's scripts (npm, pnpm, yarn, bun,
    nub; a workspace fan-out, lerna run; npm's own `node .`), the Slop Doctor ratchet's checks, else None. A runner
    whose task file cannot be read is None too."""
    if (ratchet := ratchet_runs(repo, seg)) is not None:
        return ratchet
    for words, _ in stages(seg):
        if (fwd := _forwarded(repo, listed, words, cwd)) is not None:
            # what the forwarder runs; a plain command (`yarn vitest run` after a test-picking script's `--`) as is
            inner = task_runs(repo, listed, shlex.join(fwd), cwd)
            return inner if inner is not None else [(shlex.join(fwd), cwd)]
        if (wrapped := _py_wrapper(repo, listed, list(words), cwd)) is not None:
            return wrapped
        name = posixpath.basename(words[0])
        if name == "make":
            found = _make_file(repo, listed, shlex.join(words[1:]), cwd, anywhere=False)
            return _make_runs(repo, *found) if found else None
        if name == "mise":
            return _mise(repo, listed, words, cwd)
        if name == "cargo":
            return _cargo_alias(repo, listed, words, cwd)
        if name == "tox":
            return _tox(repo, listed, words, cwd)
        if name == "nox":
            return _nox(repo, listed, words, cwd)
        if name == "poe":
            return _poe(repo, listed, words, cwd)
        if name == "hatch":
            return _hatch(repo, listed, words, cwd)
        if name == "just":
            return _just(repo, listed, words, cwd)
        if name == "task":
            return _task(repo, listed, words, cwd)
        if name in ("pre-commit", "prek") and list(words[1:2]) == ["run"]:
            return _pre_commit(repo, listed, seg, list(words), cwd)
        if name == "mage":
            return _mage(repo, listed, words, cwd)
        if name == "docker":
            return _docker_build(repo, listed, words, cwd)
        if name == "pnpm" and (life := _pnpm_lifecycle(repo, listed, words, cwd)) is not None:
            return life
        if name in PACKAGE_MANAGERS or name in ("lerna", "lage") or name in ("node", "nodejs") and words[1:2] in (["."], ["--run"]):
            if _expr_project(shlex.join(words)):
                return None  # the projects its script runs are named by an expression: not read
            found = _package_scripts(repo, listed, words, cwd, strict=True)
            return None if found is None else [r for body, d in found for r in tracked(
                split_commands(body, pipes=False), d)]
    return None


# An in-repo Node script that only forwards its arguments to pnpm (a `scripts/pnpm-runner.mjs`): one
# process call, given `...process.argv.slice(2)`, and the program name "pnpm" in the file. ponytail: a read-only
# pattern match over the text: a second process call (RegExp `.exec(` is not one) makes it unread, so unknown
SPAWN_CALL = re.compile(r"\b(?:spawnSync|spawn|execFileSync|execFile|execSync|execaSync|execa|fork)\s*\(")
FORWARDS = re.compile(r"\.\.\.\s*process\.argv\.slice\(\s*2\s*\)")


SPAWN_PROG = re.compile(r"""\b(?:spawnSync|spawn|execFileSync|execFile|execSync|execaSync|execa|fork)\s*\(\s*"""
                        r"""(['"`][^'"`]*['"`]|[^,)]*)""")


def _dash_forward(text: str, calls: list[str], words: list[str]) -> list[str] | None:
    """The command after `--` when the script runs it (a test-areas.mjs `-- yarn vitest run`, with the
    test files it picks): it reads process.argv, and of its process calls exactly one names its program by no
    literal, every other one a literal program that runs no check (`execFileSync("git", ...)`). Else None."""
    if "--" not in words[2:] or len(words) <= words.index("--") + 1 or "process.argv" not in text:
        return None
    progs = [m[1].strip() for m in SPAWN_PROG.finditer(text)]
    literal = [(p[1:-1].split() or [""])[0] for p in progs if p[:1] and p[:1] in "'\"`"]
    if len(progs) != len(calls) or len(progs) - len(literal) != 1 or not all(p in INERT for p in literal):
        return None
    return words[words.index("--") + 1:]


def _forwarded(repo: Path, listed: set[str], words: list[str], cwd: str | None) -> list[str] | None:
    """`["pnpm", *args]` for `node <script> <args>` when the script is such a forwarder, else None (vite-plus's `vp
    run <script>` is read as pnpm's by stages())."""
    if len(words) < 2 or posixpath.basename(words[0]) not in ("node", "nodejs") or not words[1].endswith(JS_SCRIPT):
        return None
    path = _resolve(cwd, words[1])
    if path not in listed:
        return None
    lines, _ = _script(repo, path)
    text = re.sub(r"(?m)^\s*(?://|\*|/\*).*$", "", "\n".join(lines or []))
    calls = SPAWN_CALL.findall(text)
    if (after := _dash_forward(text, calls, words)) is not None:
        return after
    if len(calls) != 1 or not FORWARDS.search(text) or not re.search(r"""(['"])pnpm\1""", text):
        return None
    return ["pnpm", *words[2:]]


LIFECYCLE = ("preinstall", "install", "postinstall", "prepare")


def _pnpm_lifecycle(repo: Path, listed: set[str], words: list[str], cwd: str | None,
                    depth: int = SCRIPT_DEPTH) -> list[tuple[str, str | None]] | None:
    """The check-tool commands a plain `pnpm install` (`pnpm i`) runs through the install lifecycle scripts
    (preinstall, install, postinstall, prepare) of the workspace's packages, followed through the package scripts
    and task runners they run (`prepare` runs tsc); None for any other command. ponytail: pnpm only, and
    only the commands that run a tool the audit knows, so a lifecycle `husky` or build step adds no opaque command"""
    if not _pnpm_install(words):
        return None
    where = posixpath.normpath(cwd or ".")
    members = _members(repo, listed, where) or [where]

    def tools(runs, depth):
        out = []
        for cmd, d in runs:
            for seg in segments(cmd):
                if any(tool_at(seg, t) is not None for t in KNOWN_TOOLS):
                    out.append((seg, d))
                elif depth > 1 and (inner := task_runs(repo, listed, seg, d)) is not None:
                    out += tools(inner, depth - 1)
        return out
    return tools([(body, None if m == "." else m) for m in members
                  for n, body in _package_json(repo, in_dir(m, "package.json")).items() if n in LIFECYCLE], depth)


def _classify(repo: Path, listed: set[str], seg: str, cwd: str | None, tokens: list[str], followed: list[str],
              top: bool) -> tuple[str, list[tuple[str, str | None]]]:
    """("tool" | "followed" | "inert" | "opaque" | "reported", the commands a followed one resolves to) for a simple
    command. "reported": a task runner or script CI runs that unfollowed() or unread_scripts() already names."""
    if (steps := local_action(repo, seg)) is not None:
        return "followed", steps
    if LOCAL_WORKFLOW.fullmatch(seg) and seg[2:] in listed:
        return "followed", []
    if ACTION.fullmatch(seg):
        # docker/build-push-action builds the repo's git context even with no checkout
        bare = BARE_ACTIONS.get(seg) and not seg.startswith(("docker://", "docker/build-push-action@"))
        if seg.startswith(LINT_ACTIONS):
            return "tool", []
        return ("inert" if seg.startswith("actions/") or SETUP_ACTION.match(seg) or INERT_ACTION.match(seg) or bare
                else "followed" if seg.startswith(("pre-commit/action@", "j178/prek-action@", "astral-sh/ruff-action@",
                                                   *FLAKE8_ACTIONS))
                else "opaque"), []
    views = stages(seg)
    if not views:
        return "inert", []
    # An assignment from a command substitution of inert commands
    if (m := re.fullmatch(r"(?:(?:do|then|else)\s+)*\w+=`([^`]*)`\s*;?", seg.strip())) and all(
            _classify(repo, listed, s, cwd, tokens, followed, False)[0] == "inert" for s in segments(m[1])):
        return "inert", []
    if ".slop-dr/bin/" in seg:  # Slop Doctor's own runners; the ratchet runs the configured checks
        return "followed", ratchet_runs(repo, seg) or []
    if _expr_project(seg):
        return "opaque", []  # the projects it runs are named by an expression the audit cannot expand
    if (path := script_path(seg)) and (p := _resolve(cwd, path)) and _in_repo_script(repo, path, p):
        lines, _ = _script(repo, p)
        if lines is None and _shebang_harmless(repo, listed, p):
            return "inert", []
        return ("followed", _script_runs(repo, p, cwd, 1)) if lines is not None else (
            ("reported", []) if top else ("opaque", []))
    # wrappers first, even when a stack adapter credits them as a token: what they resolve to is read too
    for words, _ in views:
        if fwd := _forwarded(repo, listed, words, cwd):
            return _classify(repo, listed, shlex.join(fwd), cwd, tokens, followed, top)
        if (wrapped := _py_wrapper(repo, listed, list(words), cwd)) is not None:
            return "followed", wrapped
        first = posixpath.basename(words[0])
        if first == "mise" and words[1:2] and words[1] in MISE_BUILTINS - {"exec", "x", "tasks", "watch", "w"}:
            return "inert", []  # mise installing or configuring tools
        if first in ("mise", "tox", "nox", "lerna", "poe", "hatch", "just", "task", "mage", "cargo", "lage") and (inner := task_runs(repo, listed, shlex.join(words), cwd)) is not None:
            return "followed", inner
        if first == "tox":  # an env named by an expression (`-e ${{ matrix.tox }}`) or a config it cannot read
            return "opaque", []
        if first in ("pre-commit", "prek") and (inner := _pre_commit(repo, listed, seg, list(words), cwd)) is not None:
            return "followed", inner
        if first in ("pre-commit", "prek", "tox", "nox"):
            return "followed", []
        if (m := RUNNER.match(" ".join(words))) and m[1] == "make":
            found = _make_file(repo, listed, " ".join(words)[m.end():], cwd)
            if found:
                return "followed", _make_runs(repo, *found)
            return ("reported" if top else "opaque"), []
        if m and (m[1] == "turbo" and TURBO_DRY.search(seg) or _nx_inert(" ".join(words), m)):
            return "inert", []  # prints the task graph, runs no task
        if m:
            return ("followed" if any(runs_token(seg, r) for r in followed) else
                    "reported" if top else "opaque"), []
        if first in PACKAGE_MANAGERS and any("$" in f for f in _pm_filters(words)):
            return "opaque", []  # the packages it runs in are named by an expression the audit cannot expand
        if scripts := _package_scripts(repo, listed, words, cwd):
            return "followed", scripts
        # [] (`pnpm <name>` with no such script): it runs the binary, read below like any command
    if any(_tool_at(seg, t) is not None for t in tokens + KNOWN_TOOLS + GO_STACK_TOOLS):
        return "tool", []
    # a known tool behind xargs (`xargs -L1 golint`) is that tool, not an unread command; it earns no credit
    past = _past_xargs(list(views[0][0]))
    if len(past) < len(views[0][0]) and past and any(
            _tool_at(shlex.join(past), t) is not None for t in tokens + KNOWN_TOOLS + GO_STACK_TOOLS):
        return "tool", []
    if any(via != "cargo" and _inert(words) for words, via in views):
        return "inert", []
    if any(via == "python" and words[0] == "build" or _bundles(repo, listed, words, cwd)
           or _next_build(repo, listed, words, cwd) == (False, False) or _no_check(words)
           or _tsup(repo, listed, words, cwd) is not None
           or _harmless(repo, listed, seg, words, cwd) for words, via in views):
        return "inert", []
    return "opaque", []


# a Vite plugin that runs a type checker or linter during the build (vite-plugin-checker, vite-plugin-eslint)
VITE_CHECKER = re.compile(r"vite-plugin-(?:checker|eslint|tsc|typescript|dts)|(?:checker|eslint|tsc)[\w-]*vite")


def _bundles(repo: Path, listed: set[str], words: list[str], cwd: str | None) -> bool:
    """`vite build` (also by its bin script), `astro build` and `react-router build`, which build with Vite
    and type-check nothing (`astro check` does): Vite bundles with esbuild, which strips types and lints nothing,
    unless a package.json at or above where it runs lists a checker plugin."""
    words = [w for w in words if not w.startswith("-")]
    if words and posixpath.basename(words[0]) in ("node", "nodejs"):
        words = words[1:]
    if cwd and "$" in cwd or len(words) < 2 or words[1] != "build" or re.sub(r"\.[cm]?js$", "", posixpath.basename(words[0])) not in ("vite", "astro", "react-router"):
        return False
    for d in ancestors(posixpath.normpath(cwd or ".")):
        pkg = _pkg(repo, in_dir(d, "package.json")) if in_dir(d, "package.json") in listed else {}
        if any(isinstance(t := pkg.get(k), dict) and any(VITE_CHECKER.search(n) for n in t)
               for k in ("dependencies", "devDependencies")):
            return False
    return True


NEXT_CONFIGS = ("next.config.js", "next.config.mjs", "next.config.cjs", "next.config.ts", "next.config.mts")


def _next_build(repo: Path, listed: set[str], words: list[str], cwd: str | None) -> tuple[bool, bool] | None:
    """(whether it type-checks, whether it lints) for `next build [dir]`, else None. The project's next.config
    turns the type check off with `typescript: { ignoreBuildErrors: true }` and the lint with `eslint:
    { ignoreDuringBuilds: true }`; Next 16 and later lint nothing during the build. Unknown is checked."""
    args = [w for w in words[1:] if not w.startswith("-")]
    if not words or posixpath.basename(words[0]) != "next" or args[:1] != ["build"]:
        return None
    d = posixpath.normpath(posixpath.join(cwd or ".", *args[1:2]))
    conf = next((p for p in (in_dir(d, n) for n in NEXT_CONFIGS) if p in listed), None)
    lines, _ = _script(repo, conf) if conf and "$" not in d else (None, "")
    if lines is None:
        return True, True
    # ponytail: a regex over the config text without comments, not an evaluation of it
    text = re.sub(r"/\*.*?\*/|//[^\n]*", "", "\n".join(lines), flags=re.DOTALL)
    version = next((v for a in ancestors(d) if in_dir(a, "package.json") in listed
                    for k in ("dependencies", "devDependencies")
                    if isinstance(deps := _pkg(repo, in_dir(a, "package.json")).get(k), dict)
                    and isinstance(v := deps.get("next"), str)), "")
    major = re.search(r"\d+", version)
    lints = not (major and int(major[0]) >= 16) and not re.search(r"\bignoreDuringBuilds\s*:\s*true\b", text)
    return not re.search(r"\bignoreBuildErrors\s*:\s*true\b", text), lints


TSUP_EXTS = (".ts", ".mts", ".cts", ".js", ".mjs", ".cjs", ".json")


# a helper that runs tsc on a project (`spawn(node, [tscBin, '-p', 'tsconfig.build.json'])`, `execSync('tsc -p x')`)
# and fails when it fails (a non-zero exit code checked, or a sync exec that throws)
TSC_SPAWN = re.compile(r"""\btsc(?:Bin|Path)?\b['"]?\s*,\s*['"](?:-p|--project)['"]|['"`][^'"`]*\btsc\s+(?:-p|--project)\b""")
TSC_FAILS = re.compile(r"""code\s*!==?\s*0|\breject\s*\(|\bexecSync\s*\(|\bexecFileSync\s*\(|\bstatus\s*!==?\s*0""")


def _on_success_tsc(repo: Path, listed: set[str], text: str, d: str) -> bool:
    """A tsup/tsdown `onSuccess` hook runs tsc on the package and fails the build on a type
    error: a string command running tsc, or a call of a function imported from the repo (a relative module or a
    workspace package) whose source spawns `tsc -p` and fails when it fails. ponytail: a regex over the texts"""
    found = re.search(r"\bonSuccess\s*:\s*", text)
    if not found:
        return False
    key = (str(repo), d, text, len(listed))
    if key not in _ON_SUCCESS:
        _ON_SUCCESS[key] = _on_success_reads(repo, listed, text, d, found)
    return _ON_SUCCESS[key]


_ON_SUCCESS: dict = {}


def _on_success_reads(repo: Path, listed: set[str], text: str, d: str, found: re.Match) -> bool:
    if m :=re.compile(r"""(['"`])([^'"`]*)\1""").match(text, found.end()):
        return any(tool_at(seg, "tsc") is not None for seg in segments(m[2]))
    body = text[found.end():]
    for names, spec in re.findall(r"""\bimport\s*\{([^}]*)\}\s*from\s*['"]([^'"]+)['"]""", text):
        called = [n.split(" as ")[-1].strip() for n in names.split(",") if n.strip()]
        if not any(re.search(rf"\b{re.escape(n)}\s*\(", body) for n in called):
            continue
        if spec.startswith("."):
            base = posixpath.normpath(posixpath.join(d, spec))
            srcs = [f for f in listed if f == base or posixpath.splitext(f)[0] == base]
        else:
            name = "/".join(spec.split("/")[:2 if spec.startswith("@") else 1])
            pkgs = [posixpath.dirname(f) or "." for f in listed if posixpath.basename(f) == "package.json"
                    and "node_modules/" not in f and _pkg(repo, f).get("name") == name]
            # the module the specifier names: package.json `exports` for "." or the subpath, else `main`
            # (`@internal/types-builder/embed-types` is not the entry that runs tsc)
            srcs = []
            for p in pkgs[:1]:
                data = _pkg(repo, in_dir(p, "package.json"))
                sub = "." + spec[len(name):] if spec != name else "."
                entry = data.get("exports", {}).get(sub) if isinstance(data.get("exports"), dict) else None
                if entry is None and sub == ".":
                    entry = data.get("exports") if isinstance(data.get("exports"), str) else data.get("main")
                while isinstance(entry, dict):
                    entry = next((v for k, v in entry.items() if k in ("import", "default", "require", "node")), None)
                if isinstance(entry, str):
                    srcs.append(posixpath.normpath(posixpath.join(p, entry)))
        for f in srcs[:50]:
            src = "\n".join(_script(repo, f)[0] or [])
            if TSC_SPAWN.search(src) and TSC_FAILS.search(src):
                return True
    return False


def _tsup(repo: Path, listed: set[str], words: list[str], cwd: str | None) -> tuple[str, list[str]] | None:
    """What a `tsup` or `tsdown` build type-checks, from its flags and its config in the directory where it runs:
    ("full", []) with `--dts` or `dts: true` (its declaration build type-checks what the entries reach), ("partial",
    the entries left out) when `dts.entry` names fewer entries than `entry`, ("none", []) with no dts (esbuild strips
    the types). None for any other command, and when the config cannot be read, is an array, runs hooks or plugins
    (`onSuccess`, `plugins`), or is a tsdown config without `dts` (tsdown turns it on from package.json)."""
    name = posixpath.basename(words[0]) if words else ""
    # `tsup-node` is tsup with Node's built-ins and dependencies kept external: the same build, the same tsup.config
    name = "tsup" if name == "tsup-node" else name
    if name not in ("tsup", "tsdown") or (cwd and "$" in cwd) or any(w.startswith("--onSuccess") for w in words):
        return None
    if any(w in ("--dts", "--dts-only", "-d") or w.startswith("--dts=") for w in words[1:]):
        return "full", []
    d = posixpath.normpath(cwd or ".")
    conf = next((p for p in (in_dir(d, f"{name}.config{e}") for e in TSUP_EXTS) if p in listed), None)
    lines, _ = _script(repo, conf) if conf else (None, "")
    if lines is None:
        return None
    # ponytail: a regex over the config text without comments, not an evaluation of it
    text = re.sub(r"/\*.*?\*/|//[^\n]*", "", "\n".join(lines), flags=re.DOTALL)
    if _on_success_tsc(repo, listed, text, d):
        return "full", []
    if re.search(r"\b(?:onSuccess|plugins|esbuildPlugins)\b|defineConfig\(\s*\[|export\s+default\s*\[", text) or len(
            re.findall(r"\bdts\s*:", text)) > 1:
        return None
    if re.search(r"\bdts\s*:\s*true\b", text):
        return "full", []
    if not (m := re.search(r"\bdts\s*:\s*\{", text)):
        return None if name == "tsdown" or re.search(r"\bdts\s*:", text) else ("none", [])
    depth, i = 1, m.end()
    while i < len(text) and depth:
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        i += 1
    inner, outer = text[m.end():i], text[:m.start()] + text[i:]
    quoted = r"""['"`]([^'"`]+)['"`]"""

    def entries(t: str) -> list[str] | None:
        e = re.search(r"\bentry\s*:\s*([\[{][^\]}]*[\]}])", t)
        return [p for p in re.findall(quoted, e[1]) if "/" in p or "." in p] if e else None
    dts, top = entries(inner), entries(outer)
    if dts is None:
        return "full", []
    if top is None:
        return None
    left = [e for e in top if e not in dts]
    return ("partial", left) if left else ("full", [])


def _pm_target(repo: Path, listed: set[str], seg: str, cwd: str | None) -> str | None:
    """Where a package manager command runs when it names one workspace package (`yarn workspace <name> ...`,
    `pnpm --filter <name> ...`, `npm -w <name> ...`) or a directory (`pnpm -C <dir> ...`): that package's directory,
    so a command the audit cannot read there reaches only that package (`yarn workspace
    @app/prisma deploy` is no unknown for the web app). cwd for any other command, or a name not found."""
    views = [w for w, _ in stages(seg)]
    views += [f for w in views[:1] if (f := _forwarded(repo, listed, w, cwd))]  # what a forwarding script runs
    words = next((w for w in views if posixpath.basename(w[0]) in PACKAGE_MANAGERS), None)
    if not words or "$" in (cwd or ""):
        return cwd
    pm, here, target = posixpath.basename(words[0]), posixpath.normpath(cwd or "."), None
    if len(words) > 2 and (pm == "yarn" and words[1] == "workspace" or words[1] in ("--filter", "-F") and pm == "pnpm"
                           or words[1] in ("-w", "--workspace") and pm == "npm"):
        target = ("name", words[2])
    elif len(words) > 2 and words[1] in ("-C", "--dir") and pm == "pnpm":
        target = ("dir", words[2])
    if target is None or "$" in target[1] or any(c in target[1] for c in "*{!.^") and target[0] == "name":
        return cwd
    if target[0] == "dir":
        d = posixpath.normpath(posixpath.join(here, target[1]))
        return cwd if d.startswith("..") else d
    dirs = list(_package_dirs(listed) if isinstance(listed, frozenset) else _package_dirs.__wrapped__(listed))
    hits = [d for d in dirs if _pkg(repo, in_dir(d, "package.json")).get("name") == target[1]]
    return hits[0] if len(hits) == 1 else cwd


def _could_reach(cwd: str | None, owned: list[str] | None, dirs: set[str]) -> bool:
    """A command run in cwd could reach an owned file: cwd is the root, not known, or holds one of them. A
    directory the repo does not have holds another checkout."""
    if not cwd or owned is None:
        return True
    if "$" in cwd:
        return cwd == LOST or any(_under(f, k) for k in [known_dir(cwd)] for f in owned)
    d = posixpath.normpath(cwd)
    return d == "." or d in dirs and any(_under(f, d) for f in owned)


# Go linter actions the Go stack reads: for any component a known tool, never a command that may run its tests
LINT_ACTIONS = ("golangci/golangci-lint-action@", "dominikh/staticcheck-action@")
