"""Does the guardrail bite? Suppression comments that silence nothing or more than they say, type checkers
that leave folders out, test runners that let a stray mark or flag pass, and tests that skip where they should fail.
Findings only: no check result changes."""
import ast
import difflib
import fnmatch
import json
import posixpath
import re
from pathlib import Path

from slopdr.adapters import (
    ci_runs,
    follow_scripts,
    in_dir,
    lookup_dirs,
    owned_files,
    runs_any,
    segments,
    tool_at,
)

# ruff's linter prefixes (`ruff linter`): a code's family is the longest one it starts with
RUFF_LINTERS = ("AIR", "ERA", "FAST", "YTT", "ANN", "ASYNC", "S", "BLE", "FBT", "B", "A", "COM", "C4", "CPY", "DTZ",
                "T10", "DJ", "EM", "EXE", "FIX", "FA", "INT", "ISC", "ICN", "LOG", "G", "INP", "PIE", "T20", "PYI", "PT",
                "Q", "RSE", "RET", "SLF", "SIM", "SLOT", "TID", "TD", "TC", "ARG", "PTH", "FLY", "I", "C90",
                "NPY", "PD", "N", "PERF", "E", "W", "DOC", "D", "F", "PGH", "PL", "UP", "FURB", "RUF", "TRY")
RUFF_DEFAULT = ["E4", "E7", "E9", "F"]
NOQA = re.compile(r"#\s*noqa\s*:\s*([A-Z]+[0-9]+(?:[\s,]+[A-Z]+[0-9]+)*)")
# other tools that read noqa codes: with one of them in play, a code may be theirs
OTHER_NOQA = re.compile(r"(?<![\w-])(?:pycodestyle|pyflakes|pydocstyle|pylama|flakeheaven|flakehell|bandit|"
                        r"wemake-python-styleguide)(?![\w-])")
TYPE_IGNORE_CODE = re.compile(r"#\s*type:\s*ignore\[")


def _redirect(code: str) -> str:
    """Ruff's renamed prefix: flake8-type-checking's `TCH` is `TC`."""
    return "TC" + code[3:] if code.startswith("TCH") else code


def _family(code: str) -> str | None:
    code = _redirect(code)
    return max((p for p in RUFF_LINTERS if code.startswith(p)), key=len, default=None)


def _selects(s: str, code: str, select: bool) -> bool:
    """ruff's own rule: a selector names one linter (the longest family prefix it starts with) and the
    codes of that linter it is a prefix of, so `B` never selects BLE, `E` never EM; `C` and `T` are ruff's two
    aggregates (C4 and C90, T10 and T20). A selector naming no linter selects by plain prefix and ignores nothing:
    unsure keeps a comment live."""
    if s == "ALL":
        return True
    fam = _family(code)
    if s in ("C", "T"):
        return fam in (("C4", "C90") if s == "C" else ("T10", "T20"))
    own = _family(s)
    if own is None:
        return select and code.startswith(s)
    return fam == own and code.startswith(s)


def _ruff_live(code: str, select: list[str], ignore: list[str]) -> bool:
    """Ruff runs `code` under these selectors: the most specific selector matching it wins, select over ignore at
    equal length."""
    code, select, ignore = _redirect(code), [_redirect(s) for s in select], [_redirect(s) for s in ignore]
    best_on = max((len(s) if s != "ALL" else 0 for s in select if _selects(s, code, True)), default=-1)
    best_off = max((len(s) if s != "ALL" else 0 for s in ignore if _selects(s, code, False)), default=-1)
    return best_on >= 0 and best_on >= best_off


def _file_ignored(path: str, patterns: dict) -> list[str]:
    """The codes ruff's per-file-ignores ignore for `path` (relative to the config's folder): a pattern matches the
    path or a folder above it, or, with no slash, the base name (ruff's own matchers); a `!` pattern is not read."""
    from slopdr.findings import _items
    parts = path.split("/")
    every = ["/".join(parts[:k]) for k in range(1, len(parts) + 1)]
    got = []
    for pat, codes in patterns.items():
        if not isinstance(pat, str) or pat.startswith("!"):
            continue
        pat = pat.removeprefix("./").rstrip("/")
        bare = pat.removeprefix("**/")
        if any(fnmatch.fnmatchcase(p, g) for p in every for g in (pat, bare)) or (
                "/" not in bare and fnmatch.fnmatchcase(parts[-1], bare)):
            got += _items(codes)
    return got


def _runs(repo: Path, files: list[str], comp: dict) -> list[tuple[str, str | None]]:
    owned = owned_files(files, comp)
    return follow_scripts(repo, [(cmd, cwd) for _, cmd, cwd in ci_runs(repo, files, comp, owned)], files=files)


def _views(runs, token: str) -> list[list[str]]:
    return [v for cmd, _ in runs for seg in segments(cmd) if (v := tool_at(seg, token)) is not None]


def _hooks(repo: Path, files: list[str]) -> str:
    from slopdr.findings import _read
    return _read(repo, ".pre-commit-config.yaml") if ".pre-commit-config.yaml" in files else ""


def _named(text: str, tool: str) -> bool:
    return re.search(rf"(?<![\w-]){re.escape(tool)}(?![\w-])", text) is not None


def _flake8(repo: Path, comp: dict) -> dict | None:
    from slopdr.findings import _read_ini
    for d in lookup_dirs(comp):
        for name in (".flake8", "setup.cfg", "tox.ini"):
            if (repo / d / name).is_file() and (ini := _read_ini(repo / d / name)) is not None and ini.has_section(
                    "flake8"):
                return dict(ini["flake8"])
    return None


def _where(hits: list[dict]) -> str:
    """The first hit outside a hidden folder (`.github/scripts/` is CI's, not the component's code), else the first."""
    h = next((h for h in hits if not any(p.startswith(".") for p in h["path"].split("/")[:-1])), hits[0])
    return f"{h['path']}:{h['line']}"


