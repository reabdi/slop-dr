"""Which component files a CI command reaches: tool path arguments, tsconfig projects, Go and Cargo scope."""
import fnmatch
import posixpath
import re
import shlex
import tomllib
from functools import cache
from pathlib import Path

from slopdr import jsonc
from slopdr.adapters.ci_files import _wf_name
from slopdr.adapters.core import _per_list, ancestors, in_dir, lookup_dirs
from slopdr.adapters.github import github_glob
from slopdr.adapters.scripts import (
    _KNOWN,
    _dirs,
    _listed,
    _read_through,
    _repo_of,
    _script,
    known_dir,
)
from slopdr.adapters.shell import (
    HEADER_LINE,
    TSC_LIKE,
    runs_any,
    runs_token,
    segments,
    tool_at,
)

HEADER = "\0"
CONDITIONAL = "\1"  # after HEADER: the block holds the commands of conditional jobs


def _found(text: str, token: str) -> bool:
    """The token as whole words: `-` and a single `:` join a word, so `pnpm test:browser` does not run `pnpm test`
    (a namespace `::`, as in R's `lintr::lint`, does not join)."""
    return re.search(rf"(?<![\w-])(?<!\w:){re.escape(token)}(?![\w-]|:\w)", text, re.ASCII) is not None


def mentions(text: str, tokens: list[str]) -> bool:
    text = HEADER_LINE.sub("", text)
    return any(_found(text, t) for t in tokens)


def ci_where(text: str, tokens: list[str]) -> str:
    """Where CI runs one of the tokens: "<workflow file>: <token>" for the first workflow (in file order) and
    token (in list order) that match, the token alone for text with no workflow headers, "" for no match. A
    path-filtered workflow's note follows a tab."""
    for block in re.split(r"(?m)^(?=\0)", text):
        name, _, body = block[1:].lstrip(CONDITIONAL).partition("\n") if block.startswith(HEADER) else ("", "", block)
        token = next((t for t in tokens if runs_any(body, [t])), None)
        if token is not None:
            name, tab, note = name.partition("\t")
            return f"{name}: {token}{tab}{note}" if name else token
    return ""


def _more(names: list[str], chosen: str) -> str:
    """"; +N more" for the other workflows that also satisfy a check, "" for none."""
    n = len({_wf_name(x) for x in names} - {chosen})
    return f"; +{n} more" if n else ""


def in_ci_detail(description: str, text: str, tokens: list[str]) -> str:
    """The description, with where CI runs a token: an unconditional job when one does, else marked, in the
    workflow most likely to gate (ci_text puts it first); how many other workflows run one too; then when that
    workflow runs only for some paths."""
    where = ci_where(re.sub(f"(?ms)^{HEADER}{CONDITIONAL}.*?(?=^{HEADER}|\\Z)", "", text), tokens)
    mark = ""
    if not where:
        where, mark = ci_where(text, tokens), " (in a conditional job)"
    where, _, note = where.partition("\t")
    if not where:
        return description
    others = [block[1:].lstrip(CONDITIONAL).partition("\n")[0].partition("\t")[0]
              for block in re.split(r"(?m)^(?=\0)", text) if block.startswith(HEADER)
              and runs_any(block.partition("\n")[2], tokens)]
    more = _more(others, where.partition(": ")[0]) if ": " in where else ""
    return f"{description} ({where}{more}){mark}{' ' + note if note else ''}"


DECLARATION = re.compile(r"\.d\.[cm]?ts$")
TYPE_TESTS = re.compile(r"(?:^|/)test-d/|\.test-d\.[cm]?tsx?$")  # tsd type tests


def _tsc_partial(tool, where: str, reaching: list, owned: list[str], files: list[str]) -> str | None:
    """Why the tsc projects CI runs are partial scope for the component: it has TypeScript code and together they
    check none of its code, only declaration files (the root tsconfig includes a shim .d.ts, never
    test/ or scripts/), else None. Type tests (`.test-d.ts`, `test-d/`) are tsd's, not code (tsc over index.d.ts is the
    gate); JavaScript a project checks (checkJs) is code. ponytail: some code checked is a pass (under
    half is not yet a TypeScript finding: tests left to vitest are keyed pass); judged only when every
    command that runs the tool is a tsc"""
    tsc = [(cmd, cwd, t) for cmd, cwd, t in reaching if t in TSC_LIKE]
    code = [f for f in owned if f.endswith(TS_EXTS) and not DECLARATION.search(f) and not TYPE_TESTS.search(f)]
    if not tsc or len(tsc) < len(reaching) or not code or any(
            command_reaches(cmd, cwd, t, [f], files) for f in code + [f for f in owned if f.endswith(JS_EXTS)]
            for cmd, cwd, t in tsc):
        return None
    dirs = list(dict.fromkeys(posixpath.dirname(f) + "/" if "/" in f else f for f in code))
    more = f" and {len(dirs) - 3} more" if len(dirs) > 3 else ""
    return (f"CI runs {tool} ({where}), whose projects check none of this component's {len(code)} TypeScript files "
            f"other than declarations: they leave out {', '.join(dirs[:3])}{more} (partial scope)")


def _under(f: str, p: str) -> bool:
    return p == "." or f == p or f.startswith(p + "/")


def _glob_free(path: str) -> str:
    """The leading segments of a path that hold no glob character ("src/**/*.py" -> "src", "*.ts" -> ".")."""
    parts = []
    for part in path.split("/"):
        if any(c in part for c in "*?[{") or part == "...":  # Go's `./x/...` package pattern
            break
        parts.append(part)
    return "/".join(parts) or "."


def scope_reaches(scope: dict, owned: list[str]) -> bool:
    """True when some owned file is inside a scope a tool config states. scope: {"file", "dir", "stated": [(key,
    "path" or "package", values)]}. A path is relative to the config's directory; a package or module `a.b`
    reaches a file under a directory path ending in a/b, or a/b.py."""
    for _, kind, values in scope["stated"]:
        for v in values:
            if kind == "path":
                p = posixpath.normpath(posixpath.join(scope["dir"], _glob_free(v)))
                if any(_under(f, p) for f in owned):
                    return True
            else:
                tail = "/" + v.strip().replace(".", "/")
                if any(tail + "/" in "/" + f or ("/" + f).endswith((tail + ".py", tail + ".pyi")) for f in owned):
                    return True
    return False


