"""Makefile rules and the commands their recipes run."""
import posixpath
import re
import shlex
from functools import cache
from pathlib import Path

from slopdr.adapters.core import in_dir
from slopdr.adapters.scripts import tracked
from slopdr.adapters.shell import split_commands

# Task runners whose targets the audit does not follow, as the command word (after env assignments and package
# runners such as npx, pnpm exec, uv run); `make` only when its recipe cannot be read.
RUNNER = re.compile(r"(?:\w+=\S*\s+|(?:sudo|env|npx|bunx|pnpx|pnpm|yarn|bun|npm|exec|dlx|x)\s+"
                    r"|(?:uv|poetry|pipx|pdm|hatch)\s+run\s+)*(?:\./)?"
                    r"(nx|turbo|lerna\s+run|mise|bazel|bazelisk|just|task|moon|rush|pants|earthly|dagger|make)(?=\s|$)")
# Nx's own commands that run no target (`pnpm nx start-ci-run`, `nx show projects`; nx.dev,
# "Commands"): they list, draw, format or set up, so they are no task runner run to follow
NX_INERT = {"show", "graph", "reset", "report", "list", "start-ci-run", "stop-all-agents", "fix-ci", "view-logs",
            "login", "logout", "connect", "daemon", "format", "format:check", "format:write"}


def _nx_inert(cmd: str, m: re.Match) -> bool:
    return m[1] == "nx" and (cmd[m.end():].split() or [""])[0] in NX_INERT


TURBO_DRY = re.compile(r"(?<![\w-])--dry(?:-run)?(?:=\w+)?(?![\w-])")
MAKE_TARGET = re.compile(r"([^\s:#=][^:#=]*?)\s*::?(?!=)")
_MAKE_VALUED = {"-C", "--directory", "-f", "--file", "--makefile", "-j", "--jobs", "-l", "--load-average", "-o",
                "--old-file", "-W", "--what-if", "-I", "--include-dir"}


def make_rules(text: str | None) -> dict[str, tuple[list[str], list[str]]]:
    """Target name -> (its prerequisites, its recipe commands: the tab-indented lines after the `target:` line and a
    `; command` on it, without the `@`, `-`, `+` prefixes, `$(MAKE)` read as make, variables expanded). Special and
    pattern targets are left out."""
    rules, values = _make_parse(text or "")
    return {name: (prereqs, _make_recipe(cmds, values, name, None)) for name, (prereqs, cmds) in rules.items()
            if "%" not in name and name != ".DEFAULT"}


MAKE_CALL = re.compile(r"\$[({](?:shell|wildcard|abspath|realpath|call|eval|foreach|if|origin)\s")
MAKE_NOTE = re.compile(r"\$[({](?:info|warning)\s[^)}]*[)}]")  # make prints it; the shell runs nothing


def _make_recipe(cmds: list[str], values: dict[str, str], target: str, stem: str | None) -> list[str]:
    """A rule's recipe for one target: `$@` is the target, `$*` the stem of a pattern rule, `$(@:a%b=c%d)` a
    substitution on the target (`${_FEATURES_${@:clippy-%=%}}`), then each `$(VAR)` the Makefile (or the
    command line) sets, up to three levels deep; `$$` is a `$`."""
    auto = {"@": target, "*": stem or ""}

    def substituted(m: re.Match) -> str:
        value = auto[m[1]]
        if m[2] is None:
            return value
        old, new = m[2], m[3]
        if "%" in old:
            pre, _, post = old.partition("%")
            if value.startswith(pre) and value.endswith(post) and len(value) >= len(pre) + len(post):
                return new.replace("%", value[len(pre):len(value) - len(post)], 1)
            return value
        return value[:-len(old)] + new if old and value.endswith(old) else value

    out = []
    for c in cmds:
        c = c.replace("$$", "\0")
        if MAKE_NOTE.fullmatch(c):
            continue
        c = re.sub(r"\$([@*])", lambda m: auto[m[1]], c)
        c = re.sub(r"\$[({]([@*])(?::([^=)}]*)=([^)}]*))?[)}]", substituted, c)
        for _ in range(3):  # values that name other variables
            # A value make computes (`$(shell mkdir -p x && realpath x)`) stays `$(VAR)`, one word
            c = re.sub(r"\$[({](\w+)[)}]", lambda v: v[0] if MAKE_CALL.search(values.get(v[1], "")) else values.get(
                v[1], v[0]), c)
        out.append(c.replace("\0", "$"))
    return out


