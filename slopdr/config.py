"""Load, draft, and write .slop-dr/config.json; map paths to components."""
import copy
import datetime
import fnmatch
import functools
import json
import os
import re
import subprocess
from pathlib import Path, PurePosixPath

# One key list for slopdr and the scripts CI runs, and the runner's snapshot rules, so a config the audit accepts
# also runs.
from slopdr.check import KINDS, key_problems
from slopdr.data import data_dir
from slopdr.verify import _snapshot_problems

CONFIG_PATH = ".slop-dr/config.json"

VERIFY_DEFAULTS = {"threshold": 1.0, "live_threshold": 0.9, "live_runs": 3, "local_cases_dir": None, "invariants": ["criteria_addressed", "evidence_cited", "evidence_exists"], "required_tags": ["missing_fields", "degraded_input", "contradictory"], "not_met_outcomes": ["not_met"], "coverage_exclude": [], "e2e": False, "snapshots": []}
COMPONENT_DEFAULTS = {"kind": "unclassified", "sensitive": True, "trust_level": 0, "commands": {},
                      "verify": VERIFY_DEFAULTS, "tools": {}, "declared": {}}
TOOL_KEYS = ("linter", "typechecker", "boundary")
# The checks the audit can report as unknown, which an agent or person may settle with evidence.
DECLARABLE = ("l1.boundaries_in_ci", "l2.linter_in_ci", "l2.typechecker_in_ci", "l3.verify_in_ci",
              "l2.linter_configured", "l2.typechecker_configured", "l2.typechecker_strict",
              # rule-content checks, unknown whenever a rule-capable linter is configured and no rule was found
              "l1.banned_api_list", "l1.boundaries_declared", "l2.custom_rules_present",
              # layer 3 rows the api, cli and data-model adapters report unknown when the asset scan is incomplete
              "l3.api_contract_present", "l3.api_contract_tests", "l3.api_contract_complete", "l3.cli_runs_present",
              "l3.cli_error_cases", "l3.dm_schema_found", "l3.dm_migrations_apply", "l3.dm_property_tests")
DECLARATION_KEYS = ("by", "date", "evidence", "result")
EVIDENCE = re.compile(r"(\S+?):(\d+)(?:\s|$)")  # `<path>:<line>`, then free text
# ` → ` or ` -> ` outside backquotes, followed by the next hop's `<path>:<line>`
HOP = re.compile(r"\s+(?:→|->)\s+(?=\S+?:\d+(?:\s|$))")


def hops(evidence: str) -> list[str]:
    """The hops of an evidence chain, `a.yml:5 \\`mise run lint\\` → mise.toml:12 \\`eslint .\\``: each starts with
    its `<file>:<line>`. An arrow inside backquotes, or not followed by a `<file>:<line>`, is part of the text."""
    out, cur = [], ""
    for i, piece in enumerate(re.split(r"(``.+?``|`[^`]*`)", evidence)):  # odd pieces are backquoted
        bits = [piece] if i % 2 else HOP.split(piece)
        cur += bits[0]
        for b in bits[1:]:
            out.append(cur.strip())
            cur = b
    return out + [cur.strip()]


# a quoted snippet: `text`, or ``text`` (as in Markdown) for one that holds a backquote, `` a `b` c ``
SNIPPET = re.compile(r"``[ ]?(.+?)[ ]?``|`([^`]+)`")
ESCAPED_TICK = "\\`"
ESCAPED_WHY = ("a backquote cannot be escaped with a backslash: quote a snippet that holds backquotes in double "
               "backquotes (``No `print()` here``), or quote a part of the line without one")


def snippets(text: str) -> list[str]:
    """The snippets an evidence text quotes, in order."""
    return [m[1] or m[2] for m in SNIPPET.finditer(text)]


TOP_DEFAULTS = {"checks": [], "revert_window": 200, "reviewed": True, "guardrail_changes": "observe", "exclude": []}
GUARDRAIL_MODES = ("observe", "enforce")
# Not in TOP_DEFAULTS, so a drafted config carries no tier block.
TIER_DEFAULTS = {"mode": "observe", "always_person": [], "two_person": [], "revert_threshold": 0.1, "min_level": 2}
GARDEN_DEFAULTS = {"instruction_line_budget": 200}
TIER_MODES = ("off", "observe", "enforce")
# the formats check.py can read: one normalizer file per format, and generic, which check.py parses itself
FORMATS = ("generic", *sorted({f.stem for f in data_dir("adapters").glob("stacks/*/normalizers/*.py")}))


