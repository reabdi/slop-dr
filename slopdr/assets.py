"""Static asset scan for the api, cli and data-model adapters, and a reader for OpenAPI contracts.

Reads files, starts no process, imports only the standard library (and, lazily, `findings.test_file`).

Interface (stable; the adapters and the audit call these):

- `ASSETS`: the asset names `scan` and `result` take: "openapi", "contract" (GraphQL SDL, protobuf, JSON
  Schema), "data_schema" (Prisma, Avro), "contract_tests", "snapshot", "property_tests", "migrations",
  "error_exit" (a test asserting a non-zero exit).
- `scan(repo, owned, asset) -> list[str]`: the owned files (repo-relative, sorted) that show the asset's signal.
  A signal counts only as a file name, or in import or call position in a test file; a comment, a string, a
  README or a lockfile counts for nothing. A pytest fixture parameter (`snapshot`, `data_regression`, ...) counts
  only when a Python manifest in the test's folder or above declares its library (syrupy, pytest-snapshot,
  snapshottest, pytest-regressions). An unknown asset raises KeyError.
- `unscanned(owned, repo=None, asset=None) -> list[str]`: the owned test files in a language the scan cannot read
  (anything but Python, JavaScript and TypeScript; for the cli assets, Rust and Go are read, and only a Rust or Go
  test that runs a process with no signal found stays unscanned, as does a Go test comparing an exit value
  (`code != tt.want`) with no non-zero code found for error_exit; trycmd case files a Rust test names are read). Empty means the scan is complete (closed world).
- `result(repo, owned, asset, declared=None, listed=None) -> (status, paths)`, status "pass", "fail" or
  "unknown". With `declared` paths (files or folders, from `verify.contract` and the like): "pass" with them
  when git lists each (in `listed`, default `owned`), else "fail" with those it does not. Otherwise: "pass"
  with what `scan` found; "fail" with [] when nothing was found and the scan is complete; "unknown" with the
  `unscanned` files when it is not.
- `read_contract(repo, rel) -> list[dict] | None`: the operations of an OpenAPI (3.x) or Swagger (2.0)
  document, in file order, each `{"operation": "GET /pets", "success": bool, "error": bool}`: success is a 2xx
  response with a schema (or 204/205, or any 2xx on HEAD), error is a 4xx, 5xx or `default` response. JSON is
  read with `json`; YAML with a line reader of block-style `paths:`, methods and responses. None means
  unreadable: not an OpenAPI document, flow style where paths, operations or responses are read, an anchor or
  alias anywhere, a `$ref` outside the file (anywhere) or one that does not resolve.
"""
import ast
import json
import posixpath
import re
import unicodedata
from fnmatch import fnmatchcase
from functools import cache
from pathlib import Path

PY = (".py", ".pyi")
JS = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts")
LOCKFILES = {"package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock", "poetry.lock",
             "Pipfile.lock", "uv.lock", "pdm.lock", "Cargo.lock", "composer.lock", "Gemfile.lock", "go.sum"}

# --- signal tables: (python modules imported, python names imported or called, js modules imported,
# js methods called)
CONTRACT_TESTS = ({"schemathesis", "openapi_core", "openapi_spec_validator", "pact"}, {"jsonschema.validate"},
                  {"ajv", "jest-openapi", "chai-openapi-response-validator", "dredd", "@pact-foundation/pact"}, set())
SNAPSHOT = ({"syrupy", "pytest_snapshot", "snapshottest", "pytest_regressions", "approvaltests"},
            {"click.testing.CliRunner", "typer.testing.CliRunner", "CliRunner", "testing.CliRunner"}, set(),
            {"toMatchSnapshot", "toMatchInlineSnapshot", "toMatchFileSnapshot", "matchSnapshot"})  # last: tap
# pytest plugin fixtures a test takes as a parameter, never imports (syrupy, pytest-snapshot, pytest-regressions)
SNAPSHOT_FIXTURES = {"snapshot", "data_regression", "file_regression", "num_regression", "dataframe_regression",
                     "ndarrays_regression", "image_regression"}
# a fixture name is common, so it counts only when a Python manifest beside or above the test declares its library
FIXTURE_LIBS = {"syrupy": {"snapshot"}, "pytest-snapshot": {"snapshot"}, "snapshottest": {"snapshot"},
                "pytest-regressions": SNAPSHOT_FIXTURES - {"snapshot"}}
FIXTURE_LIB = re.compile(r"(?<![\w.-])(syrupy|pytest[-_.]snapshot|snapshottest|pytest[-_.]regressions)(?![\w-])",
                         re.IGNORECASE)
PY_MANIFESTS = ("pyproject.toml", "setup.cfg", "setup.py", "Pipfile", "tox.ini", "requirements*.txt",
                "requirements*.in", "requirements/*.txt", "requirements/*.in")
SNAPSHOT_NAME = re.compile(r"(?:^|/)(?:__snapshots__|tap-snapshots)/|\.(?:snap|trycmd|txtar|bats)$")
RAISES = ("raises", "assertRaises")  # pytest's and unittest's
EXIT_NAMES = {"exit_code", "returncode", "exitcode", "rc", "retcode", "ret"}
# a harness keyword naming the exit code it expects: `runner.pip_sync(..., expect_exit_code=2)`
EXIT_KEYWORD = re.compile(r"(?:exit_?code|returncode|exit_?status)$")
JS_EXIT = re.compile(r"\b(?:exitCode|exit_code)\b\)?\s*(?:\.(?:toBe|toEqual|toStrictEqual)\(\s*[1-9]"
                     r"|\.not\.(?:toBe|toEqual)\(\s*0\s*\)|!==?\s*0\b|===?\s*[1-9])")

