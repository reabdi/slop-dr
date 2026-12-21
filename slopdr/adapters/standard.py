"""Turn a stack's facts into the standard checks; layer 3 checks and measured results."""
import ast
import json
import posixpath
import re
from pathlib import Path

from slopdr import config
from slopdr.adapters.ci_files import (
    BOUNDARY_ENTRY_HOW,
    BOUNDARY_ENTRY_WHY,
    FOLLOW_REMEDY,
    OTHER_CI_REMEDY,
    PRE_COMMIT_CI_REMEDY,
    PRE_COMMIT_CI_WHY,
    _wf_name,
    workflows,
)
from slopdr.adapters.core import ENCODE, Check, component_roots, in_dir, lookup_dirs
from slopdr.adapters.evidence import advisory_runs
from slopdr.adapters.follow import (
    NEXT_CONFIGS,
    _next_build,
    follow_scripts,
    is_ratchet,
    ratchet_runs,
)
from slopdr.adapters.github import shown
from slopdr.adapters.opaque import (
    AWAY_WHY,
    BOUND_AWAY,
    BUILD_OR_PUBLISH,
    LINTER_HOOK_REPO,
    POINTS_AWAY,
    PUBLISH_STEP,
    TESTS_ONLY,
    _hook_text,
    _vitest_tc_runs,
    _wrapper_runs,
    dts_builds,
    formatter_lint,
    opaque_reason,
    runner_skip,
    unread_linter,
)
from slopdr.adapters.reach import (
    OWN_LINTERS,
    _toml,
    _under,
    ci_miss,
    ci_tool,
    ci_where,
    command_reaches,
    in_ci_detail,
    mentions,
    scope_miss,
)
from slopdr.adapters.scripts import (
    _dirs,
    _in_repo_script,
    _listed,
    _repo_of,
    _resolve,
    _script,
    script_path,
)
from slopdr.adapters.shell import (
    PYTHON,
    runs_any,
    runs_token,
    segments,
    stages,
    tool_at,
)

# A repo checker script: it parses source, reads files, and exits non-zero on a finding.
PY_PARSES = re.compile(r"\bast\.parse\(|\b(?:libcst|cst)\.parse_module\(")
PY_READS = re.compile(r"\.read_text\(|\.read_bytes\(|\bopen\(|\btokenize\.open\(")
PY_FAILS = re.compile(r"\b(?:sys\.exit|SystemExit|exit)\(\s*(?:[1-9]|f?['\"]|1 if\b|bool\(|int\(|len\()")
PY_WALKS = re.compile(r"\.r?glob\(|\bos\.walk\(|\.iterdir\(|\bos\.scandir\(|\bglob\.i?glob\(")
PY_EXITS_WITH = re.compile(r"\b(?:sys\.exit|SystemExit)\(\s*\w+\(")  # `raise SystemExit(main())`
JS_PARSER = re.compile(r"""(?:\bfrom\s+|\brequire\(\s*|\bimport\(\s*)['"](?:@babel/parser|typescript|acorn|espree|"""
                       r"""esprima|meriyah|oxc-parser|@swc/core|ts-morph|recast|@typescript-eslint/"""
                       r"""(?:parser|typescript-estree))['"]""")
JS_PARSES = re.compile(r"\bparse(?:Sync|Module|Script)?\(|\.createSourceFile\(|\bnew\s+Project\(")
JS_READS = re.compile(r"\breadFile(?:Sync)?\(")
JS_FAILS = re.compile(r"process\.exit\(\s*(?!0?\s*\))|process\.exitCode\s*=\s*(?!0\b)")
JS_SOURCE = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts", ".vue", ".svelte")
# A Python lint script that matches regular expressions over the files of one extension it walks for (`rglob("*.rs")`,
# `suffix == ".rs"`): a project rule over that language's source, as a parser-based checker is over Python's
PY_PATTERN = re.compile(r"\bre\.(?:search|match|fullmatch|finditer|findall|compile)\(")
PY_EXT = re.compile(r"""['"](?:\*\*/)?\*?(\.[A-Za-z][A-Za-z0-9]{0,4})['"]""")
NOT_CODE = {".md", ".mdx", ".rst", ".txt", ".json", ".toml", ".yaml", ".yml", ".lock", ".cfg", ".ini", ".html",
            ".csv", ".xml", ".log", ".svg", ".png", ".patch", ".diff"}


def _raises_on_findings(text: str) -> bool:
    """The Python script raises an exception under `if <findings>:` (`if count: raise exc`): uncaught, it
    exits non-zero. ponytail: any raise under a bare-name test, not proof the name holds findings"""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return False
    return any(isinstance(n, ast.If) and isinstance(n.test, (ast.Name, ast.Attribute)) and any(
        isinstance(r, ast.Raise) and r.exc is not None and not (
            isinstance(r.exc, ast.Call) and getattr(r.exc.func, "id", "") == "SystemExit" and r.exc.args
            and isinstance(r.exc.args[0], ast.Constant) and not r.exc.args[0].value)
        for b in n.body for r in ast.walk(b)) for n in ast.walk(tree))