class ConfigError(Exception):
    pass


def repo_problem(repo: Path, outside_git_ok: bool = False) -> str | None:
    """Why repo is not a repository Slop Doctor can work on, or None. Its files go at the top of a git work tree:
    CI runs only the top level's .github/workflows/, and the ratchet and runner read the config from there. A
    monorepo's packages are components of that one config, so a folder below the top is refused, not adopted.
    `outside_git_ok` lets a folder in no git work tree through (the dry run, which writes nothing); a folder
    below a repository's top is still refused, since its CI and history belong to the top."""
    try:
        proc = subprocess.run(["git", "-C", str(repo), "rev-parse", "--show-toplevel"], capture_output=True,
                              text=True, errors="replace", check=False)
    except OSError as e:
        return f"{repo}: git could not be run: {e}"
    if proc.returncode != 0:
        if outside_git_ok and subprocess.run(["git", "-C", str(repo), "rev-parse", "--git-dir"],
                                             capture_output=True, check=False).returncode != 0:
            return None  # not inside .git/ either
        return f"{repo} is not in a git work tree; Slop Doctor works on a git repository (`git init` makes one)"
    top = Path(proc.stdout.strip())
    if top.resolve() != Path(repo).resolve():
        return (f"{repo} is not the top of its git repository; run from {top} or pass --repo {top} "
                "(a package of a monorepo is a component of the config at the top)")
    return None


def _with_defaults(obj: dict, defaults: dict) -> dict:
    return {**copy.deepcopy(defaults), **obj}