def scope_miss(tool, scope: dict | None, owned: list[str] | None) -> str | None:
    """Why a config found at or above the component does not count for it, or None when it does (it states no
    scope, the component's files are not known, or its scope reaches them)."""
    if not tool or not scope or not owned or scope_reaches(scope, owned):
        return None
    stated = " and ".join(f"{key} {', '.join(values)}" for key, _, values in scope["stated"])
    return f"{tool} is configured in {scope['file']} for {stated}, which does not include this component's files"


_MYPY_VALUED = {"--config-file", "-p", "--package", "-m", "--module", "-c", "--command", "--python-version",
                "--platform", "--cache-dir", "--exclude", "--junit-xml", "--python-executable", "--custom-typeshed-dir",
                "--enable-error-code", "--disable-error-code", "--always-true", "--always-false", "--html-report",
                "--txt-report", "--xml-report", "--linecount-report", "--cobertura-xml-report", "--any-exprs-report",
                "--lineprecision-report", "--package-root", "--shadow-file"}
_RUFF_VALUED = {"--config", "--select", "--ignore", "--extend-select", "--extend-ignore", "--output-format",
                "--target-version", "--line-length", "--exclude", "--extend-exclude", "--per-file-ignores",
                "--extend-per-file-ignores", "--fixable", "--unfixable", "--extend-fixable", "--cache-dir",
                "--stdin-filename", "-o", "--output-file"}
_FLAKE8_VALUED = {"--config", "--select", "--ignore", "--extend-select", "--extend-ignore", "--max-line-length",
                  "--exclude", "--extend-exclude", "--format", "--output-file", "--per-file-ignores",
                  "--max-complexity", "-j", "--jobs", "--append-config"}
_PYLINT_VALUED = {"--rcfile", "--disable", "--enable", "-d", "-e", "--output-format", "-f", "--load-plugins", "-j",
                  "--jobs", "--ignore", "--ignore-paths", "--ignore-patterns", "--fail-under", "--output",
                  "--py-version"}
_PYRIGHT_VALUED = {"--pythonpath", "--pythonplatform", "--pythonversion", "-t", "--typeshedpath", "-v",
                   "--venvpath", "--level", "--threads"}
_TSC_VALUED = {"--outDir", "--rootDir", "--target", "-t", "--module", "-m", "--lib", "--jsx", "--baseUrl",
               "--declarationDir", "--moduleResolution", "--tsBuildInfoFile", "--types", "--outFile"}
_ESLINT_VALUED = {"-c", "--config", "--ext", "-f", "--format", "-o", "--output-file", "--ignore-path",
                  "--ignore-pattern", "--rulesdir", "--resolve-plugins-relative-to", "--max-warnings",
                  "--cache-location", "--cache-strategy", "--parser", "--parser-options", "--plugin", "--rule",
                  "--env", "--global"}
_PYTEST_VALUED = {"-k", "-m", "-p", "-c", "--rootdir", "-o", "--override-ini", "--deselect", "--ignore", "--ignore-glob",
                  "--confcutdir", "--basetemp", "--junitxml", "--junit-xml", "--cov", "--cov-report", "--cov-config",
                  "--cov-fail-under", "-n", "--numprocesses", "--dist", "--maxfail", "--durations", "--timeout", "--tb",
                  "-r", "--log-level", "--log-file", "--color", "--import-mode", "--reruns", "--randomly-seed", "-W",
                  "--pythonwarnings", "--html", "--alluredir", "--splits", "--group", "--count", "--benchmark-json"}
_BIOME_VALUED = {"--config-path", "--reporter", "--max-diagnostics", "--diagnostic-level", "--log-level"}
_GO_VALUED = {"-run", "-skip", "-bench", "-count", "-timeout", "-tags", "-p", "-parallel", "-coverprofile", "-covermode",
              "-coverpkg", "-cpu", "-exec", "-o", "-gcflags", "-ldflags", "-asmflags", "-mod", "-C", "-vettool",
              "-benchtime", "-blockprofile", "-cpuprofile", "-memprofile", "-outputdir", "-shuffle"}
_CRUISER_VALUED = {"-c", "--config", "-T", "--output-type", "-f", "--output-to", "-x", "--exclude", "-X",
                   "--do-not-follow", "-I", "--include-only", "--ts-config", "--webpack-config", "--validate"}
