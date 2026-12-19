"""Generic stack: ast-grep rules for any language, plus the build tools' own linters it can read (clippy and the
Rust compiler, checkstyle through Maven or Gradle, lintr). Only used when config assigns "stack": "generic"."""
import importlib.util
import posixpath
import re
import tomllib
from functools import cache
from pathlib import Path

from slopdr.adapters import (ancestors, ast_grep_rules, banned_api_rules, _view_reaches, ci_runs, component_roots,
                             _past_xargs, follow_scripts, in_dir, lookup_dirs, owned_files, ran, runs_token, segments, tool_at, words_of)
from slopdr.semgrep import semgrep_rules

CODE = (".go", ".rs", ".py", ".java", ".kt", ".rb", ".c", ".cc", ".cpp", ".cs", ".swift", ".php", ".js", ".ts", ".r",
        ".R", ".scala", ".ex", ".exs", ".dart", ".lua")  # source files of languages other than the shell
# Go code in a generic component is read by the go stack (configs written before it existed name generic)
_spec = importlib.util.spec_from_file_location("slopdr_adapter_go_for_generic", Path(__file__).parent.parent / "go" / "adapter.py")
GO = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(GO)

MARKERS = {"pom.xml", "build.gradle", "build.gradle.kts"}  # a Cargo.toml is the rust stack's


