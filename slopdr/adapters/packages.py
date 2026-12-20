"""package.json scripts and workspace members."""
import fnmatch
import json
import posixpath
import re
import shlex
from functools import cache
from pathlib import Path

from slopdr.adapters.core import ancestors, in_dir
from slopdr.adapters.github import github_glob
from slopdr.adapters.reach import _under
from slopdr.adapters.scripts import ROOT, _script
from slopdr.adapters.shell import BIN_RUNNERS, PACKAGE_MANAGERS

NPM_SCRIPTS = {"test": "test", "t": "test", "tst": "test", "start": "start", "stop": "stop", "restart": "restart"}
# pnpm and yarn commands that are no package script (else `pnpm <name>` runs the script <name>)
PM_BUILTINS = {"install", "i", "add", "remove", "rm", "update", "up", "upgrade", "exec", "dlx", "publish", "pack",
               "store", "audit", "outdated", "list", "ls", "why", "link", "unlink", "import", "rebuild", "prune",
               "fetch", "config", "setup", "env", "deploy", "create", "init", "patch", "version", "licenses", "node",
               "info", "cache", "dedupe", "set", "bin", "global", "help", "login", "logout", "npm", "plugin", "tag",
               "constraints", "explain", "unplug", "workspaces", "workspace", "ci", "self-update"}


def _pkg(repo: Path, path: str) -> dict:
    """A package.json (or lerna.json), {} when it cannot be read."""
    lines, _ = _script(repo, path)
    return _json_dict("\n".join(lines or []))


@cache
def _json_dict(text: str) -> dict:
    """The JSON object text holds, {} when it holds none; shared, so callers only read it."""
    try:
        data = json.loads(text)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _package_json(repo: Path, path: str) -> dict:
    found = _pkg(repo, path).get("scripts")
    return {n: b for n, b in found.items() if isinstance(b, str)} if isinstance(found, dict) else {}


def _workspace_globs(repo: Path, listed: set[str], d: str, lerna: bool = False) -> list[str] | None:
    """The workspace member globs declared in directory d (for lerna, lerna.json `packages` first), from
    package.json `workspaces` and pnpm-workspace.yaml `packages:` together (pnpm reads only the yaml, npm and yarn
    only package.json; remix has both); None when d declares no workspace."""
    if lerna and in_dir(d, "lerna.json") in listed:
        found = _pkg(repo, in_dir(d, "lerna.json")).get("packages")
        if isinstance(found, list):
            return [g for g in found if isinstance(g, str)]
    globs = None
    if in_dir(d, "package.json") in listed:
        found = _pkg(repo, in_dir(d, "package.json")).get("workspaces")
        found = found.get("packages") if isinstance(found, dict) else found
        if isinstance(found, list):
            globs = [g for g in found if isinstance(g, str)]
    if in_dir(d, "pnpm-workspace.yaml") in listed:
        lines, _ = _script(repo, in_dir(d, "pnpm-workspace.yaml"))
        globs, inside = globs or [], False
        for line in lines or []:
            if line[:1] not in ("", " ", "\t", "#"):
                inside = re.match(r"packages:\s*(#.*)?$", line) is not None
            elif inside and (m := re.match(r"""\s+-\s*['"]?([^'"#]+?)['"]?\s*(#.*)?$""", line)):
                globs.append(m[1])
    if globs is not None:
        return globs
    if lerna and in_dir(d, "lerna.json") in listed:
        return ["packages/*"]  # lerna's default
    return None


def _members(repo: Path, listed: set[str], where: str, lerna: bool = False) -> list[str] | None:
    """The directories of the workspace members at or below where (the workspace root included), from the nearest
    directory at or above it that declares a workspace; None when none does."""
    if isinstance(listed, frozenset):  # the audit's file list (follow_scripts): read once per directory
        found = _members_of(repo, listed, where, lerna)
        return None if found is None else list(found)
    return _members_uncached(repo, listed, where, lerna)


@cache
def _members_of(repo: Path, listed: frozenset[str], where: str, lerna: bool) -> tuple[str, ...] | None:
    found = _members_uncached(repo, listed, where, lerna)
    return None if found is None else tuple(found)


