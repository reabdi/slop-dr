"""Read the scripts a CI command runs: their paths, their text, the working directory they leave behind."""
import posixpath
import re
import shlex
from functools import cache
from pathlib import Path

from slopdr.adapters.core import _per_list
from slopdr.adapters.shell import BUILD_WRAPPERS, _launched, _unassigned, segments

SCRIPT_DEPTH = 5  # CI -> make -> package script -> workspace scripts -> the tool
SCRIPT_LINES = 2000
WORKSPACE = re.compile(r"\$\{\{\s*github\.workspace\s*\}\}/|\$\{?GITHUB_WORKSPACE\}?/")
ROOT = "@root@/"  # stands for the checkout's root (GITHUB_WORKSPACE) while a command is split
SCRIPT_DIR = re.compile(r"""\$\(\s*dirname\s+"?\$\{?(?:0|BASH_SOURCE(?:\[0\])?)\}?"?\s*\)|`dirname\s+"?\$\{?0\}?"?`""")


@cache
def script_path(cmd: str) -> str | None:
    """The in-repo script a CI command runs (`bash x.sh`, `sh x.sh`, `./x.sh`, `scripts/x.sh`), as written (with a
    leading `/` when it is under $GITHUB_WORKSPACE: the repo root), or None. A shell given a command string (-c) or
    stdin (-s, no file) runs no script file."""
    try:  # leading assignments go first, read as the shell does (`X=$(shell a && b) ./x.sh`, from make)
        words = shlex.split(WORKSPACE.sub(ROOT, _unassigned(cmd)))
    except ValueError:
        return None
    while words and re.fullmatch(r"\w+=.*", words[0]):
        words = words[1:]
    if not words:
        return None
    # a launcher, then a shell, then the script (`uv run bash x.sh`, `poetry run sh x`, `npx bash x.sh`)
    launched = _launched(words)
    while launched and launched[0] and launched[0][0] not in ("bash", "sh") and (nxt := _launched(launched[0])):
        launched = nxt  # the innermost launched command (`docker exec app ./x.sh`: ./x.sh)
    if launched and launched[0]:
        words = launched[0]
    if words[0] in ("bash", "sh"):
        rest = words[1:]
        while rest and rest[0][:1] in "-+" and rest[0] not in ("-", "--"):
            flag = rest.pop(0)
            if not flag.startswith("--") and ("c" in flag or "s" in flag):
                return None
            if flag in ("-o", "+o", "-O", "+O") and rest:
                rest.pop(0)
        path = rest[0] if rest else None
    else:
        # run by path: a .sh file, or a file with no extension (the shell runs it unless its shebang names another
        # program; _script checks that)
        path = words[0] if "/" in words[0] and (words[0].endswith(".sh") or "." not in posixpath.basename(
            words[0])) else None
    if not path or path.startswith(("/", "~")) or any(c in path for c in "$<>(|`"):
        return None
    if posixpath.basename(path) in BUILD_WRAPPERS:
        return None  # the Gradle or Maven wrapper is the build tool, not a script to read
    return "/" + path[len(ROOT):] if path.startswith(ROOT) else path


def _in_repo_script(repo: Path, path: str, resolved: str) -> bool:
    """A .sh path is a script (missing or not, so a missing one is reported); a path with no extension is one only
    when that file is in the repo: `.venv/bin/pip` is a program, not a script to follow."""
    return path.endswith(".sh") or (Path(repo) / resolved).is_file()


# A shebang a shell reads: sh, bash, dash, zsh, ksh, directly or through env.
SHELL_SHEBANG = re.compile(r"#!\s*\S*?(?:/|env\s+(?:-\S+\s+)*)(?:ba|da|z|k)?sh\b")
# Script text by (path, mtime, size): the audit follows the same scripts for every component.
_SCRIPTS: dict[tuple, str | None] = {}


def _script(repo: Path, path: str, shell: bool = True) -> tuple[list[str] | None, str]:
    """A script's lines, or None and why it cannot be read (shell: a shebang naming no shell is a reason)."""
    p = Path(repo) / path
    try:
        stat = p.stat()
        key = (str(p), stat.st_mtime_ns, stat.st_size)
        if key not in _SCRIPTS:
            if len(_SCRIPTS) > 1 << 14:  # 512 thrashed on a repo of 800 package.json files
                _SCRIPTS.clear()
            _SCRIPTS[key] = p.read_bytes().decode("utf-8-sig", "replace") if p.is_file() else None
        text = _SCRIPTS[key]
    except OSError:
        text = None
    if text is None:
        return None, "missing"
    if "\0" in text:
        return None, "binary"
    lines = text.splitlines()
    if shell and not path.endswith((".sh", ".bash")) and lines and lines[0].startswith("#!") \
            and not SHELL_SHEBANG.match(lines[0]):
        return None, "not a shell script"
    if len(lines) > SCRIPT_LINES:
        return None, f"over {SCRIPT_LINES} lines"
    return lines, ""


