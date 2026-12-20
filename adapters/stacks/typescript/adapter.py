"""TypeScript stack: ESLint, Oxlint, Biome or xo for lint, tsc for types. Reads files only; never runs a tool."""
import fnmatch
import functools
import itertools
import json
import posixpath
import re
import shlex
import subprocess
from pathlib import Path, PurePosixPath

from slopdr import jsonc
from slopdr.check import list_files
from slopdr.adapters import (_glob_free, _members, ancestors, ast_grep_rules, banned_api_rules, below_root, ci_runs,
                             command_reaches, component_roots, in_dir, lookup_dirs, owned_files, runs_any, runs_token,
                             ran, segments, tool_at, ts_reaches)
from slopdr.adapters import command_words, words_of  # the prefilter in facts
from slopdr.adapters import _listed, _under, filtered_away, known_dir  # scope before credit
from slopdr.adapters import _dirs  # once per file list
from slopdr.adapters import _view_targets  # the projects a tsc command line names
from slopdr.adapters import turbo_skips_root  # turbo runs a root script only as `//#task`
from slopdr.adapters import JS_TEST_FILE
from slopdr.adapters import NEXT_CONFIGS, _next_build
from slopdr.adapters import shown
from slopdr.adapters import _tsup, stages
from slopdr.adapters import TSC_LIKE, _flag_values
from slopdr.adapters import _per_list

_REPO_WIDE: dict = {}


def _once(files: list[str], repo, key: tuple, make):
    """An answer about the whole repository (797 components took 13 minutes without it) that each
    component's facts would work out again, kept once per audit file list (by its identity, like _listed)."""
    store = _per_list(_REPO_WIDE, files, dict)
    k = (str(repo), *key)
    if k not in store:
        store[k] = make()
    return store[k]

RUNNERS = ["npm run", "pnpm run", "pnpm", "yarn", "yarn run", "bun run"]
# Oxlint's own config names (oxc.rs, "Configuration"), plus the undotted name a `-c` flag may point at
OXLINT = (".oxlintrc.json", ".oxlintrc.jsonc", "oxlint.config.ts", "oxlint.config.mts", "oxlintrc.json")
# a vite-plus config, whose `lint` block configures Oxlint (viteplus.dev, "Lint")
# xo's own config (github.com/xojs/xo, "Config"): a flat xo.config.*, a legacy .xo-config*, or package.json "xo"
XO = re.compile(r"xo\.config\.(js|cjs|mjs|ts)|\.xo-config(\.(json|js|cjs))?")
VITE = re.compile(r"vite\.config\.(ts|js|mts|mjs|cts|cjs)")
# vite-plus's `vp lint` runs Oxlint, and `vp check` formats, lints and type-checks (viteplus.dev, "Lint", "Check")
VP_LINT = re.compile(r"(?<![\w./-])vp\s+(?:lint|check)\b")
SEGMENT = re.compile(r"&&|\|\||[;|\n]")
RUN_ALL = {"npm-run-all", "npm-run-all2", "run-s", "run-p"}
TURBO_OTHER = {"prune", "login", "logout", "link", "unlink", "gen", "generate", "daemon", "ls", "query", "info",
               "boundaries", "telemetry", "scan", "docs", "bin", "completion", "devtools", "get-mfe-port"}
TURBO_VALUED = {"--filter", "-F", "--concurrency", "--cache-dir", "--cwd", "--env-mode", "--output-logs",
                "--log-order", "--cache", "--summarize", "--ui", "--log-prefix", "--profile", "--graph"}


def _words(segment: str) -> list[str]:
    return words_of(segment)  # shlex.split, else split on spaces: memoized there, a fresh list here


def _csv(value: str) -> list[str]:
    return [v for v in value.split(",") if v]


# nx's own commands: any other first word is a target (`nx test app`)
NX_COMMANDS = {"run", "run-many", "affected", "show", "graph", "reset", "daemon", "format", "format:check",
               "format:write", "migrate", "report", "list", "init", "generate", "g", "add", "release", "sync",
               "sync:check", "connect", "login", "logout", "watch", "exec", "repair", "import", "mcp", "view-logs",
               "start-ci-run", "stop-all-agents", "fix-ci", "record", "print-affected", "dep-graph", "help"}


def _nx(args: list[str]) -> tuple[list[str], str | tuple | None] | None:
    """(targets, projects) of `nx affected|run-many -t ...`, `nx run project:target` or `nx <target> <project>`,
    else None (another nx command, which runs no package target the audit follows). projects: None for every
    project, a name, or the (named, excluded) sets of `-p a,b` / `--projects` and `--exclude`; a
    pattern that is no plain name (a glob, a `tag:`, a directory) is not read, and names every project."""
    if not args:
        return None
    sub, rest = args[0], args[1:]
    if sub.startswith("affected:"):  # the legacy affected:<target> form
        return [sub.split(":", 1)[1]], None
    if sub in ("affected", "run-many"):
        got, i = {"-t": [], "-p": [], "--exclude": []}, 0
        while i < len(rest):
            flag, eq, value = rest[i].partition("=")
            i += 1
            key = {"--target": "-t", "--targets": "-t", "--projects": "-p", "--project": "-p"}.get(flag, flag)
            if key not in got:
                continue
            if eq:
                got[key] += _csv(value)
                continue
            while i < len(rest) and not rest[i].startswith("-"):  # `-t lint test build` and `-t lint,test`
                got[key] += _csv(rest[i])
                i += 1
        named, excluded = ({v.strip("'\"") for v in got[k]} for k in ("-p", "--exclude"))
        plain = not any(c in v for v in named | excluded for c in "*:!{$") and not any(
            "/" in v and not v.startswith("@") for v in named | excluded)
        return got["-t"], (frozenset(named), frozenset(excluded)) if plain and (named or excluded) else None
    if sub == "run":
        project, _, target = next((w for w in rest if not w.startswith("-")), "").partition(":")
        return ([target], project) if target else None
    if sub not in NX_COMMANDS and not sub.startswith("-") and rest and not rest[0].startswith("-") \
            and not any(c in rest[0] for c in "*:{$"):
        return [sub], rest[0]  # `nx test app`: the target of one project
    return None


def _turbo(args: list[str]) -> tuple[list[str], list[str] | None] | None:
    """(tasks, filters) of `turbo run a b`, `turbo a b` or `turbo watch a b` (a `pkg#task` names the task), else
    None. filters: the values of its `--filter` / `-F` flags as written, or None when it has none."""
    if args and args[0] in ("run", "watch"):
        args = args[1:]
    elif not args or args[0] in TURBO_OTHER:
        return None
    tasks, filters, i = [], [], 0
    while i < len(args):
        word = args[i]
        i += 1
        if word == "--":
            break
        if word.startswith("${{"):  # a workflow expression (flags a matrix adds) is no task: skip to its end
            while not word.endswith("}}") and i < len(args):
                word, i = args[i], i + 1
            continue
        if "$(" in word:
            # A command substitution (`turbo build $(jq ...)`) adds filters the audit cannot
            # read: no task, and the package filter is unread (SUBST). ponytail: parens counted, quotes not
            depth = word.count("(") - word.count(")")
            while depth > 0 and i < len(args):
                word, i = args[i], i + 1
                depth += word.count("(") - word.count(")")
            filters.append(SUBST)
            continue
        if word.startswith("-"):
            flag, eq, value = word.partition("=")
            if flag in ("--filter", "-F"):
                filters.append(value if eq else args[i] if i < len(args) else "")
            i += word in TURBO_VALUED
            continue
        tasks.append(word.rpartition("#")[2])
    return tasks, filters or None


def _invocations(text: str) -> list[tuple[str, list[str], str | None, str]]:
    """(the command as written, targets, project or None, runner words such as "nx affected" or "turbo run") of
    each Nx or turbo run in a script or CI command."""
    out = []
    for seg in segments(text):
        for name, parse in (("nx", _nx), ("turbo", _turbo)):
            words = ran(seg, {name})
            at = 0 if words else None
            if at is not None and (got := parse(words[at + 1:])) and got[0]:
                sub = words[at + 1].split(":")[0] if at + 1 < len(words) else ""
                out.append((seg.strip(), *got, name + (f" {sub}" if sub in ("affected", "run-many", "run", "watch")
                                                       else "")))
    return out


SOURCES = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs", ".vue", ".svelte", ".astro")


def _oxlint_ignores(text: str, config_dir: str, path: str) -> bool:
    """An Oxlint config's ignorePatterns leave out the file: gitignore-style globs rooted at the config's
    directory (oxc.rs config reference), the last pattern matching a path deciding, a folder by folder: a `!`
    pattern takes a path back in, never one under a folder left out. A pattern spread from another
    config is not read."""
    rel = path if config_dir == "." else path[len(config_dir) + 1:] if path.startswith(config_dir + "/") else None
    if rel is None:
        return False
    pats = _ox_ignore_rx(text)
    parts = rel.split("/")
    for k in range(1, len(parts) + 1):
        here, is_dir, state = "/".join(parts[:k]), k < len(parts), False
        for neg, rx, dir_only in pats:
            if (is_dir or not dir_only) and rx.match(here):
                state = not neg
        if state:
            return True
    return False


@functools.cache  # a pure function of the config text, asked per file
def _ox_ignore_rx(text: str) -> list[tuple[bool, re.Pattern, bool]]:
    """(negated, regex of one path, folders only) per ignore pattern, in order."""
    text = _mask(text, brackets=False)  # JSONC comments hold no pattern
    found = re.search(r"""["']?ignorePatterns["']?\s*:\s*\[(.*?)\]""", text, re.DOTALL)
    out = []
    # each whole string (`"!**/pages/api/*"` is one pattern, never re-paired with the next)
    for glob in [s[2] for s in STRING.finditer(found[1]) if s[2]] if found else []:
        neg = glob.startswith("!")
        glob = glob[1:] if neg else glob
        anchored = "/" in glob.rstrip("/")
        body = re.escape(glob.strip("/")).replace(r"\*\*/", "(.*/)?").replace(r"\*\*", ".*").replace(
            r"\*", "[^/]*").replace(r"\?", "[^/]")
        if body:
            out.append((neg, re.compile(("^" if anchored else "^(.*/)?") + body + "$"), glob.endswith("/")))
    return out


DECLARATION = re.compile(r"\.d\.[cm]?ts$")
# a file's first bytes saying it is generated (a router's routeTree.gen.ts: "automatically generated")
GENERATED_HEAD = ("do not edit", "@generated", "autogenerated", "automatically generated")


def _oxlint_ignores_all(repo: Path, text: str, config: str, src: list[str]) -> bool:
    """The Oxlint config's ignorePatterns leave out every one of the files, or all but declaration files and
    generated ones (code nobody writes by hand: payload app-tanstack), when they leave out at least one."""
    if not any(not neg for neg, _, _ in _ox_ignore_rx(text)):  # no pattern leaves out a file: skip the walk
        return False
    d = str(PurePosixPath(config).parent)
    left = [f for f in src if not _oxlint_ignores(text, d, f)]
    if not src or len(left) == len(src):
        return False

    def generated(f: str) -> bool:
        try:
            with open(Path(repo) / f, "rb") as fh:
                head = fh.read(1024).decode("utf-8", "replace").lower()
        except OSError:
            return False
        return any(g in head for g in GENERATED_HEAD)
    return all(DECLARATION.search(f) or generated(f) for f in left)


def _ox_rule_off(value) -> bool:
    value = value[0] if isinstance(value, list) and value else value
    return value in ("off", "allow", 0)


def _ox_no_rules(text: str, config: str, src: list[str]) -> bool:
    """A JSON Oxlint config that switches every category off (`correctness`, on by default, and
    each one it names), extends nothing, and sets no rule on for any of the files (top-level `rules`, or an
    `overrides` block whose `files`, less `excludeFiles`, match one): it lints them with no rule at all."""
    try:
        data = _json_text(text) if config.endswith((".json", ".jsonc")) else None
    except ValueError:
        return False
    cats = data.get("categories") if isinstance(data, dict) else None
    if not isinstance(cats, dict) or "correctness" not in cats or data.get("extends") or not all(
            _ox_rule_off(v) for v in cats.values()):
        return False

    def on(rules) -> bool:
        return isinstance(rules, dict) and not all(_ox_rule_off(v) for v in rules.values())

    if on(data.get("rules")):
        return False
    d = str(PurePosixPath(config).parent)
    for block in data.get("overrides") if isinstance(data.get("overrides"), list) else []:
        if not isinstance(block, dict) or not on(block.get("rules")):
            continue
        globs, out = ([g for g in block.get(k) or [] if isinstance(g, str)] if isinstance(block.get(k), list) else []
                      for k in ("files", "excludeFiles"))
        if any(_ignored(globs, d, f, False) and not _ignored(out, d, f, False) for f in src):
            return False
    return True


@functools.cache  # a pure function of its glob, asked per file
def _biome_glob(glob: str, v1: bool) -> re.Pattern:
    """A Biome glob as a regex over paths relative to the config's directory (biomejs.dev, "Glob syntax"; upgrade
    guide): in Biome 2 `*` stays in one segment and `**` is any number of whole segments; Biome 1 put `**/` in
    front of every glob and let `*` cross `/`."""
    glob = glob.removeprefix("./")
    if v1 and not glob.startswith("**"):
        glob = "**/" + glob
    out, i = "", 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif glob.startswith("**", i):
            out, i = out + ".*", i + 2
        elif glob[i] == "*":
            out, i = out + (".*" if v1 else "[^/]*"), i + 1
        elif glob[i] == "?":
            out, i = out + "[^/]", i + 1
        elif glob[i] in "{,}":
            out, i = out + {"{": "(?:", ",": "|", "}": ")"}[glob[i]], i + 1
        else:
            out, i = out + re.escape(glob[i]), i + 1
    return re.compile(out.rstrip("/") + "$")


def _biome_covers(config, config_dir: str, path: str) -> bool:
    """Biome processes the file: `files` and then `linter` each let it through. Biome 2 `includes` (`!` and `!!`
    exclude; the last matching pattern wins; a directory pattern decides its contents) or Biome 1 `include` /
    `ignore`. A config that cannot be read covers everything."""
    rel = path if config_dir == "." else path[len(config_dir) + 1:]
    steps = [rel[:i] for i, c in enumerate(rel) if c == "/"] + [rel]  # each parent directory, then the file
    for section in ("files", "linter"):
        part = config.get(section) if isinstance(config, dict) else None
        if not isinstance(part, dict):
            continue
        v2, inc, ign = ([g for g in part[k] if isinstance(g, str)] if isinstance(part.get(k), list) else None
                        for k in ("includes", "include", "ignore"))
        if v2 is not None:
            rules = [(not g.startswith("!"), _biome_glob(g.lstrip("!"), False)) for g in v2]
        else:
            if inc is None and ign is None:
                continue
            rules = ([(True, _biome_glob(g, True)) for g in inc] if inc is not None else [(True, re.compile(".*"))]
                     ) + [(False, _biome_glob(g, True)) for g in ign or ()]
        state = None
        for step in steps:
            hit = next((keep for keep, rx in reversed(rules) if rx.match(step)), None)
            if hit is False:
                return False
            state = state or hit
        if not state:
            return False
    return True


# Nx executors read as the tool they run in the project's folder, on their defaults (nx.dev, "Executors")
NX_EXECUTORS = {("eslint", "lint"): "eslint .", ("linter", "eslint"): "eslint .", ("jest", "jest"): "jest",
                ("vite", "test"): "vitest run", ("vitest", "test"): "vitest run"}


SUBST = "$(…)"  # a turbo filter given by a command substitution


def _unfollowed(cmd: str, target: str) -> str:
    if target.startswith(SUBST):
        return (f"CI runs `{cmd}`, whose package filter comes from a command substitution the audit cannot read, "
                f"so it cannot tell whether it runs `{target[len(SUBST):]}` in this package")
    return (f"CI runs `{cmd}`, whose target {target} is no package.json script, so the audit cannot tell what it "
            "runs (of Nx project.json targets only run-commands in the project's folder, run-script and the ESLint, "
            "Jest and Vitest executors are read; inferred targets are not)")


def _closure(start: set, graph: dict) -> set:
    """The names reachable from start through the graph (start's own names only when a cycle leads back)."""
    seen, todo = set(), list(start)
    while todo:
        for n in graph.get(todo.pop(), ()):
            if n not in seen:
                seen.add(n)
                todo.append(n)
    return seen


def _passed_args(body: str, tokens: list[str]) -> str | None:
    """The words a script body passes to the package script it runs by one of the tokens (`pnpm run linter ./src`,
    `npm run x -- a`), or None."""
    for seg in segments(body):
        for t in tokens:
            if (view := tool_at(seg, t)) is None:
                continue
            extra = view[len(t.split()):]
            if t.startswith("npm ") and "--" not in extra:
                # npm keeps the flags before `--` for itself (`npm test -ws --if-present` runs every workspace's)
                extra = [w for w in extra if not w.startswith("-")]
            elif t.startswith("npm "):
                extra = extra[extra.index("--"):]
            extra = [w for w in (extra[1:] if extra[:1] == ["--"] else extra) if not re.match(r"\d*[|<>&]", w)]
            if extra:
                return shlex.join(extra)
    return None


def _run_all(text: str) -> list[re.Pattern]:
    """The script name patterns npm-run-all, run-s and run-p run (`*` is one `:` segment, `**` any number)."""
    out = []
    for seg in segments(text):
        words = ran(seg, RUN_ALL)
        at = 0 if words else None
        if at is not None:
            out += [re.compile(re.escape(w).replace(r"\*\*", ".*").replace(r"\*", "[^:]*"))
                    for w in words[at + 1:] if not w.startswith("-")]
    return out


# an import or require of a relative path naming a plugin or rules module (./eslint-rules, ./tools/eslint-plugin)
LOCAL_IMPORT = re.compile(r"""(?:\bfrom\s+|\brequire\(\s*|\bimport\(\s*)['"]\.\.?/[^'"]*(?:plugin|rules)[^'"]*['"]""")
LOCAL_SPECS = ("workspace:", "file:", "link:", "portal:")
# a default import of a bare package specifier (`import base from "@repo/oxlint-config/next"`)
IMPORTED = re.compile(r"""^\s*import\s+[\w$]+\s+from\s+["']([^"'./][^"']*)["']""", re.MULTILINE)
# any static import or re-export (`import a, { b } from "x"`, `export { default } from "../c.ts"`): the module named
OX_IMPORT = re.compile(r"""^\s*(?:import|export)\b[^;'"]*?\bfrom\s+["']([^"']+)["']""", re.MULTILINE)


def _ox_local_plugin(text: str, member=lambda _: None) -> bool:
    """An Oxlint config's `jsPlugins` names a plugin by a relative path or a workspace package (member: package
    name -> its directory, or None), so it holds the repo's own rules (oxc.rs, "JS plugins": an entry is a specifier
    string or {name, specifier}). A `{name, specifier}` entry built elsewhere in a shared config package counts when
    its specifier is made from a relative path (`new URL("./plugins/x.mjs", import.meta.url)`)."""
    return any(re.search(r"""["']\.\.?/""", found) or any(member(s) for s in _strings(found))
               for found in re.findall(r"""["']?jsPlugins["']?\s*:\s*\[(.*?)\]""", text, re.DOTALL)) or bool(
        re.search(r"""\bspecifier\s*:[^,}\n]*["']\.\.?/""", text))


# the prefixes of the rules Oxlint ships (oxc.rs, "Built-in plugins"): none of them is a JS plugin's
OX_BUILTIN = {"eslint", "typescript", "@typescript-eslint", "unicorn", "react", "react-hooks", "react-perf",
              "react_perf", "import", "import-x", "jsx-a11y", "jsx_a11y", "jest", "vitest", "nextjs", "@next/next",
              "node", "n", "promise", "jsdoc", "vue", "oxc", "regexp"}
PLUGIN_ENTRY = re.compile(r"""\{\s*["']?name["']?\s*:\s*["']([^"']+)["']\s*,\s*["']?specifier["']?\s*:\s*"""
                          r"""(?:(?:new\s+)?[\w$.]+\(\s*)?["']([^"']+)["'][^{}]*\}""")


def _ox_plugin_names(text: str, member=lambda _: None) -> tuple[set[str], bool, set[str]]:
    """Of an Oxlint config's `jsPlugins`, (the names its rules carry for the plugins from the repo,
    by a relative path or a workspace package; whether one such plugin's name is not written, a bare specifier whose
    name is in the plugin file; the names of the published plugins)."""
    def local(spec: str) -> bool:
        return spec.startswith(("./", "../")) or bool(member(spec))

    names, foreign, anon = set(), set(), False
    for found in re.findall(r"""["']?jsPlugins["']?\s*:\s*\[(.*?)\]""", text, re.DOTALL):
        for name, spec in PLUGIN_ENTRY.findall(found):
            (names if local(spec) else foreign).add(name)
        for spec in _strings(PLUGIN_ENTRY.sub("", found)):
            anon = anon or local(spec)
            foreign.add(re.sub(r"/?eslint-plugin-?", "", spec) or spec)
    built = not names and bool(re.search(r"""\bspecifier\s*:[^,}\n]*["']\.\.?/""", text))
    return names, anon or built, foreign


def _plugin_rule_on(text: str, names, reach, anon: bool = False, foreign=frozenset()) -> bool:
    """A config block that lints some file of the component (reach, see _scope) sets a rule of one of the named
    plugins (`"<name>/<rule>"`) to a value that is not off, and for some such file no later block switches it off.
    anon: any rule whose prefix is neither a built-in Oxlint plugin's nor a published JS plugin's (foreign) counts
    too."""
    masked, hits = _mask(text), {}
    for m in re.finditer(r"""["']((?:@[\w.-]+/)?[\w.-]+)/[\w./-]+["']\s*:\s*""", masked):
        if m[1] in names or anon and m[1] not in OX_BUILTIN and m[1] not in foreign:
            hits.setdefault(m[0].split(":")[0].strip(), []).append((m.start(), not OFF_VALUE.match(masked, m.end())))
    for got in hits.values():
        if not any(on and reach(masked, at) for at, on in got):
            continue
        if got[-1][1]:
            return True
        state = {}
        for at, on in got:
            state.update(dict.fromkeys(reach(masked, at, True), on))
        if any(state.values()):
            return True
    return False