# The tools whose command line the audit reads for path arguments: (subcommands, flags that take a separate value,
# flags whose value is a project path). Any other token (make, npm scripts, pre-commit, tox, nox) is an
# indirection the audit cannot read, so it reaches every component.
CI_TOOLS = {
    "mypy": ((), _MYPY_VALUED, ()),
    "pyright": ((), _PYRIGHT_VALUED, ("-p", "--project")),
    "basedpyright": ((), _PYRIGHT_VALUED, ("-p", "--project")),  # pyright's fork, same command line
    "ruff": (("check", "format"), _RUFF_VALUED, ()),
    "ty check": (("check",), {"--python", "--config-file", "--output-format", "--python-version", "--python-platform",
                        "--exclude", "--extra-search-path", "--typeshed", "-c", "--config", "--error", "--warn",
                        "--ignore", "--color"}, ("--project",)),
    "flake8": ((), _FLAKE8_VALUED, ()),
    "pylint": ((), _PYLINT_VALUED, ()),
    "lint-imports": ((), {"--config", "--contract"}, ()),
    # -b / --build takes project paths like -p; a build of one project does not reach another
    "tsc": ((), _TSC_VALUED, ("-p", "--project", "-b", "--build")),
    # tsc's command line, with .vue files (vue-tsc), Glimmer templates (ember-tsc, glint) or .tsrx files (tsrx-tsc)
    **dict.fromkeys(("vue-tsc", "ember-tsc", "glint", "tsrx-tsc"), ((), _TSC_VALUED, ("-p", "--project", "-b", "--build"))),
    # tsrs: a TypeScript checker in Rust with tsc's command line, and --checkers for its thread count
    "tsrs": ((), _TSC_VALUED | {"--checkers"}, ("-p", "--project", "-b", "--build")),
    # tsgo: the TypeScript native preview, tsc's command line
    "tsgo": ((), _TSC_VALUED, ("-p", "--project", "-b", "--build")),
    "eslint": ((), _ESLINT_VALUED, ()),
    "biome": (("check", "lint", "format", "ci"), _BIOME_VALUED, ()),
    "oxlint": ((), {"-c", "--config", "--tsconfig", "-A", "--allow", "-W", "--warn", "-D", "--deny", "-f", "--format",
                    "--ignore-path", "--ignore-pattern", "--max-warnings", "--threads"}, ()),
    # a test runner given paths runs the tests under them only (`pytest tests/unit`, `tests/a.py::test_x`)
    "pytest": ((), _PYTEST_VALUED, ()),
    # framework CLIs that run tsc's checks over their project: `astro check` in its root, `nuxt typecheck [dir]`
    "astro check": (("check",), {"--minimumSeverity", "--tsconfig"}, ("--root",)),
    # shellcheck lints the files it is given (`find bin -exec shellcheck {} +` gives it bin)
    "shellcheck": ((), {"-e", "--exclude", "-s", "--shell", "-S", "--severity", "-f", "--format", "-o", "--enable",
                        "-P", "--source-path", "-W", "--wiki-link-count", "-i", "--include", "--rcfile", "--color"},
                   ()),
    # svelte-check type-checks what `--tsconfig` includes, else the workspace it runs in
    "svelte-check": ((), {"--workspace", "--output", "--threshold", "--ignore", "--compiler-warnings",
                          "--diagnostic-sources"}, ("--tsconfig",)),
    "nuxt typecheck": (("typecheck",), {"--logLevel", "--dotenv", "--envName"}, ("--cwd",)),
    "nuxi typecheck": (("typecheck",), {"--logLevel", "--dotenv", "--envName"}, ("--cwd",)),
    "depcruise": ((), _CRUISER_VALUED, ()),
    # Go package patterns (`./x/...`, a directory) name what it compiles or tests; an import path names no directory
    **{f"go {sub}": ((sub,), _GO_VALUED, ()) for sub in ("test", "vet", "build")},
    "dependency-cruiser": ((), _CRUISER_VALUED, ()),
    # A test run given paths (`bun test tools/scripts/x.test.ts`, a vitest path filter) runs
    # the tests under them only. ponytail: a filter word naming no path of the repo narrows nothing
    "bun test": (("test",), {"-t", "--test-name-pattern", "--timeout", "--preload", "-r", "--rerun-each",
                             "--coverage-reporter", "--coverage-dir", "--reporter", "--reporter-outfile",
                             "--max-concurrency", "--seed", "--cwd"}, ()),
    "vitest": (("run", "watch", "dev"), {"-c", "--config", "-r", "--root", "--dir", "--project", "--reporter",
                                         "--outputFile", "-t", "--testNamePattern", "--environment", "--pool",
                                         "--shard", "--mode", "--exclude", "--changed", "--maxWorkers",
                                         "--minWorkers", "--testTimeout", "--hookTimeout", "--retry", "--bail",
                                         "--inspect", "--inspect-brk", "--sequence.seed", "--browser", "--api"},
               ()),
}
# ponytail: a word naming a config or report file is not a lint target, so it does not narrow reach
NOT_TARGETS = (".toml", ".ini", ".cfg", ".json", ".jsonc", ".yml", ".yaml", ".txt", ".xml", ".html")


def command_reaches(cmd: str, cwd: str | None, token: str, owned: list[str], files: list[str]) -> bool:
    """True when a CI command that runs `token` can reach an owned file: its path arguments (words naming a file
    or directory of the repo, resolved against the working directory, then the repo root) when it has some, else
    its working directory. A command the audit cannot read is credited unscoped; one that does not run the token in
    command position does not reach. Any other command (a wrapper, a package script) reaches only the files under
    its working directory: a job's `working-directory` is not other packages'."""
    if cwd and "$" in cwd:
        return any(_under(f, k) for k in [known_dir(cwd)] for f in owned)
    if token.startswith(("cargo ", "cross ")) and (repo := _repo_of(files)) is not None:  # cross: cargo's CLI
        # a Windows step's `--manifest-path .\app\Cargo.toml`: its backslashes separate the path
        cmd = re.sub(r"(?<=--manifest-path[= ])\S+", lambda m: m[0].replace("\\", "/"), cmd)
        views = [view for seg in segments(cmd) if (view := tool_at(seg, token)) is not None]
        got = [_cargo_reaches(repo, list(view), cwd, token, owned, files) for view in views]
        if got and None not in got:  # None: no manifest read, judged by the working directory below
            return any(got)
    if token.startswith("go ") or token.split()[0] in ("golangci-lint", "staticcheck"):  # ./... stops at a nested go.mod
        owned = _same_go_module(cmd, cwd, token, owned, files)
        if not owned:  # every owned file sits in another module
            return False
    if token not in CI_TOOLS:
        d = posixpath.normpath(cwd or ".")
        # ponytail: pre-commit runs its hooks from the git root, wherever it is started
        # an unquoted `**` still reaches one level (a CI step `shellcheck install/**/*.sh`)
        return (d == "." or token.split()[0] in ("pre-commit", "prek") or any(_under(f, d) for f in owned)) and not any(
            sh_glob_miss(seg, view, cwd, owned, files) for seg in segments(cmd) if (view := tool_at(seg, token)))
    return any(_view_reaches(view, cwd, token, owned, files) and not sh_glob_miss(seg, view, cwd, owned, files)
               for seg in segments(cmd) if (view := tool_at(seg, token)) is not None)


def sh_glob_miss(seg: str, view: list[str], cwd: str | None, owned: list[str], files: list[str]) -> str | None:
    """How an unquoted `**` in a command leaves out owned files it names: sh, and bash without globstar, read `**`
    as `*` (a package script `eslint src/**/*.ts` lints src/*/*.ts only). None when the word is quoted (the
    tool's own glob), the shell pattern matches nothing (sh then passes it on as written), or it reaches them all.
    A directory it matches is linted whole. ponytail: brace words are skipped; a `shopt -s globstar` elsewhere in
    a script goes unseen"""
    if "**" not in seg or "globstar" in seg:
        return None
    try:
        raw = shlex.split(seg, posix=False)
    except ValueError:
        return None
    bare = {w for w in raw if "**" in w and not any(c in w for c in "'\"\\{$")}
    known = None
    for w in dict.fromkeys(w for w in view[1:] if w in bare and not w.startswith("-")):
        pat = posixpath.normpath(posixpath.join(cwd or ".", w))
        if pat.startswith(".."):
            continue
        parts = pat.replace("**", "*").split("/")
        known = known or _listed(files) | _dirs(files)
        hits = [p for p in known if p.count("/") == len(parts) - 1 and all(
            fnmatch.fnmatchcase(a, b) and (b.startswith(".") or not a.startswith("."))
            for a, b in zip(p.split("/"), parts))]
        meant = [f for f in owned if github_glob(pat, f)]
        got = [f for f in meant if any(_under(f, h) for h in hits)]
        if hits and len(got) < len(meant):
            return (f"whose unquoted {w} runs under sh (or bash without globstar), which has no `**`, as {w.replace('**', '*')}: it reaches "
                    f"{len(got)} of the {len(meant)} files of this component it names (quote the glob)")
    return None


