"""Task runner configs read through: mise, tox, nox, poe, hatch, just, mage, Task, pre-commit, cargo, docker."""
import ast
import configparser
import json
import posixpath
import re
import shlex
from functools import cache
from pathlib import Path

from slopdr.adapters.ci_systems import yaml_doc
from slopdr.adapters.core import ancestors, in_dir
from slopdr.adapters.github import (
    FALSE,
    _block_style,
    _indent,
    _items,
    _uncomment,
)
from slopdr.adapters.reach import _toml, _under
from slopdr.adapters.scripts import SCRIPT_DEPTH, _script, tracked
from slopdr.adapters.shell import (
    HEREDOC,
    INSTALL,
    _bare,
    runs_any,
    split_commands,
    words_of,
)

# --- Task runners, followed like make recipes to the commands they run, each in its own working directory. ---
MISE_CONFIGS = ("mise.toml", ".mise.toml", "mise/config.toml", ".mise/config.toml", ".config/mise.toml",
                ".config/mise/config.toml")
MISE_TASK_DIRS = ("mise-tasks", ".mise-tasks", "mise/tasks", ".mise/tasks", ".config/mise/tasks")
# mise's own subcommands: any other first word is a task (`mise lint`)
MISE_BUILTINS = {"activate", "alias", "backends", "bin-paths", "cache", "completion", "config", "deactivate",
                 "doctor", "en", "env", "exec", "x", "fmt", "generate", "implode", "install", "i", "install-into",
                 "latest", "link", "lock", "ls", "list", "ls-remote", "outdated", "plugins", "p", "prune", "registry",
                 "reshim", "search", "self-update", "set", "settings", "shell", "sh", "sync", "tasks", "test-tool",
                 "tool", "tool-stub", "trust", "uninstall", "unset", "unuse", "upgrade", "up", "use", "u", "usage",
                 "version", "watch", "w", "where", "which", "help"}
_MISE_VALUED = {"-C", "--cd", "-E", "--env", "-j", "--jobs", "--profile", "-o", "--output", "-s", "--shell", "-t",
                "--tool", "--timeout"}


