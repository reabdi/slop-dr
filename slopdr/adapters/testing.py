"""Test runners' scope: which test files a test command runs, and whether it runs any."""
import fnmatch
import itertools
import json
import posixpath
import re
from functools import cache
from pathlib import Path

from slopdr.adapters.ci_files import _wf_name, workflows
from slopdr.adapters.core import ancestors, in_dir
from slopdr.adapters.follow import _expr_project, _pm_filters
from slopdr.adapters.github import BENCH_FLAG, github_glob
from slopdr.adapters.packages import (
    _members,
    _package_json,
    _package_scripts,
    _pkg,
    _selected_members,
)
from slopdr.adapters.reach import (
    _PYTEST_VALUED,
    JS,
    NOT_TARGETS,
    TEST_RUNNERS,
    _more,
    _under,
    _view_targets,
    command_reaches,
)
from slopdr.adapters.scripts import (
    _listed,
    _read_through,
    _repo_of,
    _resolve,
    _script,
    known_dir,
    script_path,
    tracked,
    unread_dir,
)
from slopdr.adapters.shell import (
    BIN_RUNNERS,
    PACKAGE_MANAGERS,
    PUSH_OR_PR,
    ran,
    runs_token,
    segments,
    split_commands,
    tool_at,
)

# JavaScript/TypeScript test files, by name: they sit next to the code or in the package's own test folder. ponytail:
# Python is not judged, its tests often live in a tree outside the package (`src/pkg` with `tests/`), and Rust's
# and others' sit inline
JS_TEST_FILE = re.compile(r"\.(?:test|spec|e2e|cy|test-d)\.[cm]?[jt]sx?$|(?:^|/)(?:__tests__|tests?|e2e|specs?)/"
                          r"|(?:^|[/.])tests\.[cm]?[jt]sx?$")  # `a.tests.ts`, a bare `tests.ts`
JS_BENCH_FILE = re.compile(r"\.bench\.[cm]?[jt]sx?$")


# A runner whose tests are always files of their own reaches a component only when it has some: `go test` does not
# test a Python component through one stray .go file. ponytail: Go only; Rust and Python tests can sit
# inline or outside the component, JavaScript is judged by test_files
RUNNER_TESTS = {"go test": re.compile(r"_test\.go$"), "richgo test": re.compile(r"_test\.go$")}


def test_files(owned: list[str]) -> bool | None:
    """Whether the component has test files: False when it has JavaScript/TypeScript sources and no file named
    as a test, None when the audit cannot tell (no such sources)."""
    if not any(f.endswith(JS) for f in owned):
        return None
    # a benchmark (`x.bench.js`, vitest bench's naming) is no test, even in a tests/ folder
    return any(JS_TEST_FILE.search(f) and not JS_BENCH_FILE.search(f) for f in owned)


VITEST_CONFIGS = ("vitest.config.ts", "vitest.config.mts", "vitest.config.cts", "vitest.config.js",
                  "vitest.config.mjs", "vitest.config.cjs")


PLAYWRIGHT_CONFIGS = ("playwright.config.ts", "playwright.config.js", "playwright.config.mts", "playwright.config.mjs",
                      "playwright.config.cts", "playwright.config.cjs")


def playwright_test_dir(repo: Path, listed: frozenset[str], d: str) -> str | None:
    """The folder a `playwright test` run in d runs tests from: its config's `testDir` when that is a plain string,
    else the config's own folder (Playwright's default); d itself without a config. So a root suite
    with `testDir: "./e2e"` is no test suite for tools/."""
    for name in PLAYWRIGHT_CONFIGS:
        path = in_dir(d, name)
        if path not in listed:
            continue
        lines, _ = _script(repo, path)
        text = re.sub(r"(?m)//.*$", "", "\n".join(lines or []))
        found = re.search(r"""\btestDir\s*:\s*(['"`])([^'"`$]*)\1""", text)
        return posixpath.normpath(posixpath.join(d, found[2])) if found else d
    return d


# `projects` set to something other than a list (a variable, a helper's result: say
# `projects: getInternalTestProjects(...)` as `projects,`)
PROJECTS_NOT_LISTED = re.compile(r"\bprojects\s*(?::\s*(?![\s\[])|[,}\n])")


@cache  # listed is the audit's frozenset (its hash is cached), so this is one read per directory
def vitest_projects(repo: Path, listed: frozenset[str], d: str, config: str | None = None) -> list[str] | None:
    """The project directories a vitest run in d is limited to, from a `projects: [...]` list of plain strings in
    d's vitest config, or the one its `--config` names (a glob of directories, or of config files, whose
    directories count, from the config's folder); None when there is no such list (vitest then runs every test
    file under d); [] when `projects` is not a list: what it runs is not read, so it is credited to no component."""
    for path in [posixpath.normpath(posixpath.join(d, config))] if config else [in_dir(d, n) for n in VITEST_CONFIGS]:
        if path not in listed:
            continue
        d = posixpath.dirname(path) or "."
        lines, _ = _script(repo, path)
        text = re.sub(r"(?m)//.*$", "", "\n".join(lines or []))
        found = re.search(r"\bprojects\s*:\s*\[(.*?)\]", text, re.DOTALL)
        if not found:
            return [] if PROJECTS_NOT_LISTED.search(text) else None
        if re.sub(r"""(['"`])[^'"`]*\1|[\s,]""", "", found[1]):
            return None  # an inline project, a spread or a variable: not read
        out = []
        for glob in re.findall(r"""['"`]([^'"`]*)['"`]""", found[1]):
            if glob.startswith("!"):
                continue
            g = posixpath.normpath(posixpath.join(d, glob))
            if "." in posixpath.basename(glob):  # a config file glob: its directory is the project
                out += [posixpath.dirname(f) or "." for f in listed if github_glob(g, f)]
            else:
                out += [p for p in {f.rsplit("/", n)[0] for f in listed for n in range(1, f.count("/") + 1)}
                        if github_glob(g, p)]
        return sorted(set(out))
    return None


