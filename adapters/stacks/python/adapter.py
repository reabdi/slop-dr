"""Python stack: Ruff/flake8/pylint linting and mypy/pyright/basedpyright/ty/pyrefly type checking, read statically from
config files."""
import ast
import configparser
import fnmatch
import posixpath
import re
import shlex
import tomllib
from pathlib import Path

from slopdr import jsonc
from slopdr.adapters import (CI_TOOLS, _hatch_envs, _hatch_script, _hatch_scripts, TEST_RUNNERS, ast_grep_rules, banned_api_rules, below_root, ci_runs, command_reaches, follow_scripts, in_dir,
                             lookup_dirs, make_rules, mentions, owned_files, runs_any, runs_token, scope_reaches,
                             segments, tool_at)
from slopdr.semgrep import glob_hit, semgrep_rules

SKIP_DIRS = {".venv", "venv", "node_modules"}
MARKERS = {"pyproject.toml", "setup.py", "setup.cfg", "requirements.txt"}


def detect(repo: Path, files: list[str]) -> list[dict]:
    """Each directory with a Python build or requirements file, outermost first; the repository root does not
    swallow a nested one, which has its own build."""
    files = [f for f in files if not SKIP_DIRS & set(f.split("/")[:-1])]
    listed = set(files)

    def module(f: str) -> bool:
        """A setup.py inside a package (an `__init__.py` beside it) that calls no setup(): a module (a
        `cli/setup.py` subcommand), not a build file."""
        d = posixpath.dirname(f)
        return posixpath.basename(f) == "setup.py" and posixpath.join(d, "__init__.py") in listed and not re.search(
            r"\bsetup\s*\(", (Path(repo) / f).read_text(encoding="utf-8-sig", errors="replace"))
    dirs = {posixpath.dirname(f) or "." for f in files if posixpath.basename(f) in MARKERS and not module(f)}
    roots = []
    for d in sorted(dirs, key=lambda d: (d.count("/"), d)):
        if not any(r != "." and d.startswith(r + "/") for r in roots):
            roots.append(d)
    return [{"root": r, "stack": "python"} for r in sorted(roots)]


def _dig(value, *keys):
    for key in keys:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def _ini(text: str | None) -> configparser.ConfigParser | None:
    if text is None:
        return None
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read_string(text)
    except configparser.Error:
        return None
    return parser


def _make_targets(text: str | None) -> dict[str, str]:
    """Target name -> its recipe commands, one per line."""
    return {name: "\n".join(cmds) for name, (_, cmds) in make_rules(text).items()}


def _first(values):
    return next((v for v in values if v is not None), None)


def _names(value) -> list[str]:
    """A config list: a TOML array or string, or an INI value split on commas and newlines."""
    if isinstance(value, str):
        return [v.strip() for v in re.split(r"[,\n]", value) if v.strip()]
    return [v for v in value if isinstance(v, str) and v.strip()] if isinstance(value, list) else []


def _ty_exclude(pattern: str) -> tuple[str, ...]:
    """ty's `src.exclude` is gitignore-like: `./dir/`, `dir/` and `dir` name the folder and everything below it.
    A `!` re-include and a wildcard pattern stay as written."""
    if pattern.startswith("!"):
        return (pattern,)
    bare = pattern.removeprefix("./").rstrip("/")
    return (bare,) if not bare or any(c in bare for c in "*?[") else (bare, bare + "/**")


def _scope(d: str, name: str, stated: list[tuple[str, str, object]]) -> dict | None:
    """The scope a config file states (see adapters.scope_reaches), or None when it states none."""
    stated = [(key, kind, _names(value)) for key, kind, value in stated]
    stated = [s for s in stated if s[2]]
    return {"file": in_dir(d, name), "dir": d, "stated": stated} if stated else None


MYPY_SCOPE = (("files", "path"), ("packages", "package"), ("modules", "package"))


def _named(text: str, tools: list[str]) -> bool:
    """A wrapper config names one of the tools, also as part of a hyphenated id: pre-commit hooks are named
    ruff-check, ruff-format, or come from ruff-pre-commit and mirrors-mypy. "ruffle" is not ruff."""
    return any(re.search(rf"(?<![\w.]){re.escape(t)}(?![\w.])", text) for t in tools)


TOOL_WORDS = {"import-linter": ["import-linter", "lint-imports"], "ty": ["ty"],
              "flake8": ["flake8", "flake8p"]}  # else the tool's own name
NOX_RUNS = {"run", "run_install", "run_always"}
NOX_SELECT = {"-s", "-e", "--session", "--sessions"}
POSARGS = "{posargs}"  # marks a session command that takes session.posargs


def _strings(node) -> list[str]:
    return [n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)]


def _nox_sessions(text: str) -> dict[str, str] | None:
    """Session name (the `name=` of @nox.session, else the function's) -> the words its body runs: the string
    arguments of session.run / run_install / run_always, or every string of the body when one of those calls
    builds its arguments elsewhere (`session.run(*cmd)`). None when the noxfile does not parse."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    out = {}
    fns = [fn for fn in ast.walk(tree) if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))]
    helpers = {fn.name: fn for fn in tree.body if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))}
    for fn in fns:
        for dec in fn.decorator_list:
            target = dec.func if isinstance(dec, ast.Call) else dec
            if getattr(target, "attr", getattr(target, "id", None)) != "session":
                continue
            name = next((k.value.value for k in getattr(dec, "keywords", [])
                         if k.arg == "name" and isinstance(k.value, ast.Constant)), fn.name)
            # the body and the noxfile's own functions it calls, at any depth (`_tests(session, ...)`)
            body, todo = [], [fn]
            while todo:
                body.append(node := todo.pop())
                todo += [h for c in ast.walk(node) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)
                         and (h := helpers.get(c.func.id)) is not None and h not in body and h not in todo]
            calls = [c for node in body for c in ast.walk(node)
                     if isinstance(c, ast.Call) and getattr(c.func, "attr", None) in NOX_RUNS]
            built = any(not isinstance(a, (ast.Constant, ast.List, ast.Tuple)) for c in calls for a in c.args)
            if built:  # each string, and each list of strings as one command (`cmd = ["python", "-m", "pytest"]`)
                lines = [" ".join(w) for node in body for seq in ast.walk(node) if isinstance(seq, (ast.List, ast.Tuple))
                         and seq.elts and len(w := _strings(seq)) == len(seq.elts)]
                lines += [s for node in body for s in _strings(node)]
            else:
                lines = [" ".join(s for a in c.args for s in _strings(a)) for c in calls]
            if any(isinstance(n, ast.Attribute) and n.attr == "posargs" for node in body for n in ast.walk(node)):
                lines = [f"{line} {POSARGS}" for line in lines]  # what follows `--` on the nox command line
            out[str(name)] = "\n".join(lines)
    return out


def _paths_reach(line: str, cwd: str | None, files: list[str], owned: list[str]) -> bool:
    """A test command's path arguments (words naming a file or directory of the repo, from cwd or the root) hold
    an owned file, or it names none, so it runs from where it starts."""
    base = posixpath.normpath(cwd or ".") if cwd and "$" not in cwd else "."
    known = set(files) | {f.rsplit("/", n)[0] for f in files for n in range(1, f.count("/") + 1)}
    paths = [p for w in line.split()[1:] if not w.startswith("-") for d in dict.fromkeys((base, "."))
             if (p := posixpath.normpath(posixpath.join(d, w.split("::")[0]))) in known and p != "."]
    return not paths or any(f == p or f.startswith(p + "/") for p in paths for f in owned)


def _with_posargs(line: str, cmd: str) -> str:
    """A session's command with POSARGS replaced by the words after `--` of the nox command CI runs."""
    view = next((v for seg in segments(re.sub(r"\$\{\{.*?\}\}", "$", cmd)) if (v := tool_at(seg, "nox"))), [])
    return line.replace(POSARGS, shlex.join(view[view.index("--") + 1:]) if "--" in view else "").strip()