# an assertion call comparing an exit code with a non-zero literal: tap's `t.equal(process.exitCode, 1)`
JS_EXIT_CALL = re.compile(r"\.\s*(?:equal|equals|strictEqual|is|same)\s*\(\s*[\w.$]*\b(?:exitCode|exit_code)\s*,\s*[1-9]")
OUT_NAMES = {"out", "err", "stdout", "stderr", "output"}
SUBPROCESS = {"run", "check_output", "Popen", "call", "check_call"}
HELP_FLAGS = {"--help", "-h"}
# a snapshot named for the help or usage of one command: tap's `usage access >`, jest's `help init 1`
HELP_SNAPSHOT_NAME = re.compile(r"(?i)\b(?:usage|help)[\s_-]+[\w:-]+")
ZERO_EXIT_ARGS = {"--help", "-h", "help", "--version", "-V", "version"}  # a CLI exits 0 through SystemExit on these
TXTAR_FAIL = re.compile(r"(?m)^!\s+exec\s")  # testscript: the command must fail

OPENAPI_NAME = re.compile(r"(?:^|/)(?:openapi|swagger)\.(?:json|ya?ml)$|\.openapi\.(?:json|ya?ml)$")
OPENAPI_YAML = re.compile(r"""^["']?(?:openapi|swagger)["']?\s*:\s*["']?\d""", re.MULTILINE)
OPENAPI_JSON = re.compile(r'"(?:openapi|swagger)"\s*:\s*"\d')
JSON_SCHEMA = re.compile(r'"\$schema"\s*:\s*"[^"]*json-schema\.org')
GRAPHQL_SDL = re.compile(r"^\s*(?:extend\s+)?(?:type|schema|interface|input|enum|scalar|union|directive)\b", re.MULTILINE)

MIGRATION = re.compile(r"(?:^|/)migrations/0[^/]*\.py$|(?:^|/)prisma/migrations/|(?:^|/)migrations?/\d[^/]*\.[cm]?[jt]s$"
                       r"|(?:^|/)V\d[\w.]*__[^/]*\.sql$|(?:^|/)db/migrate/[^/]+\.rb$")

OTHER_CODE = (".go", ".rs", ".java", ".kt", ".kts", ".scala", ".groovy", ".rb", ".php", ".cs", ".fs", ".swift",
              ".ex", ".exs", ".erl", ".clj", ".dart", ".c", ".cc", ".cpp", ".cxx", ".h", ".hpp", ".lua", ".sh",
              ".bash", ".bats", ".pl", ".r", ".jl", ".hs", ".ml", ".zig", ".nim")
OTHER_TEST = re.compile(r"(?:_test\.(?:go|rb|exs)|_spec\.rb|Tests?\.(?:java|kt|cs|swift|scala|groovy)|_SUITE\.erl"
                        r"|\.rs)$")  # Rust keeps tests inline, so any .rs file may hold them


# Rust CLI tests, read as text for the cli assets: a test file is a .rs under a tests/ folder or with a test attribute.
# assert_cmd (`.assert().stdout(..)`, `.failure()`), trycmd and snapbox run the binary; insta and expect_test pin text
RS_TEST_ATTR = re.compile(r"#\[\s*(?:[\w:]+::)?test\b")
RS_PROCESS = re.compile(r"\bassert_cmd\b|\bcargo_bin\b|CARGO_BIN_EXE_|\bCommand::new\(|\bsnapbox::cmd\b|\btrycmd::")
RS_PINS = re.compile(r"\b(?:insta::)?assert_(?:\w+_)?snapshot!|\bexpect_file!|\bexpect!\s*\[|\.std(?:out|err)_eq\(|\btrycmd::TestCases\b")
RS_ASSERT = re.compile(r"\.assert\(\)")
RS_SIGNALS = {
    "snapshot": lambda t: bool(RS_PINS.search(t)),
    # assert_cmd's stdout asserts, trycmd, or the built binary (`env!("CARGO_BIN_EXE_<name>")`) and an
    # `assert_eq!` on its stdout or stderr
    "cli_output": lambda t: bool(RS_ASSERT.search(t) and re.search(r"\.std(?:out|err)(?:_eq|_matches)?\(", t)
                                 or re.search(r"\btrycmd::TestCases\b", t)
                                 or re.search(r"CARGO_BIN_EXE_|\bcargo_bin\b", t)
                                 and re.search(r"\bassert_eq!\s*\([^;]*\bstd(?:out|err)\b", t)),
    "error_exit": lambda t: bool(RS_ASSERT.search(t) and re.search(r"\.(?:failure|interrupted)\(\)|\.code\(\s*[1-9]", t)
                                 or re.search(r"!\s*[\w.()]*\bstatus\b[\w.()]*\.success\(\)", t)),
    "help_snapshot": lambda t: bool(re.search(r"\"(?:--help|-h)\"", t) and RS_PINS.search(t)),
}


# Go CLI tests, read as text for the cli assets: cobra's `Execute` (in process) or `exec.Command` of the built
# binary runs the CLI; a run pins it when the test captures the output and compares it exactly (or with a golden
# file). `ParseFlags` alone runs nothing. A test that runs a process with no signal stays unscanned.
GO_PROCESS = re.compile(r"\.Execute(?:C|Context|ContextC)?\(|\bexec\.Command(?:Context)?\(|\btestscript\.Run\(")
GO_RUNS_CLI = re.compile(r"\.Execute(?:C|Context|ContextC)?\(")
GO_COMMAND = re.compile(r"\bexec\.Command(?:Context)?\(")
GO_BUILDS = re.compile(r'"go",\s*"build"|\bgexec\.Build\(|\bexec\.Command(?:Context)?\(\s*(?:\w+,\s*)?os\.Args\[0\]')
GO_CAPTURE = re.compile(r"\.Set(?:Out|Output|Err)\(|\.(?:Combined)?Output\(\)|\.Std(?:out|err)\s*=")
# An exact compare of the captured output (`buf.String()`, `string(out)`), not of another
# value in the same file (`assert.Equal(t, "x", cmd.Use)` beside `assert.Contains(t, buf.String(), ...)`)
GO_COMPARE = re.compile(r"(?:\.String\(\)|\bstring\(\w+\))\s*[!=]=|[!=]=\s*(?:string\(\w+\)|[\w.]+\.String\(\))"
                        r"|\b(?:(?:assert|require)\.Equal\w*|cmp\.Diff)\([^\n]*(?:\.String\(\)|\bstring\(\w+\)"
                        r"|\b(?:out|stdout|stderr|output|got)\b)|\bgoldie\b|\bautogold\b|\bsnaps\.Match")