def _flag_values(view: list[str], names: tuple[str, ...]) -> list[str]:
    """The values of a command's flags with these names, `--flag v` or `--flag=v`, as written."""
    return [w.partition("=")[2] if "=" in w else view[i + 1] if i + 1 < len(view) else ""
            for i, w in enumerate(view) if w.partition("=")[0] in names]


def _config_text(repo: Path, path: str) -> str:
    """A JS config's text with its comments out (strings kept whole)."""
    lines, _ = _script(repo, path)
    return re.sub(r"""("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`)|//[^\n]*|/\*.*?\*/""",
                  lambda m: m[1] or "", "\n".join(lines or []), flags=re.DOTALL)


# a config's `root:` naming its own folder (`__dirname`, `fileURLToPath(new URL('.', import.meta.url))`)
OWN_DIR = re.compile(r"""(?:path\.)?(?:resolve|join|dirname)?\(?\s*(?:__dirname|import\.meta\.dirname|(?:url\.)?"""
                     r"""fileURLToPath\(\s*(?:new\s+URL\(\s*(['"])\.\/?\1\s*,\s*import\.meta\.url\s*\)|"""
                     r"""import\.meta\.url)\s*\))\s*\)?""")


def _vitest_root(text: str, conf_dir: str, d: str) -> str | None | bool:
    """The folder a single-project vitest config's `root:` sets: None when it sets none, False when the audit
    cannot read it. A string is resolved from where vitest runs (vite's `path.resolve`), the config's own folder
    from the config."""
    found = re.search(r"""(?<![\w$.])root\s*:\s*""", text)
    if not found:
        return None
    end = re.compile(r"\s*(?:[,}\n]|$)")
    at = found.end()
    if (m := re.compile(r"""(['"`])([^'"`$\n]*)\1""").match(text, at)) and end.match(text, m.end()):
        return posixpath.normpath(posixpath.join(d, m[2]))
    if (m := OWN_DIR.match(text, at)) and end.match(text, m.end()):
        return conf_dir
    if (m := re.compile(r"""(?:path\.)?(?:resolve|join)\(\s*__dirname\s*,\s*(['"])([^'"$]*)\1\s*\)""").match(
            text, at)) and end.match(text, m.end()):
        return posixpath.normpath(posixpath.join(conf_dir, m[2]))
    return False


# a `name:` that is no plain string: a variable, a call, a template with `${}`
UNREAD_NAME = re.compile(r"""(?<![\w$.])name\s*:\s*(?:(?![\s'"`])|`[^`]*\$\{)""")


def _vitest_names(repo: Path, listed: frozenset[str], path: str) -> list[str] | None:
    """The project names a vitest config sets (`name: '...'`), else its default (the package.json name of its
    folder, else the folder's name); None when a name is not a plain string."""
    text = _config_text(repo, path)
    if UNREAD_NAME.search(text):
        return None
    names = [m[2] for m in re.finditer(r"""(?<![\w$.])name\s*:\s*(['"`])([^'"`]*)\1""", text)]
    d = posixpath.dirname(path) or "."
    pkg = _pkg(repo, in_dir(d, "package.json")) if in_dir(d, "package.json") in listed else {}
    return names or [pkg.get("name") if isinstance(pkg.get("name"), str) else posixpath.basename(posixpath.abspath(d))]


def _project_pick(picks: list[str]):
    """vitest's `--project` filter as a test on a project name: `*` matches anything, `!` excludes, any case."""
    def rx(p: str) -> re.Pattern:
        return re.compile("^" + ".*".join(map(re.escape, p.split("*"))) + "$", re.IGNORECASE)
    pos = [rx(p) for p in picks if not p.startswith("!")]
    neg = [rx(p[1:]) for p in picks if p.startswith("!")]
    return lambda n: (not pos or any(r.match(n) for r in pos)) and not any(r.match(n) for r in neg)


def vitest_scope(repo: Path, listed: frozenset[str], view: list[str], cwd: str | None, mine: list[str]) -> bool | None:
    """Whether a vitest run can run the component's tests: the projects its config lists hold
    some of its files (vitest_projects), a single-project config's `root:` (or `--root` / `--dir`) is above them,
    and each `--project` filter selects one of the projects its files sit in, by name (a config's `name:`, else
    the package name, vitest's default). None (unknown) when the names cannot be read: a name that is no plain
    string, a `root:` that is none, or a run config that builds its projects in code and may name them itself."""
    d = posixpath.normpath(cwd or ".")
    config = next(iter(_flag_values(view, ("--config", "-c"))), None)
    picks = [p.strip("'\"") for p in _flag_values(view, ("--project",))]
    if "$" in d + (config or "") or any("$" in p for p in picks):
        return True  # not read here (_expr_project makes an expression's projects unknown)
    if config and not _under(d, cdir := posixpath.dirname(posixpath.normpath(posixpath.join(d, config))) or ".") \
            and not _under(cdir, d):
        # A config from another folder (a vitest run on another folder's config, whose project includes tests by
        # an `import.meta.url` path) names its own tests, which the audit cannot read
        return None
    for root in _flag_values(view, ("--root", "-r", "--dir")):
        if "$" in root:
            return None
        if not any(_under(f, posixpath.normpath(posixpath.join(d, root))) for f in mine):
            return False
    projects = vitest_projects(repo, listed, d, config)
    if projects and not any(_under(f, p) for p in projects for f in mine):
        return False
    path = next((p for p in ([posixpath.normpath(posixpath.join(d, config))] if config else
                             [in_dir(d, n) for n in VITEST_CONFIGS]) if p in listed), None)
    text = _config_text(repo, path) if path else ""
    if projects is None and path:
        root = _vitest_root(text, posixpath.dirname(path) or ".", d)
        if root is False:
            return None
        if root is not None and not any(_under(f, root) for f in mine):
            return False
    if projects == [] and not picks:
        return False  # projects built in code: what it runs is not read, so it is credited to no component
    if not picks:
        return True
    pick = _project_pick(picks)
    if projects is None:  # one project: the run's config (or none: vitest's defaults where it runs)
        names = _vitest_names(repo, listed, path) if path else [
            _pkg(repo, in_dir(d, "package.json")).get("name") or posixpath.basename(posixpath.abspath(d))]
        return None if names is None else any(pick(n) for n in names if isinstance(n, str))
    # each project is a folder with its own config: the configs in or above the component's folders
    dirs = {posixpath.dirname(f) or "." for f in mine}
    for f in list(dirs):
        while f not in (".", ""):
            f = posixpath.dirname(f) or "."
            dirs.add(f)
    confs = [c for a in dirs for n in VITEST_CONFIGS if (c := in_dir(a, n)) in listed and c != path
             and (not projects or any(_under(a, p) for p in projects))]
    # a run config that builds its projects in code may name them there (`unit:${projectDir}`)
    renames = projects == [] and bool(UNREAD_NAME.search(text))
    if not confs:
        return None if projects == [] else False
    unread = False
    for c in confs:
        names = _vitest_names(repo, listed, c)
        if names is not None and any(pick(n) for n in names if isinstance(n, str)):
            return True
        unread |= names is None or renames and not re.search(r"""(?<![\w$.])name\s*:""", _config_text(repo, c))
    return None if unread else False