def _nox_selected(cmd: str, sessions: dict[str, str]) -> list[str] | None:
    """The sessions a CI command's nox run selects with -s / -e / --session(s) (a name also selects its
    `-<python>` and `(<params>)` variants; a `${{ }}` in it matches on the text before), all of them when it names
    none, or None when the command runs no nox."""
    view = next((v for seg in segments(re.sub(r"\$\{\{.*?\}\}", "$", cmd)) if (v := tool_at(seg, "nox"))), None)
    if view is None:
        return None
    names, taking = [], False
    for word in view[1:]:
        if word == "--":
            break
        flag, eq, value = word.partition("=")
        if flag in NOX_SELECT:
            taking = not eq
            names += [value] if eq else []
        elif word.startswith("-"):
            taking = False
        elif taking:
            names.append(word)
    if not names:
        return list(sessions)

    def picks(name: str, s: str) -> bool:
        if "$" in name:
            head = name.split("$")[0]
            return (s + "-").startswith(head) or head.startswith((s + "-", s + "("))
        return name == s or name.startswith((s + "-", s + "("))
    return [s for s in sessions if any(picks(n, s) for n in names)]


def _scalar(value: str) -> str:
    """A one-line YAML scalar: quoted ('' is a quote, "\\\\" a backslash) or plain (a ` #` starts a comment)."""
    if m := re.match(r"'((?:[^']|'')*)'", value):
        return m[1].replace("''", "'")
    if m := re.match(r'"((?:[^"\\]|\\.)*)"', value):
        return m[1].replace("\\\\", "\\")
    return re.split(r"\s+#", value)[0].strip()


def _yaml_key(lines: list[str], col: int, key: str) -> str | None:
    """The value of `key:` written at column col (after an optional `- `), with `|` and `>` block scalars."""
    for i, line in enumerate(lines):
        m = re.match(rf"(\s*(?:-\s+)?){key}:(?:\s+(.*))?$", line)
        if not m or len(m[1]) != col:
            continue
        value = (m[2] or "").strip()
        if value[:1] not in ("|", ">"):
            return _scalar(value)
        body = []
        for nxt in lines[i + 1:]:
            if nxt.strip() and len(nxt) - len(nxt.lstrip()) <= col:
                break
            body.append(nxt)
        cut = min((len(b) - len(b.lstrip()) for b in body if b.strip()), default=0)
        return ("\n" if value[0] == "|" else " ").join(b[cut:] for b in body).strip()
    return None


def _hooks(text: str) -> list[tuple[str, list[tuple[str, str]]]]:
    """Each hook of a .pre-commit-config.yaml: (its text with its repo line, [(files, exclude)] of the config and
    the hook). A config the reader cannot split into hooks is one unscoped hook."""
    lines = text.splitlines()
    top = (_yaml_key(lines, 0, "files") or "", _yaml_key(lines, 0, "exclude") or "")
    out, repo, item, hooks_at = [], "", None, None
    for i, line in enumerate(lines + ["end:"]):
        indent = len(line) - len(line.lstrip())
        if item is not None and line.strip() and indent <= item[0]:
            block = lines[item[1]:i]
            col = len(re.match(r"\s*-\s+", block[0])[0])  # `- id:` and `-   id:` alike
            out.append((repo + "\n" + "\n".join(block),
                        [top, (_yaml_key(block, col, "files") or "", _yaml_key(block, col, "exclude") or "")]))
            item = None
        if m := re.match(r"\s*-\s+repo:\s*(.*)", line):
            repo, hooks_at = m[1], None
        elif m := re.match(r"(\s*)hooks:\s*$", line):
            hooks_at = len(m[1])
        elif item is None and hooks_at is not None and re.match(r"\s*-\s", line) and indent >= hooks_at:
            item = (indent, i)
        elif line.strip() and hooks_at is not None and indent <= hooks_at and not line.lstrip().startswith("#"):
            hooks_at = None
    return out or [(text, [])]


def _yaml_list(lines: list[str], col: int, key: str) -> list[str]:
    """The strings of `key:` at column col: a flow list, a scalar, or a block list of `- item` lines below it."""
    value = _yaml_key(lines, col, key)
    if value:
        return [v.strip().strip("'\"") for v in value.strip("[]").split(",") if v.strip()]
    at = next((i for i, line in enumerate(lines) if re.match(rf"\s*(?:-\s+)?{key}:\s*(#.*)?$", line)), None)
    out = []
    for line in lines[at + 1:] if at is not None else []:
        if not (m := re.match(r"\s*-\s+(.*)", line)) or len(line) - len(line.lstrip()) < col:
            break
        out.append(_scalar(m[1]))
    return out


def _hook_entry(text: str) -> str | None:
    """The command a hook (as _hooks gives it) states in `entry`, with a `bash -c` / `sh -c` script unwrapped, or
    None when it states none (a remote hook then runs what its id names)."""
    lines = text.split("\n")[1:]
    m = re.match(r"\s*-\s+", lines[0]) if lines else None
    if m is None or (entry := _yaml_key(lines, len(m[0]), "entry")) is None:
        return None
    try:
        words = shlex.split(entry)
    except ValueError:
        return entry
    if len(words) > 2 and posixpath.basename(words[0]) in ("bash", "sh") and words[1] == "-c":
        return words[2]
    return entry


def _hook_command(text: str) -> str | None:
    """A hook's `entry` with its `args` appended, as pre-commit runs it (a `bash -c` entry stays unwrapped, without
    args), or None when it states no entry."""
    entry = _hook_entry(text)
    lines = text.split("\n")[1:]
    if entry is None or not (m := re.match(r"\s*-\s+", lines[0])) or entry != _yaml_key(lines, len(m[0]), "entry"):
        return entry
    return " ".join([entry] + [shlex.quote(a) for a in _yaml_list(lines, len(m[0]), "args")])


def _hook_runs(text: str, tools: list[str], by_name=_named, script=None) -> bool:
    """A hook runs one of the tools: its `entry` runs it in command position when it states one (a `repo: local`
    hook, or a remote one whose entry is replaced, as `bash -c "export ..."` replaces mypy), else its id or repo
    names it. script(path) gives the text of a repo file, or None: an entry word naming a .py or .sh script of the
    repo whose text names the tool also counts (`uv run dev/ruff.py`, which runs `python -m ruff`)."""
    # ponytail: the script is searched for the tool's name, not read as code; follow its commands if that misleads
    entry = _hook_entry(text)
    if entry is None:
        return by_name(text, tools)
    return runs_any(entry, tools) or script is not None and any(
        w.endswith((".py", ".sh")) and (body := script(w.removeprefix("./"))) is not None and _named(body, tools)
        for w in entry.split())


# pre-commit's identify tags of a Python file; a hook's `types` must all be among them, `types_or` one of them
# ponytail: executable and non-executable are both listed, so `types: [executable, non-executable]` reads as Python
PY_TAGS = ({"file", "text", "python", "executable", "non-executable"}, {"file", "text", "pyi", "non-executable"})