@cache
def _make_parse(text: str) -> tuple[dict[str, tuple[list[str], list[str]]], dict[str, str]]:
    """The Makefile's rules (pattern targets too), recipes as written, and its top-level variable values."""
    rules, current = {}, []
    text = re.sub(r"\\\n\t?", " ", text or "")  # a line ending in `\` goes on with the next: one line
    # a recipe's `$(VAR)` is the variable's value when the Makefile sets it at the top level (the last setting
    # wins); ponytail: target-specific values are not read, so such a $(VAR) stays as written
    # a `#` ends the value: the rest is a comment (`IMAGE ?= x:v1 # renovate`)
    values = dict(re.findall(r"(?m)^(\w+)\s*[:?]*=[ \t]*([^#\n]*?)[ \t]*(?:#.*)?$", text))

    def names(words: str) -> list[str]:
        # a target or prerequisite named by a variable (`build: $(BIN)`, `$(BIN): ...`) is its value; one
        # still unresolved after three levels (`$(shell ...)`, `$(HOME)/x`) is no name the audit can match
        out = []
        for w in words.split():
            for _ in range(3):
                w = re.sub(r"\$[({](\w+)[)}]", lambda v: values.get(v[1], v[0]), w)
            out += [] if "$" in w else w.split()
        return out
    for line in text.splitlines():
        if line.startswith("\t"):
            cmd = re.sub(r"\$[({]MAKE[)}]", "make", line.strip().lstrip("@-+ "))
            for name in current:
                rules[name][1].append(cmd)
        elif m := MAKE_TARGET.match(line):
            current = [n for n in names(m[1]) if (not n.startswith(".") or n == ".DEFAULT") and n.count("%") <= 1]
            rest, _, inline = line[m.end():].split("#")[0].partition(";")
            for name in current:
                rules.setdefault(name, ([], []))[0].extend(w for w in names(rest) if w != "|")
                if inline.strip():
                    rules[name][1].append(inline.strip())
        elif line.strip():
            current = []
    return rules, values


def _make_rule(rules: dict, name: str) -> tuple[list[str], list[str], str | None] | None:
    """(prerequisites, recipe, stem or None) GNU make uses for a target: its explicit rule when that has a recipe,
    else the pattern rule (`test-%:`) matching it with the shortest stem, its `%` prerequisites given the stem;
    for a target with no rule at all, a match-anything `%:` rule (the stem is the whole name), else `.DEFAULT:`
    (`%:` runs `go run scripts/build.go $*`). ponytail: a pattern's prerequisites need not exist"""
    explicit = rules.get(name)
    if explicit and explicit[1]:
        return explicit[0], explicit[1], None
    stems = []
    for pat, (prereqs, cmds) in rules.items():
        pre, pct, post = pat.partition("%")
        if pct and (pre or post) and name.startswith(pre) and name.endswith(post) and len(name) > len(pre + post):
            stems.append((len(name) - len(pre + post), name[len(pre):len(name) - len(post)], prereqs, cmds))
    if not stems:
        if explicit:
            return explicit[0], [], None
        anything = rules.get("%") or rules.get(".DEFAULT")
        return ([], anything[1], name if "%" in rules else None) if anything and anything[1] else None
    _, stem, prereqs, cmds = min(stems, key=lambda s: s[0])
    return (explicit[0] if explicit else []) + [p.replace("%", stem) for p in prereqs], cmds, stem


def _make_text(repo: Path, path: str) -> str:
    try:
        return (Path(repo) / path).read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return ""


def _make_targets(repo: Path, path: str) -> set[str]:
    return {n for line in _make_text(repo, path).splitlines() if (m := MAKE_TARGET.match(line)) for n in m[1].split()}


def _make_defines(repo: Path, path: str, targets: list[str]) -> bool:
    """The Makefile has a rule for each target: its own, or a pattern rule (`clippy-%:`)."""
    defined, rules = _make_targets(repo, path), _make_parse(_make_text(repo, path))[0]
    return bool(defined) and all(t in defined or _make_rule(rules, t) is not None for t in targets)


_MAKEFILES: dict[int, tuple[set[str], list[str]]] = {}