def _go_module(d: str, mods: set[str]) -> str | None:
    """The directory of the nearest go.mod at or above d, None when there is none."""
    return next((a for a in ancestors(d) if in_dir(a, "go.mod") in mods), None)


def _same_go_module(cmd: str, cwd: str | None, token: str, owned: list[str], files: list[str]) -> list[str]:
    """The owned files a go command can reach: those of the module it runs in (its working directory, or `-C dir`).
    A package pattern never crosses into a nested module, a folder with its own go.mod (the root's
    `go test ./...` builds neither examples/ nor tutorials/). ponytail: -C picks the module only; paths after it
    are still read from the working directory"""
    mods = {f for f in _listed(files) if posixpath.basename(f) == "go.mod"}
    if not mods:
        return owned
    d = posixpath.normpath(cwd or ".")
    for seg in segments(cmd):
        view = tool_at(seg, token) or ()
        if "-C" in view[:-1]:
            d = posixpath.normpath(posixpath.join(d, view[view.index("-C") + 1]))
    here = _go_module(d, mods)
    return [f for f in owned if _go_module(posixpath.dirname(f) or ".", mods) == here]


_CARGO: dict = {}  # per file list: each Cargo.toml read
_CARGO_VALUED = {"--manifest-path", "-p", "--package", "--exclude", "--target", "--features", "-F", "--profile",
                 "-j", "--jobs", "--target-dir", "--color", "--config", "-Z", "--bin", "--test", "--bench",
                 "--example", "--message-format", "-C"}


# cargo's target selection flags (doc.rust-lang.org/cargo, "Target Selection") and what each picks
TARGET_FLAGS = {"--lib": "lib", "--doc": "lib", "--bins": "bin", "--bin": "bin", "--examples": "example",
                "--example": "example", "--tests": "tests", "--test": "test", "--benches": "benches",
                "--bench": "bench", "--all-targets": "all"}
# a file cargo discovers as a target on its own, by where it sits in the package
AUTO_TARGET = re.compile(r"(?:(.*)/)?(?:src/(lib)\.rs|src/(main)\.rs|src/(bin)/[^/]+(?:\.rs|/main\.rs)"
                         r"|(tests|benches|examples)/[^/]+(?:\.rs|/main\.rs))")
_TARGETS: dict = {}
_AUTO: dict = {}


def _cargo_targets(listed: frozenset[str], d: str, manifest: dict) -> list[tuple[str, bool, bool]]:
    """(kind, test, bench) of each target of the package at d: lib, bin, test, bench or example, with its
    `test` and `bench` flags (lib and bins have both on, tests `test`, benches `bench`, examples neither), from the
    manifest's target tables and cargo's auto-discovery (`autobins = false` and the like turn that off).
    ponytail: the 2015 edition's rule that one explicit target of a kind stops discovery of that kind is not read"""
    memo = _per_list(_TARGETS, listed, dict)
    if d in memo:
        return memo[d]
    auto = _per_list(_AUTO, listed, dict)
    if not auto:
        for f in listed:
            if m := AUTO_TARGET.fullmatch(f):
                kind = next(g for g in m.groups()[1:] if g)
                kind = {"main": "bin", "tests": "test", "benches": "bench", "examples": "example"}.get(kind, kind)
                auto.setdefault(m[1] or ".", set()).add(kind)
        auto.setdefault("\0", set())  # filled, even with no target anywhere
    pkg = manifest.get("package") if isinstance(manifest.get("package"), dict) else {}
    defaults = {"lib": (True, True), "bin": (True, True), "test": (True, False), "bench": (False, True),
                "example": (False, False)}
    out = []
    for kind, table in (("lib", "lib"), ("bin", "bin"), ("test", "test"), ("bench", "bench"), ("example", "example")):
        given = manifest.get(table)
        for t in given if isinstance(given, list) else [given] if isinstance(given, dict) else []:
            if isinstance(t, dict):
                test, bench = defaults[kind]
                out.append((kind, t.get("test", test) is True, t.get("bench", bench) is True))
        on = pkg.get("autolib" if kind == "lib" else f"auto{table}s", True) is not False
        if on and kind in auto.get(d, ()) and not (kind == "lib" and isinstance(given, dict)):
            out.append((kind, *defaults[kind]))
    memo[d] = out
    return out


def _selects(targets: list[tuple[str, bool, bool]], picked: set[str], token: str) -> bool:
    """Whether a cargo command with these target selection flags builds one of the package's targets. With none,
    check, build and clippy build the library and binaries, and a test run those, the tests and the examples (and
    any target with `test = true`). A package whose targets cannot be read (no file names one) is taken as built."""
    if not targets:
        return True
    if not picked:
        if not any(w in token for w in ("test", "llvm-cov")):
            picked = {"lib", "bin"}
        else:
            picked = {"lib", "bin", "test", "example", "tests"}
    return "all" in picked or any(
        kind in picked or "tests" in picked and test or "benches" in picked and bench
        for kind, test, bench in targets)


def _features_on(manifest: dict, given: list[str], no_default: bool) -> set[str]:
    """The features (and the `dep:x` / `x/feat` entries they enable) a build of the package turns on: the ones
    given with `--features` (`pkg/feat` counts as `feat`: ponytail, not checked against the package's name), and
    `default` unless `--no-default-features`, followed through its `[features]` table."""
    table = manifest.get("features") if isinstance(manifest.get("features"), dict) else {}
    todo = [f.rpartition("/")[2] for f in given] + ([] if no_default else ["default"])
    on = set()
    while todo:
        f = todo.pop()
        if f not in on:
            on.add(f)
            todo += [str(x) for x in table.get(f) or [] if isinstance(x, str)]
    return on