def _checker(text: str) -> tuple[str, ...] | None:
    """The source extensions a checker script parses, or None when the text is no checker: it must parse source
    (Python's ast / libcst, or an imported JS parser), read files and exit non-zero on a finding."""
    if PY_PARSES.search(text) and PY_READS.search(text) and (
            PY_FAILS.search(text) or PY_EXITS_WITH.search(text) and re.search(r"\breturn\s+[1-9]", text)
            # a raise counts in a script that walks the tree; one comparing two classes of a named file (a
            # check_sdk_methods script) is no rule over the code
            or PY_WALKS.search(text) and _raises_on_findings(text)):
        return (".py", ".pyi")
    if JS_PARSER.search(text) and JS_PARSES.search(text) and JS_READS.search(text) and JS_FAILS.search(
            _outside_catch(text)):
        return JS_SOURCE
    exts = tuple(dict.fromkeys(e.lower() for e in PY_EXT.findall(text) if e.lower() not in NOT_CODE))
    if exts and PY_PATTERN.search(text) and PY_READS.search(text) and PY_WALKS.search(text) and (
            PY_FAILS.search(text) or PY_EXITS_WITH.search(text) and re.search(r"\breturn\s+[1-9]", text)):
        return exts  # ponytail: every code extension the script names, not only those it walks for
    return None


def _outside_catch(text: str) -> str:
    """JS text without its `catch` blocks and `.catch(...)`
    handlers. A failing exit there reports a crash, not a finding. ponytail: brackets inside strings are counted;
    a miscount drops text, which can only lose a credit."""
    out, at = [], 0
    for m in re.finditer(r"\bcatch\s*(?:\([^()]*\))?\s*\{|\.catch\s*\(", text):
        if m.start() < at:
            continue
        opener = text[m.end() - 1]
        closer, depth, end = "})"[opener == "("], 0, m.end() - 1
        while end < len(text):
            depth += (text[end] == opener) - (text[end] == closer)
            if depth == 0:
                break
            end += 1
        out.append(text[at:m.start()])
        at = end + 1
    return "".join(out) + text[at:]


# a script that writes files (a generator), run in a check mode: it fails when committed output is stale
GENERATOR_WRITES = re.compile(r"""\b(?:writeFileSync|writeFile)\s*\(|\.write_text\(|\bopen\([^)\n]*['"]w['"]""")


def checker_scripts(runs: list[tuple[str, str, str | None]] | None, owned: list[str] | None,
                    files: list[str] | None, stack: str | None = None) -> list[str]:
    """"<workflow>: <command>" for each CI command that runs an in-repo checker script (`python x.py`, `node
    x.mjs`, `./x.py`) reading this component's source: the paths the command passes it, else the path literals in
    the script (from the repo root, its folder or the folder above), must hold an owned file of a kind it parses.
    A script name never counts; a script with no readable target counts for nothing; a literal folder holding the
    script itself is not a target (its own `scripts/`); the parser must be the component's stack's language (a TS
    parser over the frontend says nothing of a Rust crate's stray .js files)."""
    want = {"python": (".py", ".pyi"), "typescript": JS_SOURCE}.get(stack or "")
    repo = _repo_of(files) if files is not None else None
    if repo is None or not owned or not runs:
        return []
    listed = _listed(files)
    known = listed | _dirs(files)
    out = []
    # what CI runs through scripts, task runners and `pre-commit run` (a `repo: local` hook's entry) counts too
    followed = [(wf, c, d) for wf, cmd, cwd in runs for c, d in follow_scripts(repo, [(cmd, cwd)], files=files)]
    for wf, cmd, cwd in dict.fromkeys(followed):
        for seg in segments(cmd):
            for words, _ in stages(seg):
                first = posixpath.basename(words[0])
                args = words[1:] if PYTHON.fullmatch(first) or first in ("node", "nodejs", "bun", "tsx") else words
                args = [w for w in args if not w.startswith("-")]  # ponytail: a valued interpreter flag is rare
                path = _resolve(cwd, args[0]) if args else None
                if path not in listed or not path.endswith((".py", ".js", ".mjs", ".cjs", ".ts", ".mts")):
                    continue
                lines, _ = _script(repo, path, shell=False)
                kinds = _checker("\n".join(lines)) if lines is not None else None
                # a parser checker must be of the stack's language; a pattern one is scoped by the extensions it
                # names (and a Python or TypeScript component's own)
                if kinds is None or kinds != want and (kinds in ((".py", ".pyi"), JS_SOURCE)
                                                       or want is not None and not set(kinds) & set(want)):
                    continue
                if {"--check", "--verify"} & set(words) and GENERATOR_WRITES.search("\n".join(lines)):
                    continue  # a generator's drift check (`generate-script-api.js --check`), no rule
                targets = [p for a in args[1:] if (p := _resolve(cwd, a)) in known]
                if not targets:
                    here = posixpath.dirname(path) or "."
                    bases = dict.fromkeys((".", here, posixpath.dirname(here) or "."))
                    targets = [p for lit in re.findall(r"""['"]([\w][\w./-]*)['"]""", "\n".join(lines))
                               for b in bases if (p := posixpath.normpath(posixpath.join(b, lit))) in known
                               and p != path and p != "." and not _under(path, p)]
                if any(f.endswith(kinds) and _under(f, t) for t in targets for f in owned):
                    out.append(f"{_wf_name(wf)}: {shown(seg)}")
    return list(dict.fromkeys(out))


def _ci_detail(description: str, ci: str, tokens: list[str], repo: Path | None) -> str:
    """in_ci_detail, naming a team step that runs the tool before the ratchet's run of it; when only the ratchet
    (check.py running a configured check) runs it, the detail says so and names the check's command."""
    ratchet = {c for c, _ in ratchet_runs(repo, "python3 .slop-dr/bin/check.py check") or []} if repo and any(
        is_ratchet(line) for line in ci.splitlines()) else set()
    plain = "\n".join(line for line in ci.split("\n") if line not in ratchet)
    if not ratchet or ci_where(plain, tokens) or not ci_where(ci, tokens):
        return in_ci_detail(description, plain, tokens)
    cmd = next((c for c in sorted(ratchet) if runs_any(c, tokens)), "")
    return f"{in_ci_detail(description, ci, tokens)}, through the Slop Doctor ratchet (check.py runs `{cmd}`)"