def _mise_task(repo: Path, listed: set[str], name: str, d: str) -> list[tuple[str, str | None]] | None:
    """The runs of mise task `name` defined in directory d (a `[tasks.<name>]` table of its config, or a file task),
    in the task's `dir` (the config's directory by default); None when d does not define it or its config cannot be
    read. A task a task runs (`depends`, `{ task = ... }`) is run as `mise run //<dir>:<task>` from d, which the
    follower reads in turn."""
    def ref(task: str) -> tuple[str, str | None]:
        task = task.strip()
        return (f"mise run //{d}:{task[1:]}" if task.startswith(":") else f"mise run {task}"), (None if d == "." else d)
    for conf_file in (in_dir(d, c) for c in MISE_CONFIGS):
        if conf_file not in listed:
            continue
        data = _toml(repo, conf_file)
        if data is None:
            return None
        task = (data.get("tasks") or {}).get(name) if isinstance(data.get("tasks"), dict) else None
        if task is None:
            continue
        task = {"run": task} if isinstance(task, (str, list)) else task
        if not isinstance(task, dict):
            return None
        where = task.get("dir")
        where = d if not isinstance(where, str) or "{{config_root}}" in where.replace(" ", "") else (
            "$" if "{{" in where else posixpath.normpath(posixpath.join(d, where)))
        deps = task.get("depends") or []
        out = [ref(t if t.startswith((":", "//")) else ":" + t) for t in ([deps] if isinstance(deps, str) else deps)
               if isinstance(t, str)]
        run = task.get("run") or []
        for item in [run] if isinstance(run, (str, dict)) else run:
            if isinstance(item, str):
                out += [r for r in tracked(split_commands(item, pipes=False), where) if not INSTALL.match(r[0])]
            elif isinstance(item, dict):
                subs = item.get("tasks") or [item.get("task")]
                out += [ref(t if t.startswith((":", "//")) else ":" + t) for t in subs if isinstance(t, str)]
        if isinstance(task.get("file"), str):
            out.append((task["file"], None if where == "." else where))
        return out
    leaf = name.replace(":", "/")
    for td in MISE_TASK_DIRS:
        base = in_dir(d, f"{td}/{leaf}")
        found = next((f for f in sorted(listed) if f == base or f.startswith(base + ".") and "/" not in f[len(base):]),
                     None)
        if found:
            lines, _ = _script(repo, found)
            if lines is None:
                return None
            text = "\n".join(line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#"))
            return [r for r in tracked(split_commands(text, pipes=False), d) if not INSTALL.match(r[0])]
    return None


def _mise(repo: Path, listed: set[str], words: list[str], cwd: str | None) -> list[tuple[str, str | None]] | None:
    """The runs of `mise run <task>`, `mise <task>`, `mise run //path:task` (from the repo root) or `:task`, read
    from the nearest mise config at or above the working directory that defines the task; `mise exec -- cmd`
    runs cmd. None when the audit cannot read the task (the caller then keeps it unknown)."""
    args, where, i = words[1:], posixpath.normpath(cwd or "."), 0
    while i < len(args) and args[i].startswith("-"):
        flag, eq, value = args[i].partition("=")
        i += 1
        if flag in _MISE_VALUED and not eq:
            value, i = (args[i] if i < len(args) else ""), i + 1
        if flag in ("-C", "--cd"):
            where = posixpath.normpath(posixpath.join(where, value))
    rest = args[i:]
    if rest[:1] in (["exec"], ["x"]):
        return [(shlex.join(rest[rest.index("--") + 1:]), cwd)] if "--" in rest else None
    if rest[:2] in (["tasks", "run"], ["tasks", "r"]):
        rest = rest[2:]
    elif rest[:1] in (["run"], ["r"]):
        rest = rest[1:]
    elif not rest or rest[0] in MISE_BUILTINS:
        return None
    i = 0
    while i < len(rest) and rest[i].startswith("-"):
        i += 1 + (rest[i] in _MISE_VALUED)
    if i >= len(rest) or "$" in where or "{{" in rest[i]:
        return None
    # ponytail: task arguments are not passed on, and a `:::` second task is not read
    name = rest[i]
    if name.startswith("//"):
        path, _, task = name[2:].partition(":")
        return _mise_task(repo, listed, task, posixpath.normpath(path or "."))
    name = name.removeprefix(":")
    for d in ancestors(where):
        if (found := _mise_task(repo, listed, name, d)) is not None:
            return found
    return None


TOX_CONFIGS = ("tox.ini", "tox.toml", "pyproject.toml", "setup.cfg")
_TOX_VALUED = {"-e", "--env", "-c", "--conf", "-m", "-f", "-x", "--override", "--installpkg", "--root", "--workdir",
               "--result-json", "--hashseed", "--discover", "--runner", "--exit-and-dump-after"}


def _tox_names(spec: str) -> list[str]:
    """The environment names of a tox env list (`py{38,39}-unit, lint`): commas and lines, braces expanded."""
    out = []
    for item in re.split(r",(?![^{]*\})|\n", spec):
        combos = [""]
        for part in re.split(r"(\{[^{}]*\})", item.strip()):
            opts = part[1:-1].split(",") if part.startswith("{") else [part]
            combos = [c + o.strip() for c in combos for o in opts]
        out += [c for c in combos if c]
    return out


def _tox_line(line: str, env: str) -> str | None:
    """A tox command line for env: its factor condition (`unit: cmd`, `py38,py39: cmd`, `!win: cmd`) read, tox's
    substitutions replaced (`{posargs:x}` by x); None when the line does not apply or its exit code is ignored."""
    factors = set(env.split("-"))
    if m := re.match(r"(!?[\w.]+(?:[,-]!?[\w.]+)*):\s+(.*)", line):
        if not any(all((f[1:] not in factors) if f.startswith("!") else (f in factors) for f in group.split("-"))
                   for group in m[1].split(",")):
            return None
        line = m[2]
    if line.startswith(("-", "!")):
        return None  # tox ignores (or inverts) the exit code: no gate
    # ponytail: `{env:X:default}` reads as its default; setenv and the CI environment are not read.
    # either may nest the other (`{env:X:{posargs}}`, `{posargs:{env:X:-x}}`): innermost first, until none is left
    while (done := re.sub(r"\{env:[^{}:]*(?::([^{}]*))?\}", lambda m: m[1] or "", re.sub(
            r"\{posargs:([^{}]*)\}", r"\1", line).replace("{posargs}", ""))) != line:
        line = done
    line = re.sub(r"\{(?:envpython|envbindir/python)\}", "python", line)
    line = re.sub(r"\{(?:toxinidir|tox_root)\}/?", "", line)
    line = re.sub(r"\{envbindir\}/", "", line)
    return line.replace("{posargs}", "").strip() or None


def _tox_config(repo: Path, listed: set[str], d: str) -> tuple[list[str], dict[str, list[str]], dict] | None:
    """(env list, env name -> its command lines ("" for the base testenv), changedir by env) of the tox config in
    directory d, or None when d has none the audit can read."""
    for name in TOX_CONFIGS:
        path = in_dir(d, name)
        if path not in listed:
            continue
        native = None
        if name.endswith(".toml"):
            data = _toml(repo, path)
            if data is None:
                return None
            tox = data.get("tool", {}).get("tox") if name == "pyproject.toml" else data
            if not isinstance(tox, dict):
                continue
            if isinstance(tox.get("legacy_tox_ini"), str):
                text = tox["legacy_tox_ini"]
            else:
                native = tox
        else:
            lines, _ = _script(repo, path)
            if lines is None:
                return None
            text = "\n".join(lines)
        if native is not None:
            envs = {k: v for k, v in (native.get("env") or {}).items() if isinstance(v, dict)}
            base = native.get("env_run_base") or {}
            def posargs(w):
                """A word, or the words `{replace = "posargs", default = [...]}` or `{replace = "env", default =
                "..."}` stands for (its default, replacements nested in it read too: tox's own pytest command)."""
                if isinstance(w, str):
                    return [w]
                if not isinstance(w, dict) or w.get("replace") not in ("posargs", "env"):
                    return None
                default = w.get("default", [] if w["replace"] == "posargs" else "")
                if isinstance(default, str):
                    return [default] if default else []
                got = [posargs(d) for d in default] if isinstance(default, list) else [None]
                return None if None in got else [x for g in got for x in g]

            def cmds(t: dict) -> list[str]:
                # ponytail: any other replacement (env, ref) leaves its command unread, as before
                return [shlex.join(w for word in c for w in posargs(word)) for c in t.get("commands", [])
                        if isinstance(c, list) and all(posargs(w) is not None for w in c)]
            listed_envs = native.get("env_list") or native.get("envlist") or []
            return ([e for e in listed_envs if isinstance(e, str)], {"": cmds(base), **{k: cmds(v) for k, v in
                    envs.items() if "commands" in v}}, {})
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        try:
            parser.read_string(text)
        except configparser.Error:
            return None
        top = "tox:tox" if name == "setup.cfg" else "tox"
        if name == "setup.cfg" and not parser.has_section(top):
            continue
        envlist = _tox_names(parser.get(top, "envlist", fallback="") or parser.get(top, "env_list", fallback=""))
        commands, changedir = {}, {}
        for section in parser.sections():
            if section == "testenv" or section.startswith("testenv:"):
                env = section.partition(":")[2]
                for e in _tox_names(env) if env else [""]:
                    if parser.has_option(section, "commands"):
                        raw = parser.get(section, "commands").replace("\\\n", " ")
                        commands[e] = [line.strip() for line in raw.splitlines() if line.strip()
                                       and not line.strip().startswith("#")]
                    if parser.has_option(section, "changedir"):
                        changedir[e] = parser.get(section, "changedir")
        return envlist, commands, changedir
    return None


def _tox(repo: Path, listed: set[str], words: list[str], cwd: str | None) -> list[tuple[str, str | None]] | None:
    """The runs of `tox` (its env list), `tox -e a,b`, `tox run -e a`, `tox -m <label>` (every env): each selected
    env's commands (its own, else the base testenv's), in the config's directory or the env's changedir. None when
    no tox config the audit can read is at or above the working directory."""
    args, envs, conf, every, factors, i = words[1:], [], None, False, [], 0
    if args[:1] and args[0] in ("list", "l", "config", "c", "quickstart", "q", "depends", "de", "devenv", "d"):
        return []  # these run no env's commands
    if args[:1] and args[0] in ("exec", "e"):
        return [(shlex.join(args[args.index("--") + 1:]), cwd)] if "--" in args else []
    while i < len(args):
        flag, eq, value = args[i].partition("=")
        i += 1
        if flag == "--":
            break
        if flag in ("-f", "--factor"):
            # one flag takes several factors (all must match), each flag adds envs (tox 4's `--factor`)
            group = [value] if eq else []
            while not eq and i < len(args) and not args[i].startswith("-"):
                group, i = group + [args[i]], i + 1
            # `-f py311-tests` names the factors py311 and tests
            factors.append({f for g in group for f in g.split("-") if f})
            continue
        if flag in _TOX_VALUED and not eq:
            value, i = (args[i] if i < len(args) else ""), i + 1
        if flag in ("-e", "--env"):
            envs += [e.strip() for e in value.split(",") if e.strip()]
        elif flag in ("-c", "--conf"):
            conf = value
        elif flag == "-m":
            every = True  # ponytail: labels are not read: every env
        elif flag == "--notest":
            return []
    where = posixpath.normpath(cwd or ".")
    if "$" in where + (conf or "") + "".join(envs):
        return None
    if conf:
        p = posixpath.normpath(posixpath.join(where, conf))
        dirs = [posixpath.dirname(p) or "."] if p in listed else []
    else:
        dirs = ancestors(where)
    for d in dirs:
        if (found := _tox_config(repo, listed, d)) is None:
            continue
        envlist, commands, changedir = found
        defined = sorted(set(envlist) | set(commands) - {""})
        # a factor CI fills in at run time (`-f ${PYTHON}-tests`) may be any: every env with the others is a candidate
        known = [{f for f in g if "$" not in f} for g in factors]
        chosen = envs if envs and not {"ALL", "all"} & set(envs) else (
            defined or ["py"] if every else [e for e in defined if any(g <= set(e.split("-")) for g in known)]
            if factors else envlist or ["py"])
        per_env = []
        for env in chosen:
            lines = commands.get(env, commands.get("", []))
            run_in = changedir.get(env, changedir.get(""))
            run_in = d if not run_in else "$" if "{" in run_in.replace("{toxinidir}", "") else posixpath.normpath(
                posixpath.join(d, run_in.replace("{toxinidir}", ".")))
            per_env.append([(c, None if run_in == "." else run_in) for line in lines if (c := _tox_line(line, env))])
        out = [r for runs in per_env for r in runs]
        if known != factors and len(per_env) > 1:
            # only what every candidate runs is run: a command whose program (through `coverage run -m`, `python
            # -m`) each candidate env runs too; opaque when none is
            each = [{_tox_program(c) for c, _ in runs} for runs in per_env]
            out = [r for r in out if all(_tox_program(r[0]) in e for e in each)]
            if not out:
                return None
        return list(dict.fromkeys(out))
    return None


def _tox_program(cmd: str) -> str:
    """The program a tox command runs, through `coverage run -m` and `python -m` (`coverage run -m pytest`: pytest)."""
    cmd = re.sub(r"^(?:(?:\S*/)?coverage\s+run(?:\s+--?[\w-]+(?:=\S+)?)*\s+-m|(?:\S*/)?python[\d.]*\s+-m)\s+", "",
                 cmd.strip())
    return posixpath.basename(cmd.split()[0]) if cmd.split() else ""


def _nox_picks(name: str, session: str) -> bool:
    """A selected name picks a session, or its `-<python>` and `(<params>)` variants."""
    return name == session or name.startswith((session + "-", session + "("))


NOX_RESET = "cd /"  # nox_runs' line between two sessions: back to the noxfile's directory


def nox_runs(text: str, selected: list[str] | None, posargs: list[str]) -> list[str] | None:
    """The commands (`session.run` / `run_always` calls) of the sessions a nox run selects (None: the default
    sessions, `nox.options.sessions` or every session not marked `default=False`), in order and once each; None
    when the noxfile does not parse. The body of each session and of the noxfile's own functions it calls is read;
    an `if session.name ==` / `!=` / `in` test is decided per session, any other branch is read as run. An argument
    given as `*session.posargs` is the words after `--` (`*cmd`: the list assigned to cmd, with what it extends); a call
    whose program is a path built at run time is left out, any other argument built so makes it None (the session
    is not read). `session.chdir(d)` is `cd d`, and
    `with session.chdir(d):` is `pushd d` ... `popd`. ponytail: `session.notify` is not followed."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    helpers = {fn.name: fn for fn in tree.body if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))}
    sessions: dict[str, tuple[ast.AST, bool]] = {}
    for fn in ast.walk(tree):
        for dec in getattr(fn, "decorator_list", []) if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) else []:
            target = dec.func if isinstance(dec, ast.Call) else dec
            if getattr(target, "attr", getattr(target, "id", None)) != "session":
                continue
            kw = {k.arg: k.value.value for k in getattr(dec, "keywords", []) if isinstance(k.value, ast.Constant)}
            sessions[str(kw.get("name", fn.name))] = (fn, kw.get("default", True) is not False)
    if selected is None:
        options = next((node.value for node in tree.body if isinstance(node, ast.Assign) and any(
            ast.unparse(t) == "nox.options.sessions" for t in node.targets)), None)
        listed = [e.value for e in getattr(options, "elts", []) if isinstance(e, ast.Constant)]
        selected = listed or [s for s, (_, default) in sessions.items() if default]

    def seq(e: ast.AST, lists: dict[str, list[str]]) -> list[str] | None:
        """The words a starred expression gives: a list literal, a list named in lists, session.posargs, or
        `session.posargs or [...]`; None when it is built otherwise."""
        if isinstance(e, (ast.List, ast.Tuple)):
            return [word(x, lists) for x in e.elts]
        if isinstance(e, ast.Name):
            return lists.get(e.id)
        if isinstance(e, ast.Attribute) and e.attr == "posargs":
            return list(map(shlex.quote, posargs))
        if isinstance(e, ast.BoolOp) and isinstance(e.op, ast.Or) and len(e.values) == 2 and isinstance(
                e.values[0], ast.Attribute) and e.values[0].attr == "posargs":
            return list(map(shlex.quote, posargs)) if posargs else seq(e.values[1], lists)
        return None

    def word(a: ast.AST, lists: dict[str, list[str]]) -> str:
        if isinstance(a, ast.Constant) and isinstance(a.value, str):
            return shlex.quote(a.value)
        if isinstance(a, ast.Starred) and (got := seq(a.value, lists)) is not None:
            return " ".join(got)
        return "$"

    def lists_of(fn: ast.AST) -> dict[str, list[str]]:
        """`cmd = ["mypy", "src"]` (or `= session.posargs or [...]`) and `cmd.extend([...])` / `cmd.append(x)` of
        a body, in order."""
        out = {}
        for n in ast.walk(fn):
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name) and (
                    got := seq(n.value, {})) is not None:
                out[n.targets[0].id] = got
            elif isinstance(n, ast.Call) and getattr(n.func, "attr", None) in ("extend", "append") and isinstance(
                    n.func.value, ast.Name) and n.func.value.id in out and n.args:
                arg = n.args[0]
                out[n.func.value.id] += [word(e, {}) for e in arg.elts] if n.func.attr == "extend" and isinstance(
                    arg, (ast.List, ast.Tuple)) else ["$"]
        return out

    def decided(test: ast.AST, name: str) -> bool | None:
        if not (isinstance(test, ast.Compare) and len(test.ops) == 1 and ast.unparse(test.left).endswith(
                "session.name")):
            return None
        right, op = test.comparators[0], test.ops[0]
        values = [e.value for e in getattr(right, "elts", [right]) if isinstance(e, ast.Constant)]
        if isinstance(op, (ast.Eq, ast.In)):
            return name in values
        return name not in values if isinstance(op, (ast.NotEq, ast.NotIn)) else None

    def moves(c: ast.AST) -> str | None:
        if isinstance(c, ast.Call) and getattr(c.func, "attr", None) in ("chdir", "cd") and c.args:
            return word(c.args[0], {})
        return None

    def body_runs(stmts: list, name: str, seen: set, lists: dict[str, list[str]]) -> list[str]:
        out = []
        for st in stmts:
            if isinstance(st, ast.If) and (got := decided(st.test, name)) is not None:
                out += body_runs(st.body if got else st.orelse, name, seen, lists)
                continue
            moved = [to for item in getattr(st, "items", []) if (to := moves(item.context_expr)) is not None]
            if isinstance(st, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith, ast.Try)):
                out += ["pushd " + moved[0]] if moved else []
                out += body_runs(st.body + getattr(st, "orelse", []) + getattr(st, "finalbody", []) + [
                    s for h in getattr(st, "handlers", []) for s in h.body], name, seen, lists)
                out += ["popd"] if moved else []
                continue
            for c in ast.walk(st):
                if not isinstance(c, ast.Call):
                    continue
                if (to := moves(c)) is not None:
                    out.append("cd " + to)
                elif getattr(c.func, "attr", None) in ("run", "run_always") and c.args:
                    words = [word(a, lists) for a in c.args]
                    if words[0] == "$" and not isinstance(c.args[0], ast.Starred):
                        continue  # a program named by a path built at run time (`str(bindir / "llvm-cov")`)
                    if "$" in words:
                        raise ValueError("built")  # ponytail: a command built at run time: the session is not read
                    out.append(" ".join(w for w in words if w))
                elif isinstance(c.func, ast.Name) and (h := helpers.get(c.func.id)) and h.name not in seen:
                    out += body_runs(h.body, name, seen | {h.name}, lists_of(h))
        return out
    out = []
    for name in selected:
        for s, (fn, _) in sessions.items():
            if s == name or name not in sessions and _nox_picks(name, s):
                try:
                    found = body_runs(fn.body, s, {fn.name}, lists_of(fn))
                except ValueError:
                    return None
                out += [*found, NOX_RESET]  # each session starts in the noxfile's folder
    return out


_NOX_VALUED = {"-f", "--noxfile", "-p", "--python", "--envdir", "-db", "--default-venv-backend",
               "-fb", "--force-venv-backend", "--extra-pythons", "--extra-python", "-P", "--force-python"}


def _nox(repo: Path, listed: set[str], words: list[str], cwd: str | None) -> list[tuple[str, str | None]] | None:
    """The runs of a nox command: the commands of the sessions it selects (-s / -e / --session(s), else the
    defaults), in the noxfile's directory, with the words after `--` as posargs; [] for a run that installs or lists
    only. None when it selects by tag or keyword, names a session by an expression, or no noxfile parses."""
    args, names, noxfile, i, taking = words[1:], [], "noxfile.py", 0, False
    posargs = args[args.index("--") + 1:] if "--" in args else []
    args = args[:args.index("--")] if "--" in args else args
    while i < len(args):
        flag, eq, value = args[i].partition("=")
        i += 1
        if flag in ("-l", "--list", "--list-sessions", "--install-only", "--json", "--version", "-h", "--help"):
            return []
        if flag in ("-s", "-e", "--session", "--sessions"):
            taking = not eq
            names += [n for n in value.split(",") if n] if eq else []
        elif flag in ("-t", "--tags", "-k", "--keywords"):
            return None
        elif flag in _NOX_VALUED:
            taking = False
            value, i = (value, i) if eq else ((args[i] if i < len(args) else ""), i + 1)
            noxfile = value if flag in ("-f", "--noxfile") else noxfile
        elif flag.startswith("-"):
            taking = False
        elif taking:
            names += [n for n in args[i - 1].split(",") if n]
        else:
            return None  # ponytail: positional session names are not read
    where = posixpath.normpath(posixpath.join(cwd or ".", noxfile))
    if "$" in where + "".join(names) or where not in listed:
        return None
    lines, _ = _script(repo, where)
    found = nox_runs("\n".join(lines or []), names or None, posargs) if lines is not None else None
    if found is None:
        return None
    d = posixpath.dirname(where) or "."
    cmds = [c for cmd in found for c in (["cd /" + d] if cmd == NOX_RESET else split_commands(cmd, pipes=False))]
    return list(dict.fromkeys(tracked(cmds, None if d == "." else d)))


_POE_VALUED = {"-C", "--directory", "--root", "-e", "--executor"}


def _poe(repo: Path, listed: set[str], words: list[str], cwd: str | None,
         depth: int = SCRIPT_DEPTH) -> list[tuple[str, str | None]] | None:
    """The runs of a poethepoet task (`poe <task> [args]`), from `[tool.poe.tasks]` in the pyproject.toml where it
    runs (`-C`/`--root` moves it): a `cmd` or `shell` task runs its command (a cmd task with the extra arguments),
    a `ref` the task it names, a `sequence` or `parallel` each of its items (a bare string names a task). None
    when the task, or a task it uses, is not found or is a kind the audit does not read (`script`, `expr`, ...)."""
    where, args, i = cwd or ".", [], 1
    while i < len(words):
        flag, eq, value = words[i].partition("=")
        i += 1
        if flag in _POE_VALUED:
            value, i = (value, i) if eq else (words[i] if i < len(words) else "", i + 1)
            if flag != "-e" and flag != "--executor":
                where = posixpath.join(where, value)
        elif args or not flag.startswith("-"):
            args.append(words[i - 1])
    if not args or "$" in where:
        return None
    where = posixpath.normpath(where)
    path = in_dir(where, "pyproject.toml")
    data = _toml(repo, path) if path in listed else None
    poe = (data or {}).get("tool", {}).get("poe", {})
    tasks = poe.get("tasks")
    if not isinstance(tasks, dict):
        return None
    # `include = "../../shared_tasks.toml"` (or a list): its tasks, under this file's own
    includes = poe.get("include", [])
    for inc in [includes] if isinstance(includes, str) else includes if isinstance(includes, list) else []:
        shared = posixpath.normpath(posixpath.join(where, inc)) if isinstance(inc, str) else None
        more = (_toml(repo, shared) or {}) if shared in listed else {}
        more = more.get("tool", {}).get("poe", {}).get("tasks")
        if isinstance(more, dict):
            tasks = {**more, **tasks}
    run_in = None if where == "." else where

    def task(spec, extra: list[str], left: int) -> list[tuple[str, str | None]] | None:
        if left <= 0:
            return None
        if isinstance(spec, str):
            return [(shlex.join([*words_of(spec), *extra]) if extra else spec, run_in)]
        if isinstance(spec, list):  # a bare list is a sequence of task names
            spec = {"sequence": spec}
        if not isinstance(spec, dict):
            return None
        if isinstance(spec.get("cmd"), str):
            return task(spec["cmd"], extra, left)
        if isinstance(spec.get("shell"), str):
            return tracked(split_commands(spec["shell"], pipes=False), run_in)
        if isinstance(spec.get("ref"), str):
            return named(words_of(spec["ref"]) + extra, left - 1)
        items = spec.get("sequence", spec.get("parallel"))
        if isinstance(items, list):
            out = []
            as_cmd = spec.get("default_item_type") == "cmd"  # its string items are commands, not task names
            for item in items:
                got = (task(item, [], left - 1) if as_cmd else named(words_of(item), left - 1)) \
                    if isinstance(item, str) else task(item, [], left - 1)
                if got is None:
                    return None
                out += got
            return out
        return None

    def named(call: list[str], left: int) -> list[tuple[str, str | None]] | None:
        return task(tasks[call[0]], call[1:], left) if call and call[0] in tasks else None

    return named(args, depth)


_HATCH_VALUED = {"-e", "--env", "-p", "--project", "--color", "--data-dir", "--cache-dir", "--config"}
_HATCH_TEST_VALUED = {"-py", "--python", "-i", "--include", "-x", "--exclude", "--retries", "--retry-delay"}
# what `hatch fmt` runs when the hatch-static-analysis env sets no scripts of its own (its defaults)
HATCH_FMT = {"lint-check": "ruff check {args}", "format-check": "ruff format --check --diff {args}"}
HATCH_TEST = {"run": "pytest {args}", "run-cov": "coverage run -m pytest {args}"}


def _hatch_envs(repo: Path, listed: set[str], d: str) -> dict:
    """The hatch environments of the project in d: `[envs]` in hatch.toml over `[tool.hatch.envs]` in pyproject.toml."""
    envs: dict = {}
    for path, keys in ((in_dir(d, "pyproject.toml"), ("tool", "hatch", "envs")), (in_dir(d, "hatch.toml"), ("envs",))):
        data = _toml(repo, path) if path in listed else None
        for k in keys:
            data = data.get(k) if isinstance(data, dict) else None
        for name, env in (data or {}).items():
            if isinstance(env, dict):
                envs[name] = {**envs.get(name, {}), **env}
    return envs


def _hatch_scripts(envs: dict, name: str) -> dict:
    """An environment's scripts, over those of its template (`default` unless it names another)."""
    out, seen = {}, set()
    while name not in seen:
        seen.add(name)
        env = envs.get(name, {})
        out = {**(env.get("scripts") if isinstance(env.get("scripts"), dict) else {}), **out}
        name = env.get("template", "default") if isinstance(env.get("template", "default"), str) else name
    return out


def _hatch_script(scripts: dict, name: str, args: list[str], cwd: str | None,
                  depth: int = SCRIPT_DEPTH) -> list[tuple[str, str | None]] | None:
    """The runs of a hatch script: each command (a string or a list), `{args}` / `{args:default}` and
    `{env:X:default}` filled in, a command naming another script of the env run as that script, a `- ` command
    (its exit code ignored) dropped; None when it is not a string or a list of them."""
    body = scripts.get(name)
    body = [body] if isinstance(body, str) else body
    if depth <= 0 or not isinstance(body, list) or not all(isinstance(c, str) for c in body):
        return None
    out = []
    for cmd in body:
        if cmd.startswith("- "):
            continue
        cmd = re.sub(r"\{env:[^{}:]*(?::([^{}]*))?\}", lambda m: m[1] or "", cmd)
        cmd = re.sub(r"\{args(?::([^{}]*))?\}", lambda m: shlex.join(args) if args else m[1] or "", cmd)
        cmd = re.sub(r"\{root\}/?", "", re.sub(r"  +", " ", cmd)).strip()
        words = words_of(cmd)
        if words and words[0] in scripts and words[0] != name:
            inner = _hatch_script(scripts, words[0], words[1:], cwd, depth - 1)
            if inner is None:
                return None
            out += inner
        elif cmd:
            out.append((cmd, cwd))
    return out


def _hatch(repo: Path, listed: set[str], words: list[str], cwd: str | None) -> list[tuple[str, str | None]] | None:
    """The runs of a hatch command, from the hatch environments of the project where it runs (hatch.toml,
    `[tool.hatch.envs]`): `hatch run [env:]<script>` runs the env's script (a name that is no script runs as the
    command itself), `hatch fmt --check` the hatch-static-analysis env's `lint-check` and `format-check` (ruff by
    default; `--linter`/`--formatter` one of them), `hatch fmt` with no `--check` fixes the files and gates nothing,
    `hatch test` the hatch-test env's `run` (`run-cov` with `--cover`), pytest by default. None for any other hatch
    command, and for an env or script that is not found."""
    env, i = None, 1
    while i < len(words) and words[i].startswith("-"):
        if words[i] in ("-e", "--env") and i + 1 < len(words):
            env = words[i + 1]
        i += 1 + (words[i] in _HATCH_VALUED)
    sub, rest = (words[i], words[i + 1:]) if i < len(words) else (None, [])
    if cwd and "$" in cwd:
        return None
    envs = _hatch_envs(repo, listed, posixpath.normpath(cwd or "."))
    if sub == "run":
        while rest and rest[0].startswith(("-", "+")):
            rest = rest[1:]
        if not rest:
            return None
        target, scripts = rest[0], None
        if ":" in target:
            env, target = target.split(":", 1)
            if env.split(".")[0] not in envs:
                return None
        scripts = _hatch_scripts(envs, (env or "default").split(".")[0])
        if target not in scripts:
            return None if ":" in rest[0] else [(shlex.join(rest), cwd)]
        return _hatch_script(scripts, target, rest[1:], cwd)
    if sub == "fmt":
        if "--check" not in rest:
            return []  # an autofix: ruff --fix and ruff format rewrite the files
        args = [w for w in rest if not w.startswith("-")]
        names = [n for n, flags in (("lint-check", ("-l", "--linter")), ("format-check", ("-f", "--formatter")))
                 if not any(f in rest for f in ("-l", "--linter", "-f", "--formatter")) or any(f in rest for f in flags)]
        scripts = {**HATCH_FMT, **_hatch_scripts(envs, "hatch-static-analysis")}
        return [r for n in names for r in _hatch_script(scripts, n, args, cwd) or []]
    if sub == "test":
        args, j = [], 0
        while j < len(rest):
            if rest[j] == "--":
                args += rest[j + 1:]
                break
            if not rest[j].startswith("-"):
                args.append(rest[j])
            j += 1 + (rest[j] in _HATCH_TEST_VALUED)
        scripts = {**HATCH_TEST, **_hatch_scripts(envs, "hatch-test")}
        return _hatch_script(scripts, "run-cov" if {"-c", "--cover"} & set(rest) else "run", args, cwd)
    return None


JUSTFILES = ("justfile", "Justfile", "JUSTFILE", ".justfile")
_JUST_VALUED = {"-f", "--justfile", "-d", "--working-directory", "--shell", "--shell-arg", "--color", "--dotenv-path",
                "--dotenv-filename", "--command-color", "--list-heading", "--list-prefix", "--chooser"}
JUST_RECIPE = re.compile(r"@?([A-Za-z_][\w-]*)((?:\s+[^\s:=]+(?:=(?:'[^']*'|\"[^\"]*\"|[^\s:]+))?)*)\s*:(?!=)(.*)$")
JUST_SET = re.compile(r"(?:export\s+)?([A-Za-z_][\w-]*)\s*:=\s*(?:'([^']*)'|\"([^\"]*)\"|(.*?))\s*(?:#.*)?$")
JUST_EXPR = re.compile(r"\{\{(.*?)\}\}(?!\})")
JUST_LITERAL = re.compile(r"'([^']*)'|\"([^\"]*)\"")
JUST_IF = re.compile(r"""\s*if\s+([A-Za-z_][\w-]*)\s*(==|!=)\s*(?:'([^']*)'|"([^"]*)")\s*\{\s*(?:'([^']*)'|"([^"]*)")\s*\}"""
                     r"""\s*else\s*\{\s*(?:'([^']*)'|"([^"]*)")\s*\}\s*""")


def just_recipes(text: str) -> dict[str, tuple[list[str], list[str], list[tuple[str, str | None]]]]:
    """A justfile's recipes: name -> (the recipes it depends on, its body lines without the `@`/`-` prefixes and
    comment lines, its parameters as (name, default or None; a `*`/`+` one keeps its sigil)); and its top-level
    `name := value` settings under the key "" as parameters. ponytail: `import` and `mod` files are not read."""
    out, values, current = {}, [], None
    for line in text.splitlines():
        if line[:1] in (" ", "\t"):
            body = line.strip()
            if current is not None and body and not body.startswith("#"):
                out[current][1].append(body.lstrip("@-").strip())
            continue
        current = None
        if not line.strip() or line.startswith(("#", "[", "set ", "alias ", "import ", "mod ")):
            continue
        if m := JUST_SET.match(line):
            values.append((m[1], next((g for g in m.groups()[1:] if g is not None), "")))
        elif m := JUST_RECIPE.match(line):
            params = []
            for p in re.findall(r"""[^\s=]+(?:=(?:'[^']*'|"[^"]*"|\S+))?""", m[2]):
                name, eq, default = p.lstrip("$").partition("=")
                params.append((name, default.strip("'\"") if eq else None))
            deps = re.findall(r"\(?\s*([A-Za-z_][\w-]*)", m[3].split("#")[0].replace("&&", " "))
            out[m[1]] = (deps, [], params)
            current = m[1]
    out[""] = ([], [], values)
    return out


def _just_render(line: str, values: dict[str, str]) -> str | None:
    """A recipe line with its `{{ }}` expressions filled in: a name is its value, a simple `if a == 'x' { 'y' }
    else { 'z' }` on a known value is the branch taken, and an expression whose strings are only flags or empty
    (`{{ if python != '' { '-p ' + python } else { '' } }}`) is dropped. None when one cannot be filled in: the
    line stays unread."""
    def fill(m: re.Match) -> str:
        expr = m[1].strip()
        if expr in values:
            return values[expr]
        if (c := JUST_IF.fullmatch(expr)) and c[1] in values and "$" not in values[c[1]]:
            g = c.groups()
            same = values[c[1]] == (g[2] if g[2] is not None else g[3])
            return (g[4] if g[4] is not None else g[5]) if same == (c[2] == "==") else (g[6] if g[6] is not None else g[7])
        if re.fullmatch(r"\s*if\b.*", expr) and all(
                not (s := a if a is not None else b).strip() or s.startswith("-")
                for a, b in JUST_LITERAL.findall(re.sub(r"(?:==|!=)\s*('[^']*'|\"[^\"]*\")", "", expr))):
            return ""  # ponytail: only flags either way (an interpreter's `-p`), never a command
        raise LookupError
    try:
        return JUST_EXPR.sub(fill, line)
    except LookupError:
        return None


MAGE_FUNC = re.compile(r"(?m)^func\s+(\w+)\s*\(([^)]*)\)[^{\n]*\{\s*$")
MAGE_SH = re.compile(r"\bsh\.(?:Run|RunV|RunWith|RunWithV|Output|OutputWith|Exec|RunCmd|OutCmd)\s*\(")
MAGE_DEPS = re.compile(r"\bmg\.(?:Serial)?(?:Ctx)?Deps\s*\(")
GO_STRING = re.compile(r'"((?:[^"\\]|\\.)*)"|`([^`]*)`')


def _go_args(text: str, at: int) -> tuple[list[str], int]:
    """The top-level arguments of the Go call whose `(` is text[at - 1], and the index after its `)`."""
    out, depth, start, i, quote = [], 0, at, at, None
    while i < len(text):
        c = text[i]
        if quote:
            quote = None if c == quote and text[i - 1] != "\\" else quote
        elif c in "\"`'":
            quote = c
        elif c in "([{":
            depth += 1
        elif c in ")]}" and depth:
            depth -= 1
        elif c == ")" or c == "," and not depth:
            out.append(text[start:i].strip())
            start = i + 1
            if c == ")":
                return [a for a in out if a], i + 1
        i += 1
    return [a for a in out if a], i


def _mage(repo: Path, listed: set[str], words: list[str], cwd: str | None) -> list[tuple[str, str | None]] | None:
    """The commands `mage [-v] target...` runs, read from the magefile (the `mage`-tagged Go files where it runs, or
    magefiles/): each target's `mg.Deps` targets, then the commands its `sh.Run*` calls (and local helpers that
    wrap them) run, as `go test ./...` from its string arguments (`mage -v check`: go vet, go test). None
    when a target or a command cannot be read. ponytail: every branch of a target counts, as if each runs"""
    where, targets, i = posixpath.normpath(cwd or "."), [], 1
    while i < len(words):
        if words[i] in ("-d", "-w", "-t", "-gocmd", "-goos", "-goarch", "-ldflags", "-compile"):
            if words[i] == "-d" and i + 1 < len(words):
                where = posixpath.normpath(posixpath.join(where, words[i + 1]))
            i += 2
            continue
        if not words[i].startswith("-"):
            targets.append(words[i].lower())
        i += 1
    if not targets or "$" in where or any(":" in t for t in targets):
        return None
    texts = []
    for f in sorted(listed):
        if f.endswith(".go") and posixpath.dirname(f) in (where if where != "." else "", in_dir(where, "magefiles")):
            lines, _ = _script(repo, f, shell=False)
            text = "\n".join(lines or [])
            if posixpath.dirname(f).endswith("magefiles") or re.search(r"(?m)^//\s*(?:go:build|\+build)\s+mage\b", text):
                texts.append(text)
    text = "\n".join(texts)
    funcs, params = {}, {}
    for m in MAGE_FUNC.finditer(text):
        end = re.compile(r"(?m)^\}").search(text, m.end())
        funcs[m[1]] = text[m.end():end.start() if end else len(text)]
        params[m[1]] = [p.split()[-1] if p.split() else "" for p in m[2].split(",")]
    strings = {m[1]: m[2] for m in re.finditer(r'(?m)^\s*(?:var|const)?\s*(\w+)\s*=\s*"([^"\\]*)"\s*$', text)}
    # a local function that hands its parameters to sh (`run(env, cmd, args...)`): the command is its first
    # string parameter
    helpers = {n: next((i for i, t in enumerate(params[n]) if t == "string"), 0) for n, body in funcs.items()
               if (call := MAGE_SH.search(body)) and not any(GO_STRING.fullmatch(a)
                                                             for a in _go_args(body, call.end())[0])}

    def command(args: list[str], skip: int) -> str | None:
        """The command line of a call whose command is argument skip, from its string arguments."""
        words = []
        for a in args[skip:]:
            lit = GO_STRING.fullmatch(a)
            if (value := (lit[1] if lit[1] is not None else lit[2]) if lit else strings.get(a)) is not None:
                words.append(value)
            elif not words:
                return None  # the command itself is not a string the audit reads
        return shlex.join(words) if words else None

    def runs(name: str, seen: frozenset) -> list[str] | None:
        if name in seen or name not in funcs:
            return [] if name in seen else None
        body, out, at = funcs[name], [], 0
        for m in re.finditer(r"\b((?:sh|mg)\.\w+|\w+)\s*\(", body):
            if m.start() < at:
                continue
            args, at = _go_args(body, m.end())
            callee = m[1]
            if MAGE_DEPS.match(body, m.start()):
                for a in args:
                    if a in ("ctx", "context.Background()"):
                        continue
                    if not re.fullmatch(r"\w+", a) or (got := runs(a, seen | {name})) is None:
                        return None
                    out += got
            elif callee.startswith("mg.F") or callee.startswith("mg.") and callee.endswith("Deps"):
                return None
            elif MAGE_SH.match(body, m.start()) or callee in helpers:
                skip = helpers[callee] if callee in helpers else {"sh.RunWith": 1, "sh.RunWithV": 1,
                                                                   "sh.OutputWith": 1, "sh.Exec": 3}.get(callee, 0)
                if (cmd := command(args, skip)) is None:
                    return None
                out.append(cmd)
            elif callee in funcs:
                if (got := runs(callee, seen | {name})) is None:
                    return None
                out += got
                at = m.end()  # its arguments may hold calls too
            else:
                at = m.end()
        return out
    out = []
    for t in targets:
        name = next((n for n in funcs if n.lower() == t and n[:1].isupper()), None)
        if name is None or (got := runs(name, frozenset())) is None:
            return None
        out += [(cmd, None if where == "." else where) for cmd in got]
    return out


def _just(repo: Path, listed: set[str], words: list[str], cwd: str | None) -> list[tuple[str, str | None]] | None:
    """The runs of `just [name=value ...] [recipe [args] ...]`: each recipe's dependencies, then its body lines
    (each in its own shell, in the justfile's directory, like make), from the justfile at or above where it runs
    (`-f`, `-d` read too); no recipe named runs the first. Arguments fill the recipe's parameters, else name
    further recipes. None when the justfile or a recipe named cannot be read, or a body line cannot be filled in."""
    args = re.sub(r"\$\{\{.*?\}\}", "$EXPR", " ".join(words[1:]))
    try:
        args = shlex.split(args)
    except ValueError:
        args = args.split()
    where, justfile, sets, named, i = posixpath.normpath(cwd or "."), None, {}, [], 0
    while i < len(args):
        word = args[i]
        i += 1
        flag, eq, value = word.partition("=")
        if word.startswith("-"):
            if flag in _JUST_VALUED and not eq:
                value, i = (args[i] if i < len(args) else ""), i + 1
            if flag in ("-f", "--justfile"):
                justfile = posixpath.normpath(posixpath.join(where, value))
            elif flag == "--set" and i + 1 < len(args):
                sets[args[i]], i = args[i + 1], i + 2
        elif eq and not named and re.fullmatch(r"[A-Za-z_][\w-]*", flag):
            sets[flag] = value
        else:
            named.append(word)
    if "$" in where + (justfile or ""):
        return None
    path = justfile if justfile in listed else None if justfile else next(
        (p for d in ancestors(where) for p in (in_dir(d, n) for n in JUSTFILES) if p in listed), None)
    lines, _ = _script(repo, path) if path else (None, "")
    if lines is None:
        return None
    recipes = just_recipes("\n".join(lines))
    top = dict(recipes.pop("")[2])
    top.update(sets)
    if not named:
        named = [next((r for r in recipes if r == "default"), next(iter(recipes), None))] if recipes else []
    todo, j = [], 0
    while j < len(named):
        name = named[j]
        j += 1
        if name not in recipes:
            return None
        params, given = recipes[name][2], {}
        for p, default in params:
            if p[:1] in "*+":
                given[p[1:]], j = " ".join(named[j:]) or (default or ""), len(named)
            elif j < len(named):
                given[p], j = named[j], j + 1
            elif default is not None:
                given[p] = default
            else:
                return None
        todo.append((name, given))
    d = posixpath.dirname(path) or "."
    out, seen = [], set()
    while todo:
        name, given = todo.pop(0)
        if name in seen or name not in recipes:
            continue
        seen.add(name)
        deps, body, _ = recipes[name]
        todo[:0] = [(dep, {p: v or "" for p, v in recipes[dep][2]}) for dep in deps if dep in recipes]
        for line in body:
            rendered = _just_render(line, {**top, **given})
            if rendered is None:
                return None
            out += [r for r in tracked(split_commands(rendered, pipes=False), d) if not INSTALL.match(r[0])]
    return out


def _yaml_scalar(text: str) -> str:
    text = _uncomment(text) if text[:1] not in "'\"" else text.strip()
    if len(text) > 1 and text[0] in "'\"" and text[-1] == text[0]:
        return text[1:-1].replace("''", "'") if text[0] == "'" else text[1:-1]
    return text


TASKFILES = ("Taskfile.yml", "Taskfile.yaml", "taskfile.yml", "taskfile.yaml", "Taskfile.dist.yml",
             "Taskfile.dist.yaml")
_TASK_VALUED = {"-d", "--dir", "-t", "--taskfile", "-o", "--output", "-C", "--concurrency", "--interval",
                "--output-group-begin", "--output-group-end", "--sort"}
# go-task flags that run no task: listings, help, a dry run, an up-to-date check
_TASK_INERT = {"-l", "--list", "-a", "--list-all", "--summary", "--version", "--help", "-h", "-i", "--init", "-n",
               "--dry", "--status", "--completion", "--experiments"}
TASK_UNREAD = "{{?}}"  # a template action not rendered: still template text, so never read as a command or folder
_TASK_ACTION = re.compile(r"\{\{(-?)(.*?)(-?)\}\}", re.DOTALL)


class _TaskUnread(Exception):
    """A Taskfile construct the audit does not read; args[0] is the task that holds it."""


@cache
def _task_doc(text: str) -> dict | None:
    """A Taskfile's YAML document, or None when it is not read (yaml_doc's limits) or holds no mapping."""
    try:
        doc = yaml_doc(text)
    except ValueError:
        return None
    return doc if isinstance(doc, dict) else None


_TASK_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|`[^`]*`|\||[^\s|]+')


def _task_arg(tok: str, ctx: dict, missing: str | None = None) -> str | None:
    """A template argument's value: a quoted string, or `.VAR` when ctx knows it as a string (missing when it is
    not set at all); None for anything else (a function such as `OS`, a list)."""
    if tok[:1] in '"`':
        return tok[1:-1].replace('\\"', '"') if tok[0] == '"' else tok[1:-1]
    if re.fullmatch(r"\.\w+", tok):
        if tok[1:] not in ctx:
            return missing
        return ctx[tok[1:]] if isinstance(ctx[tok[1:]], str) else None
    return None