def _local_pygrep(text: str, owned_py: list[str], scope: list[tuple[str, str]], python_only: bool = True) -> bool:
    """A hook (as _hooks gives it) is a `repo: local` pygrep hook, which fails on any line its entry matches, that
    runs on some of owned_py: not negated (`--negate` requires the match), its `types`/`types_or` (when set) taking
    Python files, and its files/exclude reaching one. python_only: the types must name python or pyi (a ban on
    text in every file, `types: [text]`, is a project rule but no Python API ban)."""
    repo, *lines = text.split("\n")
    if _scalar(repo) != "local" or not lines or not (m := re.match(r"\s*-\s+", lines[0])):
        return False
    col = len(m[0])
    types, types_or = set(_yaml_list(lines, col, "types")), set(_yaml_list(lines, col, "types_or"))
    takes_py = any(types <= tags and (not types_or or types_or & tags) for tags in PY_TAGS)
    entry = _yaml_key(lines, col, "entry") or ""
    # ponytail: a word test, not a regex parser; read the pattern if a byte-and-word hook turns up
    words = re.sub(r"\\x\w\w|\\u\w{4}|\\.|\[[^\]]*\]", "", entry)  # escapes and character classes dropped
    if python_only:
        # a ban of an API names it: a pattern with no word (double backticks) is formatting
        takes_py = (not types | types_or or bool({"python", "pyi"} & (types | types_or))) and re.search(
            r"[A-Za-z_]{2}", words) is not None
    elif not {"python", "pyi"} & (types | types_or):
        # a hook over every text file is a project rule when its pattern names a word (a ban of `WIP`); one that
        # matches only escaped bytes (an invisible-Unicode check) is generic hygiene
        takes_py = takes_py and re.search(r"[A-Za-z]{2}", words) is not None
    return (_yaml_key(lines, col, "language") == "pygrep" and bool(entry)
            and "--negate" not in text and takes_py and bool(owned_py) and _reaches(scope, owned_py))


def _reaches(scope: list[tuple[str, str]], owned: list[str]) -> bool:
    """A hook's files/exclude regexes (searched, as pre-commit does) let it run on some owned file. A pattern
    the reader cannot compile counts as reaching."""
    try:
        compiled = [(re.compile(files), re.compile(exclude) if exclude else None) for files, exclude in scope]
    except re.error:
        return True
    return not owned or any(all(f_re.search(f) and not (x_re and x_re.search(f)) for f_re, x_re in compiled)
                            for f in owned)


def _ruff_exempt(table, d: str, py: list[str], code: str = "TID251") -> bool:
    """A ruff table's per-file-ignores (and extend-, under `lint` or legacy top level) turn `code` off for every one
    of py (and there is one). Patterns are relative to the config's directory d; a `*` crosses `/` (ruff's globset)
    and a pattern also matches the file name. A `!` negated pattern turns it off for the files it does not match."""
    ignores = [(pat, codes) for t in (table, _dig(table, "lint")) for key in ("per-file-ignores", "extend-per-file-ignores")
               if isinstance(m := _dig(t, key), dict)
               for pat, codes in m.items() if isinstance(codes, list)]
    off = [(pat.removeprefix("!").removeprefix("./"), pat.startswith("!")) for pat, codes in ignores
           if any(isinstance(c, str) and (c == "ALL" or code.startswith(c)) for c in codes)]
    rel = [f[len(d) + 1:] if d != "." else f for f in py if d == "." or f.startswith(d + "/")]
    def match(f: str, p: str) -> bool:  # `!backend/{app,ee}/**`: globset's `{a,b}` alternatives
        return any(fnmatch.fnmatchcase(f, g) or fnmatch.fnmatchcase(posixpath.basename(f), g) for g in _braces(p))
    return bool(off) and bool(py) and len(rel) == len(py) and all(
        any(match(f, p) != negated for p, negated in off) for f in rel)


def _braces(glob: str) -> list[str]:
    """A glob with its `{a,b}` alternatives expanded."""
    found = re.search(r"\{([^{}]*)\}", glob)
    return [g for alt in found[1].split(",") for g in _braces(glob[:found.start()] + alt + glob[found.end():])
            ] if found else [glob]


def _ruff_on(table, code: str) -> bool:
    """A ruff table selects `code` (select / extend-select, under `lint` or legacy top level, `ALL` or a prefix of the
    same linter) and does not ignore it. ponytail: a prefix must start with the linter's own letters, so `I` (isort)
    never selects ICN; ruff's real selector table would be exact."""
    def listed(key):
        return [c for t in (table, _dig(table, "lint")) if isinstance(v := _dig(t, key), list) for c in v
                if isinstance(c, str) and (c == "ALL" or code.startswith(c) and c.startswith(code.rstrip("0123456789")))]
    return bool(listed("select") or listed("extend-select")) and not listed("ignore")


def _cli_select(cmd: str) -> dict:
    """A ruff command line's `--select` / `--extend-select` / `--ignore` as a table _ruff_on reads; no `--select`
    keeps the config's (as `ALL` here, the config having been read already)."""
    def values(flag):
        return [c for m in re.finditer(rf"(?:^|\s){flag}(?:=|\s+)['\"]?([\w,]+)", cmd) for c in m[1].split(",")]
    return {"select": values("--select") or ["ALL"], "extend-select": values("--extend-select"),
            "ignore": values("--ignore") + values("--extend-ignore")}


def _entry_reaches(text: str, owned: list[str], files: list[str]) -> bool:
    """A hook (as _hooks gives it) with `pass_filenames: false` runs its entry and args as written, so a known tool
    there reaches only what its path arguments do (`mypy typer`); a hook given the changed files reaches them."""
    lines = text.split("\n")[1:]
    if not lines or not (m := re.match(r"\s*-\s+", lines[0])):
        return True
    col = len(m[0])
    if (_yaml_key(lines, col, "pass_filenames") or "").lower() != "false" or not (entry := _yaml_key(lines, col, "entry")):
        return True
    cmd = " ".join([entry] + [shlex.quote(a) for a in _yaml_list(lines, col, "args")])
    found = [t for t in CI_TOOLS if tool_at(cmd, t) is not None]
    return not found or any(command_reaches(cmd, None, t, owned, files) for t in found)


def _excluded(overrides, py: list[str]) -> list[str] | None:
    """The entries of a pyright / ty exclude (overrides as typechecker_at gives them: file, dir, patterns) that hit
    py, as written (`dir` stands for `dir` and `dir/**`), when together they cover every one of py; else None."""
    _, ty_dir, excluded = overrides or (None, ".", [])
    excluded = [q for p in excluded for q in _ty_exclude(p)]
    # ponytail: a `!` re-include is not read, so an exclude list holding one never rules the component out
    rel = [f[len(ty_dir) + 1:] if ty_dir != "." else f for f in py]
    if excluded and rel and not any(p.startswith("!") for p in excluded) and \
            all(any(glob_hit(p, f) for p in excluded) for f in rel):
        return list(dict.fromkeys(p.removesuffix("/**") for p in excluded if any(glob_hit(p, f) for f in rel)))
    return None


def _module_match(pattern: str, path: str) -> bool:
    """A mypy override module pattern matches a file under any source root, as mypy's config docs define it:
    pkg.sub.* is the package pkg/sub/ and everything in it, pkg.sub only that module (pkg/sub.py or
    pkg/sub/__init__.py), and an inner * zero or more names."""
    parts = pattern.strip().split(".")
    star = parts[-1] == "*"
    body = "".join("(?:[^/]+/)*" if p == "*" else re.escape(p) + "/" for p in (parts[:-1] if star else parts))
    end = "" if star else r"(?:\.pyi?|/__init__\.pyi?)$"
    return re.search(f"(^|/){body if star else body[:-1]}{end}", path) is not None


# mypy per-module settings that switch strict checking off, with the value that does
RELAX = {"strict": False, "disallow_untyped_defs": False, "disallow_incomplete_defs": False,
         "check_untyped_defs": False, "ignore_errors": True}