def standard_checks(component: dict, facts: dict, ci: str, owned: list[str] | None = None,
                    files: list[str] | None = None, runs: list[tuple[str, str, str | None]] | None = None) -> list[Check]:
    """The layer 1 and 2 checks. With owned (the component's files), a config's stated scope and the path
    arguments of the CI commands (runs, read against files) must reach the component's files to count."""
    root = ", ".join(component_roots(component))
    declared = component.get("tools", {})
    unknown = facts.get("unknown", [])
    # a tool declared in config counts as configured, and its command token counts as running it in CI
    tokens = {k: v + ([declared[k]] if k in declared else []) for k, v in facts["ci_tokens"].items()}
    # linters that need no config file, for the files they read: Go's vet and staticcheck, Helm's chart linters
    # A chart linter lints the chart, never a code stack's sources beside it
    tokens["linter"] = tokens.get("linter", []) + [t for t, has in OWN_LINTERS if any(has(f) for f in owned or [])
                                                   and not (t in ("helm lint", "ct lint")
                                                            and component.get("stack", "generic") != "generic")]
    if "tsc" in tokens.get("typechecker", []):
        # the stack names tsc; tsrs and tsgo are tsc's command line
        tokens["typechecker"] = tokens["typechecker"] + ["tsrs", "tsgo"]
    for kind, have in tokens.items():
        if "go test" in have:  # richgo wraps go test (a `make richtest`)
            tokens[kind] = have + ["richgo test"]
    if "go vet" in tokens.get("typechecker", []):
        # golangci-lint loads and type-checks the Go packages it lints, failing on a type error
        tokens["typechecker"] = tokens["typechecker"] + [t for t in tokens.get("linter", []) if "golangci" in t]
    if "tsc" in tokens.get("typechecker", []) and owned and files is not None and (repo := _repo_of(files)):
        tokens["typechecker"] += _wrapper_runs(repo, files, runs or [], owned)
        tokens["typechecker"] += _vitest_tc_runs(repo, files, runs or [], owned)
        # a tsup/tsdown declaration build type-checks the package
        dts = dts_builds(repo, files, runs or [], owned)
        # No credit under isolatedDeclarations, set or maybe set by a base the audit cannot read
        dts_off = [d for d in dts if d[2] == "full"] if facts.get("dts_unchecked") else []
        dts = [d for d in dts if d not in dts_off]
        tokens["typechecker"] += list(dict.fromkeys(seg for _, seg, kind, _ in dts if kind == "full"))
    else:
        dts, dts_off = [], []
    scopes = facts.get("scopes", {})
    tc_miss = facts.get("typechecker_miss") or scope_miss(facts["typechecker"], scopes.get("typechecker"), owned)
    b_miss = facts.get("boundaries_miss") or scope_miss(facts["boundaries"], scopes.get("boundary"), owned)
    # a config whose scope does not reach the component counts as no config for it
    l_miss = facts.get("linter_miss")
    facts = {**facts, "linter": None if l_miss else facts["linter"], "typechecker": None if tc_miss else facts["typechecker"],
             "strict": facts["strict"] and not tc_miss, "boundaries": False if b_miss else facts["boundaries"]}
    linter = facts["linter"] or declared.get("linter")
    typechecker = facts["typechecker"] or declared.get("typechecker")
    # a known tool CI runs on the component's files is configured (with its defaults) when the stack found no config
    # for it, nor one whose scope misses the component; strict still needs config
    via_ci = {key: hit for key, found, miss in (("linter", linter, l_miss), ("typechecker", typechecker, tc_miss))
              if not found and not miss and (hit := ci_tool(component, tokens[key], runs, owned, files))}
    # a linter a pre-commit hook runs (the stack adds `pre-commit` to the linter tokens only for a hook that runs a
    # linter it knows and reaches the component) is configured with its defaults when CI runs pre-commit, and the
    # hook is the linter's own published one (a `repo: local` hook runs whatever the environment has, often for
    # another package's config: fastapi template). ponytail: the root config only, by its repo line
    hooks = _hook_text(_repo_of(files)) if files is not None and _repo_of(files) else ""
    if not linter and not l_miss and "linter" not in via_ci and "pre-commit" in tokens["linter"] and (
            hit := LINTER_HOOK_REPO.search(hooks)) and (hook := next(
            (wf for wf, cmd, _ in runs or [] if runs_token(cmd, "pre-commit run")), None)):
        via_ci["linter"] = (f"{next(g for g in hit.groups() if g)} (a pre-commit hook)", hook, False)
    # a known tool CI runs where it cannot fail (`mypy src || true`, `--exit-zero`) is still configured with its
    # defaults; it gates nothing, so the in-CI check (which reads the masked run as `true`) stays a fail, and its
    # --strict counts for nothing
    masked = [(wf, cmd[len("true # "):], cwd) for wf, cmd, cwd in runs or [] if cmd.startswith("true # ")]
    masked_hits = {key: (hit[0], hit[1] + ", where it cannot fail", False)
                   for key, found, miss in (("linter", linter, l_miss), ("typechecker", typechecker, tc_miss))
                   if masked and not found and not miss and key not in via_ci
                   and (hit := ci_tool(component, tokens[key], masked, owned, files))}
    via_ci.update(masked_hits)
    # a CI-only type checker run with its own --strict is strict (mypy and tsc both take the flag)
    ci_strict = via_ci.get("typechecker", (None, None, False))[2]
    linter = linter or via_ci.get("linter", (None,))[0]
    typechecker = typechecker or via_ci.get("typechecker", (None,))[0]
    boundaries = facts["boundaries"] or "boundary" in declared
    b_name = facts["boundaries"] if isinstance(facts["boundaries"], str) else declared.get("boundary")
    ci_misses = {key: ci_miss(name, tokens[key], runs, owned, files)
                 for key, name in (("linter", linter), ("typechecker", typechecker), ("boundary", b_name))}
    # a declared tool's command is matched as written, anywhere in a CI command, as before the closed world
    in_ci = {key: (runs_any(ci, tokens[key]) or key in declared and mentions(ci, [declared[key]])) and not miss
             for key, miss in ci_misses.items()}
    # a declaration CI does not back fails the in-CI check, even when CI runs another tool the stack found
    unbacked = {key: f"{declared[key]} is declared in config for this component, and no CI workflow runs it"
                for key in in_ci if key in declared and in_ci[key] and not mentions(ci, [declared[key]])}
    in_ci.update(dict.fromkeys(unbacked, False))
    # a linter run that cannot fail is no gate, like continue-on-error: the stack says why (ESLint with every rule
    # at warn and no `--max-warnings`)
    if never := in_ci["linter"] and facts.get("linter_never_fails"):
        in_ci["linter"] = False

    fixes = ruff_fixes(repo, component, runs or [], owned, files) if in_ci["linter"] and files is not None and (
        repo := _repo_of(files)) else None

    def ok(what: str, key: str, detected, configured: str) -> str:
        """Pass detail naming the tool(s): the detected one, then the one declared in config."""
        if key in via_ci:
            return "{} runs in CI on this component's files ({}); no config file found".format(*via_ci[key][:2])
        if not detected:  # the detail is only shown when the check passes
            return f"{what} is declared in config: {declared[key]}" if key in declared else configured
        named = [detected] if isinstance(detected, str) else []
        named += [f"declared in config: {declared[key]}"] if key in declared else []
        return configured + (f": {'; '.join(named)}" if named else "")

    # What the audit cannot tell, by check id: (why, how to tell it). A config the adapter found but cannot read
    # makes its checks unknown even where they would be not applicable; CI the audit cannot follow makes an
    # applicable, failing "in CI" check unknown, unless the tool is declared (then its own command is looked for).
    def tell(key: str, what: str) -> str:
        return (f"Tell the audit how CI runs the {what}: declare it in this component's \"tools\" in "
                f"{config.CONFIG_PATH} (\"{key}\": the command CI runs it with), then re-run the audit."
                + (" Name a linter, not a formatter (prettier, oxfmt, biome format, dprint, ruff format, black and "
                   "isort lint nothing)." if key == "linter" else ""))

    unknowns, forced = {}, set()
    # a config check the stack cannot decide (TypeScript: a konsistent config CI is not seen running)
    for cid, why in (facts.get("config_unknown") or {}).items():
        unknowns.setdefault(cid, (why, ("Settle it with a \"declared\" entry backed by in-repo evidence of the CI "
                                        "that runs it (see /slop-dr:audit).")))
    for key, what, found, ids in (("linter", "linter", linter, ("l2.linter_configured", "l2.linter_in_ci")),
                                  ("typechecker", "type checker", typechecker,
                                   ("l2.typechecker_configured", "l2.typechecker_in_ci", "l2.typechecker_strict"))):
        if (file := facts.get("unrecognised", {}).get(key)) and not found:
            why = file if file.startswith("the ") else (
                f"{file} configures a {what} that the {component.get('stack')} stack cannot read")
            unknowns.update((cid, (why, tell(key, what))) for cid in ids)
            forced.update(ids)
    if not linter and not l_miss and (seen := unread_linter(runs, owned, files)):
        unknowns.setdefault("l2.linter_configured", (
            (f"CI runs {seen}, a linter the {component.get('stack')} stack does not read, and no linter config it "
             "reads was found"), tell("linter", "linter")))
    for key, what, found, ids in (("linter", "linter", linter, ("l2.linter_configured", "l2.linter_in_ci")),
                                  ("typechecker", "type checker", typechecker,
                                   ("l2.typechecker_configured", "l2.typechecker_in_ci", "l2.typechecker_strict"))):
        if (nested := facts.get("nested", {}).get(key)) and not found and key not in declared:
            below = ", ".join(nested[:3]) + (f" and {len(nested) - 3} more" if len(nested) > 3 else "")
            why = (f"{what} configs sit below the component's root ({below}); the audit reads config only at or "
                   "above a component's root")
            remedy = (f"Split the component so each configured package is its own component (its own \"paths\" in "
                      f"{config.CONFIG_PATH}), or declare the {what} in its \"tools\".")
            for cid in ids:
                unknowns.setdefault(cid, (why, remedy))
                forced.add(cid)
    if why := facts.get("strict_unknown"):  # a config base the stack cannot read may set strict itself
        unknowns.setdefault("l2.typechecker_strict", (why, facts.get("strict_unknown_remedy") or ("Settle it with a \"declared\" entry backed by in-repo "
                                                      "evidence of that base's strict setting (a committed copy of "
                                                      "it, or a sibling config overriding it); with none, leave it "
                                                      "unknown (see /slop-dr:audit).")))
    if dts_off and not facts["dts_unchecked"][1]:
        unknowns.setdefault("l2.typechecker_in_ci", (
            (f"CI's declaration build ({dts_off[0][0]}: {shown(dts_off[0][1])}) is the only type check the audit "
             f"read for this component, and {facts['dts_unchecked'][0]}"),
            ("Settle it with a \"declared\" entry only from what the person confirms that `extends` base sets, "
             "citing the `extends` line; a base not in the repository cannot be read, and a version pinned in a "
             "lockfile is not its content, so otherwise leave it unknown (see /slop-dr:audit).")))
    if other := facts.get("other_ci"):  # even a declared tool's command may run only there
        for what, cid in (("linter", "l2.linter_in_ci"), ("type checker", "l2.typechecker_in_ci"),
                          ("boundary check", "l1.boundaries_in_ci")):
            unknowns.setdefault(cid, (other, OTHER_CI_REMEDY.format(what)))
    # a pre-commit hook runs the tool and no workflow runs pre-commit: the GitHub App may, set up outside the repo
    for key, what, cid in (("linter", "linter", "l2.linter_in_ci"), ("typechecker", "type checker",
                                                                      "l2.typechecker_in_ci"),
                           ("boundary", "boundary check", "l1.boundaries_in_ci")):
        if key in facts.get("pre_commit_only", ()) and key not in declared:
            unknowns.setdefault(cid, (PRE_COMMIT_CI_WHY.format(what), PRE_COMMIT_CI_REMEDY))
    if files is not None and (repo_ := _repo_of(files)) is not None and (driver := lint_driver(repo_, runs or [])):
        for cid in ("l1.banned_api_list", "l1.boundaries_declared", "l2.custom_rules_present"):
            unknowns.setdefault(cid, (driver, ("Read what that script runs; settle it with a \"declared\" entry "
                                               "backed by the rule files it passes (see /slop-dr:audit).")))
    # With ESLint or Oxlint configured, "no rule found" is only the audit's reading of a config it may not
    # follow to the end (a shared config package, a plugin, `files` scoping: 362 wrong fails in two repos), and
    # what counts as a ban, a boundary or a project rule is a judgement. The agent or person reads it and declares.
    # Measured on public repos: such fails were wrong 413 times in 950, an agent's 27; for every other linter
    # (Ruff, golangci-lint, Biome, clippy) the audit's fail was as good as the agent's, so it stays a fail.
    if linter and linter.split()[0] in OPEN_CONFIG_LINTERS:
        for cid, what in RULE_CHECKS.items():
            why = facts.get("rules_unreached")  # the reason is that no lint run reaches it
            unknowns.setdefault(cid, (f"{why}; a lint run the audit cannot read may still reach them" if why
                                      else RULES_WHY.format(linter=linter, what=what), RULES_HOW))
    # a publish or release step never leads (nx-release-publish on 14 of 19 lines did once)
    reasons = sorted(dict.fromkeys(facts.get("unknown_ci", [])), key=lambda r: bool(PUBLISH_STEP.search(r)))
    blind = "; ".join(reasons[:3]) + (f"; and {len(reasons) - 3} more" if len(reasons) > 3 else "")
    # A decidable unknown (design A): the task runner CI runs skips this component's packages for want of the
    # script. Opaque commands then hold the check only when a workflow step itself runs one on the component's
    # files and it is no build or publish step.
    # A command of another language's toolchain holds no lint, type or boundary check of this component
    away = [o for o in facts.get("opaque_ci") or [] if o[2] in (BOUND_AWAY, POINTS_AWAY)]
    opaque = [o for o in facts.get("opaque_ci") or [] if o[2] not in (BOUND_AWAY, TESTS_ONLY, POINTS_AWAY)]
    none_reaches = "" if not away else (
        f": no CI step reaches this component (the commands the audit cannot read, such as `{shown(away[0][1], '')}` "
        f"in {away[0][0]}, {AWAY_WHY[away[0][2]]})")
    direct = {seg for _, cmd, _ in runs or [] for seg in segments(cmd)}
    holding = [o for o in opaque if o[2] == 0 and o[1] in direct and not BUILD_OR_PUBLISH.search(o[1])]
    repo = _repo_of(files) if files is not None else None
    texts = [cmd for _, cmd, _ in runs or []] + [body for _, body, _ in facts.get("ci_scripts", [])]
    skips = {key: runner_skip(repo, files, component, texts, facts["ci_tokens"].get(key, []))
             for key, found in (("linter", linter), ("typechecker", typechecker))
             if repo and found and not in_ci[key] and key not in declared and not blind and not holding
             and not facts.get("other_ci") and key not in facts.get("pre_commit_only", ())}
    skips = {k: v for k, v in skips.items() if v}
    # a type checker CI runs only in a continue-on-error step is decided: it runs and never fails the
    # build. ponytail: the step's own commands only, not the scripts they run
    if (repo and typechecker and not in_ci["typechecker"] and "typechecker" not in declared and not blind
            and not facts.get("other_ci") and "typechecker" not in facts.get("pre_commit_only", ())
            and (soft := [f"{wf}: {shown(seg)}" for wf, cmd, cwd in advisory_runs(repo, files, component, owned)
                          for seg in segments(cmd) for t in tokens["typechecker"]
                          if tool_at(seg, t) is not None and command_reaches(seg, cwd, t, owned, files)])):
        skips["typechecker"] = (f"CI runs the type checker only in steps marked continue-on-error "
                                f"({'; '.join(dict.fromkeys(soft))}), which never fail the build")
    if typechecker and not in_ci["typechecker"] and "typechecker" not in skips and "typechecker" in masked_hits \
            and not blind and not facts.get("other_ci"):
        tool, where = masked_hits["typechecker"][:2]
        skips["typechecker"] = (f"CI runs {tool} only where it cannot fail ({where.removesuffix(', where it cannot fail')}"
                                ": `|| true` or an exit-zero flag), which never fails the build")
    # Builds the audit reads that type-check less than the component, when no workflow step's own command
    # holds the check (one a package script runs does not). ponytail: a script such a step runs could still run tsc
    steps = {seg for _, wf in (workflows(repo, files) if repo else []) for cmd, _ in wf["runs"] + wf["conditional_runs"]
             for seg in segments(cmd)}
    decidable = (repo and typechecker and not in_ci["typechecker"] and "typechecker" not in skips
                 and "typechecker" not in declared and not blind and not [o for o in holding if o[1] in steps]
                 and not facts.get("other_ci") and "typechecker" not in facts.get("pre_commit_only", ()))
    # a tsup/tsdown build whose dts.entry leaves entries out type-checks part of the package
    if decidable and (partial := [(wf, seg, left) for wf, seg, kind, left in dts if kind == "partial"]):
        wf, seg, left = partial[0]
        skips["typechecker"] = (f"CI's declaration build ({wf}: {shown(seg)}) type-checks only what its dts.entry "
                                f"reaches, not the entries {', '.join(left)}, and no CI command the audit read "
                                "runs the type checker on this component")
    # a `next build` whose next.config sets typescript.ignoreBuildErrors type-checks nothing
    elif decidable and (unchecked := [
            f"{wf}: {shown(seg)}" for wf, cmd, cwd in (runs or []) + facts.get("ci_scripts", [])
            for seg in segments(cmd) for words, _ in stages(seg)
            if _next_build(repo, _listed(files), words, cwd) in ((False, True), (False, False))
            # the component owns that app's next.config. ponytail: a `next build <dir>` argument is not read here
            and any(in_dir(posixpath.normpath(cwd or "."), n) in (owned or []) for n in NEXT_CONFIGS)]):
        skips["typechecker"] = (f"CI's Next.js build ({'; '.join(dict.fromkeys(unchecked))}) type-checks nothing: "
                                "its next.config sets typescript.ignoreBuildErrors, and no CI command the audit read "
                                "runs the type checker on this component")
    for key, what, cid in (("linter", "linter", "l2.linter_in_ci"), ("typechecker", "type checker",
                                                                      "l2.typechecker_in_ci"),
                           ("boundary", "boundary check", "l1.boundaries_in_ci")):
        if blind and key not in declared:
            unknowns.setdefault(cid, (blind, FOLLOW_REMEDY))
        # closed world: a failing "in CI" check is a fail only when every command that could reach the component
        # was understood
        if opaque and key not in declared and key not in skips:
            unknowns.setdefault(cid, (opaque_reason(opaque, what), FOLLOW_REMEDY))
    # a stack whose strict mode is a flag on the CI command (Rust's `-D warnings`): a command the audit cannot read
    # (a shell function wrapping cargo) that visibly carries the flag may make this component strict
    flagged = [(wf, cmd) for wf, cmd, _ in opaque if facts.get("strict_flag") and re.search(facts["strict_flag"], cmd)]
    if flagged and not facts["strict"] and "typechecker" not in declared:
        unknowns.setdefault("l2.typechecker_strict", (
            (f"a CI command the audit cannot read passes the strict flag and may compile this component "
             f"({flagged[0][0]}: {shown(flagged[0][1])})"), FOLLOW_REMEDY))

    no_tc = tc_miss or facts.get("typechecker_off") or "no type checker is configured"
    tc_unknown = "typechecker" in unknown and not typechecker
    b_unknown = "boundaries" in unknown and not boundaries
    cannot = (f"the {component.get('stack')} stack {{}}; declare it in this component's "
              f"\"tools\" in {config.CONFIG_PATH}")
    tc_na = cannot.format("cannot detect a type checker") if tc_unknown else None
    # a stack that reads some boundary tool says which (go: a depguard deny)
    b_na = cannot.format(facts.get("boundary_read") or "cannot detect a boundary check") if b_unknown else None
    # the stack's own tool first, before the parenthesis, so the headline's cut to one clause keeps it
    also = f": {facts['banned_api_tools']} counts" if facts.get("banned_api_tools") else ""
    strict_na = (tc_na or (None if typechecker else no_tc)
                 or (None if facts["typechecker"] or "typechecker" in via_ci
                     else "the type checker is declared in config, so its strict mode cannot be read")
                 or facts.get("strict_na")  # a type checker with no strict mode (ty)
                 or ("ty has no strict mode" if typechecker == "ty check" else None))
    checkers = [] if facts["custom_rules"] else checker_scripts(runs, owned, files, component.get("stack"))
    # A "declared" pass settles l1.boundaries_declared where the audit could not tell (it applies to an
    # unknown only). The boundary then exists, but the audit never read the tool that checks it, so whether CI runs
    # it is not "not applicable": it is unknown until a "declared" entry cites the CI line, as for any declared tool
    entry = (component.get("declared") or {}).get("l1.boundaries_declared")
    if not boundaries and not b_na and "l1.boundaries_declared" in unknowns and isinstance(entry, dict) \
            and entry.get("result") == "pass":
        unknowns["l1.boundaries_in_ci"] = (BOUNDARY_ENTRY_WHY, BOUNDARY_ENTRY_HOW)
        forced.add("l1.boundaries_in_ci")
        in_ci["boundary"] = False
    def reaching(have: list[str]) -> list[str]:
        """The tokens some CI command runs on the component's files, so the evidence names one that reaches it
        (a nested Go module's `go vet`, not the root's `go build`); all of them when none is seen reaching."""
        hit = [t for t in have if owned and files is not None and any(
            tool_at(seg, t) is not None and command_reaches(seg, cwd, t, owned, files)
            for _, cmd, cwd in runs or [] for seg in segments(cmd))]
        return hit or have

    # (id, layer, rung, passed, reason it is not applicable or None, pass detail, fail detail, remedy)
    rows = [
        ("l1.boundaries_declared", 1, 1, boundaries, b_na,
         ok("a boundary check", "boundary", facts["boundaries"], "module boundaries are declared"),
         b_miss or f"no boundary tool config found at or above {root}",
         f"Declare module boundaries for this component with {ENCODE}."),
        ("l1.banned_api_list", 1, 1, facts["banned_api"], None,
         "a banned-API list is configured",
         facts.get("banned_api_miss") or (
             f"no banned-API list found for this component{also} (an ast-grep rule counts as one only when its file "
             "has the top-level block `metadata:` with `  slop-dr: banned-api`)"),
         f"Add a banned-API list for this component with {ENCODE}."),
        ("l1.boundaries_in_ci", 1, 2, in_ci["boundary"],
         b_na or (None if boundaries else b_miss or "no module boundaries are declared"),
         _ci_detail("the boundary check runs in CI", ci, tokens["boundary"], repo),
         unbacked.get("boundary") or ci_misses["boundary"] or "no CI workflow runs the boundary check" + none_reaches,
         "Add the boundary check to a CI workflow, as the stack's scaffold.md describes."),
        ("l2.linter_configured", 2, 1, bool(linter), None,
         ok("a linter", "linter", facts["linter"], "a linter is configured"),
         l_miss or (f"no linter: {fmt_lint}" if (fmt_lint := None if linter else formatter_lint(runs, owned, files))
                    else f"no linter config found at or above {root}"),
         ("No linter is configured. Add one this stack's adapter supports (listed in its scaffold.md), "
         f"or declare the one CI runs in this component's \"tools\" in {config.CONFIG_PATH}, then re-run the audit.")),
        ("l2.typechecker_configured", 2, 1, bool(typechecker), tc_na,
         ok("a type checker", "typechecker", facts["typechecker"], "a type checker is configured"),
         tc_miss or facts.get("typechecker_off") or f"no type checker config found at or above {root}",
         ("No type checker is configured. Add one this stack's adapter supports (listed in its scaffold.md), "
         f"or declare the one CI runs in this component's \"tools\" in {config.CONFIG_PATH}, then re-run the audit.")),
        ("l2.linter_in_ci", 2, 2, in_ci["linter"], None if linter else "no linter is configured",
         # the credited linter's own command first, then pre-commit (its hook is counted only when it runs that linter)
         _ci_detail("the linter runs in CI", ci, sorted(tokens["linter"], key=lambda t: (
             t.split()[0] != linter, t.split()[0] not in ("pre-commit", "prek"))), repo) + (
             f"; {fixes}, so fixable violations never fail it" if fixes else ""),
         unbacked.get("linter") or never or skips.get("linter") or ci_misses["linter"]
         or facts.get("idle_ci", {}).get("linter") or f"no CI workflow runs {linter}{none_reaches}",
         "Add the linter to a CI workflow, as the stack's scaffold.md describes."),
        ("l2.typechecker_in_ci", 2, 2, in_ci["typechecker"],
         tc_na or (None if typechecker else no_tc),
         _ci_detail("the type checker runs in CI", ci, reaching(tokens["typechecker"]), repo),
         unbacked.get("typechecker") or skips.get("typechecker") or ci_misses["typechecker"]
         or facts.get("idle_ci", {}).get("typechecker") or f"no CI workflow runs {typechecker}{none_reaches}",
         "Add the type checker to a CI workflow, as the stack's scaffold.md describes."),
        # strict judges the config only: a component CI never type-checks already fails l2.typechecker_in_ci
        ("l2.typechecker_strict", 2, 3, facts["strict"] or ci_strict, strict_na,
         f"the type checker runs in strict mode ({facts['strict_source']})" if facts.get("strict_source")
         else f"the type checker runs in strict mode (CI passes --strict in {via_ci['typechecker'][1].partition(';')[0]})"
         if ci_strict and not facts["strict"] else "the type checker runs in strict mode",
         facts.get("strict_detail") or (f"no config file turns on {typechecker} strict mode" if "typechecker" in via_ci
                                        else f"{typechecker} strict mode is off"),
         "Turn on the type checker's strict mode, as the stack's scaffold.md describes."),
        ("l2.custom_rules_present", 2, 3, facts["custom_rules"] or bool(checkers), None,
         "project-specific lint rules exist" if facts["custom_rules"] or not checkers else
         f"a repo checker script CI runs reads this component's source and fails on a finding ({checkers[0]})",
         "no project-specific rules found for this component",
         f"Encode a recurring review finding as a custom lint rule with {ENCODE}."),
    ]
    checks = []
    for cid, layer, rung, passed, na, ok_detail, fail_detail, remedy in rows:
        na = None if cid in forced else na
        why, how = unknowns.get(cid, (None, None))
        result = "na" if na else "pass" if passed else "unknown" if why else "fail"
        checks.append(Check(cid, layer, rung, component["name"], result,
                            {"na": "", "pass": "", "unknown": how}.get(result, remedy),
                            {"na": f"not applicable: {na}", "pass": ok_detail, "unknown": why}.get(result, fail_detail)))
    return checks