def _makefiles(listed: set[str]) -> list[str]:
    """Every Makefile in the repo, sorted: one scan per file list (an audit builds it once), not one per make
    command. Keyed by the list's identity, kept alive with it so the id cannot be reused."""
    hit = _MAKEFILES.get(id(listed))
    if hit is None or hit[0] is not listed:
        if len(_MAKEFILES) > 8:
            _MAKEFILES.clear()
        hit = _MAKEFILES[id(listed)] = (listed, sorted(f for f in listed if posixpath.basename(f) in
                                                       ("GNUmakefile", "makefile", "Makefile")))
    return hit[1]


def _make_readable(repo: Path, listed: set[str], args: str, cwd: str | None) -> bool:
    return _make_file(repo, listed, args, cwd) is not None


def _make_file(repo: Path, listed: set[str], args: str, cwd: str | None,
               anywhere: bool = True) -> tuple[str, list[str], dict[str, str]] | None:
    """(the Makefile, the targets named, the variables the command line sets) when the Makefile a `make <args>` run
    in cwd reads is in the repo and defines every target named (by its own or a pattern rule), else None. Run at
    the root, a Makefile anywhere in the repo that defines them counts: an earlier `cd` in the step may lead
    there."""
    args = re.sub(r"\$\{\{.*?(?:\}\}|$)", "", args)  # a GitHub expression (often cut by the && split) is a value
    try:
        words = shlex.split(args)
    except ValueError:
        words = args.split()
    d, makefile, targets, assigned, i = cwd or ".", None, [], {}, 0
    while i < len(words):
        word = words[i]
        i += 1
        if m := re.match(r"\d*(?:[<>]&?|&>)>?", word):  # a redirection, not a target
            i += word == m[0]
            continue
        flag, eq, value = word.partition("=")
        if flag in _MAKE_VALUED or (word[:2] in ("-C", "-f") and len(word) > 2):
            if word[:2] in ("-C", "-f") and len(word) > 2:
                flag, value = word[:2], word[2:]
            elif not eq:
                value, i = (words[i] if i < len(words) else ""), i + 1
            if flag in ("-C", "--directory"):
                d = posixpath.join(d, value)
            elif flag in ("-f", "--file", "--makefile"):
                makefile = value
        elif not word.startswith("-") and not eq:
            targets.append(word)
        elif eq and re.fullmatch(r"\w+", flag):  # `ARGS='--manifest-path Cargo.toml'` overrides the Makefile
            assigned[flag] = value
    if "$" in d + (makefile or "") + "".join(targets):
        return None
    d = posixpath.normpath(d)
    names = [makefile] if makefile else ["GNUmakefile", "makefile", "Makefile"]
    path = next((p for p in (in_dir(d, n) for n in names) if p in listed), None)
    candidates = [path] if path else []
    if anywhere and not cwd and not makefile and targets:
        candidates += [f for f in _makefiles(listed) if f != path]
    for p in candidates:
        if _make_defines(repo, p, targets):
            return p, targets, assigned
    # the Makefile where it runs defines the first goal but not a later word (`make docker.up app-cache`,
    # the service name its Makefile turns into a no-op goal): a goal with no rule runs no recipe, so what can run
    # is the recipes of the goals it defines
    if path and targets and _make_defines(repo, path, targets[:1]):
        return path, [t for t in targets if _make_defines(repo, path, [t])], assigned
    return None


def _make_runs(repo: Path, path: str, targets: list[str],
               assigned: dict[str, str] | None = None) -> list[tuple[str, str | None]]:
    """The (command, working directory) runs of `make <targets>` with the Makefile at path: each recipe line runs
    in its own shell from the Makefile's directory, so a `cd dir; cmd` on it moves only that line's commands."""
    d = posixpath.dirname(path) or "."
    return [run for line in _make_commands(repo, path, targets, assigned)
            for run in tracked(split_commands(line, pipes=False), d)]


def _make_commands(repo: Path, path: str, targets: list[str], assigned: dict[str, str] | None = None) -> list[str]:
    """The recipe commands `make <targets>` runs from the Makefile at path (the first target when none is named),
    with those of their prerequisites; a command-line variable (assigned) overrides the Makefile's."""
    rules, values = _make_parse(_make_text(repo, path))
    values = {**values, **(assigned or {})}
    todo, seen, out = list(reversed(targets or [n for n in rules if "%" not in n and n != ".DEFAULT"][:1])), set(), []
    while todo:
        name = todo.pop()
        if name in seen or (rule := _make_rule(rules, name)) is None:
            continue
        seen.add(name)
        prereqs, cmds, stem = rule
        out += _make_recipe(cmds, values, name, stem)
        todo += reversed(prereqs)
    return out
