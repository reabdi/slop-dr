"""Adapter kinds a drafted component looks like, proposed for review, and whether it is a library (the one kind the
draft sets itself: it has no adapter, so setting it only lets l3.kind_set pass)."""
import json
import posixpath
import re
import tomllib
from pathlib import Path

MAX_READS = 200  # files read per component; ponytail: a huge component may miss a route file past the cap
DJANGO = re.compile(r"(?:^|/)migrations/\d{4}_\w+\.py")
MIGRATIONS_DIR = re.compile(r"/[^/]*migrations[^/]*/")
GO_CMD = re.compile(r"(?:^|/)cmd/[\w.-]+/main\.go")
CONTRACT = re.compile(r"(?:openapi|swagger)[\w.-]*\.(?:json|ya?ml)", re.IGNORECASE)
PY_CLI = re.compile(r"^\s*(?:import click|from click import)|argparse\.ArgumentParser\(|^\s*import typer", re.MULTILINE)
GO_CLI = re.compile(r'"github\.com/(?:spf13/cobra|urfave/cli)')
JS_CODE = (".js", ".mjs", ".cjs", ".ts", ".mts", ".cts")
RUST_CODE = (".rs", ".py", ".ts", ".tsx", ".js", ".mjs", ".cjs", ".go")  # the code a component is weighed by
RUST_CLI = {"clap", "structopt", "argh", "lexopt", "pico-args", "bpaf", "gumdrop", "getopts", "docopt"}  # arg parsers
# a standard-library server is a class that subclasses BaseHTTPRequestHandler
PY_API = re.compile(r"^\s*from fastapi import|\bFastAPI\(|\bAPIRouter\(|^\s*from rest_framework\b|"
                    r"^class\s+\w+\(\s*(?:http\.server\.)?BaseHTTPRequestHandler\s*\)", re.MULTILINE)
JS_API = re.compile(r"""(?:require\(\s*|from\s+)['"]express['"]""")
PY_API_NAMES = {"main.py", "app.py", "api.py", "urls.py", "views.py", "routes.py", "routers.py", "server.py"}
TEST_DIRS = {"test", "tests", "__tests__", "spec", "testing"}  # audit.DRAFT_TEST_DIRS
HTTP_CLIENTS = {"httpx", "httpx2", "requests", "urllib3", "aiohttp", "axios", "ky", "ofetch", "node-fetch", "undici",
                "got", "cross-fetch"}
WEB_SERVERS = {"fastapi", "flask", "django", "starlette", "litestar", "sanic", "tornado", "falcon", "quart",
               "djangorestframework", "express", "fastify", "koa", "hono", "@nestjs/core", "@hapi/hapi", "next"}
GO_MODULE = re.compile(r"^module\s+(\S+)", re.MULTILINE)
GO_PACKAGE = re.compile(r"^package\s+(\w+)", re.MULTILINE)
LIBRARY_TOPICS = ("Topic :: Software Development :: Libraries", "Application Frameworks")  # trove classifiers
NEXT_CONFIG = re.compile(r"next\.config\.[cm]?[jt]s")
JS_API_NAMES = re.compile(r"(?:app|server|index|main|routes?)\.(?:ts|js|mjs|cjs)")
BUF = re.compile(r"buf(?:\.gen|\.work)?\.ya?ml")  # buf.gen.yaml is drafted out (*.gen.*): buf.yaml counts too
# Go code serving gRPC or Connect: a server built, a generated service registered or a handler made
# Go code listening for HTTP: net/http's server, or a gin, echo, chi or fiber app
# (any receiver's ListenAndServe: `srv.ListenAndServe()`), fasthttp's
GO_HTTP = re.compile(r"\.ListenAndServe(?:TLS)?\(|\bhttp\.Serve(?:TLS)?\(|\b(?:fast)?http\.Server\s*\{|\bgin\.(?:Default|New)\(\)"
                     r"|\becho\.New\(\)|\bchi\.NewRouter\(\)|\bfiber\.New\(")
# a test server, a fake, or a side listener (metrics, pprof, health): not the product's server
TEST_LIKE = re.compile(r"test|fake|mock|example|metric|pprof|debug|health", re.IGNORECASE)
GO_SERVES = re.compile(r"\bgrpc\.NewServer\(|\b\w+\.Register\w+(?:Server|HandlerFromEndpoint)\(|\b\w+\.New\w+ServiceHandler\(")


def _read(repo: Path, f: str, size: int = 65536) -> str:
    try:
        with open(repo / f, encoding="utf-8", errors="replace") as fh:
            return fh.read(size)
    except OSError:
        return ""