def python_stale(repo: Path, files: list[str], comp: dict, hits: list[dict]) -> list[dict]:
    """For a Python component, from its counted suppression hits: noqa comments naming codes whose rule family
    no linter CI or pre-commit runs selects, and mypy-coded type-ignore comments where CI runs pyright and nothing runs
    mypy (pyright reads each as a blanket ignore). Nothing when a tool that reads noqa codes is not read."""
    from slopdr.findings import _first, _items, _pyright, _read, _ruff
    runs, hooks = _runs(repo, files, comp), _hooks(repo, files)
    said = "\n".join(cmd for cmd, _ in runs) + "\n" + hooks
    texts: dict[str, list[str]] = {}

    def line(h):
        lines = texts.setdefault(h["path"], _read(repo, h["path"]).splitlines())
        return lines[h["line"] - 1] if h["line"] <= len(lines) else ""
    out = []
    noqa = [(h, m[1]) for h in hits if h["rule"] == "noqa" and (m := NOQA.search(line(h)))]
    ruff_cfg, flake_cfg = _first(repo, comp, _ruff), _flake8(repo, comp)
    ruff_runs = [v for v in _views(runs, "ruff") if "format" not in v[1:2]]
    ruff_on = bool(ruff_runs) or _named(hooks, "ruff") or _named(hooks, "ruff-check")
    flake_on = bool(_views(runs, "flake8")) or _named(hooks, "flake8")
    # every folder holding a lint config: ruff and flake8 read the one nearest each file
    lint_dirs = {posixpath.dirname(f) or "." for f in files if posixpath.basename(f) in (
        "ruff.toml", ".ruff.toml", ".flake8") or posixpath.basename(f) in ("pyproject.toml", "setup.cfg", "tox.ini")
        and re.search(r"(?m)^\[(?:tool\.ruff|flake8)\b", _read(repo, f))}
    nested = [d for d in lint_dirs if d not in lookup_dirs(comp)]
    noqa = [(h, c) for h, c in noqa if not any(h["path"].startswith(d + "/") for d in nested)]
    if noqa and not OTHER_NOQA.search(said) and not (flake_on and (flake_cfg is None or "select" not in flake_cfg)):
        if (ruff_on or flake_on) and "extend" in (ruff_cfg or {}):
            dead = None  # an inherited ruff config the audit does not follow
        elif ruff_on or flake_on:
            select, ignore, external = [], [], []
            if ruff_on:
                cfg = ruff_cfg or {}
                select = _items(cfg.get("select", RUFF_DEFAULT)) + _items(cfg.get("extend-select", []))
                ignore = _items(cfg.get("ignore", [])) + _items(cfg.get("extend-ignore", []))
                external = _items(cfg.get("external", []))
                for v in ruff_runs:  # a command line's own selectors widen what may run
                    cmd = " ".join(v)
                    select += [c for m in re.finditer(r"--(?:extend-)?select[=\s]+['\"]?([\w,]+)", cmd)
                               for c in m[1].split(",")]
            flake = [] if not flake_on else _items(flake_cfg.get("select", "")) + _items(
                flake_cfg.get("extend-select", ""))
            remedy = "select them plus RUF100 in the ruff config" if ruff_on else "select them in the flake8 config"
            # A code per-file-ignores already ignores for the comment's file is silenced twice
            cfg = ruff_cfg or {}
            per_file = {**(cfg.get("per-file-ignores") or {}), **(cfg.get("extend-per-file-ignores") or {})} \
                if ruff_on else {}
            home = next((d for d in lookup_dirs(comp) if _ruff(repo, d) is not None), ".")

            def dead(code, path):
                rel = path[len(home) + 1:] if home not in (".", "") and path.startswith(home + "/") else path
                if per_file and any(_selects(_redirect(c), _redirect(code), False)
                                    for c in _file_ignored(rel, per_file)):
                    return True
                return (_family(code) is not None and not any(code.startswith(e) for e in external)
                        and not (ruff_on and _ruff_live(code, select, ignore))
                        and not any(code.startswith(s) for s in flake))
        elif not lint_dirs and not _named(said, "ruff") and not _named(said, "flake8"):
            remedy = "run ruff in CI with them selected plus RUF100"

            def dead(code, path):
                return _family(code) is not None
        else:
            dead = None
        found = [(h, [c for c in re.split(r"[\s,]+", codes) if c]) for h, codes in noqa] if dead else []
        found = [(h, cs) for h, cs in found if cs and all(dead(c, h["path"]) for c in cs)]
        if found:
            fams: dict[str, int] = {}
            for _, cs in found:
                for f in {_family(c) for c in cs}:
                    fams[f] = fams.get(f, 0) + 1
            n, m = len(found), len(fams)
            listed = ", ".join(f"{f} {k}" for f, k in sorted(fams.items(), key=lambda kv: (-kv[1], kv[0]))[:6])
            listed += " ..." if m > 6 else ""
            out.append({"kind": "dead_suppression", "component": comp["name"], "components": [comp["name"]],
                        "text": f"{comp['name']}: {n} `noqa` comment{'s' * (n != 1)} name{'s' * (n == 1)} {m} rule "
                                f"famil{'ies' if m != 1 else 'y'} nothing runs ({listed}): {remedy}, or delete the "
                                f"comment{'s' * (n != 1)}",
                        "headline": f"{comp['name']}: {n} `noqa` comment{'s' * (n != 1)} silence{'s' * (n == 1)} "
                                    f"rules nothing runs",
                        "evidence": _where([h for h, _ in found])})
    ignores = [h for h in hits if h["rule"] == "type-ignore" and TYPE_IGNORE_CODE.search(line(h))]
    pyright = _first(repo, comp, _pyright)
    read, left = [], 0
    if ignores and _views(runs, "pyright") and not _named(said, "mypy") and not (
            isinstance(pyright, dict) and pyright.get("enableTypeIgnoreComments") is False):
        # Only comments in files pyright's config reads (include less exclude) count
        from slopdr.adapters import _under
        from slopdr.findings import _pyright_project
        home = next((d for d in lookup_dirs(comp) if _pyright(repo, d) is not None), None)
        proj = _pyright_project(repo, home) if home is not None else None
        read = [h for h in ignores if proj is None or any(_under(h["path"], i) or i == "." for i in proj[0])
                and not any(_under(h["path"], e) for e in proj[1])]
        left = len(ignores) - len(read)
    if read:
        n = len(read)
        note = f"; {left} more sit in files pyright's config leaves out" if left > n else ""
        out.append({"kind": "dead_suppression", "component": comp["name"], "components": [comp["name"]],
                    "text": f"{comp['name']}: {n} `type: ignore[...]` comment{'s' * (n != 1)} name a code, but CI "
                            f"runs pyright and not mypy, which reads each as an ignore of every error on the line, "
                            f"whatever the brackets name{note}: use pyright's own ignore comment naming the rule and "
                            f"set `enableTypeIgnoreComments = false`",
                    "headline": f"{comp['name']}: {n} `type: ignore[...]` comment{'s' * (n != 1)} silence the whole "
                                f"line under pyright",
                    "evidence": _where(read)})
    return out