def _task_value(expr: str, ctx: dict) -> str | None:
    """A template pipeline's value: `.VAR` or a quoted string, then `default`, `shellQuote` (`q`) and `trim`
    stages; `default "x" .VAR` too. A variable the task does not know is not rendered (the environment may set
    it), except where `default` replaces it. None for anything else."""
    stages, cur = [], []
    for tok in _TASK_TOKEN.findall(expr):
        if tok == "|":
            stages.append(cur)
            cur = []
        else:
            cur.append(tok)
    stages.append(cur)
    value = None
    for n, words in enumerate(stages):
        if not words:
            return None
        piped = [] if n == 0 else [value]
        then_default = n + 1 < len(stages) and stages[n + 1][:1] == ["default"]
        if n == 0 and len(words) == 1:
            value = _task_arg(words[0], ctx, "" if then_default else None)
        elif words[0] == "default" and len(words) + len(piped) == 3:
            fallback = _task_arg(words[1], ctx)
            got = piped[0] if piped else _task_arg(words[2], ctx, "")
            value = None if fallback is None or got is None else got or fallback
        elif words[0] in ("shellQuote", "q", "trim") and len(words) == 1 and piped:
            value = piped[0].strip() if words[0] == "trim" else piped[0] if re.fullmatch(
                r"[\w./:=@%+,-]+", piped[0]) else shlex.quote(piped[0])
        else:
            return None
        if value is None:
            return None
    return value