def _resolve(cwd: str | None, path: str) -> str | None:
    """A path relative to cwd (or, with a leading `/`, to the repo root) as a repo-relative path, or None when it
    leaves the repo or cwd is not known."""
    if path.startswith("/"):
        cwd, path = None, path.lstrip("/")
    elif cwd and "$" in cwd:
        return None
    p = posixpath.normpath(posixpath.join(cwd or ".", path))
    return None if p == ".." or p.startswith("../") else p


# The working directory after `cd "$VAR"` when the audit cannot tell what the script set VAR to: a command run
# there is credited to no component by path (known_dir), and makes the in-CI checks it could decide unknown
# (opaque_commands). Any other directory the audit cannot read (UNSCOPED after `cd ~` or `cd ${{ matrix.x }}`, a
# `packages/${{ matrix.x }}` working directory) is read unscoped. Both hold a `$`, which every reader of a working
# directory takes as "not known".
LOST = "$"
UNSCOPED = "$?"
LOST_NOTE = "run after a `cd` into a shell variable the audit cannot resolve, so it cannot tell which component it reaches"
# a whole-command shell assignment (`DIR="$ROOT/server"`, `export DIR=server`): one word, no command after it
ASSIGNMENT = re.compile(r"""(?:(?:export|readonly|local|declare)\s+(?:-\w+\s+)*)?([A-Za-z_]\w*)="""
                        r"""((?:"[^"]*"|'[^']*'|\$\((?:[^()]|\([^()]*\))*\)|`[^`]*`|[^\s"'`])*)""")
CD_PWD = re.compile(r"""\$\(\s*cd\s+"?([^"\s)]+)"?\s*&&\s*pwd(?:\s+-P)?\s*\)""")  # `$(cd <dir> && pwd)`: that directory
REPO_TOP = re.compile(r"\$\(\s*git\s+rev-parse\s+--show-toplevel\s*\)|`git\s+rev-parse\s+--show-toplevel`")
PWD = re.compile(r"\$\(\s*pwd\s*\)|`pwd`|\$\{?PWD\}?(?!\w)")
WORKSPACE_BARE = re.compile(r"\$\{\{\s*github\.workspace\s*\}\}|\$\{?GITHUB_WORKSPACE\}?(?!\w)")
VAR_REF = re.compile(r"\$(?:\{([A-Za-z_]\w*)\}|([A-Za-z_]\w*))")


def _shell_value(text: str, here: str, cwd: str | None, values: dict[str, str | None]) -> str:
    """A shell word with what the audit can resolve filled in: the script's directory, the checkout's root (both
    anchored at "/"), the working directory when known, and the variables the same script set to a path it could
    resolve. What it cannot resolve keeps its `$`."""
    text = SCRIPT_DIR.sub("/" + here, WORKSPACE.sub("/", text))
    text = REPO_TOP.sub("/", WORKSPACE_BARE.sub("/", text))
    if cwd is None or "$" not in cwd:
        at = "/" + posixpath.normpath(cwd or ".").lstrip("/")
        text = PWD.sub(lambda m: "/" if at == "/." else at, text)
    text = VAR_REF.sub(lambda m: v if (v := values.get(m[1] or m[2])) is not None else m[0], text)
    text = CD_PWD.sub(lambda m: m[1], text).replace('"', "")
    return re.sub(r"/{2,}", "/", text) if text.startswith("/") else text


