"""Go stack: golangci-lint (with depguard and forbidigo as the banned-API list and boundaries), go vet and
staticcheck, and the Go compiler as the type checker, read statically from go.mod, the golangci-lint config and
CI."""
import fnmatch
import functools
import json
import posixpath
import re
import tomllib
from pathlib import Path

from slopdr.adapters import (
    INSTALL,
    _go_module,
    ast_grep_rules,
    banned_api_rules,
    ci_runs,
    command_reaches,
    follow_scripts,
    in_dir,
    lookup_dirs,
    owned_files,
    segments,
    stages,
    tool_at,
    versioned,
)
from slopdr.assets import _uncomment
from slopdr.semgrep import semgrep_rules

CONFIGS = (".golangci.yml", ".golangci.yaml", ".golangci.toml", ".golangci.json")
# the linters golangci-lint runs with no `enable` list: v2's `standard` set, v1's defaults
DEFAULT = {"2": {"errcheck", "govet", "ineffassign", "staticcheck", "unused"},
           "1": {"errcheck", "govet", "ineffassign", "staticcheck", "unused", "gosimple", "typecheck"}}
# each of these compiles the packages it is given: a type error fails it (the Go compiler is the type checker)
COMPILERS = ["go build", "go vet", "go test"]
ACTION = "golangci/golangci-lint-action@"
# The staticcheck action runs staticcheck, which needs no config file
STATIC_ACTION = "dominikh/staticcheck-action@"
KEY = re.compile(r"""('[^']*'|"[^"]*"|[^\s'"#\-][^:]*?|-[^\s:][^:]*?)\s*:(?:\s+(.*))?""")


def detect(repo: Path, files: list[str]) -> list[dict]:
    """Each directory with a go.mod: a Go module."""
    dirs = {posixpath.dirname(f) or "." for f in files if posixpath.basename(f) == "go.mod"}
    return [{"root": d, "stack": "go"} for d in sorted(dirs)]


def _read(repo: Path, f: str) -> str:
    try:
        return (Path(repo) / f).read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return ""


def _scalar(v: str):
    v = v.strip()
    if v[:1] == "[" and v[-1:] == "]":  # ponytail: a flow list of scalars, no nesting
        return [_scalar(x) for x in v[1:-1].split(",") if x.strip()]
    if v[:1] == "{" and v[-1:] == "}":
        return {}
    if len(v) > 1 and v[0] == v[-1] == '"':
        return re.sub(r"\\(.)", r"\1", v[1:-1])  # a double-quoted escape (`".*\\_test\\.go$"`)
    return v[1:-1] if len(v) > 1 and v[0] == v[-1] == "'" else v


def _item(body: str) -> bool:
    return body == "-" or body.startswith("- ")


def _node(lines: list[list], i: int):
    return (_list if _item(lines[i][1]) else _map)(lines, i, lines[i][0])


def _list(lines: list[list], i: int, ind: int):
    out = []
    while i < len(lines) and lines[i][0] == ind and _item(lines[i][1]):
        rest = lines[i][1][1:].lstrip()
        if not rest:
            i += 1
            if i < len(lines) and lines[i][0] > ind:
                value, i = _node(lines, i)
                out.append(value)
            continue
        if KEY.fullmatch(rest):  # `- key: value` opens a mapping at the key's column
            lines[i] = [ind + len(lines[i][1]) - len(rest), rest]
            value, i = _map(lines, i, lines[i][0])
            out.append(value)
            continue
        out.append(_scalar(rest))
        i += 1
    return out, i


def _map(lines: list[list], i: int, ind: int):
    out = {}
    while i < len(lines) and lines[i][0] == ind and not _item(lines[i][1]):
        m = KEY.fullmatch(lines[i][1])
        i += 1
        if not m:
            continue
        key, value = _scalar(m[1]), (m[2] or "").strip()
        if value[:1] in ("|", ">"):  # a block scalar: its lines are text
            while i < len(lines) and lines[i][0] > ind:
                i += 1
            out[key] = ""
        elif value:
            out[key] = _scalar(value)
        elif i < len(lines) and (lines[i][0] > ind or lines[i][0] == ind and _item(lines[i][1])):
            out[key], i = _node(lines, i)
        else:
            out[key] = None
    return out, i