def _component_with_defaults(comp: dict) -> dict:
    c = _with_defaults(comp, COMPONENT_DEFAULTS)

    def fail(msg):
        raise ConfigError(f"{CONFIG_PATH}: component {c['name']!r}: {msg}")

    if c["kind"] not in KINDS:
        fail(f"\"kind\" must be one of {', '.join(KINDS)}")
    commands = c["commands"]
    if not (isinstance(commands, dict) and all(isinstance(v, str) for v in commands.values())):
        fail("\"commands\" must be an object of strings")
    tools = c["tools"]
    if not (isinstance(tools, dict) and set(tools) <= set(TOOL_KEYS)
            and all(isinstance(v, str) and v.strip() for v in tools.values())):
        fail(f"\"tools\" must be an object whose keys are among {', '.join(TOOL_KEYS)}, each a non-empty string")
    from slopdr.adapters import formats_only  # adapters imports this module
    if "linter" in tools and formats_only(tools["linter"]):
        fail(f"\"tools\".\"linter\" names a formatter ({tools['linter']!r}): a formatter lints nothing. Name the "
             "linter CI runs, or leave the linter out: the audit then reports that the component has none")
    declared = c["declared"]
    if not isinstance(declared, dict):
        fail("\"declared\" must be an object")
    for cid, d in declared.items():
        where = f"\"declared.{cid}\""
        if cid not in DECLARABLE:
            fail(f"{where}: only a check the audit can report as unknown can be declared: {', '.join(DECLARABLE)}")
        if not isinstance(d, dict) or sorted(d) != sorted(DECLARATION_KEYS):
            extra = sorted(set(d) - set(DECLARATION_KEYS)) if isinstance(d, dict) else []
            fail(f"{where} must be an object with exactly the keys {', '.join(DECLARATION_KEYS)}"
                 + (f" (unknown key {json.dumps(extra[0])})" if extra else ""))
        if d["result"] not in ("pass", "fail"):
            fail(f"{where}: \"result\" must be \"pass\" or \"fail\"")
        if not (isinstance(d["evidence"], str) and EVIDENCE.match(d["evidence"])):
            fail(f"{where}: \"evidence\" must start with <file>:<line>, such as \".circleci/config.yml:41 runs "
                 "`npm run lint`\"")
        if ESCAPED_TICK in d["evidence"]:
            fail(f"{where}: \"evidence\": {ESCAPED_WHY}")
        if not all(snippets(h) for h in hops(d["evidence"])):
            fail(f"{where}: \"evidence\" must quote what each cited line says in backquotes, such as "
                 "\".circleci/config.yml:41 runs `npm run lint`\", so the audit can re-check it")
        if d["by"] not in ("agent", "person"):
            fail(f"{where}: \"by\" must be \"agent\" or \"person\"")
        try:
            ok = isinstance(d["date"], str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", d["date"]) \
                and datetime.date.fromisoformat(d["date"])
        except ValueError:
            ok = False
        if not ok:
            fail(f"{where}: \"date\" must be a date, YYYY-MM-DD")
    if not isinstance(c["verify"], dict):
        fail("\"verify\" must be an object")
    v = c["verify"] = _with_defaults(c["verify"], VERIFY_DEFAULTS)
    for key in ("threshold", "live_threshold"):
        x = v[key]
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not 0 < x <= 1:
            fail(f"\"verify.{key}\" must be a number in (0, 1]")
    x = v["live_runs"]
    if isinstance(x, bool) or not isinstance(x, int) or x < 1:
        fail("\"verify.live_runs\" must be an integer of at least 1")
    x = v["coverage_exclude"]
    if not (isinstance(x, list) and all(isinstance(g, str) for g in x)):
        fail("\"verify.coverage_exclude\" must be a list of strings")
    if not isinstance(v["e2e"], bool):
        fail("\"verify.e2e\" must be true or false")
    # paths the api, cli and data-model adapters read; no default, so unset stays out of the runner's defaults
    for key in ("contract", "cases_dir", "compat_dir"):
        if key in v and not _repo_path(v[key]):
            fail(f"\"verify.{key}\" must be a path inside the repository, such as \"api/openapi.yaml\"")
    for key in ("contract_tests", "property_tests"):
        if key in v and not (isinstance(v[key], list) and all(_repo_path(p) for p in v[key])):
            fail(f"\"verify.{key}\" must be a list of paths inside the repository (files or folders)")
    for problem in _snapshot_problems(v["snapshots"])[:1]:
        fail(f"\"verify.snapshots\": {problem}")
    return c


def _repo_path(p) -> bool:
    return isinstance(p, str) and bool(p.strip()) and not PurePosixPath(p).is_absolute() \
        and ".." not in PurePosixPath(p).parts


def _tier_with_defaults(tier) -> dict:
    def fail(msg):
        raise ConfigError(f"{CONFIG_PATH}: {msg}")

    if not isinstance(tier, dict):
        fail("\"tier\" must be an object")
    t = _with_defaults(tier, TIER_DEFAULTS)
    if t["mode"] not in TIER_MODES:
        fail("\"tier.mode\" must be \"off\", \"observe\" or \"enforce\"")
    for key in ("always_person", "two_person"):
        if not (isinstance(t[key], list) and all(isinstance(g, str) and g for g in t[key])):
            fail(f"\"tier.{key}\" must be a list of non-empty strings")
    x = t["revert_threshold"]
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not 0 <= x <= 1:
        fail("\"tier.revert_threshold\" must be a number in [0, 1]")
    x = t["min_level"]
    if isinstance(x, bool) or not isinstance(x, int) or not 0 <= x <= 3:
        fail("\"tier.min_level\" must be an integer from 0 to 3")
    return t


def _garden_with_defaults(garden) -> dict:
    def fail(msg):
        raise ConfigError(f"{CONFIG_PATH}: {msg}")

    if not isinstance(garden, dict):
        fail("\"garden\" must be an object")
    g = _with_defaults(garden, GARDEN_DEFAULTS)
    x = g["instruction_line_budget"]
    if isinstance(x, bool) or not isinstance(x, int) or x < 1:
        fail("\"garden.instruction_line_budget\" must be an integer of at least 1")
    return g


def load_config(repo: Path) -> dict:
    path = Path(repo) / CONFIG_PATH
    try:
        text = path.read_text()
    except FileNotFoundError:
        raise ConfigError(f"{CONFIG_PATH}: file not found") from None
    try:
        raw = json.loads(text)  # strict: slopdr/check.py reads this file with json.loads in CI
    except ValueError as e:
        raise ConfigError(f"{CONFIG_PATH}: invalid JSON: {e}") from None
    if not isinstance(raw, dict) or raw.get("version") != 1:
        raise ConfigError(f"{CONFIG_PATH}: \"version\" must be 1")
    if problems := key_problems(raw):
        raise ConfigError(f"{CONFIG_PATH}: {problems[0]}")
    components = raw.get("components", [])
    if not isinstance(components, list):
        raise ConfigError(f"{CONFIG_PATH}: \"components\" must be a list")
    for i, comp in enumerate(components):
        if not isinstance(comp, dict):
            raise ConfigError(f"{CONFIG_PATH}: component {i} must be an object")
        missing = [k for k in ("name", "stack", "paths") if k not in comp]
        if missing:
            label = comp.get("name", f"#{i}")
            raise ConfigError(f"{CONFIG_PATH}: component {label!r} is missing {', '.join(missing)}")
        paths = comp["paths"]
        if not (isinstance(paths, list) and paths and all(isinstance(p, str) for p in paths)):
            raise ConfigError(f"{CONFIG_PATH}: component {comp['name']!r}: \"paths\" must be a non-empty list of strings")
    cfg = _with_defaults(raw, TOP_DEFAULTS)
    if not isinstance(cfg["reviewed"], bool):
        raise ConfigError(f"{CONFIG_PATH}: \"reviewed\" must be true or false")
    if cfg["guardrail_changes"] not in GUARDRAIL_MODES:
        raise ConfigError(f"{CONFIG_PATH}: \"guardrail_changes\" must be \"observe\" or \"enforce\"")
    x = cfg["exclude"]
    if not (isinstance(x, list) and all(isinstance(g, str) and g for g in x)):
        raise ConfigError(f"{CONFIG_PATH}: \"exclude\" must be a list of non-empty strings")
    x = cfg.get("enforce_patterns", [])
    if not (isinstance(x, list) and all(isinstance(n, str) and n for n in x)):
        raise ConfigError(f"{CONFIG_PATH}: \"enforce_patterns\" must be a list of suppression pattern names")
    cfg["tier"] = _tier_with_defaults(cfg.get("tier", {}))
    cfg["garden"] = _garden_with_defaults(cfg.get("garden", {}))
    for i, entry in enumerate(cfg["checks"] if isinstance(cfg["checks"], list) else []):
        paths = entry.get("paths", ["*"]) if isinstance(entry, dict) else ["*"]
        if not (isinstance(paths, list) and paths and all(isinstance(p, str) and p for p in paths)):
            raise ConfigError(f"{CONFIG_PATH}: check {i}: \"paths\" must be a non-empty list of non-empty strings")
        if isinstance(entry, dict) and entry.get("format") not in FORMATS:
            # check.py would stop at it in CI, so the audit must not count the entry as a running ratchet
            raise ConfigError(f"{CONFIG_PATH}: check {i}: \"format\" must be one of {', '.join(FORMATS)}, not "
                              f"{json.dumps(entry.get('format'))}. For another tool, make the command print "
                              "the generic format's JSON list")
    cfg["components"] = [_component_with_defaults(c) for c in components]
    return cfg


def draft_config(roots: list[dict], extra: list[dict] = (), exclude: list[str] = ()) -> dict:
    """A config for the detected stack roots, plus `extra` components ({name, stack, paths}) drafted elsewhere."""
    drafted = [dict(c) for c in extra]
    for r in roots:
        root = r["root"].rstrip("/")
        if root == ".":
            name, paths = "root", ["**"]
        else:
            name, paths = root.split("/")[-1], [f"{root}/**"]
        drafted.append({"name": name, "stack": r["stack"], "paths": paths})
    names = [c["name"] for c in drafted]
    for c in drafted:
        if names.count(c["name"]) > 1:
            c["name"] = f"{c['name']}-{c['stack']}"
    names = [c["name"] for c in drafted]
    for c in drafted:  # still the same: name it after its first path (`client/js/**` -> `client-js`)
        if names.count(c["name"]) > 1 and c["paths"][0].endswith("/**"):
            c["name"] = c["paths"][0][:-3].replace("/", "-")
    # Only the keys a person should review; load_config fills in commands and verify defaults.
    drafted_defaults = {k: COMPONENT_DEFAULTS[k] for k in ("kind", "sensitive", "trust_level")}
    components = [_with_defaults(c, drafted_defaults) for c in sorted(drafted, key=lambda c: c["name"])]
    return {"version": 1, "components": components, **copy.deepcopy(TOP_DEFAULTS), "reviewed": False,
            "exclude": sorted(exclude)}


def ratcheted(patterns: list[dict], cfg: dict) -> list[dict]:
    """The suppression patterns the ratchet fails on: every one not observed, and the observed ones the config's
    `enforce_patterns` names. The audit, garden and vendor count these, as check.py does."""
    enforced = cfg.get("enforce_patterns") or []
    return [p for p in patterns if not p.get("observed") or p.get("name") in enforced]


def write_config(repo: Path, cfg: dict) -> None:
    path = Path(repo) / CONFIG_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cfg, sort_keys=True, indent=2) + "\n")