JEST_CONFIGS = ("jest.config.js", "jest.config.ts", "jest.config.mjs", "jest.config.cjs", "jest.config.cts",
                "jest.config.json")


def _test_glob(glob: str, root: str | None) -> re.Pattern | None:
    """A jest `testMatch` or vitest `include` glob as a regex over repo paths: below root when it is anchored
    there (vitest; jest's `<rootDir>/`), else at any depth. None for syntax the audit does not read (a negation,
    `!(`, `@(`, `*(`)."""
    if glob.startswith("!") or any(x in glob for x in ("!(", "@(", "*(", "$")):
        return None
    glob = glob.removeprefix("./")
    if glob.startswith("<rootDir>/"):
        glob, anchored = glob[len("<rootDir>/"):], True
    else:
        anchored = root is not None and "<rootDir>" not in glob
    if "<" in glob:
        return None

    def alt(a: str) -> str:
        return re.escape(a).replace(r"\*", "[^/]*")
    out, i = "", 0
    while i < len(glob):
        c = glob[i]
        if glob.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif glob.startswith("**", i):
            out, i = out + ".*", i + 2
        elif glob.startswith(("?(", "+("), i) and (j := glob.find(")", i)) > 0:
            out, i = out + "(?:" + "|".join(map(alt, glob[i + 2:j].split("|"))) + ")" + ("?" if c == "?" else "+"), j + 1
        elif c == "{" and (j := glob.find("}", i)) > 0:
            out, i = out + "(?:" + "|".join(map(alt, glob[i + 1:j].split(","))) + ")", j + 1
        elif c == "[" and (j := glob.find("]", i)) > 0:
            out, i = out + glob[i:j + 1], j + 1
        else:
            out, i = out + {"*": "[^/]*", "?": "[^/]"}.get(c, re.escape(c)), i + 1
    base = "" if not anchored or root in (None, ".") else re.escape(root) + "/"
    try:
        return re.compile(("^" + base if anchored else "(?:^|/)") + out + "$")
    except re.error:
        return None


def _config_strings(text: str, key: str):
    """The value of `key:` in a JS or JSON config when it is a string or an array of plain strings (JS escapes
    undone); None when the key is not set; False when it is set to something the audit does not read."""
    if not re.search(rf"""(?<![\w$.])["']?{key}["']?\s*:""", text):
        return None
    found = re.search(rf"""(?<![\w$.])["']?{key}["']?\s*:\s*(\[[^\[\]]*\]|(["'`])(?:\\.|(?!\2).)*\2)""", text, re.DOTALL)
    if not found:
        return False
    body = found[1][1:-1] if found[1].startswith("[") else found[1]
    if re.sub(r"""(["'`])(?:\\.|(?!\1).)*?\1|[\s,]""", "", body):
        return False  # a variable, a spread, a regex literal
    return [re.sub(r"\\(.)", r"\1", m[2]) for m in re.finditer(r"""(["'`])((?:\\.|(?!\1).)*?)\1""", body, re.DOTALL)]


def no_test_matches(repo: Path, listed: frozenset[str], view: list[str], cwd: str | None, runner: str,
                    mine: list[str]) -> bool:
    """A jest or vitest run told to pass with no tests (`--passWithNoTests`, or the config
    key) whose config names its test files (jest `testRegex` / `testMatch`, vitest `test.include`) by patterns no
    file of the component matches: it runs no test of the component and still succeeds. False (credited as
    before) without the flag, without those keys (the runner's defaults apply), or when the audit cannot read
    them. ponytail: a config with `projects`, `roots`, `preset`, `root` or `dir` is not judged."""
    d = posixpath.normpath(cwd or ".")
    named = next((w.partition("=")[2] or (view[i + 1] if i + 1 < len(view) else "") for i, w in enumerate(view)
                  if w.partition("=")[0] in ("--config", "-c")), None)
    path = posixpath.normpath(posixpath.join(d, named)) if named else next(
        (c for n in (JEST_CONFIGS if runner == "jest" else VITEST_CONFIGS) if (c := in_dir(d, n)) in listed), None)
    if path is not None and path in listed:
        lines, _ = _script(repo, path)
        # comments out, strings kept whole (a glob holds `/**/`)
        text = re.sub(r"""("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`)|//[^\n]*|/\*.*?\*/""",
                      lambda m: m[1] or "", "\n".join(lines or []), flags=re.DOTALL)
        root = posixpath.dirname(path) or "."
    elif runner == "jest" and not named and isinstance(found := _pkg(repo, in_dir(d, "package.json")).get("jest"), dict):
        text, root = json.dumps(found), d
    else:
        return False
    if "--passWithNoTests" not in view and not re.search(r"""passWithNoTests["']?\s*:\s*true""", text):
        return False
    if re.search(r"""(?<![\w$.])["']?(?:projects|roots|preset|root|dir|workspace)["']?\s*:""", text):
        return False
    rxs = []
    if runner == "jest":
        root_dir, regex, match = (_config_strings(text, k) for k in ("rootDir", "testRegex", "testMatch"))
        if root_dir is False or False in (regex, match) or regex is None and match is None:
            return False
        if root_dir:
            if "<" in root_dir[0] or "$" in root_dir[0]:
                return False
            root = posixpath.normpath(posixpath.join(root, root_dir[0]))
        for r in regex or []:
            # jest matches the absolute path: a pattern anchored at its start is not read
            try:
                rxs.append(None if r.startswith("^") or "<rootDir>" in r else re.compile(r))
            except re.error:
                rxs.append(None)
        rxs += [_test_glob(g, None if not g.startswith("<rootDir>/") else root) for g in match or []]
    else:
        block = re.search(r"(?<![\w$.])test\s*:\s*\{", text)
        keys = list(re.finditer(r"(?<![\w$.])include\s*:", text))
        if not block or len(keys) != 1 or keys[0].start() < block.end():
            return False
        between = re.sub(r"""(["'`])(?:\\.|(?!\1).)*?\1""", "", text[block.end():keys[0].start()])
        include = _config_strings(text, "include")
        if between.count("{") != between.count("}") or not include:
            return False  # another block's `include` (coverage), or one the audit does not read
        rxs = [_test_glob(g, root) for g in include]
    if not rxs or None in rxs:
        return False
    return not any(rx.search(f) for rx in rxs for f in mine if _under(f, root))