# The flags `strict` turns on, as config keys with the value that switches each back off. Checked against mypy
# 2.4.1's `--strict` docs: --disallow-any-generics, --disallow-subclassing-any, --disallow-untyped-calls,
# --disallow-untyped-defs, --disallow-incomplete-defs, --check-untyped-defs, --disallow-untyped-decorators,
# --warn-redundant-casts, --warn-unused-ignores, --warn-return-any, --no-implicit-reexport, --strict-equality,
# --extra-checks. --no-implicit-reexport is `implicit_reexport = true` in a config file.
STRICT_FLAGS = {**dict.fromkeys(("disallow_any_generics", "disallow_subclassing_any", "disallow_untyped_calls",
                                 "disallow_untyped_defs", "disallow_incomplete_defs", "check_untyped_defs",
                                 "disallow_untyped_decorators", "warn_redundant_casts", "warn_unused_ignores",
                                 "warn_return_any", "no_implicit_reexport", "strict_equality", "extra_checks"), False),
                "implicit_reexport": True}


def _flag(section, flag):
    """A boolean of a mypy section (a TOML table or an INI section), or None when it is unset or not a boolean."""
    value = section.get(flag)
    if isinstance(value, str):
        value = configparser.ConfigParser.BOOLEAN_STATES.get(value.strip().lower())
    return value if isinstance(value, bool) else None


def _top_relaxed(section) -> list[str]:
    """`flag = value` for each strict flag a mypy top-level section (a TOML table or an INI section) switches off.
    warn_redundant_casts reports a cast that changes nothing and checks no types: not counted."""
    return [f"{flag} = {str(off).lower()}" for flag, off in STRICT_FLAGS.items() if _flag(section, flag) is off
            and flag != "warn_redundant_casts"]


def _top_missing(section) -> list[str]:
    """The flags `--strict` turns on that a mypy top-level section without
    `strict = true` leaves unset, in mypy's order."""
    if _flag(section, "strict") is True:
        return []
    reexport = _flag(section, "no_implicit_reexport") is True or _flag(section, "implicit_reexport") is False
    return [flag for flag, off in STRICT_FLAGS.items() if off is False and _flag(section, flag) is not True
            and (flag != "no_implicit_reexport" or not reexport)]


def _strict_at(section) -> bool:
    """A mypy top-level section turns strict mode on: `strict = true`, or every flag `--strict` turns on set one by
    one (mypy reads `no_<flag>` as the inverse of `<flag>`, so either reexport spelling counts)."""
    # ponytail: `allow_<x> = false` spellings of the disallow_* flags are not read, so such a config stays not strict
    reexport = _flag(section, "no_implicit_reexport") is True or _flag(section, "implicit_reexport") is False
    return _flag(section, "strict") is True or reexport and all(
        _flag(section, flag) is True for flag, off in STRICT_FLAGS.items() if off is False and "reexport" not in flag)


def _strict_on(flags: dict) -> bool:
    """A mypy override turns strict on for its modules: `strict = true` (mypy applies it to the whole run, so its
    modules are strict at least), or every per-module flag `--strict` turns on (warn_redundant_casts is global)."""
    return flags.get("strict") is True or (flags.get("no_implicit_reexport") is True or
                                           flags.get("implicit_reexport") is False) and all(
        flags.get(flag) is True for flag, off in STRICT_FLAGS.items()
        if off is False and "reexport" not in flag and flag != "warn_redundant_casts")


def _strict_flag(view: list[str]) -> bool:
    """A mypy command line (its words from `mypy` on) passes --strict before any `--`."""
    words = view[1:]
    return "--strict" in (words[:words.index("--")] if "--" in words else words)


def _relaxed(overrides: list[tuple[list[str], dict]], py: list[str]):
    """((pattern, flag), number of files) of the commonest relaxation that wins for some of the files, or None.
    Per mypy's precedence a concrete module name beats a wildcard, a longer wildcard a shorter one, and a later
    section an earlier one; each flag is settled on its own."""
    found = {}
    for f in py:
        for flag, off in RELAX.items():
            ranked = [((not any("*" in part for part in p.split(".")), p.count(".") + 1, i), p, flags[flag])
                      for i, (patterns, flags) in enumerate(overrides) if flag in flags
                      for p in patterns if _module_match(p, f)]
            if ranked and (win := max(ranked))[2] == off:
                found[(win[1], flag)] = found.get((win[1], flag), 0) + 1
                break
    return max(found.items(), key=lambda kv: kv[1]) if found else None


# settings ruff shares with other tools (black, mypy): a [tool.ruff] of these alone does not show ruff is used
SHARED_ONLY = {"target-version", "line-length", "indent-width"}


SYSTEM_HOOK = re.compile(r"(?m)^\s*language:\s*['\"]?system['\"]?\s*(?:#.*)?$")