# Linters whose config is code or reaches into packages and plugins: "no rule found" under one is unknown.
OPEN_CONFIG_LINTERS = ("eslint", "oxlint", "xo")
RULE_CHECKS = {"l1.banned_api_list": "a banned-API list", "l1.boundaries_declared": "an import boundary",
               "l2.custom_rules_present": "project-specific rules"}
RULES_WHY = ("{linter} lints this component and the audit found no rule it counts as {what}; whether its config "
             "(with what it extends, the plugins it loads and its `files` scoping) holds one for these files needs "
             "a read")
RULES_HOW = ("Read the lint config that reaches this component and decide it (see \"Rule checks\" in "
             "/slop-dr:audit); settle it with a \"declared\" entry citing the rule's line for a pass, or the config "
             "line that loads the rules for a fail.")


LINT_DRIVER = re.compile(r"(?:^|[-_])lint(?:[-_.]|$)")


def lint_driver(repo: Path, runs: list[tuple[str, str, str | None]]) -> str | None:
    """Why rule checks are unknown when CI runs an in-repo lint driver the audit cannot read (a Python
    `tools/lint`, which runs semgrep and ~110 custom regex rules): it may hold custom rules, banned APIs or
    boundaries. None when there is no such script."""
    for wf, cmd, cwd in runs:
        for seg in segments(cmd):
            if (path := script_path(seg)) and (p := _resolve(cwd, path)) and _in_repo_script(repo, path, p) \
                    and LINT_DRIVER.search(posixpath.basename(p)) and _script(repo, p)[0] is None:
                return f"CI runs {p} ({wf}), a lint driver the audit cannot read, which may run project rules"
    return None