JS_TEST_NAME = re.compile(r"(?:^|/)__tests__/|(?:^|/)[^/]*\.(?:test|spec)\.[^/]*$")


def excluded_tests(repo: Path, listed: frozenset[str], cmd: str, cwd: str | None, runner: str,
                   mine: list[str]) -> bool:
    """The run leaves out every test file of the component: pytest's `--ignore` / `--ignore-glob`, vitest's
    `test.exclude`, jest's `testPathIgnorePatterns` (config or flag). False when the audit cannot read them or some
    test is left in. ponytail: the run's own folder's config only; a config's `addopts` is not read"""
    d = posixpath.normpath(cwd or ".")
    view = tool_at(cmd, runner) or []
    if runner == "pytest":
        tests = [f for f in mine if PY_TEST_FILE.search(f)]
        ignored = [posixpath.normpath(posixpath.join(d, v.strip("'\""))) for v in _flag_values(view, ("--ignore",))]
        globs = [_test_glob(posixpath.join(d, v.strip("'\"")) if d != "." else v.strip("'\""), None)
                 for v in _flag_values(view, ("--ignore-glob",))]
        if not tests or "$" in d + " ".join(view) or None in globs or not (ignored or globs):
            return False
        return all(any(_under(f, i) or f == i for i in ignored) or any(g.search(f) for g in globs) for f in tests)
    if runner not in ("vitest", "jest") or "$" in d:
        return False
    tests = [f for f in mine if JS_TEST_NAME.search(f)]
    named = next(iter(_flag_values(view, ("--config", "-c"))), None)
    path = posixpath.normpath(posixpath.join(d, named)) if named else next(
        (c for n in (JEST_CONFIGS if runner == "jest" else VITEST_CONFIGS) if (c := in_dir(d, n)) in listed), None)
    text = _config_text(repo, path) if path and path in listed else ""
    root = (posixpath.dirname(path) or ".") if path else d
    inside = [f for f in tests if _under(f, root)]
    if not inside:
        return False
    if runner == "jest":
        if not text and isinstance(found := _pkg(repo, in_dir(d, "package.json")).get("jest"), dict):
            text, root = json.dumps(found), d
        pats = _config_strings(text, "testPathIgnorePatterns") if text else None
        if pats is False or re.search(r"""(?<![\w$.])["']?(?:projects|roots|rootDir)["']?\s*:""", text):
            return False
        pats = (pats or []) + [v.strip("'\"") for v in _flag_values(view, ("--testPathIgnorePatterns",))]
        prefix = "" if root == "." else "/" + root
        try:
            rxs = [re.compile(p.replace("<rootDir>", prefix)) for p in pats]
        except re.error:
            return False
        return bool(rxs) and all(any(rx.search("/" + f) for rx in rxs) for f in inside)
    block = re.search(r"(?<![\w$.])test\s*:\s*\{", text)
    keys = list(re.finditer(r"(?<![\w$.])exclude\s*:", text))
    if not block or len(keys) != 1 or keys[0].start() < block.end() or re.search(
            r"(?<![\w$.])(?:projects|workspace|root|dir)\s*:", text):
        return False
    between = re.sub(r"""(["'`])(?:\\.|(?!\1).)*?\1""", "", text[block.end():keys[0].start()])
    exclude = _config_strings(text, "exclude")
    if between.count("{") != between.count("}") or not exclude:
        return False
    rxs = [_test_glob(g, root) for g in exclude]
    return None not in rxs and all(any(rx.search(f) for rx in rxs) for f in inside)


def _pm_selection(words: list[str]) -> tuple[list[str], list[str]] | None:
    """The (include, exclude) patterns by which a package-manager or `lerna run`
    command names the packages it runs in: pnpm/yarn/bun `--filter` (`!` excludes), npm `--workspace` / `-w`, lerna
    `--scope` / `--ignore`, `yarn workspace <name>`; None when it names none. Flags after `--` are the script's."""
    pm = posixpath.basename(words[0])
    own = words[1:words.index("--")] if "--" in words else words[1:]
    flags = {"npm": ("--workspace", "-w"), "lerna": ("--scope", "--ignore")}.get(pm, ())
    include, exclude = [], []
    for value in _pm_filters(words):
        (exclude if value.startswith("!") else include).append(value.lstrip("!"))
    for i, w in enumerate(own):
        flag, eq, value = w.partition("=")
        if flag in flags:
            value = (value if eq else own[i + 1] if i + 1 < len(own) else "").strip("'\"")
            (exclude if flag == "--ignore" else include).append(value)
    rest = [w for w in own if not w.startswith("-")]
    if pm == "yarn" and rest[:1] == ["workspace"] and len(rest) > 1:
        include.append(rest[1])
    return (include, exclude) if include or exclude else None