def _cargo_reaches(repo: Path, view: list[str], cwd: str | None, token: str, owned: list[str],
                   files: list[str]) -> bool | None:
    """A cargo command reaches the files of the crates it builds: the package of the manifest where it runs (or
    `--manifest-path`), a virtual manifest's members (default-members first), `--workspace` every member, `-p`
    the packages named; and for check, build and clippy the crates those depend on by path. A crate is the nearest
    Cargo.toml with a [package] above a file: a workspace's own tests/ outside every crate is built by none
    (nor is a crate no workspace or path names)."""
    # `cargo hack <command>` runs that cargo command (over feature sets): read as it
    base, names, exclude, everything, i = posixpath.normpath(cwd or "."), [], [], False, len(token.split())
    token = token.replace("cargo hack ", "cargo ", 1)
    manifest, picked, no_deps, all_features, no_default, features = None, set(), False, False, False, []
    unknown = False
    while i < len(view):
        flag, eq, value = view[i].partition("=")
        i += 1
        if flag == "--":  # what follows goes to rustc or the test binary
            break
        if flag in TARGET_FLAGS:
            picked.add(TARGET_FLAGS[flag])
        no_deps = no_deps or flag == "--no-deps"
        all_features = all_features or flag == "--all-features"
        no_default = no_default or flag == "--no-default-features"
        if flag in ("--workspace", "--all"):
            everything = True
        elif flag in _CARGO_VALUED or re.fullmatch(r"-p\S+", flag):
            if re.fullmatch(r"-p\S+", flag):  # `-pname`
                flag, value, eq = "-p", flag[2:], "="
            if not eq:
                value, i = (view[i] if i < len(view) else ""), i + 1
            if "$" in value and flag in ("--manifest-path", "-C"):
                # under a variable (this repo, or a base commit checked out elsewhere): where is unknown, so a
                # `-p` still names the crates (read in the repo's own workspace); without one, every crate.
                # ponytail: `-p` credits the named crates here even when the variable points outside the repo
                unknown = True
                continue
            if "$" in value:
                return True
            if flag == "--manifest-path":
                manifest = posixpath.normpath(posixpath.join(base, value))
            elif flag == "-C":
                base = posixpath.normpath(posixpath.join(base, value))
            elif flag in ("-p", "--package"):
                names.append(value.split("@")[0])
            elif flag == "--exclude":
                exclude.append(value)
            elif flag in ("--features", "-F"):  # `a,b` or `"a b"`, repeatable
                features += [f for f in re.split(r"[,\s]+", value) if f]
    if unknown and not names:
        return True
    data =_per_list(_CARGO, files, lambda: {f: _toml(repo, f) or {} for f in _listed(files)
                                             if posixpath.basename(f) == "Cargo.toml"})
    dir_of = {posixpath.dirname(f) or ".": f for f in data}
    if manifest is None:  # cargo looks for Cargo.toml where it runs, then upward
        manifest = next((dir_of[d] for d in ancestors(base) if d in dir_of), None)
    if manifest not in data:
        return None
    packages = {d for d, f in dir_of.items() if isinstance(data[f].get("package"), dict)}

    def crate_of(f: str) -> str | None:
        return next((d for d in ancestors(posixpath.dirname(f) or ".") if d in packages), None)

    def members(ws: str) -> list[str]:
        spec, root = data[dir_of[ws]].get("workspace", {}), ws
        globs = spec.get("members", []) if isinstance(spec, dict) else []
        skip = spec.get("exclude", []) if isinstance(spec, dict) else []
        rel = {d: posixpath.relpath(d, root) for d in packages if _under(d, root)}
        out = [d for d, r in rel.items() if any(fnmatch.fnmatch(r, g.rstrip("/")) for g in globs if isinstance(g, str))
               and not any(fnmatch.fnmatch(r, g.rstrip("/")) for g in skip if isinstance(g, str))]
        return out + ([ws] if ws in packages and ws not in out else [])

    home = posixpath.dirname(manifest) or "."
    ws = next((d for d in ancestors(home) if d in dir_of and "workspace" in data[dir_of[d]]
               and (d == home or home in members(d))), None)
    pool = members(ws) if ws else [home] if home in packages else []
    if names:
        chosen = [d for d in pool if data[dir_of[d]]["package"].get("name") in names]
    elif everything:
        chosen = pool
    elif home in packages:
        chosen = [home]
    else:  # a virtual manifest builds its default members, else every member
        spec = data[manifest].get("workspace", {})
        default = spec.get("default-members") if isinstance(spec, dict) else None
        chosen = [d for d in pool if isinstance(default, list)
                  and any(fnmatch.fnmatch(posixpath.relpath(d, home), str(g).rstrip("/")) for g in default)] or pool
    # `--exclude <crate>` (a glob too) leaves the crate out, even as another's path dependency (a
    # minimal-versions `cargo check --workspace --exclude app_bench`)
    gone = {d for d in packages if any(fnmatch.fnmatchcase(str(data[dir_of[d]]["package"].get("name")), x)
                                       for x in exclude)}
    chosen = [d for d in chosen if d not in gone]
    # a package is built only through the targets the command selects (`--tests` builds no bench-only crate)
    listed = _listed(files)
    chosen = [d for d in chosen if _selects(_cargo_targets(listed, d, data[dir_of[d]]), picked, token)]
    # check, build and clippy compile the path dependencies too (their library); a test run tests only the
    # packages chosen. ponytail: `cargo test` read as a type check credits no path dependency of the packages it
    # tests, and dev-dependencies count whatever targets are selected
    # A dev-dependency is built only for the chosen packages' tests, benches and examples; clippy lints only
    # workspace members, and none but the packages chosen with `--no-deps`
    if token in ("cargo check", "cargo build", "cargo clippy") and not (token == "cargo clippy" and no_deps):
        spec = data[dir_of[ws]].get("workspace") if ws else None
        wsdeps = spec.get("dependencies") or {} if isinstance(spec, dict) else {}
        direct, dev = set(chosen), bool(picked & {"tests", "test", "benches", "bench", "examples", "example", "all"})
        todo = list(chosen)
        while todo:
            d = todo.pop()
            pkg = data[dir_of[d]]
            on = _features_on(pkg, features if d in direct else [], no_default and d in direct)
            for table in ("dependencies", "dev-dependencies", "build-dependencies"):
                if table == "dev-dependencies" and not (dev and d in direct):
                    continue
                for name, dep in (pkg.get(table) or {}).items():
                    if isinstance(dep, dict) and dep.get("optional") is True and not all_features \
                            and not ({name, f"dep:{name}"} & on or any(f.startswith(f"{name}/") for f in on)):
                        continue  # built only with a feature that names it
                    if isinstance(dep, dict) and dep.get("workspace") is True and ws:
                        dep, at = wsdeps.get(name), ws
                    else:
                        at = d
                    p = dep.get("path") if isinstance(dep, dict) else None
                    if isinstance(p, str) and (q := posixpath.normpath(posixpath.join(at, p))) in packages \
                            and q not in chosen and q not in gone \
                            and _selects(_cargo_targets(listed, q, data[dir_of[q]]), {"lib"}, token) \
                            and (token != "cargo clippy" or q in pool):
                        chosen.append(q)
                        todo.append(q)
    return any(crate_of(f) in chosen for f in owned)