GO_GOLDEN = re.compile(r"\bgoldie\b|\bautogold\b|\bsnaps\.Match|\bcupaloy\b|\.golden\b")


def _go_runs(t: str) -> bool:
    return bool(GO_RUNS_CLI.search(t) or GO_BUILDS.search(t) and GO_COMMAND.search(t))


# An exit value compared in a test: a name holding Code or Exit (`code != st.wantCode`), an HTTP status aside
GO_EXIT_NAME = r"\w*(?:[Cc]ode|[Ee]xit)\w*"
GO_EXIT_COMPARE = (re.compile(rf"\b({GO_EXIT_NAME})\s*[!=]="), re.compile(rf"[!=]=\s*(?:\w+\.)*({GO_EXIT_NAME})\b"))


def _go_exit_names(t: str) -> set[str]:
    return {n for r in GO_EXIT_COMPARE for n in r.findall(t) if "status" not in n.lower()}


def _go_error_exit(t: str) -> bool:
    """`ExitCode() != 1`, or a keyed table row setting a compared exit field to a non-zero code (`wantCode: 2`
    beside `code != tt.wantCode`). A positional row (`{"bad", nil, 2}`) is not read: the file stays unscanned."""
    if re.search(r"\bExitCode\(\)\s*[!=]=\s*[1-9]", t):
        return True
    compared = _go_exit_names(t)
    return any(m[1] in compared for m in re.finditer(rf"\b({GO_EXIT_NAME})\s*:\s*[1-9]\d?\b(?!\.)", t))


GO_SIGNALS = {
    "snapshot": lambda t: False,  # ponytail: a golden library alone is no CLI run; cli_output reads the runs
    "cli_output": lambda t: _go_runs(t) and bool(GO_CAPTURE.search(t) and GO_COMPARE.search(t)),
    "error_exit": _go_error_exit,
    "help_snapshot": lambda t: bool(re.search(r'"(?:--help|-h)"', t) and _go_runs(t) and GO_GOLDEN.search(t)),
}


@cache
def _rs_test(repo: Path, f: str) -> bool:
    return f.endswith(".rs") and ("tests" in f.split("/")[:-1] or bool(RS_TEST_ATTR.search(_read(repo, f))))


def _go_test(repo: Path, f: str) -> bool:
    return f.endswith("_test.go")


# per language read as text: (is a test file, runs a process, the cli signals)
TEXT_TESTS = {".rs": (_rs_test, RS_PROCESS, RS_SIGNALS), ".go": (_go_test, GO_PROCESS, GO_SIGNALS)}

# trycmd case files, named by a Rust test's `TestCases::new().case("tests/cmd/*.toml")` (relative to the crate).
# A `--help` case with stored stdout (a non-empty sibling .stdout, or `stdout =`) is a help snapshot; a non-zero
# `status.code` (or `status = "failed"`, or a `.fail(glob)` case) is an error case. A .trycmd file: `$ kitty --help`
# followed by output, `? 2` or `? failed`.
TRYCMD_GLOB = re.compile(r"""\.\s*(case|pass|fail)\(\s*"([^"]+)"\s*\)""")
TRYCMD_ARGS = re.compile(r"""(?ms)^\s*args\s*=\s*(\[.*?\]|"[^"\n]*"|'[^'\n]*')""")
TRYCMD_STATUS = re.compile(r'(?m)^\s*status(?:\.code\s*=\s*[1-9]|\s*=\s*(?:"failed"|\{[^}\n]*\bcode\s*=\s*[1-9]))')
TRYCMD_HELP_RUN = re.compile(r"(?m)^\$ [^\n]*?(?<!\S)(?:--help|-h)(?!\S)[^\n]*\n(?![$?\n])")


def _trycmd_cases(repo: Path, files: list[str]) -> dict[str, bool]:
    """{case file: its glob expects failure} for the .toml and .trycmd files a trycmd test names."""
    globs = [g for f in files if f.endswith(".rs") and "TestCases" in (t := _read(repo, f)) and _rs_test(repo, f)
             for g in TRYCMD_GLOB.findall(t)]
    out: dict[str, bool] = {}
    for kind, g in globs:
        for f in files:
            if f.endswith((".toml", ".trycmd")) and (fnmatchcase(f, g) or fnmatchcase(f, "*/" + g)):
                out[f] = out.get(f, False) or kind == "fail"
    return out


def _trycmd_help(repo: Path, f: str, have: set) -> bool:
    t = _read(repo, f)
    if f.endswith(".trycmd"):
        return bool(TRYCMD_HELP_RUN.search(t))
    m = TRYCMD_ARGS.search(t)
    stdout = f[:-len(".toml")] + ".stdout"
    stored = re.search(r"(?m)^\s*stdout\s*=", t) or stdout in have and _read(repo, stdout, 64).strip()
    return bool(m and set(re.findall(r"""[^\s"'\[\],]+""", m[1])) & HELP_FLAGS and stored)


def _trycmd_error(repo: Path, f: str) -> bool:
    t = _read(repo, f)
    return bool(re.search(r"(?m)^\? (?:failed|[1-9]\d*)\s*$", t) if f.endswith(".trycmd") else TRYCMD_STATUS.search(t))


def _test_file(path: str) -> bool:
    from slopdr.findings import (
        test_file,  # lazy: findings imports adapters, which will import this module
    )
    return test_file(path)


def _read(repo: Path, rel: str, size: int = 2_000_000) -> str:
    try:
        with open(repo / rel, encoding="utf-8", errors="replace") as fh:
            return fh.read(size)
    except OSError:
        return ""


# --- Python: facts from the syntax tree, or from lines when the file does not parse

def _dotted(node) -> str:
    if isinstance(node, ast.Call):
        node = node.func
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return ""


def _exit_value(x) -> bool:
    """x reads an exit code: `r.exit_code`, `proc.returncode`, `rc`, `excinfo.value.code`, `cm.exception.code`."""
    d = _dotted(x)
    return d.rsplit(".", 1)[-1] in EXIT_NAMES or d.endswith((".value.code", ".exception.code"))