ESLINT_DISABLE = re.compile(r"eslint-disable(?:-next-line|-line)?\s+([@\w/-]+(?:\s*,\s*[@\w/-]+)*)")
ESLINTRC_JSON = (".eslintrc.json", ".eslintrc")


def typescript_stale(repo: Path, files: list[str], comp: dict, hits: list[dict]) -> list[dict]:
    """For ESLint, only where every config is fully readable: JSON eslintrc files with no `extends` (ESLint
    turns no rule on by itself), no flat config, and CI runs eslint and no oxlint (which reads the same comments).
    An `eslint-disable <rule>` of a rule no config turns on silences nothing."""
    from slopdr import jsonc
    from slopdr.findings import ESLINT_CONFIGS, _read
    mine = owned_files(files, comp)
    runs = _runs(repo, files, comp)
    if not _views(runs, "eslint") or _views(runs, "oxlint"):
        return []
    dirs = {posixpath.dirname(f) for f in mine} | set(lookup_dirs(comp))
    confs = [in_dir(d, n) for d in sorted(dirs) for n in ESLINT_CONFIGS if in_dir(d, n) in set(files)]
    pkg_conf = [p for d in sorted(dirs) if (p := in_dir(d, "package.json")) in set(files)
                and '"eslintConfig"' in _read(repo, p)]
    if not confs or pkg_conf or any(posixpath.basename(c) not in ESLINTRC_JSON for c in confs):
        return []
    on: set[str] = set()
    for c in confs:
        try:
            data = jsonc.loads(_read(repo, c))
        except ValueError:
            return []
        blocks = [data] + [o for o in data.get("overrides", []) if isinstance(o, dict)] if isinstance(data, dict) else []
        if not blocks or any("extends" in b for b in blocks):
            return []
        for b in blocks:
            for rule, level in (b.get("rules") or {}).items():
                lv = level[0] if isinstance(level, list) and level else level
                if lv not in ("off", 0, "0"):
                    on.add(rule)
    texts: dict[str, list[str]] = {}
    found = []
    for h in hits:
        if h["rule"] != "eslint-disable":
            continue
        lines = texts.setdefault(h["path"], _read(repo, h["path"]).splitlines())
        m = ESLINT_DISABLE.search(lines[h["line"] - 1]) if h["line"] <= len(lines) else None
        rules = [r.strip() for r in m[1].split(",")] if m else []
        if rules and not set(rules) & on:
            found.append(h)
    if not found:
        return []
    n = len(found)
    return [{"kind": "dead_suppression", "component": comp["name"], "components": [comp["name"]],
             "text": f"{comp['name']}: {n} `eslint-disable` comment{'s' * (n != 1)} name only rules no ESLint config "
                     f"turns on ({', '.join(confs[:2])}), so {'they silence' if n != 1 else 'it silences'} nothing: "
                     f"delete {'them' if n != 1 else 'it'}, or turn the rules on",
             "headline": f"{comp['name']}: {n} `eslint-disable` comment{'s' * (n != 1)} silence{'s' * (n == 1)} nothing",
             "evidence": _where(found)}]


def checker_reach(name: str, tools: list[str], scopes: list, covers, py: list[str], root: str,
                  excluded: list[str] = ()) -> dict | None:
    """The Python folders of a component (top level under its root, source and tests) that no type checker CI
    runs reaches, by the scopes _partial_scope read; None when every folder is reached. Docs and hidden folders are
    not counted, nor files the checker's own config excludes: it is not configured to read them."""
    from slopdr.adapters import _under
    folders: dict[str, list[str]] = {}
    for f in py:
        if any(_under(f, e) for e in excluded):
            continue
        rel = f[len(root) + 1:] if root not in (".", "") and f.startswith(root + "/") else f
        if "/" in rel and not (top := rel.split("/", 1)[0]).startswith(".") and top not in ("docs", "doc"):
            folders.setdefault(top, []).append(f)
    # a folder of one or two files (a helper script) is no gap worth a line: three or more, as for lint scope
    folders = {d: fs for d, fs in folders.items() if len(fs) >= 3}
    left = {d: fs for d, fs in folders.items() if not any(covers(f, s) for f in fs for s in scopes)}
    if not left or len(left) == len(folders):
        return None
    n = sum(len(fs) for fs in left.values())
    names = ", ".join(f"{d}/" for d in sorted(left, key=lambda d: (-len(left[d]), d)))  # every one
    tool = " and ".join(tools)
    first = min(left, key=lambda d: (-len(left[d]), d))
    return {"kind": "checker_reach", "component": name, "components": [name],
            "text": f"{name}: {tool} in CI check{'s' * (len(tools) == 1)} {len(folders) - len(left)} of {len(folders)} "
                    f"Python folders; unchecked: {names} ({n} file{'s' * (n != 1)}): add them to its paths",
            "headline": f"{name}: {tool} leaves {len(left)} Python folder{'s' * (len(left) != 1)} unchecked",
            "evidence": min(left[first])}