def _view_reaches(view: list[str], cwd: str | None, token: str, owned: list[str], files: list[str]) -> bool:
    got = _view_targets(view, cwd, token, files)
    if got is None:
        return True
    paths, configs, build, args, base, listed = got
    tsc = token in TSC_LIKE or token == "svelte-check" and bool(configs)
    if tsc and "--noCheck" in args:
        return False  # it emits without type-checking
    if tsc and not paths and not configs:
        configs = [in_dir(base, "tsconfig.json")]  # tsc with no files reads the tsconfig where it runs
    repo = _repo_of(files)
    if tsc and repo is not None:
        return any(_under(f, p) for p in paths for f in owned) or any(
            ts_reaches(repo, c, listed, owned, refs=build, checked=True) for c in configs)
    paths += [posixpath.dirname(c) or "." for c in configs]
    return any(_under(f, p) for p in paths or [base] for f in owned)


def _view_targets(view: list[str], cwd: str | None, token: str, files: list[str]):
    """(paths, configs, build, args, base, listed) a tool's command line names; None when a `$` word hides one."""
    subcommands, valued, projects = CI_TOOLS[token]
    args = view[1:]
    if token in ("vitest", "bun test") and ({"related", "--cwd"} & set(args) or any(
            w.startswith("--cwd=") for w in args)):
        return None  # `vitest related <sources>` names source files, not tests; `--cwd` moves the run
    if args and args[0] in subcommands:
        args = args[1:]
    base = posixpath.normpath(cwd or ".")
    listed = _listed(files)  # once per file list: this runs per owned file in findings
    known = _per_list(_KNOWN, files, dict)
    if "known" not in known:
        known["known"] = frozenset(listed | {f.rsplit("/", n)[0] for f in files for n in range(1, f.count("/") + 1)})
    known = known["known"]  # the files and their directories, once per file list

    def resolve(word: str) -> str | None:
        word = word.split("::")[0]  # a test id names its file
        for d in (base, "."):
            path = posixpath.normpath(posixpath.join(d, _glob_free(word)))
            if path in known or path == ".":
                return path
        return None

    paths, configs, i, build = [], [], 0, False
    while i < len(args):
        word = args[i]
        i += 1
        if re.match(r"\d*[|<>&]", word):  # a pipe or redirection ends the tool's arguments
            break
        flag, eq, value = word.partition("=")
        if flag in ("-b", "--build") and token in TSC_LIKE and not eq:
            build = True  # build mode: every other word is a project (`tsc -b -v packages`), none is `.`
            continue
        if build and token in TSC_LIKE and not word.startswith("-"):
            if "$" in word:
                return None
            if path := resolve(word):
                configs.append(path if path in listed else in_dir(path, "tsconfig.json"))
            continue
        if flag in projects:
            build |= flag in ("-b", "--build")
            if not eq:  # `tsc --build` alone builds the project where it runs
                value, i = (args[i], i + 1) if i < len(args) and not args[i].startswith("-") else (".", i)
            if "$" in value:
                return None
            if path := resolve(value):
                configs.append(path if path in listed else in_dir(path, "tsconfig.json"))
            continue
        if word.startswith("-"):
            i += flag in valued and not eq
            continue
        if "$" in word:
            return None
        if not word.endswith(NOT_TARGETS) and (path := resolve(word)):
            paths.append(path)
    if build and not configs and token in TSC_LIKE:
        configs.append(in_dir(base, "tsconfig.json"))  # `tsc --build` alone builds the project where it runs
    return paths, configs, build, args, base, listed


def _ts_json(repo: Path, tsconfig: str) -> dict | None:
    """The parsed tsconfig, read only. Cached by path and the file's size and mtime: the findings ask it per owned
    file (158k parses on one large repo before the cache)."""
    try:
        st = (Path(repo) / tsconfig).stat()
        stamp = (st.st_size, st.st_mtime_ns)
    except OSError:
        stamp = None
    return _ts_json_at(str(repo), tsconfig, stamp)


@cache
def _ts_json_at(repo: str, tsconfig: str, stamp) -> dict | None:
    lines, _ = _script(Path(repo), tsconfig)
    try:
        data = jsonc.loads("\n".join(lines)) if lines is not None else None
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def ts_reaches(repo: Path, tsconfig: str, listed: set[str], owned: list[str], bases=None, depth: int = 0,
               refs: bool = True, checked: bool = False) -> bool:
    """A tsc project checks some owned file (ts_covers); a solution config (`references`) also reaches what its
    referenced projects do, unless refs is False: plain `tsc` (no -b) checks no referenced project. One that cannot
    be read reaches its directory. bases: see ts_project. checked: a file tsc type-checks (ts_covers)."""
    project = ts_project(repo, tsconfig, listed, bases) if tsconfig in listed else None
    if project is None or depth > 3:
        return any(_under(f, posixpath.dirname(tsconfig) or ".") for f in owned)
    for p in project["references"] if refs else []:
        if ts_reaches(repo, p if p.endswith(".json") else in_dir(p, "tsconfig.json"), listed, owned, bases, depth + 1,
                      checked=checked):
            return True
    return any(ts_covers(project, f, checked) for f in owned)


def _relative_bases(tsconfig: str, data: dict, listed: set[str]) -> list[str | None]:
    ext = data.get("extends")
    out = []
    for b in ext if isinstance(ext, list) else [ext] if ext is not None else []:
        p = posixpath.normpath(posixpath.join(posixpath.dirname(tsconfig), b)) if isinstance(b, str) and b.startswith(
            ".") else None
        out.append(p if p in listed else p + ".json" if p and p + ".json" in listed else None)
    return out


