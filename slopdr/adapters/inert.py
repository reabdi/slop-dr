"""Commands that cannot run a check: the known tools, inert commands and harmless scripts."""
import ast
import posixpath
import re
import shlex
import sys
from functools import cache
from pathlib import Path

from slopdr.adapters.scripts import _resolve, _script
from slopdr.adapters.shell import (
    COMPOSE_VALUED,
    HEREDOC_BODIES,
    INSTALL,
    PACKAGE_MANAGERS,
    PYTHON,
    _version_print,
    runs_token,
    segments,
)

# Tools the Go stack reads (`go build ./...` named as what may run the docs' tests), which are
# no unread command for another component either. ponytail: apart from KNOWN_TOOLS, which also credits a declared tool
GO_STACK_TOOLS = ["go build", "golangci-lint"]
# Commands that cannot run a check (design section 1), by their first word or words.
INERT = {"echo", "cd", "mkdir", "cp", "mv", "rm", "cat", "ls", "export", "git", "curl", "wget", "tar", "unzip",
         "chmod", "sleep", "test", "[", "[[", "printf", "touch", "pwd", "which", "gh", "apt-get", "brew",
         # shell syntax that closes or opens a block, and builtins that only set shell state
         "fi", "done", "esac", "}", ")", ";;", "((", "for", "case", "set", "exit", "true", "false", ":", "pushd", "popd",
         # creating a virtual environment, like a package install
         "venv", "virtualenv",
         # an X display server tests run against
         "Xvfb",
         # text filters and shell builtins that read or print, and run no other program
         "read", "grep", "cut", "head", "tail", "sort", "uniq", "wc", "tr", "jq", "tee", "date", "basename",
         "dirname", "awk", "sed", "diff", "tree", "du", "df", "openssl", "ssh-keygen", "base64",
         # Checksums of built files and builtins that read lines into an array
         "sha256sum", "sha1sum", "sha512sum", "md5sum", "shasum", "cksum", "b2sum", "mapfile", "readarray",
         # shell builtins that set options, variables, or control flow, and run nothing
         "shopt", "unset", "local", "return", "wait", "trap", "declare", "readonly", "then", "else", "do", "if",
         "while", "until", "elif", "function", "continue", "break", "shift",
         # coding-agent command lines: they review or write code, they are not a lint, type, or test gate
         "cursor-agent", "claude", "codex", "aider",
         # a formatter, a translation-string extractor, and pip outside an install: they lint, type-check, test nothing
         "prettier", "i18next", "pip", "pip3",
         # formatters, also in check mode (`black --check`, `dprint check`): they lint, type-check, test nothing
         "black", "isort", "oxfmt", "dprint",
         # System package installs and services, file removal and path rewrites, Node's package-manager
         # shim, process control: they lint, type-check, test nothing (`sudo apt update`, `rimraf`)
         "apt", "apk", "dpkg", "yum", "dnf", "systemctl", "service", "corepack", "rimraf", "tsc-alias", "ln",
         "kill", "pkill", "killall",
         # a license-header checker: it checks the header comment, no lint rule, type or test
         "addlicense",
         # System administration (`sudo update-ca-certificates`) and archivers: they lint,
         # type-check, test nothing
         "update-ca-certificates", "update-alternatives", "ldconfig", "locale-gen", "useradd", "groupadd",
         "usermod", "chown", "chgrp", "sysctl", "ulimit", "gzip", "gunzip", "zip", "xz", "zstd",
         # Workflow-file linters, a Go formatter, license-header tools, a spell
         # checker and pnpm's installer: they lint, type-check, test no component's code
         "actionlint", "zizmor", "gofmt", "hawkeye", "license-eye", "cspell", "get-pnpm"}