# --- test-runner strictness, tests that cannot fail ---

JEST_OPTIONS = {
    "automock", "bail", "cache", "cacheDirectory", "changedFilesWithAncestor", "changedSince", "ci", "clearMocks",
    "collectCoverage", "collectCoverageFrom", "coverageDirectory", "coveragePathIgnorePatterns", "coverageProvider",
    "coverageReporters", "coverageThreshold", "dependencyExtractor", "detectLeaks", "detectOpenHandles",
    "displayName", "errorOnDeprecated", "extensionsToTreatAsEsm", "fakeTimers", "forceCoverageMatch", "forceExit",
    "globals", "globalSetup", "globalTeardown", "haste", "injectGlobals", "maxConcurrency", "maxWorkers",
    "moduleDirectories", "moduleFileExtensions", "moduleNameMapper", "modulePathIgnorePatterns", "modulePaths",
    "notify", "notifyMode", "openHandlesTimeout", "passWithNoTests", "preset", "prettierPath", "projects",
    "randomize", "reporters", "resetMocks", "resetModules", "resolver", "restoreMocks", "rootDir", "roots", "runner",
    "sandboxInjectedGlobals", "setupFiles", "setupFilesAfterEnv", "showSeed", "silent", "slowTestThreshold",
    "snapshotFormat", "snapshotResolver", "snapshotSerializers", "testEnvironment", "testEnvironmentOptions",
    "testFailureExitCode", "testMatch", "testNamePattern", "testPathIgnorePatterns", "testRegex",
    "testResultsProcessor", "testRunner", "testSequencer", "testTimeout", "transform", "transformIgnorePatterns",
    "unmockedModulePathPatterns", "verbose", "waitForUnhandledRejections", "watchPathIgnorePatterns", "watchPlugins",
    "watchman", "workerIdleMemoryLimit", "workerThreads", "collectCoverageOnlyFrom", "timers", "testURL"}
JEST_CONFIGS = tuple(f"jest.config.{e}" for e in ("js", "ts", "mjs", "cjs", "mts", "cts", "json"))
PLAYWRIGHT_CONFIGS = tuple(f"playwright.config.{e}" for e in ("ts", "js", "mts", "mjs", "cts", "cjs"))
JS_NOISE = re.compile(r"""("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`)|//[^\n]*|/\*.*?\*/""", re.DOTALL)
# an xfail mark and its argument list (one level of nested parentheses), so a `strict=` on a later line is seen
XFAIL = re.compile(r"(?<![\w.])(?:pytest\.)?mark\.xfail\b(\((?:[^()]|\([^()]*\))*\))?")


def _blank(text: str) -> str:
    """JS text with comments and string bodies blanked, offsets kept."""
    return JS_NOISE.sub(lambda m: m[0][0] + " " * (len(m[0]) - 2) + m[0][-1] if m[1] else " " * len(m[0]), text)


def _misspelt_jest(text: str) -> list[tuple[str, str, int]]:
    """(key, the option it looks like, line) for each key of a jest config's top-level object that is no jest option
    but close to one. The top level is the depth most known options sit at."""
    flat = _blank(text)
    depth, keys = 0, []
    for m in re.finditer(r"[{}]|(?<![\w$.])([A-Za-z_]\w*)\s*:(?!:)", flat):
        if m[0] == "{":
            depth += 1
        elif m[0] == "}":
            depth -= 1
        else:
            keys.append((m[1], depth, flat.count("\n", 0, m.start()) + 1))
    # quoted keys (JSON) carry their quotes in the blanked text: read them from the source
    for m in re.finditer(r"""["']([A-Za-z_]\w*)["']\s*:""", text):
        keys.append((m[1], flat[:m.start()].count("{") - flat[:m.start()].count("}"), text.count("\n", 0, m.start()) + 1))
    known = [d for k, d, _ in keys if k in JEST_OPTIONS]
    if not known:
        return []
    top = max(sorted(set(known)), key=known.count)  # ties by name
    return [(k, close[0], ln) for k, d, ln in keys if d == top and k not in JEST_OPTIONS
            and (close := difflib.get_close_matches(k, JEST_OPTIONS, n=1, cutoff=0.85))]


def _pytest_config(repo: Path, comp: dict) -> tuple[dict, str] | None:
    """The options of the pytest config nearest the component (pytest.ini, pyproject, tox.ini, setup.cfg) and its
    path."""
    from slopdr.findings import _read_ini, _read_toml
    for d in lookup_dirs(comp):
        for name, section in (("pytest.ini", "pytest"), (".pytest.ini", "pytest"), ("pyproject.toml", None),
                              ("tox.ini", "pytest"), ("setup.cfg", "tool:pytest")):
            path = repo / d / name
            if not path.is_file():
                continue
            if section is None:
                tool = _read_toml(path).get("tool", {}).get("pytest")
                if isinstance(tool, dict):
                    return {**{k: v for k, v in tool.items() if k != "ini_options"}, **(tool.get("ini_options") or {})}, in_dir(d, name)
            elif (ini := _read_ini(path)) is not None and ini.has_section(section):
                return dict(ini[section]), in_dir(d, name)
    return None


def _strict(value) -> bool:
    return value is True or str(value).strip().lower() in ("true", "1", "yes", "on")