def _nonzero_exit(a, b, op, ran=lambda node: False) -> bool:
    """`a op b` compares an exit code (or what a CLI invocation returns, `run_pipx_cli([...])`) with a non-zero
    value (or != 0)."""
    for x, y in ((a, b), (b, a)):
        if not ((_exit_value(x) or ran(x)) and isinstance(y, ast.Constant) and type(y.value) is int):
            continue
        if (isinstance(op, ast.NotEq) and y.value == 0) or (isinstance(op, ast.Eq) and y.value != 0) \
                or (isinstance(op, ast.Gt) and y.value == 0):
            return True
    return False


def _invokes(node) -> bool:
    """A call that runs a CLI: `main([...])`, a harness (`run_cli(...)`, `run_pipx_cli([...])`), CliRunner's
    `invoke`, or a subprocess (`subprocess.run([...])`, `cmd_output(...)`) given an argument list or string."""
    if not isinstance(node, ast.Call):
        return False
    f = _dotted(node).rsplit(".", 1)[-1] or (node.func.attr if isinstance(node.func, ast.Attribute) else "")
    listed = any(isinstance(a, (ast.List, ast.Tuple)) for a in node.args)
    return (f == "main" and listed or f == "invoke" or bool(re.fullmatch(r"run_\w*cli\w*|\w*_cli", f))
            or (f in SUBPROCESS or f.startswith("cmd_output")) and bool(node.args))


def _output(node) -> bool:
    """node reads captured output: `out`, `proc.stdout`, `capsys.readouterr().out`, `result.output`."""
    if isinstance(node, ast.Call):  # `json.loads(r.stdout)`, `r.stdout.strip()`
        return isinstance(node.func, ast.Attribute) and _output(node.func.value) or len(node.args) == 1 and _output(
            node.args[0])
    name = node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else ""
    return name in OUT_NAMES


def _pins_output(a, b) -> bool:
    """`a == b` pins captured output to a value (not None or a bool)."""
    return any(_output(x) and not (isinstance(y, ast.Constant) and (y.value is None or isinstance(y.value, bool)))
               for x, y in ((a, b), (b, a)))


def _asks_help(call: ast.Call) -> bool:
    """The call passes `--help` or `-h` (also inside an argument list), or an argument list `["help", <command>]`."""
    for a in call.args:
        items = a.elts if isinstance(a, (ast.List, ast.Tuple)) else [a]
        if any(isinstance(x, ast.Constant) and x.value in HELP_FLAGS for x in items):
            return True
        if len(items) > 1 and isinstance(items[0], ast.Constant) and items[0].value == "help":
            return True
    return False


def _asks_version(call: ast.Call) -> bool:
    """The call passes `--version`, `-V` or `version`, whose output is the
    version string, not the output of a command the CLI runs."""
    return any(isinstance(x, ast.Constant) and x.value in ("--version", "-V", "version")
               for a in call.args for x in ast.walk(a))


def _helps(nodes) -> bool:
    return any(isinstance(n, ast.Constant) and n.value in ZERO_EXIT_ARGS for top in nodes for n in ast.walk(top))


def _preorder(tree) -> tuple[list, list[int]]:
    """Every node of the tree (the nodes ast.walk yields, in depth-first order) and, for each, the index past its
    subtree: nodes[i:end[i]] is what ast.walk(nodes[i]) yields. One pass instead of a walk per question."""
    nodes, end, stack = [], [], [(tree, -1)]
    while stack:
        node, done = stack.pop()
        if node is None:  # every node below `done` is listed
            end[done] = len(nodes)
            continue
        end.append(0)
        stack.append((None, len(nodes)))
        nodes.append(node)
        kids = []  # ast.iter_child_nodes, inline: it is most of the cost
        for name in node._fields:
            v = getattr(node, name, None)
            if isinstance(v, ast.AST):
                kids.append(v)
            elif isinstance(v, list):
                kids += [x for x in v if isinstance(x, ast.AST)]
        stack.extend((c, -1) for c in reversed(kids))
    return nodes, end