def _eg(found: list[str], what: str) -> str:
    return f"{len(found)} {what}, e.g. {found[0]}" if len(found) > 1 else f"{what}: {found[0]}"


def _deps(repo: Path, f: str, required: bool = False) -> set[str]:
    """Runtime dependency names a pyproject.toml or package.json declares (lower case; not dev dependencies). With
    `required`, no peer or optional ones (an optional flask or django: integrations, not its server)."""
    text = _read(repo, f, 1 << 20)
    if f.endswith("package.json"):
        try:
            data = json.loads(text)
        except ValueError:
            return set()
        tables = [data.get(k) for k in ("dependencies",) + (() if required else ("peerDependencies", "optionalDependencies"))] \
            if isinstance(data, dict) else []
        return {k.lower() for t in tables if isinstance(t, dict) for k in t}
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return set()
    project = data.get("project") or {}
    specs = list(project.get("dependencies") or []) + ([] if required else [
        s for v in (project.get("optional-dependencies") or {}).values() for s in v])
    names = {m[0].lower() for s in specs if isinstance(s, str) and (m := re.match(r"[A-Za-z0-9][\w.-]*", s))}
    return names | {k.lower() for k in ((data.get("tool") or {}).get("poetry") or {}).get("dependencies") or {}}


def _client(repo: Path, own: list[str]) -> bool:
    """The manifests at the top of the component's files depend on an HTTP client and on no web server framework: a
    client library, whose OpenAPI document describes the API it calls. A manifest deeper down is another package's."""
    depth = min((f.count("/") for f in own), default=0)
    deps = {d for f in own if f.count("/") == depth and posixpath.basename(f) in ("pyproject.toml", "package.json")
            for d in _deps(repo, f)}
    return bool(deps & HTTP_CLIENTS) and not deps & WEB_SERVERS


def _top(repo: Path, own: list[str], name: str) -> str | None:
    """The manifest `name` in the folder of the component's shallowest file, or None. It need not be among the
    component's paths: a root beside other components owns `src/**`, not the package.json above it."""
    if not own:
        return None
    f = posixpath.join(posixpath.dirname(min(own, key=lambda f: (f.count("/"), f))), name)
    return f if (repo / f).is_file() else None


def _go_library(repo: Path, own: list[str]) -> str | None:
    """The go.mod at the top of the component when the module's root package is imported, not run: it is not `main`,
    and no `cmd/<module name>/` holds the product's command (a cmd/<tool> helper is no product command)."""
    mod = _top(repo, own, "go.mod")
    m = GO_MODULE.search(_read(repo, mod)) if mod else None
    if not m:
        return None
    parts = m[1].split("/")
    name = parts[-2] if len(parts) > 1 and re.fullmatch(r"v\d+", parts[-1]) else parts[-1]
    d = posixpath.dirname(mod)
    pkgs = {p[1] for f in own if posixpath.dirname(f) == d and f.endswith(".go") and not f.endswith("_test.go")
            and (p := GO_PACKAGE.search(_read(repo, f, 4096)))}
    cmd = f"{d}/cmd/{name}/" if d else f"cmd/{name}/"
    return mod if pkgs and "main" not in pkgs and not any(f.startswith(cmd) for f in own) else None


def _library(repo: Path, own: list[str], cli: str | None, go_lib: str | None) -> str | None:
    """Why the component is code other projects import, with no server, UI or CLI entry of its own, or None. The one
    CLI allowed is a Python framework's console script (such as `quart`): classifiers name a library or an application
    framework, and not a console environment."""
    py = _top(repo, own, "pyproject.toml")
    try:
        data = tomllib.loads(_read(repo, py, 1 << 20)) if py else {}
    except tomllib.TOMLDecodeError:
        data = {}
    project = data.get("project") or {}
    built = "build-system" in data and isinstance(project.get("name"), str)  # an app managed by uv has no build
    if cli:
        topics = [c for c in project.get("classifiers") or [] if isinstance(c, str)]
        framework = any(t in c for c in topics for t in LIBRARY_TOPICS) and not any(
            c.startswith("Environment :: Console") for c in topics)
        return f"{py} builds a library whose console script is secondary" if built and framework \
            and cli == f"{py} declares console scripts" else None
    if go_lib:
        return f"{go_lib}: the module's root package is imported, not run"
    # a docs site, a server (a web framework among its dependencies) or a browser app (index.html) is no library
    depth = min((f.count("/") for f in own), default=0)
    if any(f.count("/") == depth and posixpath.basename(f) == "index.html" for f in own) or posixpath.basename(
            posixpath.dirname(py or _top(repo, own, "package.json") or "")) in ("docs", "doc", "website") or any(
            f and _deps(repo, f, required=True) & WEB_SERVERS for f in (py, _top(repo, own, "package.json"))):
        return None
    if built:
        return f"{py} builds a package with no app or command of its own"
    pj = _top(repo, own, "package.json")
    try:
        pkg = json.loads(_read(repo, pj, 1 << 20)) if pj else None
    except ValueError:
        pkg = None
    if isinstance(pkg, dict) and isinstance(pkg.get("name"), str) and "version" in pkg and pkg.get("private") is not True \
            and not pkg.get("bin") and "vscode" not in (pkg.get("engines") or {}) and (
                pkg.get("exports") or pkg.get("module") or pkg.get("main") not in (None, "", "index.js")):
        return f"{pj} publishes a package with no bin"
    return None