def _task_cond(expr: str, ctx: dict) -> bool | None:
    """An `if` condition: `.VAR` (set and not empty), `not .VAR`, `eq`/`ne` of two values; None for anything
    else (a function, a variable not set)."""
    words = _TASK_TOKEN.findall(expr)
    neg = words[:1] == ["not"]
    words = words[1:] if neg else words
    if len(words) == 1 and re.fullmatch(r"\.\w+", words[0]):
        v = ctx.get(words[0][1:])
        return None if v is None else bool(v) != neg
    if len(words) == 3 and words[0] in ("eq", "ne"):
        a, b = (_task_arg(w, ctx) for w in words[1:])
        return None if a is None or b is None else ((a == b) == (words[0] == "eq")) != neg
    return None


def _task_render(text: str, ctx: dict) -> str:
    """Go template text rendered as go-task would with the variables in ctx (name: a string, a list, or None when
    not known). What the audit does not render (a function, a `range`, an unknown condition) becomes TASK_UNREAD,
    once per block. ponytail: a subset of text/template, enough for variables, defaults and `if`."""
    out, frames, pos = [], [], 0  # a frame: [state ("on", "off", "skip"), a branch already taken]
    for m in _TASK_ACTION.finditer(text):
        live = all(f[0] == "on" for f in frames)
        chunk = text[pos:m.start()]
        if m[1]:
            chunk = chunk.rstrip()
        if live:
            out.append(chunk)
        pos = m.end()
        if m[3]:  # `-}}`: the whitespace after it goes
            while pos < len(text) and text[pos].isspace():
                pos += 1
        expr = m[2].strip()
        head = expr.split(None, 1)[0] if expr else ""
        if head in ("if", "range", "with", "block", "define"):
            cond = _task_cond(expr[2:], ctx) if head == "if" and live else None
            if live and cond is None:
                out.append(TASK_UNREAD)
            frames.append(["skip"] if not live or cond is None else ["on" if cond else "off", cond])
        elif head == "else" and frames:
            frame = frames[-1]
            if frame[0] == "skip":
                continue
            rest = expr[4:].strip()
            if frame[1]:
                frame[0] = "off"
            elif rest.startswith("if "):
                cond = _task_cond(rest[3:], ctx)
                if cond is None:
                    if all(f[0] == "on" for f in frames[:-1]):
                        out.append(TASK_UNREAD)
                    frame[0] = "skip"
                else:
                    frame[:] = ["on" if cond else "off", cond]
            else:
                frame[:] = ["on", True]
        elif head == "end" and frames:
            frames.pop()
        elif live and not expr.startswith("/*"):
            value = _task_value(expr, ctx)
            out.append(TASK_UNREAD if value is None else value)
    if all(f[0] == "on" for f in frames):
        out.append(text[pos:])
    return "".join(out)