def filtered_away(repo: Path | None, listed: frozenset[str], cmd: str, cwd: str | None, runner: str | None,
                  owned: list[str], depth: int = 2) -> bool:
    """A package manager run (of the runner, or None: any) selects its packages by filter and the audit can tell it selects none
    holding the component's files, or cannot read the filter at all (`--filter ${{ matrix.shard }}` from a matrix
    it cannot expand): scope before credit, so it is not credited (a shard name that is no package; the
    second case is opaque, so unknown). False when some run is not filtered or selects the component, or the
    filter marks dependencies (`pkg...`, `^`), which the audit does not follow. The packages are named
    by pnpm/yarn/bun `--filter`, npm `--workspace`, lerna `--scope` / `--ignore` or `yarn workspace <name>`
    (_pm_selection), also in the script an unfiltered run runs (`yarn test -- --ignore=a`, where the root `test`
    is `lerna run test`)."""
    if repo is None:
        return False
    seen = False
    for seg in segments(cmd):
        if runner and not runs_token(seg, runner):
            continue
        if _expr_project(seg):
            seen = True
            continue
        if not (words := ran(seg, PACKAGE_MANAGERS | {"lerna"})):
            continue
        if words[0] in BIN_RUNNERS and words[1:2] == ["lerna"]:
            words = words[1:]  # `yarn lerna run test --scope a`
        lerna = posixpath.basename(words[0]) == "lerna"
        if lerna and (words[1:2] != ["run"] or {"--include-dependencies", "--include-dependents"} & set(words)):
            return False
        selection = _pm_selection(words)
        if selection is None:
            # the script it runs where it stands may name the packages itself, with the arguments passed on
            inner = _package_scripts(repo, listed, words, cwd, strict=True) if depth and not lerna else None
            if inner and all(all(ran(s, PACKAGE_MANAGERS | {"lerna"}) for s in segments(body)) and filtered_away(
                    repo, listed, body, d, None, owned, depth - 1) for body, d in inner):
                seen = True
                continue
            return False
        include, exclude = selection
        if any("..." in f or "^" in f for f in include + exclude):
            return False
        seen = True
        if any("$" in f for f in include + exclude):
            continue
        if lerna and any("{" in f for f in include + exclude):  # a brace pattern (`--scope "{a,b}"`) is not read
            return False
        where = posixpath.normpath(cwd or ".")
        members = None if "$" in where else _members(repo, listed, where, lerna)
        if members is None:
            return False
        if lerna or not include:  # a recursive run leaves out the workspace root, as lerna does
            members = [m for m in members if m != where]
        # npm names a workspace by its directory too, written without `./` (`--workspace=packages/a`)
        include = ["./" + f if posixpath.normpath(posixpath.join(where, f)) in members else f for f in include]
        if any(_under(f, d) for d in _selected_members(repo, members, include, exclude, where) for f in owned):
            return False
    return seen


RUST_TEST = re.compile(r"#\[(?:[\w:]+::)?test\b|#\[(?:rstest|test_case|quickcheck|proptest)\b|\bproptest!")
DOC_FENCE = re.compile(r"\s*//[/!]\s*```\s*([\w,-]*)")
NOT_RUN = {"ignore", "text", "compile_fail", "no_run", "console", "sh", "bash", "toml", "json", "yaml"}


def rust_tests(repo: Path, owned: list[str]) -> bool:
    """The component's Rust has a test `cargo test` runs: a `#[test]` (`#[tokio::test]`, rstest, ...), a file under
    a tests/ folder, or a doctest that is not `ignore`d (a crate with neither compiles and runs
    nothing). ponytail: a regex per line, not a parse; a macro that generates tests is missed (read as none)"""
    for f in owned:
        if not f.endswith(".rs"):
            continue
        if "/tests/" in f"/{f}":
            return True
        lines, _ = _script(repo, f)
        fence = False
        for line in lines or []:
            if RUST_TEST.search(line):
                return True
            if m := DOC_FENCE.match(line):
                if not fence and not NOT_RUN & set(m[1].split(",")):
                    return True
                fence = not fence
    return False


NODE_VALUED = {"--test-reporter", "--test-reporter-destination", "--import", "-r", "--require", "--loader",
               "--test-name-pattern", "--test-skip-pattern", "--test-concurrency", "--test-timeout", "--env-file"}


def _node_test_reaches(cmd: str, cwd: str | None, owned: list[str], repo: Path | None = None) -> bool:
    """`node --test a/*.test.mjs` runs only the files its arguments name (globs, files or folders, from where it
    runs); with none it searches where it runs (the root's tarball tests are no package's suite). A path under a
    tsconfig's `outDir` in that folder names the TypeScript sources tsc compiles there (compiled_sources)."""
    base = posixpath.normpath(cwd or ".")
    for seg in segments(cmd):
        if not (view := tool_at(seg, "node --test")):
            continue
        args = [w.strip("'\"") for i, w in enumerate(view[2:], 2) if not w.startswith("-") and view[i - 1] not in NODE_VALUED]
        if not args or "$" in base or any("$" in a for a in args):
            return True
        for a in args:
            p = posixpath.normpath(posixpath.join(base, a))
            if any(fnmatch.fnmatch(f, p) or _under(f, p) for f in owned):
                return True
            if repo is not None and any(fnmatch.fnmatch(f, s) or _under(f, s) for s in compiled_sources(
                    repo, base, a) for f in owned):
                return True
    return False


COMPILED_EXT = {".js": ".ts", ".mjs": ".mts", ".cjs": ".cts", ".jsx": ".tsx"}