def _members_uncached(repo: Path, listed: set[str], where: str, lerna: bool) -> list[str] | None:
    for root in ancestors(where):
        globs = _workspace_globs(repo, listed, root, lerna)
        if globs is None:
            continue
        found = [root]
        for f in sorted(f for f in listed if f == "package.json" or f.endswith("/package.json")):
            d = posixpath.dirname(f) or "."
            if posixpath.basename(f) != "package.json" or "node_modules/" in f or d == root or not _under(d, root):
                continue
            rel = d if root == "." else d[len(root) + 1:]
            hit = False
            for g in globs:  # a later `!glob` excludes again
                g = g.strip().removeprefix("./").rstrip("/")
                if g.startswith("!"):
                    hit = hit and not github_glob(g[1:].removeprefix("./"), rel)
                elif github_glob(g, rel):
                    hit = True
            if hit:
                found.append(d)
        return [d for d in found if _under(d, posixpath.normpath(where))]
    return None


def _selected_members(repo: Path, members: list[str], include: list[str], exclude: list[str],
                      where: str = ".") -> list[str]:
    """The members whose package name or directory (`./dir`, `{dir}`, from where) an include pattern matches (all
    when there is none) and no exclude pattern does: fnmatch globs, pnpm's `...` and `^` dependency marks dropped."""
    def hit(d: str, pattern: str) -> bool:
        pattern = pattern.replace("...", "").strip("^")
        if pattern.startswith(("./", "{", "../")) or pattern == ".":
            return fnmatch.fnmatch(d, posixpath.normpath(posixpath.join(where, pattern.strip("{}"))))
        name = _pkg(repo, in_dir(d, "package.json")).get("name")
        return isinstance(name, str) and fnmatch.fnmatch(name, pattern)
    return [d for d in members if (not include or any(hit(d, p) for p in include))
            and not any(hit(d, p) for p in exclude)]


def _package_json_name(repo: Path, listed: set[str], cwd: str | None) -> str | None:
    """The name in the package.json of the directory a command runs in."""
    pkg = in_dir(posixpath.normpath(cwd or "."), "package.json")
    return _pkg(repo, pkg).get("name") if pkg in listed and "$" not in pkg else None


@cache
def _package_dirs(listed: frozenset[str]) -> tuple[str, ...]:
    """The directories holding a package.json, outside node_modules, sorted."""
    return tuple(sorted(posixpath.dirname(f) or "." for f in listed
                        if posixpath.basename(f) == "package.json" and "node_modules/" not in f))


def _pre_post(repo: Path, listed: set[str], pm: str, d: str) -> bool:
    """The package manager runs `pre<name>` and `post<name>` around a script (`prebuild: tsc`):
    yarn classic (a v1 yarn.lock or `packageManager: yarn@1`, and no .yarnrc.yml: Berry runs none), pnpm only with
    `enable-pre-post-scripts=true` in an .npmrc. ponytail: read at the nearest file going up from d"""
    up = ancestors(d)
    if pm == "pnpm":
        npmrc = next((f for a in up if (f := in_dir(a, ".npmrc")) in listed), None)
        return bool(npmrc) and re.search(r"(?m)^\s*enable-pre-post-scripts\s*=\s*true\b",
                                         "\n".join(_script(repo, npmrc)[0] or [])) is not None
    if pm != "yarn" or any(in_dir(a, ".yarnrc.yml") in listed for a in up):
        return False
    manager = next((m for a in up if in_dir(a, "package.json") in listed
                    and isinstance(m := _pkg(repo, in_dir(a, "package.json")).get("packageManager"), str)), None)
    if manager is not None:
        return manager.startswith("yarn@1.")
    lock = next((f for a in up if (f := in_dir(a, "yarn.lock")) in listed), None)
    return bool(lock) and "# yarn lockfile v1" in "\n".join((_script(repo, lock)[0] or [])[:5])


_PACKAGE_SCRIPTS: dict[tuple, tuple[frozenset, list | None]] = {}


def _package_scripts(repo: Path, listed: set[str], words: list[str], cwd: str | None,
                     strict: bool = False) -> list[tuple[str, str | None]] | None:
    """_package_scripts_, kept per audit file list (each component's CI commands fan out over every
    workspace package's package.json again); only for the audit's shared frozenset, by its identity."""
    if not isinstance(listed, frozenset):
        return _package_scripts_(repo, listed, words, cwd, strict)
    key = (str(repo), id(listed), tuple(words), cwd, strict)
    hit = _PACKAGE_SCRIPTS.get(key)
    if hit is None or hit[0] is not listed:
        if len(_PACKAGE_SCRIPTS) > 1 << 14:
            _PACKAGE_SCRIPTS.clear()
        hit = _PACKAGE_SCRIPTS[key] = (listed, _package_scripts_(repo, listed, words, cwd, strict))
    return None if hit[1] is None else list(hit[1])