def _task_vars(raw, ctx: dict, task: str) -> dict:
    """ctx with a `vars:` mapping added in order, each value rendered with the ones before: a string, or a list of
    strings (for a `for:` loop); a `sh:`, `ref:` or `map:` value is not known (None)."""
    ctx = dict(ctx)
    if raw is None:
        return ctx
    if not isinstance(raw, dict):
        raise _TaskUnread(task)
    for k, v in raw.items():
        if isinstance(v, str):
            ctx[k] = _task_render(v, ctx)
        elif isinstance(v, list) and all(isinstance(x, str) for x in v):
            ctx[k] = [_task_render(x, ctx) for x in v]
        else:
            ctx[k] = None
    return ctx


def _task_items(spec, ctx: dict, task: str) -> list[str]:
    """The items of a `for:` loop: a literal list, or `{var: NAME}` of a list variable."""
    if isinstance(spec, list) and all(isinstance(x, str) for x in spec):
        return [_task_render(x, ctx) for x in spec]
    if isinstance(spec, dict) and set(spec) <= {"var", "as"} and isinstance(ctx.get(spec.get("var")), list):
        return ctx[spec["var"]]
    raise _TaskUnread(task)  # `for: sources`, a matrix, a string to split, a variable not known


def _task_read(repo: Path, listed: set[str], words: list[str], cwd: str | None) -> tuple[list | None, str | None]:
    """The runs of go-task's `task [flags] [name ...] [VAR=value ...] [-- args]` (`default` when none is named):
    each task's `deps`, then its `cmds` (a `task:` item runs that task with its `vars`; a `for:` item runs once per
    item of a literal list or a list variable), each line in its own shell in the task's `dir` (the Taskfile's
    directory by default), from the Taskfile in the working directory or above it (`-d`, `-t` read too). A name
    `<ns>:<task>` runs a task of the Taskfile `includes:` names `<ns>`, in the include's `dir` (else where the
    including Taskfile runs). Variables and `if` in the commands are rendered from the vars the Taskfiles set.
    A command whose failure is ignored (`ignore_error: true`) holds no check and is left out. ([] for a listing
    flag such as `--list-all`, which runs no task.) None and the task the audit cannot read when the Taskfile, a
    task named, or a construct in one cannot be read, or a command is named by a template."""
    args, where, taskfile, named, cli, i = words[1:], posixpath.normpath(cwd or "."), None, [], {}, 0
    rest: list[str] = []
    while i < len(args):
        word, i = args[i], i + 1
        if word == "--":
            rest = args[i:]
            break
        flag, eq, value = word.partition("=")
        if word.startswith("-"):
            if flag in _TASK_INERT:
                return [], None
            if flag in _TASK_VALUED and not eq:
                value, i = (args[i] if i < len(args) else ""), i + 1
            if flag in ("-d", "--dir"):
                where = posixpath.normpath(posixpath.join(where, value))
            elif flag in ("-t", "--taskfile"):
                taskfile = posixpath.normpath(posixpath.join(where, value))
        elif eq and re.fullmatch(r"\w+", flag):
            cli[flag] = value
        else:
            named.append(word)
    if "$" in where + (taskfile or "") + "".join(named):
        return None, None
    path = taskfile if taskfile in listed else None if taskfile else next(
        (p for d in ancestors(where) for p in (in_dir(d, n) for n in TASKFILES) if p in listed), None)

    def load(p: str) -> dict | None:
        lines, _ = _script(repo, p) if p in listed else (None, "")
        return None if lines is None else _task_doc("\n".join(lines))
    root = load(path) if path else None
    if root is None or not isinstance(root.get("tasks", {}), dict):
        return None, None
    root_home = posixpath.dirname(path) or "."
    out, seen = [], set()
    special = {"CLI_ARGS": shlex.join(rest), "ROOT_DIR": None, "TASKFILE_DIR": None, "USER_WORKING_DIR": None}

    def scope_of(p: str, doc: dict, home: str, own_dir: bool, base: dict) -> dict:
        """A Taskfile's tasks with the variables they see (its own `vars:` over base) and where they run."""
        return {"path": p, "doc": doc, "home": home, "own_dir": own_dir,
                "vars": _task_vars(doc.get("vars"), base, p)}
    top = scope_of(path, root, root_home, True, {**special, **cli})
    top["vars"].update(cli)  # `task x VAR=value` wins over the Taskfile's vars

    def find(name: str, scope: dict) -> tuple[dict, str, object]:
        if name.startswith(":"):
            return find(name[1:], top)
        tasks = scope["doc"].get("tasks") or {}
        if name in tasks:
            return scope, name, tasks[name]
        for key, task in tasks.items():
            if isinstance(task, dict) and isinstance(task.get("aliases"), list) and name in task["aliases"]:
                return scope, key, task
        for ns, inc in (scope["doc"].get("includes") or {}).items():
            spec = {"taskfile": inc} if isinstance(inc, str) else inc
            if not isinstance(spec, dict) or not isinstance(spec.get("taskfile"), str):
                continue
            names = [ns] + [a for a in spec.get("aliases") or [] if isinstance(a, str)]
            prefix = next((n for n in names if name.startswith(n + ":")), None)
            if prefix is None:
                continue
            if set(spec) - {"taskfile", "dir", "optional", "internal", "aliases", "vars"} or "{{" in str(spec):
                raise _TaskUnread(name)  # `flatten:`, `excludes:`, a templated path
            here = posixpath.dirname(scope["path"]) or "."
            p = posixpath.normpath(posixpath.join(here, spec["taskfile"]))
            if p not in listed:
                p = next((q for q in (in_dir(p, n) for n in TASKFILES) if q in listed), p)
            doc = load(p)
            if doc is None:
                raise _TaskUnread(name)
            own = isinstance(spec.get("dir"), str)
            home = posixpath.normpath(posixpath.join(here, spec["dir"])) if own else scope["home"]
            # the inclusion's vars, then the included Taskfile's own over them
            base = _task_vars(spec.get("vars"), {**top["vars"]}, name)
            try:
                return find(name[len(prefix) + 1:], scope_of(p, doc, home, own and scope["own_dir"], base))
            except _TaskUnread:
                raise _TaskUnread(name) from None  # named as CI calls it (`web:lint`)
        raise _TaskUnread(name)

    def run(name: str, scope: dict, given: dict, depth: int = 0) -> None:
        scope, key, task = find(name, scope)
        label = name
        if depth > 40:
            raise _TaskUnread(label)
        sig = (scope["path"], key, tuple(sorted((k, str(v)) for k, v in given.items())))
        if sig in seen:
            return
        seen.add(sig)
        if isinstance(task, str):
            task = {"cmds": [task]}
        elif isinstance(task, list):
            task = {"cmds": task}
        elif task is None:
            return
        if not isinstance(task, dict):
            raise _TaskUnread(label)
        ctx = _task_vars(task.get("vars"), {**scope["vars"], **given, "TASK": key}, label)
        d = scope["home"]
        if task.get("dir") is not None:
            if not scope["own_dir"] or not isinstance(task["dir"], str):
                raise _TaskUnread(label)  # an included task's dir with no include dir: where it starts is not read
            d = posixpath.normpath(posixpath.join(scope["home"], _task_render(task["dir"], ctx)))
        if "{{" in d:
            raise _TaskUnread(label)
        if truthy(task.get("ignore_error")):
            return  # its commands' failures are ignored: none holds a check
        for kind in ("deps", "cmds"):
            items = task.get(kind) or []
            if isinstance(task.get("cmd"), str) and kind == "cmds":
                items = [task["cmd"]]
            if not isinstance(items, list):
                raise _TaskUnread(label)
            for item in items:
                step(item, kind, scope, ctx, d, label, depth)

    def truthy(v) -> bool:
        return v is True or isinstance(v, str) and v.lower() == "true"

    def step(item, kind: str, scope: dict, ctx: dict, d: str, label: str, depth: int) -> None:
        if isinstance(item, str):
            item = {"task": item} if kind == "deps" else {"cmd": item}
        if not isinstance(item, dict) or set(item) - {"task", "cmd", "vars", "silent", "ignore_error", "platforms",
                                                      "for"} or ("task" in item) == ("cmd" in item):
            raise _TaskUnread(label)  # a `defer:`, a block not placed
        if truthy(item.get("ignore_error")):
            return
        loop = [None] if "for" not in item else _task_items(item["for"], ctx, label)
        as_ = item["for"].get("as", "ITEM") if isinstance(item.get("for"), dict) else "ITEM"
        for it in loop:
            here = ctx if it is None else {**ctx, as_: it}
            if "task" in item:
                if not isinstance(item["task"], str):
                    raise _TaskUnread(label)
                target = _task_render(item["task"], here)
                if "{{" in target:
                    raise _TaskUnread(label)
                passed = _task_vars(item.get("vars"), here, label) if item.get("vars") else {}
                run(target, scope, {k: passed[k] for k in item.get("vars") or {}}, depth + 1)
                continue
            if not isinstance(item["cmd"], str):
                raise _TaskUnread(label)
            runs = tracked(split_commands(_task_render(item["cmd"], here), pipes=False), d)
            if any("{{" in (_bare(words_of(c)) or [""])[0] for c, _ in runs):
                raise _TaskUnread(label)
            out.extend(r for r in runs if not INSTALL.match(r[0]))
    try:
        for n in named or ["default"]:
            run(n, top, {})
    except _TaskUnread as e:
        return None, e.args[0]
    return out, None