def yaml(text: str) -> dict:
    """The block mappings and sequences of a YAML document (a golangci-lint config). Anchors and multi-line flow
    values are not read."""
    lines = []
    for raw in text.splitlines():
        line = _uncomment(raw.replace("\t", "    "))
        if line.strip() and line.strip() not in ("---", "..."):
            lines.append([len(line) - len(line.lstrip(" ")), line.strip()])
    value = _node(lines, 0)[0] if lines else {}
    return value if isinstance(value, dict) else {}


def config(repo: Path, f: str) -> dict | None:
    """A golangci-lint config as data, or None when it cannot be read."""
    text = _read(repo, f)
    try:
        data = json.loads(text) if f.endswith(".json") else tomllib.loads(text) if f.endswith(".toml") else yaml(text)
    except (ValueError, tomllib.TOMLDecodeError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


def _get(data, *keys):
    for k in keys:
        data = data.get(k) if isinstance(data, dict) else None
    return data


def _names(value) -> set[str]:
    return {v for v in value if isinstance(v, str)} if isinstance(value, list) else set()


def enabled(data: dict) -> tuple[set[str], bool, dict]:
    """(the linters named as on, whether every other linter is on too, the linters' settings), v2 or v1."""
    linters = data.get("linters") if isinstance(data.get("linters"), dict) else {}
    on, off = _names(linters.get("enable")), _names(linters.get("disable"))
    if str(data.get("version", "1")).strip("'\"") == "2":
        default = linters.get("default", "standard")
        everything = default in ("all", "fast")
        base = DEFAULT["2"] if default == "standard" else set()
        settings = linters.get("settings")
    else:
        everything = str(linters.get("enable-all")).lower() == "true"
        base = set() if str(linters.get("disable-all")).lower() == "true" else DEFAULT["1"]
        settings = data.get("linters-settings")
    return (base | on) - off, everything, settings if isinstance(settings, dict) else {}


NOLINT = re.compile(r"//\s*nolint:([\w-]+(?:\s*,\s*[\w-]+)*)")


def stale_suppressions(repo: Path, files: list[str], component: dict, hits: list[dict]) -> str | None:
    """The nolint comments among the component's suppression hits that name only linters the
    nearest golangci-lint config does not enable (nor format with): they silence nothing. None when there are none,
    no config is read, or every linter is on."""
    listed = set(files)
    cfg = next((f for d in lookup_dirs(component) for n in CONFIGS if (f := in_dir(d, n)) in listed), None)
    data = config(repo, cfg) if cfg else None
    if data is None:
        return None
    on, everything, _ = enabled(data)
    formatters = data.get("formatters") if isinstance(data.get("formatters"), dict) else {}
    on = {n.lower() for n in on | _names(formatters.get("enable"))}
    if everything:
        return None
    dead: dict[str, int] = {}
    texts: dict[str, list[str]] = {}
    first = None  # the finding cites the first such comment, not the hot spot
    for h in hits:
        if h["rule"] != "nolint":
            continue
        lines = texts.setdefault(h["path"], _read(repo, h["path"]).splitlines())
        m = NOLINT.search(lines[h["line"] - 1]) if h["line"] <= len(lines) else None
        names = {n.strip().lower() for n in m[1].split(",")} if m else set()
        if names and "all" not in names and not names & on:
            for n in names:
                dead[n] = dead.get(n, 0) + 1
            dead[""] = dead.get("", 0) + 1
            first = first or f"{h['path']}:{h['line']}"
    if not dead:
        return None
    total = dead.pop("")
    one = total == 1
    return (f"{total} nolint comment{'' if one else 's'} name{'s' if one else ''} only linters "
            f"{posixpath.basename(cfg)} does not enable ({', '.join(sorted(dead, key=lambda n: (-dead[n], n)))}), so "
            f"{'it silences' if one else 'they silence'} nothing ({first}{'' if one else ' and more'})")


def _applies(rule: dict, mine: list[str], base: str = "") -> bool:
    """A depguard rule's `files` reach one of the component's files ($all, $test, or a glob; no list is $all). A
    glob is matched on the file's absolute path, so a relative one (`internal/api/*.go`) matches no file
    (golangci-lint 2.16 reports nothing with it); `${base-path}/x/*.go` is matched from the config's folder.
    ponytail: `!` negations are not read, so a rule narrowed by one still counts"""
    pats = [p for p in _names(rule.get("files")) if not p.startswith("!")] if "files" in rule else ["$all"]
    gos = ["/" + f for f in mine if f.endswith(".go")]
    rel = [f[len(base) + 2:] if base else f[1:] for f in gos if not base or f.startswith(f"/{base}/")]
    return any(p == "$all" and gos or p == "$test" and any(f.endswith("_test.go") for f in gos)
               or any(fnmatch.fnmatchcase(f, p) for f in gos)
               or p.startswith("${base-path}/") and any(fnmatch.fnmatchcase(f, p[len("${base-path}/"):]) for f in rel)
               for p in pats)


def rules(data: dict, mine: list[str], module: str | None, base: str = "") -> dict[str, bool]:
    """What the config's linters ban for the component's files: a banned-API list (depguard `deny`, forbidigo
    `forbid`), a boundary (a depguard `deny` of the module's own packages), project rules (those, plus gocritic's
    ruleguard rules and module plugins)."""
    on, everything, settings = enabled(data)
    off = _names(_get(data, "linters", "disable"))

    def live(name: str) -> bool:
        return name in on or everything and name not in off

    written = [d for name, rule in (_get(settings, "depguard", "rules") or {}).items()
               if isinstance(rule, dict) and _applies(rule, mine, base) for d in rule.get("deny") or []
               if isinstance(d, dict)]
    deny = written if live("depguard") else []
    forbid = live("forbidigo") and bool(_get(settings, "forbidigo", "forbid"))

    def own_of(denies):
        return module and [d for d in denies if str(d.get("pkg", "")) == module
                           or str(d.get("pkg", "")).startswith(module + "/")]
    own = own_of(deny)
    ruleguard = live("gocritic") and bool(_get(settings, "gocritic", "settings", "ruleguard", "rules"))
    plugins = bool(settings.get("custom") or _get(data, "linters-settings", "custom"))
    nowhere = [d for name, rule in dead_rules(data).items() for d in rule.get("deny") or [] if isinstance(d, dict)]
    return {"banned_api": bool(deny) or forbid, "boundary": bool(own), "custom": bool(deny) or forbid or ruleguard or plugins,
            "any": bool(on) or everything,
            # a boundary written in depguard's settings while depguard is off: no boundary, and the audit can tell
            "boundary_off": not own and bool(own_of(written)),
            # one whose `files` globs match no file anywhere: no boundary either, and the audit can tell
            "boundary_nowhere": not own and live("depguard") and bool(own_of(nowhere)) and next(
                p for rule in dead_rules(data).values() for p in _names(rule.get("files")) if not p.startswith("!"))}


def _dead_glob(p: str) -> bool:
    """A depguard `files` glob that matches no file: depguard matches globs against absolute paths, so one that
    starts with neither `/`, `*`, `$` nor `${base-path}/` (`internal/api/*.go`) can match nothing."""
    return not p.startswith(("/", "*", "$", "!"))


def dead_rules(data: dict) -> dict[str, dict]:
    """The depguard rules (by name) whose every `files` glob is one _dead_glob says matches no file."""
    rules_ = _get(enabled(data)[2], "depguard", "rules") or {}
    return {n: r for n, r in rules_.items() if isinstance(r, dict) and "files" in r and (pats := [
        p for p in _names(r.get("files")) if not p.startswith("!")]) and all(_dead_glob(p) for p in pats)}


def _hit(pats, text: str) -> bool:
    for p in _names(pats):
        try:
            if re.search(p, text):
                return True
        except re.error:
            continue
    return False


def excluded(data: dict, rel: str) -> bool:
    """golangci-lint leaves the file out of every linter: v2 `linters.exclusions.paths`, v1 `issues.exclude-dirs`,
    `issues.exclude-files`, `run.skip-dirs`, `run.skip-files` (regular expressions, here on the path relative to
    the config's directory). `formatters.exclusions.paths` only stops formatting, so it is not read.
    ponytail: v1's default skip-dirs (vendor, testdata, ...) are not applied; drafting leaves those out already"""
    d = posixpath.dirname(rel)
    return (_hit(_get(data, "linters", "exclusions", "paths"), rel) or _hit(_get(data, "issues", "exclude-files"), rel)
            or _hit(_get(data, "run", "skip-files"), rel) or bool(d) and (
                _hit(_get(data, "issues", "exclude-dirs"), d) or _hit(_get(data, "run", "skip-dirs"), d)))


def _action_dirs(repo: Path, files: list[str], workflows: set[str]) -> dict[str, list[str]]:
    """golangci-lint-action step -> the `with: working-directory` of each of its steps in these workflows ("."
    when it sets none): the action lints that directory."""
    out: dict[str, list[str]] = {}
    for wf in files:
        if not wf.startswith(".github/workflows/") or posixpath.basename(wf) not in workflows:
            continue
        lines = _read(repo, wf).splitlines()
        for i, line in enumerate(lines):
            m = re.match(r"(\s*(?:-\s+)?)uses:\s*['\"]?((?:golangci/golangci-lint-action|dominikh/staticcheck-action)@[^\s'\"#]+)", line)
            if not m:
                continue
            col, wd = len(m[1]), "."
            for nxt in lines[i + 1:]:  # the step's keys sit at the `uses:` column, its next step left of it
                if nxt.strip() and not nxt.lstrip().startswith("#") and len(nxt) - len(nxt.lstrip()) < col:
                    break
                if w := re.match(r"\s+working-directory:\s*['\"]?([^\s'\"#]+)", nxt):
                    wd = posixpath.normpath(w[1].removeprefix("./"))
            out.setdefault(m[2], []).append(wd)
    return out


def _wrapper(repo: Path, listed: set[str], seg: str, cwd: str | None) -> bool:
    """`go run <in-repo program>` with an environment variable set to the golangci-lint package, which the
    program reads and runs (a `make lint-go`: `GOLANGCI_LINT_PACKAGE=... go run ./tools/lint-go-all.go`)."""
    words = next((w for w, _ in stages(seg) if "go" in w), [])
    at = next((k for k in range(len(words) - 2) if words[k:k + 2] == ["go", "run"]), None)
    env = dict(re.findall(r"(?<![\w$])(\w+)=(\S*golangci-lint\S*)", seg))
    if at is None or not env:
        return False
    target = posixpath.normpath(posixpath.join(cwd or ".", words[at + 2]))
    srcs = [target] if target in listed else [f for f in listed if posixpath.dirname(f) == target and f.endswith(".go")]
    text = "".join(_read(repo, f) for f in srcs if f.endswith(".go"))
    return "exec.Command" in text and any(f'os.Getenv("{v}")' in text for v in env)


def lints(seg: str) -> bool:
    """A command runs golangci-lint's linters: `golangci-lint run`, by `go tool`, or `go run <its package> run`.
    `./custom-gcl run` too, the binary `golangci-lint custom` builds from .custom-gcl.yml
    (golangci-lint with the module plugins that file lists). Its package path given to anything but `go run`
    (`go install`, `go get`) installs it and runs nothing. ponytail: its default name only, not a `name:` set there"""
    for words, _ in stages(seg):
        for k, w in enumerate(words):
            name = posixpath.basename(w.split("@")[0])
            go_run = words[:2] == ["go", "run"] and k > 1 and all(x.startswith("-") for x in words[2:k])
            if (name in ("golangci-lint", "custom-gcl") or versioned(w, "golangci-lint")) and (
                    k == 0 or words[k - 1] in ("tool", "run") or go_run):
                return words[k + 1:k + 2] == ["run"] or words[k + 1:] == []
    return False


# files that may run golangci-lint: CI and pre-commit YAML, make/just/task recipes, shell scripts, mage, npm scripts
RUNNER_FILES = re.compile(r"(?:.*/)?(?:[^/]+\.(?:ya?ml|sh|bash|mk)|(?:GNU)?[Mm]akefile|\.?[Jj]ustfile|magefile\.go"
                          r"|magefiles/[^/]+\.go|package\.json|Jenkinsfile|Dockerfile)")


# runner files the audit follows CI's commands into: a mention there counts only when CI reaches it
FOLLOWED_FILES = re.compile(r"(?:.*/)?(?:[^/]+\.(?:sh|bash|mk)|(?:GNU)?[Mm]akefile|\.?[Jj]ustfile|package\.json)")


@functools.cache  # asked per component; files is a tuple
def golangci_dead(repo: Path, files: tuple[str, ...]) -> bool:
    """The audit read CI commands, and no CI command, recipe, script or hook file of the repo names golangci-lint
    (its config files aside): the config lints nothing, and its rules count for nothing. A local `make lint` keeps
    it configured; golangci_unrun says whether CI runs it. ponytail: a name is searched, not a run traced"""
    cmds = [cmd for _, cmd, _ in ci_runs(repo, list(files))]
    return bool(cmds) and not any("golangci" in cmd for cmd in cmds) and not any(
        RUNNER_FILES.fullmatch(f) and posixpath.basename(f) not in CONFIGS and "golangci" in _read(repo, f)
        for f in files)


@functools.cache  # asked per component; files is a tuple
def golangci_unrun(repo: Path, files: tuple[str, ...]) -> bool:
    """The audit read CI commands, and neither they (followed into the scripts, recipes and package scripts they
    run; an install runs nothing) nor a runner file CI may reach names golangci-lint (its config files aside): the
    config lints nothing. A Makefile, justfile, package.json or script counts only when some CI command calls that
    runner at all (a `make lint` target in a repo whose CI never runs make keeps nothing alive), since a call the
    audit cannot follow (make inside a container) may still reach it. ponytail: a name is searched, not a run
    traced, so a mention keeps it."""
    runs = [(cmd, cwd) for _, cmd, cwd in ci_runs(repo, list(files))]
    if not runs:
        return False
    followed = [cmd for cmd, _ in follow_scripts(repo, runs, files=list(files))]
    if any("golangci" in cmd for cmd in followed):
        return False
    said = " ".join(followed)

    def called(f: str) -> bool:
        base = posixpath.basename(f)
        if not FOLLOWED_FILES.fullmatch(f):
            return True  # a pre-commit hook, mage, another CI system: not read through
        runner = (r"make" if re.search(r"[Mm]akefile$|\.mk$", base) else r"just" if "ustfile" in base
                  else r"npm|pnpm|yarn|bun" if base == "package.json" else re.escape(base))
        return re.search(rf"(?<![\w-])(?:{runner})(?![\w-])", said) is not None
    def text(f: str) -> str:
        # a workflow the audit does not count (a release-only one) still says the team runs it; an install line
        # (`go install <golangci-lint package>@v2`) runs nothing
        return "\n".join(line for line in _read(repo, f).splitlines() if not INSTALL.search(line.strip(" -").removeprefix(
            "run:").strip())) if f.startswith(".github/workflows/") else _read(repo, f)
    return not any(RUNNER_FILES.fullmatch(f) and posixpath.basename(f) not in CONFIGS and "golangci" in text(f)
                   and called(f) for f in files)


# golangci-lint v2 named by the repo: its module path, the action's v7 and later (which run only v2), a pinned 2.x
V1 = re.compile(r"golangci-lint-action@v[1-6]\b|golangci-lint[ =@:]+v?1\.\d|version:\s*['\"]?v?1\.\d")
V2 = re.compile(r"golangci-lint/v2/|golangci-lint-action@v(?:[7-9]|[1-9]\d)\b|golangci-lint[ =@:]+v?2\.\d")


def unloadable(repo: Path, files: list[str], cfg: str) -> str | None:
    """Why golangci-lint cannot load the config: a v1-format config (no `version: "2"`) in a repo whose CI, recipes
    or tool pins name golangci-lint v2, which refuses it. None otherwise."""
    data = config(repo, cfg)
    if data is None or str(data.get("version", "1")).strip("'\"") == "2":
        return None
    named = next((f for f in files if (f.startswith(".github/") or RUNNER_FILES.fullmatch(f)
                                       or posixpath.basename(f) in (".tool-versions", "mise.toml", ".mise.toml", "go.mod"))
                  and posixpath.basename(f) not in CONFIGS and V2.search(_read(repo, f))), None)
    if named is not None:
        return (f"{cfg} is in golangci-lint v1 format, and {named} names golangci-lint v2, which cannot load it "
                "(run `golangci-lint migrate`)")
    # nothing pins a version: an install today gets v2, which refuses the config (no check changes on that)
    pinned = any((f.startswith(".github/") or RUNNER_FILES.fullmatch(f) or posixpath.basename(f) in (
        ".tool-versions", "mise.toml", ".mise.toml", "go.mod")) and posixpath.basename(f) not in CONFIGS
        and V1.search(_read(repo, f)) for f in files)
    return None if pinned else (f"{cfg} is in golangci-lint v1 format and nothing in the repository pins a "
                                "golangci-lint version: the current release (v2) cannot load it (pin a v1 release, or "
                                "run `golangci-lint migrate`)")


# A golangci-lint config downloaded at run time: a curl or wget in a file (or CI command) that also
# names a remote golangci config URL, or writes one (`-o .golangci.yml`)
FETCH = re.compile(r"(?<![\w-])(?:curl|wget)(?![\w-])")
REMOTE_CONFIG = re.compile(r"https?://\S*golangci[\w.-]*\.(?:ya?ml|toml|json)\b|(?<!\S)(?:-o|--output|-O|"
                           r"--output-document)[\s=]+['\"]?\S*\.golangci[\w.-]*\.(?:ya?ml|toml|json)\b")


@functools.cache  # asked per component; files is a tuple
def fetched_config(repo: Path, files: tuple[str, ...]) -> str | None:
    """The CI command, recipe or script file that downloads a golangci-lint config, when one also runs
    golangci-lint (it or another file): the config exists only at run time, so its rules cannot be read."""
    cmds = [f"{wf}: {cmd}" for wf, cmd, _ in ci_runs(repo, list(files))]
    texts = [(f, _read(repo, f)) for f in files if RUNNER_FILES.fullmatch(f) and posixpath.basename(f) not in CONFIGS]
    texts = [(f, t) for f, t in texts if "golangci" in t]
    if not texts and not any("golangci" in c for c in cmds):
        return None
    return next((c for c in cmds if FETCH.search(c) and REMOTE_CONFIG.search(c)), None) or next(
        (f for f, t in texts if FETCH.search(t) and REMOTE_CONFIG.search(t)), None)


# A Go test (a `dependency_boundary_test.go`) that reads the imports of the module's packages
# (go/parser ImportsOnly, `go list -deps`, golang.org/x/tools/go/packages, go/build) and fails on a forbidden one is
# a boundary check, run by `go test`. ponytail: by file name and a read of its text, not of the rule it asserts
BOUNDARY_TEST_NAME = re.compile(r"(?i)(?:boundar|import|depend|arch|layer)\w*_test\.go$")
GO_READS_IMPORTS = re.compile(r"\bparser\.ImportsOnly\b|\"list\",\s*\"-deps\"|\bgo list -deps\b|\bpackages\.Load\("
                              r"|\bbuild\.Import(?:Dir)?\(")
GO_TEST_FAILS = re.compile(r"\bt\.(?:Error|Errorf|Fatal|Fatalf|Fail)\b|\b(?:require|assert)\.\w+\(")


def boundary_tests(repo: Path, mine: list[str], module: str | None) -> list[str]:
    return [f for f in mine if BOUNDARY_TEST_NAME.search(posixpath.basename(f)) and "/testdata/" not in f
            and GO_READS_IMPORTS.search(t := _read(repo, f)) and GO_TEST_FAILS.search(t)
            and re.search(r"\.Imports\b|-deps|\.Deps\b", t)
            # it fences the module's own packages (its path, or read from go.mod), not a third-party one
            and (re.search(r"\bgo\.mod\b|\bmodulePath\b|\bModule\.Path\b", t) or module and module in t)]


NAMED = re.compile(r"golangci-lint\b[^\n;&|]*?(?<!\S)(?:-c|--config)(?:=|\s+)['\"]?([^\s;&|'\"]+)")


def named_config(repo: Path, files: list[str], runs: list, dirs: list[str], near: set[str]) -> str | None:
    """The config a golangci-lint command names by `-c`/`--config` (any file name: `-c ./golangci.yml`) in a
    CI command, recipe or script, relative to where it runs
    (the file's folder), when it sits at or above the component's root or is the component's own."""
    listed = set(files)
    said = [(cmd, cwd or ".") for _, cmd, cwd in runs] + [
        (_read(repo, f), posixpath.dirname(f) or ".") for f in files
        if RUNNER_FILES.fullmatch(f) and posixpath.basename(f) not in CONFIGS and "golangci" in _read(repo, f)]
    for text, cwd in said:
        for m in NAMED.finditer(text):
            p = posixpath.normpath(posixpath.join(cwd, m[1]))
            if p in listed and ((posixpath.dirname(p) or ".") in dirs or p in near):
                return p
    return None


def facts(repo: Path, files: list[str], component: dict, owned: list[str] | None = None) -> dict:
    mine = owned_files(files, component, owned)
    dirs, near = lookup_dirs(component), set(mine)
    listed = set(files)

    def found(*names: str) -> str | None:
        """The nearest file of these names at or above the component's root, else the shallowest one it owns."""
        return next((f for d in dirs for n in names if (f := in_dir(d, n)) in listed), None) or next(
            (f for f in sorted(near, key=lambda f: f.count("/")) if posixpath.basename(f) in names), None)

    gomod = found("go.mod")
    m = re.search(r"(?m)^module\s+(\S+)", _read(repo, gomod)) if gomod else None
    module = m[1] if m else None
    cfg_file = found(*CONFIGS) or named_config(repo, files, ci_runs(repo, files, component, owned), dirs, near)
    data = config(repo, cfg_file) if cfg_file else None
    dead = data is not None and golangci_dead(repo, tuple(files))
    base = posixpath.dirname(cfg_file) if cfg_file else ""
    # the component's Go files golangci-lint lints: its own excludes are its scope
    linted = [f for f in mine if f.endswith(".go") and not (data is not None and excluded(
        data, f[len(base) + 1:] if base else f))]
    got = rules(data, linted, module, base) if data is not None and linted and not dead else {}
    switched_on = data is not None and any(enabled(data)[:2])

    credited = ast_grep_rules(repo, files, mine)
    runs = ci_runs(repo, files, component, owned)
    semgrep = semgrep_rules(repo, files, runs, mine)
    commands = [(seg, cwd) for _, cmd, cwd in runs for seg in segments(cmd)]
    actions = _action_dirs(repo, files, {wf for wf, _, _ in runs})
    # the action lints its working-directory's Go module (`./...` stops at a nested go.mod, as for `go` commands):
    # a step whose module holds none of the component's files misses it (root CI never lints a nested module)
    mods = {f for f in files if posixpath.basename(f) == "go.mod"}

    def module_of(d: str) -> str | None:
        return _go_module(d, mods) if mods else "."

    reach = {a for a, wds in actions.items() if any(
        any((d == "." or f.startswith(d + "/")) and module_of(posixpath.dirname(f) or ".") == module_of(d)
            for f in mine) for d in wds)}
    lint_cmds = [s for s, cwd in commands if s.startswith((ACTION, STATIC_ACTION)) and (s in reach or s not in actions)
                 or lints(s) or _wrapper(repo, listed, s, cwd)]

    def reaches(s: str, cwd: str | None) -> bool:
        """A golangci-lint run lints a Go file of the component: the action by its working-directory's module,
        a command by the module where it runs (`./...` stops at a nested go.mod). ponytail: a command's path
        arguments are not read, and a wrapper program is taken to reach everything."""
        if s.startswith(ACTION):
            return s in reach or s not in actions
        d = posixpath.normpath(cwd or ".")
        return _wrapper(repo, listed, s, cwd) or any(
            f.endswith(".go") and (d == "." or f.startswith(d + "/"))
            and module_of(posixpath.dirname(f) or ".") == module_of(d) for f in mine)
    # With golangci-lint run by CI, the config's rules (banned API,
    # boundary, project rules) count only for a component one of those runs lints, as for ESLint
    golangci_runs = [(s, cwd) for s, cwd in commands if s.startswith(ACTION) or lints(s)
                     or _wrapper(repo, listed, s, cwd)]
    unreached = {}  # check id -> why the config's rule counts for nothing here, left unknown
    # A config above the component's own go.mod lints it only through a run in that module: with CI read and no
    # such run seen (golangci-lint only in a continue-on-error job, or in a local recipe), its rules do not count
    nested = bool(runs) and bool(linted) and all(
        module_of(posixpath.dirname(f) or ".") != module_of(base or ".") for f in linted)
    if got and (golangci_runs or nested) and not any(reaches(s, cwd) for s, cwd in golangci_runs):
        why = (f"{cfg_file} sets this rule, but no golangci-lint run the audit read lints this component's Go "
               "module (`./...` stops at a nested go.mod); a run the audit cannot read may still reach it")
        unreached = {cid: why for key, cid in (("banned_api", "l1.banned_api_list"), ("custom", "l2.custom_rules_present"),
                                               ("boundary", "l1.boundaries_declared")) if got.get(key)}
        got = {**got, "banned_api": False, "boundary": False, "custom": False}
    elif got.get("custom") and not golangci_runs and golangci_unrun(repo, tuple(files)):
        # only a local recipe (a `make lint` CI never calls) runs the config: as for Rust's local-only lists, its ban
        # list still counts as configured, but its custom rules are not credited, since only that local run enforces them
        unreached = {"l2.custom_rules_present": (
            f"{cfg_file} sets custom rules, but no CI command the audit read runs golangci-lint (only a local recipe "
            "names it); a run the audit cannot read may still lint this component")}
        got = {**got, "custom": False}
    rule_tests = [] if got.get("boundary") else boundary_tests(repo, mine, module)
    tokens = {"linter": ["ast-grep", "sg scan", "golangci-lint"] + lint_cmds, "typechecker": list(COMPILERS),
              "boundary": ["golangci-lint"] + lint_cmds + ["go test", "gotestsum"] * bool(rule_tests)}
    # golangci-lint run by CI with no config of its own lints with its default linters (as the lint action does)
    defaults = data is None and any(s.startswith(ACTION) or tool_at(s, "golangci-lint") is not None for s in lint_cmds)
    fetched = fetched_config(repo, tuple(files)) if data is None else None
    golangci = "golangci-lint" if got.get("any") or defaults or fetched else None
    static = any(s.startswith(STATIC_ACTION) for s in lint_cmds)
    linter = golangci or ("staticcheck" if static else None) or ("ast-grep" if credited or semgrep else None)
    # a config that switches every linter off, or whose excludes leave every Go file out, lints nothing here; go vet
    # or staticcheck run in CI on the component's files is still the linter then
    vet = next((t for t in ("go vet", "go tool staticcheck", "staticcheck") for s, cwd in commands
                if tool_at(s, t) is not None and command_reaches(s, cwd, t, mine, files)), None)
    linter = linter or (vet if data is not None else None)
    return {
        "linter": linter,
        "linter_miss": None if linter or data is None
        else f"{cfg_file} configures golangci-lint, but no CI command, recipe or script runs it: the config " \
             "lints nothing" if dead
        else f"{cfg_file} enables no linter" if not switched_on
        else f"{cfg_file} excludes every Go file of this component from linting",
        "typechecker": "go build" if gomod and any(f.endswith(".go") for f in mine) else None,
        "strict": False,
        "strict_na": "the Go compiler has no strict mode",
        "boundaries": "depguard" if got.get("boundary") else (
            f"an import-rule test ({rule_tests[0]})" if rule_tests else False),
        "boundaries_miss": f"{cfg_file} has a depguard rule denying the module's own packages, but depguard is not "
                           "switched on" if got.get("boundary_off") and not rule_tests else None,
        "banned_api": bool(got.get("banned_api")) or bool(banned_api_rules(repo, credited)) or bool(semgrep),
        "custom_rules": bool(got.get("custom")) or bool(credited) or bool(semgrep),
        "ci_tokens": {k: list(dict.fromkeys(v)) for k, v in tokens.items()},
        # a boundary other than a depguard rule (Go's `internal/` packages, an import test) is not read
        # a rule whose `files` glob looks dead stays unknown, said in the detail: the reading of depguard's glob
        # matching is the audit's, and a wrong fail costs more than an unknown
        "unknown": [] if rule_tests or got.get("boundary_off") else ["boundaries"],
        # what the core's texts say this stack reads
        "banned_api_tools": "forbidigo `forbid` or depguard `deny` in the golangci-lint config",
        "boundary_read": "reads a boundary check only as a depguard `deny` of the module's own packages, and finds none"
                         + (f" with a `files` glob that matches a file (`{got['boundary_nowhere']}` in {cfg_file} "
                            "looks like it matches none: depguard matches globs against absolute paths, so start it "
                            "with `**/`)" if got.get("boundary_nowhere") and not rule_tests else ""),
        "unrecognised": {"linter": cfg_file} if cfg_file and data is None else {},
        # A config fetched at run time is a configured linter whose rules the audit cannot read
        "config_unknown": {cid: f"{fetched} downloads the golangci-lint config its runs lint with, so its rules cannot be "
                                f"read from the repository" for cid in ("l1.banned_api_list", "l2.custom_rules_present",
                                                                        "l1.boundaries_declared")} if fetched else unreached,
        "unknown_ci": [],
        "ci_followed": [s for s in lint_cmds if not s.startswith((ACTION, STATIC_ACTION))],
    }