def ts_project(repo: Path, tsconfig: str, listed: set[str], bases=None, depth: int = 0) -> dict | None:
    """What decides which files a tsconfig checks, after `extends` (TSConfig reference: `files`, `include` and
    `exclude` are each inherited unless set, relative to the config that sets them; a later base wins):
    {"files"/"include"/"exclude": (dir, patterns), "allowJs"/"checkJs"/"outDir": (dir, value), "references": [config
    paths], "unread": a base was not read, "top": the config's directory}. bases(tsconfig, data) gives each base's repo
    path or None (default: relative paths only). None when the file cannot be read."""
    data = _ts_json(repo, tsconfig)
    if data is None:
        return None
    d = posixpath.dirname(tsconfig) or "."
    out = {"unread": False}
    for base in (bases or (lambda t, x: _relative_bases(t, x, listed)))(tsconfig, data):
        got = ts_project(repo, base, listed, bases, depth + 1) if base and depth < 5 else None
        if got is None:
            out["unread"] = True
            continue
        out.update({k: v for k, v in got.items() if k not in ("references", "top")})
        out["unread"] = out["unread"] or got["unread"]
    for key in ("files", "include", "exclude"):
        if isinstance(data.get(key), list):
            out[key] = (d, [s for s in data[key] if isinstance(s, str) and s])
    opts = data.get("compilerOptions")
    for key in ("allowJs", "checkJs", "outDir"):
        if isinstance(opts, dict) and key in opts:
            out[key] = (d, opts[key])
    refs = data.get("references")
    out["references"] = [posixpath.normpath(posixpath.join(d, r["path"])) for r in refs if isinstance(r, dict)
                         and isinstance(r.get("path"), str)] if isinstance(refs, list) else []
    out["top"] = d
    return out


TS_EXTS = (".ts", ".tsx", ".mts", ".cts")
JS_EXTS = (".js", ".jsx", ".mjs", ".cjs")


@cache  # a pure function of its strings, asked per owned file and pattern
def _ts_match(pattern: str, base: str, top: str, contents: bool | None) -> re.Pattern:
    """A tsconfig path pattern (`*`, `?`, `**/`; relative to base; `${configDir}` is the top config's directory) as
    a regex over repo paths; contents: it also matches whatever is below what it names (None: when its last segment
    has no wildcard and no extension, so it names a directory, as `include` reads it)."""
    if "${configDir}" in pattern:
        pattern, base = pattern.replace("${configDir}", top), "."
    path = posixpath.normpath(posixpath.join(base, pattern.removeprefix("./")))
    if path == ".":
        return re.compile(".*")
    segs, rx = path.split("/"), ""
    if contents is None:
        contents = not re.search(r"[*?]", segs[-1]) and not posixpath.splitext(segs[-1])[1]
    for i, seg in enumerate(segs):
        last = i == len(segs) - 1
        if seg == "**":
            rx += ".*" if last else "(?:[^/]+/)*"
        else:
            rx += re.escape(seg).replace(r"\*", "[^/]*").replace(r"\?", "[^/]") + ("" if last else "/")
    return re.compile(rx + ("(?:/.*)?" if contents else "") + "$")


def ts_covers(project: dict, f: str, checked: bool = False) -> bool:
    """tsc checks file f in this project (ts_project): a TypeScript file, or JavaScript with allowJs or checkJs (the
    latter implies the former), listed in `files`, or matched by `include` (default `**/*` unless `files` is set; a
    last segment with no `.` or wildcard is a directory) and not by `exclude` (default node_modules, bower_components,
    jspm_packages and outDir), which leaves out a directory's contents too. A setting an unread base may hold is
    taken to cover (ponytail: lenient there; an unknown would need a channel in standard_checks). checked: only what
    tsc type-checks, so JavaScript only with checkJs: allowJs alone parses it and reports no type error (a
    JavaScript-only package). ponytail: a file's own `// @ts-check` is not read"""
    def value(key):
        return project[key][1] if key in project else None
    js = (not checked and value("allowJs") is True) or value("checkJs") is True or project["unread"] and not (
        "allowJs" in project or "checkJs" in project)
    # ponytail: .vue and .svelte count as a TypeScript file (vue-tsc, svelte-check), when the patterns reach them
    if not f.endswith(TS_EXTS + (".vue", ".svelte")) and not (js and f.endswith(JS_EXTS)):
        return False
    top = project["top"]
    if "files" in project:
        d, names = project["files"]
        # tsc reads `files` entries as paths, never globs: a wildcard names no file
        if any(_ts_match(n, d, top, False).match(f) for n in names if not re.search(r"[*?]", n)):
            return True
    d, include = project.get("include", (top, [] if "files" in project else ["**/*"]))
    if not any(_ts_match(p, d, top, None).match(f) for p in include):
        return False
    if "exclude" in project:
        d, exclude = project["exclude"]
    else:
        d, exclude = top, ["**/node_modules", "**/bower_components", "**/jspm_packages"]
        if isinstance(value("outDir"), str):
            exclude = exclude + [posixpath.join(posixpath.relpath(project["outDir"][0], top), value("outDir"))]
    return not any(_ts_match(p, d, top, True).match(f) for p in exclude)


def ci_miss(tool, tokens: list[str], runs: list[tuple[str, str, str | None]] | None, owned: list[str] | None,
            files: list[str] | None) -> str | None:
    """Why CI does not run the tool for the component although some CI command runs it, or None."""
    if runs is None or not owned or files is None:
        return None
    matched = [(wf, cmd, cwd, found) for wf, cmd, cwd in runs if (found := [t for t in tokens if runs_token(cmd, t)])]
    if not matched:
        return None
    where = "; ".join(dict.fromkeys(f"{wf}: {cmd}" for wf, cmd, _, _ in matched))
    reaching = [(cmd, cwd, t) for _, cmd, cwd, found in matched for t in found if not _read_through(cmd, cwd, files)]
    if any(command_reaches(cmd, cwd, t, owned, files) for cmd, cwd, t in reaching):
        return _tsc_partial(tool, where, reaching, owned, files)
    why = next((m for _, cmd, cwd, found in matched for t in found for seg in segments(cmd)
                if (view := tool_at(seg, t)) and (m := sh_glob_miss(seg, view, cwd, owned, files))), None)
    # name what CI runs: another token of the kind (go vet for a golangci-lint linter) is not the tool
    ran = tool if any(tool in found for *_, found in matched) else ", ".join(
        dict.fromkeys(t for *_, found in matched for t in found))
    return f"CI runs {ran} ({where}), " + (why or "which does not reach this component's files")