def _pytest_strictness(repo: Path, comp: dict, views: list[list[str]], tests: list[str]) -> dict | None:
    """xfail marks that say nothing of `strict` where neither the config (`xfail_strict`, pytest 9's `strict`) nor
    the CI command makes them strict: a test that starts passing stays green. ponytail: `--strict-markers` is not
    asked for: plugins register most markers, and pytest already warns on an unknown one."""
    from slopdr.findings import _read
    got = _pytest_config(repo, comp)
    cfg, where = got if got else ({}, None)
    said = " ".join(w for v in views for w in v) + " " + str(cfg.get("addopts", ""))
    if _strict(cfg.get("strict", False)) or _strict(cfg.get("xfail_strict", False)) or re.search(
            r"xfail_strict\s*=\s*(?:true|1)", said, re.IGNORECASE):
        return None
    loose, first = 0, None
    for f in tests:
        text = _read(repo, f)
        for m in XFAIL.finditer(text) if "xfail" in text else ():
            if "strict" not in (m[1] or ""):
                loose += 1
                first = first or f"{f}:{text.count(chr(10), 0, m.start()) + 1}"
    if not loose:
        return None
    return {"kind": "runner_strictness", "component": comp["name"], "components": [comp["name"]],
            "text": f"{comp['name']}: {loose} pytest `xfail` mark{'s' * (loose != 1)} stay{'s' * (loose == 1)} green "
                    f"once the test passes (no `xfail_strict`): set `xfail_strict = true` in "
                    f"{where or 'the pytest config'}",
            "headline": f"{comp['name']}: pytest in CI lets {loose} non-strict xfail mark{'s' * (loose != 1)} pass",
            "evidence": first}


def _js_strictness(repo: Path, files: list[str], comp: dict, runs) -> list[dict]:
    from slopdr.findings import _read, test_file
    listed = set(files)
    mine = owned_files(files, comp)
    owned = set(mine)  # CI's runs are shared: each config or package is named for the component that owns it
    out = []
    # jest --passWithNoTests: with tests it hides a pattern that matches none; without, CI tests nothing
    pwnt = {}
    for cmd, cwd in runs:
        for seg in segments(cmd):
            if (v := tool_at(seg, "jest")) is not None and "--passWithNoTests" in v and in_dir(
                    posixpath.normpath(cwd or "."), "package.json") in owned:
                pwnt.setdefault(posixpath.normpath(cwd or "."), v)
    if pwnt:
        dirs = sorted(pwnt)
        with_tests = [d for d in dirs if any(test_file(f) and (d == "." or f.startswith(d + "/")) for f in mine)]
        where = next((f"{p}:{i}" for d in dirs if (p := in_dir(d, "package.json")) in listed
                      for i, ln in enumerate(_read(repo, p).splitlines(), 1) if "--passWithNoTests" in ln), None)
        none = len(dirs) - len(with_tests)
        out.append({"kind": "runner_strictness", "component": comp["name"], "components": [comp["name"]],
                    "text": f"{comp['name']}: jest runs with `--passWithNoTests` in CI in {len(dirs)} "
                            f"place{'s' * (len(dirs) != 1)} ({len(with_tests)} with test files, where it hides a "
                            f"test pattern that matches nothing; {none} with none, where CI tests nothing): drop the "
                            f"flag, and the test script where there are no tests",
                    "headline": f"{comp['name']}: jest passes with no tests in CI (`--passWithNoTests`)",
                    "evidence": where or dirs[0]})
    # jest config keys that are no jest option (a misspelt one is ignored with a warning)
    jest_dirs = {posixpath.normpath(cwd or ".") for cmd, cwd in runs for seg in segments(cmd)
                 if tool_at(seg, "jest") is not None}
    bad = []
    for d in sorted(jest_dirs):
        for c in (in_dir(d, n) for n in JEST_CONFIGS):
            if c in owned:
                bad += [(c, *b) for b in _misspelt_jest(_read(repo, c))]
        pkg = in_dir(d, "package.json")
        if pkg in owned:
            try:
                jest = json.loads(_read(repo, pkg)).get("jest")
            except (ValueError, AttributeError):
                jest = None
            if isinstance(jest, dict):
                lines = _read(repo, pkg).splitlines()
                bad += [(pkg, k, close[0], next((i for i, ln in enumerate(lines, 1) if f'"{k}"' in ln), 1))
                        for k in jest if k not in JEST_OPTIONS
                        and (close := difflib.get_close_matches(k, JEST_OPTIONS, n=1, cutoff=0.85))]
    if bad:
        named = ", ".join(f"`{k}` (did you mean `{close}`?)" for _, k, close, _ in bad[:3])
        out.append({"kind": "runner_strictness", "component": comp["name"], "components": [comp["name"]],
                    "text": f"{comp['name']}: {len(bad)} jest config key{'s' * (len(bad) != 1)} jest does not know, "
                            f"so {'they are' if len(bad) != 1 else 'it is'} ignored: {named}: fix the spelling",
                    "headline": f"{comp['name']}: jest ignores a misspelt config key",
                    "evidence": f"{bad[0][0]}:{bad[0][3]}"})
    # playwright without forbidOnly: a stray test.only makes CI run that one test
    for cmd, cwd in runs:
        for seg in segments(cmd):
            if (v := tool_at(seg, "playwright")) is None or "test" not in v[1:2]:
                continue
            d = posixpath.normpath(cwd or ".")
            named = next((w.partition("=")[2] or (v[i + 1] if i + 1 < len(v) else "") for i, w in enumerate(v)
                          if w.partition("=")[0] in ("--config", "-c")), None)
            conf = posixpath.normpath(posixpath.join(d, named)) if named else next(
                (c for n in PLAYWRIGHT_CONFIGS if (c := in_dir(d, n)) in listed), None)
            if conf in owned and "forbidOnly" not in _read(repo, conf) and conf not in {f["evidence"] for f in out}:
                out.append({"kind": "runner_strictness", "component": comp["name"], "components": [comp["name"]],
                            "text": f"{comp['name']}: {conf} has no `forbidOnly`, so a stray `test.only` makes CI run "
                                    f"that one test and pass: add `forbidOnly: !!process.env.CI`",
                            "headline": f"{comp['name']}: Playwright in CI allows `test.only`",
                            # common (half the Playwright repos sampled): it follows the repo's own gaps
                            "evidence": conf, "informational": True})
    return out