def _py_facts(text: str) -> tuple:
    """(modules imported, names imported or called, decorators, test parameters, asserts a non-zero exit, runs the
    CLI and pins its output in one test, names a help option)."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return _py_line_facts(text)
    mods, names, decos, params, exits, pinned = set(), set(), set(), set(), False, False
    nodes, end = _preorder(tree)
    # the help of a command the test defines itself (a throwaway click command) is not the CLI's
    defined = {n.name for n in nodes if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}

    def asks(n) -> bool:
        return isinstance(n, ast.Call) and _asks_help(n) and not (
            n.args and isinstance(n.args[0], ast.Name) and n.args[0].id in defined)
    helps = any(asks(n) for n in nodes)
    help_pinned = False  # one test asks for help and pins the output exactly
    # a name bound to a CLI invocation reads what it returns: `result = main([...])`, then `assertEqual(result, 1)`
    # ponytail: per file, not per scope, so a name rebound to something else later still counts
    bound = {t.id for n in nodes if isinstance(n, ast.Assign) and _invokes(n.value)
             for t in n.targets if isinstance(t, ast.Name)}

    def ran(n) -> bool:
        return _invokes(n) or isinstance(n, ast.Name) and n.id in bound
    # A helper of the file that runs the CLI (`self._run(...)`) runs it where a test calls it
    helpers = {n.name for i, n in enumerate(nodes) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
               and not n.name.startswith("test") and any(_invokes(m) for m in nodes[i + 1:end[i]])}

    def runs(n) -> bool:
        return _invokes(n) or isinstance(n, ast.Call) and _dotted(n).rsplit(".", 1)[-1] in helpers
    for i, node in enumerate(nodes):
        if isinstance(node, ast.Import):
            mods |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.add(node.module)
            names |= {f"{node.module}.{a.name}" for a in node.names}
        elif isinstance(node, ast.Call):
            names.add(_dotted(node))
            f = _dotted(node).rsplit(".", 1)[-1]
            # pytest.raises(SystemExit, main, [...]): a non-zero exit unless it runs --help or --version (exit 0)
            if f in RAISES and len(node.args) > 1 and _dotted(node.args[0]) == "SystemExit":
                exits |= not _helps(node.args[1:])
            exits |= any(k.arg and EXIT_KEYWORD.search(k.arg) and isinstance(k.value, ast.Constant)
                         and type(k.value.value) is int and k.value.value != 0 for k in node.keywords)
            if f in ("assertEqual", "assertNotEqual") and len(node.args) >= 2:
                exits |= _nonzero_exit(*node.args[:2], ast.Eq() if f == "assertEqual" else ast.NotEq(), ran)
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            # `with pytest.raises(SystemExit): main([...])` (or unittest's `self.assertRaises`), the same way
            if any(isinstance(c := i.context_expr, ast.Call) and _dotted(c).rsplit(".", 1)[-1] in RAISES
                   and c.args and _dotted(c.args[0]) == "SystemExit" for i in node.items):
                exits |= not _helps(node.body)
        elif isinstance(node, ast.Compare) and len(node.ops) == 1:
            exits |= _nonzero_exit(node.left, node.comparators[0], node.ops[0], ran)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            decos |= {_dotted(d) for d in node.decorator_list}
            if node.name.startswith("test"):
                params |= {a.arg for a in node.args.args}
                inner = nodes[i:end[i]]
                here = any(runs(n) and not _asks_version(n) for n in inner) and any(
                    isinstance(n, ast.Compare) and len(n.ops) == 1 and isinstance(n.ops[0], ast.Eq)
                    and _pins_output(n.left, n.comparators[0])
                    or isinstance(n, ast.Call) and _dotted(n).rsplit(".", 1)[-1] == "assertEqual"
                    and len(n.args) >= 2 and _pins_output(*n.args[:2]) for n in inner)
                pinned |= here
                help_pinned |= here and any(asks(n) for n in inner)
    return mods, names, decos, params, exits, pinned, helps, help_pinned


def _py_line_facts(text: str) -> tuple:
    # ponytail: a file that does not parse (Python 2) is read by lines, comments dropped; strings still count here
    code = re.sub(r"#.*", "", text)
    mods, names = set(), set(re.findall(r"([A-Za-z_][\w.]*)\s*\(", code))
    for m in re.finditer(r"^\s*import\s+([\w., ]+)", code, re.MULTILINE):
        mods |= {p.split()[0] for p in m[1].split(",") if p.strip()}
    for m in re.finditer(r"^\s*from\s+([\w.]+)\s+import\s+\(?([\w, ]+)", code, re.MULTILINE):
        mods.add(m[1])
        names |= {f"{m[1]}.{p.split()[0]}" for p in m[2].split(",") if p.strip()}
    decos = set(re.findall(r"^\s*@([\w.]+)", code, re.MULTILINE))
    params = {p.strip().split("=")[0].strip() for args in re.findall(r"def\s+test\w*\s*\(([^)]*)", code)
              for p in args.split(",")}
    exits = bool(re.search(r"\b(?:exit_code|returncode)\s*(?:!=\s*0\b|==\s*[1-9])", code))
    return mods, names, decos, params, exits, False, False, False


def _imports(mods: set, wanted: set) -> bool:
    return any(m == w or m.startswith(w + ".") for m in mods for w in wanted)


def _py_signal(asset: str, facts, fixtures: set = frozenset()) -> bool:
    mods, names, decos, params, exits, pinned, helps, help_pinned = facts
    if asset == "cli_output":
        return pinned
    if asset == "help_snapshot":  # stored text: a snapshot library or fixture, or a test pinning its help output
        return help_pinned or helps and (_imports(mods, SNAPSHOT[0]) or bool(params & fixtures))
    if asset == "contract_tests":
        return _imports(mods, CONTRACT_TESTS[0]) or bool(names & CONTRACT_TESTS[1])
    if asset == "snapshot":
        return _imports(mods, SNAPSHOT[0]) or bool(names & SNAPSHOT[1]) or bool(params & fixtures)
    if asset == "property_tests":
        return _imports(mods, {"hypothesis"}) and any(d == "given" or d.endswith(".given") for d in decos)
    return asset == "error_exit" and exits


# --- JavaScript and TypeScript: comments dropped, strings set aside, so neither can hold a signal

JS_TOKEN = re.compile(r"""//[^\n]*|/\*.*?\*/|("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`)""", re.DOTALL)


def _js_facts(text: str) -> tuple[set, set, bool]:
    """(modules imported or required, methods called, asserts a non-zero exit), comments and strings aside."""
    strings: list[str] = []

    def keep(m):
        if not m[1]:
            return " "
        strings.append(m[1][1:-1])
        return f"\0{len(strings) - 1}\0"
    code = JS_TOKEN.sub(keep, text)
    mods = {strings[int(i)] for i in re.findall(r"(?:\bfrom|\bimport|\brequire\s*\(|\bimport\s*\()\s*\0(\d+)\0", code)}
    calls = set(re.findall(r"\.\s*([A-Za-z_$][\w$]*)\s*\(", code))
    calls |= {f"{o}.{m}" for o, m in re.findall(r"\b([A-Za-z_$][\w$]*)\.([A-Za-z_$][\w$]*)\s*\(", code)}
    # `--help` or `-h` as a call argument (or in an argument array), or an array `['help', <command>]`
    helps = any(strings[int(i)] in HELP_FLAGS for i in re.findall(r"[(,\[]\s*\0(\d+)\0", code)) or any(
        strings[int(i)] == "help" for i in re.findall(r"\[\s*\0(\d+)\0\s*,", code))
    return mods, calls, bool(JS_EXIT.search(code) or JS_EXIT_CALL.search(code)), helps


def _js_signal(asset: str, facts) -> bool:
    mods, calls, exits, helps = facts
    if asset == "help_snapshot":
        return helps and bool(calls & SNAPSHOT[3])

    def imports(wanted):
        return any(m == w or m.startswith(w + "/") for m in mods for w in wanted)
    if asset == "contract_tests":
        return imports(CONTRACT_TESTS[2])
    if asset == "snapshot":
        return bool(calls & SNAPSHOT[3])
    if asset == "property_tests":  # ponytail: fast-check bound as `fc`, its documented name
        return any(m.startswith("@fast-check/") for m in mods) or (
            imports({"fast-check"}) and bool(calls & {"fc.assert", "fc.property"}))
    return asset == "error_exit" and exits