def compiled_sources(repo: Path, base: str, arg: str) -> list[str]:
    """The source patterns a path under the `outDir` of a tsconfig*.json in base compiles from: tsc writes
    `<rootDir>/<x>.ts` to `<outDir>/<x>.js`, rootDir the config's, else the one folder every `include` entry is
    under, else the config's folder; only sources its `include` names. [] when no config's outDir holds the path."""
    from slopdr import jsonc
    out = []
    folder = repo / base
    for cfg in sorted(folder.glob("tsconfig*.json")) if folder.is_dir() else []:
        try:
            data = jsonc.loads(cfg.read_text(errors="replace"))
        except (ValueError, OSError):
            continue
        opts = data.get("compilerOptions") if isinstance(data, dict) else None
        outdir = opts.get("outDir") if isinstance(opts, dict) else None
        include = data.get("include") if isinstance(data.get("include"), list) else []
        if not isinstance(outdir, str) or not all(isinstance(i, str) for i in include):
            continue
        outdir = posixpath.normpath(outdir)
        rel = posixpath.normpath(arg)
        if not rel.startswith(outdir + "/"):
            continue
        tops = {posixpath.normpath(i).split("/")[0] for i in include}
        root = opts.get("rootDir") if isinstance(opts.get("rootDir"), str) else (
            next(iter(tops)) if len(tops) == 1 and not any(c in next(iter(tops)) for c in "*?.") else ".")
        src = posixpath.normpath(posixpath.join(root, rel[len(outdir) + 1:]))
        stem, ext = posixpath.splitext(src)
        def fixed(p: str) -> str:  # the part before the first glob character
            return posixpath.normpath(p.split("*")[0].rstrip("/") or ".")
        if include and not any(_under(fixed(src), fixed(i)) or _under(fixed(i), fixed(src)) for i in include):
            continue
        out.append(posixpath.normpath(posixpath.join(base, stem + COMPILED_EXT.get(ext, ext))) if ext in COMPILED_EXT
                   else posixpath.normpath(posixpath.join(base, src)))
    return out


STUB = re.compile(r"(?:echo|printf|true|:|exit\s+0)(?![\w-])")


def _stub_tests(repo: Path, listed: frozenset[str], owned: list[str]) -> bool:
    """The component's top package.json (those with no other above them) each have a `test` script that only
    prints or exits 0 (`echo 'No tests to run'`): `npm test` there runs no test."""
    pkgs = [posixpath.dirname(f) or "." for f in owned if posixpath.basename(f) == "package.json" and f in listed]
    bodies = [_package_json(repo, in_dir(d, "package.json")).get("test") for d in pkgs
              if not any(o != d and _under(d, o) for o in pkgs)]
    return bool(bodies) and all(isinstance(b, str) and all(STUB.match(seg) for seg in segments(b) or [""])
                                for b in bodies)


PLACEHOLDER = re.compile(r"expect\(\s*(?:true|1)\s*\)\s*\.\s*(?:toBe|toEqual|toStrictEqual)\(\s*(?:true|1)\s*\)"
                         r"|expect\(\s*true\s*\)\s*\.\s*toBeTruthy\(\s*\)")
TEST_CALL = re.compile(r"\b(?:it|test|describe|bench)(?:\.\w+)?\s*\(")
ASSERTION = re.compile(r"\b(?:expect|expectTypeOf|assertType|assert)\b|\.(?:toMatch\w*|should)\b")


def _placeholder_tests(repo: Path, owned: list[str]) -> bool:
    """Every JavaScript/TypeScript test file of the component asserts only `expect(true).toBe(true)` (a scaffold's
    placeholder): it has no test suite. A file the audit cannot read, or with no assertion at all,
    counts as a real test."""
    tests = [f for f in owned if f.endswith(JS) and JS_TEST_FILE.search(f) and not JS_BENCH_FILE.search(f)]
    found = False
    for f in tests:
        lines, _ = _script(repo, f, shell=False)
        # comments and imports (`import { expect } from 'vitest'`) out
        text = re.sub(r"//[^\n]*|/\*.*?\*/|\bimport\b[^;]*?\bfrom\s*['\"][^'\"]*['\"]", "", "\n".join(lines),
                      flags=re.DOTALL) if lines is not None else None
        if text is None:
            return False
        if not PLACEHOLDER.search(text) and not ASSERTION.search(text) and not TEST_CALL.search(text):
            continue  # a setup file under tests/ (`test-setup.ts`) declares no test
        if not PLACEHOLDER.search(text) or ASSERTION.search(PLACEHOLDER.sub("", text)):
            return False
        found = True
    return found