RESULT_FAIL = ("ok", "success", "succeeded", "passed")
BROAD = {"Exception", "BaseException"}


def _is_skip(node) -> bool:
    f = node.func if isinstance(node, ast.Call) else None
    return isinstance(f, ast.Attribute) and (f.attr == "skip" and isinstance(f.value, ast.Name) and f.value.id == "pytest"
                                             or f.attr == "skipTest")


def _failure_test(test) -> bool:
    """`<x>.returncode != 0`, `<x>.returncode` (truthy), `not ok`/`not success`: a branch taken when a run failed."""
    def rc(n):
        return isinstance(n, ast.Attribute) and n.attr == "returncode"
    if rc(test):
        return True
    if isinstance(test, ast.Compare) and rc(test.left) and len(test.ops) == 1 and isinstance(
            test.ops[0], (ast.NotEq, ast.Gt)) and isinstance(c := test.comparators[0], ast.Constant) and c.value == 0:
        return True
    return isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not) and isinstance(
        test.operand, ast.Name) and test.operand.id in RESULT_FAIL


def _caught(handler: ast.ExceptHandler) -> set[str]:
    t = handler.type
    items = t.elts if isinstance(t, ast.Tuple) else [t] if t is not None else []
    return {n.id if isinstance(n, ast.Name) else n.attr if isinstance(n, ast.Attribute) else "?" for n in items}


def _own_names(tree, pkgs: set[str]) -> set[str]:
    """The names a test module binds from the project's own packages (`from shop.cart import add`, `import shop`)
    or by a relative import."""
    names = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            names |= {a.asname or a.name.split(".")[0] for a in n.names if a.name.split(".")[0] in pkgs}
        elif isinstance(n, ast.ImportFrom) and (n.level or (n.module or "").split(".")[0] in pkgs):
            names |= {a.asname or a.name for a in n.names if a.name != "*"}
    return names


RUN_CALLS = {"run", "check_output", "check_call", "call", "Popen", "invoke", "create_subprocess_exec"}
# a skip whose message says it probes the environment: a tool, service, platform or privilege
PROBE = re.compile(r"(?i)\bnot (?:available|installed|found|supported|running|reachable|present|configured)|"
                   r"unavailable|unsupported|\brequires?\b|\bneeds?\b|permission|privilege|\broot\b|\bsudo\b|"
                   r"\bcannot\b|can't|could not|\bno such\b|\bmissing\b|docker|network|offline|internet|platform|"
                   r"\bwindows\b|\bmacos\b|\blinux\b|timed? ?out|\bgpu\b|cuda")
# a helper or fixture that sets up or probes the environment
PROBE_FUNC = re.compile(r"^_*(?:skip|require|has_|have_|check_|ensure|can_|is_available|available|setup|setUp)")


def _root(node):
    while isinstance(node, (ast.Attribute, ast.Call, ast.Subscript)):
        node = node.func if isinstance(node, ast.Call) else node.value
    return node.id if isinstance(node, ast.Name) else None


def _argv_own(arg, pkgs: set[str], scripts: set[str]) -> bool:
    if isinstance(arg, (ast.List, ast.Tuple)):
        words = [e.value for e in arg.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
    else:
        words = arg.value.split() if isinstance(arg, ast.Constant) and isinstance(arg.value, str) else []
    if words and posixpath.basename(words[0]) in scripts:
        return True
    return any(w == "-m" and i + 1 < len(words) and words[i + 1].split(".")[0] in pkgs for i, w in enumerate(words))


def _under_test(call: ast.Call, own: set[str], pkgs: set[str], scripts: set[str]) -> bool:
    """The call runs the project's own code: a function it imports from its own packages, its console script or
    `python -m <its package>` in a subprocess, or its CLI object in a runner's `invoke`."""
    if _root(call.func) in own:
        return True
    f = call.func
    name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""
    if name not in RUN_CALLS or not call.args:
        return False
    return _argv_own(call.args[0], pkgs, scripts) or name == "invoke" and _root(call.args[0]) in own


def _failure_skips(tree, pkgs: set[str] = frozenset(), scripts: set[str] = frozenset()) -> list[int]:
    """Lines of `pytest.skip(...)`/`self.skipTest(...)` reached where the code under test failed: in a
    bare `except` or one catching `Exception` whose `try` calls the project's own code (_under_test), or under a
    test of a failed run (`r.returncode != 0`, `not ok`) whose result such a call assigned. A probe of the
    environment (an import, a binary, a service, a platform: any call that is not the project's code, a fixture or
    a skip_/require_ helper, a message saying "not available") is never counted, nor what the audit cannot tie to
    the project's code. A specific error (OSError for symlinks) is a probe too."""
    own = _own_names(tree, pkgs)
    if not own and not scripts:
        return []
    lines, if_guard = [], {}

    def calls(nodes):
        return [c for n in nodes for c in ast.walk(n) if isinstance(c, ast.Call)]

    def before(parent, child):  # the statements before `child` in the list of `parent` that holds it
        for field in ("body", "orelse", "finalbody"):
            stmts = getattr(parent, field, None)
            if isinstance(stmts, list) and child in stmts:
                return stmts[:stmts.index(child)]
        return []

    def assigned(stmts, var):  # the calls of the last statement before the test that binds `var`
        for s in reversed(stmts):
            targets = s.targets if isinstance(s, ast.Assign) else [s.target] if isinstance(s, ast.AnnAssign) else []
            if any(isinstance(t, ast.Name) and t.id == var for t in targets):
                return calls([s.value]) if s.value is not None else []
        return []

    def var_of(test):
        n = test.left if isinstance(test, ast.Compare) else test.operand if isinstance(test, ast.UnaryOp) else test
        n = n.value if isinstance(n, ast.Attribute) else n
        return n.id if isinstance(n, ast.Name) else None

    def probe_fn(fn):
        return fn is not None and (PROBE_FUNC.match(fn.name) is not None or any(
            "fixture" in ast.unparse(d) for d in fn.decorator_list))

    def walk(node, guard, fn):
        for child in ast.iter_child_nodes(node):
            g, f = guard, fn
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                g, f = None, child
            elif isinstance(child, (ast.ClassDef, ast.Lambda)):
                g = None
            elif isinstance(child, ast.ExceptHandler) and isinstance(node, ast.Try) and (
                    child.type is None or _caught(child) <= BROAD):
                g = guard or calls(node.body)
            elif isinstance(node, ast.If) and child in node.body and id(node) in if_guard:
                g = if_guard[id(node)] or guard
            if isinstance(child, ast.If) and _failure_test(child.test) and (v := var_of(child.test)):
                if_guard[id(child)] = assigned(before(node, child), v)
            if isinstance(child, ast.Call) and _is_skip(child) and g and not probe_fn(f) and not (
                    PROBE.search(" ".join(ast.unparse(a) for a in [*child.args, *child.keywords]))) \
                    and any(_under_test(c, own, pkgs, scripts) for c in g):
                lines.append(child.lineno)
            walk(child, g, f)
    walk(tree, None, None)
    return lines


IMPORTORSKIP = re.compile(r"""importorskip\(\s*["']([\w.]+)["']|find_spec\(\s*["']([\w.]+)["']\s*\)\s*is\s+None""")


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "_", name).lower()