# --- file-name and file-head signals

def _openapi(repo: Path, f: str) -> bool:
    if OPENAPI_NAME.search(f):
        return True
    if f.endswith((".yaml", ".yml")):
        return bool(OPENAPI_YAML.search(_read(repo, f, 65536)))
    # ponytail: the key is looked for in the first 4 KB of a JSON file, not checked to be top level
    return f.endswith(".json") and bool(OPENAPI_JSON.search(_read(repo, f, 4096)))


def _contract(repo: Path, f: str) -> bool:
    if f.endswith((".proto", ".schema.json")):
        return True
    if f.endswith((".graphql", ".graphqls", ".gql")):  # a schema, not a file of queries
        return bool(GRAPHQL_SDL.search(re.sub(r"#.*", "", _read(repo, f))))
    # a JSON Schema document names the json-schema.org dialect; a config file's `$schema` names its own schema
    return f.endswith(".json") and bool(JSON_SCHEMA.search(_read(repo, f, 4096)))


SQL_MIGRATION = re.compile(r"(?:^|/)migrations?/(?:[^/]+/)*[^/]+\.sql$")
TYPEORM = re.compile(r"\bimplements\s+MigrationInterface\b")
UP_DOWN = re.compile(r"\bup\s*\((?s:.*)\bdown\s*\(")


def _code_migration(repo: Path, f: str) -> bool:
    """A JS/TS migration: a TypeORM MigrationInterface class in a folder whose name holds "migration"
    (`legacy-typeorm-migrations-*/`), or, in a `migrations/` folder, a file defining up() and down()."""
    if not f.endswith(JS) or not re.search(r"(?i)migration", posixpath.dirname(f)) or _test_file(f):
        return False
    text = _read(repo, f, 65536)
    return bool(TYPEORM.search(text)) or bool(re.search(r"(?:^|/)migrations/", f) and UP_DOWN.search(text))


def _migrations(repo: Path, owned: list[str]) -> list[str]:
    out = [f for f in owned if MIGRATION.search(f) or SQL_MIGRATION.search(f) or _code_migration(repo, f)]
    have = set(owned)
    out += [f for f in owned if f.endswith(".up.sql") and f[:-len(".up.sql")] + ".down.sql" in have]
    inis = [f for f in owned if posixpath.basename(f) == "alembic.ini"]
    versions = [f for f in owned if re.search(r"(?:^|/)versions/[^/]+\.py$", f)]
    if inis and versions:
        out += inis + versions
    for cfg in owned:
        if re.fullmatch(r"drizzle\.config\.(?:[cm]?[jt]s|json)", posixpath.basename(cfg)):
            m = re.search(r"""\bout["']?\s*:\s*["']([^"']+)["']""", _read(repo, cfg))
            folder = posixpath.normpath(posixpath.join(posixpath.dirname(cfg), m[1] if m else "drizzle"))
            out += [f for f in owned if f.startswith(folder + "/") and f.endswith(".sql")]
    return out


NAMED = {"openapi": _openapi, "contract": _contract,
         "data_schema": lambda repo, f: f.endswith((".prisma", ".avsc")),
         "snapshot": lambda repo, f: bool(SNAPSHOT_NAME.search(f)),
         "error_exit": lambda repo, f: f.endswith(".txtar") and bool(TXTAR_FAIL.search(_read(repo, f)))}
IN_TESTS = {"contract_tests", "snapshot", "property_tests", "error_exit", "cli_output", "help_snapshot"}
ASSETS = ("openapi", "contract", "data_schema", "contract_tests", "snapshot", "property_tests", "migrations",
          "error_exit", "cli_output", "help_snapshot")


@cache  # each check asks of the same test files: read and parse each once
def _facts(repo: Path, rel: str) -> tuple:
    return (_py_facts if rel.endswith(PY) else _js_facts)(_read(repo, rel))


@cache
def _declared_libs(repo: Path, d: str) -> frozenset:
    # ponytail: a name match in the manifest's text, comments dropped; parse TOML/INI if a name in prose misleads
    found = set()
    for pattern in PY_MANIFESTS:
        for m in sorted((repo / d).glob(pattern)):
            text = re.sub(r"#.*", "", _read(repo, m.relative_to(repo).as_posix()))
            found |= {re.sub(r"[-_.]", "-", x.lower()) for x in FIXTURE_LIB.findall(text)}
    return frozenset(found)


def _fixtures(repo: Path, rel: str) -> set:
    """The snapshot fixtures a test file's parameters may count as: those whose library a Python manifest in the
    test's folder or a folder above it declares."""
    dirs = [posixpath.dirname(rel)]
    while dirs[-1]:
        dirs.append(posixpath.dirname(dirs[-1]))
    return {fx for d in dirs for lib in _declared_libs(repo, d) for fx in FIXTURE_LIBS[lib]}


# What a test file's text must hold for the asset's signal: (Python, JS/TS). Python: groups of identifiers, one
# group per module or dotted name _py_signal looks for, each segment of it (`jsonschema.validate`: both words), or
# None: not filtered; JS: the module strings or the call and exit-code names _js_signal looks for, each spelled out
# in the text (cli_output: none, a JS file never signals it). A file holding none cannot signal, so it is not parsed.
NEEDS = {"property_tests": ([{"hypothesis"}], {"fast-check"}),
         "contract_tests": ([{m} for m in sorted(CONTRACT_TESTS[0])]
                            + [set(n.split(".")) for n in sorted(CONTRACT_TESTS[1])], CONTRACT_TESTS[2]),
         "snapshot": (None, SNAPSHOT[3]), "help_snapshot": (None, SNAPSHOT[3]),
         "error_exit": (None, {"exitCode", "exit_code"}), "cli_output": (None, set())}


@cache
def _word(name: str) -> re.Pattern:
    # ponytail: ASCII edges, looser than an identifier's (a name after a digit or a non-ASCII letter still counts)
    return re.compile(r"(?<![A-Za-z_])" + re.escape(name) + r"(?![A-Za-z0-9_])")