def tracked(cmds: list[str], cwd: str | None, here: str = ".",
            env: dict[str, str] | None = None) -> list[tuple[str, str | None]]:
    """(command, working directory, None for the repo root) of each command one shell runs in order, starting in
    cwd: a `cd` or `pushd` moves the directory for the commands after it (`$(dirname "$0")` is here, the script's
    directory; `$GITHUB_WORKSPACE` is the repo root). `cd "$DIR"` goes where the same script
    set DIR, when that is a path the audit can resolve (a literal, the script's directory, the checkout's root from
    `git rev-parse --show-toplevel`, `$(pwd)`, another such variable), or where the step's `env` (env) sets it.
    ponytail: a variable set twice to different values (the branches of an `if`) is not resolved; nor one with a
    `${VAR:-default}` the environment may set."""
    out, stack = [], []
    values = {k: v if v and "$" not in v and "`" not in v else None for k, v in (env or {}).items()}
    for cmd in cmds:
        cmd = cmd.strip()
        if m := ASSIGNMENT.fullmatch(cmd):
            raw = m[2]
            value = None if "'" in raw else _shell_value(raw, here, cwd, values)
            value = None if value is None or "$" in value or "`" in value or not value else value
            values[m[1]] = value if values.get(m[1], value) == value else None
        if cmd == "popd":
            cwd = stack.pop() if stack else cwd
        elif m := re.fullmatch(r"(?:cd|pushd)(?:\s+(.*))?", cmd):
            if cmd.startswith("pushd"):
                stack.append(cwd)
            # the script's directory is anchored at the repo root ("/"), so joining it drops the old cwd
            target = _shell_value((m[1] or "").strip(), here, cwd, values).strip("'")
            # ponytail: a cd the audit cannot resolve (~, -, a `${{ }}` expression) leaves the directory unknown,
            # read unscoped; one into a shell variable it cannot resolve leaves it LOST: credited to nobody
            # `cd packages/${{ matrix.package }}`: the directory below the known part is unknown ("packages/$...")
            # a `..` after an unknown segment may climb anywhere; one before it is read (`cd ../app-${{ x }}`)
            parts = target.split("/")
            unsure = ".." in parts[next((i for i, p in enumerate(parts) if "$" in p), len(parts)):]
            lost = VAR_REF.match(target) is not None or cwd == LOST and not target.startswith("/")
            cwd = LOST if lost else UNSCOPED if not target or target[0] in "~-$" or unsure or (
                "$" in (cwd or "") and not target.startswith("/")) else (
                posixpath.normpath(posixpath.join(cwd or ".", target)).lstrip("/") or ".")
        elif cmd and not _outside(cwd):  # a command run outside the checkout (a scaffolded app) reaches nothing here
            out.append((cmd, None if cwd in (".", None) else cwd))
    return out


def _outside(cwd: str | None) -> bool:
    return bool(cwd) and (known_dir(cwd) == ".." or known_dir(cwd).startswith("../"))


# Per file list (an audit passes the same list for every component; kept alive with it so its id is not reused):
# the list as a set; and the repo and the (simple command, working directory) task-runner runs follow_scripts read
# through, for the checks that are handed only the file list. ponytail: identity-keyed side table, not a parameter,
# because audit.py and the stack adapters call those checks with a fixed signature
_LISTED: dict[int, tuple[list[str], frozenset[str]]] = {}
_EXPANDED: dict[int, tuple[list[str], dict]] = {}
_KNOWN: dict[int, tuple[list[str], dict]] = {}


def _listed(files: list[str]) -> frozenset[str]:
    return _per_list(_LISTED, files, frozenset)


_DIRS: dict[int, tuple[list[str], frozenset[str]]] = {}


def _dirs(files: list[str]) -> frozenset[str]:
    """Every directory above a listed file (not "."), once per file list: each component asks."""
    return _per_list(_DIRS, files, lambda: frozenset(f.rsplit("/", n)[0] for f in files
                                                     for n in range(1, f.count("/") + 1)))


def _read_through(cmd: str, cwd: str | None, files: list[str]) -> bool:
    """CI's command is a task runner the audit read through: what it runs is judged, not the runner itself."""
    hit = _EXPANDED.get(id(files))
    through = hit[1].get("through", set()) if hit is not None and hit[0] is files else set()
    return any((seg, cwd) in through for seg in segments(cmd))


def _repo_of(files: list[str]) -> Path | None:
    hit = _EXPANDED.get(id(files))
    return hit[1].get("repo") if hit is not None and hit[0] is files else None


def known_dir(cwd: str) -> str:
    """The part of a working directory before its first segment the audit cannot read (`packages` of
    `packages/${{ matrix.package }}`), "." when there is none: a run there reaches only files under it."""
    if cwd == LOST:  # no file is under it
        return LOST
    parts = cwd.split("/")
    return "/".join(parts[:next(i for i, p in enumerate(parts + ["$"]) if "$" in p)]) or "."


def unread_dir(cwd: str | None) -> bool:
    """A working directory the audit cannot place at all (`${{ matrix.recipe.dir }}` from a matrix built at run
    time, a `cd ~`): read unscoped it reaches every folder, but it is one folder, often another component's (the
    checkout's root, `$GITHUB_WORKSPACE`, is read). LOST is not this: a run there is credited to nobody already."""
    if not cwd or cwd == LOST or "$" not in cwd:
        return False
    rest = WORKSPACE_BARE.sub("", cwd, count=1).lstrip("/") if WORKSPACE_BARE.match(cwd) else cwd
    return bool(rest) and known_dir(rest) == "."