def test_gate(runs: list[tuple[str, str, str | None]], owned: list[str], files: list[str]) -> str | None:
    """Where CI runs a test runner for this component's language that reaches its files ("<workflow>: <runner>"),
    or None. runs come from ci_runs, so only commands of counted jobs are seen, plus the script bodies a stack
    adapter followed them to (facts["ci_scripts"]), each read in its own package directory. A component with no
    test files has no test suite for the runner to run; vitest's `projects` list limits its run."""
    by_runner = [(runner, mine) for runner, exts in TEST_RUNNERS if (mine := [f for f in owned if f.endswith(exts)])
                 and (runner not in RUNNER_TESTS or any(RUNNER_TESTS[runner].search(f) for f in mine))]
    if test_files(owned) is False:
        by_runner = [(r, m) for r, m in by_runner if not any(f.endswith(JS) for f in m)]
    repo = _repo_of(files)
    if repo is not None and _placeholder_tests(repo, owned):
        by_runner = [(r, m) for r, m in by_runner if not any(f.endswith(JS) for f in m)]
    if repo is not None and any(r.startswith("cargo ") for r, _ in by_runner) and not rust_tests(repo, owned):
        by_runner = [(r, m) for r, m in by_runner if not r.startswith("cargo ")]
    found = []  # (workflow, runner) of each run that counts, best workflow first (ci_runs' order)
    # a script body a stack adapter followed is a whole shell line: its `cd e2e && npm run test` runs in e2e/
    # so each command is read where the line's cds leave it (a body's "." stays ".": read_through
    # keys on it)
    commands = [(wf, c, d if d is not None else here and ".") for wf, line, here in runs
                for c, d in tracked(split_commands(line, pipes=False), here)]
    # a component of scripts no test runner reads, when CI runs the test of one of its scripts (a shell
    # component: `./scripts/entrypoint_test.sh` tests scripts/entrypoint.sh). A script that runs other tests
    # (a test-integration.sh) tests no script of its own
    scripts = set() if any(f.endswith(RUNNER_EXTS) for f in owned) else set(owned)
    found += [(wf, posixpath.basename(p), None, cmd) for wf, cmd, cwd in commands if scripts and (path := script_path(cmd))
              and (p := _resolve(cwd, path)) in scripts and (m := SHELL_TEST.fullmatch(p))
              and f"{m[1]}.{m[2]}" in scripts]
    for wf, cmd, cwd in commands:
        for runner, mine in by_runner:
            if not runs_token(cmd, runner) or _read_through(cmd, cwd, files) or BENCH_FLAG.search(cmd):
                continue  # a task runner the audit read through: what it runs is judged; a benchmark run is none
            # the working directory must hold some of the component's files of that language
            if cwd and not any(_under(f, k) for k in [known_dir(posixpath.normpath(cwd))] for f in mine):
                continue
            # a folder the audit cannot place (a matrix built at run time) may be another component's: no
            # credit here; opaque_commands makes the check unknown
            if unread_dir(cwd):
                continue
            if filtered_away(repo, _listed(files), cmd, cwd, runner, mine):
                continue
            if runner == "node --test" and not _node_test_reaches(cmd, cwd, mine, repo):
                continue
            if runner.split()[0] in PACKAGE_MANAGERS and repo is not None and _stub_tests(repo, _listed(files), owned):
                continue
            view = (tool_at(cmd, "vitest") or []) if runner == "vitest" else []
            if "--merge-reports" in view:
                continue  # it merges the reports of runs elsewhere, and runs no test
            # It lists the tests and runs none
            if view[1:2] == ["list"] or runner in LISTS_ONLY and LISTS_ONLY[runner] & set(tool_at(cmd, runner) or ()):
                continue
            if runner in ("jest", "vitest") and repo is not None and "$" not in (cwd or "") and no_test_matches(
                    repo, _listed(files), tool_at(cmd, runner) or [], cwd, runner, mine):
                continue  # its patterns match no file of the component, and it passes anyway
            if runner == "cargo llvm-cov" and (tool_at(cmd, runner) or [])[2:3] in (["report"], ["clean"],
                                                                                   ["show-env"], ["run"]):
                continue  # it reports, cleans or runs a binary: no test
            if runner == "vitest" and repo is not None and vitest_scope(repo, _listed(files), view, cwd, mine) is not True:
                continue  # unknown ones are named by opaque_commands
            if runner == "playwright test" and repo is not None and "$" not in (cwd or ""):
                test_dir = playwright_test_dir(repo, _listed(files), posixpath.normpath(cwd or "."))
                if test_dir != "." and not any(_under(f, test_dir) for f in mine):
                    continue
            if runner == "pytest" and repo is not None and testpaths_miss(repo, cmd, cwd, mine, files):
                continue  # its config's testpaths leave out every test of the component
            if repo is not None and excluded_tests(repo, _listed(files), cmd, cwd, runner, mine):
                continue  # its exclude or ignore list leaves out every test of the component
            if command_reaches(cmd, cwd, runner, mine, files):
                found.append((wf, runner, _pytest_reached(cmd, cwd, mine, files) if runner == "pytest" else None, cmd))
    # pytest given paths runs only the test files under them: a run of part of the suite is credited only from a
    # workflow that runs on every change, and says how much it runs (a path-filtered guard
    # runs 1 of 5 files; a CI run can name about 12 of 1,600). ponytail: pytest only, the runner whose paths are read
    # a pytest run whose named paths hold none of the component's files (a path the file list lacks, an excluded
    # docs/ test, reads as unscoped above) runs none of its tests
    found = [f for f in found if f[2] != set()]
    tests = [f for f in owned if PY_TEST_FILE.search(f) and holds_test(repo, f)]
    share = ""
    if found and tests and all(reached is not None for _, _, reached, _ in found):
        n = len(set().union(*(reached for _, _, reached, _ in found)) & set(tests))
        if n < len(tests):
            named = dict(workflows(repo, files)) if repo is not None else {}
            found = [f for f in found if not _path_filtered(named.get(f".github/workflows/{f[0]}", {}))]
            share = f", {n} of {len(tests)} test files"
    if not found:
        return None
    # script bodies follow the runs: order by where each workflow first appears
    order = list(dict.fromkeys(w for w, _, _ in runs))
    wf, runner, _, cmd = min(found, key=lambda f: order.index(f[0]))
    # a runner found in a script body is not the CI step: say so, so `npm test` is not read as the step's text
    # when the step is `npm run test:all`
    steps = {c for name, w in workflows(repo, files) if _wf_name(name) == wf
             for line, _ in w["runs"] + w["conditional_runs"] for c in split_commands(line, pipes=False)} \
        if repo is not None else {cmd}
    via = "" if cmd.strip() in {c.strip() for c in steps} else ", run by a script or task a CI step runs"
    return f"{wf}: {runner}{via}{share}{_more([w for w, *_ in found], wf)}"


RUNNER_EXTS = tuple(sorted({e for _, exts in TEST_RUNNERS for e in exts}))
# a test runner's flags that print the tests it would run and run none
LISTS_ONLY = {"playwright test": {"--list"}, "jest": {"--listTests"}, "pytest": {"--collect-only", "--co"}}
SHELL_TEST = re.compile(r"(.+)[_.-]test\.(sh|bash)")  # the test of the script `<group 1>.<group 2>`
PY_TEST_FILE = re.compile(r"(?:^|/)test_[^/]*\.py$|_test\.py$")  # pytest's default python_files
# What makes a file a test: a pytest or unittest function or class, a JS test call, a Go Test func, a
# Rust #[test]; a file named `test_*.py` holding none (a GPU script) is no test
HOLDS_TEST = {".py": re.compile(r"(?m)^\s*(?:async\s+)?def\s+test|^\s*class\s+\w*Test|TestCase\b|@pytest\.|"
                                r"\bpytest\.(?:fixture|mark|raises|param)|\bhypothesis\b"),
              ".go": re.compile(r"(?m)^func\s+(?:Test|Benchmark|Fuzz|Example)\w*\("),
              ".rs": re.compile(r"#\[(?:\w+::)*test\b|#\[cfg\(test\)\]"),
              "js": re.compile(r"(?<![\w.$])(?:test|it|describe|suite|bench)(?:\.\w+)*\s*[(`]|\bDeno\.test\b|"
                               r"node:test")}