# Container images of license-header tools (`docker run ... ghcr.io/korandoru/hawkeye-native`)
LICENSE_IMAGES = {"hawkeye", "hawkeye-native", "addlicense", "license-eye", "skywalking-eyes"}
INERT_PAIRS = {("uv", "sync"), ("poetry", "install"), ("bundle", "install"), ("cargo", "fetch"), ("docker", "login"),
               ("docker", "pull"), ("docker", "build"), ("docker", "push"), ("docker", "tag"),
               ("pnpm", "dedupe"), ("npm", "dedupe"), ("yarn", "dedupe"), ("npm", "pack"), ("pnpm", "pack"),
               # Registry queries
               ("npm", "view"), ("npm", "info"), ("npm", "show"), ("npm", "dist-tag"), ("pnpm", "view"), ("yarn", "info"),
               ("npm", "publish"), ("pnpm", "publish"), ("docker", "buildx"), ("uv", "pip"),
               # building or checking a package's distribution files, making an environment
               ("uv", "build"), ("uv", "venv"), ("twine", "check"), ("twine", "upload"), ("ruff", "format"),
               ("cargo", "fmt"),  # rustfmt formats, or checks the format: no lint, type check or test
               ("biome", "format"),
               ("playwright", "install"),  # browsers for the tests, which a later step runs
               # container plumbing: a swarm, networks, volumes, images and what runs (`docker swarm init`)
               ("docker", "swarm"), ("docker", "network"), ("docker", "volume"), ("docker", "image"),
               ("docker", "ps"), ("docker", "logs"), ("docker", "stop"), ("docker", "rm"), ("docker", "inspect"),
               ("go", "install"), ("go", "mod"),
               # Installs and setup of other ecosystems, a dependency audit, a
               # package listing: no lint, type check or test of the repo's code
               ("vp", "pm"), ("vp", "config"),
               # Generated types and merged test reports: no lint, type check or test
               ("svelte-kit", "sync"), ("playwright", "merge-reports"), ("playwright", "show-report"),  # vite-plus's package-manager and setup commands
               ("gem", "install"), ("bundle", "config"), ("composer", "install"), ("dotnet", "restore"),
               ("npm", "audit"), ("pnpm", "audit"), ("yarn", "audit"), ("go", "list"), ("go", "env"),
               ("docker", "save"), ("docker", "load"),  # an image to or from an archive
               # Code generation, no lint, type check or test
               ("react-router", "typegen"), ("swagger", "generate"),
               ("docusaurus", "build"), ("uv", "publish")}  # a docs site built with webpack and Babel: no type check
# `docker compose` subcommands that start, stop or fetch services and run nothing to check; `up` runs a check only
# when the job waits for a container's exit code (`--exit-code-from tests`, `--abort-on-container-exit`)
COMPOSE_INERT = {"up", "pull", "down", "build", "logs", "ps", "stop", "rm", "create", "config", "kill", "wait",
                 "start", "restart", "push", "ls", "version"}


def _compose_inert(words: list[str]) -> bool:
    """`docker compose <sub>` (or `docker-compose <sub>`) that only manages services: COMPOSE_INERT, read past the
    global flags; `up` that waits for a container's exit code may run the tests in it."""
    first = posixpath.basename(words[0])
    i = 2 if first == "docker" and words[1:2] == ["compose"] else 1 if first == "docker-compose" else None
    if i is None:
        return False
    while i < len(words) and words[i].startswith("-"):
        i += 1 + (words[i] in COMPOSE_VALUED)
    sub = words[i] if i < len(words) else ""
    return sub in COMPOSE_INERT and not (sub == "up" and any(
        w.startswith(("--exit-code-from", "--abort-on-container-exit")) for w in words))


# Formatters, also in check mode: they lint nothing, so they credit no linter and `tools.linter` may not name one.
FORMATTERS = ["oxfmt", "prettier", "biome format", "dprint", "ruff format", "black", "isort"]


FORMAT_CHECK = re.compile(r"(?<![\w-])(?:--check|--list-different|--diff)(?![\w-])|\bdprint\s+check\b")


def formats_only(cmd: str) -> bool:
    """Every simple command of cmd runs a formatter."""
    segs = segments(cmd)
    return bool(segs) and all(any(runs_token(seg, f) for f in FORMATTERS) for seg in segs)