def facts(repo: Path, files: list[str], component: dict, owned: list[str] | None = None) -> dict:
    listed = set(files)
    dirs = lookup_dirs(component)

    def read(d: str, name: str) -> str | None:
        if in_dir(d, name) not in listed:
            return None
        try:
            return (Path(repo) / in_dir(d, name)).read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            return None

    def toml(d: str, name: str) -> dict:
        try:
            return tomllib.loads(read(d, name) or "")
        except tomllib.TOMLDecodeError:
            return {}

    def ruff_named(d: str) -> bool:
        """ruff is named outside its [tool.ruff] table: d's pyproject (a dependency), a requirements file, a
        pre-commit config, Makefile, tox.ini or noxfile of the lookup dirs. CI running it is credited apart."""
        own = re.sub(r"(?m)^\[tool\.ruff[^\]\n]*\]", "", read(d, "pyproject.toml") or "")
        texts = [own] + [read(x, n) or "" for x in dirs for n in (".pre-commit-config.yaml", "Makefile", "tox.ini",
                                                                 "noxfile.py", "setup.cfg")]
        texts += [read(".", f) or "" for f in files if re.fullmatch(r"(?:.*/)?requirements[^/]*\.(?:txt|in)", f)]
        return any(re.search(r"(?<![\w-])ruff(?!\w)", t) for t in texts)

    def linter_at(d: str):
        """(linter, its ruff tables) configured in directory d, or None."""
        tool, cfg = _dig(toml(d, "pyproject.toml"), "tool"), _ini(read(d, "setup.cfg"))
        table = _dig(tool, "ruff")
        if isinstance(table, dict) and table and set(table) <= SHARED_ONLY and read(d, "ruff.toml") is None \
                and read(d, ".ruff.toml") is None and not ruff_named(d):
            pass  # a [tool.ruff] of shared settings only, ruff neither a dependency nor run: no linter
        elif _dig(tool, "ruff") is not None or read(d, "ruff.toml") is not None or read(d, ".ruff.toml") is not None:
            return "ruff", [(t, d) for t in (_dig(tool, "ruff"), toml(d, "ruff.toml"), toml(d, ".ruff.toml"))]
        # pyproject's [tool.flake8] is read by the Flake8-pyproject plugin (run as flake8 or flake8p)
        tox = _ini(read(d, "tox.ini"))
        if read(d, ".flake8") is not None or any(c and c.has_section("flake8") for c in (cfg, tox)) \
                or _dig(tool, "flake8") is not None:
            return "flake8", []
        if read(d, ".pylintrc") is not None or _dig(tool, "pylint") is not None:
            return "pylint", []
        return None

    def pyright_mode(d: str, data, checker: str, depth: int = 0):
        """typeCheckingMode of a pyright config, through `extends` (a path relative to the config's folder, to a
        pyrightconfig.json-like file or a pyproject.toml whose [tool.<checker>] is read): the config's own value
        wins (packages that extend a strict root). An extends outside the repo reads as unset.
        ponytail: only typeCheckingMode is followed; include and exclude stay the config's own"""
        mode, ext = _dig(data, "typeCheckingMode"), _dig(data, "extends")
        if mode is not None or not isinstance(ext, str) or depth > 4:
            return mode
        base = posixpath.normpath(posixpath.join(d, ext))
        up, n = posixpath.dirname(base) or ".", posixpath.basename(base)
        if base.startswith("../") or base not in listed:
            return None
        if n == "pyproject.toml":
            return pyright_mode(up, _dig(toml(up, n), "tool", checker), checker, depth + 1)
        try:
            return pyright_mode(up, jsonc.loads(read(up, n) or ""), checker, depth + 1)
        except ValueError:
            return None

    def hatch_mypy(d: str) -> list[str] | None:
        """The words of the first mypy command a hatch env script of the project in d runs, or None."""
        envs = _hatch_envs(repo, listed, d)
        scripts = [_hatch_scripts(envs, env) for env in envs]
        return next((view for got in scripts for name in got for cmd, _ in _hatch_script(got, name, [], None) or []
                     for seg in segments(cmd) if (view := tool_at(seg, "mypy"))), None)

    def typechecker_at(d: str):
        """[(type checker, strict, scope, overrides)] of every checker configured in directory d (a mypy
        for one file sits beside a repo-wide strict pyright). Strict and scope come from the source the tool itself
        reads first; order is mypy, basedpyright, pyright, ty, pyrefly."""
        out = []
        tool, cfg = _dig(toml(d, "pyproject.toml"), "tool"), _ini(read(d, "setup.cfg"))
        # mypy's search order in a directory: mypy.ini, .mypy.ini, pyproject.toml, setup.cfg
        ini_name = next((n for n in ("mypy.ini", ".mypy.ini") if read(d, n) is not None), "mypy.ini")
        mypy_ini = _ini(read(d, ini_name))

        def mypy_scope(name: str, table) -> dict | None:
            return _scope(d, name, [(key, kind, table.get(key)) for key, kind in MYPY_SCOPE])

        def ini_overrides(name: str, ini) -> tuple[str, list, list[str]]:
            return in_dir(d, name), [([p.strip() for p in s[5:].split(",") if p.strip()],
                                      {k: ini.BOOLEAN_STATES[v.strip().lower()] for k, v in ini[s].items()
                                       if v.strip().lower() in ini.BOOLEAN_STATES})
                                     for s in ini.sections() if s.startswith("mypy-")], _top_relaxed(ini["mypy"]), \
                _top_missing(ini["mypy"])

        # a checker switched off for every module (mypy `ignore_errors = true` in its top section, pyright
        # `typeCheckingMode = "off"`) is no type checker: the next one configured is judged
        mypy_at = next(((name, section) for name, section in (
            (ini_name, mypy_ini["mypy"] if mypy_ini and mypy_ini.has_section("mypy") else None),
            ("pyproject.toml", _dig(tool, "mypy") if isinstance(_dig(tool, "mypy"), dict) else None),
            ("setup.cfg", cfg["mypy"] if cfg and cfg.has_section("mypy") else None)) if section is not None), None)
        if mypy_at and _flag(mypy_at[1], "ignore_errors") is True:
            why = f"mypy is switched off: {in_dir(d, mypy_at[0])} sets ignore_errors = true for every module"
            switched_off.append((why, "mypy"))
        elif mypy_at and mypy_at[0] == "pyproject.toml":
            overrides = _dig(tool, "mypy", "overrides")
            found = [(_names(o.get("module")), {k: v for k, v in o.items() if isinstance(v, bool)})
                     for o in (overrides if isinstance(overrides, list) else []) if isinstance(o, dict)]
            out.append(("mypy", _strict_at(tool["mypy"]), mypy_scope("pyproject.toml", tool["mypy"]),
                        (in_dir(d, "pyproject.toml"), found, _top_relaxed(tool["mypy"]), _top_missing(tool["mypy"]))))
        elif mypy_at:
            ini = mypy_ini if mypy_at[0] == ini_name else cfg
            out.append(("mypy", _strict_at(mypy_at[1]), mypy_scope(mypy_at[0], mypy_at[1]),
                        ini_overrides(mypy_at[0], ini)))
        elif hatched := hatch_mypy(d):
            # a hatch env script running mypy configures it with its defaults (a `types:check` script); its
            # --strict is the only strictness. ponytail: mypy only; a hatch script running pyright is not read
            out.append(("mypy", _strict_flag(hatched), None, None))
        # basedpyright is pyright's fork with its own config names; its "all" mode is stricter than "strict"
        # ponytail: basedpyright reading pyright's config names is not followed: that config reads as pyright
        for checker, strict_modes in (("basedpyright", ("strict", "all")), ("pyright", ("strict",))):
            pyright = read(d, f"{checker}config.json")
            try:
                data = jsonc.loads(pyright) if pyright is not None else None
            except ValueError:  # unreadable: strict from pyproject, scope unknown
                data = None
                if _dig(tool, checker, "typeCheckingMode") != "off":
                    out.append((checker, _dig(tool, checker, "typeCheckingMode") in strict_modes, None, None))
                continue
            name, data = ((f"{checker}config.json", data) if pyright is not None
                          else ("pyproject.toml", _dig(tool, checker)))
            mode = pyright_mode(d, data, checker)
            if data is not None and mode == "off":
                switched_off.append((f"{checker} is switched off: {in_dir(d, name)} sets typeCheckingMode = \"off\"",
                                     checker))
            elif data is not None:
                # its exclude, like ty's, is applied in facts below
                out.append((checker, mode in strict_modes, _scope(d, name, [("include", "path", _dig(data, "include"))]),
                            (in_dir(d, name), d, _names(_dig(data, "exclude")))))
        if read(d, "ty.toml") is not None or _dig(tool, "ty") is not None:
            # ty has no strict mode; ty.toml wins over pyproject.toml, and `src.exclude` is applied in facts below
            name, src = ("ty.toml", _dig(toml(d, "ty.toml"), "src")) if read(d, "ty.toml") is not None \
                else ("pyproject.toml", _dig(tool, "ty", "src"))
            out.append(("ty", False, _scope(d, name, [("include", "path", _dig(src, "include"))]),
                        (in_dir(d, name), d, _names(_dig(src, "exclude")))))  # ty's "overrides": its exclude
        if read(d, "pyrefly.toml") is not None or _dig(tool, "pyrefly") is not None:
            # pyrefly.toml wins over [tool.pyrefly]; preset "strict" or "all" is strict.
            # ponytail: per-error `[errors]` switches are not read as strictness
            name, data = ("pyrefly.toml", toml(d, "pyrefly.toml")) if read(d, "pyrefly.toml") is not None \
                else ("pyproject.toml", _dig(tool, "pyrefly"))
            out.append(("pyrefly", _dig(data, "preset") in ("strict", "all"),
                        _scope(d, name, [("project-includes", "path", _dig(data, "project-includes"))]),
                        (in_dir(d, name), d, _names(_dig(data, "project-excludes")))))
        return out

    def boundaries_at(d: str):
        """("import-linter", its root packages as a scope) configured in directory d, or None."""
        ini = _ini(read(d, ".importlinter"))
        if read(d, ".importlinter") is not None:
            section = ini["importlinter"] if ini and ini.has_section("importlinter") else {}
            return "import-linter", _scope(d, ".importlinter", [
                (key, "package", section.get(key)) for key in ("root_package", "root_packages")])
        table = _dig(toml(d, "pyproject.toml"), "tool", "importlinter")
        if table is not None:
            return "import-linter", _scope(d, "pyproject.toml", [
                (key, "package", _dig(table, key)) for key in ("root_package", "root_packages")])
        return None

    linter, ruff_tables = _first(linter_at(d) for d in dirs) or (None, [])
    ruff_tables = [(t, d) for t, d in ruff_tables if isinstance(t, dict)]
    switched_off = []  # (why, tool) of each type checker typechecker_at skipped as switched off
    mine = owned_files(files, component, owned)
    owned_py = [f for f in mine if f.endswith(".py")]
    # every checker configured at the lookup dirs: a checker whose scope or exclude misses the component does not
    # shadow one that reaches it (a one-file mypy beside a strict pyright). The nearest dir with one that
    # reaches wins (a package's pyright over the root mypy); there, the one checking most of its files
    per_dir = [typechecker_at(d) for d in dirs]

    def reached(c) -> int:
        tool, _, scope, over = c
        hit = [f for f in owned_py or mine if not scope or scope_reaches(scope, [f])]
        if tool == "mypy":
            ignored = [p for patterns, flags in (over or (None, []))[1] if flags.get("ignore_errors") is True
                       for p in patterns]
            # an ignore_errors override is strictness, not scope, unless it covers every file (tc_ignored below)
            return 0 if ignored and all(any(_module_match(p, f) for p in ignored) for f in hit) else len(hit)
        return sum(not _excluded(over, [f]) for f in hit)  # each file its exclude leaves out
    found = next((at for at in per_dir if any(map(reached, at))), [c for at in per_dir for c in at])
    # ponytail: the best single checker, not the union of several; a component split between two reads as the larger
    typechecker, strict, tc_scope, overrides = max(found, key=reached, default=None) or (None, False, None, None)
    tc_off = [] if typechecker else list(switched_off)
    # ty has no strict mode; a strict mypy, pyright or pyrefly configured beside it that reaches the
    # component is its strictness
    judge, s_over = typechecker, overrides
    if typechecker == "ty" and (alt := next((c for c in sorted(found, key=reached, reverse=True)
                                             if c[0] != "ty" and c[1] and reached(c)), None)):
        judge, strict, s_over = alt[0], True, alt[3]
    py = owned_py
    if tc_scope:
        # only the files mypy's stated scope reaches are checked at all; the rest are a scope question, not this one
        py = [f for f in py if scope_reaches(tc_scope, [f])]
    ci = ci_runs(repo, files, component, owned)
    # `rye lint` runs ruff, with its defaults when no ruff config is found; `rye fmt` is ruff format.
    # ponytail: `-p`/`--package` (one workspace member) is not resolved: such a run credits nothing
    rye_lint = [seg for _, cmd, cwd in ci for seg in segments(cmd) if (view := tool_at(seg, "rye lint"))
                and not {"-p", "--package"} & {w.split("=")[0] for w in view}
                and owned_py and command_reaches(seg, cwd, "rye lint", owned_py, files)]
    if not linter and rye_lint:
        linter = "ruff"
    hooks = [h for d in dirs if (text := read(d, ".pre-commit-config.yaml")) is not None for h in _hooks(text)]
    # a pre-commit hook that runs mypy on the component's files configures it, with its args (its defaults with
    # none), as pyproject would; whether CI runs it is the in-CI check's question (CI running pre-commit)
    mypy_hook = typechecker is None and not tc_off and any(
        _hook_runs(hook, ["mypy"]) and _reaches(scope, owned_py) and _entry_reaches(hook, owned_py, files)
        for hook, scope in hooks)
    if mypy_hook:
        typechecker = judge = "mypy"
    strict_source = f"{judge} strict mode, configured beside ty" if judge != typechecker else None
    if typechecker == "mypy" and not strict:
        # `--strict` where mypy is invoked counts for the files that invocation reaches: a CI command, a recipe of a
        # make target CI runs, or a pre-commit hook (its args are its config, as pyproject's are mypy's)
        # ponytail: nox sessions and other wrappers are not read for --strict
        reach = owned_py or mine
        made = [(f"make {name}", d, line) for d in dirs for name, (_, cmds) in make_rules(read(d, "Makefile")).items()
                for line in cmds if any(runs_token(cmd, f"make {name}") for _, cmd, _ in ci)]
        invoked = [(f"{wf}: {cmd}", cmd, cwd) for wf, cmd, cwd in ci] + \
                  [(f"{target} ({in_dir(d, 'Makefile')}: {line})", line, None if d == "." else d)
                   for target, d, line in made]
        strict_source = next((where for where, cmd, cwd in invoked for seg in segments(cmd)
                              if (view := tool_at(seg, "mypy")) and _strict_flag(view)
                              and command_reaches(seg, cwd, "mypy", reach, files)), None)
        strict_source = strict_source or next(
            ("a pre-commit mypy hook that passes --strict" for hook, scope in hooks
             if _hook_runs(hook, ["mypy"]) and re.search(r"(?<![\w-])--strict(?![\w-])", hook)
             and _reaches(scope, reach)
             and _entry_reaches(hook, reach, files)),
            None)
        strict = strict_source is not None
    strict_py = py  # the files strict is judged on: the package's alone when only its overrides are strict

    def _own_package(py: list[str]) -> tuple[str, list[str]] | None:
        """(import name, its files among py) of the package the nearest pyproject.toml's `[project] name`
        names (`My-Lib` is `my_lib`): a folder of that name holding `__init__.py`, at the root, under `src/` or
        anywhere below. None when there is no such name or folder."""
        name = next((n for d in dirs if isinstance(n := _dig(toml(d, "pyproject.toml"), "project", "name"), str)), None)
        if not name:
            return None
        mod = re.sub(r"[-.]+", "_", name).lower()
        roots = {f[:-len("/__init__.py")] for f in py if f.endswith(f"{mod}/__init__.py")
                 and posixpath.basename(posixpath.dirname(f)) == mod}
        top = min(roots, key=lambda r: r.count("/"), default=None)
        got = [f for f in py if top and f.startswith(top + "/")]
        return (mod, got) if got else None
    if typechecker == "mypy" and not strict and py and overrides:
        # overrides that turn strict on, when together they cover every file of the component mypy checks
        # ponytail: `strict = true` in an override makes mypy's whole run strict; only its own modules are credited
        on = [p for patterns, flags in overrides[1] if _strict_on(flags) for p in patterns]
        hit = list(dict.fromkeys(p for p in on for f in py if _module_match(p, f)))
        if on and all(any(_module_match(p, f) for p in on) for f in py):
            strict = True
            strict_source = f"{overrides[0]}'s mypy override for {', '.join(hit)} turns strict on"
        elif on and (pkg := _own_package(py)) and all(any(_module_match(p, f) for p in on) for f in pkg[1]):
            # the overrides cover the package the project ships (its tests, examples and scripts aside): the
            # component's code is strict. ponytail: the package by the project's name, not by its build backend
            strict, strict_py = True, pkg[1]
            named = ", ".join(p for p in on if any(_module_match(p, f) for f in pkg[1]))
            strict_source = (f"{overrides[0]}'s mypy override for {named} turns strict on for the package {pkg[0]}; "
                             "the component's other files are not strict")
    linter_ignored = None
    if linter == "ruff" and owned_py:
        # ruff's exclude / extend-exclude, relative to the config's folder (gitignore-like, as ty's): a component
        # all of whose Python files it leaves out is not linted, whatever CI runs
        # a ruff.toml that tomllib cannot parse (TOML 1.1 multi-line inline tables: uv) still has its top-level
        # exclude lists read from the text
        unparsed = [({key: re.findall(r"""["']([^"']+)["']""", m[2]) for m in re.finditer(
                         r"(?ms)^(exclude|extend-exclude)\s*=\s*\[(.*?)\]", text) for key in [m[1]]}, d)
                    for d in dirs for n in ("ruff.toml", ".ruff.toml")
                    if (text := read(d, n)) and text.strip() and not toml(d, n)]
        for table, d in ruff_tables + unparsed:
            pats = [q for key in ("exclude", "extend-exclude") for p in _names(_dig(table, key)) for q in _ty_exclude(p)]
            rel = [f[len(d) + 1:] if d != "." else f for f in owned_py if d == "." or f.startswith(d + "/")]
            if pats and rel and len(rel) == len(owned_py) and not any(p.startswith("!") for p in pats) and \
                    all(any(glob_hit(p, f) for p in pats) for f in rel):
                name = next((n for n in ("ruff.toml", ".ruff.toml") if (read(d, n) or "").strip() and (
                    toml(d, n) is table or not toml(d, n))), "pyproject.toml")
                linter_ignored = (f"ruff is configured in {in_dir(d, name)}, but its exclude covers every Python file "
                                  "of this component")
                break
    tc_ignored = strict_detail = None
    if typechecker in ("ty", "pyright", "basedpyright", "pyrefly"):
        # pyright's exclude is relative to its config's folder, a path naming a folder and all below it
        if shown := _excluded(overrides, py):
            tc_ignored = (f"{typechecker} is configured in {overrides[0]}, but its exclude ({', '.join(shown)}) covers "
                          "this component's files")
    elif overrides:
        ignored = [p for patterns, flags in overrides[1] if flags.get("ignore_errors") is True for p in patterns]
        if ignored and py and all(any(_module_match(p, f) for p in ignored) for f in py):
            tc_ignored = f"mypy is configured in {overrides[0]}, but ignore_errors = true covers this component's modules"
    if judge == "mypy" and s_over and len(s_over) > 2:
        on = f"through {strict_source}" if strict_source and judge == typechecker else f"in {s_over[0]}"
        if not strict and len(s_over) > 3 and s_over[3]:
            strict_detail = (f"mypy strict mode is off: {s_over[0]} does not set strict = true, and leaves out "
                             f"these flags it turns on: {', '.join(s_over[3])}")
        if strict and s_over[2]:
            # ponytail: whether `--strict` beats a flag the config's global section sets is not settled, so it does not
            strict = False
            strict_detail = (f"mypy strict is on {on}, but {s_over[0]}'s mypy section switches strict flags back "
                             f"off: {', '.join(s_over[2])}")
        elif strict and py and (relaxed := _relaxed(s_over[1], strict_py)):
            (pattern, flag), n = relaxed
            strict = False
            strict_detail = (f"mypy strict is on {on}, but its override for {pattern} sets {flag} = "
                             f"{str(RELAX[flag]).lower()} for {n} of this component's {len(strict_py)} files")
    boundaries, b_scope = _first(boundaries_at(d) for d in dirs) or (False, None)
    tidy = ["lint", "flake8-tidy-imports", "banned-api"]
    credited = ast_grep_rules(repo, files, owned_files(files, component, owned))
    semgrep = semgrep_rules(repo, files, ci, mine)
    # pygrep-hooks' python-no-* hooks (python-no-eval, python-no-log-warn) each ban a construct
    pygrep = any("pygrep-hooks" in text.split("\n")[0] and re.search(r"(?m)^\s*-?\s*id:\s*['\"]?python-no-", text)
                 and owned_py and _reaches(scope, owned_py) for text, scope in hooks)
    # a project's own pygrep hooks (`repo: local`) ban what their entry matches, and are project-specific rules
    local = any(_local_pygrep(text, owned_py, scope) for text, scope in hooks)
    local_rule = any(_local_pygrep(text, owned_py, scope, python_only=False) for text, scope in hooks)
    # a CI `ruff check --select` that leaves the code out overrides the config (`--select=F`)
    checks = [cmd for _, cmd, _ in ci or () if runs_token(cmd, "ruff") and not re.search(r"\bruff\s+format\b", cmd)]

    def selected(t, code):
        return _ruff_on(t, code) and (not checks or any(_ruff_on(_cli_select(cmd), code) for cmd in checks))
    # banned-api (TID251) and banned-module-level-imports (TID253) each ban an API, only when selected: a table for
    # a rule ruff does not run is inert (flake8-tidy-imports with no TID selected)
    modules = "banned-module-level-imports"
    ruff_banned = any((_dig(t, *tidy) or _dig(t, *tidy[1:])) and selected(t, "TID251")
                      and not _ruff_exempt(t, d, owned_py)
                      or (_dig(t, *tidy[:2], modules) or _dig(t, tidy[1], modules)) and selected(t, "TID253")
                      and not _ruff_exempt(t, d, owned_py, "TID253")
                      for t, d in ruff_tables)
    banned = ruff_banned or bool(banned_api_rules(repo, credited)) or pygrep or local or bool(semgrep)
    # a table the config selects, which every CI run of ruff turns off on its command line: why it is no list here
    ci_off = [code for t, d in ruff_tables for code, table in (
        ("TID251", _dig(t, *tidy) or _dig(t, *tidy[1:])), ("TID253", _dig(t, *tidy[:2], modules) or _dig(t, tidy[1], modules)))
        if table and _ruff_on(t, code) and not selected(t, code) and not _ruff_exempt(t, d, owned_py, code)]
    # a table whose rule the config itself does not select: switched off, not missing
    unselected = [code for t, d in ruff_tables for code, table in (
        ("TID251", _dig(t, *tidy) or _dig(t, *tidy[1:])), ("TID253", _dig(t, *tidy[:2], modules) or _dig(t, tidy[1], modules)))
        if table and not _ruff_on(t, code)]
    banned_miss = None if banned else (
        f"a ruff `{'banned-api' if ci_off[0] == 'TID251' else modules}` table ({ci_off[0]}) is configured, but every "
        f"CI run of ruff turns {ci_off[0]} off on its command line (`{checks[0]}`)") if ci_off else (
        f"the ruff `{'banned-api' if unselected[0] == 'TID251' else modules}` table is switched off: "
        f"{unselected[0]} is not selected in the ruff config; select it again") if unselected else None
    # flake8-import-conventions banned-from (ICN003) / banned-aliases (ICN002): project rules, only when selected
    icn = "flake8-import-conventions"
    ruff_icn = any((_dig(t, "lint", icn, key) or _dig(t, icn, key)) and selected(t, code)
                   and not _ruff_exempt(t, d, owned_py, code)
                   for t, d in ruff_tables for key, code in (("banned-from", "ICN003"), ("banned-aliases", "ICN002")))
    rules = ruff_banned or ruff_icn or bool(credited) or bool(semgrep) or local or local_rule

    tokens = {
        "linter": ["ruff", "flake8", "flake8p", "pylint"] + ["rye lint"] * bool(rye_lint),
        "typechecker": ["mypy", "pyright", "basedpyright", "ty check", "pyrefly"],
        "boundary": ["lint-imports", "import-linter"],
    }
    # CI running a checker its config switches off checks nothing
    tokens["typechecker"] = [t for t in tokens["typechecker"] if t not in {tool for _, tool in tc_off}]
    detected = {"linter": linter, "typechecker": typechecker, "boundary": boundaries}
    # wrapper files add tokens from every level, nearest first: CI may run the component's or the repo's
    targets = {}
    for d in reversed(dirs):
        targets.update(_make_targets(read(d, "Makefile")))
    # a noxfile that parses credits the CI commands whose selected sessions run the tool; one that does not, any nox
    noxfiles = [text for d in dirs if (text := read(d, "noxfile.py")) is not None]
    sessions = {}
    for text in noxfiles:
        sessions.update(_nox_sessions(text) or {})
    wrappers = [(read(d, "tox.ini"), "tox") for d in dirs] + [
        (text, "nox") for text in noxfiles if _nox_sessions(text) is None]
    runs = [cmd for _, cmd, _ in ci] if sessions else []
    nox_runs = [(cmd, "\n".join(sessions[s] for s in sel)) for cmd in runs
                if (sel := _nox_selected(cmd, sessions)) is not None]
    # the test runner lines of the sessions CI runs, for the audit's test gate (other lines would read as opaque)
    # A command cut inside a `${{ }}` (ci_runs splits `a || b` there) has lost its posargs: those lines are not read
    ci_scripts = [(wf, line, cwd) for wf, cmd, cwd in ci if sessions and (sel := _nox_selected(cmd, sessions))
                  for line in dict.fromkeys(_with_posargs(ln, cmd) for s in sel for ln in sessions[s].splitlines()
                                            if POSARGS not in ln or cmd.count("${{") <= cmd.count("}}"))
                  if any(runs_token(line, runner) for runner, exts in TEST_RUNNERS if ".py" in exts)
                  and _paths_reach(line, cwd, files, owned_py or mine)]
    pre_commit_only = []
    run_scripts = [(f, m[1]) for f in files if "run" in f and (m := re.fullmatch(
        r"(?:.*/)?run[-_]([\w-]+?)(?:\.sh|\.py)?", f)) and not SKIP_DIRS & set(f.split("/"))]
    for key, base in tokens.items():
        made =[f"make {name}" for name, recipe in targets.items() if runs_any(recipe, base)]
        names = [t.split()[0] for t in base]  # a wrapper names `ty`, not `ty check`
        extra = made + [token for text, token in wrappers if text is not None and _named(text, names)]
        # a repo script named for the tool (`run-` or `run_` before it, no extension or .sh/.py) whose text names
        # it is that tool: a `./tools/run-mypy`. ponytail: the text is searched, not read as code
        extra += [f for f, tool_name in run_scripts if tool_name in names and _named(read(".", f) or "", [tool_name])]
        # a pre-commit hook counts when it runs the configured tool (any of the kind when none is) and its
        # files/exclude patterns let it reach the component's files
        tool = TOOL_WORDS.get(detected[key], [detected[key]]) if detected[key] else names
        hooked = [text for text, scope in hooks if (
                      _hook_runs(text, tool, script=lambda f: read(".", f)) or _hook_runs(text, made, mentions)
                      # an entry that runs a task (`uv run poe lint`, `cz`, `entry: make` with `args: [lint]`)
                      # is followed with its args like a CI command
                      or (e := _hook_command(text)) and (runs_any(e, made) or any(
                          runs_any(c, tool) for c, _ in follow_scripts(repo, [(e, None)], files=files)[1:])))
                  and _reaches(scope, owned_py or mine)
                  and _entry_reaches(text, owned_py or mine, files)]
        extra += ["pre-commit"] if hooked else []
        # pre-commit.ci cannot run a `language: system` hook (it has no system tools): with only those, no CI
        # outside the repository runs the tool either, and the in-CI check is judged as usual
        if any(not SYSTEM_HOOK.search(t) for t in hooked) and not any(runs_token(cmd, "pre-commit") for _, cmd, _ in ci):
            pre_commit_only.append(key)  # read by adapters.standard_checks: pre-commit.ci may run the hook
        extra += [cmd for cmd, ran in nox_runs if _named(ran, names) or (hooked and _named(ran, ["pre-commit"]))]
        tokens[key] = base + list(dict.fromkeys(extra))

    # flake8-tidy-imports' banned-modules (I251) bans imports when flake8 runs in CI with the plugin installed (drf)
    # ponytail: the plugin counts when named in a pre-commit, build or requirements file, not traced to flake8's env
    def banned_modules(d: str) -> bool:
        sections = [c["flake8"] for n in (".flake8", "setup.cfg", "tox.ini")
                    if (c := _ini(read(d, n))) is not None and c.has_section("flake8")]
        return any(_names(t.get("banned-modules")) for t in sections + [_dig(toml(d, "pyproject.toml"), "tool", "flake8") or {}])
    plugin = [read(d, n) or "" for d in dirs for n in (".pre-commit-config.yaml", "pyproject.toml", "setup.cfg", "tox.ini")]
    plugin += [read(".", f) or "" for f in files if re.fullmatch(r"(?:.*/)?requirements[^/]*\.(?:txt|in)", f)]
    # tox counts only when an env runs flake8: a tox.ini's own [flake8] section names it without running it
    # (nor does a plugin it installs, flake8-tidy-imports)
    tox_runs = any(re.search(r"(?<![\w.\[-])flake8p?(?![\w.-])", read(d, "tox.ini") or "") for d in dirs)
    flake8_ci = [t for t in tokens["linter"] if t not in ("ruff", "pylint") and (t != "tox" or tox_runs)]
    if linter == "flake8" and owned_py and any(map(banned_modules, dirs)) and any(
            "flake8-tidy-imports" in t for t in plugin) and any(runs_any(cmd, flake8_ci) for _, cmd, _ in ci):
        banned = rules = True

    # configs in sub-packages below the root, which the lookup above never reads
    below = [] if linter and typechecker else below_root(component, files, owned, lambda n: n in (
        "pyproject.toml", "ruff.toml", ".ruff.toml", "mypy.ini", ".mypy.ini", "setup.cfg", "pyrightconfig.json",
        "basedpyrightconfig.json", ".flake8", "tox.ini", "pyrefly.toml"))
    nested = {"linter": [] if linter else [d for d in below if linter_at(d)],
              "typechecker": [] if typechecker else [d for d in below if typechecker_at(d)]}
    return {
        "nested": nested,
        "linter": linter,
        "typechecker": "mypy (a pre-commit hook)" if mypy_hook else typechecker,
        "strict": strict,
        "boundaries": boundaries,  # the tool name when found
        "banned_api": banned,
        "banned_api_miss": banned_miss,  # why a configured list counts for nothing in CI, or None
        # what the core's texts say this stack reads (name ruff first, as Go names forbidigo)
        "banned_api_tools": "a ruff `banned-api` table (TID251)",
        "custom_rules": rules,
        "ci_tokens": tokens,
        "scopes": {"typechecker": tc_scope, "boundary": b_scope},
        "typechecker_miss": tc_ignored,  # read by adapters.standard_checks like a scope miss
        "linter_miss": linter_ignored,  # the same for the linter: its exclude covers the component
        "typechecker_off": "; ".join(why for why, _ in tc_off) or None,  # why no type checker counts, or None
        "strict_detail": strict_detail,  # why strict is off although the config turns it on, or None
        "strict_source": strict_source,  # where mypy is run with --strict when its config is not strict, or None
        "strict_na": "ty has no strict mode" if judge == "ty" else None,  # read by adapters.standard_checks
        "ci_scripts": ci_scripts,  # read by the audit's test gate
        "pre_commit_only": pre_commit_only,
        "ci_followed": [seg for _, cmd, _ in ci for seg in segments(cmd) if tool_at(seg, "rye fmt")],
    }


def stale_suppressions(repo: Path, files: list[str], component: dict, hits: list[dict]) -> list[dict]:
    """noqa codes nothing runs, and mypy-coded type-ignore comments pyright reads as blanket ignores (the
    Go adapter's nolint hook, as findings of their own)."""
    from slopdr.bite_suppress import python_stale
    return python_stale(repo, files, component, hits)