@cache  # asked of the repo's every test file, by more than one scan
def _may_signal(repo: Path, f: str, asset: str) -> bool:
    """The text _facts reads spells out what NEEDS lists for the asset. A JS module is a string, read as written;
    a Python name is a whole word (an identifier), which the parser normalizes (NFKC): non-ASCII text is
    searched normalized too."""
    py, js = NEEDS[asset]
    if f.endswith(PY) and py is None:
        return True
    text = _read(repo, f)
    if not f.endswith(PY):
        return any(n in text for n in js)
    # a parsed identifier stands between ASCII characters that are no part of one, before and after normalizing;
    # a file that does not parse is read by lines from the text as written (_py_line_facts)
    return any(all(n in t and _word(n).search(t) for n in group) for t in (
        [text] if text.isascii() else [text, unicodedata.normalize("NFKC", text)]) for group in py)


def scan(repo: Path, owned: list[str], asset: str) -> list[str]:
    if asset not in ASSETS:
        raise KeyError(asset)
    files = [f for f in owned if posixpath.basename(f) not in LOCKFILES and not f.endswith(".lock")]
    if asset == "migrations":
        return sorted(set(_migrations(repo, files)))
    out = [f for f in files if asset in NAMED and NAMED[asset](repo, f)]
    if asset == "help_snapshot":  # a snapshot test whose snapshots are named per command's help or usage
        have = set(files)
        out += [f for f in scan(repo, files, "snapshot") if _test_file(f) and _help_named(repo, f, have)]
    if asset in IN_TESTS:
        for f in files:
            if f in out or not _test_file(f) or not f.endswith(PY + JS):
                continue
            if asset in NEEDS and not _may_signal(repo, f, asset):
                continue
            if (_py_signal(asset, _facts(repo, f), _fixtures(repo, f)) if f.endswith(PY)
                    else _js_signal(asset, _facts(repo, f))):
                out.append(f)
    if asset in RS_SIGNALS:
        for ext, (is_test, _, signals) in TEXT_TESTS.items():
            out += [f for f in files if f not in out and f.endswith(ext) and is_test(repo, f)
                    and signals[asset](_read(repo, f))]
        cases, have = _trycmd_cases(repo, files), set(files)
        if asset == "help_snapshot":
            out += [f for f in cases if f not in out and _trycmd_help(repo, f, have)]
        elif asset == "error_exit":
            out += [f for f, failing in cases.items() if f not in out and (failing or _trycmd_error(repo, f))]
    return sorted(out)


STRING = re.compile(r"""(["'`])((?:\\.|(?!\1)[^\\\n])*)\1""")
# a schema the test takes from the app itself (schemathesis), or a pact: the component's own contract by construction
APP_SCHEMA = (".from_asgi", ".from_wsgi", ".from_app", ".from_fixture", ".from_pytest_fixture")
PACT = ({"pact"}, {"@pact-foundation/pact"})


def names_file(repo: Path, rel: str, paths: list[str]) -> bool:
    """A string in the file names one of paths: the path itself, or a string ending in its file name
    (`"schema.yml"`, `"../contrib/openapi.json"`); a longer name that only ends the same way does not count."""
    names = {posixpath.basename(p) for p in paths} | set(paths)
    for m in STRING.finditer(_read(repo, rel)):
        v = m[2].replace("\\", "/")
        if v in names or any(v.endswith("/" + n) for n in names):
            return True
    return False


def validates_contract(repo: Path, rel: str, contracts: list[str]) -> bool:
    """A contract test (scan's "contract_tests") validates against one of these contracts: it names the contract
    file, takes its schema from the app (schemathesis' from_asgi, from_wsgi, from_app, from_fixture), or is a
    pact. A validator called with some other schema (SCIM tests against the RFC's schemas) does not."""
    if rel.endswith(PY):
        mods, names, *_ = _facts(repo, rel)
        if _imports(mods, PACT[0]) or any(n.endswith(APP_SCHEMA) for n in names):
            return True
    elif _js_signal("contract_tests", _facts(repo, rel)) and any(
            m == w or m.startswith(w + "/") for m in _facts(repo, rel)[0] for w in PACT[1]):
        return True
    return names_file(repo, rel, contracts)


def imports_owned(repo: Path, rel: str, owned: list[str]) -> bool:
    """A test file imports one of the owned files: a Python module whose path ends an owned file's (`shop.order.models`
    for shop/order/models.py, or a package's __init__.py), or a relative JS/TS import that resolves to one."""
    if rel.endswith(PY):
        mods, names, *_ = _facts(repo, rel)
        tails = {"/" + m.replace(".", "/") + ext for m in mods | names for ext in (".py", "/__init__.py")}
        return any(("/" + f).endswith(t) for f in owned if f.endswith(".py") for t in tails)
    have = set(owned)
    for m in _facts(repo, rel)[0]:
        if m.startswith("."):
            base = posixpath.normpath(posixpath.join(posixpath.dirname(rel), m))
            if base in have or any(base + ext in have for ext in JS) or any(
                    f"{base}/index{ext}" in have for ext in JS):
                return True
    return False


def _help_named(repo: Path, rel: str, have: set) -> bool:
    """At least two snapshots of the test are named for one command's help or usage: entries of its tap or jest
    snapshot file (`tap-snapshots/<test>.test.cjs`, `__snapshots__/<name>.snap`), or files in a folder named after
    a Python test (pytest-regressions' `<test file stem>/`)."""
    d, base = posixpath.split(rel)
    stem = base.rsplit(".", 1)[0]
    names: set[str] = set()
    for snap in (f"tap-snapshots/{rel}.test.cjs", posixpath.join(d, "__snapshots__", base + ".snap")):
        if snap in have:
            names |= {n for n in re.findall(r"exports\[`([^`]*)`\]", _read(repo, snap)) if HELP_SNAPSHOT_NAME.search(n)}
    if rel.endswith(PY):
        folder = posixpath.join(d, stem) + "/"
        names |= {f for f in have if f.startswith(folder) and re.search(r"(?i)help|usage", posixpath.basename(f))}
    return len(names) > 1