def _rust_bin(repo: Path, own: list[str]) -> str | None:
    """The nearest Cargo.toml at or above the component's top folder when the component's code is mostly Rust and the
    crate builds a binary (`[[bin]]`, or src/main.rs) that depends on an argument parser (clap, lexopt, ...);
    not a Tauri app (a desktop app) or an `xtask` (the repo's own dev tool). None otherwise."""
    code = [f for f in own if f.endswith(RUST_CODE)]
    if 2 * sum(f.endswith(".rs") for f in code) <= len(code):
        return None
    d = posixpath.dirname(min(own, key=lambda f: (f.count("/"), f)))
    while not (repo / d / "Cargo.toml").is_file() and d:
        d = posixpath.dirname(d)
    cargo = posixpath.join(d, "Cargo.toml")
    try:
        data = tomllib.loads(_read(repo, cargo, 1 << 20))
    except tomllib.TOMLDecodeError:
        data = {}
    package = data.get("package") if isinstance(data.get("package"), dict) else {}
    deps = set(data.get("dependencies") or {}) if isinstance(data.get("dependencies"), dict) else set()
    binary = bool(data.get("bin")) or (repo / d / "src/main.rs").is_file()
    if not binary or not RUST_CLI & deps or "tauri" in deps or "xtask" in (package.get("name"), posixpath.basename(d)):
        return None
    return f"{cargo} builds a binary with an argument parser"


def _proto_server(own: list[str], names: dict[str, str], text) -> str | None:
    """A Go command that serves a protobuf contract the component owns with a buf config (proto/, buf.yaml,
    cmd/<name>), or None. A module that only calls a gRPC API registers no server."""
    buf = next((f for f, n in names.items() if BUF.fullmatch(n)), None)
    if not buf or not any(n.endswith(".proto") for n in names.values()) or not any(GO_CMD.search(f) for f in own):
        return None
    code = sorted((f for f, n in names.items() if n.endswith(".go") and not n.endswith("_test.go")),
                  key=lambda f: (not re.search(r"server|api|grpc|connect", f), f))  # likely places first
    return next((f"protobuf contract {buf}, served in {f}" for f in code if GO_SERVES.search(text(f))), None)


def _go_http(names: dict[str, str], text) -> str | None:
    """The first Go source file (likely places first, tests left out) that listens for HTTP, as a reason, or None."""
    code = sorted((f for f, n in names.items() if n.endswith(".go") and not n.endswith("_test.go")
                   and not TEST_DIRS & set(f.split("/")[:-1]) and not TEST_LIKE.search(f)),
                  key=lambda f: (not re.search(r"serve|http|api|cmd/|main\.go|root", f), f))
    return next((f"{f} serves HTTP" for f in code if GO_HTTP.search(text(f))), None)