def ruff_fixes(repo: Path, component: dict, runs: list[tuple[str, str, str | None]], owned: list[str] | None,
               files: list[str]) -> str | None:
    """Why every `ruff check` CI runs on the component fixes what it can and exits 0 for it (`--fix`, or `fix = true`
    in its config, with neither `--no-fix` nor `--exit-non-zero-on-fix`), else None: fixable rules, RUF100 among
    them, then never fail CI. ponytail: the component's first ruff config up from its root, not `--config`"""
    fix = False
    for d in lookup_dirs(component):
        for name in ("ruff.toml", ".ruff.toml", "pyproject.toml"):
            data = _toml(repo, in_dir(d, name)) if in_dir(d, name) in _listed(files) else None
            data = (data or {}).get("tool", {}).get("ruff") if name == "pyproject.toml" else data
            if isinstance(data, dict):
                fix = data.get("fix") is True
                break
        else:
            continue
        break
    views = [view for _, cmd, cwd in runs for seg in segments(cmd) if (view := tool_at(seg, "ruff")) is not None
             and view[1:2] != ["format"] and command_reaches(seg, cwd, "ruff", owned or [], files)]
    fixing = [v for v in views if "--no-fix" not in v and "--exit-non-zero-on-fix" not in v and (fix or "--fix" in v)]
    if not views or len(fixing) < len(views):
        return None
    return "ruff fixes what it can and passes (`fix = true` in its config)" if fix else \
        "ruff fixes what it can and passes (`--fix`)"