@functools.cache
def _wild(glob: str) -> bool:
    return re.search(r"[*?\[]", glob) is not None


def _glob_matches(path: str, glob: str) -> bool:
    if glob == "**":
        return True
    if glob.endswith("/**"):
        prefix = glob[:-3]
        # a literal folder first (`routes/[[version]]/**` names a real folder), then `pkg/template-*/**`, whose
        # wildcards match whole path segments
        if path.startswith(prefix + "/") or not _wild(prefix):
            return path.startswith(prefix + "/")
        if "**" not in prefix:
            n = prefix.count("/") + 1
            return path.count("/") >= n and fnmatch.fnmatch("/".join(path.split("/")[:n]), prefix)
    return fnmatch.fnmatch(path, glob)


@functools.lru_cache(maxsize=256)
def _split_globs(globs: tuple[str, ...]) -> tuple[bool, frozenset[str], frozenset[str], tuple[str, ...]]:
    """(matches everything, the folders of `folder/**` globs without wildcards, the globs without wildcards, the
    other globs): a literal glob matches by set lookup, so a long exclude list of generated files and folders
    costs a few lookups per path instead of one fnmatch per glob."""
    wild = re.compile(r"[*?\[]")
    folders = frozenset(g[:-3] for g in globs if g.endswith("/**") and not wild.search(g[:-3]))
    exact = frozenset(os.path.normcase(g) for g in globs if not wild.search(g))  # fnmatch normcases both sides
    rest = tuple(g for g in globs if wild.search(g) and not (g.endswith("/**") and g[:-3] in folders))
    return "**" in globs, folders, exact, rest