def _dist(req: str) -> str:
    return _norm(re.split(r"[\s\[<>=!~;@(]", req.strip(), maxsplit=1)[0])


def _lock_closure(lock: dict, root: str, have: set[str], extras: set[str]) -> set[str]:
    """The packages uv.lock installs from the project with these extras: its dependencies, every dev group, and what
    each of those depends on (all of a dependency's own extras too)."""
    pkgs = {_norm(p.get("name", "")): p for p in lock.get("package", []) if isinstance(p, dict)}

    def deps(p, own_extras):
        out = list(p.get("dependencies") or [])
        for group, items in (p.get("optional-dependencies") or {}).items():
            out += items if own_extras is None or group in own_extras else []
        for items in (p.get("dev-dependencies") or {}).values() if own_extras is not None else ():
            out += items
        return [_norm(d["name"]) for d in out if isinstance(d, dict) and "name" in d]
    seen = set()
    todo = deps(pkgs.get(root, {}), extras) + [h for h in have if h in pkgs]
    while todo:
        n = todo.pop()
        if n not in seen:
            seen.add(n)
            todo += deps(pkgs.get(n, {}), None)
    return seen


def _extras_skips(repo: Path, files: list[str], comp: dict, runs, tests: list[str]) -> dict | None:
    """Test files that skip on a package only an extra of the project provides, where no CI install line
    installs that extra. Only with a PEP 621 pyproject, a recognised install line, and no tox, nox or hatch (which
    install their own), and a uv.lock beside the pyproject: a package another installed dependency pulls in is
    installed too (every dependency group, and every extra of a dependency, counted as installed)."""
    from slopdr.findings import _read, _read_toml
    pyproject = next((p for d in lookup_dirs(comp) if (p := in_dir(d, "pyproject.toml")) in set(files)), None)
    project = _read_toml(repo / pyproject).get("project", {}) if pyproject else {}
    extras = project.get("optional-dependencies") or {}
    if not isinstance(extras, dict) or not extras:
        return None
    # installs are no check, so CI's runs leave them out: read them from the CI and task-runner files' lines
    from slopdr.findings import _ci_commands
    # Container build files install too (an image CI's tests run in); a container CI runs whose build
    # file is not in the repo is an install the audit cannot read: no claim
    ci_text = _ci_commands(repo, files)[1]
    images = [f for f in files if re.fullmatch(r"(?:[\w.-]*\.)?(?:Dockerfile|Containerfile)(?:\.[\w.-]+)?",
                                               posixpath.basename(f), re.IGNORECASE)]
    if not images and re.search(r"(?<![\w-])docker(?:\s+compose|-compose)?\s+(?:build|run|compose|pull)|"
                                r"^\s*container:", ci_text + "\n" + "\n".join(
                                    _read(repo, f) for f in files if f.startswith(".github/workflows/")), re.MULTILINE):
        return None
    cmds = [cmd for cmd, _ in runs] + ci_text.splitlines() + [
        ln for f in files if f in (".gitlab-ci.yml", "Makefile", "justfile") or f.endswith(".sh") or f in images
        for ln in re.sub(r"\\\r?\n", " ", _read(repo, f)).splitlines()]
    if any(runs_any(c, [t]) for c in cmds for t in ("tox", "nox", "hatch", "pdm")) or any(
            "--all-extras" in c for c in cmds):
        return None
    installed, seen = set(), False
    for c in cmds:
        for seg in segments(c):
            if not re.search(r"(?<![\w-])(?:pip\s+install|uv\s+sync|uv\s+run|poetry\s+install)(?![\w-])", seg):
                continue
            seen = True
            installed |= {x.strip() for m in re.finditer(r"\.\[([\w,\s-]+)\]", seg) for x in m[1].split(",")}
            installed |= {m[1] for m in re.finditer(r"(?:--extras?|-E)[=\s]+['\"]?([\w-]+)", seg)}
            installed |= {_norm(w) for w in seg.split()[2:] if re.fullmatch(r"[A-Za-z][\w.-]*", w)}
    if not seen:
        return None
    self_name = _norm(str(project.get("name", "")))
    # an extra naming the project's own extras installs them too (`all = ["pkg[a,b]"]`)
    todo = [e for e in extras if _norm(e) in {_norm(i) for i in installed}]
    done = set()
    while todo:
        e = todo.pop()
        if e in done or e not in extras:
            continue
        done.add(e)
        for req in extras[e]:
            if _dist(req) == self_name and (m := re.search(r"\[([^\]]+)\]", req)):
                todo += [x.strip() for x in m[1].split(",")]
    have = {_dist(r) for r in project.get("dependencies") or []} | {_dist(r) for e in done for r in extras[e]}
    have |= installed
    groups = _read_toml(repo / pyproject).get("dependency-groups") or {}
    have |= {_dist(r) for g in groups.values() if isinstance(g, list) for r in g if isinstance(r, str)}
    reqs = " ".join(_read(repo, f) for f in files if re.search(r"requirements[^/]*\.(?:txt|in)$", f))
    have |= {_norm(w) for w in re.findall(r"(?m)^\s*([A-Za-z][\w.-]*)", reqs)}
    lock = in_dir(posixpath.dirname(pyproject) or ".", "uv.lock")
    if lock not in set(files):
        return None  # what the dependencies pull in is not known
    have |= _lock_closure(_read_toml(repo / lock), self_name, have, done)
    only = {_dist(r): e for e, reqs_ in extras.items() for r in reqs_ if isinstance(r, str)}
    hits: dict[str, list[str]] = {}
    for f in tests:
        for m in IMPORTORSKIP.finditer(_read(repo, f)):
            mod = _norm((m[1] or m[2]).split(".")[0])
            if mod in only and mod not in have and mod != self_name:
                hits.setdefault(only[mod], []).append(f)
    if not hits:
        return None
    extra, where = max(hits.items(), key=lambda kv: len(set(kv[1])))
    paths = sorted(set(where))
    n = len(paths)
    more = f" (and {len(hits) - 1} more extra{'s' * (len(hits) > 2)})" if len(hits) > 1 else ""
    return {"kind": "cannot_fail", "component": comp["name"], "components": [comp["name"]],
            "text": f"{comp['name']}: {n} test file{'s' * (n != 1)} skip in CI because the `{extra}` extra is never "
                    f"installed{more} ({', '.join(paths[:3])}{' ...' if n > 3 else ''}): install it in CI "
                    f"(`pip install -e .[{extra}]` or `uv sync --extra {extra}`)",
            "headline": f"{comp['name']}: {n} test file{'s' * (n != 1)} skip in CI (the `{extra}` extra is never "
                        f"installed)",
            "evidence": paths[0]}