def runs_a_step(component: dict) -> bool:
    """Whether verify.py ci has a step to run for the component: commands.verify, commands.drift, commands.migrate,
    or a verify.snapshots entry. The api, cli and data-model adapters export it as their `runnable` hook."""
    return any(component["commands"].get(k) for k in ("verify", "drift", "migrate")) \
        or bool(component["verify"].get("snapshots"))


L3_UNKNOWN_REMEDY = ("Read what the audit could not, then settle this check with a \"declared\" entry "
                     "(see /slop-dr:audit), or set the path it looks for in the component's verify config.")


def layer3_checks(component: dict, rows: list[tuple]) -> list[Check]:
    """Each row: (id, rung, passed, not applicable, detail, remedy[, unknown reason[, unknown remedy]]). A row that
    neither passes nor is na is unknown when it gives a reason (the detail becomes the reason), else fail. An unknown
    check id must be in config.DECLARABLE so a `declared` entry can settle it."""
    checks = []
    for cid, rung, passed, na, detail, remedy, *rest in rows:
        why, how = (rest + [None])[0], (rest[1:] or [L3_UNKNOWN_REMEDY])[0]
        result = "na" if na else "pass" if passed else "unknown" if why else "fail"
        checks.append(Check(cid, 3, rung, component["name"], result,
                            {"na": "", "pass": "", "unknown": how}.get(result, remedy),
                            why if result == "unknown" else detail))
    return checks