# Third-party actions that run no linter, type checker, or test suite: coverage upload, releases, deploys,
# credentials, notifications, security scanning, coding agents, benchmarks.
INERT_ACTION = re.compile(
    r"(?:codecov/|coverallsapp/|autofix-ci/|docker/|peter-evans/|softprops/|peaceiris/|aws-actions/|"
    r"google-github-actions/|azure/|slackapi/|anthropics/|CodSpeedHQ/|github/codeql-action/|ossf/|"
    r"step-security/|changesets/|release-drafter/|googleapis/release-please|JamesIves/|crazy-max/|goreleaser/|crowdin/|"
    r"dorny/paths-filter|tj-actions/changed-files|dependabot/|stefanzweifel/|EndBug/|ad-m/|cla-assistant/|"
    r"jdx/mise-action|actions-ecosystem/|marocchino/|thollander/|mshick/|pypa/gh-action-pypi-publish|sigstore/|rojopolis/|"
    # Tool installs (taiki-e/install-action) and commit-message linters
    r"taiki-e/|[\w.-]+/[\w.-]*commitlint[\w.-]*@|"
    # Workflow-file linters, release uploads, license-header checkers
    r"rhysd/actionlint@|raven-actions/actionlint@|reviewdog/action-actionlint@|zizmorcore/|woodruffw/zizmor|"
    r"svenstaro/|korandoru/hawkeye@|apache/skywalking-eyes)",
    re.IGNORECASE)
# a toolchain installer (astral-sh/setup-uv, pnpm/action-setup, oven-sh/setup-bun): it installs, it runs no check
# a Rust toolchain or a build cache (dtolnay/rust-toolchain, actions-rs/toolchain, Swatinem/rust-cache) too
SETUP_ACTION = re.compile(r"[\w.-]+/(?:setup(?:-[\w.-]+)?|action-setup|(?:[\w.]+-)?toolchain|(?:[\w.]+-)?cache)@")  # pnpm/setup too


COVERAGE_REPORTS = {"report", "lcov", "xml", "html", "json", "combine", "erase", "debug", "annotate"}


PRINT_MODULES = {"sys", "platform", "importlib.metadata", "os", "json", "struct"}


def _prints_only(code: str) -> bool:
    """Python code that imports only modules that report the environment and calls only print and their
    readers (no exec, eval, subprocess, os.system or another module)."""
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(a.name not in PRINT_MODULES for a in node.names):
            return False
        if isinstance(node, ast.ImportFrom) and node.module not in PRINT_MODULES:
            return False
        if isinstance(node, ast.Attribute) and (node.attr in ("system", "popen", "exit", "_exit") or
                                                PY_SPAWN_ATTRS.fullmatch(node.attr)):
            return False
        if isinstance(node, ast.Name) and node.id in ("exec", "eval", "__import__", "compile", "open", "exit"):
            return False
    return True


def _inert(words: list[str]) -> bool:
    first = posixpath.basename(words[0])
    if first == "xargs":
        return bool(rest := _past_xargs(words)) and _inert(rest)
    if first in ("env", "yarn") and all(w.startswith("-") or "=" in w for w in words[1:]):
        return True  # env printing the environment; yarn installing
    if first in ("source", ".") and words[-1].strip("\"'").endswith("activate"):
        return True  # activating a virtual environment, whatever expression names its folder
    if re.fullmatch(r"\w[\w-]*\(\)", words[0]) or (len(words) > 1 and words[1] == "()"):
        return True  # a shell function definition; its body's commands are read as their own
    if first in PACKAGE_MANAGERS and {"install", "ci", "add"} & set(words[1:5]) and "run" not in words[1:5]:
        return True  # an install behind a filter or directory flag (`pnpm --filter x install`)
    if first in PACKAGE_MANAGERS and "exec" in words[1:5]:
        # An inert program run through
        # `exec` behind a directory or filter flag, which no launcher reads past
        at = words.index("exec")
        if words[at + 1:] and all(w.startswith("-") or words[n] in ("-C", "--dir", "--filter", "-F")
                                  for n, w in enumerate(words[1:at])):
            return _inert(words[at + 1:])
    if first == "docker" and words[1:2] == ["run"] and any(re.fullmatch(r"--detach|-[a-ce-z]*d[a-ce-z]*", w) for w in words[2:]):
        return True  # a detached container is a service started for later steps
    if words[1:2] == ["run"] and any(posixpath.basename(w.split("@")[0]).split(":")[0] in LICENSE_IMAGES
                                     for w in words[2:]):
        return True  # a license-header tool's container, run by docker or podman
    if words[0].startswith("#"):
        return True  # a comment after an assignment (`result=0  # ok so far`)
    if words[0].startswith("-") or re.match(r"\[[^\]]*\]=", words[0]):
        # no command starts with a flag: the rest of a test split at `||` (`[[ -z "$a" || -z "$b" ]]`);
        # an associative array's `["key"]=value` line inside `declare -A x=( ... )`
        return True
    if re.match(r"\d*[<>]", words[0]):
        return True  # a bare redirection (`> file`) only creates or empties a file
    if first == "find":
        # find that only lists, or runs an inert command on what it finds (`-exec sha256sum {} \;`)
        at = next((i for i, w in enumerate(words) if w in ("-exec", "-execdir", "-ok")), None)
        return at is None or bool(words[at + 1:]) and _inert(words[at + 1:])
    django = words[1:] if PYTHON.fullmatch(first) else words
    if django and posixpath.basename(django[0]) in ("manage.py", "django-admin") and django[1:2] == ["makemigrations"]:
        return True  # writes or checks migration files: no lint, type check or test
    if first == "cargo" and [w for w in words[1:3] if not w.startswith("+") and w != "hack"][:1] == ["doc"]:
        return True  # rustdoc builds the docs (`cargo +nightly doc`, `cargo hack doc`): no lint, type check or test
    if first == "cargo" and words[1:2] == ["sqlx"] and words[2:3] and words[2] in ("database", "migrate"):
        return True  # sqlx-cli creating or migrating the test database
    if first == "go" and words[1:3] == ["tool", "cover"]:
        return True  # reports on a coverage profile a test run wrote
    if PYTHON.fullmatch(words[0]) and words[1:2] == ["-c"] and len(words) > 2 and _prints_only(words[2]):
        return True  # `python -c "...print(m.version('x'))"` prints versions, checks nothing
    if first == "coverage" and words[1:2] and words[1] in COVERAGE_REPORTS:
        return True  # reports on data a test run already wrote (`coverage lcov`); `coverage run` runs a program
    return (first in INERT or tuple([first] + words[1:2]) in INERT_PAIRS or _version_print(words) or _compose_inert(words)
            or INSTALL.match(" ".join([first] + words[1:])) is not None)