def unscanned(owned: list[str], repo: Path | None = None, asset: str | None = None) -> list[str]:
    """With `repo` and a cli asset the scan reads Rust for, a .rs file is unscanned only when it is a test that runs
    a process (it may pin the CLI some other way); one that is no test, or runs nothing, was read."""
    rs = asset in RS_SIGNALS and repo is not None

    def read(f: str) -> bool:
        ext = posixpath.splitext(f)[1]
        if not rs or ext not in TEXT_TESTS:
            return False
        is_test, process, _ = TEXT_TESTS[ext]
        # a Go test comparing an exit value the scan could not tie to a non-zero code may still assert one
        return not (is_test(repo, f) and (process.search(_read(repo, f)) or asset == "error_exit" and ext == ".go"
                                          and _go_exit_names(_read(repo, f))))
    return [f for f in owned if f.endswith(OTHER_CODE) and (_test_file(f) or OTHER_TEST.search(f)) and not read(f)]


def result(repo: Path, owned: list[str], asset: str, declared: list[str] | None = None,
           listed: list[str] | None = None) -> tuple[str, list[str]]:
    if declared:
        have = set(owned if listed is None else listed)
        norm = [posixpath.normpath(p.strip("/")) for p in declared]
        missing = [d for d, p in zip(declared, norm, strict=True)
                   if p not in have and not any(f.startswith(p + "/") for f in have)]
        return ("fail", missing) if missing else ("pass", list(declared))
    found = scan(repo, owned, asset)
    if found:
        return "pass", found
    rest = unscanned(owned, repo, asset)
    return ("unknown", rest) if rest else ("fail", [])


# --- the contract reader

FLOW = object()  # a flow-style value (`{...}` or `[...]`), which the line reader does not open
METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")
YAML_KEY = re.compile(r"""(?:'((?:[^']|'')*)'|"((?:[^"\\]|\\.)*)"|([^\s'"#\-?][^:]*?|-[^\s:][^:]*?))\s*:(?:\s+(.*))?$""")


class Unreadable(Exception):
    pass


def _uncomment(line: str) -> str:
    quote = None
    for i, c in enumerate(line):
        if quote:
            quote = None if c == quote else quote
        elif c in "'\"" and (i == 0 or line[i - 1] in " :-[{,"):
            quote = c
        elif c == "#" and (i == 0 or line[i - 1] in " \t"):
            return line[:i].rstrip()
    return line.rstrip()


def _unquote(v: str) -> str:
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
        return v[1:-1].replace("''", "'") if v[0] == "'" else v[1:-1]
    return v


def _block_yaml(text: str) -> dict:
    """The block mappings of a YAML document: key -> dict, scalar string, or FLOW. Sequences, block scalars and
    continuation lines are skipped. An anchor, alias or merge key raises Unreadable."""
    root: dict = {}
    stack = [(-1, root)]
    skip = None  # skip lines indented deeper than this
    for raw in text.splitlines():
        line = _uncomment(raw)
        body = line.strip()
        if not body or body in ("---", "..."):
            continue
        ind = len(line) - len(line.lstrip(" "))
        if skip is not None and ind > skip:
            continue
        skip = None
        if body == "-" or body.startswith("- "):
            if body[1:].lstrip()[:1] in ("&", "*"):
                raise Unreadable("anchor")
            skip = ind
            continue
        m = YAML_KEY.fullmatch(body)
        while stack[-1][0] >= ind:
            stack.pop()
        if not m:
            skip = ind
            continue
        key = m[1].replace("''", "'") if m[1] is not None else m[2] if m[2] is not None else m[3]
        value = (m[4] or "").strip()
        if key == "<<" or value[:1] in ("&", "*"):
            raise Unreadable("anchor")
        parent = stack[-1][1]
        if not value:
            parent[key] = child = {}
            stack.append((ind, child))
            continue
        parent[key] = FLOW if value[0] in "{[" else _unquote(value)
        skip = ind
    return root


def _refs(node) -> None:
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and not ref.startswith("#"):
            raise Unreadable("external $ref")
        for v in node.values():
            _refs(v)
    elif isinstance(node, list):
        for v in node:
            _refs(v)


def _open(doc: dict, node, depth: int = 0) -> dict:
    """node as a mapping, its internal `$ref` followed."""
    if isinstance(node, dict) and isinstance(node.get("$ref"), str):
        target = doc
        for part in node["$ref"][2:].split("/") if node["$ref"] != "#" else []:
            part = part.replace("~1", "/").replace("~0", "~")
            if not isinstance(target, dict) or part not in target or depth > 20:
                raise Unreadable("dangling $ref")
            target = target[part]
        return _open(doc, target, depth + 1)
    if not isinstance(node, dict):
        raise Unreadable("not a mapping")
    return node


def _has_schema(resp: dict) -> bool:
    content = resp.get("content")
    return "schema" in resp or (isinstance(content, dict) and any(
        isinstance(media, dict) and "schema" in media for media in content.values()))


def _operations(doc) -> list[dict]:
    if not isinstance(doc, dict) or not ({"openapi", "swagger"} & doc.keys()):
        raise Unreadable("not an OpenAPI document")
    _refs(doc)
    if "paths" not in doc:
        return []
    out = []
    for path, item in _open(doc, doc["paths"]).items():
        item = _open(doc, item)
        for method in (m for m in item if m in METHODS):
            op = _open(doc, item[method])
            responses = _open(doc, op["responses"]) if "responses" in op else {}
            success = error = False
            for status, resp in responses.items():
                code = str(status).upper()
                resp = _open(doc, resp)
                if code.startswith("2"):
                    success |= _has_schema(resp) or code in ("204", "205") or method == "head"
                error |= code[:1] in ("4", "5") or code == "DEFAULT"
            out.append({"operation": f"{method.upper()} {path}", "success": success, "error": error})
    return out


def read_contract(repo: Path, rel: str) -> list[dict] | None:
    text = _read(repo, rel, 50_000_000)
    try:
        if rel.endswith(".json"):
            return _operations(json.loads(text))
        if rel.endswith((".yaml", ".yml")):
            return _operations(_block_yaml(text))
    except (Unreadable, ValueError, RecursionError):
        return None
    return None