def _task(repo: Path, listed: set[str], words: list[str], cwd: str | None) -> list[tuple[str, str | None]] | None:
    """What go-task runs (_task_read), or None when the audit cannot read it."""
    return _task_read(repo, listed, words, cwd)[0]


PRE_COMMIT_CONFIG = ".pre-commit-config.yaml"
_PRE_COMMIT_VALUED = {"--hook-stage", "--from-ref", "--to-ref", "-s", "--source", "-o", "--origin", "-c", "--config",
                      "--color", "--files"}
# languages whose entry is no command line: a regex search (pygrep), an always-failing match (fail), an image
NO_ENTRY_LANGUAGES = {"pygrep", "fail", "docker", "docker_image"}
PY_HOOK_TOOLS = ["ruff", "mypy", "pyright", "basedpyright", "ty", "pylint", "flake8", "lint-imports", "dmypy"]


def pre_commit_hooks(text: str) -> tuple[list[dict], list[str]] | None:
    """The hooks of a .pre-commit-config.yaml, in order: {"repo", "id", and each one-line key of the hook as written
    (`entry`, `args`, `stages`, `language`, `files`, `exclude`, `pass_filenames`)}, a folded or literal `entry`
    joined to one line; and the top-level `default_stages`, then `exclude` (as the list's last item, marked
    "exclude:"). None when a hook cannot be placed in a repo."""
    lines = _block_style(text.splitlines())
    hooks, repo, top, i = [], None, [], 0
    hook_col = None
    while i < len(lines):
        line, i = lines[i], i + 1
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if _indent(line) == 0:
            key, _, value = line.partition(":")
            if key == "default_stages":
                top += [f"stage:{s}" for s in _items(value)]
            elif key in ("exclude", "files") and value.strip():
                # a block scalar (a verbose regex over several lines) is not read: (?! marks it unreadable
                value = value.strip()
                top.append(f"{key}:" + ("(?!" if re.fullmatch(r"[|>][-+0-9]*", value) else _yaml_scalar(value)))
            continue
        if m := re.match(r"(\s*)-\s+repo:\s*(.*)", line):
            repo, hook_col = _yaml_scalar(m[2]), None
            continue
        if m := re.match(r"(\s*)-\s+id:\s*(.*)", line):
            if repo is None:
                return None
            hooks.append({"repo": repo, "id": _yaml_scalar(m[2])})
            hook_col = len(m[1]) + 2
            continue
        if hook_col is not None and hooks and _indent(line) == hook_col and (
                kv := re.fullmatch(r"\s*([\w-]+):\s*(.*)", line)):
            value = kv[2].strip()
            if re.fullmatch(r"[|>][-+0-9]*", value):
                body = []
                while i < len(lines) and (not lines[i].strip() or _indent(lines[i]) > hook_col):
                    body.append(lines[i].strip())
                    i += 1
                value = " ".join(b for b in body if b)
            elif value and value[0] not in "[{":
                value = _yaml_scalar(value)
            hooks[-1][kv[1]] = value
    return hooks, top