def proposed(repo: Path, own: list[str]) -> dict[str, str]:
    """{kind: why} for api, cli, data-model and ui, from the component's own files; or {"library": why} alone."""
    out: dict[str, str] = {}
    reads = [0]

    def text(f: str) -> str:
        if reads[0] >= MAX_READS:
            return ""
        reads[0] += 1
        return _read(repo, f)

    names = {f: posixpath.basename(f) for f in own}
    # the Python manifest beside the component's top files counts as its own: a root that owns `*.py` and not the
    # pyproject.toml whose [project.scripts] installs its command is a CLI, not a library
    manifests = {f: n for n in ("pyproject.toml", "setup.cfg") if (f := _top(repo, own, n))}
    # data-model: migrations or a schema an ORM reads
    django = [f for f in own if DJANGO.search(f)]
    listed = set(own)
    alembic = [f for f, n in names.items() if n == "alembic.ini"] or [
        f for f in own if "/versions/" in f and f.endswith(".py")
        and posixpath.join(posixpath.dirname(posixpath.dirname(f)), "env.py") in listed][:1]
    prisma = [f for f, n in names.items() if n.endswith(".prisma")]
    typeorm = [f for f in own if f.endswith(".ts") and MIGRATIONS_DIR.search(f)]
    typeorm = [f for f in [next((f for f in typeorm if "MigrationInterface" in text(f)), None)] if f]
    for found, what in ((django, "Django migrations"), (alembic, "Alembic config"), (prisma, "Prisma schema"),
                        (typeorm, "TypeORM migrations")):
        if found:
            out["data-model"] = _eg(found, what)
            break
    # cli: a declared entry point, a Go command, or a CLI library's main
    why = None
    for f, n in (names | manifests).items():
        if n == "pyproject.toml":
            try:
                data = tomllib.loads(_read(repo, f, 1 << 20))
            except tomllib.TOMLDecodeError:
                data = {}
            if data.get("project", {}).get("scripts") or data.get("tool", {}).get("poetry", {}).get("scripts"):
                why = f"{f} declares console scripts"
        elif n == "package.json":
            try:
                data = json.loads(_read(repo, f, 1 << 20))
            except ValueError:
                data = None
            # a launcher of a prebuilt binary (a bin beside optionalDependencies, one or two JS files: an npm
            # CLI) is no CLI of its own: the command it starts decides
            d = posixpath.dirname(f)
            launcher = data.get("optionalDependencies") and sum(
                g.startswith(d + "/" if d else "") and g.endswith(JS_CODE) for g in own) <= 2 if isinstance(data, dict) else False
            if isinstance(data, dict) and data.get("bin") and not launcher:
                why = f"{f} declares a bin"
        elif n == "setup.cfg" and "console_scripts" in _read(repo, f):
            why = f"{f} declares console_scripts"
        if why:
            break
    go_lib = _go_library(repo, own)  # its cmd/ programs are helpers (a test decoder), not the product
    why = why or _rust_bin(repo, own)
    why = why or next((f"Go command {f}" for f in own if GO_CMD.search(f) and not go_lib), None) or next(
        (f"{f} builds a command-line interface" for f, n in names.items()
         if n in ("__main__.py", "cli.py") and PY_CLI.search(text(f))
         or n.endswith(".go") and not n.endswith("_test.go") and not go_lib and (n == "main.go" or "cmd/" in f)
         and GO_CLI.search(text(f))), None)
    if why:
        out["cli"] = why
    # api: an OpenAPI document, or route code of a web framework; never from a test folder (a Django test app,
    # a spec a test parses), nor a spec a client library ships (it calls that API, it serves none)
    names = {f: n for f, n in names.items() if not TEST_DIRS & set(f.split("/")[:-1])}
    why = None if _client(repo, own) else next((
        f"OpenAPI document {f}" for f, n in names.items() if CONTRACT.fullmatch(n) and re.search(r"""^\s*["']?(?:openapi|swagger)["']?\s*:""", _read(repo, f, 4096), re.MULTILINE)), None)
    why = why or next((f"{f} defines HTTP routes" for f, n in names.items()
                       if n in PY_API_NAMES and PY_API.search(text(f))
                       or JS_API_NAMES.fullmatch(n) and JS_API.search(text(f))), None)
    why = why or _proto_server(own, names, text)
    if why:
        out["api"] = why
        if why.startswith("protobuf") and out.get("cli", "").startswith("Go command"):
            del out["cli"]  # the command is the server's entry (cmd/<name>), not a CLI
    # a Go command that serves HTTP (a cobra root that starts an http.Server) is the server's entry: api.
    # Read last, so the reads it spends never hide a route or proto file from the checks above
    cli = out.get("cli", "")
    if (cli.startswith("Go command") or cli.split(" ", 1)[0].endswith(".go")) and (serves := _go_http(names, text)):
        del out["cli"]
        out.setdefault("api", serves)
    # ui: a Next.js app (its own dependency on next and a next.config at its top; a package that peers on next is not)
    pj = _top(repo, own, "package.json")
    try:
        pkg = json.loads(_read(repo, pj, 1 << 20)) if pj else None
    except ValueError:
        pkg = None
    deps = pkg.get("dependencies") if isinstance(pkg, dict) else None
    conf = next((f for f in own if f.count("/") == pj.count("/") and NEXT_CONFIG.fullmatch(posixpath.basename(f))),
                None) if isinstance(deps, dict) and "next" in deps else None
    if conf:
        out["ui"] = f"a Next.js app: {conf}"
    lib = None if out.keys() - {"cli"} else _library(repo, own, out.get("cli"), go_lib)
    return {"library": lib} if lib else out