def _plugin_keys(masked: str, name: str, uses: list[int]) -> set[str] | None:
    """The names an ESLint config registers the plugin bound to `name` under (`plugins: {local: name}`, or the
    shorthand `{name}`), when every use of the binding is such a registration; else None (spread, a preset of its
    own, an array entry: its rules are set some other way)."""
    keys = set()
    for u in uses:
        if masked[u - 1:u] in ("'", '"', "`"):  # a rule key's prefix (`"local/x"`), not the binding
            continue
        before, after = masked[:u].rstrip(), masked[u + len(name):].lstrip()
        if after[:1] not in (",", "}") or _enclosing(masked, u) is None:
            return None
        if before.endswith(":"):
            key = re.search(r"""(?:["']([^"']+)["']|([A-Za-z_$][\w$]*))\s*:$""", before)
            if not key:
                return None
            keys.add(key[1] or key[2])
        elif before.endswith(("{", ",")):
            keys.add(name)
        else:
            return None
    return keys or None


def _mask(text: str, brackets: bool = True) -> str:
    """The text, same length, with comments blanked and brackets inside strings blanked, so brackets can be
    counted (brackets=False: comments only). ponytail: a JS regex literal holding a quote or bracket throws the
    count off."""
    out, i, n = list(text), 0, len(text)
    while i < n:
        c = text[i]
        if c in "\"'`":
            j = i + 1
            while j < n and text[j] != c:
                if brackets and text[j] in "{}[]":
                    out[j] = " "
                j += 2 if text[j] == "\\" else 1
            i = j + 1
        elif text.startswith(("//", "/*"), i):
            line = text[i + 1] == "/"
            j = text.find("\n" if line else "*/", i + 2)
            j = n if j < 0 else j if line else j + 2
            out[i:j] = " " * (j - i)
            i = j
        else:
            i += 1
    return "".join(out)


def _close(masked: str, at: int) -> int:
    """The index just past the bracket matching the one at `at`."""
    depth = 0
    for i in range(at, len(masked)):
        depth += (masked[i] in "{[") - (masked[i] in "}]")
        if depth == 0:
            return i + 1
    return len(masked)


STRING = re.compile(r"""(["'`])((?:\\.|(?!\1).)*?)\1""")


def _bound_object(text: str, name: str) -> str | None:
    """The object literal a top-level `const name = {...}` (a type annotation allowed) binds, or None."""
    masked = _mask(text)
    found = re.search(rf"""(?<![\w$.])(?:const|let|var)\s+{re.escape(name)}\b[^=;{{]*=\s*\{{""", masked)
    return text[found.end() - 1:_close(masked, found.end() - 1)] if found else None


def _lint_block(text: str, imported=lambda name: None) -> str | None:
    """The `lint: {...}` block of a vite-plus config (viteplus.dev, "Lint": Oxlint's config inside
    `defineConfig`), or None. A `lint: name` reads the object `name` binds in the file, or else in the module
    `imported(name)` returns the text of (`lint: lintConfig` from `./lint.config.ts`)."""
    if "vite-plus" not in text:
        return None
    masked = _mask(text)
    found = re.search(r"""(?<![\w.$'"])(?:lint|(["'])lint\1)\s*:\s*(?:\{|([A-Za-z_$][\w$]*)\b(?!\s*[.(\[]))""", masked)
    if not found:
        return None
    if found[2] is None:
        block = text[found.end() - 1:_close(masked, found.end() - 1)]
    else:
        block = _bound_object(text, found[2]) or _bound_object(imported(found[2]) or "", found[2])
    return _inline_ignores(block, text) if block else block


def _inline_ignores(block: str, text: str) -> str:
    """`ignorePatterns` written as a name the file binds to an array (`ignorePatterns,` or
    `ignorePatterns: shared`) read as that array, so the config's ignores are seen."""
    m = re.search(r"""(?<![\w$.'"])ignorePatterns\s*(?::\s*([A-Za-z_$][\w$]*)\s*)?(?=[,}\n])""", _mask(block))
    if not m:
        return block
    name = m[1] or "ignorePatterns"
    masked = _mask(text)
    bound = re.search(rf"""(?<![\w$.])(?:const|let|var)\s+{re.escape(name)}\b[^=;\[]*=\s*\[""", masked)
    if not bound:
        return block
    array = text[bound.end() - 1:_close(masked, bound.end() - 1)]
    return block[:m.start()] + f"ignorePatterns: {array}" + block[m.end():]


# eslint-plugin-n's form takes the same {name, message} entries (its `name` globs are paths); any value counts, since
# a later block setting the rule ("off", or other entries) replaces an earlier one
# (any plugin prefix: oxlint loads ESLint's core rule under an alias, such as `eslint-core/`)
# folders a package builds into or keeps its sources in: a ban of them bans deep imports, whatever the package
DEEP_DIRS = {"src", "dist", "build", "out", "esm", "cjs"}
# a path alias of the repo's own code (tsconfig `paths`, a bundler alias): `@/features`, `~/lib`
ALIAS = ("@/", "~/")
RESTRICTED = re.compile(r"""["']((?:[@\w.-]+/)?no-restricted-imports|n/no-restricted-import)["']\s*:\s*""")


def _expand(glob: str) -> list[str]:
    """A glob with its `{a,b}` alternatives expanded."""
    found = re.search(r"\{([^{}]*)\}", glob)
    return [g for alt in found[1].split(",") for g in _expand(glob[:found.start()] + alt + glob[found.end():])
            ] if found else [glob]