def _regex_prefixes(rx: str) -> list[str] | None:
    r"""The directory prefixes a pre-commit `files`/`exclude` regex names (`^backend/`, `^(web|desktop)/.*\.ts$`):
    [""] for one that names no directory (`\.tf$`: the whole repo); None for one the audit does not read."""
    if "(?!" in rx or "(?<!" in rx:
        return None
    if not rx.startswith("^"):
        return [""] if "/" not in rx else None
    m = re.match(r"\^(?:\(((?:[\w.\\-]+/?)(?:\|[\w.\\-]+/?)*)\)/|((?:[\w.-]|\\\.|/)*/))", rx)
    if not m:
        return None
    return [p.replace("\\.", ".").rstrip("/") for p in (m[1] or m[2]).split("|")]


def _hook_paths(listed: set[str], files: str | None, excludes: list[str]) -> list[str] | None:
    r"""The paths a pass-filenames hook is given under --all-files, as directories (`.` for the root): the `files`
    prefixes, less the directory prefixes `exclude` names (their siblings kept, level by level). None when a regex
    is not read. ponytail: an exclude by file name (`\.min\.js$`) only narrows within a directory: not read"""
    inc = _regex_prefixes(files) if files else [""]
    if inc is None:
        return None
    exc = []
    for rx in excludes:
        if rx.startswith("^"):
            got = _regex_prefixes(rx)
            if got is None:
                return None
            exc += [e for e in got if e]
    dirs = _dirs_of(frozenset(listed) if not isinstance(listed, frozenset) else listed)

    def split(p: str) -> list[str]:
        if p in exc:
            return []
        if not any(e.startswith(p + "/" if p else "") for e in exc):
            return [p or "."]
        kids = {(f[len(p) + 1:] if p else f).split("/")[0] for f in listed if not p or f.startswith(p + "/")}
        return [q for k in sorted(kids) for q in split(posixpath.join(p, k) if p else k)]
    return [q for p in inc for q in split(p) if not p or p in dirs or p in listed]


def _pre_commit(repo: Path, listed: set[str], seg: str, words: list[str], cwd: str | None
                ) -> list[tuple[str, str | None]] | None:
    """The commands `pre-commit run` (or `prek run`) runs: each hook's `entry` with its `args`, from the repo's
    .pre-commit-config.yaml, at the repo root; a hook that passes file names is given the directories its
    `files`/`exclude` leave (a hook whose regexes the audit cannot read is left out, so it credits nothing). Hooks
    named by SKIP (in the command's environment, as the pre-commit and prek actions' `env:` set it), not of the
    stage run (`--hook-stage`, default pre-commit), or other than the one hook named, are left out; a published
    hook runs its own entry, which the stacks read by its id, unless the config overrides `entry`. None when the
    config cannot be read or the hooks run are named by an expression."""
    # a GitHub expression (often cut by the && split) that reads the event gives flags (`--from-ref ...` on a
    # pull request); one over matrix, inputs, env or step values may name a hook: not read
    text = " ".join(words[1:])
    if any(re.search(r"\b(?:matrix|inputs|env|steps|needs|vars)\.", e)
           for e in re.findall(r"\$\{\{(.*?)(?:\}\}|$)", text)):
        return None
    args = re.sub(r"\$\{\{.*?(?:\}\}|$)", " ", text).split()
    if args[:1] != ["run"] or PRE_COMMIT_CONFIG not in listed:
        return None
    stage, named, i = "pre-commit", [], 1
    while i < len(args):
        word, i = args[i], i + 1
        flag, eq, value = word.partition("=")
        if word.startswith("-"):
            if flag in _PRE_COMMIT_VALUED and not eq:
                value, i = (args[i] if i < len(args) else ""), i + 1
            if flag == "--hook-stage":
                stage = value
        elif "$" in word:
            return None
        else:
            named.append(word)
    skip = set()
    for m in re.finditer(r"(?<![\w$])SKIP=(?:'([^']*)'|\"([^\"]*)\"|(\S*))", seg):
        value = next(g for g in m.groups() if g is not None)
        if "$" in value:
            return None
        skip |= {s.strip() for s in value.split(",") if s.strip()}
    lines, _ = _script(repo, PRE_COMMIT_CONFIG, shell=False)
    parsed = pre_commit_hooks("\n".join(lines)) if lines is not None else None
    if parsed is None:
        return None
    hooks, top = parsed
    defaults = [t[6:] for t in top if t.startswith("stage:")]
    excludes = [t[8:] for t in top if t.startswith("exclude:")]
    top_files = next((t[6:] for t in top if t.startswith("files:")), None)
    stage = {"commit": "pre-commit", "push": "pre-push"}.get(stage, stage)
    out = []
    for hook in hooks:
        stages = [{"commit": "pre-commit", "push": "pre-push"}.get(s, s) for s in _items(hook.get("stages", ""))
                  or defaults]
        if hook["id"] in skip or (named and hook["id"] not in named and hook.get("alias") not in named) or (
                stages and stage not in stages):  # no stages: every stage, manual too
            continue
        entry = hook.get("entry")
        if not entry or hook.get("language") in NO_ENTRY_LANGUAGES or (hook["repo"] != "local" and "entry" not in hook):
            continue
        if runs_any(entry, PY_HOOK_TOOLS):
            continue  # the Python stack reads these hooks itself, with their scope and its configured checker
        hook_args = hook.get("args", "")
        try:
            entry_words = shlex.split(entry)
        except ValueError:
            continue
        if len(entry_words) > 2 and posixpath.basename(entry_words[0]) in ("bash", "sh") and entry_words[1] == "-c":
            # `bash -c 'cd web && bun run oxlint'`: the string is the script, its `cd` read; what follows
            # it (args, file names) only fills $0 and $@
            out += tracked(split_commands(entry_words[2], pipes=False), None)
            continue
        cmd = entry + (" " + shlex.join(_items(hook_args)) if hook_args else "")
        if hook.get("language") == "script" and not entry.startswith(("./", "/")):
            cmd = "./" + cmd
        if hook.get("pass_filenames", "true").lower() not in FALSE:
            exclude = hook.get("exclude")
            paths = _hook_paths(listed, hook.get("files"), excludes + ([exclude] if exclude else []))
            within = _hook_paths(listed, top_files, []) if top_files else ["."]
            if paths is None or within is None:
                continue
            # the top-level `files` limits every hook: what both let through
            paths = [p for p in paths if any(_under(p, w) for w in within)] + [
                w for w in within for p in paths if w != p and _under(w, p)]
            if not paths:
                continue  # it matches no file: it does not run
            cmd += " " + shlex.join(paths)
        out += tracked(split_commands(cmd, pipes=False), None)
    return out


# cargo subcommands an xtask's argument list starts with (`run_cargo(vec!["clippy", ...])`)
CARGO_SUBS = {"check", "clippy", "test", "build", "llvm-cov", "nextest", "hack", "fmt", "doc", "bench", "insta",
              "udeps", "miri", "rdme", "machete", "deny", "minimal-versions", "rustdoc", "semver-checks"}


def _cargo_alias(repo: Path, listed: set[str], words: list[str], cwd: str | None,
                 depth: int = 3) -> list[tuple[str, str | None]] | None:
    """The runs of a cargo alias (`.cargo/config.toml` `[alias] xtask = "run --package xtask --"`, at or above the
    working directory): the command it stands for, or, for `cargo run -p <crate> -- <task>`, the commands that
    crate's source runs for the task (an xtask, read like a make recipe), written out or through an alias. None when
    the subcommand is no alias and no such `cargo run`."""
    words = [words[0], *words[2:]] if words[1:2] and words[1].startswith("+") else words
    if len(words) < 2 or depth < 1 or "$" in (cwd or ""):
        return None
    alias = None
    for d in ancestors(posixpath.normpath(cwd or ".")):
        for name in (".cargo/config.toml", ".cargo/config"):
            if in_dir(d, name) in listed and isinstance(
                    a := ((_toml(repo, in_dir(d, name)) or {}).get("alias") or {}).get(words[1]), (str, list)):
                alias = a.split() if isinstance(a, str) else [str(w) for w in a]
                break
        if alias is not None:
            break
    # `cargo run -p xtask -- <task>` written out is read as the alias would be; any other crate's source (a whole
    # CLI) is not read for what it runs
    if not alias and not (words[1] == "run" and any(
            words[i] in ("-p", "--package") and words[i + 1] == "xtask" for i in range(len(words) - 1))):
        return None
    full = ["cargo", *alias, *words[2:]] if alias else list(words)
    if full[1] != "run":
        return _cargo_alias(repo, listed, full, cwd, depth - 1) or [(shlex.join(full), cwd)]
    head, _, args = full[2:], None, []
    if "--" in head:
        head, args = head[:head.index("--")], head[head.index("--") + 1:]
    crate = next((head[i + 1] for i, w in enumerate(head[:-1]) if w in ("-p", "--package", "--bin")), None)
    dirs = [posixpath.dirname(f) or "." for f in listed if posixpath.basename(f) == "Cargo.toml"
            and ((_toml(repo, f) or {}).get("package") or {}).get("name") == crate]
    return _xtask_runs(repo, listed, dirs[0], args, cwd) if crate and len(dirs) == 1 else None


def _kebab(name: str) -> str:
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "-", name).lower()