@cache
def _rust():
    """The rust stack's module, loaded on first use: it loads this one for its helpers."""
    spec = importlib.util.spec_from_file_location("slopdr_adapter_rust_for_generic",
                                                  Path(__file__).parent.parent / "rust" / "adapter.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
# Maven's default lifecycle in order: a goal bound to a phase runs for that phase and every later one
PHASES = ["validate", "initialize", "generate-sources", "process-sources", "generate-resources", "process-resources",
          "compile", "process-classes", "generate-test-sources", "process-test-sources", "generate-test-resources",
          "process-test-resources", "test-compile", "process-test-classes", "test", "prepare-package", "package",
          "pre-integration-test", "integration-test", "post-integration-test", "verify", "install", "deploy"]
MVN_VALUED = {"-f", "--file", "-pl", "--projects", "-P", "--activate-profiles", "-s", "--settings", "-gs",
              "--global-settings", "-T", "--threads", "-rf", "--resume-from", "-l", "--log-file", "-b", "--builder"}
GRADLE_PLUGIN = re.compile(r"""\bid\s*\(?\s*["']checkstyle["']|apply\s*\(?\s*plugin\s*[:=]\s*["']checkstyle["']""")
# the Gradle checkstyle plugin's tasks, and the lifecycle tasks that depend on them
GRADLE_TASKS = {"check", "build", "checkstyleMain", "checkstyleTest"}
# A Gradle module of an Android app or library (the Android Gradle plugin, by id or version-catalog alias): Android
# Lint is part of that plugin, with no config file of its own, and its `lint*` tasks run it
ANDROID_PLUGIN = re.compile(r"\bcom\.android\.(?:application|library|dynamic-feature)\b"
                            r"|\bplugins\.android\.(?:application|library)\b")
# lint, lintDebug, lintRelease, lintVitalRelease; not lintFix (fixes), lintAnalyze* or lintReport* (no verdict)
ANDROID_LINT_TASK = re.compile(r"lint(?!Fix|Analyze|Report)(?:[A-Z]\w*)?")
ABORT_OFF = re.compile(r"\babortOnError\s*(?:=\s*)?false\b|\bisAbortOnError\s*=\s*false\b")
SHELLCHECK_HOOK = re.compile(r"(?m)^\s*-?\s*repo:\s*['\"]?https?://github\.com/(?:shellcheck-py/shellcheck-py"
                             r"|koalaman/shellcheck-precommit)\b")
# linter configs of tools this stack does not read: found, they make the linter check "can't tell", not a fail
# a crate-level (inner) allow naming `warnings`, `clippy::all` or `clippy::style` (the disallowed_* lints' group)
SILENCED = re.compile(r"#!\[\s*allow\s*\([^)]*(?<![\w:])(?:warnings|clippy::all|clippy::style)\b(?!::)")


def _lint_level(lints: dict, tool: str, name: str):
    """The level a Cargo lint table sets for a lint or group (`"allow"`, or `{ level = "allow", ... }`), or None."""
    v = lints[tool].get(name) if isinstance(lints.get(tool), dict) else None
    return v.get("level") if isinstance(v, dict) else v


def _cargo_silenced(text: str) -> bool:
    """A Cargo.toml's `[lints]` or `[workspace.lints]` allows the group holding the disallowed_*
    lints (clippy `style`, or `all` with `style` not set back on, or rust `warnings`) and sets none of them back on.
    ponytail: read for every Cargo.toml at or above the crate, `workspace = true` or not; priorities are not read."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return False
    for lints in (data.get("lints"), (data.get("workspace") or {}).get("lints")):
        if not isinstance(lints, dict):
            continue

        style = _lint_level(lints, "clippy", "style")
        if (style == "allow" or _lint_level(lints, "clippy", "all") == "allow" and style is None
                or _lint_level(lints, "rust", "warnings") == "allow") and not any(
                _lint_level(lints, "clippy", f"disallowed_{k}") not in (None, "allow")
                for k in ("methods", "types", "macros")):
            return True
    return False


# rg/grep options that take the next word as their value (the rest are flags, or `--opt=value`)
SEARCH_VALUED = {"-e", "--regexp", "-f", "--file", "-g", "--glob", "--iglob", "-t", "--type", "-T", "--type-not",
                 "-A", "-B", "-C", "--after-context", "--before-context", "--context", "-m", "--max-count",
                 "--max-depth", "-d", "-D", "-j", "--threads", "-E", "--encoding", "-M", "--max-columns", "-r",
                 "--replace", "--pre", "--pre-glob", "--type-add", "--ignore-file", "--sort", "--sortr", "--color",
                 "--colors", "--exclude", "--include", "--exclude-dir"}


def _search_targets(view: list[str], cwd: str | None) -> list[str] | None:
    """The paths an rg/grep command searches (from the command name on), resolved against cwd; None for a grep
    that reads its input (no path and no -r)."""
    words, out, pattern, skip = view[1:], [], any(w in ("-e", "--regexp", "-f", "--file") for w in view), False
    recursive = view[0].endswith("rg") or any(re.fullmatch(r"-\w*[rR]\w*|--recursive|--dereference-recursive", w)
                                               for w in words)
    for w in words:
        if skip or w.startswith("-"):
            skip = not skip and w in SEARCH_VALUED
            continue
        if not pattern:
            pattern = True  # the first word is the pattern
            continue
        out.append(posixpath.normpath(posixpath.join(cwd or ".", w)))
    return out or ([posixpath.normpath(cwd or ".")] if recursive else None)


def ban_searches(runs: list[tuple[str, str, str | None]], code: list[str]) -> list[str]:
    """Each CI command (a script's lines read as its own) that searches source with
    rg or grep and fails on a match: `! rg PATTERN PATHS`, `rg ... && exit 1`, or `if rg ...` with an `exit 1` in
    the next three commands. It bans what the pattern matches when its paths reach one of the `code` files.
    ponytail: rg's --glob/--type filters and the exact if/fi block are not read"""
    out = []
    for i, (wf, cmd, cwd) in enumerate(runs):
        text = cmd.strip()
        fails = (text.startswith("! ") or re.search(r"&&\s*exit\s+[1-9]", text) or text.startswith("if ") and any(
            re.fullmatch(r"\s*exit\s+[1-9]\d*\s*", c) for _, c, _ in runs[i + 1:i + 4]))
        if not fails or re.search(r"\|\|\s*(?:true|:)\b", text):
            continue
        for seg in segments(text.removeprefix("! ").removeprefix("if ")):
            view = next((v for t in ("rg", "grep") if (v := tool_at(seg, t)) is not None), None)
            targets = _search_targets(view, cwd) if view else None
            if targets and any(t == "." or f == t or f.startswith(t + "/") for t in targets for f in code):
                out.append(f"{wf}: {text}")
                break
    return out


C_SOURCES = (".c", ".cc", ".cpp", ".cxx")
C_COMPILERS = ("gcc", "g++", "clang", "clang++", "cc", "c++")
C_BUILD_FILES = re.compile(r"(?:^|/)(?:Dockerfile[\w.-]*|[\w.-]*\.Dockerfile|Makefile|GNUmakefile|[\w.-]+\.mk)$")
COMPILE = re.compile(r"(?<![\w./+-])(?:gcc|g\+\+|clang\+\+|clang|cc|c\+\+)(?:-\d+)?\s[^\n]*")


def _c_compiler(repo: Path, files: list[str], sources: list[str]) -> tuple[str, bool] | None:
    """(compiler, -Werror) of a compiler invocation in a Dockerfile or Makefile that names one of the C/C++ sources
    (its basename, backslash-continued lines joined), else None. ponytail: by file name; a glob or a CMake target is
    not read"""
    if not sources:
        return None
    names = {posixpath.basename(f) for f in sources}
    for f in files:
        if not C_BUILD_FILES.search(f):
            continue
        text = re.sub(r"\\\n", " ", _read(repo, f))
        for m in COMPILE.finditer(text):
            if any(re.search(rf"(?<![\w.-]){re.escape(n)}(?![\w.-])", m[0]) for n in names):
                return m[0].split()[0], "-Werror" in m[0]
    return None


def _disallowed(text: str) -> bool:
    """A clippy.toml sets a non-empty disallowed-methods/-types/-macros list (comments may come first)."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return False
    return any(isinstance(v := data.get(f"disallowed-{k}"), list) and v for k in ("methods", "types", "macros"))


LINTER_CONFIGS = {".swiftlint.yml",
                  "detekt.yml", ".rubocop.yml", ".clang-tidy", "phpcs.xml", "phpcs.xml.dist", ".credo.exs",
                  "checkstyle.xml", "ruff.toml", ".ruff.toml", ".flake8", "eslint.config.js", "eslint.config.mjs",
                  "eslint.config.cjs", "eslint.config.ts", ".eslintrc.json", ".eslintrc.js", "biome.json"}
_JS = (".js", ".mjs", ".cjs", ".jsx", ".ts", ".mts", ".cts", ".tsx", ".vue", ".svelte", ".astro")
# The files each config's linter lints; one that lints none of a component's files
# is never named as the linter it may have. ESLint also lints any extension its config names (`**/*.{json,md}`)
LINTED = {".swiftlint.yml": (".swift",), "detekt.yml": (".kt", ".kts"), ".rubocop.yml": (".rb",),
          ".clang-tidy": (".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp"), "phpcs.xml": (".php",),
          "phpcs.xml.dist": (".php",), ".credo.exs": (".ex", ".exs"), "checkstyle.xml": (".java",),
          "ruff.toml": (".py", ".pyi"), ".ruff.toml": (".py", ".pyi"), ".flake8": (".py",),
          "biome.json": _JS + (".json", ".jsonc", ".css", ".graphql")}


def _lints_some(repo: Path, config: str, mine: list[str]) -> bool:
    exts = LINTED.get(posixpath.basename(config))
    if exts is None:  # an ESLint config
        names = re.findall(r"\*\.\{?([\w,]+)\}?", _read(repo, config))
        exts = _JS + tuple(f".{e}" for group in names for e in group.split(",") if e)
    return any(f.endswith(exts) for f in mine)


TARGET_TABLES = ("lib", "bin", "test", "example", "bench")  # Cargo.toml tables naming a target's `path`


def crate_target(repo: Path, listed: set[str], crate: str, f: str) -> bool:
    """Whether cargo compiles `.rs` file `f` of the crate at `crate` (its Cargo.toml has a [package]): a file under
    src/, examples/ or benches/, the build script (build.rs, or `build = "<path>"` and its folder), a tests/*.rs, a
    tests/<dir>/ that is a test or a test module (main.rs, mod.rs, or a tests/<dir>.rs beside it), or a target's
    own `path`. A fixture .rs elsewhere (an assets/theme_preview.rs, tests/syntax-tests/**) is never built."""
    rel = f if crate == "." else f[len(crate) + 1:]
    parts = rel.split("/")
    if parts[0] in ("src", "examples", "benches") and len(parts) > 1 or rel == "build.rs":
        return True
    if parts[0] == "tests" and len(parts) > 1:
        sub = in_dir(crate, "tests/" + parts[1])
        if len(parts) == 2 or any(p in listed for p in (f"{sub}/main.rs", f"{sub}/mod.rs", f"{sub}.rs")):
            return True
    # a target in a folder of its own (build/main.rs) is that folder's modules too
    return any(rel == p or (posixpath.dirname(p) and rel.startswith(posixpath.dirname(p) + "/"))
               for p in _target_paths(repo, crate))


@cache
def _target_paths(repo: Path, crate: str) -> tuple[str, ...]:
    """The build script and target `path`s a crate's Cargo.toml names, relative to the crate."""
    try:
        manifest = tomllib.loads(_read(repo, in_dir(crate, "Cargo.toml")))
    except tomllib.TOMLDecodeError:
        return ()
    package = manifest.get("package") if isinstance(manifest.get("package"), dict) else {}
    paths = [package.get("build")]
    for v in (manifest.get(k) for k in TARGET_TABLES):
        paths += [t.get("path") for t in (v if isinstance(v, list) else [v]) if isinstance(t, dict)]
    return tuple(posixpath.normpath(p) for p in paths if isinstance(p, str))


def detect(repo: Path, files: list[str]) -> list[dict]:
    """Each directory with a build file of a language that has no stack of its own (the drafting names the
    language from the files it holds)."""
    dirs = {posixpath.dirname(f) or "." for f in files
            if posixpath.basename(f) in MARKERS or f.endswith(".csproj")}
    return [{"root": d, "stack": "generic"} for d in sorted(dirs)]


def _read(repo: Path, f: str) -> str:
    try:
        return (Path(repo) / f).read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return ""


def _checkstyle_phase(pom: str) -> int | None:
    """The lifecycle index from which Maven runs checkstyle:check, from a maven-checkstyle-plugin block with a
    `check` goal (its <phase>, else the goal's default, verify); None when the pom binds none."""
    found = [b for b in re.findall(r"<plugin>(.*?)</plugin>", pom, re.DOTALL) if "maven-checkstyle-plugin" in b
             and re.search(r"<goal>\s*check\s*</goal>", b)]
    phases = [PHASES.index(p) for b in found for p in (re.findall(r"<phase>\s*([\w-]+)\s*</phase>", b) or ["verify"])
              if p in PHASES]
    return min(phases) if phases else None


# These actions run `cargo clippy` with the step's `args`
CLIPPY_ACTIONS = ("actions-rs/clippy-check@", "giraffate/clippy-action@", "auguwu/clippy-action@",
                  "clechasseur/rs-clippy-check@")


def _maven_runs(seg: str, bound: int | None) -> bool:
    words = ran(seg, {"mvn", "mvnw"})
    at = 0 if words else None
    if at is None or any(re.fullmatch(r"-Dcheckstyle\.skip(=true)?", w) for w in words):
        return False
    goals, i, args = [], 0, words[at + 1:]
    while i < len(args):
        word = args[i]
        i += 1
        if word.startswith("-"):
            i += word in MVN_VALUED
            continue
        goals.append(word)
    return any(g.endswith("checkstyle:check") for g in goals) or (
        bound is not None and any(g in PHASES and PHASES.index(g) >= bound for g in goals))


def _gradle_runs(seg: str) -> bool:
    words = ran(seg, {"gradle", "gradlew"})
    at = 0 if words else None
    return at is not None and any(w.rpartition(":")[2] in GRADLE_TASKS for w in words[at + 1:]
                                  if not w.startswith("-"))


def _find_xargs(line: str, seg: str) -> list[str] | None:
    """`find <dirs> ... | xargs [flags] shellcheck <flags>` (seg is the xargs command): shellcheck given the folders
    find starts from (`.` with none), the files it lists being under them. xargs fed anything else is unread.
    ponytail: find's tests (`-name '*.sh'`) are not read, the folders scope it; a `&&` between the two reads as `|`"""
    segs = segments(line)
    at = segs.index(seg) if seg in segs else 0
    if not at or (tool := _past_xargs(words_of(seg)))[:1] != ["shellcheck"] or words_of(seg)[:1] != ["xargs"]:
        return None
    found = words_of(segs[at - 1])
    if found[:1] != ["find"]:
        return None
    starts = []
    for w in found[1:]:
        if w.startswith(("-", "(", "!")):
            break
        starts.append(w)
    return tool + (starts or ["."])


def facts(repo: Path, files: list[str], component: dict, owned: list[str] | None = None) -> dict:
    sgconfig = any(in_dir(root, "sgconfig.yml") in files for root in component_roots(component))
    mine = owned_files(files, component, owned)
    credited = ast_grep_rules(repo, files, mine)
    runs = ci_runs(repo, files, component, owned)
    semgrep = semgrep_rules(repo, files, runs, mine)
    rules = bool(credited) or bool(semgrep)
    dirs, near = set(lookup_dirs(component)), set(mine)

    def found(*names: str) -> list[str]:
        """The files of these names the component owns or that sit in a directory at or above its root."""
        return [f for f in files if posixpath.basename(f) in names and (f in near or (posixpath.dirname(f) or ".") in dirs)]

    commands = [seg for _, cmd, _ in runs for seg in segments(cmd)]
    # ast-grep has no rules of its own: a run of it (the ratchet's) lints a component only through rules that see it
    tokens = {"linter": ["ast-grep", "sg scan"] if rules or sgconfig else [], "typechecker": [], "boundary": []}

    # cargo compiles only the files of a crate (the nearest Cargo.toml with a [package] above them): a workspace's
    # own tests/ outside every crate has no type checker; and only its targets (crate_target)
    crates = {posixpath.dirname(f) or "." for f in files if posixpath.basename(f) == "Cargo.toml"
              and re.search(r"(?m)^\[package\]", _read(repo, f))}
    listed = set(files)

    def crate_of(f: str) -> str | None:
        return next((d for d in ancestors(posixpath.dirname(f) or ".") if d in crates), None)

    rs = [f for f in mine if f.endswith(".rs")]
    built = [f for f in rs if (c := crate_of(f)) is not None and crate_target(repo, listed, c, f)]
    # a .rs file in a crate that is none of its targets (an assets/theme_preview.rs) is a fixture, no Rust to lint
    rust = bool(found("Cargo.toml")) and (bool(built) or any(crate_of(f) is None for f in rs))
    if rust:  # Rust code is read by the rust stack (configs written before it existed name generic)
        return _rust().facts(repo, files, component, owned)
    if not rust and found("go.mod") and any(f.endswith(".go") for f in mine):
        return GO.facts(repo, files, component, owned)
    compiled = bool(built)
    clippy = rust and (bool(found("clippy.toml", ".clippy.toml")) or any(
        re.search(r"(?m)^\[(workspace\.)?lints\.clippy\]", _read(repo, f)) for f in found("Cargo.toml"))
        or any(runs_token(c, "cargo clippy") or c.startswith(CLIPPY_ACTIONS) for c in commands))
    # clippy.toml's disallowed-methods/-types/-macros list (non-empty) bans named APIs (rust-lang clippy, "Lint
    # Configuration"): a banned-API list and a project-specific rule
    disallowed = rust and any(_disallowed(_read(repo, f)) for f in found("clippy.toml", ".clippy.toml"))
    # a crate root's `#![allow(warnings)]` or `#![allow(clippy::all)]` turns the warn-level disallowed_* lints off
    # for the whole crate, whatever `-D warnings` says (vendored crates): one such crate voids the list
    if disallowed:
        mine_crates = {next((d for d in ancestors(posixpath.dirname(f) or ".") if d in crates), None)
                       for f in mine if f.endswith(".rs")} - {None}
        disallowed = not any(SILENCED.search(_read(repo, in_dir(c, f"src/{root}")))
                             for c in mine_crates for root in ("lib.rs", "main.rs")) and not any(
            _cargo_silenced(_read(repo, in_dir(d, "Cargo.toml"))) for d in {a for c in mine_crates for a in ancestors(c)}
            if in_dir(d, "Cargo.toml") in listed)
    # a search CI fails on bans what it matches, in a component of code (a shell-only one is not judged by it)
    banned = ban_searches(runs, [f for f in mine if f.endswith(CODE)])
    if rust:
        tokens["linter"] += ["cargo clippy"] + [c for c in commands if c.startswith(CLIPPY_ACTIONS)]
        tokens["typechecker"] += ["cargo check", "cargo build", "cargo clippy", "cargo test",
                                  "cargo nextest run", "cargo insta test"]  # each compiles it

    # C/C++ sources a Dockerfile or Makefile compiles by name have a compiler the audit can
    # read: it type-checks them, so a CI step must run it (else the in-CI check fails rather than not applying)
    cc = _c_compiler(repo, files, [f for f in mine if f.endswith(C_SOURCES)]) if not rust else None
    if cc:
        tokens["typechecker"] += list(C_COMPILERS) + ["make", "cmake --build"]

    poms, gradles = found("pom.xml"), found("build.gradle", "build.gradle.kts")
    bound = min((p for p in map(_checkstyle_phase, (_read(repo, f) for f in poms)) if p is not None), default=None)
    maven = any("maven-checkstyle-plugin" in _read(repo, f) for f in poms)
    gradle = any(GRADLE_PLUGIN.search(_read(repo, f)) for f in gradles)
    if maven or gradle:
        tokens["linter"] += ["checkstyle"] + [c for c in commands if (maven and _maven_runs(c, bound))
                                              or (gradle and _gradle_runs(c))]
    lintr = bool(found(".lintr"))  # lintr reads .lintr from the package directory, below the component root
    if lintr:
        # lintr runs inside R: `Rscript -e 'lintr::lint_package()'` is the command that runs it
        tokens["linter"] += ["lintr"] + [c for c in commands if ran(c, {"Rscript"}) and "lintr::lint" in c]

    # shellcheck's published pre-commit hooks (prek reads the same file) lint the shell scripts they reach.
    # ponytail: by the repo line, not the hook's files/types; read them if a hook leaves the scripts out
    # CI running shellcheck itself (directly, or through a make target or script it follows), for a
    # component of shell scripts only: a Go or Rust component's linter is not shellcheck
    shell_only = any(f.endswith((".sh", ".bash")) for f in mine) and not any(f.endswith(CODE) for f in mine)
    # a run naming the component's files, also from a script or task CI runs (`find ./script | xargs shellcheck`)
    # (the CI command, as written) of each such run: its command is the linter's in-CI token
    checked = [cmd for _, cmd, cwd in runs for c, d in follow_scripts(repo, [(cmd, cwd)], files=files)
               for seg in segments(c) if shell_only and (view := tool_at(seg, "shellcheck") or _find_xargs(c, seg))
               and _view_reaches(list(view), d, "shellcheck", mine, files)]
    shellcheck = any(f.endswith((".sh", ".bash")) for f in mine) and (any(
        SHELLCHECK_HOOK.search(_read(repo, f)) for f in found(".pre-commit-config.yaml")) or bool(checked))
    if shellcheck:
        tokens["linter"] += ["shellcheck", "pre-commit", "prek"] + list(dict.fromkeys(checked))
    # Android Lint: CI runs a Gradle `lint*` task (`./gradlew lintRelease`) where it builds an Android module of the
    # component. ponytail: the build's folder is the working directory; `-p <dir>` is not read
    android = [f for f in mine if posixpath.basename(f) in ("build.gradle", "build.gradle.kts")
               and ANDROID_PLUGIN.search(_read(repo, f))]
    android_lint = [seg for _, cmd, cwd in runs for c, d in follow_scripts(repo, [(cmd, cwd)], files=files)
                    for seg in segments(c) if android and (words := ran(seg, {"gradle", "gradlew"})) and any(
                        ANDROID_LINT_TASK.fullmatch(w.rpartition(":")[2]) for w in words[1:] if not w.startswith("-"))
                    and any(d in (None, ".") or f.startswith(d.rstrip("/") + "/") for f in android)]
    if android_lint:
        tokens["linter"] += list(dict.fromkeys(android_lint))
    lint_off = next((f for f in android if ABORT_OFF.search(_read(repo, f))), None) if android_lint else None
    # PHPStan (phpstan.org, "Config Reference") reads phpstan.neon, else phpstan.neon.dist
    # or phpstan.dist.neon, from where it runs; it is a static analyser that both lints and type-checks PHP. Strict
    # is its top level (`level: max`, or 9 and up: mixed is checked)
    stans = found("phpstan.neon", "phpstan.neon.dist", "phpstan.dist.neon") if any(
        f.endswith(".php") for f in mine) else []
    if stans:
        tokens["linter"] += ["phpstan"]
        tokens["typechecker"] += ["phpstan"]
        level = re.search(r"(?m)^\s+level:\s*['\"]?(\w+)", _read(repo, stans[0]))
    phpstan_strict = bool(stans) and bool(level) and (level[1] == "max" or level[1].isdigit() and int(level[1]) >= 9)
    linter = ("clippy" if clippy else "checkstyle" if maven or gradle else "lintr" if lintr
              else "Android Lint" if android_lint else "shellcheck" if shellcheck else "phpstan" if stans
              else "ast-grep" if rules or sgconfig else None)
    others = sorted(found(*LINTER_CONFIGS)) if linter is None else []
    unread = next((f for f in others if _lints_some(repo, f, mine)), None) or (
        # ponytail: linters of other languages are configured, so CI may also run one this stack does not read
        # (puppet-lint, dotnet format, a shellcheck behind xargs): unknown, without naming a config that lints none
        # of these files
        "the generic stack reads no linter for this component's files, and CI may run one it does not read"
        if others else None)
    return {
        "linter": linter,
        "typechecker": "cargo check" if compiled else "phpstan" if stans else cc[0] if cc else None,
        "strict": compiled or phpstan_strict or bool(cc and cc[1]),  # Rust's type checking has no lax mode
        "boundaries": False,
        "banned_api": bool(banned_api_rules(repo, credited)) or bool(semgrep) or disallowed or bool(banned),
        "custom_rules": rules or disallowed or bool(banned),
        "ci_tokens": {k: list(dict.fromkeys(v)) for k, v in tokens.items()},
        # the generic stack cannot see a compiler (other than Rust's) or a boundary tool: those checks are not
        # scored unless declared
        "unknown": ["boundaries"] if rust or stans or cc else ["typechecker", "boundaries"],
        "unrecognised": {"linter": unread} if unread else {},
        "unknown_ci": [],
        # the build tool commands whose build file this stack read for its linter: understood, not opaque
        "ci_followed": [c for c in commands if (maven and ran(c, {"mvn", "mvnw"})) or (gradle and ran(c, {
            "gradle", "gradlew"}))] + list(dict.fromkeys(android_lint)),
        # Android Lint told not to fail the build reports only
        "linter_never_fails": f"{lint_off} sets abortOnError false, so Android Lint never fails the build"
        if lint_off and linter == "Android Lint" else None,
    }