def path_matches(path: str, globs: list[str]) -> bool:
    every, folders, exact, rest = _split_globs(tuple(globs))
    if every or (exact and os.path.normcase(path) in exact):
        return True
    if folders:
        # `folder/**` matches when path starts with `folder/`: some prefix of path ending before a `/`
        i = path.find("/")
        while i != -1:
            if path[:i] in folders:
                return True
            i = path.find("/", i + 1)
    return any(_glob_matches(path, g) for g in rest)


def component_for(path: str, components: list[dict]) -> dict | None:
    """The component whose longest glob matches path (the first such glob in order on a tie)."""
    at = _component_at(path, tuple(tuple(c["paths"]) for c in components))
    return None if at is None else components[at]


def owner_of(components: list[dict]):
    """component_for over a list that no longer changes, its globs read once: for a loop over every file (on a
    797-component repo, component_for builds and hashes the globs of all of them for each file)."""
    index = _component_index(tuple(tuple(c["paths"]) for c in components))

    def at(path: str) -> dict | None:
        i = _at(path, index)
        return None if i is None else components[i]
    return at


@functools.lru_cache(maxsize=1 << 16)  # a pure function of its strings; the audit and its findings ask per file
def _component_at(path: str, paths: tuple[tuple[str, ...], ...]) -> int | None:
    return _at(path, _component_index(paths))


def _at(path: str, index: tuple[dict, dict, tuple]) -> int | None:
    folders, exact, rest = index
    hits = [h for h in (exact.get(os.path.normcase(path)),) if h]
    i = path.find("/")
    while i != -1:
        if h := folders.get(path[:i]):
            hits.append(h)
        i = path.find("/", i + 1)
    hits += [(rank, c) for rank, c, g in rest if _glob_matches(path, g)]
    return max(hits)[1] if hits else None


@functools.lru_cache(maxsize=64)
def _component_index(paths: tuple[tuple[str, ...], ...]) -> tuple[dict, dict, tuple]:
    """component_for's globs ranked (length, then earlier first) with their component's index: literal
    `folder/**` globs by folder, globs without wildcards by name (normcased, as fnmatch compares), the rest."""
    folders, exact, rest, order = {}, {}, [], 0
    for c, globs in enumerate(paths):
        for g in globs:
            rank, order = (len(g), -order), order + 1
            if g.endswith("/**") and not _wild(g[:-3]):
                where, key = folders, g[:-3]
            elif not _wild(g):
                where, key = exact, os.path.normcase(g)
            else:
                rest.append((rank, c, g))
                continue
            if key not in where or rank > where[key][0]:
                where[key] = (rank, c)
    return folders, exact, tuple(rest)