@functools.cache
def _glob_rx(glob: str) -> re.Pattern:
    """A config glob's `*`, `?` and `**` (`*` stops at `/`)."""
    return re.compile("".join({"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}.get(t) or re.escape(t)
                              for t in re.findall(r"\*\*/|\*\*|\*|\?|[^*?]+", glob)))


def _own_key(text: str, masked: str, start: int, name: str) -> list[str] | None:
    """The globs of the block at `start`'s own `name: [...]` key, braces expanded; None without one."""
    end = _close(masked, start)
    for k in re.finditer(rf"""["']?{name}["']?\s*:\s*\[""", masked[start:end]):
        at = start + k.end() - 1
        sub = masked[start:at]
        if sub.count("{") + sub.count("[") - sub.count("}") - sub.count("]") == 1:
            return [g for s in STRING.finditer(text[at:_close(masked, at)]) for g in _expand(s[2])]
    return None


def _regex_specs(rx: str) -> list[str]:
    """The module prefixes a restricted-imports `regex` names: its literal head after `^`, a plain `(a|b)` group
    expanded (`^(@/db|@acme/db)/models` -> @/db/models, @acme/db/models); nothing when it opens with a pattern."""
    body = re.sub(r"\(([\w@/-]+(?:\|[\w@/-]+)+)\)", lambda m: "{" + m[1].replace("|", ",") + "}", rx.removeprefix("^"))
    # A head ending in `/` with more pattern after it (`^app-data/(?!node|common).+`) bans
    # subpaths only, kept as `name/` (an API surface ban, not the whole package)
    return [lit if lit.endswith("/") and len(alt) > len(lit) and lit.strip("/") else lit.rstrip("/")
            for alt in _expand(body.replace("\\/", "/")) if (lit := re.match(r"[\w@/-]*", alt)[0]).strip("/")]


def _blank_strings(masked: str) -> str:
    """The masked text with every string's contents blanked too, so identifiers can be found outside strings."""
    return STRING.sub(lambda s: s[1] + " " * (len(s[0]) - 2) + s[1], masked)


def _statement_end(masked: str, at: int) -> int:
    """The end of the statement starting at `at`: a `;` or a new top-level declaration outside brackets."""
    depth = 0
    for i in range(at, len(masked)):
        c = masked[i]
        depth += (c in "([{") - (c in ")]}")
        if depth <= 0 and (c == ";" or c == "\n" and re.match(
                r"\n\s*(?:const|let|var|export|import|function|interface|type)\b", masked[i:i + 40])):
            return i
    return len(masked)


def _split_args(masked: str, start: int, end: int) -> list[tuple[int, int]]:
    """The (start, end) of each top-level comma-separated argument between start and end."""
    out, depth, cur = [], 0, start
    for i in range(start, end):
        depth += (masked[i] in "([{") - (masked[i] in ")]}")
        if masked[i] == "," and depth == 0:
            out.append((cur, i))
            cur = i + 1
    out.append((cur, end))
    return [(a, b) for a, b in out if masked[a:b].strip()]


HELPER = re.compile(r"(?<![\w$.])(?:const|let)\s+([A-Za-z_$][\w$]*)\s*=\s*\(([^()]*)\)\s*(?::[^=;]*)?=>\s*\(\s*\{")


def _consts(text: str, masked: str) -> dict[str, str]:
    """name -> the initializer text of each `const`/`let` of the file (an arrow's body for an arrow)."""
    consts = {}
    for d in re.finditer(r"(?<![\w$.])(?:const|let)\s+([A-Za-z_$][\w$]*)\s*(?::[^=;]*)?=\s*", masked):
        end = _statement_end(masked, d.end())
        init = text[d.end():end]
        arrow = re.match(r"\s*\([^)]*\)\s*(?::[^=]*)?=>\s*", _mask(init))
        consts[d[1]] = init[arrow.end():] if arrow else init
    return consts


def _inline(arg: str, consts: dict[str, str], depth: int = 0) -> str:
    """The text with each name (or spread name, `...x`) consts binds replaced by its initializer, up to 3 levels;
    a member (`a.x`) or a key is no name."""
    if depth >= 3:
        return arg
    blank = _blank_strings(_mask(arg))
    out, last = [], 0
    for m in re.finditer(r"(?<![\w$'\"])(?<![^.]\.)([A-Za-z_$][\w$]*)\b(?!\s*:)", blank):
        if m[1] in consts:
            out += [arg[last:m.start()], _inline(consts[m[1]], consts, depth + 1)]
            last = m.end()
    return "".join(out) + arg[last:]


@functools.cache  # a pure function of the config text
def _inline_rules(text: str) -> str:
    """The text with each name in a restricted-* rule's value (`patterns:
    generalRestrictedImportPatterns`) bound by a top-level array, object or string const of the same file inlined,
    so its entries are read. A name bound to anything else (an import, a call) stays, read as before."""
    masked = _mask(text)
    rules = [m for m in LIVE_RULES.finditer(masked) if masked.startswith("[", m.end())]
    if not rules:
        return text
    consts = {k: v for k, v in _consts(text, masked).items() if v.lstrip()[:1] in ("[", "{", "'", '"', "`")}
    if not consts:
        return text
    out, last = [], 0
    for m in rules:
        if m.start() < last:
            continue
        end = _close(masked, m.end())
        out += [text[last:m.end()], _inline(text[m.end():end], consts)]
        last = end
    return "".join(out) + text[last:]


@functools.cache  # a pure function of the config text, asked per component
def _helper_blocks(text: str) -> str:
    """The text with each call of a local helper that builds a restricted-imports block from its arguments
    (`restrictImports = (files, rule, excludeFiles?) => ({ files, ..., rules: {"x/no-restricted-imports":
    rule} })`) rewritten as the literal block, and the rule argument's names of top-level consts (arrays, objects, an
    arrow's body) inlined, up to 3 levels. ponytail: textual; a conditional spread inside an inlined const is read as
    if always taken."""
    masked = _mask(text)
    helpers = {}
    for h in HELPER.finditer(masked):
        params = [re.match(r"\s*([A-Za-z_$][\w$]*)", p)[1] for p in h[2].split(",") if re.match(r"\s*[A-Za-z_$]", p)]
        body = masked[h.end() - 1:_close(masked, h.end() - 1)]
        rule = re.search(RESTRICTED.pattern + r"([A-Za-z_$][\w$]*)", body)
        if rule and rule[2] in params and params and re.search(rf"(?<![\w$.]){params[0]}\b", body):
            helpers[h[1]] = (rule[1], params.index(rule[2]),
                             params.index("excludeFiles") if "excludeFiles" in params else None)
    if not helpers:
        return text
    consts = {k: v for k, v in _consts(text, masked).items() if k not in helpers}

    def inline(arg: str) -> str:
        return _inline(arg, consts)

    out, last, parens = [], 0, masked.replace("(", "{").replace(")", "}")
    for call in re.finditer(r"(?<![\w$.])(" + "|".join(map(re.escape, helpers)) + r")\s*\(", masked):
        if call.start() < last:
            continue
        open_ = call.end() - 1
        end = _close(parens, open_)
        args = _split_args(masked, open_ + 1, end - 1)
        name, rule_at, excl_at = helpers[call[1]]
        if len(args) <= rule_at:
            continue
        got = [inline(text[a:b]).strip() for a, b in args]
        excl = f", excludeFiles: {got[excl_at]}" if excl_at is not None and excl_at < len(got) else ""
        block = f"{{ files: {got[0]}{excl}, rules: {{ \"{name}\": {got[rule_at]} }} }}"
        out += [text[last:call.start()], block]
        last = end
    return "".join(out) + text[last:]


def _restricted_blocks(text: str, base: str, raw: bool = False, off: bool = False, anchored: bool = True) -> list[tuple]:
    """(rule, `files` globs or None for every file, excluded globs, forbidden specifiers) of each restricted-imports
    rule a config block sets, in the order the blocks start, globs relative to the repo. For a file, the last
    matching block that sets a rule decides it (flat config, eslintrc and oxlint `overrides`; the root object
    starts first). ponytail: text order, so a flat config spreading blocks defined further down is misread.
    raw: the specifiers are every string of the rule's options but its messages, as written (regexes unread).
    off: each tuple also says whether the block switches the rule off, and holds the specifiers banned exactly (a
    core rule's `paths` entry or a bare string), not as a pattern that also bans their subpaths. anchored: False
    for eslintrc `overrides`, where a glob with no `/` matches at any depth."""
    masked, found = _mask(text), []
    for rule in RESTRICTED.finditer(masked):
        start, level, depth = None, 0, 0
        for i in range(rule.start() - 1, -1, -1):  # out of the `rules` object, then out of its block
            if masked[i] == "}":
                depth += 1
            elif masked[i] == "{":
                if depth:
                    depth -= 1
                else:
                    level += 1
                    if level == 2:
                        start = i
                        break
        if start is None:
            continue
        files = _own_key(text, masked, start, "files")
        excluded = ((_own_key(text, masked, start, "excludeFiles") or []) + (_own_key(text, masked, start, "ignores")
                    or []) + [g[1:] for g in files or () if g.startswith("!")])

        def rel(globs: list[str]) -> list[str]:
            return [posixpath.normpath(posixpath.join(base, g if anchored or "/" in g.strip("/") else "**/" + g))
                    for g in (g.removeprefix("./") for g in globs)]
        specs, exacts = [], set()
        if masked.startswith("[", rule.end()):
            value = text[rule.end():_close(masked, rule.end())]
            if not re.match(r"""\[\s*(?:["']off["']|0\b)""", value):
                mv = masked[rule.end():rule.end() + len(value)]
                # a core rule's `paths` entry (or a bare string) bans one exact specifier: a relative one names a
                # folder's index (a barrel), whose modules stay importable, so it is no boundary (a ../types)
                exact = [(k.end() - 1, _close(mv, k.end() - 1)) for k in re.finditer(r"""["']?paths["']?\s*:\s*\[""", mv)]
                specs = [x for s in STRING.finditer(value)
                         if not re.search(r"""message["']?\s*:\s*$""", value[:s.start()])
                         and not (rule[1].endswith("no-restricted-imports") and s[2].startswith(".") and (
                             any(a < s.start() < b for a, b in exact)
                             or mv[:s.start()].count("[") - mv[:s.start()].count("]") == 1 and
                             mv[:s.start()].count("{") == mv[:s.start()].count("}")))
                         for x in (_regex_specs(s[2]) if re.search(r"""regex["']?\s*:\s*(?:String\.raw\s*)?$""",
                                                                   value[:s.start()]) else [s[2]])]
                exacts = {s[2] for s in STRING.finditer(value) if any(a < s.start() < b for a, b in exact) or (
                    mv[:s.start()].count("[") - mv[:s.start()].count("]") == 1
                    and mv[:s.start()].count("{") == mv[:s.start()].count("}"))}
                if raw:
                    specs = [s[2] for s in STRING.finditer(value) if not re.search(r"""message["']?\s*:\s*$""",
                                                                                     value[:s.start()])]
        found.append((start, rule[1], None if files is None else rel([g for g in files if not g.startswith("!")]),
                      rel(excluded), specs) + ((OFF_VALUE.match(masked, rule.end()) is not None, exacts) if off else ()))
    return [b[1:] for b in sorted(found, key=lambda b: b[0])]


def _biome_extends(repo: Path, listed, at: str) -> list[str]:
    """The Biome configs in the checkout a config extends, in order: a relative path, or "//", the root config above
    it (Biome 2 monorepos: the nearest one up not marked `"root": false`)."""
    data = _read_json(Path(repo) / at)
    if not isinstance(data, dict):
        return []
    ext, base, out = data.get("extends"), str(PurePosixPath(at).parent), []
    for e in [ext] if isinstance(ext, str) else ext if isinstance(ext, list) else []:
        if e == "//":
            up = next((c for d in ancestors(base)[1:] for n in ("biome.json", "biome.jsonc")
                       if (c := in_dir(d, n)) in listed and not (isinstance(j := _read_json(Path(repo) / c), dict)
                                                                 and j.get("root") is False)),
                      None) if base != "." else None
        else:
            up = posixpath.normpath(posixpath.join(base, e)) if isinstance(e, str) else None
        if up in listed:
            out.append(up)
    return out


def _biome_linter(repo: Path, listed, at: str, depth: int = 0) -> bool | None:
    """`linter.enabled` as the config reaching a component sets it: its own value, else that of
    the configs it extends (a later one wins), else None (Biome's default is on). An override that turns the linter
    on for some files keeps it on. ponytail: an extended config outside the checkout (an npm package) is not
    read and counts as not setting it; `--linter-enabled` on the command line is not read."""
    data = _read_json(Path(repo) / at)
    if not isinstance(data, dict) or depth > 4:
        return None

    def enabled(part):
        lint = part.get("linter") if isinstance(part, dict) else None
        return lint.get("enabled") if isinstance(lint, dict) and isinstance(lint.get("enabled"), bool) else None
    if any(enabled(o) for o in data.get("overrides") or [] if isinstance(data.get("overrides"), list)):
        return True
    if (own := enabled(data)) is not None:
        return own
    return next((got for e in reversed(_biome_extends(repo, listed, at))
                 if (got := _biome_linter(repo, listed, e, depth + 1)) is not None), None)


def _biome_parts(config, base: str) -> list[tuple[list[str] | None, list[str], dict]]:
    """(`includes` globs or None for every file, excluded globs, linter rules) of a Biome config's top level and of
    each override, in order (a later override wins), globs relative to the repo with braces expanded."""
    def rules(part) -> dict:
        lint = part.get("linter") if isinstance(part, dict) else None
        got = lint.get("rules") if isinstance(lint, dict) else None
        return got if isinstance(got, dict) else {}

    def rel(globs: list[str]) -> list[str]:
        return [posixpath.normpath(posixpath.join(base, g.removeprefix("./"))) for x in globs for g in _expand(x)]
    out = [(None, [], rules(config))] if isinstance(config, dict) else []
    for o in config.get("overrides") or [] if isinstance(config, dict) else []:
        globs = o.get("includes", o.get("include")) if isinstance(o, dict) else None
        if isinstance(globs, list):
            globs = [g for g in globs if isinstance(g, str)]
            out.append((rel([g for g in globs if not g.startswith("!")]), rel([g.lstrip("!") for g in globs
                                                                              if g.startswith("!")]), rules(o)))
    return out


def _biome_rule(rules: dict, name: str) -> dict | None:
    """The options of a Biome rule set to a level other than off in any rule group (`style`, `nursery`), {} when it
    has none, or None when it is not set on."""
    for group in rules.values():
        value = group.get(name) if isinstance(group, dict) else None
        level = value.get("level") if isinstance(value, dict) else value
        if value is not None and level != "off":
            options = value.get("options") if isinstance(value, dict) else None
            return options if isinstance(options, dict) else {}
    return None


def _biome_restricted(options: dict) -> tuple[list[str], list[str]]:
    """(the `paths` modules, the `patterns` groups) a Biome noRestrictedImports bans, `!` exceptions left out; a
    relative pattern's trailing `/**` is dropped, so it names the directory."""
    paths = [k for k in options.get("paths") or {} if isinstance(k, str)] if isinstance(options.get("paths"), dict) else []
    groups = [re.sub(r"/\*\*?$", "", g) if g.startswith(".") else g
              for p in options.get("patterns") or [] if isinstance(p, dict)
              for g in p.get("group") or [] if isinstance(g, str) and not g.startswith("!")]
    return paths, groups


def _biome_named(options: dict) -> list[str]:
    """The `paths` modules a Biome noRestrictedImports bans only some names of (`importNames`): banned APIs, the
    module itself stays importable (`validateUrlSsrf` from an in-repo package)."""
    paths = options.get("paths")
    return [k for k, v in paths.items() if isinstance(v, dict) and v.get("importNames")] if isinstance(paths, dict) else []


def _local_plugin(eslint_text: str, deps: dict, reach=None, rule_on=None) -> bool:
    """An ESLint config loads a plugin from the repo, so it holds project-specific rules: a relative import of a
    plugin or rules module, or a plugin package it names that is a workspace or file dependency (or
    eslint-plugin-local, which loads the repo's own rules). reach (see _scope): a relative
    import bound to a name counts only where a block using that name lints some file of the component; one whose
    name is never used again counts as before. rule_on(names): a plugin only registered under names
    (`plugins: {local: name}`) counts when a rule of one of those names is on for a file of the component."""
    masked = _mask(eslint_text) if reach else ""
    for m in LOCAL_IMPORT.finditer(eslint_text):
        if not reach:
            return True
        head = eslint_text[max(0, eslint_text.rfind("\n", 0, m.start())):m.start()]
        name = re.search(r"(?:import\s+(?:\*\s+as\s+)?|(?:const|let|var)\s+)([A-Za-z_$][\w$]*)\s*(?:from|=)?\s*$", head)
        uses = [u.start() for u in re.finditer(rf"(?<![\w$.]){re.escape(name[1])}(?![\w$])", masked)
                if not m.start() - len(head) <= u.start() < m.end()] if name else []
        if not uses:
            return True
        if any(reach(masked, u) for u in uses):
            keys = _plugin_keys(masked, name[1], uses) if rule_on else None
            if keys is None or rule_on(keys):
                return True
    for name, spec in deps.items():
        if not (isinstance(spec, str) and spec.startswith(LOCAL_SPECS)) and name != "eslint-plugin-local":
            continue
        scope, _, base = name.rpartition("/")
        if not base.startswith("eslint-plugin"):
            continue
        rest = base[len("eslint-plugin"):].lstrip("-")
        short = f"{scope}/{rest}" if scope and rest else scope or rest  # how a config names the plugin
        if short and re.search(rf"""['"](?:plugin:)?(?:{re.escape(name)}|{re.escape(short)})['"/]""", eslint_text):
            return True
    return False


# a konsistent rule that forbids an import (`mustNot: { importValuesFrom: "zod" }`): github.com/vercel/konsistent
KONSISTENT_BAN = re.compile(r"""["']?mustNot["']?\s*:\s*\{[^}]*["']?import\w*From["']?\s*:""")


def _konsistent_reaches(convention: dict, use, base: str, mine: list[str]) -> bool:
    """A konsistent convention's `paths` (a `{placeholder}` is any one segment, `!` excludes, the last match
    wins), less the rule's own `excludeFiles`, take in some file of the component; paths are relative to base."""
    pats = [re.sub(r"\{[^{}/]*\}", "*", p) for p in convention.get("paths") or [] if isinstance(p, str)]
    pats += ["!" + p for p in (use.get("excludeFiles") or [] if isinstance(use, dict) else []) if isinstance(p, str)]
    return any(_ignored(pats, base, f, True) for f in mine)


def _konsistent_bans(text: str, name: str) -> bool:
    """The rule `name` defined in a convention source's text forbids an import."""
    masked = _mask(text)
    for m in re.finditer(rf"""["']?name["']?\s*:\s*["']{re.escape(name)}["']""", masked):
        start = _enclosing(masked, m.start())
        if start is not None and KONSISTENT_BAN.search(masked[start:_close(masked, start)]):
            return True
    return False


def detect(repo: Path, files: list[str]) -> list[dict]:
    """Each directory with a tsconfig.json or package.json, outermost first; the repository root does not
    swallow a nested one."""
    dirs = sorted(
        {str(PurePosixPath(f).parent) for f in files
         if PurePosixPath(f).name in ("tsconfig.json", "package.json") and "node_modules" not in PurePosixPath(f).parts},
        key=lambda d: (d.count("/"), d),
    )
    roots = []
    for d in dirs:
        if not any(r != "." and d.startswith(r + "/") for r in roots):
            roots.append(d)
    return [{"root": r, "stack": "typescript"} for r in sorted(roots)]


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return ""


def _read_json(path: Path, shared: bool = False):
    """The file's JSON (comments allowed), or None. shared: one parse per text, the same object each time, for a
    caller that only reads it (each component's facts read every package.json of the repo)."""
    try:
        text = path.read_text(encoding="utf-8-sig")
        return _json_text(text) if shared else jsonc.loads(text)
    except (OSError, ValueError):
        return None


@functools.lru_cache(maxsize=4096)
def _json_text(text: str):
    return jsonc.loads(text)


# What `strict: true` turns on besides every `strict*` flag (TSConfig reference, "strict"); each can be switched
# back off on its own
# alwaysStrict only controls "use strict" emit and parsing in strict mode; it weakens no type check
FAMILY = ("noImplicitAny", "noImplicitThis", "useUnknownInCatchVariables")


def _export(exports, sub: str) -> str | None:
    """The file a package.json `exports` maps subpath `sub` ("." or "./x") to: a string, or a condition object's
    "default" (else its first string)."""
    if isinstance(exports, dict) and not any(k.startswith(".") for k in exports):
        exports = {".": exports}  # a bare condition object is the "." entry
    target = exports if sub == "." and isinstance(exports, str) else (
        exports.get(sub) if isinstance(exports, dict) else None)
    while isinstance(target, dict):
        target = target.get("default", next((v for v in target.values() if isinstance(v, (str, dict))), None))
    return target if isinstance(target, str) else None


def _package_base(repo: Path, spec: str, members) -> str | None:
    """The tsconfig a package-name `extends` names, when that package is a member of this repo (members: package
    name -> its directory, or None): its `exports` entry, a subpath file (`.json` optional), or for a bare name its
    `tsconfig` field or tsconfig.json. None when the package is not in the repo (it would come from node_modules)."""
    parts = spec.split("/")
    n = 2 if spec.startswith("@") else 1
    name, sub = "/".join(parts[:n]), "/".join(parts[n:])
    if (d := members(name)) is None:
        return None
    data = _read_json(Path(repo) / in_dir(d, "package.json"))
    data = data if isinstance(data, dict) else {}
    tries = [_export(data.get("exports"), "./" + sub if sub else ".")]
    tries += [sub, sub + ".json"] if sub else [data.get("tsconfig"), "tsconfig.json"]
    for t in tries:
        if isinstance(t, str) and (Path(repo) / d / t).is_file():
            return posixpath.normpath(in_dir(d, t))
    return None


UNREAD = " unread"  # an _options key no compilerOption has: some `extends` base could not be read
UNREAD_PACKAGE = " unread package"  # likewise: (the package name, the tsconfig extending it) of one not in the repo
UNREAD_FILE = " unread file"  # likewise: (the path, the tsconfig extending it) of a relative base not in the checkout
# Published bases whose current versions set `strict: true`, credited when their package is a declared dependency:
# github.com/tsconfig/bases (bases/strictest.json, recommended.json, node*.json), withastro/astro
# packages/astro/tsconfigs/strict.json and strictest.json, sindresorhus/tsconfig tsconfig.json.
KNOWN_STRICT = re.compile(r"(@tsconfig/(?:strictest|recommended|node\d+|node-lts)(?:/tsconfig)?"
                          r"|astro/tsconfigs/strict(?:est)?|@sindresorhus/tsconfig(?:/tsconfig)?)(?:\.json)?")


def _bases(repo: Path, tsconfig: str, data: dict, depth: int, members) -> list[str | None]:
    """The repo path of each `extends` base, in order; None for one not read (node_modules, absolute, or past 5
    hops)."""
    ext = data.get("extends")
    out = []
    for e in [ext] if isinstance(ext, str) else ext if isinstance(ext, list) else []:
        base = None
        if not isinstance(e, str) or depth >= 5:  # up to 5 `extends` hops
            pass
        elif e.startswith(("./", "../")):
            base = PurePosixPath(tsconfig).parent / e
            if not (Path(repo) / base).is_file() and not e.endswith(".json"):
                base = base.with_name(base.name + ".json")
            base = posixpath.normpath(str(base))
        elif not e.startswith("/"):
            base = _package_base(repo, e, members or (lambda _: None))
        out.append(base)
    return out


def _options(repo: Path, tsconfig: str, depth: int = 0, members=None, deps=()) -> dict | None:
    """compilerOptions after `extends` as {name: (value, file setting it)}: bases first, a later base and then the
    file itself win (TS 5.0 arrays too). A package-name base is read when the package is a repo member (see
    _package_base), else not (node_modules) unless KNOWN_STRICT names it and deps (the declared dependency names)
    holds its package; a base not read sets UNREAD. None when unreadable."""
    data = _read_json(Path(repo) / tsconfig, shared=True)  # read only; each component asks again
    if not isinstance(data, dict):
        return None
    merged = {}
    ext = data.get("extends")
    specs = [ext] if isinstance(ext, str) else ext if isinstance(ext, list) else []
    for spec, base in zip(specs, _bases(repo, tsconfig, data, depth, members)):
        got = _options(repo, base, depth + 1, members, deps) if base else None
        package = isinstance(spec, str) and not spec.startswith(("./", "../", "/"))
        if got is None and package and KNOWN_STRICT.fullmatch(spec) and (
                "/".join(spec.split("/")[:2 if spec.startswith("@") else 1]) in deps):
            got = {"strict": (True, tsconfig)}
        elif got is None and depth < 5 and package:
            merged[UNREAD_PACKAGE] = (spec, tsconfig)
        elif got is None and base and not (Path(repo) / base).is_file():
            merged[UNREAD_FILE] = (spec, tsconfig)  # generated and git-ignored (`.nuxt/tsconfig.json`), or missing
        merged.update(got if got is not None else {UNREAD: (True, tsconfig)})
    own = data.get("compilerOptions")
    merged.update({k: (v, tsconfig) for k, v in (own.items() if isinstance(own, dict) else ())})
    return merged


# dependency-cruiser's options that take a value (dependency-cruiser CLI reference)
CRUISE_VALUED = {"-c", "--config", "-T", "--output-type", "-f", "--output-to", "-I", "--include-only", "-x",
                 "--exclude", "-X", "--do-not-follow", "-d", "--max-depth", "-p", "--progress", "-M",
                 "--module-systems", "--ts-config", "--webpack-config", "--babel-config", "--prefix", "-S",
                 "--collapse", "--focus", "--focus-depth", "--reaches", "--highlight", "--cache-strategy"}


CRUISER_FILE = re.compile(r"\.dependency-cruiser\.(?:js|cjs|mjs|json)")  # the names depcruise loads by default


def _cruise_args(words: list[str]) -> tuple[str | None, list[str]] | None:
    """(the --config / -c file or None for the default one, the path targets) of a depcruise command; None when it
    is no depcruise command."""
    at = next((i for i, w in enumerate(words) if ("depcruise" in w or "dependency-cruiser" in w)  # its name is in it
               and PurePosixPath(w).name in ("depcruise", "dependency-cruiser")), None)
    if at is None:
        return None
    config, targets, rest = None, [], iter(words[at + 1:])
    for w in rest:
        flag, eq, value = w.partition("=")
        if flag in CRUISE_VALUED:
            value = value if eq else next(rest, "")
            config = value if flag in ("-c", "--config") else config
        elif not w.startswith("-"):
            targets.append(w)
    return config or None, targets


def _cruiser_reaches(repo: Path, listed: set, config: str, targets: list[str], cwd: str, mine: list[str]) -> bool:
    """The dependency-cruiser config at `config` (relative to cwd) has an error-severity rule, the run's targets
    reach a file of the component, and the globs the config or a JSON file it imports by relative path names (a
    rule set built from a glob list: prisma's architecture.config.json) match one, when it names any."""
    path = posixpath.normpath(posixpath.join(cwd, config))
    text = _read_text(Path(repo) / path) if path in listed else ""
    if not CRUISER_ERROR.search(text):
        return False
    roots = [posixpath.normpath(posixpath.join(cwd, t)) for t in targets] or [cwd]
    if not any(r == "." or f == r or f.startswith(r + "/") for f in mine for r in roots):
        return False
    imported = [posixpath.normpath(posixpath.join(posixpath.dirname(path), m))
                for m in re.findall(r"""["'](\.\.?/[^"'\s]+\.json)["']""", text)]
    texts = [text] + [_read_text(Path(repo) / p) for p in imported if p in listed]
    # ponytail: globs only, relative to the run's folder; a rule's regex `path` is not read, so it scopes nothing
    globs = [g for t in texts for g in re.findall(r"""["']([^"'\s*!][^"'\s]*\*[^"'\s]*)["']""", t)]
    return not globs or any(_glob_rx(posixpath.normpath(posixpath.join(cwd, g))).fullmatch(f) for g in globs
                            for f in mine)


def _ts_major(repo: Path, deps: dict, listed: set, name: str = "typescript") -> int | None:
    """The TypeScript major version the component's nearest `typescript` dependency asks for (its lower bound;
    `@typescript/native-preview` is 7), or another package's by name. `catalog:` / `catalog:<name>` read
    pnpm-workspace.yaml's catalog. None when no version can be read ("latest", a tag, a missing catalog)."""
    spec = deps.get(name)
    if not isinstance(spec, str):
        return 7 if name == "typescript" and "@typescript/native-preview" in deps else None
    if spec.startswith("catalog:"):
        want = spec[len("catalog:"):] or "default"
        text = _read_text(Path(repo) / "pnpm-workspace.yaml") if "pnpm-workspace.yaml" in listed else ""
        spec, section, catalog = "", None, None  # the top-level key and the catalog the current line is in
        for line in text.splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            key, _, value = line.strip().partition(":")
            key, value = key.strip("'\""), value.split(" #")[0].strip().strip("'\"")
            if not line[0].isspace():
                section, catalog = key, "default" if key == "catalog" else None
            elif section == "catalogs" and not value:
                catalog = key  # a named catalog's header
            elif key == name and catalog == want:
                spec = value
        if not spec:
            return None
    spec = spec.removeprefix("npm:").rpartition("@")[2] if spec.startswith("npm:") else spec
    found = re.match(r"\s*(?:[~^]|>=?|=)?\s*v?(\d+)", spec)
    return int(found[1]) if found else None


def _strict(repo: Path, tsconfig: str, members=None, default: bool = False, deps=()) -> tuple[bool | None, str | None]:
    """strict on with no strict-family flag switched back off, and why not when the config turns strict on.
    default: what a config that never sets `strict` means (true from TypeScript 6.0). None (and why) when no file
    read sets `strict` and an `extends` base the audit cannot read (a package in node_modules, or a file not in the
    checkout), which may, was not read."""
    opts, why = _options(repo, tsconfig, members=members, deps=deps) or {}, None
    if "strict" not in opts and UNREAD_PACKAGE in opts:
        spec, by = opts[UNREAD_PACKAGE]
        return None, (f"{by} extends {spec}, a package outside the repository (installed in node_modules), which "
                      "the audit does not read; it may turn tsc strict mode on")
    nuxt = re.match(r"\s*(?:[~^]|>=?|=)?\s*v?(\d+)", str(dict(deps).get("nuxt", "")))
    if "strict" not in opts and UNREAD_FILE in opts and opts[UNREAD_FILE][0].endswith(".nuxt/tsconfig.json") and (
            nuxt and int(nuxt[1]) >= 4):
        # Nuxt 4's generated tsconfig sets strict (nuxt.com, typescript.strict defaults to true). ponytail: the
        # version is the `nuxt` dependency's lower bound as written; a pnpm catalog stays unknown
        spec, by = opts[UNREAD_FILE]
        opts["strict"] = (True, by)
        why = f"Nuxt {nuxt[1]}'s generated {spec}, which {by} extends, turns strict on by default"
    elif "strict" not in opts and UNREAD_FILE in opts:
        spec, by = opts[UNREAD_FILE]
        return None, (f"{by} extends {spec}, which is not in the checkout (a generated, git-ignored file, such as "
                      "the one `nuxt prepare` writes), so the audit cannot read it; it may turn tsc strict mode on")
    # the default holds only when every base was read: one that was not may set strict itself
    if opts.get("strict", (default and UNREAD not in opts,))[0] is not True:
        return False, None
    off = {}  # file: the strict-family flags it sets to false
    for k, (v, f) in opts.items():
        if v is False and (k.startswith("strict") or k in FAMILY):
            off.setdefault(f, []).append(f"{k}: false")
    if not off:
        return True, why
    where = f"in {opts['strict'][1]}" if "strict" in opts else "by default (TypeScript 6 and later)"
    return False, (f"tsc strict is on {where}, but "
                   + "; ".join(f"{f} sets {', '.join(ks)}" for f, ks in off.items())
                   + ", which switches part of it back off")


CRUISER_ERROR = re.compile(r"""["']?severity["']?\s*:\s*["']error["']""")
# an eslint-plugin-boundaries rule set on (its settings, `boundaries/elements` and the like, are no rule)
BOUNDARY_RULE = re.compile(r"""["']boundaries/(?:dependencies|element-types|entry-point|external|no-private|"""
                           r"""no-unknown|no-unknown-files|no-ignored)["']\s*:(?!\s*\[?\s*(?:["']off["']|0\b))""")
ESLINT_FLAT = re.compile(r"eslint\.config\.(js|mjs|cjs|ts|mts|cts)")
# the legacy names ESLint loads by itself (eslint.org, "Configuration Files (Deprecated)"): a `.eslintrc.shared.json`
# is only a base another config extends (continue)
ESLINT_WORD = re.compile(r"(?<![\w@/.-])eslint(?![\w/.-])")  # the command, not a config file or package name
ESLINTRC = re.compile(r"\.eslintrc(\.(js|cjs|yaml|yml|json))?")
# a GritQL pattern that matches an import (a code snippet starting `import`, or Biome's JsImport nodes)
GRIT_IMPORT = re.compile(r"`\s*import\b|\bJsImport\w*\s*\(")
FLAT_OFF = re.compile(r"""ESLINT_USE_FLAT_CONFIG["']?\s*[:=]\s*["']?false""")


def _object_keys(masked: str, start: int, end: int) -> set[str]:
    """The top-level keys of the object literal masked[start:end] (shorthand names too)."""
    keys, depth = set(), 0
    for m in re.finditer(r"""[{}\[\]()]|(?<=[{,])\s*["']?([\w$@/-]+)["']?\s*(?=[:,}])""", masked[start:end]):
        if m.group(1) is None:
            depth += (m[0] in "{[(") - (m[0] in "}])")
        elif depth == 1:
            keys.add(m.group(1))
    return keys


def _enclosing(masked: str, at: int) -> int | None:
    """The index of the `{` of the object literal holding position `at`, or None."""
    depth = 0
    for i in range(at - 1, -1, -1):
        if masked[i] in "}])":
            depth += 1
        elif masked[i] in "{[(":
            if not depth:
                return i if masked[i] == "{" else None
            depth -= 1
    return None


def _strings(text: str) -> list[str]:
    return [s[2] for s in STRING.finditer(text)]


def _eslint_ignores(text: str, flat: bool) -> list[str] | None:
    """The global ignore patterns of an ESLint config: in a flat config each object that has `ignores` and nothing
    else (bar `name`) (eslint.org, "Ignore files": an `ignores` in a block with other keys applies to that block
    only); in a legacy one `ignorePatterns`. None when an ignore list is not written out as strings (a variable,
    a spread), so it cannot be read."""
    masked, out = _mask(text), []
    key = r"ignores" if flat else r"ignorePatterns"
    # `globalIgnores([...])` from eslint/config builds that same ignores-only object (eslint.org, "Ignore files")
    call = r"""|(?<![\w$.])globalIgnores\s*\(\s*""" if flat else ""
    for m in re.finditer(rf"""(?<![\w$])["']?{key}["']?\s*:\s*{call}""", masked):
        start = _enclosing(masked, m.start())
        if flat and not m[0].startswith("globalIgnores") and (
                start is None or _object_keys(masked, start, _close(masked, start)) - {"ignores", "name"}):
            continue
        if masked[m.end():m.end() + 1] != "[":
            return None
        end = _close(masked, m.end())
        body = masked[m.end() + 1:end - 1]
        if re.sub(r"""(["'`])(?:\\.|(?!\1).)*?\1|[\s,]""", "", body):  # something besides string literals
            return None
        out += [s for s in _strings(text[m.end():end]) if s]
    return out


FLAT_CALL = re.compile(r"(?:(?<![\w$])defineConfig|\.config)\s*\((?=\s*\{)")
FLAT_ARRAY = re.compile(r"(?:(?<![\w$])defineConfig|\.config)\s*\(\s*\[|(?:export\s+default|module\.exports\s*=)\s*\[")


@functools.cache  # a pure function of the config text, asked per component
def _flat_files(text: str) -> list[list[str]] | None:
    """The `files` globs of each block of an ESLint flat config, when every block that is not
    ignores-only carries its own `files` (an array of strings, or a name a top-level const binds to one); None
    when some block has none (it covers every file not ignored) or the audit cannot read the array: a spread, a
    shared config's name, a call, a `files` it cannot resolve, or no single `[...]` the config exports."""
    masked = _mask(text)
    found = FLAT_ARRAY.findall(masked)
    if len(found) != 1:
        # `tseslint.config({...}, {...})` takes its blocks as arguments, not an array
        calls = list(FLAT_CALL.finditer(masked))
        if found or len(calls) != 1:
            return None
        start, depth = calls[0].end() - 1, 0
        for end in range(start, len(masked)):
            depth += (masked[end] in "([{") - (masked[end] in ")]}")
            if depth == 0:
                break
        spans = _split_args(masked, start + 1, end)
    else:
        start = FLAT_ARRAY.search(masked).end() - 1
        spans = _split_args(masked, start + 1, _close(masked, start) - 1)
    consts, out = None, []
    for a, b in spans:
        a += len(masked[a:b]) - len(masked[a:b].lstrip())
        if masked[a] != "{" or _close(masked, a) != a + len(masked[a:b].rstrip()):
            return None
        keys = _object_keys(masked, a, _close(masked, a))
        if not keys - {"ignores", "name"}:
            continue
        if "files" not in keys:
            return None
        globs = _own_key(text, masked, a, "files")
        if globs is None and (name := re.search(r"""(?<![\w$'"])files["']?\s*:\s*([A-Za-z_$][\w$]*)\s*[,}]""",
                                                masked[a:b])):
            consts = _consts(text, masked) if consts is None else consts
            init = consts.get(name[1], "").strip()
            if init.startswith("[") and not re.sub(r"""(["'`])(?:\\.|(?!\1).)*?\1|[\s,\[\]]""", "", _mask(init, False)):
                globs = [g for s_ in STRING.finditer(init) for g in _expand(s_[2])]
        if not globs or any("$" in g for g in globs):
            return None
        out.append(globs)
    return out or None  # an empty array, or ignores alone: nothing to judge by, the config counts as before


def _ignored(patterns: list[str], base: str, path: str, anchored: bool, state: bool = False) -> bool:
    """The file is ignored: the last pattern matching it or a directory above it wins, `!` un-ignores. anchored: a
    pattern is relative to base (flat config); else gitignore-style, where one with no inner `/` matches at any
    depth (legacy ignorePatterns, .eslintignore)."""
    rel = path if base == "." else path[len(base) + 1:] if path.startswith(base + "/") else None
    if rel is None:
        return state
    steps = [rel[:i] for i, c in enumerate(rel) if c == "/"] + [rel]
    for p in patterns:
        neg, p = p.startswith("!"), p.lstrip("!").removeprefix("./")
        if not anchored and "/" not in p.rstrip("/"):
            p = "**/" + p
        rx = _biome_glob(p, False)
        if any(rx.match(s) for s in steps):
            state = not neg
    return state


# any plugin's form counts (@typescript-eslint/, n/, a repo's own `x/no-restricted-syntax`, `-regexp` variants, a
# plugin's port `x/restricted-syntax`, as Oxlint has no no-restricted-syntax)
LIVE_RULES = re.compile(r"""["']((?:[@\w.-]+/)*no-restricted-(?:syntax|imports|globals|properties)[\w-]*"""
                        r"""|(?:[@\w.-]+/)+restricted-syntax|n/no-restricted-(?:import|require))["']\s*:\s*""")


# The same rules as YAML keys (`.eslintrc.yml`): unquoted, which a JS or JSON config cannot write (a key with `-`
# must be quoted there), so this never reads a JS config.
YAML_RULE = re.compile(r"^([ \t]*)((?:[@\w.-]+/)*no-restricted-(?:syntax|imports|globals|properties)[\w-]*"
                       r"|n/no-restricted-(?:import|require))[ \t]*:[ \t]*(.*)$", re.MULTILINE)
OFF = re.compile(r"""\s*(["']?)(off|0)\1\s*""")
# option keys a JSON config quotes, which _restricted_blocks reads as strings
RESTRICT_KEYS = {"paths", "patterns", "name", "group", "importNames", "allowImportNames", "message", "regex",
                 "caseSensitive", "allowTypeImports", "importNamePattern", "error", "warn"}
# a rule value that switches it off: "off", 0, or an array opening with either
OFF_VALUE = re.compile(r"""(?:\[\s*)?(?:(["'])off\1|0\b)""")


def _yaml_live(text: str, api: bool = False) -> set[str]:
    """YAML restricted-* rules with a live entry: a flow list `[error, x]` or a block list of `- ` items, the first
    a severity other than off, with at least one more item (comments dropped). api: a restricted-syntax rule counts
    only when an item's selector names an API (_names_api). ponytail: a flow list splits at every comma"""
    out, lines = set(), text.splitlines()
    for m in YAML_RULE.finditer(text):
        value = m[3].split(" #")[0].strip()
        if value.startswith("["):
            items = [i for i in value.strip("[]").split(",") if i.strip()]
        elif value:
            continue  # a severity alone sets no entry
        else:
            row, indent, items = text[:m.start()].count("\n") + 1, len(m[1]), []
            for line in lines[row:]:
                bare = line.split(" #")[0] if not line.lstrip().startswith("#") else ""
                if not bare.strip():
                    continue
                if len(bare) - len(bare.lstrip()) <= indent:
                    break
                if bare.lstrip().startswith("- "):
                    items.append(bare.lstrip()[2:])
        if len(items) > 1 and not OFF.fullmatch(items[0]) and not (api and m[2].endswith("restricted-syntax") and not any(
                _names_api(re.sub(r"^selector:\s*", "", i.strip()).strip("'\" ")) for i in items[1:])):
            out.add(m[2])
    return out


def _openers(masked: str, at: int):
    """The index of the `{` of each object literal holding position `at`, innermost first."""
    depth = 0
    for i in range(at - 1, -1, -1):
        if masked[i] in "}])":
            depth += 1
        elif masked[i] in "{[(":
            if depth:
                depth -= 1
            elif masked[i] == "{":
                yield i


def _scope(text: str, base: str, mine: list[str], anchored: bool):
    """reach(masked, at): the config block holding position `at` (the innermost object with its own `files`) lints
    some of the component's files, after that block's `ignores`/`excludeFiles`; a block with no `files` lints
    everything. anchored: flat config (globs relative to base); else eslintrc/oxlint `overrides`, where a glob with
    no `/` matches at any depth. ponytail: a `files` that is no array literal (a variable) reaches everything."""
    def reach(masked: str, at: int, which: bool = False):
        """which: the set of the component's files the block lints, not whether it lints some."""
        for start in _openers(masked, at):
            files = _own_key(text, masked, start, "files")
            if files is None:
                continue
            if any("$" in g for g in files):  # a template literal glob (`${...}`): unread, reaches everything
                return set(mine) if which else True
            out = (_own_key(text, masked, start, "ignores") or []) + (
                _own_key(text, masked, start, "excludeFiles") or [])
            hit = (f for f in mine if _ignored(files, base, f, anchored) and not _ignored(out, base, f, anchored))
            return set(hit) if which else any(hit)
        return set(mine) if which else True
    return reach


# A restricted-syntax selector bans an API only when the node it reports
# (its last compound, after the last combinator) names one: a callee, member, property, identifier or import source
# (`CallExpression[callee.name='fetch']`, `ImportDeclaration[source.value='x']`). A node type or syntax form
# (`ForInStatement`, `TSEnumDeclaration`, `*`, `Program`) or the shape of a named call's argument
# (`CallExpression[callee.object.name='x'] > ObjectExpression`) bans none
API_ATTR = re.compile(r"\[\s*(?:[\w$]+\.)*(?:name|source\.value)\s*=")
LITERAL = re.compile(r"""(["'`])((?:\\.|(?!\1)[^\\])*)\1""")
SELECTOR_KEY = re.compile(r"""["']?selector["']?\s*:\s*""")


def _top(selector: str):
    """(index, character) of each character of an esquery selector outside brackets, parentheses and quotes."""
    depth, quote = 0, None
    for i, c in enumerate(selector):
        if quote:
            quote = None if c == quote and selector[i - 1] != "\\" else quote
        elif c in "'\"" or c == "/" and depth:
            quote = c
        elif c in "([":
            depth += 1
        elif c in ")]":
            depth -= 1
        elif not depth:
            yield i, c


def _names_api(selector: str) -> bool:
    """Some comma-separated selector's subject (its last compound, `:not(...)` and `:has(...)` dropped) has an
    attribute naming an API (API_ATTR)."""
    cuts = [-1] + [i for i, c in _top(selector) if c == ","] + [len(selector)]
    for part in (selector[a + 1:b].strip() for a, b in itertools.pairwise(cuts)):
        subject = part[max([i for i, c in _top(part) if c in " \t\n>~+"], default=-1) + 1:]
        while m := re.search(r":(?:not|has)\(", subject):
            depth, close = 0, len(subject)  # ponytail: a parenthesis inside a quoted value miscounts
            for i in range(m.end() - 1, len(subject)):
                depth += (subject[i] == "(") - (subject[i] == ")")
                if not depth:
                    close = i
                    break
            subject = subject[:m.start()] + subject[close + 1:]
        # the source of an import: `ImportExpression > Literal[value='ioredis']`
        if API_ATTR.search(subject) or re.search(r"Import\w*\s*>\s*Literal\[\s*value\s*=", part):
            return True
    return False


def _entry_api(entry: str, text: str = "") -> bool | None:
    """A restricted-syntax entry (a selector string or a `{selector, message}` object) bans an API (_names_api);
    None when its selector cannot be read (a name, a computed or templated selector, a spread of anything but an
    array literal, inline or bound in the config `text` itself)."""
    entry = entry.strip()
    spread = entry.startswith("...")
    entry = entry[3:].strip() if spread else entry
    # a name bound in the same file to an array (spread) or object (an entry) literal is read there
    if re.fullmatch(r"[A-Za-z_$][\w$]*", entry) and (decl := re.search(
            rf"(?:const|let|var)\s+{re.escape(entry)}\s*(?::[^=]+)?=\s*(?=[\[{{])", text)):
        entry = text[decl.end():decl.end() + _close(_mask(text[decl.end():]), 0)]
    if spread:
        if not entry.startswith("["):
            return None
        masked, cur, depth, named = _mask(entry), 1, 0, []
        for i in range(1, _close(masked, 0)):
            depth += (masked[i] in "{[(") - (masked[i] in "}])")
            if depth < 0 or masked[i] == "," and depth == 0:
                named.append(_entry_api(entry[cur:i]) if entry[cur:i].strip() else False)
                cur = i + 1
        return True if True in named else None if None in named else False
    if entry[:1] == "{":
        key = SELECTOR_KEY.search(entry)
        entry = entry[key.end():] if key else ""
        if entry.startswith("["):  # `selector: [...].join(", ")`: any of its strings naming an API bans one
            return True if any(_names_api(s) for _, s in LITERAL.findall(entry[:_close(_mask(entry), 0)])) else None
    lit = LITERAL.match(entry)
    if not lit:
        return None
    return True if _names_api(lit[2]) else None if "${" in lit[2] else False


def _live_rules(text: str, reach=None, warn: bool = True, api: bool = False, unsure: set | None = None) -> set[str]:
    """The restricted-* rules (and their @typescript-eslint/ and n/ forms) set on, with at least one entry after
    comments are stripped: an entry is a string, an object or array holding one as a value (not a key), or a name
    or spread the audit cannot read (taken as live). reach: see _scope; YAML rules are not scoped. warn: False
    leaves out a rule at warn, which fails no run. api: True leaves out a restricted-syntax rule
    none of whose entries bans an API (_entry_api); one with an entry the audit cannot read goes into unsure."""
    masked, out = _mask(text), set()
    found = {}  # rule -> [(position, live)] in text order, a severity-only "off" too
    for m in LIVE_RULES.finditer(masked):
        if OFF_VALUE.match(masked, m.end()):
            found.setdefault(m.group(1), []).append((m.start(), False))
        if masked[m.end():m.end() + 1] != "[" or reach and not reach(masked, m.start()):
            continue  # a severity alone sets no entry
        end = _close(masked, m.end())
        parts, depth, cur = [], 0, m.end() + 1
        for i in range(m.end() + 1, end - 1):
            depth += (masked[i] in "{[(") - (masked[i] in "}])")
            if masked[i] == "," and depth == 0:
                parts.append((cur, i))
                cur = i + 1
        parts.append((cur, end - 1))
        parts = [(a, b) for a, b in parts if masked[a:b].strip()]
        if not parts or re.fullmatch(r"""\s*(["']?)(off|0)\1\s*""", text[parts[0][0]:parts[0][1]]):
            continue
        if not warn and re.fullmatch(r"""\s*(["']?)(warn|1)\1\s*""", text[parts[0][0]:parts[0][1]]):
            continue
        if api and m.group(1).endswith("restricted-syntax"):
            named = [_entry_api(text[a:b], text) for a, b in parts[1:]]
            if True not in named:
                if None in named and unsure is not None:
                    unsure.add(m.group(1))
                continue
        if any(not text[a:b].strip().startswith(("{", "[")) or any(
                not re.match(r"\s*:", text[a:b][s.end():]) for s in STRING.finditer(text[a:b])) for a, b in parts[1:]):
            out.add(m.group(1))
            found.setdefault(m.group(1), []).append((m.start(), True))
    # A later block switching the rule off for files (an oxlint `overrides` entry, a flat
    # config block) wins there: the rule counts only if, for some file of the component, the last block that sets
    # it and lints that file sets it live. ponytail: one config text at a time, in text order
    for rule in [r for r in out if reach and r in found and not found[r][-1][1]]:
        state = {}
        for at, on in sorted(found[rule]):
            state.update(dict.fromkeys(reach(masked, at, True), on))
        if not any(state.values()):
            out.discard(rule)
    return out | _yaml_live(text, api)


def _inline_plugin(text: str, reach=None, rule_on=None) -> bool:
    """An ESLint config's `plugins` names a plugin with rules defined in the config itself (an object literal with
    `rules`, inline or bound to a name in the file) or imported from a relative path. reach: see _scope.
    rule_on(names): a plugin registered under a name counts when a rule of that name is on for a file
    of the component."""
    masked = _mask(text)
    for m in re.finditer(r"""(?<![\w$])["']?plugins["']?\s*:\s*\{""", masked):
        if reach and not reach(masked, m.start()):
            continue
        start = m.end() - 1
        end = _close(masked, start)
        if re.search(r"""\{\s*["']?rules["']?\s*:""", masked[start + 1:end]):
            return True
        for key, name in re.findall(r"""[{,]\s*(?:["']?([\w$@/-]+)["']?\s*:\s*)?([A-Za-z_$][\w$]*)\s*(?=[,}])""",
                                    masked[start:end]):
            decl = re.search(rf"""(?:const|let|var)\s+{re.escape(name)}\s*=\s*\{{""", masked)
            bound = decl and "rules" in _object_keys(masked, decl.end() - 1, _close(masked, decl.end() - 1))
            imported = re.search(rf"""import\s+{re.escape(name)}\s+from\s+['"]\.\.?/|"""
                                 rf"""{re.escape(name)}\s*=\s*require\(\s*['"]\.\.?/""", text)
            if (bound or imported) and (rule_on is None or rule_on({key or name})):
                return True
    return False


# a rule key set in a config: `"<...name...>": <value>`; its value is off when it is "off", 0 or [ "off" | 0, ... ]
_RULE_OFF = re.compile(r"""^\s*(?:(['"])off\1|0\b|\[\s*(?:(['"])off\2|0\b))""")


def _rule_set(text: str, name: str, reach) -> bool:
    """A config block that lints some file of the component (reach, see _scope) sets the
    rule (any plugin prefix, quoted or a YAML key) to a value that is not off, and for some such file no later
    block switches it off. A plain mention (a comment, a plugin import) sets nothing."""
    masked = _mask(text)
    hits = [(m.start(), not OFF_VALUE.match(masked, m.end())) for m in re.finditer(
        r"""(?m)(?:["'](?:[@\w.-]+/)*|^[ \t]*(?:[@\w.-]+/)*)""" + re.escape(name) + r"""["']?[ \t]*:[ \t\n]*""", masked)]
    if not any(on and reach(masked, at) for at, on in hits):
        return False
    if hits[-1][1]:
        return True
    state = {}
    for at, on in hits:
        state.update(dict.fromkeys(reach(masked, at, True), on))
    return any(state.values())


def _rule_on(text: str, name: str) -> bool:
    """The config names the rule and does not only switch it off (`import/no-restricted-paths` set to "off"
    is no boundary check). Text that names it but sets no value (a plugin import, settings) counts as before."""
    if name not in text:
        return False
    values = [text[m.end():] for m in re.finditer(r"""['"][^'"]*""" + re.escape(name) + r"""[^'"]*['"]\s*:""", text)]
    return not values or any(not _RULE_OFF.match(v) for v in values)


def facts(repo: Path, files: list[str], component: dict, owned: list[str] | None = None) -> dict:
    dirs = lookup_dirs(component)
    listed = set(files)

    here = {d: [] for d in dirs}
    for f in files:
        d, _, name = f.rpartition("/")
        if (d or ".") in here:
            here[d or "."].append(name)

    def names(d: str) -> list[str]:
        if d not in here:  # a folder outside the lookup dirs (a `next build <dir>`'s)
            here[d] = [f.rpartition("/")[2] for f in files if (f.rpartition("/")[0] or ".") == d]
        return sorted(here[d])

    def package(d: str) -> dict:
        def read() -> dict:
            data = _read_json(Path(repo) / in_dir(d, "package.json"), shared=True) if in_dir(
                d, "package.json") in listed else None
            return data if isinstance(data, dict) else {}
        return _once(files, repo, ("package", d), read)

    def member_dirs() -> dict:
        """Package name -> the directory of the first package.json (outside node_modules) of that name."""
        def make() -> dict:
            out = {}
            for f in files:
                if "package.json" in f and PurePosixPath(f).name == "package.json" \
                        and "node_modules" not in PurePosixPath(f).parts:
                    d = str(PurePosixPath(f).parent)
                    name = package(d).get("name")
                    if isinstance(name, str):  # ponytail: only a str name can equal the str asked for
                        out.setdefault(name, d)
            return out
        return _once(files, repo, ("member_dirs",), make)

    def member_dir(name: str) -> str | None:
        """The directory of the repo's package.json (outside node_modules) named `name`, or None."""
        return member_dirs().get(name)

    def eslint_at(d: str) -> str | None:
        """ESLint config text in directory d (config files plus package.json eslintConfig), or None. An ESLint that
        loads flat configs only (rc_dead) reads no legacy config."""
        found = [n for n in names(d) if re.fullmatch(r"eslint\.config\.(js|mjs|cjs|ts)", n)
                 or not rc_dead and ESLINTRC.fullmatch(n)]
        pkg = {} if rc_dead else package(d)
        if not found and "eslintConfig" not in pkg or eslint_gone():
            return None
        return "".join(_read_text(Path(repo) / in_dir(d, n)) for n in found) + (
            json.dumps(pkg["eslintConfig"]) if "eslintConfig" in pkg else "")

    @functools.cache
    def eslint_dead(d: str) -> str | None:
        """Why the ESLint config in d configures nothing. A flat config
        that exports an empty array sets no rule; a legacy config whose
        `extends` names a relative file that is not in the repository (nor git-ignored: a generated one) cannot
        load. None when it may lint."""
        flat = [n for n in names(d) if re.fullmatch(r"eslint\.config\.(js|mjs|cjs|ts)", n)]
        found = flat[:1] or ([] if rc_dead else [n for n in names(d) if ESLINTRC.fullmatch(n)])
        for n in found:
            path = in_dir(d, n)
            text = _read_text(Path(repo) / path)
            bare = "".join(_mask(text, False).split())
            if flat and re.fullmatch(r"(?:exportdefault|module\.exports=)\[\];?", bare):
                return f"{path} is an empty ESLint config: it sets no rule"
            for m in () if flat else re.finditer(r"""["']?extends["']?\s*:\s*(\[[^\]]*\]|["'][^"']*["'])""",
                                                 _mask(text, False)):
                for spec in _strings(m[1]):
                    at = posixpath.normpath(posixpath.join(d, spec))
                    if not spec.startswith(".") or any(c in listed for c in (
                            at, at + ".js", at + ".cjs", at + ".json", at + ".yml", at + ".yaml", at + "/index.js")):
                        continue
                    every = unexcluded()[0]
                    if any(c in every for c in (at, at + ".js", at + ".cjs", at + ".json", at + ".yml", at + ".yaml",
                                                at + "/index.js")):
                        continue
                    try:  # exit 1: not ignored, so not a file a build generates
                        gone = subprocess.run(["git", "check-ignore", "-q", at], cwd=repo, capture_output=True,
                                              timeout=20, check=False).returncode == 1
                    except (OSError, subprocess.SubprocessError):
                        gone = False
                    if gone:
                        return f"{path} extends {spec}, which is not in the repository: ESLint cannot load it"
        return None

    def unexcluded() -> tuple[set, dict]:
        return _once(files, repo, ("unexcluded",), unexcluded_)

    def unexcluded_() -> tuple[set, dict]:
        """Every file of the checkout (`exclude` not applied) and package name -> directory over them: an excluded
        config package (a `common/eslint-config/**`) is owned by no component, yet ESLint loads it."""
        every, by_name = set(list_files(Path(repo))), {}
        for f in sorted(every):
            if PurePosixPath(f).name == "package.json" and "node_modules" not in PurePosixPath(f).parts:
                data = _read_json(Path(repo) / f)
                if isinstance(data, dict) and isinstance(data.get("name"), str):
                    by_name.setdefault(data["name"], str(PurePosixPath(f).parent))
        return every, by_name

    def shared_eslint(spec: str) -> str | None:
        """The config file a workspace package name an ESLint config imports resolves to, or None."""
        p = _package_base(repo, spec, member_dir)
        if p in listed:
            return p
        if "eslint" not in spec:
            return None
        every, names_ = unexcluded()
        p = _package_base(repo, spec, names_.get)
        return p if p in every else None

    def pulled(text: str, d: str, seen: set) -> list[str]:
        """The text of each ESLint config file a config in d extends or imports by relative path or by a workspace
        package's name, followed on."""
        out = []
        # a workspace package imported by name (`@repo/eslint-config`) names a config by the package, not the file
        packaged = {p: s for s in IMPORTED.findall(text) if (p := shared_eslint(s))}
        for ref in re.findall(r"""["'](\.\.?/[^"'\s]+)["']""", text) + list(packaged):
            p = ref if ref in packaged else posixpath.normpath(posixpath.join(d, ref))
            p = p if ref in packaged else next((c for c in (p, p + ".js", p + ".json") if c in listed), None)
            name = packaged.get(p, PurePosixPath(p).name if p else "")
            if p in seen or "eslint" not in name or re.search("plugin|rules", name) or len(seen) > 10:
                continue
            seen.add(p)
            got = _read_text(Path(repo) / p)
            out += [got] + pulled(got, str(PurePosixPath(p).parent), seen)
        return out

    def eslint_chain(start: list[str]) -> list[tuple[str, str]] | None:
        """(text, directory its `files` globs are relative to) of the nearest ESLint config in `start` (directories,
        nearest first) and of the configs it pulls in: a relative extends or import of another ESLint config file,
        and for a legacy .eslintrc without `root: true`, the next one up (ESLint's cascade). None when none."""
        d = next((d for d in start if eslint_at(d) is not None), None)
        if d is None:
            return None
        out = []
        for up in ancestors(d):
            if (text := eslint_at(up)) is None:
                continue
            got = [text] + pulled(text, up, set())
            out += [(_inline_rules(t), up) for t in got]
            legacy = not any(re.fullmatch(r"eslint\.config\.(js|mjs|cjs|ts)", n) for n in names(up))
            # `root: true` in a config this one extends stops the cascade too
            if not legacy or any(re.search(r"""["']?root["']?\s*:\s*true""", t) for t in got):
                break
        return out

    def module(path: str, spec: str) -> str | None:
        """The repo file a module specifier in `path` names: a relative path, or a workspace package's export."""
        if spec.startswith("."):
            p = posixpath.normpath(posixpath.join(str(PurePosixPath(path).parent), spec))
            return next((c for c in (p, p + ".mjs", p + ".js", p + ".ts", p + ".mts") if c in listed), None)
        p = _package_base(repo, spec, member_dir)
        if p is None and (d := member_dir(spec)) is not None:  # a bare package name with no exports: its `main`
            main = package(d).get("main")
            p = posixpath.normpath(in_dir(d, main)) if isinstance(main, str) else None
        return p if p in listed else None

    def vite_lint(path: str, depth: int = 0) -> str | None:
        """The Oxlint config a vite-plus config sets, following `export { default } from "..."` (a root
        vite.config.ts that re-exports a workspace package's config), up to 3 hops."""
        text = _read_text(Path(repo) / path)
        again = re.match(r"""\s*export\s*\{\s*default\s*\}\s*from\s*["']([^"']+)["']\s*;?\s*$""", text)
        if again:
            p = module(path, again[1])
            return vite_lint(p, depth + 1) if p and depth < 3 else None

        def imported(name: str) -> str | None:
            spec = next((s for names_, s in re.findall(r"""import\s*\{([^}]*)\}\s*from\s*["']([^"']+)["']""", text)
                         if name in re.findall(r"[\w$]+", names_)), None)
            p = spec and module(path, spec)
            return _read_text(Path(repo) / p) if p else None
        return _lint_block(text, imported)

    def ox_imports(path: str, text: str, seen: set) -> list[str]:
        """The text of each module an Oxlint config imports or re-exports from, by relative path or a workspace
        package's name, followed on (up to 20 modules): config fragments the config composes."""
        out = []
        for spec in OX_IMPORT.findall(text):
            p = module(path, spec)
            if p is None or p in seen or len(seen) >= 20:
                continue
            seen.add(p)
            got = _read_text(Path(repo) / p)
            out += [got] + ox_imports(p, got, seen)
        return out

    ox_extended = set()  # the texts read through an Oxlint `extends`

    def ox_extends(path: str, text: str, seen: set) -> list[str]:
        """The text of each config an Oxlint config's `extends` names, by relative path or a
        workspace package's file, followed on (up to 20). Read as part of the extending config (its globs relative
        to that config, as for ESLint)."""
        try:
            data = _json_text(text) if text.lstrip().startswith("{") else None
        except ValueError:
            data = None
        ext = data.get("extends") if isinstance(data, dict) else None
        out = []
        for spec in [ext] if isinstance(ext, str) else ext if isinstance(ext, list) else []:
            p = module(path, spec) if isinstance(spec, str) else None
            if p is None and isinstance(spec, str):  # a config package the audit's `exclude` leaves out is still loaded
                every, names_ = unexcluded()
                p = posixpath.normpath(posixpath.join(str(PurePosixPath(path).parent), spec)) if spec.startswith(
                    ".") else _package_base(repo, spec, names_.get)
                p = p if p in every else None
            if p is None or p in seen or len(seen) >= 20:
                continue
            seen.add(p)
            got = _read_text(Path(repo) / p)
            out += [got] + ox_extends(p, got, seen)
        return out

    def ox_at(d: str) -> list[tuple[str, str]]:
        """(path, text) of each Oxlint config in d: its own files, and a vite-plus config's `lint` block."""
        out = [(in_dir(d, n), _read_text(Path(repo) / in_dir(d, n))) for n in names(d) if n in OXLINT]
        # the fragments the config imports (a shared config package's tiers): read as written in it
        out += [(f, t) for f, text in list(out) for t in ox_imports(f, text, {f})]
        ext = [(f, t) for f, text in list(out) for t in ox_extends(f, text, {f})]
        ox_extended.update(t for _, t in ext)
        out += ext
        for n in names(d):
            if VITE.fullmatch(n) and (block := vite_lint(in_dir(d, n))) is not None:
                out.append((in_dir(d, n), block))
        return out

    def nx_project(d: str) -> dict:
        """The Nx project.json in d as data, {} when there is none or it cannot be read."""
        def read() -> dict:
            path = in_dir(d, "project.json")
            data = _read_json(Path(repo) / path) if path in listed else None
            return data if isinstance(data, dict) else {}
        return _once(files, repo, ("nx_project", d), read)

    def nx_name(d: str) -> str | None:
        """The project's Nx name: project.json's `name`, else the package.json name, else the folder's (nx.dev,
        "Project Configuration")."""
        if not nx_project(d):
            return None
        name = nx_project(d).get("name") or package(d).get("name")
        return name if isinstance(name, str) else PurePosixPath(d).name

    def nx_targets(d: str) -> dict[str, str]:
        """The project.json targets of d the audit reads, as the command each runs in the project's
        folder: `nx:run-commands` with `cwd` set to the project (its `command`, or its `commands` in order),
        `nx:run-script` (the package.json script), and the ESLint, Jest and Vitest executors on their defaults. Any
        other target (another executor, commands run from the workspace root, a target a plugin infers) is not read."""
        targets = nx_project(d).get("targets")
        out = {}
        for name, spec in (targets.items() if isinstance(targets, dict) else ()):
            if not isinstance(spec, dict) or not isinstance(spec.get("executor"), str):
                continue
            executor = spec["executor"]
            options = spec["options"] if isinstance(spec.get("options"), dict) else {}
            plugin, _, kind = executor.rpartition(":")
            if kind == "run-commands":
                cmds = [options.get("command")] if "command" in options else [
                    c.get("command") if isinstance(c, dict) else c for c in options.get("commands") or []]
                cwd = options.get("cwd")
                # without `cwd` the commands run from the workspace root
                here = d == "." if cwd is None else isinstance(cwd, str) and posixpath.normpath(
                    cwd.replace("{projectRoot}", d)) == d
                if cmds and here and all(isinstance(c, str) and "{" not in c for c in cmds):
                    out[name] = " && ".join(cmds)
            elif executor == "nx:run-script" and isinstance(options.get("script"), str):
                out[name] = f"npm run {options['script']}"
            elif (plugin.split("/")[-1], kind) in NX_EXECUTORS and not options.get("lintFilePatterns"):
                out[name] = NX_EXECUTORS[plugin.split("/")[-1], kind]
        return out

    def turbo_json(path: str) -> dict:
        def read() -> dict:
            data = _read_json(Path(repo) / path) if path in listed else None
            return data if isinstance(data, dict) else {}
        return _once(files, repo, ("turbo_json", path), read)

    def turbo_commands(d: str) -> dict[str, str]:
        """With turbo's `futureFlags.experimentalTaskCommand`, a task's own `command` (an
        argument list, or `{"javascript": [...]}` for a package.json package) is what `turbo run` runs for it: the
        package's own turbo.json task, else the root's `<name>#<task>` (`//#<task>` for the root package), else the
        root's `<task>` when the package's turbo.json lists that task. A task whose command is not a list of strings
        (`null` switches it off) adds nothing; a package.json script of the same name wins."""
        root = turbo_json("turbo.json")
        flags = root.get("futureFlags")
        if not isinstance(flags, dict) or flags.get("experimentalTaskCommand") is not True or not package(d):
            return {}
        def tasks_of(data: dict) -> dict:
            got = data.get("tasks")
            return got if isinstance(got, dict) else {}
        top, own = tasks_of(root), tasks_of(turbo_json(in_dir(d, "turbo.json"))) if d != "." else {}
        name = package(d).get("name")
        pre = "//#" if d == "." else f"{name}#" if isinstance(name, str) else "\0"
        out = {}
        for t in {*own, *(k[len(pre):] for k in top if k.startswith(pre))}:
            spec = next((s for s in (own.get(t), top.get(f"{pre}{t}"), top.get(t) if t in own and d != "." else None)
                         if isinstance(s, dict) and "command" in s), None)
            cmd = spec and spec["command"]
            cmd = cmd.get("javascript") if isinstance(cmd, dict) else cmd
            if isinstance(cmd, list) and cmd and all(isinstance(w, str) for w in cmd):
                out[t] = shlex.join(cmd)
        return out

    def scripts_of(d: str) -> dict[str, str]:
        found = package(d).get("scripts")
        return {**turbo_commands(d), **nx_targets(d), **{n: b for n, b in (
            found.items() if isinstance(found, dict) else ()) if isinstance(b, str)}}

    mine = owned_files(files, component, owned)
    # Script pools: None holds the scripts of every package.json at or above the root, nearest first, since CI
    # may run the component's or the workspace's; each workspace package the component owns is its own pool,
    # reached through a task runner (Nx, turbo) or from its own scripts.
    merged, origin = {}, {}  # origin: the directory of the package.json a merged script comes from
    for d in reversed(dirs):
        merged.update(scripts_of(d))
        origin.update(dict.fromkeys(scripts_of(d), d))
    members = sorted({str(PurePosixPath(f).parent) for f in mine if "json" in f
                      and PurePosixPath(f).name in ("package.json", "project.json")
                      and "node_modules" not in PurePosixPath(f).parts} - set(dirs))
    pools = {None: merged, **{d: scripts_of(d) for d in members}}
    project_names = {None: {n for d in dirs for n in (package(d).get("name"), nx_name(d))},
                     **{d: {package(d).get("name"), nx_name(d)} for d in members}}
    known = []  # every package.json script name in the repo, read when a task runner is first met

    def defined(target: str) -> bool:
        if not known:
            known.append(_once(files, repo, ("known",), lambda: {
                n for f in files if "json" in f and PurePosixPath(f).name in ("package.json", "project.json")
                and "node_modules" not in PurePosixPath(f).parts for n in scripts_of(str(PurePosixPath(f).parent))}))
        return target in known[0]

    def resolve(targets: list[str], project: str | None, runner: str = "") -> tuple[set, list[str]]:
        """The (pool, script) entries a task runner's targets run for this component, and the targets that are
        no package.json script anywhere (an Nx project.json or inferred target, which the audit does not read).
        turbo runs the root package.json's script only as a registered root task."""
        hit, missing = set(), []
        if isinstance(project, list) and SUBST in project:
            # What it could run here is unknown (never credited), and only where a task exists
            could, missing = resolve(targets, None, runner)
            return set(), missing + [SUBST + t for t in dict.fromkeys(t for _, t in could)]
        filtered = isinstance(project, list)
        if filtered:  # turbo's --filter values: the packages they select, or every package when one is not read
            project = turbo_selection(tuple(project))
            filtered = project is not None
        if isinstance(project, tuple) and not all(n in member_dirs() or n in nx_names() for n in project[0] | project[1]):
            project = None  # a name no package.json or project.json has: not read, so every project

        turbo = runner.startswith("turbo")

        def in_ws(p, t) -> bool:
            """turbo runs tasks only in the packages of its workspace;
            a package of a nested workspace of its own is not one."""
            ws = turbo_members()
            return not turbo or ws is None or (p if p is not None else origin.get(t, ".")) in ws

        def owners(p, t) -> set:
            """The packages a script entry belongs to: under a turbo filter the one package it is in (a script
            at or above the component comes from one package.json, not from each above it)."""
            return {package(origin.get(t, ".")).get("name")} if filtered and p is None else project_names[p]
        for t in targets:
            # `nx run p:a:b` is target a:b, or target a with configuration b
            found = next((c for c in [t] + ([t.rsplit(":", 1)[0]] if project and ":" in t else []) if defined(c)), None)
            if found is None:
                missing.append(t)
                continue
            hit |= {(p, found) for p, s in pools.items() if found in s and in_ws(p, found) and (
                        project is None or project in project_names[p] if not isinstance(project, tuple)
                        else (not project[0] or project[0] & owners(p, found)) and not project[1] & owners(p, found))
                    and not (runner.startswith("turbo") and p is None and origin.get(found) == "."
                             and turbo_skips_root(repo, files, found))}
        if runner.startswith("turbo") and (project is None or filtered):
            same, up = turbo_deps(tuple(t for t in targets if t not in missing))
            # the package a script is in: a member pool's, or for the root-side pool, the component's own package
            # a script came from (a root script turbo runs only as a root task: not followed here)
            def pkg_names(p, t) -> set:
                return project_names[p] if p is not None else (
                    {package(origin[t]).get("name")} if origin.get(t, ".") != "." else set())
            # Under a filter the tasks `dependsOn` adds run in the selected packages
            # (`build`) and in their workspace dependencies (`^build`), not in every package
            chosen = None if project is None else (project[0] or set(workspace_graph())) - project[1]
            needed = depended() if chosen is None else _closure(chosen, workspace_graph())
            hit |= {(p, t) for p, s in pools.items() for t in same if t in s and pkg_names(p, t) and in_ws(p, t)
                    and (chosen is None or pkg_names(p, t) & chosen)}
            hit |= {(p, t) for p, s in pools.items() for t in up if t in s and pkg_names(p, t) & needed and in_ws(p, t)}
        return hit, missing

    def shared(fn):
        """`fn`'s answer depends on the repository only: worked out once per audit file list."""
        return lambda *args: _once(files, repo, (fn.__name__, *args), lambda: fn(*args))

    @shared
    def turbo_members() -> frozenset | None:
        """The package directories of the root workspace (pnpm-workspace.yaml / package.json `workspaces`), the
        root included; None when the root declares none. ponytail: turbo is taken to run at the root"""
        found = _members(repo, _listed(files), ".")
        return None if found is None else frozenset(found)

    @shared
    def nx_names() -> frozenset:
        """The Nx name of every project.json project."""
        return frozenset(nx_name(str(PurePosixPath(f).parent)) for f in files
                         if "project.json" in f and PurePosixPath(f).name == "project.json" and "node_modules" not in f)

    @shared
    def workspace_graph() -> dict:
        """Package name -> the workspace packages its package.json depends on."""
        return {n: {k for key in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies")
                    if isinstance(table := package(d).get(key), dict) for k in table if k in member_dirs()}
                for n, d in member_dirs().items()}

    @shared
    def turbo_back() -> dict:
        graph = workspace_graph()
        return {n: {m for m, deps in graph.items() if n in deps} for n in graph}

    @shared
    def turbo_selection(filters: tuple) -> tuple[frozenset, frozenset] | None:
        """The (selected, excluded) package names of turbo `--filter` values (turborepo.com,
        "Filtering": a name or name glob, `!name`, `name...` with its dependencies, `...name` with its dependents,
        `^` leaving the package itself out). None when a value is not read (a directory, `{...}`, `[git range]`,
        an expression, a name no package.json has): every package, as before."""
        graph = workspace_graph()
        back = turbo_back()
        include, exclude = set(), set()
        for raw in filters:
            f = raw.strip("'\"")
            negated, f = f.startswith("!"), f.lstrip("!")
            dependents, dependencies = f.startswith("..."), f.endswith("...")
            f = f.removeprefix("...").removesuffix("...")
            bare, f = "^" in f, f.strip("^")
            if not f or any(c in f for c in "{}[]$^") or f.startswith(".") or "/" in f and not f.startswith("@"):
                return None
            named = {n for n in graph if fnmatch.fnmatchcase(n, f)}
            if not named:
                return None
            got = set() if bare else set(named)
            got |= _closure(named, graph) - named if dependencies else set()
            got |= _closure(named, back) - named if dependents else set()
            (exclude if negated else include).update(got)
        return frozenset(include), frozenset(exclude)

    @shared
    def turbo_deps(targets: tuple) -> tuple[set, set]:
        """The tasks the root turbo.json's `dependsOn` makes turbo run first for these targets,
        followed through the tasks they depend on: (in the same package, `typecheck`; in the package's workspace
        dependencies, `^typecheck`). ponytail: root turbo.json only; `pkg#task` entries and package turbo.json
        files are not read."""
        data = _read_json(Path(repo) / "turbo.json") if "turbo.json" in listed else None
        tasks = data.get("tasks", data.get("pipeline")) if isinstance(data, dict) else None
        tasks = tasks if isinstance(tasks, dict) else {}
        same, up, todo = set(), set(), list(targets)
        for _ in range(6):  # levels of dependsOn
            nxt = []
            for t in todo:
                dep = tasks.get(t, {}).get("dependsOn") if isinstance(tasks.get(t), dict) else None
                for e in dep if isinstance(dep, list) else []:
                    if not isinstance(e, str) or "#" in e or e.startswith("$"):
                        continue
                    if e.startswith("^"):
                        up.add(e[1:])
                    elif e not in same and e not in targets:
                        same.add(e)
                        nxt.append(e)
            todo = nxt
        return same, up

    @shared
    def depended() -> frozenset:
        """The package names some package.json of the repo depends on (a workspace dependency's tasks are what
        turbo's `^task` runs)."""
        return frozenset(n for f in files if PurePosixPath(f).name == "package.json" and "node_modules" not in f
                         for k in ("dependencies", "devDependencies", "peerDependencies")
                         if isinstance(got := package(str(PurePosixPath(f).parent)).get(k), dict) for n in got)

    def runs(name: str) -> list[str]:
        return [f"{r} {name}" for r in RUNNERS] + ([f"npm {name}"] if name in ("test", "start") else [])

    def calls(pool, body: str, base: str = ".") -> tuple[set, list[str], list[str]]:
        """The entries a script body runs (`npm run x`, `yarn x`, npm-run-all patterns, Nx and turbo targets),
        the reasons a task runner in it cannot be followed, and the runners it uses. After `cd <dir>` a script call
        runs `<dir>`'s package script: this component's when `<dir>` is one of its packages, else none (a
        root `cd e2e && npm run test`). base: the directory the script runs in."""
        own = pools[pool]
        here, moved, where = [], [], None
        for seg in segments(body):
            if m := re.fullmatch(r"\s*cd\s+([^\s$`]+)\s*", seg):
                where = posixpath.normpath(posixpath.join(base, m[1]))
            elif where is None:
                here.append(seg)
            elif where in pools or where in dirs:
                moved.append((where if where in pools else None, seg))
        text = "\n".join(here)
        out = {(pool, n) for n in own if runs_any(text, runs(n))}
        out |= {(None, n) for n in merged if n not in own and pool is not None and runs_any(text, runs(n))}
        out |= {(p, n) for p, seg in moved for n in pools[p] if runs_any(seg, runs(n))}
        out |= {(pool, n) for pattern in _run_all(body) for n in own if pattern.fullmatch(n)}
        why, runners = [], []
        for cmd, targets, project, runner in _invocations(body):
            hit, missing = resolve(targets, project, runner)
            out |= hit
            why += [_unfollowed(cmd, t) for t in missing]
            runners.append(runner)
        return out, why, runners

    def body_reaches(entry, body: str, kind_tokens: list[str]) -> bool:
        """A script body runs one of the tools on a path that reaches the component's files, read like a CI
        command run in the script's own package directory."""
        cwd = origin.get(entry[1], ".") if entry[0] is None else entry[0]
        # A package script the root package.json also defines is not what `pnpm <name>` at the
        # root runs: a next build in it is not credited through that name
        shadowed = entry[0] is None and cwd != "." and entry[1] in scripts_of(".")
        for seg in segments(body):
            seg = VP_LINT.sub("oxlint", seg)  # tsc -b / --build: adapters.CI_TOOLS reads them
            if any(runs_token(seg, t) and command_reaches(seg, cwd, t, mine, files) for t in kind_tokens):
                return True
            if "tsc" in kind_tokens and type_checks(seg, cwd, shadowed) or "eslint" in kind_tokens and next_lints(
                    seg, cwd) and not shadowed:
                return True
        return False

    def type_checks(seg: str, cwd, shadowed: bool = False) -> bool:
        """`oxlint --type-check` (with --type-aware) reports TypeScript's own diagnostics: a
        type check of the files it lints. `next build` type-checks its app."""
        view = tool_at(seg, "oxlint")
        # `vp check` type-checks too when the vite-plus config where it runs sets
        # `typeCheck: true` (viteplus.dev, "Check"), on the files it is given
        if tool_at(seg, "vp check") is not None and "--no-lint" not in seg and any(
                VITE.fullmatch(posixpath.basename(f)) and posixpath.dirname(f) == ("" if cwd in (None, ".") else cwd)
                and re.search(r"\btypeCheck\s*:\s*true\b", _read_text(Path(repo) / f)) for f in files
                if "vite.config." in f) and command_reaches(VP_LINT.sub("oxlint", seg), cwd, "oxlint", mine, files):
            return True
        # A tsup/tsdown declaration build in a package script type-checks the package it runs in (so
        # `turbo build --filter=web` runs tsup with `dts: true` in the packages web depends on), as
        # the core credits one CI runs itself; not under isolatedDeclarations (dts_unchecked)
        if not dts_unchecked and ("tsup" in seg or "tsdown" in seg) and any(
                (got := _tsup(repo, listed, list(words), cwd)) and got[0] == "full" for words, _ in stages(seg)) and any(
                _under(f, posixpath.normpath(cwd or ".")) for f in mine):
            return True
        return bool(view) and "--type-check" in view and command_reaches(seg, cwd, "oxlint", mine, files) or (
            not shadowed and (got := next_build(seg, cwd)) is not None and got[0])

    @functools.cache
    def next_build(seg: str, cwd) -> tuple[bool, bool] | None:
        """(type-checks, lints) the component for `next build [dir]` (nextjs.org, "next build"), else None. It
        runs tsc on its app unless next.config sets typescript.ignoreBuildErrors. It runs ESLint only with `next` 15
        or older (a version the app's package.json pins), an ESLint config at or above the app, and some of the
        component's files in the folders it lints (app, pages, components, lib, src, or next.config's eslint.dirs),
        unless next.config sets eslint.ignoreDuringBuilds."""
        view = tool_at(seg, "next") if "next" in seg else None
        if not view:
            return None
        got = _next_build(repo, listed, view, cwd)
        args = [w for w in view[1:] if not w.startswith("-")]
        d = posixpath.normpath(posixpath.join(cwd or ".", *args[1:2]))
        if got is None or "$" in d or not any(d == "." or f.startswith(d + "/") for f in mine):
            return None
        version = next((v for a in ancestors(d) for k in ("dependencies", "devDependencies")
                        if isinstance(deps_ := package(a).get(k), dict) and isinstance(v := deps_.get("next"), str)), "")
        pinned = re.fullmatch(r"[\^~=v]?\s*(\d+)(?:\.[\dx*]+)*(?:-[\w.]+)?", version.strip())
        conf = next((c for c in (in_dir(d, n) for n in NEXT_CONFIGS) if c in listed), None)
        dirs_ = re.search(r"\bdirs\s*:\s*\[([^\]]*)\]", _read_text(Path(repo) / conf)) if conf else None
        lint_dirs = [s[2].strip("./") for s in STRING.finditer(dirs_[1])] if dirs_ else [
            "app", "pages", "components", "lib", "src"]
        lints = (got[1] and bool(pinned) and int(pinned[1]) <= 15
                 and any(eslint_at(a) is not None for a in ancestors(d))
                 and any(f.startswith(posixpath.join(d, x).removeprefix("./") + "/") for f in mine for x in lint_dirs))
        # its tsc runs the app's own tsconfig.json: it checks what that project reaches (not every file below)
        tc = in_dir(d, "tsconfig.json")
        checks = got[0] and tc in listed and ts_reaches(repo, tc, listed, [
            f for f in mine if f.endswith(SOURCES) and (d == "." or f.startswith(d + "/"))], base_of)
        return checks, lints

    def next_lints(seg: str, cwd) -> bool:
        return bool((got := next_build(seg, cwd)) and got[1])

    entries = {(p, n): b for p, s in pools.items() for n, b in s.items()}
    edges = {e: calls(e[0], b, origin.get(e[1], ".") if e[0] is None else e[0]) for e, b in entries.items()}
    # The words a script passes to the script it runs (`lint` is `pnpm run linter ./src`) are
    # that script's arguments there. ponytail: a script some script runs with such words is read only with them,
    # never bare
    passed = {}
    for e, b in entries.items():
        for callee in edges[e][0]:
            if callee in entries and (extra := _passed_args(b, runs(callee[1]))):
                passed.setdefault(callee, []).append(extra)

    def bodies(e) -> list[str]:
        return [f"{entries[e]} {extra}" for extra in passed[e]] if e in passed else [entries[e]]

    def at_of(e) -> str:
        return origin.get(e[1], ".") if e[0] is None else e[0]

    def shadowed_at(name: str, cwd: str | None) -> bool:
        """The package.json where a command runs defines the script itself, narrowed to named workspace packages
        (`npm test --workspace=@x/a`), and the merged one is another's. ponytail: only an explicit npm/pnpm/yarn
        filter counts; a body that fans out (turbo, nx, lerna, `-ws`) is left to the fan-out reading."""
        at = posixpath.normpath(cwd or ".")
        body = scripts_of(at).get(name, "") if "$" not in at and at in dirs and origin.get(name) != at else ""
        # a filter that names the component's own package (or folder) runs its script after all
        own = [str(package(origin[name]).get("name") or ""), posixpath.basename(origin[name])] if name in origin else []
        if any(n and n in body for n in own):
            return False
        return bool(re.search(r"(?:^|\s)(?:--workspace[= ]|-w\s|--filter[= ]|-F\s)", body)) and not re.search(
            r"\b(?:turbo|nx|lerna)\b|(?:^|\s)(?:-ws|--workspaces|-r|--recursive)(?:\s|$)", body)
    # Oxlint configs at or above the root, nearest first (a nested one usually extends the root's): the nearest
    # counts unless its ignorePatterns leave out every source file of the component
    ox_found = [c for d in dirs for c in ox_at(d)]
    ox_configs, ox_texts = [f for f, _ in ox_found], [t for _, t in ox_found]
    sources = [f for f in mine if f.endswith(SOURCES)]
    oxlint = bool(ox_configs) and not _oxlint_ignores_all(repo, ox_texts[0], ox_configs[0], sources)
    oxlint_run = any(PurePosixPath(w).name == "oxlint" for b in entries.values()
                     for seg in SEGMENT.split(VP_LINT.sub("oxlint", b)) for w in _words(seg))

    @shared
    def eslint_gone() -> bool:
        """ESLint is not installed and never run. The repo's manifests list dev tools, none of
        them ESLint, an eslint-* package or a tool bundling it (xo, standard, gts), and no package script, CI
        command, pre-commit hook or make/just recipe says `eslint`: its config lints nothing."""
        manifests = [package(str(PurePosixPath(f).parent)) for f in files if PurePosixPath(f).name == "package.json"
                     and "node_modules" not in PurePosixPath(f).parts]
        tables = [t for m in manifests for k in ("dependencies", "devDependencies", "peerDependencies",
                                                 "optionalDependencies") if isinstance(t := m.get(k), dict) and t]
        if not tables or any("eslint" in n or n in ("xo", "standard", "ts-standard", "gts") for t in tables for n in t):
            return False
        said = [b for m in manifests for b in (m.get("scripts") or {}).values() if isinstance(b, str)] if all(
            isinstance(m.get("scripts") or {}, dict) for m in manifests) else ["eslint"]
        said += [cmd for _, cmd, _ in ci_runs(repo, files)]
        said += [_read_text(Path(repo) / f) for f in files if PurePosixPath(f).name in (
            ".pre-commit-config.yaml", "Makefile", "justfile", "Justfile", "Taskfile.yml", "lefthook.yml")]
        return not any(ESLINT_WORD.search(t) for t in said)

    deps = {n: v for d in reversed(dirs) for key in ("dependencies", "devDependencies")
            if isinstance(table := package(d).get(key), dict) for n, v in table.items()}
    # ESLint 9 loads flat configs only unless ESLINT_USE_FLAT_CONFIG=false, and ESLint 10 dropped eslintrc
    # (eslint.org, "Configuration Migration Guide"): there a legacy .eslintrc* or eslintConfig configures nothing
    eslint_major = _ts_major(repo, deps, listed, "eslint") or 0
    rc_dead = eslint_major >= 10 or eslint_major == 9 and not any(FLAT_OFF.search(t) for t in list(entries.values()) + [
        _read_text(Path(repo) / f) for f in files if f.startswith(".github/") or PurePosixPath(f).name.startswith(".env")])
    rc_seen = [in_dir(d, n) for d in dirs for n in names(d) if ESLINTRC.fullmatch(n)] + [
        in_dir(d, "package.json") + " eslintConfig" for d in dirs if "eslintConfig" in package(d)] if rc_dead else []
    chain = eslint_chain(dirs)
    dead = [in_dir(d, n) for d in dirs for n in names(d) if ESLINT_FLAT.fullmatch(n) or ESLINTRC.fullmatch(n)]
    eslint_text = None if chain is None else "".join(t for t, _ in chain)
    # a dependency-cruiser rule is "warn" unless it says otherwise, and warnings fail no run: a warn-only config
    # gates nothing (dependency-cruiser rules reference, "severity")
    cruise_cfgs = [in_dir(d, n) for d in dirs for n in names(d)
                   if CRUISER_FILE.fullmatch(n) and CRUISER_ERROR.search(_read_text(Path(repo) / in_dir(d, n)))]
    ci = ci_runs(repo, files, component, owned)
    runs_at = [(b, origin.get(e[1], ".") if e[0] is None else e[0]) for e, b in entries.items()] + [
        (cmd, posixpath.normpath(d or ".")) for _, cmd, d in ci]
    # A dependency-cruiser config, default-named
    # or named by `depcruise --config <file>`, counts for the components a depcruise run's path targets
    # reach (in a package script at or above the component or in its packages, or a CI command), when the globs the
    # config or a JSON file it imports names match a file. cruise_seen: the readable runs of a default-named config
    # that miss the component; cruise_blind: a run whose targets cannot be read
    cruiser, cruise_seen, cruise_blind = False, [], False
    for body, cwd in [(b, d) for d in list(dirs) + members for b in scripts_of(d).values()] + runs_at[len(entries):]:
        for seg in segments(body) if "cruise" in body else ():
            if (got := _cruise_args(_words(seg))) is None:
                continue
            cfg = got[0] or next((n for n in names(cwd) if CRUISER_FILE.fullmatch(n)), None)
            if cfg is None:
                continue
            if any(c in t for t in got[1] for c in "$`"):
                cruise_blind = True
            elif _cruiser_reaches(repo, listed, cfg, got[1], cwd, mine):
                cruiser = True
            elif posixpath.normpath(posixpath.join(cwd, cfg)) in cruise_cfgs:
                cruise_seen.append(seg.strip())

    def lint_unreached(token: str) -> bool:
        """Every run of the linter the audit read (a
        package script at or above the component or in its packages, a CI command) names paths, and none holds a
        file of the component: the rules of its config apply to none of it."""
        seen = [(seg, cwd) for body, cwd in [(b, at_of(e)) for e in entries for b in bodies(e)] + runs_at[len(entries):]
                if token in body or token == "oxlint" and "vp " in body
                for seg in segments(VP_LINT.sub("oxlint", body)) if tool_at(seg, token) is not None]
        return bool(seen) and not any(command_reaches(seg, cwd, token, mine, files) for seg, cwd in seen)

    if oxlint and lint_unreached("oxlint"):
        oxlint = False
    if chain is not None and lint_unreached("eslint"):
        chain = eslint_text = None
    credited = ast_grep_rules(repo, files, mine)
    rules = bool(credited)

    # Each path root is judged on its own: a linter or tsconfig counts only when found at or above every root, and
    # strict only when strict at every root; the first root names the tool.
    roots = component_roots(component)

    def under(root: str) -> list[str]:
        """The component's files under one path root: its sources when it has any."""
        got = [f for f in mine if root == "." or f.startswith(root + "/")]
        return [f for f in got if f.endswith(SOURCES)] or got

    def eslint_ignores_all(d: str, src: list[str]) -> bool:
        """The ESLint config in d ignores every one of the files: flat-config global ignores (relative to d, also
        from configs it imports), or legacy ignorePatterns up the cascade and .eslintignore at the root. An ignore
        list the audit cannot read ignores nothing."""
        if not src:
            return False
        if any(ESLINT_FLAT.fullmatch(n) for n in names(d)):
            texts = [_read_text(Path(repo) / in_dir(d, n)) for n in names(d) if ESLINT_FLAT.fullmatch(n)]
            pats = [_eslint_ignores(t, True) for t in texts + [p for t in texts for p in pulled(t, d, set())]]
            pats = [p for got in pats if got for p in got]
            return bool(pats) and all(_ignored(pats, d, f, True) for f in src)
        layers = list(eslint_chain([d]) or [])
        if ".eslintignore" in listed:
            layers.append(("ignorePatterns: " + json.dumps([ln.strip() for ln in _read_text(Path(repo) / ".eslintignore")
                                                            .splitlines() if ln.strip() and not ln.startswith("#")]),
                           "."))
        pats = [(got, up) for t, up in layers if (got := _eslint_ignores(t, False))]
        # the cascade applies outermost first and an extended config before the one extending
        # it, so a package's `!**/*` un-ignores what the root's `**/*` ignored (the Nx layout); .eslintignore last
        tail = pats[-1:] if ".eslintignore" in listed else []
        pats = pats[:len(pats) - len(tail)][::-1] + tail

        def gone(f: str) -> bool:
            state = False
            for p, up in pats:
                state = _ignored(p, up, f, False, state)
            return state
        return bool(pats) and all(gone(f) for f in src)

    def eslint_files_miss(d: str, src: list[str]) -> bool:
        """The flat ESLint config in d sets rules only in blocks whose `files` match none of the
        files, so it lints them with no rule at all. Not decided (False) when the config pulls in another config
        file, or a block may cover them (_flat_files)."""
        flat = [n for n in names(d) if ESLINT_FLAT.fullmatch(n)]
        if not src or len(flat) != 1:
            return False
        text = _read_text(Path(repo) / in_dir(d, flat[0]))
        blocks = _flat_files(text)
        if blocks is None or pulled(text, d, {in_dir(d, flat[0])}):  # itself aside (a `files` entry naming it)
            return False
        return not any(_ignored(globs, d, f, True) for globs in blocks for f in src)

    ignored = []  # the roots whose ESLint config ignores all their files
    no_rules = {}  # root -> why its ESLint or Oxlint config is no linter for it (empty, dead, all off)
    unmatched = []  # those among them it leaves out by its blocks' `files` instead

    def deno_lints(up: list[str], src: list[str]) -> bool:
        """deno lint configured by a deno.json(c) `lint` section at or above the root, or run
        (its default rules) by a package script or CI command whose path arguments (else its working directory)
        reach a source file of the component (any root's, as for Biome). ponytail: lint.include/exclude not read."""
        if any(isinstance(c := _read_json(Path(repo) / in_dir(d, n)), dict) and isinstance(c.get("lint"), dict)
               for d in up for n in names(d) if n in ("deno.json", "deno.jsonc")):
            return True
        for body, cwd in runs_at:
            for seg in segments(body):
                if (view := tool_at(seg, "deno lint")) is None:
                    continue
                args, skip = [], False
                for w in view[2:]:
                    if not skip and not w.startswith("-"):
                        args.append(posixpath.normpath(posixpath.join(cwd, w)))
                    skip = not skip and w in ("-c", "--config")
                if any(t == "." or f.startswith(t + "/") or f == t for t in args or [cwd] for f in src):
                    return True
        return False

    def linter_in(root: str) -> str | None:
        up = ancestors(root)
        near = next((d for d in up if eslint_at(d) is not None), None)
        if near is not None:
            src = [f for f in under(root) if f.endswith(SOURCES)]
            if why := eslint_dead(near):
                ignored.append(root)
                no_rules[root] = why
            elif eslint_ignores_all(near, src):
                ignored.append(root)
            elif eslint_files_miss(near, src):
                ignored.append(root)
                unmatched.append(root)
            else:
                return "eslint"
        ox = [c for d in up for c in ox_at(d)]
        src = [f for f in under(root) if f.endswith(SOURCES)]
        # a script running oxlint lints the component unless the nearest config's ignorePatterns leave out every one
        # of its source files (a `docker/**`; a `**/*.js` over scripts/ alone still leaves its .ts)
        judged = sources if oxlint_run else src
        if (oxlint_run or ox) and not (ox and _oxlint_ignores_all(repo, ox[0][1], ox[0][0], judged)):
            if not (ox and _ox_no_rules(ox[0][1], ox[0][0], src or under(root))):
                return "oxlint"
            no_rules[root] = "; ".join(filter(None, [no_rules.get(root), (
                f"{ox[0][0]} switches every Oxlint category off and sets no rule on for this component's files")]))
        bio = [in_dir(d, n) for d in up for n in names(d) if n in ("biome.json", "biome.jsonc")]
        if not bio:
            return ("xo" if any(any(map(XO.fullmatch, names(d))) or "xo" in package(d) for d in up)
                    else "deno lint" if deno_lints(up, sources) else None)
        # judged over all the component's sources below the config: Biome counts unless it leaves out every one
        d, config = str(PurePosixPath(bio[0]).parent), _read_json(Path(repo) / bio[0])
        src = [f for f in sources if d == "." or f.startswith(d + "/")]
        if _biome_linter(repo, listed, bio[0]) is False:  # Biome with its linter off only formats
            return None
        return "biome" if not src or any(_biome_covers(config, d, f) for f in src) else None

    def strict_at(tsconfig: str, root: str) -> tuple[bool | None, str | None]:
        """Strict where the root's files are checked. A tsconfig with `references` that sets no strict itself (a
        solution config for `tsc -b`) is judged by the referenced projects, one level, that cover those files."""
        data = _read_json(Path(repo) / tsconfig)
        refs = data.get("references") if isinstance(data, dict) else None
        # A config with references that checks the root's files itself is judged on its own
        if isinstance(refs, list) and "strict" not in (_options(repo, tsconfig, members=member_dir, deps=deps) or {}) \
                and not ts_reaches(repo, tsconfig, listed, under(root), base_of, refs=False):
            here_files, covering = under(root), []
            for ref in refs:
                p = ref.get("path") if isinstance(ref, dict) else None
                if not isinstance(p, str):
                    continue
                p = posixpath.normpath(posixpath.join(str(PurePosixPath(tsconfig).parent), p))
                p = p if p in listed else in_dir(p, "tsconfig.json")  # a folder holds its tsconfig.json
                if p not in listed:
                    continue
                if ts_reaches(repo, p, listed, here_files, base_of):
                    covering.append(p)
            unread = None  # why a covering project's strict cannot be read
            for p in covering:
                ok, why = _strict(repo, p, member_dir, ts6, deps)
                if ok is None:
                    unread = unread or why
                elif not ok:
                    return False, why or f"tsc strict mode is off in {p}, a project {tsconfig} references"
            if covering:
                return (None, unread) if unread else (True, None)
            # a solution config sets no strict and no referenced project checks these files: strict by default
            # would credit a config that type-checks none of them
            return False, None
        return _strict(repo, tsconfig, member_dir, ts6, deps)

    # TypeScript 6.0 made `strict` default to true (typescriptlang.org release notes, "strict is now true by default")
    ts6 = (_ts_major(repo, deps, listed) or 0) >= 6

    def base_of(tsconfig: str, data: dict) -> list[str | None]:
        return _bases(repo, tsconfig, data, 0, member_dir)

    linters = [linter_in(r) for r in roots]
    # a root whose every source the ESLint config ignores on purpose (one generated file in public/) does
    # not veto the roots it lints
    kept = [found for r, found in zip(roots, linters) if found or r not in ignored]
    linter = kept[0] if kept and all(kept) else None
    # `eslint -c <flat config>` in a package script or CI command configures ESLint for the paths it lints, wherever
    # the config sits (a .config/eslint.config.js beside a package.json eslintConfig ESLint 9 never loads)
    # (and its global ignores, relative to where it runs, leave in some source of the component)
    linter = linter or next(("eslint" for body, cwd in runs_at for seg in segments(body) if runs_token(seg, "eslint")
                             and (m := re.search(r"(?<!\S)(?:-c|--config)[\s=]+([^\s;&|]+)", seg))
                             and ESLINT_FLAT.fullmatch(PurePosixPath(m[1]).name)
                             and (at := posixpath.normpath(posixpath.join(cwd, m[1]))) in listed
                             and command_reaches(seg, cwd, "eslint", mine, files)
                             and not (sources and all(_ignored(_eslint_ignores(_read_text(Path(repo) / at), True) or [],
                                                               cwd, f, True) for f in sources))), None)
    # the roots no ESLint config is at or above (read for linter_miss below)
    no_eslint = [r for r in roots if r not in ignored and not any(eslint_at(d) is not None for d in ancestors(r))]
    if ignored and len(ignored) == len(roots):  # ESLint lints none of the component: its rules count for nothing
        chain = eslint_text = None
    tsconfigs = [next((in_dir(d, "tsconfig.json") for d in ancestors(r) if in_dir(d, "tsconfig.json") in listed), None)
                 for r in roots]
    # A tsconfig a `tsc -p <file>` names, in a package script or CI command, configures tsc
    # for the files it checks, where the nearest tsconfig.json checks none of a root's files
    named_tc = list(dict.fromkeys(
        c for body, cwd in runs_at if "-p" in body for seg in segments(body) for t in TSC_LIKE
        if (view := tool_at(seg, t)) for v in _flag_values(view, ("-p", "--project")) if "$" not in v
        for p in [posixpath.normpath(posixpath.join(cwd, v))] for c in [p if p in listed else in_dir(p, "tsconfig.json")]
        if c in listed))
    def type_checked(c: str, r: str) -> list[str]:
        """The root's files a named tsconfig type-checks: .js ones only with checkJs set in it (`allowJs`
        alone transpiles them). ponytail: checkJs read from that file's text, not its extends"""
        js = re.search(r'"checkJs"\s*:\s*true', _read_text(Path(repo) / c))
        return [f for f in under(r) if js or not f.endswith((".js", ".mjs", ".cjs", ".jsx"))]
    if named_tc:
        tsconfigs = [t if t and ts_reaches(repo, t, listed, under(r), base_of) else next(
            (c for c in named_tc if (got := type_checked(c, r)) and ts_reaches(repo, c, listed, got, base_of)), t)
            for r, t in zip(roots, tsconfigs)]
    # A tsconfig.json outside the root's ancestry whose `include`/`files` reach up into it (a sibling app's
    # `../../vite.config.ts`) configures tsc for the files it checks, judged like the nearest one: some of the root's
    # files. ponytail: patterns only; a file the program pulls in by an import is not followed
    if not all(tsconfigs):
        others = [f for f in files if PurePosixPath(f).name == "tsconfig.json" and "node_modules" not in f
                  and ".." in _read_text(Path(repo) / f)]
        tsconfigs = [t or next((c for c in others if ts_reaches(repo, c, listed, under(r), base_of, refs=False,
                                                                checked=True)), None) for r, t in zip(roots, tsconfigs)]
    tsconfig = next((t for t in tsconfigs if t), None)
    bare = [r for r, t in zip(roots, tsconfigs) if not t]
    # read by adapters.standard_checks like a scope miss: tsc counts for none of the component then
    tc_miss = (f"tsc is configured in {tsconfig}, but no tsconfig.json is at or above {', '.join(bare)}"
               if tsconfig and bare else None)
    # some root's nearest tsconfig (or a project it references) must check some of that root's files.
    # ponytail: any-file, not per root; per root failed whole components for one excluded folder (a bin/,
    # a build/) and so left a `build` (benchmarks/ checked, scripts/ excluded) passing
    misses = []
    for r, t in zip(roots, tsconfigs):
        got = [f for f in under(r) if f.endswith(SOURCES)]  # a root with no source file is not judged
        # A project checking none of the root's other sources (one .ts test beside .js code)
        # and few of its tests is no type checker for it. ponytail: "few" is under half; a test package passes
        nontest = [f for f in got if not JS_TEST_FILE.search(f)]
        tests = [f for f in got if JS_TEST_FILE.search(f)]
        if t and got:
            hit, few = bool(nontest) and ts_reaches(repo, t, listed, nontest, base_of), None
            if not hit and tests:
                checked = sum(ts_reaches(repo, t, listed, [f], base_of) for f in tests)
                hit = 2 * checked >= len(tests) if nontest else checked > 0
                few = f"{checked} of its {len(tests)} test files" if checked and not hit else None
            misses.append(None if hit else (r, t, few))
    if not tc_miss and misses and all(misses):
        r, t, few = next(m for m in misses if m)
        where = "this component's files" if r == "." else f"the files under {r}"
        tc_miss = (f"tsc is configured in {t}, but its project (files, include and exclude after extends; .js "
                   f"files only with allowJs or checkJs) checks none of {where}"
                   + (f" but {few}" if few else ""))
    def judge_strict(judged: list[tuple[str, str]], named=()) -> tuple[bool, str | None, str | None, str | None]:
        """(strict, detail, unknown, source) over (root, tsconfig) pairs: strict only when every one is. named: the
        configs CI type-checks with, named in the detail when off."""
        strict_unknown = strict_source = None
        # A root no project checks does not
        # veto strict for the roots that are checked
        checked = [(r, t) for r, t in judged if ts_reaches(repo, t, listed, under(r), base_of)] if len(judged) > 1 else judged
        for r, t in checked or judged:
            ok, why = strict_at(t, r)
            strict_source = strict_source or (why if ok else None)  # strict by a default the config leaves on
            if ok is None:  # unknown, unless another root is plainly not strict
                strict_unknown = strict_unknown or why
            elif not ok:
                return False, why or (f"tsc strict mode is off in {t}, the project CI type-checks with" if t in named
                                      else f"tsc strict mode is off in {t}" if len(set(tsconfigs)) > 1 else None), \
                    None, strict_source
        return bool(judged) and not strict_unknown, None, strict_unknown, strict_source
    strict, strict_detail, strict_unknown, strict_source = judge_strict(
        list(zip(roots, tsconfigs)) if tsconfig and not bare else [])
    # No committed tsconfig, and a .gitignore at or above the root ignores tsconfig
    # files: CI's tsc reads one generated at install (copied from a template), whose strict cannot be read
    ignored_tc = None if tsconfig else next((g for d in dirs if (g := in_dir(d, ".gitignore")) in listed and any(
        "tsconfig" in ln and not ln.lstrip().startswith(("#", "!")) for ln in _read_text(Path(repo) / g).splitlines())), None)
    if ignored_tc:
        strict_unknown = (f"{ignored_tc} git-ignores the component's tsconfig files (generated at install, such as "
                          "copied from a template), so the audit cannot read their strict setting")
    # each config text with the scope its blocks' `files` are read in
    # whether the ESLint config in each chain directory is a flat config (its globs relative to it), read now: `here`
    # is rebound further down
    flat = {b: any(ESLINT_FLAT.fullmatch(n) for n in names(b)) if b in here else True for _, b in chain or []}
    flat_at = flat.__getitem__
    scoped = [(t, _scope(t, b, mine, flat_at(b))) for t, b in chain or []]
    es_scoped = list(scoped)

    def es_rule_on(keys) -> bool:
        return any(_plugin_rule_on(t_, keys, r_) for t_, r_ in es_scoped)
    local_plugin = eslint_text is not None and any(
        _local_plugin(t, deps, r, es_rule_on) or _inline_plugin(t, r, es_rule_on) for t, r in scoped)
    eslint_text = eslint_text or ""
    ox_scoped = [(t, _scope(t, str(PurePosixPath(f).parent), mine, False)) for f, t in ox_found] if oxlint else []
    scoped += ox_scoped
    live = set().union(*(_live_rules(t, r) for t, r in scoped))
    # a rule at warn bans only where a run fails on warnings (`--max-warnings 0` in a script or CI command)
    strict_warn = any(re.search(r"--max-warnings[\s=]+0\b", b) for b, _ in runs_at)
    api_unsure: set[str] = set()  # restricted-syntax rules with a selector the audit cannot read
    live_error = set().union(*(_live_rules(t, r, warn=strict_warn, api=True, unsure=api_unsure) for t, r in scoped))
    # An Oxlint JS plugin from
    # the repo counts for the components a block that switches one of its rules on reaches. With none on for it the
    # check is no pass; under Oxlint it is then unknown, for the agent to read
    ox_own = [t for t in ox_texts if t not in ox_extended and _ox_local_plugin(t, member_dir)] if oxlint else []
    if ox_own and not local_plugin:
        named = [_ox_plugin_names(t, member_dir) for t in ox_own]
        names_, foreign = (set().union(*(n[i] for n in named)) for i in (0, 2))
        local_plugin = any(_plugin_rule_on(t, names_, r, any(n[1] for n in named), foreign) for t, r in ox_scoped)
    # A local plugin a shared config loads through `extends` counts when the component's own
    # config sets one of its rules on; set only in the shared config, its rules may be ports of generic ones
    # (a `naming-convention`), so the check is left unknown, never credited
    ox_shared = {n for t in ox_extended if oxlint and _ox_local_plugin(t, member_dir)
                 for n in re.findall(r"""["']name["']\s*:\s*["']([^"']+)["']\s*,\s*["']specifier["']\s*:\s*["']\.\.?/""", t)}
    ox_unsure = False
    if ox_shared and not local_plugin:
        names_ = "|".join(map(re.escape, ox_shared))
        rule_on = re.compile(rf"""["'](?:{names_})/[\w-]+["']\s*:\s*(?!\[?\s*(?:["']off["']|0\b))""")
        local_plugin = any(rule_on.search(_mask(t)) for t in ox_texts if t not in ox_extended)
        ox_unsure = not local_plugin

    @functools.cache
    def repo_dirs() -> frozenset:
        return _dirs(files)

    @shared
    def package_dirs() -> dict:
        """Package name -> directory, for the root workspace's members (every package.json of the repo outside
        node_modules when the root declares no workspace): a test fixture's package.json is not a package."""
        members = _members(repo, set(files), ".")
        return {package(d).get("name"): d for f in files if "package.json" in f and PurePosixPath(f).name == "package.json"
                and "node_modules" not in PurePosixPath(f).parts for d in [str(PurePosixPath(f).parent)]
                if members is None or d in members}

    @shared  # asked per file and spec; a large config holds hundreds
    def targets(spec: str, scope: str) -> list[str]:
        """The repo directories an import specifier a restricted-imports rule forbids names: a relative path from
        the scoped directory, a workspace package (name globs too), or a path glob's literal tail
        (`**/core/**`)."""
        if spec.startswith("."):
            return [t for t in [posixpath.normpath(posixpath.join(scope, spec))] if t in repo_dirs()]
        if spec.startswith(ALIAS):
            # The folder an alias names (`@/features`), under the nearest `src` (or app, or the
            # folder itself) going up from the scoped directory. ponytail: by convention, tsconfig `paths` not read
            rest = "/".join(itertools.takewhile(lambda p: not any(c in p for c in "*?[{"), spec[2:].split("/")))
            return next(([d] for a in ancestors(scope) for mid in ("src", "app", "")
                         if (d := posixpath.normpath(posixpath.join(a, mid, rest))) in repo_dirs() and d != "."), [])
        parts = spec.split("/")
        name = "/".join(parts[:2 if spec.startswith("@") else 1])
        got = [d for n, d in package_dirs().items() if isinstance(n, str) and fnmatch.fnmatchcase(n, name)
               ] if not parts[0].startswith("*") else []
        lit = "/".join(p for p in parts if p and not any(c in p for c in "*?[{"))
        if not got and not lit and (head := next((p for p in parts if p and p != "**"), None)) and head.strip("*"):
            # An all-glob specifier (`*back-end*`, `**/sdk-*`) names the packages and
            # directories whose name its first segment matches
            alts = _expand(head)
            return sorted({d for n, d in package_dirs().items() if isinstance(n, str) and any(
                fnmatch.fnmatchcase(n, g) for g in alts)} | {d for d in repo_dirs() if any(
                    fnmatch.fnmatchcase(PurePosixPath(d).name, g) for g in alts)})
        if got or not lit or lit == spec:
            return got
        return [d for d in repo_dirs() if d == lit or d.endswith("/" + lit)]

    def restricted_boundary(texts: list[tuple[str, str]], blocks_of=_restricted_blocks, half: bool = False,
                            anchored=None) -> bool:
        """For some file of the component, the restricted-imports rule in effect (the last block matching it that
        sets the rule) is scoped by a `files` glob to a directory and forbids importing an in-repo directory outside
        it, or a workspace package the file is not in: a declared boundary. A ban of the file's own package, a
        third-party module or a builtin, or one with no directory scope, is a banned-API entry only. half: for at
        least half the component's source files, not some file (a mixed root holding one fenced package)."""
        def apart(a: str, b: str) -> bool:
            return not (a == b or a.startswith(b + "/") or b.startswith(a + "/"))

        packages = set(package_dirs().values()) - {"."}

        folders = {posixpath.basename(p) for p in packages}

        def deep(spec: str, specs: list[str] = ()) -> bool:
            """The specifier (`@pkg/common/src`, `**/dist/**`) bans a package's
            source or build folder (after the package name, or a leading glob and a workspace package's folder
            name, every literal segment is one of DEEP_DIRS): how to import the package, not who may. So does a
            package name followed by globs only (`@acme/shared/*`) in a group that also bans a source or build
            folder and not the name itself: import only its entry point. A named subpath (`@acme/db/models`) is
            not."""
            spec = spec.lstrip("!")
            parts = [p for p in spec.split("/") if p]
            if spec.startswith((".", *ALIAS)) or not parts:
                return False
            globbed = any(c in parts[0] for c in "*?[{")
            lits = [p for p in parts[0 if globbed else 2 if spec.startswith("@") else 1:]
                    if not any(c in p for c in "*?[{")]
            if globbed and len(lits) > 1 and lits[0] in folders:
                lits = lits[1:]  # `**/shared/src/**`: the source folder of the workspace package in shared/
            if not globbed and not lits and len(parts) > (2 if spec.startswith("@") else 1):
                # `@acme/shared/*` beside `**/shared/src/**`: the same entry-point rule. Alone it may be who-may
                # (novu ruled a lone glob-only subpath ban a boundary), so only with a deep path in the group.
                name = "/".join(parts[:2 if spec.startswith("@") else 1])
                return name not in {s.lstrip("!") for s in specs} and any(
                    s != spec and deep(s) for s in specs)
            return bool(lits) and all(p in DEEP_DIRS for p in lits)

        def fences(specs: list[str], base: str) -> list[str]:
            """The specifiers that can declare a boundary: not a deep path, and an alias of the repo's own code
            only in a rule that bans nothing else's (a legacy-folder alias among third-party bans is one
            more banned-API entry)."""
            kept = [s for s in specs if not deep(s, specs)]
            if any(s.lstrip("!").startswith(ALIAS) for s in kept) and any(
                    s not in RESTRICT_KEYS and not in_repo(s, base) for s in kept):
                kept = [s for s in kept if not s.lstrip("!").startswith(ALIAS)]
            return kept

        def every_package(specs: list[str], scope: str, f: str, base: str, exacts: set) -> bool:
            """A package's own config (one in a workspace package's folder)
            sets the rule, and every module it names is a workspace package, one of them not the file's own: who
            may import that package, a boundary. A name under a workspace package's npm scope that names no package
            (`@acme/web*`, the web package unscoped) is one of the repo's own too. Each must ban the whole package:
            a subpath (`@acme/schemas/testing`) or an exact `paths` entry (its root only: import a subpath instead)
            bans an API surface. ponytail: a root config's unscoped ban of packages stays no boundary (it may
            retire a package)."""
            if base is None or not any(base == d or base.startswith(d + "/") for d in packages):
                return False
            named = [s for s in specs if s not in RESTRICT_KEYS]
            if any(s in exacts or any(p not in ("*", "**") for p in s.split("/")[2 if s.startswith("@") else 1:])
                   for s in named):
                return False
            got = [targets(s, scope) for s in named]
            return bool(named) and all((set(t) <= packages if t else own_scope(s)) and not s.startswith(
                ("!", ".", *ALIAS)) for s, t in zip(named, got, strict=True)) and any(
                not f.startswith(d + "/") for t in got for d in t)

        parsed, at = deciding(texts, blocks_of, anchored, **({"off": True} if blocks_of is _restricted_blocks else {}))
        if not parsed:
            return False
        # per config: the rules one of its own blocks switches off for some files
        allowlisted = {id(b): {o[0] for o in blocks if o[1] is not None and o[4]}
                       for _, _, blocks in parsed for b in blocks} if blocks_of is _restricted_blocks else {}
        pool, fenced = (sources or mine) if half else mine, 0
        for f in pool:
            last = {rule: (scope, fences(b[3], base), base, own, b[5] if len(b) > 5 else set(),
                           rule in allowlisted.get(id(b), ())) for rule, (scope, b, base, own) in at(f).items()}
            # An unscoped ban of a workspace package the file is not in counts when
            # another block switches the rule off for some files (an `overrides` allowlist of the permitted importers)
            if any(every_package(specs, scope, f, base if own else None, exacts) or any(
                    scoped and apart(t, scope) or (scoped or allowed) and t in packages
                    and not f.startswith(t + "/") for spec in specs for t in targets(spec, scope))
                   for rule, (scope, specs, base, own, exacts, allowed) in last.items()
                   for scoped in [scope != posixpath.normpath(base)]):
                fenced += 1
                if not half or 2 * fenced >= len(pool):
                    return True
        return False

    def deciding(texts: list[tuple[str, str]], blocks_of=_restricted_blocks, anchored=None, **kw):
        """The configs' restricted-imports blocks, and at(f): rule -> (scope, block,
        config directory, own) of the block that decides the rule for file f: the last block matching f in the
        nearest config that sets it (texts nearest first: eslint_chain's order). own: that config is its
        directory's own, not one it pulls in (an extended or imported config, which eslint_chain gives the
        puller's directory). ESLint replaces the options an extended or cascaded config gives a rule, it never
        merges them: a package override banning its siblings drops the root's lodash ban. anchored(base): whether
        that config's globs are relative to it (flat config), else a glob with no `/` matches at any depth
        (eslintrc `overrides`); None: anchored."""
        parsed = [(base, i == next(j for j, (_, b) in enumerate(texts) if b == base), got)
                  for i, (text, base) in enumerate(texts) if (got := blocks_of(text, base, **kw, **(
                      {} if anchored is None else {"anchored": anchored(base)})))]

        def at(f: str) -> dict:
            out = {}
            for base, own, blocks in parsed:
                last = {}
                for b in blocks:
                    g = posixpath.join(base, "**") if b[1] is None else next(
                        (g for g in b[1] if _glob_rx(g).fullmatch(f)), None)
                    if g and not any(_glob_rx(x).fullmatch(f) for x in b[2]):
                        last[b[0]] = (posixpath.normpath(_glob_free(g)), b, base, own)
                for rule, v in last.items():
                    out.setdefault(rule, v)
            return out
        return parsed, at

    def own_bans(texts: list[tuple[str, str]], anchored=None) -> bool:
        """For some file of the component, the restricted-imports rule in effect bans one of the
        repo's own modules by a `#` subpath import (package.json `imports`), also as a regex: a rule of the project's
        own, such as a barrel-import ban. A ban of relative paths (`.`, `../index`) or of a
        workspace package by name is generic import hygiene, keyed as no custom rule."""
        parsed, at = deciding(texts, anchored=anchored, raw=True)
        return bool(parsed) and any(re.match(r"[\^(]*#", spec) for f in mine for _, b, _, _ in at(f).values()
                                    for spec in b[3])

    @shared
    def in_repo(spec: str, scope: str) -> bool:
        """A restricted-imports specifier names the repo's own code: a relative path, or a workspace package or
        in-repo directory (targets), or a name under a workspace package's npm scope (own_scope)."""
        spec = spec.lstrip("!")
        return spec.startswith((".", *ALIAS)) or bool(targets(spec, scope)) or own_scope(spec)

    @functools.cache
    def own_scope(spec: str) -> bool:
        """The specifier (`@acme/web*`) is under the npm scope of a workspace
        package (`@acme/`), the repo's own name space, though it names no package of it."""
        head = spec.lstrip("!").split("/")[0]
        return head.startswith("@") and not any(c in head for c in "*?[{") and any(
            isinstance(n, str) and n.startswith(head + "/") for n in package_dirs())

    def foreign_ban(texts: list[tuple[str, str]], anchored=None) -> bool | None:
        """For some file of the component, the restricted-imports rule in effect bans a
        module that is not the repo's own (a third-party package, a builtin): a banned-API entry. False when every
        ban read is of the repo's own code (a boundary, credited under boundaries); None when no ban was read."""
        read, on, off = None, False, False
        parsed, at = deciding(texts, anchored=anchored, off=True)
        for f in mine if parsed else ():
            for scope, (_, _, _, specs, is_off, exacts), _, _ in at(f).values():
                on, off = on or not is_off, off or is_off
                whole = {s.lstrip("!") for s in specs if s not in exacts}
                for spec in specs:
                    if spec in RESTRICT_KEYS:
                        continue
                    # a ban of a package's subpaths only (`@scope/*/src`), or of its entry point only (an
                    # exact `paths` name: payload's `@payloadcms/ui`, import a subpath) bans an API surface; with
                    # the whole package banned too it is part of a boundary
                    parts = spec.lstrip("!").split("/")
                    name = "/".join(parts[:2 if parts[0].startswith("@") else 1])
                    sub = not spec.startswith((".", "*", *ALIAS)) and (
                        len(parts) > len(name.split("/")) or spec in exacts) and not (
                        name in whole or name + "/*" in whole or name + "/**" in whole)
                    if not in_repo(spec, scope) or sub:
                        return True
                    read = False
        # A rule a nearer config switches off wherever an outer one set it bans nothing
        return False if read is None and off and not on else read

    # Biome's noRestrictedImports (biomejs.dev, "noRestrictedImports": `paths` and `patterns`) in the nearest
    # biome.json at or above the component, scoped by an override's `includes` the way an ESLint block's `files` is
    bio_at = next((in_dir(d, n) for d in dirs for n in names(d) if n in ("biome.json", "biome.jsonc")), None)
    # With `linter.enabled: false` in the config that reaches the component Biome only formats: no
    # Biome rule, ban or plugin counts, and `biome ci` / `biome check` is no lint step
    bio_off = bool(bio_at) and _biome_linter(repo, listed, bio_at) is False
    bio_parts = _biome_parts(_read_json(Path(repo) / bio_at), str(PurePosixPath(bio_at).parent)) \
        if bio_at and not bio_off else []

    bio_root = str(PurePosixPath(bio_at).parent) if bio_at else "."
    # Biome lints nothing of a component its config's file filters leave out entirely:
    # no Biome run in CI, no Biome ban
    bio_out = bio_off or bool(bio_at) and bool(sources) and not any(
        _biome_covers(_read_json(Path(repo) / bio_at), bio_root, f) for f in sources)

    def bio_reaches(globs, excluded, folder=False) -> bool:
        """Some file of the component is in scope; folder: some is below a glob's literal folder (a rule that bans
        a file name matches no file that is there)."""
        return any((bio_root == "." or f.startswith(bio_root + "/")) if globs is None else any(
            (f.startswith(_glob_free(g) + "/") or _glob_free(g) == ".") if folder else _glob_rx(g).fullmatch(f)
            for g in globs) and (folder or not any(_glob_rx(g).fullmatch(f) for g in excluded)) for f in mine)

    def bio_blocks(parts, base):
        return [("noRestrictedImports", globs, excluded, [s for got in _biome_restricted(opts) for s in got
                                                          if s not in _biome_named(opts)])
                for globs, excluded, rules in parts if (opts := _biome_rule(rules, "noRestrictedImports")) is not None]
    # a `paths` ban of a module that is no repo package is a banned-API entry; `patterns` here guard layers
    bio_banned = not bio_out and any(bio_reaches(globs, excluded) and any(
        not m.startswith(".") and not targets(m, ".") or m in _biome_named(opts) for m in _biome_restricted(opts)[0])
        for globs, excluded, rules in bio_parts if (opts := _biome_rule(rules, "noRestrictedImports")) is not None)
    # useFilenamingConvention's `match` is a regex the project writes: a rule of its own (a repository-naming ban)
    bio_custom = any(bio_reaches(globs, excluded, True) and "match" in (_biome_rule(rules, "useFilenamingConvention") or {})
                     for globs, excluded, rules in bio_parts)

    def bio_chain(at: str, depth: int = 0) -> list[tuple[str, dict]]:
        """(path, config) of a Biome config and of each it extends."""
        data = _read_json(Path(repo) / at)
        if not isinstance(data, dict) or depth > 4:
            return []
        return [(at, data)] + [c for up in _biome_extends(repo, listed, at) for c in bio_chain(up, depth + 1)]

    # Biome's GritQL plugins (biomejs.dev, "Linter Plugins": `plugins` lists .grit files) are the repo's own rules
    # when every config in the chain lints some source of the component; one matching an import bans an API.
    # ponytail: top-level `plugins` only; an override's `plugins` is not read
    chain_b = bio_chain(bio_at) if bio_at and not bio_off else []
    grits = [posixpath.normpath(posixpath.join(str(PurePosixPath(at).parent), g)) for at, data in chain_b
             for g in data.get("plugins") or [] if isinstance(g, str) and g.endswith(".grit")]
    grits = [g for g in grits if g in listed] if all(
        not sources or any(_biome_covers(data, str(PurePosixPath(at).parent), f) for f in sources)
        for at, data in chain_b) else []
    bio_custom = bio_custom or bool(grits)
    bio_banned = bio_banned or any(GRIT_IMPORT.search(re.sub(r"(?m)//.*$", "", _read_text(Path(repo) / g)))
                                   for g in grits)

    def own_dep_rule() -> bool:
        """The repo's own Oxlint plugin sets a `<plugin>/no-undeclared-dependencies` rule at error (each package
        imports only what its package.json declares) whose block reaches a file in a workspace package. A
        file the root package.json owns is not fenced: the root declares the whole workspace's tooling."""
        if not (oxlint and any(_ox_local_plugin(t, member_dir) for t in ox_texts)):
            return False
        pkgs = [d for d in package_dirs().values() if d != "."]
        fenced = [f for f in mine if any(f.startswith(d + "/") for d in pkgs)]
        for f, t in ox_found:
            masked, reach = _mask(t), _scope(t, str(PurePosixPath(f).parent), fenced, False)
            for m in re.finditer(r"""["'][\w@./-]+/no-undeclared-dependencies["']\s*:\s*""", masked):
                if re.match(r"""(\[\s*)?(["']error["']|2\b)""", t[m.end():]) and reach(masked, m.start()):
                    return True
        return False

    @functools.cache
    def lint_boundary(tool: str) -> bool:
        """The linter's config holds a boundary rule that reaches the component."""
        if tool == "eslint":
            return bool(_rule_on(eslint_text, "boundaries/") or any(
                _rule_set(t, "no-restricted-paths", r) for t, r in scoped[:len(chain or [])])
                or restricted_boundary(chain or [], anchored=flat_at))
        if tool == "oxlint":
            return bool(oxlint and (any(BOUNDARY_RULE.search(_mask(t)) for t in ox_texts) or restricted_boundary(
                [(_helper_blocks(t), str(PurePosixPath(f).parent)) for f, t in ox_found]) or own_dep_rule()))
        return bool(bio_parts and restricted_boundary([(bio_parts, bio_root)], bio_blocks, half=True))

    boundary_tool = ("dependency-cruiser" if cruiser else
                     next((t for t in ("eslint", "oxlint", "biome") if lint_boundary(t)), False))
    # A test asserting import rules is a boundary check, run by the test runner
    from slopdr.findings import import_rule_tests
    # A test that builds its subject in a
    # temporary directory asserts a boundary tool's behaviour on fixtures, not the imports of this component
    rule_tests = [] if boundary_tool else [
        t for t in import_rule_tests(repo, owned_files(files, component, owned))
        if not re.search(r"\bmkdtemp(?:Sync)?\s*\(|\btmpdir\s*\(", _read_text(Path(repo) / t))]
    boundary_tool = boundary_tool or (f"an import-rule test ({rule_tests[0]})" if rule_tests else False)

    # vue-tsc, ngc, svelte-check, ember-tsc / glint and tsrx-tsc run tsc's checks over .vue, Angular, .svelte,
    # Glimmer and .tsrx sources
    oxlint_tokens = ["oxlint", "vp lint", "vp check"]
    tokens = {"linter": ["eslint"] + ["biome"] * (not bio_out) + ["xo"] + oxlint_tokens + ["deno lint"],
              "typechecker": ["tsc", "tsgo", "vue-tsc", "ngc", "svelte-check", "ember-tsc", "glint", "tsrx-tsc"],
              # The boundary check in CI is a run of the tool that declares the boundary, or of
              # each linter whose config holds a boundary rule for the component; no other lint run is one
              "boundary": ["depcruise", "dependency-cruiser"] * bool(cruiser)
              + ["eslint"] * (boundary_tool == "eslint" or bool(cruiser) and lint_boundary("eslint"))
              + oxlint_tokens * (boundary_tool == "oxlint" or bool(cruiser) and lint_boundary("oxlint"))
              + ["vitest", "jest", "node --test", "mocha", "bun test"] * bool(rule_tests)
              + ["biome"] * (boundary_tool == "biome")}
    # A tsup/tsdown dts build type-checks nothing under `isolatedDeclarations: true` (it writes
    # declarations from syntax alone); a base the audit cannot read may set it. (why, decided) for the core's dts
    # credit. ponytail: the component's tsconfig at each root, not the one at each build's own directory
    dts_unchecked = None
    for t in dict.fromkeys([t for t in tsconfigs if t] or [f for f in mine if PurePosixPath(f).name == "tsconfig.json"]):
        opts = _options(repo, t, members=member_dir, deps=deps) or {}
        if opts.get("isolatedDeclarations", (None,))[0] is True:
            dts_unchecked = ((f"{opts['isolatedDeclarations'][1]} sets isolatedDeclarations, so a tsup/tsdown "
                              "declaration build type-checks nothing"), True)
            break
        unread = opts.get(UNREAD_PACKAGE) or opts.get(UNREAD_FILE) or opts.get(UNREAD)
        if "isolatedDeclarations" not in opts and unread and not dts_unchecked:
            spec = unread[0] if isinstance(unread[0], str) else "a base"
            dts_unchecked = ((f"{t} extends {spec}, which the audit cannot read (a package outside the repository, "
                              "or a file not in the checkout); it may set isolatedDeclarations, under which a "
                              "tsup/tsdown declaration build type-checks nothing"), False)
    # Script indirection: a script reaches a tool when its body runs the tool or runs a script that does, followed
    # up to 5 hops; a cycle reaches nothing new. CI reaches a tool by running a root-side script that reaches it,
    # or a task runner whose targets do in the component's packages.
    reached = {}
    for kind, base in tokens.items():
        got = {e for e in entries if any(body_reaches(e, b, base) for b in bodies(e))}
        for _ in range(5):  # up to 5 hops
            if not (more := {e for e in entries if e not in got and edges[e][0] & got}):
                break
            got |= more
        reached[kind] = got
    tokens["typechecker"] += list(dict.fromkeys(seg for _, cmd, cwd in ci for seg in segments(cmd)
                                                if type_checks(seg, posixpath.normpath(cwd or "."))))
    tokens["linter"] += list(dict.fromkeys(seg for _, cmd, cwd in ci for seg in segments(cmd)
                                           if next_lints(seg, posixpath.normpath(cwd or "."))))
    direct =[(wf, text, *resolve(targets, project, runner), runner)
              for wf, cmd, _ in ci for text, targets, project, runner in _invocations(cmd)]
    for kind in tokens:
        tokens[kind] += [t for p, n in sorted(reached[kind], key=str) if p is None for t in runs(n)]
        tokens[kind] += list(dict.fromkeys(text for _, text, hit, _, _ in direct if hit & reached[kind]))

    # what CI runs, followed forward per workflow: the task runners it uses, their targets the audit cannot
    # follow, and the script bodies it reaches (with the package directory each runs in)
    unknown_ci = [_unfollowed(text, t) for _, text, _, missing, _ in direct for t in missing]
    # A workflow expression left among a turbo run's arguments may add tasks or filters: not read
    unknown_ci += [f"CI runs `{text}`, with a workflow expression among its arguments that the audit cannot read, so "
                   "it cannot tell which tasks it runs in which packages"
                   for _, text, _, _, runner in direct if runner.startswith("turbo") and "${{" in text]
    followed = [runner for *_, runner in direct]
    ci_scripts, seen = [], set()
    holds_mine = functools.cache(lambda k: any(_under(f, k) for f in mine))  # asked per command of each workflow
    for wf in dict.fromkeys(wf for wf, _, _ in ci):
        cmds = [cmd for w, cmd, d in ci if w == wf and not filtered_away(repo, _listed(files), cmd, d, None, mine)
                and (not d or holds_mine(known_dir(posixpath.normpath(d))))]
        said = frozenset().union(*map(command_words, cmds))  # a name CI never says is not run: skip the search
        # a script CI runs in a folder whose own package.json defines it is that one, not the component's of the
        # same name (a root `test` that runs another workspace's tests is not web's `test`)
        todo = {(None, n) for n in merged
                if said.issuperset(words_of(f"npm run {n}")[2:]) and any(
                    runs_any(cmd, runs(n)) and not shadowed_at(n, d) for w, cmd, d in ci if w == wf and cmd in cmds)}
        todo |= {e for w, _, hit, _, _ in direct if w == wf for e in hit}
        here = set()
        while todo:
            e = todo.pop()
            here.add(e)
            todo |= edges[e][0] - here
        ci_scripts += [(wf, b, at_of(e)) for e in sorted(here, key=str) for b in bodies(e)]
        seen |= here
    for e in sorted(seen, key=str):
        unknown_ci += edges[e][1]
        followed += edges[e][2]

    # The project a CI type check names (`tsc -p <config>`, `tsc -b <config>`, in a CI command or a package script
    # CI runs) is what strict is judged on for the root files it checks, not the nearest tsconfig.json (a
    # tsconfig.typecheck.json that extends it and turns strict off); with several, every one that checks them
    ci_named = list(dict.fromkeys(
        c for _, body, at in list(ci) + ci_scripts for seg in segments(body) for t in TSC_LIKE
        if (view := tool_at(seg, t)) and (got := _view_targets(view, posixpath.normpath(at or "."), t, files))
        for c in got[1] if c in listed))
    by_root = {r: [c for c in ci_named if (got := type_checked(c, r)) and ts_reaches(repo, c, listed, got, base_of)]
               for r in roots}
    if tsconfig and not bare and any(by_root.values()):
        strict, strict_detail, strict_unknown, strict_source = judge_strict(
            [(r, c) for r, t in zip(roots, tsconfigs) for c in by_root[r] or [t]], ci_named)

    # typescript-strict-plugin (its tsconfig `plugins` entry, `paths` relative to the tsconfig,
    # none = every file) checks its files in strict mode when CI runs `tsc-strict`; a file with `@ts-strict-ignore`
    # opts out, so strict holds only with none
    if not strict and not strict_unknown and tsconfig and any(
            runs_token(seg, "tsc-strict") for _, body, at in list(ci) + ci_scripts for seg in segments(body)
            if holds_mine(known_dir(posixpath.normpath(at or ".")))):
        plugged = []
        for r, t in zip(roots, tsconfigs):
            entry = next((p for p in (_options(repo, t, members=member_dir, deps=deps) or {}).get("plugins", ([],))[0]
                          if isinstance(p, dict) and p.get("name") == "typescript-strict-plugin"), None) if t else None
            if entry is None:
                break
            at, paths = str(PurePosixPath(t).parent), entry.get("paths")
            paths = [posixpath.normpath(posixpath.join(at, p)) for p in paths if isinstance(p, str)] if isinstance(
                paths, list) else [at]
            src = [f for f in under(r) if f.endswith(SOURCES)]
            if not all(any(p == "." or f == p or f.startswith(p + "/") for p in paths) for f in src):
                break
            plugged += src
        else:
            holes = [f for f in plugged if "@ts-strict-ignore" in _read_text(Path(repo) / f)]
            if not holes:
                strict, strict_detail = True, None
                strict_source = "typescript-strict-plugin covers every file, run by tsc-strict in CI"
            else:
                strict_detail = (f"{strict_detail or 'tsc strict mode is off'}; typescript-strict-plugin (tsc-strict "
                                 f"in CI) makes it strict except {len(holes)} files marked @ts-strict-ignore")
    # configs in sub-packages below the root, which the lookup above never reads (by file name)
    nested = {"linter": [] if linter else below_root(component, files, owned, lambda n: bool(
                  not rc_dead and ESLINTRC.fullmatch(n) and not eslint_gone()
                  or re.fullmatch(r"eslint\.config\.(js|mjs|cjs|ts)", n) and not eslint_gone() or re.fullmatch(r"\.?oxlintrc\.jsonc?|oxlint\.config\.m?ts|biome\.jsonc?", n)
                  or bool(XO.fullmatch(n)))),
              "typechecker": [] if tsconfig and not tc_miss else below_root(component, files, owned, lambda n: n == "tsconfig.json")}
    # read by adapters.standard_checks like a type checker's scope miss: ESLint run in CI lints none of the
    # component when its config ignores every source of it, or when no ESLint config is at or above it (ESLint lints
    # a file only below its config's folder, unless --config names one: an e2e or extension folder). Not
    # when CI or a script runs another linter, which may need no config.
    lint_miss = None
    segs = [s for c in [cmd for _, cmd, _ in ci] + list(entries.values()) for s in segments(c)]
    eslint_runs = [s for s in segs if runs_token(s, "eslint")]
    if not linter and not nested["linter"] and not any(runs_token(s, t) for s in segs for t in ["biome", "xo"] + oxlint_tokens) \
            and not any(re.search(r"(?<!\S)(?:-c|--config)(?:[\s=]|$)", s) for s in eslint_runs):
        if ignored and len(ignored) == len(roots):
            lint_miss = ("ESLint is configured, but every block of its flat config that sets rules has a `files` list "
                         "matching no source file of this component" if unmatched else
                         "ESLint is configured, but its ignores cover every source file of this component")
        elif eslint_runs and len(ignored) + len(no_eslint) == len(roots):
            lint_miss = (f"ESLint runs, but no ESLint config is at or above {', '.join(no_eslint)}, and ESLint lints only "
                         "files below its config's folder (or with --config)")
    if lint_miss is None and not linter and rc_seen and not nested["linter"] and not any(
            runs_token(s, t) for s in segs for t in ["biome", "xo"] + oxlint_tokens) \
            and not any(re.search(r"(?<!\S)(?:-c|--config)(?:[\s=]|$)", s) for s in eslint_runs):
        lint_miss = (f"{rc_seen[0]} is a legacy ESLint config, which ESLint {eslint_major} does not load (it reads "
                     "eslint.config.* only, and nothing sets ESLINT_USE_FLAT_CONFIG=false)")
    # A config that sets no rule (or cannot load) is no linter, and a run of that linter in CI lints with
    # nothing: read like a scope miss, so the run is not credited as a linter with its defaults either
    if not linter and not nested["linter"] and no_rules and not any(
            runs_token(s, t) for s in segs for t in ("biome", "xo", "deno lint")) and all(
            r in no_rules or r in ignored or r in no_eslint for r in roots):
        lint_miss = "; ".join(dict.fromkeys(no_rules.values()))
    if lint_miss is None and not linter and dead and eslint_gone():
        lint_miss = (f"{dead[0]} configures ESLint, but no package.json lists ESLint (or a package bundling it) and "
                     "no CI command or script runs it: the config lints nothing")
    # konsistent: an import ban among the conventions a CI-run `konsistent` check applies to the component is a
    # banned-API list; a konsistent config CI is not seen running leaves the check unknown, never credited
    config_unknown = {}
    k_runs = [(words, cwd or ".") for _, cmd, cwd in list(ci) + ci_scripts for seg in segments(cmd)
              if (words := ran(seg, {"konsistent"})) and (len(words) < 2 or words[1] == "check"
                                                          or words[1].startswith("-"))]  # not `konsistent validate`

    def conventions(path: str):
        data = _read_json(Path(repo) / path) if path in listed else None
        data = data if isinstance(data, dict) else {}
        sources = data.get("conventionSources") if isinstance(data.get("conventionSources"), dict) else {}
        return [c for c in data.get("conventions") or [] if isinstance(c, dict)], sources

    def bans(use, sources: dict, cwd: str) -> bool:
        """The rule a convention entry names (`{"use": "src/name"}` or "src/name", defined in the convention
        source's files) or writes inline forbids an import."""
        ref = use.get("use") if isinstance(use, dict) else use
        if not isinstance(ref, str):
            return isinstance(use, dict) and KONSISTENT_BAN.search(json.dumps(use)) is not None
        source, _, name = ref.rpartition("/")
        spec = sources.get(source)
        where = None if not isinstance(spec, str) else (
            posixpath.normpath(posixpath.join(cwd, spec)) if spec.startswith(".") else member_dir(spec))
        return where is not None and any(
            _konsistent_bans(_read_text(Path(repo) / f), name) for f in files
            if (where == "." or f.startswith(where + "/")) and f.endswith((".ts", ".mts", ".js", ".mjs", ".json"))
            and not {"node_modules", "dist"} & set(PurePosixPath(f).parts))

    konsistent_ban = False
    for words, cwd in k_runs:
        at = next((i for i, w in enumerate(words) if w.split("=")[0] == "--config-path"), None)
        given = None if at is None else words[at].partition("=")[2] or (words[at + 1] if at + 1 < len(words) else "")
        convs, sources = conventions(posixpath.normpath(posixpath.join(cwd, given or "konsistent.json")))
        konsistent_ban = konsistent_ban or any(
            _konsistent_reaches(c, use, cwd, mine) and (
                KONSISTENT_BAN.search(json.dumps(c)) is not None if use is c else bans(use, sources, cwd))
            for c in convs for use in [c] + [u for k in ("must", "mustNot") for u in c.get(k) or []
                                             if isinstance(c.get(k), list)])
    reached = [f for f in files if "konsistent.json" in f and PurePosixPath(f).name == "konsistent.json" and "node_modules" not in f
               and any(_konsistent_reaches(c, None, ".", mine) for c in conventions(f)[0])]
    boundary_miss = None
    if not boundary_tool and cruise_cfgs:
        if cruise_seen and not cruise_blind:
            boundary_miss = (f"{cruise_cfgs[0]} configures dependency-cruiser, but the run the audit read "
                             f"({shown(cruise_seen[0])}) scans none of this component's files")
        else:
            config_unknown["l1.boundaries_declared"] = (
                f"{cruise_cfgs[0]} configures dependency-cruiser, and the audit read no depcruise command with path "
                "targets (a script may start it), so it cannot tell whether the scan reaches this component")
    if ox_unsure:
        config_unknown["l2.custom_rules_present"] = (
            "a shared Oxlint config this component's config extends loads the repo's own lint plugin and sets its "
            "rules; whether they are project rules or ports of generic ones the audit cannot tell")
    if reached and not k_runs:
        config_unknown["l1.banned_api_list"] = (
            f"{reached[0]} configures konsistent, whose conventions may ban imports, and no CI command the audit "
            "read runs a konsistent check")
    # restricted-imports rules whose every ban read is of the repo's own code are boundaries, not banned APIs
    imports_rules = {r for r in live_error if r.endswith("no-restricted-imports")}
    # each linter's configs apart: the nearest ESLint config's rule replaces an outer one's, never an Oxlint one's
    ox_bans = [(_helper_blocks(t), str(PurePosixPath(f).parent)) for f, t in ox_found] if oxlint else []
    foreign = [foreign_ban(chain or [], flat_at), foreign_ban(ox_bans)]
    boundary_only = imports_rules if imports_rules and (False if True in foreign else False in foreign) else set()
    from slopdr.adapters import test_gate
    if rule_tests and not test_gate(ci + ci_scripts, rule_tests, files):
        boundary_tool = False  # a rule test CI never runs declares nothing

    def rules_unreached(token: str, lints: tuple[str, ...] = ()) -> bool:
        """The linter runs somewhere
        (a package script anywhere in the repo, a CI command or a script it reaches) and none of those runs holds
        a file of the component: its config's rules are enforced on none of it. lints:
        only a run with one of these subcommands lints (not `biome format`), and the scripts at or above
        the component count too (a package no workspace lists)."""
        bodies_ = [(b, d) for d in sorted(set(package_dirs().values()) | (set(dirs) if lints else set()))
                   for b in scripts_of(d).values()] + [
            (b, posixpath.normpath(d or ".")) for _, b, d in ci_scripts] + runs_at
        seen = [(seg, cwd, view) for body, cwd in bodies_ if token in body or token == "oxlint" and "vp " in body
                for seg in segments(VP_LINT.sub("oxlint", body)) if (view := tool_at(seg, token)) is not None]
        # tool_at reads `biome format` as no run of Biome; it still says Biome runs here, and lints nothing
        formats = lints and any(re.search(rf"(?<![\w-]){token}\s+format\b", seg) for body, _ in bodies_
                                if token in body for seg in segments(body))
        return bool(seen or formats) and not any(command_reaches(seg, cwd, token, mine, files)
                                                 for seg, cwd, view in seen if not lints or view[1:2] and view[1] in lints)
    lint_rules = chain is not None or oxlint
    rules_dead = lint_rules and (chain is None or rules_unreached("eslint")) and (not oxlint or rules_unreached("oxlint"))
    if rules_dead:
        live = live_error = api_unsure = set()
        local_plugin = False
        if boundary_tool in ("eslint", "oxlint"):
            boundary_tool = False
    # Biome's banned-API and custom rules count only where a `biome lint`/`check`/`ci`
    # run reaches. ponytail: a boundary stays declared (keyed declared, not in CI)
    if bio_at and not bio_off and rules_unreached("biome", ("lint", "check", "ci")):
        bio_banned = bio_custom = False
    banned = bool(banned_api_rules(repo, credited)) or bio_banned or konsistent_ban or bool(
        live_error - {"n/no-restricted-import", "n/no-restricted-require"} - boundary_only)
    if api_unsure and not banned:
        config_unknown.setdefault("l1.banned_api_list", (
            f"`{min(api_unsure)}` has a selector the audit cannot read (a name, a spread or a template), so "
            "whether it bans an API (a named call, member, import or identifier) is not known"))
    return {
        # check id -> why a config check cannot be decided (read by adapters.standard_checks once it reads this)
        "config_unknown": config_unknown,
        "linter_miss": lint_miss,
        # Why the lint config's rules count for none of the component, or None
        "rules_unreached": "no run of the linter the audit read (a package script, a CI command) lints this "
                           "component's files, so its config's rules are enforced on none of them" if rules_dead else None,
        "nested": nested,
        "unknown_ci": list(dict.fromkeys(unknown_ci)),
        # the task runner commands (e.g. "nx affected", "turbo run") whose targets the audit followed
        "followed_runners": sorted(set(followed)),
        # (workflow, script body, package directory) of each package.json script CI reaches, read by test_gate
        "ci_scripts": ci_scripts,
        "linter": linter,
        "typechecker": "tsc" if tsconfig else None,
        # A JavaScript-only component is not told to add TypeScript, only what a check costs
        "typechecker_off": None if tsconfig or any(f.endswith((".ts", ".tsx", ".mts", ".cts")) for f in mine) or any(
            PurePosixPath(f).name == "jsconfig.json" for f in mine) else (
            "a JavaScript-only component (no .ts files, no tsconfig.json): type-checking it is optional and means "
            "`checkJs` in a jsconfig.json (or JSDoc types), a large change for an existing codebase"),
        "typechecker_miss": tc_miss,
        "strict": strict,
        "strict_source": strict_source if strict else None,
        "strict_detail": strict_detail,  # why strict is off when a config turns it on or roots differ, or None
        "strict_unknown": strict_unknown,  # why strict cannot be read (an extends package not in the repo), or None
        "dts_unchecked": dts_unchecked,  # (why a tsup/tsdown dts build is no type check, decided), or None
        # the tool name when found
        "boundaries": boundary_tool,
        "boundaries_miss": boundary_miss,  # why a boundary tool's config does not count for this component, or None
        # ponytail: eslint-plugin-n's no-restricted-import/-require are left out: their use seen so far is a boundary
        "banned_api": banned,
        "custom_rules": rules or any(r.endswith("restricted-syntax") for r in live) or not rules_dead and (
            own_bans(chain or [], flat_at) or own_bans(ox_bans)) or local_plugin or bio_custom,
        "ci_tokens": tokens,
    }


def stale_suppressions(repo: Path, files: list[str], component: dict, hits: list[dict]) -> list[dict]:
    """eslint-disable comments naming only rules no (fully readable) ESLint config turns on."""
    from slopdr.bite_suppress import typescript_stale
    return typescript_stale(repo, files, component, hits)