JS_EXTS = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts")


@cache
def _holds_test(path: Path) -> bool:
    ext = path.suffix if path.suffix in HOLDS_TEST else "js" if path.name.endswith(JS_EXTS) else None
    if ext is None:
        return True  # a language the audit does not read for tests: by its name
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return True
    return HOLDS_TEST[ext].search(text) is not None


def holds_test(repo: Path | None, path: str) -> bool:
    """The file holds a test (HOLDS_TEST); without the repo, or for a file it cannot read, its name
    decides."""
    return repo is None or _holds_test(Path(repo) / path)


def _path_filtered(wf: dict) -> bool:
    """Every push and pull request trigger of the workflow has a `paths:` filter: it runs on some changes only."""
    got = [wf.get("triggers", {}).get(t) for t in PUSH_OR_PR if t in wf.get("triggers", {})]
    return bool(got) and all(got)


def _pytest_reached(cmd: str, cwd: str | None, owned: list[str], files: list[str]) -> set[str] | None:
    """The owned files under the paths a pytest command names; None when one of its runs names none (the suite
    where it runs) or the audit cannot read them."""
    out = set()
    for seg in segments(cmd):
        if (view := tool_at(seg, "pytest")) is None:
            continue
        got = _view_targets(view, cwd, "pytest", files)
        # a test path the file list does not hold (an untracked or skipped file) still narrows the run
        # an option's value (`--cov app/`, `--junitxml out/x.xml`) is no test path
        named = [w for prev, w in itertools.pairwise(view) if not w.startswith("-") and prev not in _PYTEST_VALUED
                 and re.search(r"\.py(?:::|$)|/", w) and not w.endswith(NOT_TARGETS)]
        if got is None or not got[0] and not named:
            return None
        out |= {f for f in owned if any(_under(f, p) for p in got[0])}
    return out


# pytest's ini files in the order it looks for one in each directory, with the section that holds its
# options (pyproject.toml's is [tool.pytest.ini_options]); pytest.ini is the ini file even without a section
PYTEST_INIS = (("pytest.ini", "pytest"), (".pytest.ini", "pytest"), ("pyproject.toml", None), ("tox.ini", "pytest"),
               ("setup.cfg", "tool:pytest"))
PYTEST_ROOT_FLAGS = ("-c", "--config-file", "--rootdir", "--pyargs", "--inifile")


def pytest_testpaths(repo: Path, listed: frozenset[str], d: str) -> tuple[str, list[str] | None] | None:
    """(ini file, its testpaths or None) of the config pytest picks when started in d with no path: the first ini
    file in d or a parent; None when there is none."""
    import configparser
    import tomllib
    for at in ancestors(d):
        for name, section in PYTEST_INIS:
            path = in_dir(at, name)
            if path not in listed:
                continue
            try:
                text = (repo / path).read_text(encoding="utf-8", errors="replace")
                if name == "pyproject.toml":
                    opts = tomllib.loads(text).get("tool", {}).get("pytest", {}).get("ini_options")
                    if not isinstance(opts, dict):
                        continue
                    got = opts.get("testpaths")
                    return path, (got.split() if isinstance(got, str) else [str(g) for g in got] if got else None)
                ini = configparser.ConfigParser(interpolation=None)
                ini.read_string(text)
            except (ValueError, configparser.Error, UnicodeError):
                return path, None  # unread: no claim on what it collects
            if not ini.has_section(section):
                if name.endswith("pytest.ini"):
                    return path, None
                continue
            got = ini.get(section, "testpaths", fallback=None)
            return path, got.split() if got else None
    return None


def testpaths_miss(repo: Path, cmd: str, cwd: str | None, owned: list[str], files: list[str]) -> tuple[str, list[str]] | None:
    """(ini file, testpaths) when every pytest run in cmd names no path, starts in its ini file's directory (where
    pytest reads testpaths), and the testpaths hold none of the owned test files: the run collects other tests only
    (a nested app whose tests sit outside the root's testpaths). None when it may reach them or the audit cannot
    tell (a `$` directory or path, a config or rootdir flag, a glob in testpaths)."""
    tests = [f for f in owned if PY_TEST_FILE.search(f)]
    d = posixpath.normpath(cwd or ".")
    views = [view for seg in segments(cmd) if (view := tool_at(seg, "pytest")) is not None]
    if not tests or not views or "$" in d:
        return None
    got = None
    for view in views:
        if any(w.split("=")[0] in PYTEST_ROOT_FLAGS or "$" in w for w in view[1:]) or _pytest_reached(
                " ".join(view), cwd, owned, files) is not None:
            return None
        ini = pytest_testpaths(repo, _listed(files), d)
        if ini is None or ini[1] is None or (posixpath.dirname(ini[0]) or ".") != d or any(
                re.search(r"[*?\[$]", t) for t in ini[1]):
            return None
        roots = [posixpath.normpath(posixpath.join(d, t)) for t in ini[1]]
        if any(_under(f, r) or f == r for f in tests for r in roots):
            return None
        got = ini
    return got


def outside_testpaths(runs: list[tuple[str, str, str | None]], owned: list[str], files: list[str]) -> str | None:
    """'<workflow>: pytest (<ini> testpaths: a, b)' for the first CI pytest run test_gate dropped by testpaths_miss."""
    repo = _repo_of(files)
    if repo is None:
        return None
    for wf, line, here in runs:
        for cmd, cwd in tracked(split_commands(line, pipes=False), here):
            cwd = cwd if cwd is not None else here and "."
            if runs_token(cmd, "pytest") and (miss := testpaths_miss(repo, cmd, cwd, owned, files)):
                return f"{wf}: pytest ({miss[0]} testpaths: {', '.join(miss[1])})"
    return None