# A tool's own config files: one at or above a component that its stack did not credit leaves the component out
# (Biome's ignore, oxlint's ignorePatterns), so CI running that tool does not lint it.
TOOL_CONFIGS = {"eslint": r"eslint\.config\.[cm]?[jt]s|\.eslintrc(?:\.(?:js|cjs|yaml|yml|json))?", "biome": r"biome\.jsonc?",
                "oxlint": r"\.?oxlintrc\.jsonc?|oxlint\.config\.[cm]?[jt]s",
                **dict.fromkeys(("tsc", "vue-tsc", "ngc"), r"tsconfig\.json")}


def ci_tool(component: dict, tokens: list[str], runs: list[tuple[str, str, str | None]] | None,
            owned: list[str] | None, files: list[str] | None) -> tuple[str, str, bool] | None:
    """(tool, workflow, whether the run passes the tool's own --strict) of the first CI command that runs one of the tokens that is a known tool (not a wrapper) in
    command position and reaches the component's files, else None. A formatter run lints nothing; a tool whose
    own config sits at or above the component does not count (its stack judged that config)."""
    if runs is None or not owned or files is None:
        return None
    dirs = set(lookup_dirs(component))
    near = {posixpath.basename(f) for f in files if (posixpath.dirname(f) or ".") in dirs}
    tools = [t for t in tokens if (t in KNOWN_TOOLS or t.split()[0] in KNOWN_TOOLS) and not (
        t in TOOL_CONFIGS and any(re.fullmatch(TOOL_CONFIGS[t], n) for n in near))]
    first, where = None, []
    for wf, cmd, cwd in runs:
        for seg in segments(cmd):
            for t in tools:
                view = tool_at(seg, t)
                if view and "format" not in view[1:2] and command_reaches(seg, cwd, t, owned, files):
                    own = view[:view.index("--")] if "--" in view else view
                    first = first or (t, wf, "--strict" in own)
                    where.append(wf)
    # the first is in the workflow most likely to gate (ci_runs' order); then how many others run a tool too
    return None if first is None else (first[0], first[1] + _more(where, first[1]), first[2])


# A test runner credits only components that own files of its language, so `cargo test` in a mixed repo does
# not count for the Python component next to it.
JS = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts")
TEST_RUNNERS = [("cargo test", (".rs",)), ("cross test", (".rs",)), ("cargo nextest run", (".rs",)), ("cargo insta test", (".rs",)), ("go test", (".go",)),
                ("richgo test", (".go",)), ("pytest", (".py",)),
                ("python -m unittest", (".py",)), ("python3 -m unittest", (".py",)),
                ("npm test", JS), ("npm run test", JS), ("yarn test", JS), ("pnpm test", JS),
                ("vitest", JS), ("jest", JS), ("node --test", JS), ("tap", JS), ("borp", JS), ("ava", JS),
                # cargo-llvm-cov runs `cargo test` under coverage; virtue is a unittest runner
                ("cargo llvm-cov", (".rs",)), ("virtue", (".py",)),
                # tstyche runs type tests (`*.tst.ts`): a test runner, not a type checker of the package
                ("tstyche", JS),
                ("bun test", JS), ("playwright test", JS), ("cucumber-js", JS),
                ("mvn test", (".java", ".kt")),
                ("gradle test", (".java", ".kt")), ("gradlew test", (".java", ".kt")),
                # Django's runner: `manage.py test` (also by path or `python manage.py`), `django-admin test`, and
                # `python -m django test`, which reaches the launched `django test`
                ("manage.py test", (".py",)), ("django-admin test", (".py",)), ("django test", (".py",))]


# --- The closed world: every command a counted CI job runs is a tool, followed, inert, or opaque. ---
# Linters, type checkers, boundary tools and test runners the audit knows, as command-position tokens.
KNOWN_TOOLS = ["ruff", "flake8", "pylint", "mypy", "pyright", "basedpyright", "ty", "lint-imports", "import-linter",
               "eslint", "oxlint", "biome", "tsc", "tsrs", "tsgo", "vue-tsc", "ngc", "svelte-check", "depcruise", "dependency-cruiser",
               "ast-grep", "sg", "semgrep", "cargo clippy", "cargo check", "go vet", "lintr", "checkstyle",
               "golint"] + [  # a linter with no config, which type-checks and tests nothing
    r for r, _ in TEST_RUNNERS]
# Framework CLIs that run tsc's checks on their project: a TypeScript component's type checker
# runs in CI when a CI command, or a script it runs, runs one of them on the component's files
# Linters with a working default and no config file of their own, credited (via ci_tool) for a component that owns
# what they read (`make lint` running `go vet` and `go tool staticcheck` in tests/; `ct lint` on the charts)
OWN_LINTERS = [(t, lambda f: f.endswith(".go")) for t in ("go vet", "go tool staticcheck", "staticcheck")] + [
    (t, lambda f: posixpath.basename(f) == "Chart.yaml") for t in ("helm lint", "ct lint")]
KNOWN_TOOLS += [t for t, _ in OWN_LINTERS if t not in KNOWN_TOOLS]
# Nest's CLI compiles with tsc, which fails on type errors, unless its builder is swc (a postinstall that runs
# `nest start`)
TSC_WRAPPERS = ["astro check", "nuxt typecheck", "nuxi typecheck", "ember-tsc", "glint", "tsrx-tsc", "nest build",
                "nest start"]
KNOWN_TOOLS += TSC_WRAPPERS


def _toml(repo: Path, path: str) -> dict | None:
    lines, _ = _script(repo, path)
    if lines is None:
        return None
    text = "\n".join(lines)
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        pass
    try:  # TOML 1.1 (cargo reads it): an inline table over several lines, with a trailing comma
        return tomllib.loads(_one_line_tables(text))
    except tomllib.TOMLDecodeError:
        return None


def _one_line_tables(text: str) -> str:
    """TOML 1.1 inline tables folded onto one line for a TOML 1.0 parser: newlines and comments inside braces
    dropped, and a trailing comma before the closing brace."""
    out, depth, quote, i = [], 0, None, 0
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\" and quote == '"':
                out.append(text[i:i + 2])
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "#":  # a comment runs to the line's end; inside braces it goes
            end = text.find("\n", i)
            end = len(text) if end < 0 else end
            out.append("" if depth else text[i:end])
            i = end
            continue
        elif ch == "{":
            depth += 1
        elif ch == "}" and depth:
            depth -= 1
            while out and out[-1] in " \t,":
                out.pop()
            out.append(" ")
        elif ch == "\n" and depth:
            ch = " "
        out.append(ch)
        i += 1
    return "".join(out)