# What lets a script start another program or run a check (by a module it loads); a local import may do either.
# ponytail: a deny-list over the script's text; a script that hides a spawn behind another name reads as harmless
# Modules a script loads that start programs or run a check, beyond subprocess (read call by call); any other module
# not of the repo (`yaml`, `requests`) runs no check. ponytail: a deny-list, a library that hides a spawn reads as none
PY_RUNNERS = {"pty", "runpy", "importlib", "multiprocessing", "unittest", "doctest", "ctypes", "code", "pdb",
              "sh", "plumbum", "pexpect", "sarge", "delegator", "invoke", "fabric", "docker", "nox", "tox",
              "poethepoet", "pre_commit", "pytest", "mypy", "ruff", "pylint", "flake8", "pyflakes", "pycodestyle",
              "pyright", "basedpyright", "black", "isort", "coverage", "hypothesis", "bandit", "importlinter",
              "pytype", "pyre_check", "semgrep", "ty"}
PY_SPAWN_ATTRS = re.compile(r"system|popen\w*|exec\w*|spawn\w*|posix_spawn\w*|fork\w*|startfile")
PY_RUNS = re.compile(r"\b(?:subprocess|os\.(?:system|popen|exec\w*|spawn\w*|fork\w*)|pty|runpy|importlib|"
                     r"__import__|exec|eval|compile|multiprocessing|unittest|doctest)\b")
SUBPROCESS_CALLS = {"run", "call", "check_call", "check_output", "Popen", "getoutput", "getstatusoutput"}
JS_RUNS = re.compile(r"child_process|worker_threads|\bvm\b|execa|\bzx\b|cross-spawn|shelljs|\bspawn|\bexec|\beval\b|"
                     r"Function\(|eslint|typescript|svelte-check|vue-tsc|@biomejs|oxlint|vitest|jest|mocha|playwright|"
                     r"cypress|\bimport\s*\(|require\s*\(\s*[^'\"\s]|(?:from|import|require\s*\()\s*['\"]\.")
JS_SCRIPT = (".js", ".mjs", ".cjs")


@cache
def _py_modules(listed: frozenset[str]) -> frozenset[str]:
    """The top-level names a repo's own Python files could be imported by (`a.py`, a package `a/`)."""
    return frozenset(posixpath.basename(f[:-3]) for f in listed if f.endswith(".py")) | frozenset(
        posixpath.basename(posixpath.dirname(f)) for f in listed if f.endswith("/__init__.py"))