def _own_code(repo: Path, files: list[str], comp: dict, mine: list[str]) -> tuple[set[str], set[str]]:
    """The component's own top-level packages (a folder with `__init__.py` whose parent is no package, tests
    aside; the project's name too) and its console scripts (pyproject `[project.scripts]`)."""
    from slopdr.findings import _read_toml
    inits = {posixpath.dirname(f) for f in mine if posixpath.basename(f) == "__init__.py"}
    pkgs = {posixpath.basename(d) for d in inits if d and posixpath.dirname(d) not in inits}
    pkgs -= {"tests", "test", "testing"}
    scripts = set()
    for d in lookup_dirs(comp):
        if (p := in_dir(d, "pyproject.toml")) in set(files):
            project = _read_toml(repo / p).get("project", {})
            if isinstance(project.get("name"), str):
                pkgs.add(_norm(project["name"]))
            scripts |= set(project.get("scripts") or {})
            break
    return pkgs, scripts


def collect(repo: Path, files: list[str], comps: dict, result: dict) -> list[dict]:
    """Test-runner strictness and cannot-fail findings, each for a test runner CI runs on the component."""
    from slopdr.findings import _read, test_file
    out = []
    for c in result["components"]:
        comp = comps.get(c["name"])
        if comp is None:
            continue
        runs = _runs(repo, files, comp)
        mine = owned_files(files, comp)
        if comp["stack"] == "python":
            views = _views(runs, "pytest")
            tests = [f for f in mine if f.endswith(".py") and test_file(f)]
            if not views or not tests:
                continue
            if found := _pytest_strictness(repo, comp, views, tests):
                out.append(found)
            skips = []
            pkgs, scripts = _own_code(repo, files, comp, mine)
            for f in tests:
                text = _read(repo, f)
                if "skip" not in text:
                    continue
                try:
                    skips += [f"{f}:{n}" for n in _failure_skips(ast.parse(text), pkgs, scripts)]
                except (SyntaxError, ValueError):
                    continue
            if skips:
                n = len(skips)
                spread = len({s.rsplit(":", 1)[0] for s in skips})
                out.append({"kind": "cannot_fail", "component": comp["name"], "components": [comp["name"]],
                            "text": f"{comp['name']}: {n} test skip{'s' * (n != 1)} run{'s' * (n == 1)} where the "
                                    f"code under test failed (in an `except`, or after a failed run), so the test "
                                    f"cannot fail ({', '.join(skips[:3])}{' ...' if n > 3 else ''}): let the error "
                                    f"fail the test, or call `pytest.fail`",
                            "headline": f"{comp['name']}: {n} test{'s' * (n != 1)} skip instead of failing",
                            "evidence": skips[0],
                            # A lead only when three or more files show it
                            **({} if spread >= 3 else {"group": 4})})
            if found := _extras_skips(repo, files, comp, runs, tests):
                out.append(found)
        elif comp["stack"] == "typescript":
            out += _js_strictness(repo, files, comp, runs)
    return out