def _rust_block(text: str, at: int) -> str:
    """The text of the `{ ... }` block that opens at or after text[at]."""
    start = text.find("{", at)
    if start == -1:
        return ""
    depth, i = 0, start
    while i < len(text):
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        if depth == 0:
            return text[start:i + 1]
        i += 1
    return text[start:]


def _xtask_runs(repo: Path, listed: set[str], crate: str, args: list[str],
                cwd: str | None) -> list[tuple[str, str | None]] | None:
    """The commands a Rust task-runner crate (an xtask) runs for `<task> [args]`: the task is a clap subcommand
    (an enum variant, kebab-cased, or its `name`/alias) or a string match arm; the functions and `impl` blocks
    its arm reaches (3 hops: a free or `self.` call, a type's impls) are read for string lists that start with a cargo subcommand (`vec!["clippy", ...]`;
    a bare one takes each flag list that follows as its own run), and `cmd("<program>", ...)` calls. None when
    the task is not found. ponytail: a regex read of the source, not a parse; a value built at run time is `_`"""
    task = next((a for a in args if not a.startswith("-")), None)
    texts = []
    for f in sorted(listed):
        if f.endswith(".rs") and _under(f, in_dir(crate, "src")):
            lines, _ = _script(repo, f, shell=False)
            texts.append("\n".join(lines or []))
    text = "\n".join(texts)
    text = re.sub(r"#\[cfg\([^\]]*\)\]\s*\"[^\"]*\",?", "", text)  # an element only some platforms build
    text = re.sub(r"(?m)(^|[,;{(]\s*)//.*$", r"\1", text)
    if not task or "$" in task:
        return None
    arm = None
    if m := re.search(rf'"{re.escape(task)}"\s*(?:\|[^=\n]*)?=>\s*', text):
        arm = text[m.end():m.end() + 400].split("\n")[0]
    owner = None
    for e in re.finditer(r"\benum\s+\w+\s*\{", text):
        body = _rust_block(text, e.start())
        for v in re.finditer(r"((?:#\[[^\]]*\]\s*|///[^\n]*\n\s*)*)\b([A-Z]\w*)\s*(?:\(\s*(\w+)\s*\))?\s*,", body):
            attrs = v[1]
            names = set(re.findall(r'(?:alias|aliases|name)\s*=\s*(?:\[[^\]]*\]|"[^"]*")', attrs))
            given = re.search(r'\bname\s*=\s*"([^"]*)"', attrs)
            names = {given[1] if given else _kebab(v[2])} | {
                a for n in names if "alias" in n.split("=")[0] for a in re.findall(r'"([^"]*)"', n)}
            if task in names and (m := re.search(rf"::{v[2]}\b[^=\n]*=>\s*", text)):
                arm, owner = text[m.end():m.end() + 400].split("\n")[0], v[3]
                break
    if arm is None:
        return None
    fns = {m[1]: m.start() for m in re.finditer(r"\bfn\s+(\w+)\s*[<(]", text)}
    dup = {n for n in fns if len(re.findall(rf"\bfn\s+{n}\s*[<(]", text)) > 1}

    def impls(t: str) -> list[str]:
        return [_rust_block(text, m.start()) for m in re.finditer(rf"\bimpl\b[^{{;]*?\b{t}\s*\{{", text)]
    bodies, todo, seen = [], [(arm, 3)] + [(b, 3) for b in (impls(owner) if owner else [])], set()
    while todo:
        body, hops = todo.pop(0)
        bodies.append(body)
        if hops == 0:
            continue
        for name in dict.fromkeys(re.findall(r"(?:(?<![.\w])|(?<=self\.))(\w+)\s*(?:\(|\{|::|\.run\b)", body)):
            if name in seen:
                continue
            seen.add(name)
            if name in fns and name not in dup:
                todo.append((_rust_block(text, fns[name]), hops - 1))
            elif name[:1].isupper():
                todo += [(b, hops - 1) for b in impls(name)]
    out, bare, used = [], None, False
    for body in bodies:
        for m in re.finditer(r'(?<!#)(?:\bcmd!?\(\s*"([\w.-]+)"\s*,?\s*)?\[([^\[\]]*)\]|\bcmd!?\(\s*"([\w.-]+)"', body):
            if m[3]:
                out.append(m[3]) if m[3] != "cargo" else None
                continue
            items = re.findall(r'(?:[^,"(]|\([^)]*\)|"[^"]*")+', m[2])
            items = [w.strip() for w in items if w.strip()]
            words = [w[1:-1] if re.fullmatch(r'"[^"]*"', w) else "_" for w in items]
            if not words or all(w == "_" for w in words):
                continue
            if m[1] and m[1] != "cargo":
                out.append(shlex.join([m[1], *words]))
            elif words[0] in CARGO_SUBS:
                if bare and not used:
                    out.append(f"cargo {bare}")
                bare, used = (words[0] if len(words) == 1 else None), False
                if not bare:
                    out.append(shlex.join(["cargo", *words]))
            elif bare and words[0].startswith("-") and words[0] != "--":
                out.append(shlex.join(["cargo", bare, *words]))
                used = True
        if bare and not used:
            out.append(f"cargo {bare}")
        bare = None
    return [(c, cwd) for c in dict.fromkeys(out)]


_DOCKER_VALUED = {"-f", "--file", "-t", "--tag", "--build-arg", "--target", "--platform", "--label", "--cache-from",
                  "--cache-to", "--secret", "--ssh", "-o", "--output", "--progress", "--network", "--build-context",
                  "--builder", "--iidfile", "--metadata-file", "--annotation", "--attest", "--shm-size", "--ulimit",
                  "--add-host", "--allow"}
# (command, working directory) runs read from a Dockerfile's RUN lines, and what they were followed to: they count
# as evidence of a check, never as a command the audit cannot read (an image build's `apk add` or `pnpm build` makes
# no check unknown). ponytail: process-wide and keyed by the run, so a workflow step with the same text and directory
# is not opaque either: at worst a fail, never a pass
DOCKER_RUNS: set[tuple[str, str | None]] = set()


def _docker_build(repo: Path, listed: set[str], words: list[str], cwd: str | None) -> list[tuple[str, str | None]] | None:
    """The runs of the in-repo Dockerfile a `docker build` (`docker buildx build`, `docker image build`) builds,
    each RUN in the repo directory its WORKDIR holds by a COPY or ADD from the build context (`COPY . .`, then
    `WORKDIR /app/apps/monitoring`: apps/monitoring). A RUN whose directory no copy maps is left out; a RUN here-
    document's body is its script. None for any other command, and when the Dockerfile or context cannot be read."""
    sub = 2 if words[1:2] in (["build"], ["image"]) else 3 if words[1:3] == ["buildx", "build"] else None
    if sub is None or words[1:2] == ["image"] and words[2:3] != ["build"]:
        return None
    sub += words[1:2] == ["image"]
    dockerfile, ctx, i = None, None, sub
    while i < len(words):
        flag, eq, value = words[i].partition("=")
        if flag in ("-f", "--file"):
            dockerfile = value if eq else (words[i + 1] if i + 1 < len(words) else None)
        if flag.startswith("-"):
            i += 1 + (flag in _DOCKER_VALUED and not eq)
            continue
        ctx = ctx or words[i]
        i += 1
    here = posixpath.normpath(cwd or ".")
    if ctx is None or "$" in here or "://" in ctx or ctx == "-" or "$" in ctx or dockerfile and "$" in dockerfile:
        return None
    context = posixpath.normpath(posixpath.join(here, ctx))
    path = posixpath.normpath(posixpath.join(here, dockerfile) if dockerfile else in_dir(context, "Dockerfile"))
    lines, _ = _script(repo, path, shell=False) if path in listed else (None, "")
    if lines is None or context.startswith(".."):
        return None
    out: list[tuple[str, str | None]] = []
    workdir, copies = "/", []  # copies: (container directory, repo directory)
    logical, n = [], 0
    while n < len(lines):  # join `\` continuations; a RUN here-document's body follows its line
        line = lines[n].rstrip()
        n += 1
        while line.endswith("\\") and n < len(lines):
            line, n = line[:-1] + " " + lines[n].strip(), n + 1
        body = None
        if (m := HEREDOC.search(line)) and re.match(r"\s*RUN\b", line, re.IGNORECASE):
            start = n
            while n < len(lines) and lines[n].strip() != m[2]:
                n += 1
            body, n = "\n".join(lines[start:n]), n + 1
        logical.append((line.strip(), body))
    for line, body in logical:
        m = re.match(r"(\w+)\s+(.*)", line)
        if not m or line.startswith("#"):
            continue
        op, rest = m[1].upper(), m[2].strip()
        args = [w for w in words_of(rest) if not w.startswith("--")]
        if op == "FROM":
            workdir, copies = "/", []
        elif op == "WORKDIR" and args:
            workdir = posixpath.normpath(posixpath.join(workdir, args[0]))
        elif op in ("COPY", "ADD") and len(args) >= 2 and not re.search(r"--from[=\s]", rest):
            dest = posixpath.normpath(posixpath.join(workdir, args[-1]))
            for src in args[:-1]:
                d = posixpath.normpath(posixpath.join(context, src))
                if d == "." or d in _dirs_of(listed):  # a directory of the context: its files go under dest
                    copies.append((dest, d))
        elif op == "RUN":
            script = body if body is not None else (
                shlex.join(_json_list(rest)) if rest.startswith("[") and _json_list(rest) else
                re.sub(r"^(?:--\S+\s+)*", "", rest))
            # the longest copy whose container directory holds the WORKDIR
            hit = max(((dest, d) for dest, d in copies if workdir == dest or workdir.startswith(dest.rstrip("/") + "/")),
                      key=lambda c: len(c[0]), default=None)
            if hit is None:
                continue
            rel = posixpath.relpath(workdir, hit[0])
            where = posixpath.normpath(posixpath.join(hit[1], rel))
            out += [r for r in tracked(split_commands(script, pipes=False), None if where == "." else where)
                    if not INSTALL.match(r[0])]
    DOCKER_RUNS.update(out)
    return out


def _json_list(text: str) -> list[str] | None:
    """A Dockerfile exec-form argument list (`["go", "build"]`), else None."""
    try:
        got = json.loads(text)
    except ValueError:
        return None
    return got if isinstance(got, list) and all(isinstance(w, str) for w in got) else None


def _dirs_of(listed) -> frozenset[str]:
    return _dirs_cached(listed) if isinstance(listed, frozenset) else _dirs_cached.__wrapped__(listed)


@cache
def _dirs_cached(listed: frozenset[str]) -> frozenset[str]:
    return frozenset(f.rsplit("/", n)[0] for f in listed for n in range(1, f.count("/") + 1))