def _py_harmless(text: str, local: frozenset[str] = frozenset()) -> bool:
    """A Python script that loads no module of the repo (local) and none that runs a check or starts a program,
    and starts none itself: no exec/eval/__import__, no os spawn, and subprocess only with a literal argv whose
    program runs no check (`["gh", "api", ...]`)."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):  # a here-document whose indentation the step reading dropped: the text alone
        mods = re.findall(r"(?m)^\s*(?:from\s+([\w.]+)\s+import|import\s+([\w., ]+))", text)
        names = {n.strip().split(".")[0] for a, b in mods for n in (a or b).split(",") if n.strip()}
        return not PY_RUNS.search(text) and all(n.split(" ")[0] in sys.stdlib_module_names for n in names)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.level or node.module is None):
            return False  # a relative import: the repo's own code
        mods = ([node.module] if isinstance(node, ast.ImportFrom) else [a.name for a in node.names]
                if isinstance(node, ast.Import) else [])
        if isinstance(node, ast.Import) and any(a.name in ("os", "subprocess") and a.asname for a in node.names):
            return False  # `import subprocess as sp`: its calls are not read
        for top in (m.split(".")[0] for m in mods):
            if top in PY_RUNNERS or top not in sys.stdlib_module_names and top in local:
                return False
        if isinstance(node, ast.ImportFrom) and node.module in ("os", "subprocess") and any(
                a.name == "*" or node.module == "subprocess" or PY_SPAWN_ATTRS.fullmatch(a.name) for a in node.names):
            return False  # `from os import system`, `from subprocess import run`
        if isinstance(node, ast.Name) and node.id in ("exec", "eval", "__import__", "breakpoint"):
            return False
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "os" \
                and PY_SPAWN_ATTRS.fullmatch(node.attr):
            return False
        if isinstance(node, ast.Call) and isinstance(f := node.func, ast.Attribute) and isinstance(
                f.value, ast.Name) and f.value.id == "subprocess" and f.attr in SUBPROCESS_CALLS:
            argv = node.args[0] if node.args else None
            prog = argv.elts[0] if isinstance(argv, ast.List | ast.Tuple) and argv.elts else None
            if not (isinstance(prog, ast.Constant) and isinstance(prog.value, str)
                    and posixpath.basename(prog.value) in INERT):
                return False
    # the subprocess functions are only called as read above (`subprocess.run` passed as a value is not)
    calls = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
    return not any(isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "subprocess"
                   and n.attr in SUBPROCESS_CALLS and id(n) not in calls for n in ast.walk(tree))


def _py_wrapped(text: str, local: frozenset[str]) -> list[list[str] | tuple] | None:
    """The argv of each subprocess call of a Python wrapper script (a `scripts/lint.py` that runs
    `subprocess.run(["ruff", "check"] + sys.argv[1:])`), when each is a literal list of strings, given directly or
    by a name assigned once, optionally followed by `+ sys.argv[1:]` (then the argv ends with the marker ("ARGS",)),
    and the script does nothing else that could run a check (_py_harmless with those calls set aside). Else None."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    assigned: dict[str, list] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            assigned.setdefault(node.targets[0].id, []).append(node.value)

    def argv(node) -> list | None:
        if isinstance(node, ast.Name):
            values = assigned.get(node.id, [])
            return argv(values[0]) if len(values) == 1 else None
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            head, tail = argv(node.left), node.right
            forwards = (isinstance(tail, ast.Subscript) and isinstance(tail.value, ast.Attribute)
                        and isinstance(tail.value.value, ast.Name) and tail.value.value.id == "sys"
                        and tail.value.attr == "argv" and isinstance(tail.slice, ast.Slice)
                        and isinstance(tail.slice.lower, ast.Constant) and tail.slice.lower.value == 1
                        and tail.slice.upper is None)
            return head + [("ARGS",)] if head and forwards and ("ARGS",) not in head else None
        if isinstance(node, ast.List | ast.Tuple) and node.elts and all(
                isinstance(e, ast.Constant) and isinstance(e.value, str) for e in node.elts):
            return [e.value for e in node.elts]
        return None
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(f := node.func, ast.Attribute) and isinstance(
                f.value, ast.Name) and f.value.id == "subprocess" and f.attr in SUBPROCESS_CALLS:
            got = argv(node.args[0]) if node.args else None
            if got is None:
                return None
            out.append(got)
            node.args[0] = ast.List(elts=[ast.Constant("true")], ctx=ast.Load())
    return out if out and _py_harmless(ast.unparse(tree), local) else None