ID_CAP = 10


def id_list(items, sort: bool = True) -> str:
    """Up to ID_CAP distinct ids, sorted (or in first-seen order), then "and N more"."""
    items = sorted(set(items)) if sort else list(dict.fromkeys(items))
    return ", ".join(items[:ID_CAP]) + (f" and {len(items) - ID_CAP} more" if len(items) > ID_CAP else "")


def listed_json(repo: Path, files: list[str], rel: str):
    """The parsed file, or None when git does not list it, or it is unreadable or not JSON."""
    if rel not in files:
        return None
    try:
        return json.loads((Path(repo) / rel).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def measured_stability(measured, hint: str, unstable: str = "unstable steps",
                       steady: str = "every step gave the same status") -> tuple[bool, str]:
    """The stable check of a component adapter, from measured.json's `stability: {runs, unstable}`. `hint` is the
    detail when it is missing or malformed; `unstable` and `steady` word the fail and pass details."""
    s = measured.get("stability") if isinstance(measured, dict) else None
    runs = s.get("runs") if isinstance(s, dict) else None
    names = s.get("unstable") if isinstance(s, dict) else None
    if not (isinstance(runs, int) and not isinstance(runs, bool)
            and isinstance(names, list) and all(isinstance(u, str) for u in names)):
        return False, hint
    if names:
        return False, f"{unstable}: {id_list(names)}"
    if runs < 3:
        return False, f"stability was measured over {runs} runs; at least 3 are needed"
    return True, f"{steady} over {runs} runs"


def measured_sabotage(measured, hint: str, sort: bool = True) -> tuple[bool, str]:
    """The sabotage check of a component adapter, from measured.json's `sabotage: [{mutation, caught}]`."""
    s = measured.get("sabotage") if isinstance(measured, dict) else None
    if not (isinstance(s, list) and all(isinstance(e, dict) and isinstance(e.get("mutation"), str)
                                        and isinstance(e.get("caught"), bool) for e in s)):
        return False, hint
    if not s:
        return False, "no sabotage mutations are recorded"
    missed = [e["mutation"] for e in s if not e["caught"]]
    if missed:
        return False, f"{len(missed)} of {len(s)} sabotage mutations were not caught: {id_list(missed, sort)}"
    return True, f"all {len(s)} sabotage mutations were caught"