def _package_scripts_(repo: Path, listed: set[str], words: list[str], cwd: str | None,
                      strict: bool = False) -> list[tuple[str, str | None]] | None:
    """The (body, package directory) of each package.json script a package manager command runs (with npm's and
    nub's pre and post scripts; a recursive or filtered run, every package's), [] when `pnpm <name>` names no script
    (it then runs a binary), or None when the command runs no package script. strict reads the command as it runs:
    a script only from the working directory's package.json, a fan-out (`-r`, `--workspaces`, `yarn workspaces
    foreach`, `lerna run`, a filter) only in the workspace members it selects, and None when the audit cannot tell
    which those are."""
    if posixpath.basename(words[0]) in ("node", "nodejs") and words[1:2] == ["."] and _package_json_name(
            repo, listed, cwd) == "npm":
        words = ["npm", *words[2:]]  # npm's own repository runs itself: `node . test` is `npm test`
    elif posixpath.basename(words[0]) in ("node", "nodejs") and words[1:2] == ["--run"]:
        words = ["pnpm", "run", *words[2:]]  # Node 22's script runner: no pre and post scripts
    pm, args, where, every, rest, i = posixpath.basename(words[0]), words[1:], cwd or ".", False, [], 0
    include, exclude, lerna, extra = [], [], pm == "lerna", []
    if pm == "lage":
        # lage runs each task named (`lage typecheck`) as the package.json script of every workspace
        # package that has it, like a recursive run; its pipeline (lage.config.js) only orders them.
        # ponytail: `--to`/`--scope` narrowing is not read: every package that has the script counts
        tasks = [w for w in args[1 if args[:1] == ["run"] else 0:] if not w.startswith("-")]
        if not tasks or any("$" in t for t in tasks):
            return None
        found = [r for t in tasks for r in _package_scripts(repo, listed, ["pnpm", "-r", "run", t], cwd, strict) or []]
        return found if found or not strict else None
    if lerna:
        if args[:1] != ["run"]:
            return None
        pm, every = "npm", True
    elif pm not in PACKAGE_MANAGERS:
        return None
    while i < len(args):
        flag, eq, value = args[i].partition("=")
        i += 1
        if flag == "--":
            extra = args[i:]  # passed on to the script (`npm run with:env -- npm run x`)
            break
        if flag in ("--prefix", "-C", "--cwd", "--dir"):
            value, i = (value, i) if eq else (args[i] if i < len(args) else "", i + 1)
            where = posixpath.join(where, value)
        elif flag == "-w" and pm in ("pnpm", "nub") or flag == "--workspace-root":
            where = ROOT  # pnpm's -w: the workspace root
        elif flag in ("-w", "--workspace", "--filter", "-F", "--include", "--exclude", "--scope", "--ignore",
                      "--from"):
            value, i = (value, i) if eq else (args[i] if i < len(args) else "", i + 1)
            every = True
            (exclude if flag in ("--exclude", "--ignore") or value.startswith("!") else include).append(
                value.lstrip("!"))
        elif flag in ("-r", "--recursive", "-ws", "--workspaces", "-A", "--all"):
            every = True
        elif args[i - 1] == "--parallel" and pm == "pnpm" and "$" not in where and where != ROOT and \
                _workspace_globs(repo, listed, posixpath.normpath(where)) is not None:
            every = True  # pnpm's --parallel in a workspace runs recursively
        elif not flag.startswith("-"):
            rest.append(args[i - 1])
            # yarn and bun pass everything after the script's name on to it (`yarn test --coverage`); npm and
            # pnpm only what follows `--`, read above (pnpm's own flags, `--parallel`, may follow the name)
            if pm in ("yarn", "bun") and len(rest) == 1 + (rest[0] in ("run", "run-script")) \
                    and rest[-1] not in PM_BUILTINS and rest[0] not in ("workspace", "workspaces", "exec"):
                extra = args[i + (args[i:i + 1] == ["--"]):]
                break
    if pm == "yarn" and rest[:2] == ["workspaces", "foreach"]:
        every, rest = True, rest[2:]
    elif pm == "yarn" and rest[:1] == ["workspace"] and len(rest) > 1:
        every, include, rest = True, include + [rest[1]], rest[2:]
    if pm == "pnpm" and rest[:1] == ["exec"] and every and strict and "$" not in where and where != ROOT:
        # `pnpm --filter <pkg> exec <tool> ...` (or `-r exec`) runs the tool in each package
        # it selects, as written there. None when the audit cannot tell which those are
        tail = args[args.index("exec") + 1:]
        members = _members(repo, listed, posixpath.normpath(where))
        if not tail or members is None:
            return None
        if not include:
            members = [m for m in members if m != posixpath.normpath(where)]
        picked = _selected_members(repo, members, include, exclude, posixpath.normpath(where))
        return [(shlex.join(tail), None if d == "." else d) for d in picked] or None
    explicit = rest[:1] in (["run"], ["run-script"]) or pm == "npm"
    if rest[:1] in (["run"], ["run-script"]):
        name = rest[1] if len(rest) > 1 else None
    elif pm == "npm":
        name = NPM_SCRIPTS.get(rest[0]) if rest else None
    elif pm == "nub" or pm == "bun" and rest[:1] == ["test"]:
        name = None  # `nub <file>` runs a file, `bun test` bun's own test runner; `run <name>` runs a script
    else:
        name = rest[0] if rest and rest[0] not in PM_BUILTINS else None
    if name is None:
        return None
    names = [f"pre{name}", name, f"post{name}"] if pm in ("npm", "nub") or _pre_post(
        repo, listed, pm, posixpath.normpath(where) if "$" not in where and where != ROOT else ".") else [name]

    def bodies(dirs: list[str]) -> list[tuple[str, str | None]]:
        out = []
        for d in dirs:
            pkg = in_dir(d, "package.json")
            scripts = _package_json(repo, pkg) if pkg in listed else {}
            chosen = names
            if pm == "pnpm" and (rx := re.fullmatch(r"/(.+)/", name)):  # `pnpm run "/^test:types:.*/"`
                try:
                    chosen = [n for n in scripts if re.search(rx[1], n)]
                except re.error:
                    chosen = []
            out += [(scripts[n] + (" " + shlex.join(extra) if extra and n == name else ""), None if d == "." else d)
                    for n in chosen if n in scripts]
        return out
    if where == ROOT:
        where = next((d for d in ancestors(posixpath.normpath(cwd or ".")) if
                      _workspace_globs(repo, listed, d) is not None), ".")
    if strict:
        if "$" in where:
            return None
        where = posixpath.normpath(where)
        if not every:
            # yarn, pnpm and bun run a binary when no script has the name; npm and nub fail
            return bodies([where]) or ([("true", cwd)] if explicit and pm not in BIN_RUNNERS else None)
        members = _members(repo, listed, where, lerna)
        if members is None:
            return None
        if not include and not (pm == "yarn" and words[1:2] == ["workspaces"]):
            # a recursive run leaves out the workspace root (yarn's foreach and a filter can select it)
            members = [m for m in members if m != where]
        if pm == "npm":  # npm names a workspace by its directory too (`-w packages/a`)
            include = ["./" + f if posixpath.normpath(posixpath.join(where, f)) in members else f for f in include]
        found = bodies(_selected_members(repo, members, include, exclude, where))
        # `pnpm turbo run lint --filter=!x`: no member has a `turbo` script, so pnpm runs the turbo binary, and
        # the flags after it are turbo's: not a fan-out of package scripts
        return found if found or explicit else None
    every_pkg = list(_package_dirs(listed) if isinstance(listed, frozenset) else _package_dirs.__wrapped__(listed))
    here = [] if every or "$" in where else bodies([posixpath.normpath(where)])
    # ponytail: read loosely (opaque_commands), a script the working directory's package.json does not define is
    # read from every package that defines it
    found = here
    if every and include and "$" not in where and (members := _members(
            repo, listed, posixpath.normpath(where), lerna)) is not None:
        # a run filtered to named workspace packages (`npm test --workspace=@x/a`) runs theirs, not every one's
        named = ["./" + f if pm == "npm" and posixpath.normpath(posixpath.join(where, f)) in members else f
                 for f in include]
        found = bodies(_selected_members(repo, members, named, exclude, posixpath.normpath(where)))
    found = found or bodies(every_pkg)
    if not found and explicit:
        return [("true", cwd)]  # `npm run <missing>` errors out: it runs nothing
    return found