def _py_wrapper(repo: Path, listed: set[str], words: list[str], cwd: str | None) -> list[tuple[str, str | None]] | None:
    """The commands a Python wrapper script runs (`python scripts/lint.py --x`, or the script itself as uv runs it),
    in the working directory, the script's own arguments passed on where it forwards sys.argv; else None."""
    first = posixpath.basename(words[0])
    i = 1 if PYTHON.fullmatch(first) and "$" not in first else 0
    if len(words) <= i or not words[i].endswith(".py") or (p := _resolve(cwd, words[i])) not in listed:
        return None
    lines, _ = _script(repo, p, shell=False)
    calls = _py_wrapped("\n".join(lines), _py_modules(frozenset(listed))) if lines is not None else None
    if calls is None:
        return None
    rest = words[i + 1:]
    return [(shlex.join([w for c in call for w in (rest if c == ("ARGS",) else [c])]), cwd) for call in calls]


def _harmless(repo: Path, listed: set[str], seg: str, words: list[str], cwd: str | None) -> bool:
    """A Python or Node script CI runs (a file of the repo by path, or a here-document) that can start no other
    program and load no check tool: it runs no linter, type checker or tests."""
    first = posixpath.basename(words[0])
    py, node = PYTHON.fullmatch(first) and "$" not in first, first in ("node", "nodejs")
    if not (py or node):
        return False
    args = [w for w in words[1:] if not w.startswith("-") and not w.startswith("<")]
    inline = next((words[n + 1] for n, w in enumerate(words[1:-1], 1)
                   if w == ("-c" if py else "-e") or not py and w == "--eval"), None)
    if inline is not None and all(w.startswith("-") for w in words[1:words.index(inline)]):
        texts = [inline]  # `python -c "<code>"`, `node -e "<code>"`: the code is the script
    elif not args and "<<" in seg and seg in HEREDOC_BODIES:
        texts = list(HEREDOC_BODIES[seg])
    elif args and args[0].endswith(".py" if py else JS_SCRIPT) and (p := _resolve(cwd, args[0])) in listed:
        lines, _ = _script(repo, p, shell=False)
        if lines is None:
            return False
        texts = ["\n".join(lines)]
    else:
        return False
    local = _py_modules(frozenset(listed)) if py else frozenset()
    return all(_py_harmless(t, local) if py else not JS_RUNS.search(t) for t in texts)


NODE_OR_PYTHON_SHEBANG = re.compile(r"#!\s*\S*?(?:/|env\s+(?:-\S+\s+)*)(node|nodejs|python[\d.]*)\b")


def _shebang_harmless(repo: Path, listed: set[str], path: str) -> bool:
    """An in-repo script run by path whose shebang names node or python (an extensionless
    `bin/remove-untranslated-languages`), read like a `.js` or `.py` file: it starts no program and loads no check
    tool, so it runs no linter, type checker or tests."""
    lines, _ = _script(repo, path, shell=False)
    m = NODE_OR_PYTHON_SHEBANG.match(lines[0]) if lines else None
    if not m:
        return False
    text = "\n".join(lines[1:])
    return not JS_RUNS.search(text) if m[1].startswith("node") else _py_harmless(text, _py_modules(frozenset(listed)))


_XARGS_VALUED = {"-L", "-n", "-I", "-P", "-d", "-s", "-E", "-a", "--max-args", "--max-procs", "--max-lines",
                 "--delimiter", "--arg-file", "--replace"}


def _past_xargs(words: list[str]) -> list[str]:
    """The command `xargs [flags] <command>` runs on its input (`go list ./... | xargs -L1 golint`), else the
    words as they are. ponytail: read only to tell an inert or other-language command; xargs is no launcher, so a
    tool behind it earns no credit (its arguments come from input the audit cannot see)"""
    if not words or posixpath.basename(words[0]) != "xargs":
        return words
    i = 1
    while i < len(words) and words[i].startswith("-"):
        i += 1 + (words[i] in _XARGS_VALUED)
    return words[i:]
