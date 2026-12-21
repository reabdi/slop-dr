"""Rust stack: clippy as the linter (clippy.toml, `[lints.clippy]`), the Rust compiler as the type checker (any
crate cargo builds; CI's cargo check, build, test or clippy, cross, or a Tauri build compiles it), clippy's
disallowed-methods/-types/-macros and cargo-deny's `[bans] deny` as banned-API lists, dylint libraries as project
rules, and "warnings are errors" as strict. Read statically from the Cargo manifests, those configs and CI."""
import importlib.util
import posixpath
import re
from pathlib import Path

from slopdr.adapters import (
    _wf_name,
    ancestors,
    ast_grep_rules,
    banned_api_rules,
    ci_runs,
    command_reaches,
    follow_scripts,
    in_dir,
    lookup_dirs,
    owned_files,
    segments,
    stages,
    tool_at,
    workflows,
)
from slopdr.adapters.ci_files import gates
from slopdr.adapters.reach import _toml
from slopdr.semgrep import semgrep_rules

# the generic stack keeps the helpers it has always used for Rust (crate targets, clippy.toml lists, silenced lints)
_spec = importlib.util.spec_from_file_location("slopdr_adapter_generic_for_rust",
                                               Path(__file__).parent.parent / "generic" / "adapter.py")
GENERIC = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(GENERIC)
crate_target = GENERIC.crate_target

# each of these compiles the crates it selects: a type error fails it
COMPILERS = ["cargo check", "cargo build", "cargo clippy", "cargo test", "cargo nextest run", "cargo insta test",
             "cross check", "cross build", "cross clippy", "cross test",
             "cargo hack check", "cargo hack build", "cargo hack clippy", "cargo hack test"]
CLIPPY = ["cargo clippy", "cross clippy", "cargo hack clippy"]
LISTS = {"methods": "disallowed_methods", "types": "disallowed_types", "macros": "disallowed_macros"}
# a Tauri CLI build (`tauri build`, `npm run tauri build`, `cargo tauri build`, the tauri-action) compiles the
# crate of the tauri.conf.json it finds under where it runs
TAURI_CONFIGS = ("tauri.conf.json", "tauri.conf.json5", "Tauri.toml")
LAUNCHERS = {"run", "exec", "x", "dlx", "npx", "bunx", "pnpx", "cargo"}
# a lint denied on the command line: `-D warnings`, `-Dwarnings`, `--deny=warnings`, `-F` (forbid) too
DENY = r"(?:-D|-F|--deny|--forbid)[\s=]*['\"]?(?:{})(?![\w:])"
RUSTFLAGS = re.compile(r"(?:CARGO_BUILD_)?RUSTFLAGS\s*[:=]\s*(.*)")
# cargo's own switch for every warning of the build (`build.warnings`, set in the environment): deny makes them errors
BUILD_WARNINGS = re.compile(r"\bCARGO_BUILD_WARNINGS\s*[:=]\s*['\"]?deny\b")
# dylint libraries the workspace names, or a lint crate of the repo's own
DYLINT = re.compile(r"(?m)^\s*\[workspace\.metadata\.dylint\]|^\s*dylint_linting\s*=")


def tauri_build(seg: str) -> bool:
    """The command runs the Tauri CLI's build (`tauri build`, `npx tauri build`, `npm run tauri build`, `cargo tauri
    build`, `tauri android build`), not a mention of it (an `echo`)."""
    return any(posixpath.basename(w) == "tauri" and (k == 0 or words[k - 1] in LAUNCHERS)
               and (words[k + 1:k + 2] == ["build"] or words[k + 1:k + 3] in (["android", "build"], ["ios", "build"]))
               for words, _ in stages(seg) for k, w in enumerate(words))


def detect(repo: Path, files: list[str]) -> list[dict]:
    """Each directory with a Cargo.toml: a crate or a workspace."""
    dirs = {posixpath.dirname(f) or "." for f in files if posixpath.basename(f) == "Cargo.toml"}
    return [{"root": d, "stack": "rust"} for d in sorted(dirs)]


def _read(repo: Path, f: str) -> str:
    try:
        return (Path(repo) / f).read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return ""


def _level(table, name: str):
    v = table.get(name) if isinstance(table, dict) else None
    return v.get("level") if isinstance(v, dict) else v


def _lint_tables(repo: Path, listed: set[str], crate: str) -> list[dict]:
    """The `[lints]` tables that apply to the crate: its own, and the workspace's `[workspace.lints]` when it says
    `workspace = true`. ponytail: the workspace is the nearest manifest above with a [workspace] table"""
    own = (_toml(repo, in_dir(crate, "Cargo.toml")) or {}).get("lints")
    if not isinstance(own, dict):
        return []
    if own.get("workspace") is not True:
        return [own]
    for d in ancestors(crate):
        data = _toml(repo, in_dir(d, "Cargo.toml")) if in_dir(d, "Cargo.toml") in listed else None
        ws = (data or {}).get("workspace")
        if isinstance(ws, dict):
            return [ws["lints"]] if isinstance(ws.get("lints"), dict) else []
    return []


def _crate_attrs(repo: Path, crate: str) -> str:
    """The inner attributes of the crate's roots (src/lib.rs, src/main.rs): its `#![deny(...)]` lines."""
    return "\n".join(m for root in ("src/lib.rs", "src/main.rs")
                     for m in re.findall(r"#!\[[^\]]*\]", _read(repo, in_dir(crate, root))))


def _workflow_text(repo: Path, files: list[str], wf: str) -> str:
    return "\n".join(_read(repo, f) for f in files if f.startswith(".github/workflows/") and posixpath.basename(f) == wf)


def _denies(repo: Path, files: list[str], wf: str, seg: str, view: list[str], names: tuple[str, ...]) -> bool:
    """A CI command denies one of these lints: `-D <lint>` after a clippy `--` (or a `cargo rustc --`), or in
    RUSTFLAGS set on the command or in its workflow's `env:` (ponytail: any RUSTFLAGS line in that workflow file)."""
    pat = re.compile(DENY.format("|".join(re.escape(n) for n in names)))
    tail = view[view.index("--") + 1:] if "--" in view and {"clippy", "rustc"} & set(view[1:3]) else []
    if pat.search(" ".join(tail)):
        return True
    text = _workflow_text(repo, files, wf)
    if "warnings" in names and (BUILD_WARNINGS.search(seg) or BUILD_WARNINGS.search(text)):
        return True
    flags = [m[1] for m in RUSTFLAGS.finditer(seg)] + [m[1] for m in RUSTFLAGS.finditer(text)]
    return any(pat.search(f) for f in flags)


def _config_denies(repo: Path, listed: set[str], crate: str, names: tuple[str, ...]) -> str | None:
    """Where the crate's own configuration denies one of these lints for every build: a `.cargo/config.toml`
    rustflags at or above it, a crate root attribute (`#![deny(warnings)]`), or a `[lints]` level of deny or
    forbid. None when nothing does."""
    pat = re.compile(DENY.format("|".join(re.escape(n) for n in names)))
    for d in ancestors(crate):
        for name in (".cargo/config.toml", ".cargo/config"):
            # `[build] warnings = "deny"`: cargo makes every warning of the build an error
            if "warnings" in names and in_dir(d, name) in listed and (
                    (_toml(repo, in_dir(d, name)) or {}).get("build") or {}).get("warnings") == "deny":
                return in_dir(d, name)
            if in_dir(d, name) in listed and any(pat.search(line) or (
                    "rustflags" in line and re.search(r"['\"]-[DF]['\"]\s*,\s*['\"](?:{})['\"]".format(
                        "|".join(re.escape(n) for n in names)), line))
                    for line in _read(repo, in_dir(d, name)).splitlines() if "rustflags" in line.lower() or "-D" in line):
                return in_dir(d, name)
    attrs = _crate_attrs(repo, crate)
    if any(re.search(rf"#!\[\s*(?:deny|forbid)\s*\([^)]*(?<![\w:]){re.escape(n)}(?![\w:])", attrs) for n in names):
        return f"a `#![deny(...)]` in {crate}'s crate root"
    for lints in _lint_tables(repo, listed, crate):
        for n in names:
            tool, _, lint = n.rpartition("::")
            if _level(lints.get(tool or "rust"), lint) in ("deny", "forbid"):
                return f"`{n}` set to deny in {in_dir(crate, 'Cargo.toml')}"
    return None


def _runner_denies(repo: Path, listed: set[str], crate: str, names: tuple[str, ...]) -> str | None:
    """A local task runner that runs clippy with one of these lints denied: an `xtask/` crate at or above the crate
    whose source holds the clippy argument list (`["clippy", "--workspace", "--", "-D", "warnings"]`). Read, never
    run. ponytail: any such list in its source, whatever task holds it; an xtask elsewhere is not looked for"""
    pat = re.compile(DENY.format("|".join(re.escape(n) for n in names)))
    for d in ancestors(crate):
        src = in_dir(d, "xtask/src") + "/"
        for f in sorted(f for f in listed if f.startswith(src) and f.endswith(".rs")):
            for m in re.finditer(r"\[([^\[\]]*)\]", _read(repo, f)):
                words = re.findall(r'"([^"\\]*)"', m[1])
                if words[:1] == ["clippy"] and "--" in words and pat.search(" ".join(words[words.index("--") + 1:])):
                    return f"{f}: cargo {' '.join(words)} (a local task runner, `cargo xtask`)"
    return None


def facts(repo: Path, files: list[str], component: dict, owned: list[str] | None = None) -> dict:
    mine = owned_files(files, component, owned)
    listed = set(files)
    dirs, near = set(lookup_dirs(component)), set(mine)
    runs = ci_runs(repo, files, component, owned)
    commands = [(wf, seg, cwd) for wf, cmd, cwd in runs for seg in segments(cmd)]

    def found(*names: str) -> list[str]:
        """The files of these names the component owns or that sit in a directory at or above its root."""
        return [f for f in files if posixpath.basename(f) in names and (f in near or (posixpath.dirname(f) or ".") in dirs)]

    # cargo compiles only the files of a crate (the nearest Cargo.toml with a [package] above them), and only its
    # targets (crate_target): a workspace's own tests/ outside every crate, or a fixture .rs, is built by nothing
    crates = {posixpath.dirname(f) or "." for f in files if posixpath.basename(f) == "Cargo.toml"
              and re.search(r"(?m)^\[package\]", _read(repo, f))}

    def crate_of(f: str) -> str | None:
        return next((d for d in ancestors(posixpath.dirname(f) or ".") if d in crates), None)

    built = [f for f in mine if f.endswith(".rs") and (c := crate_of(f)) is not None and crate_target(repo, listed, c, f)]
    mine_crates = sorted({crate_of(f) for f in built})

    def reaching(tokens: list[str]) -> list[tuple[str, str, str | None, str]]:
        """(workflow, command, cwd, token) of each CI command that runs one of the tokens on the component's files."""
        return [(wf, seg, cwd, t) for wf, seg, cwd in commands for t in tokens
                if tool_at(seg, t) is not None and command_reaches(seg, cwd, t, mine, files)]

    # clippy: a clippy.toml, or a `[lints.clippy]` / `[workspace.lints.clippy]` table, at or above the component (or a
    # crate it owns) configures it. With neither, a CI clippy run that reaches the component is the linter (the core
    # credits a known tool CI runs); rustfmt formats, it lints nothing
    clippy_files = found("clippy.toml", ".clippy.toml")
    lints = [f for f in found("Cargo.toml") if re.search(r"(?m)^\s*\[(?:workspace\.)?lints\.clippy\]", _read(repo, f))]
    clippy_config = (clippy_files or lints)[:1]
    clippy_runs = reaching(CLIPPY)

    # The banned-API list: each crate's nearest clippy.toml (clippy reads it from the crate's folder up) with a
    # non-empty disallowed-* list, whose lint is not switched off (an `#![allow(clippy::all)]`, a lints table
    # allowing the style group) and is made to fail: the disallowed_* lints are warn-by-default, so they gate only
    # with a deny level, or `-D warnings` on a CI clippy run that reaches the component
    lists, gating, local, silenced = set(), None, None, False
    for c in mine_crates:
        cfg = next((p for d in ancestors(c) for n in ("clippy.toml", ".clippy.toml") if (p := in_dir(d, n)) in listed), None)
        data = _toml(repo, cfg) if cfg else None
        have = {k for k in LISTS if isinstance((data or {}).get(f"disallowed-{k}"), list) and data[f"disallowed-{k}"]}
        if not have:
            continue
        if GENERIC.SILENCED.search(_crate_attrs(repo, c)) or any(
                GENERIC._cargo_silenced(_read(repo, in_dir(d, "Cargo.toml"))) for d in ancestors(c)
                if in_dir(d, "Cargo.toml") in listed):
            silenced = True
            continue
        lists |= have
        names = ("warnings", "clippy::all", "clippy::style", *(f"clippy::{LISTS[k]}" for k in have))
        # a local task runner that denies them configures the list too; whether CI runs it is the in-CI checks' fact
        gating = gating or _config_denies(repo, listed, c, names) or next(
            (f"{wf}: {seg}" for wf, seg, _, t in clippy_runs if _denies(repo, files, wf, seg, tool_at(seg, t), names)),
            None)
        local = local or _runner_denies(repo, listed, c, names)
    # one crate that switches the lints off leaves part of the component unguarded: no credit for any of it
    # A list only a local runner denies is a banned-API list, and not a custom rule set: nothing but the person's
    # own run of the task enforces it
    local_only = gating is None and local is not None
    gating = gating or local
    disallowed = bool(lists) and gating is not None and not silenced
    disallowed_miss = None
    if silenced:
        disallowed_miss = "a clippy.toml lists disallowed APIs, but a crate of this component switches those lints off"
    elif lists and not gating:
        disallowed_miss = (f"{(clippy_files or ['clippy.toml'])[0]} lists disallowed-{'/'.join(sorted(lists))}, but "
                           "clippy's disallowed_* lints only warn: no deny level for them, no CI clippy run that "
                           "reaches this component passes `-D warnings`, and no xtask runs clippy with it, so a banned "
                           "call never fails a build")

    # cargo-deny's `[bans] deny` list (crates the dependency graph must not hold), when CI runs cargo-deny's bans
    # check where it reads that deny.toml (its folder, or `--config`)
    deny_runs = [(wf, seg, cwd) for wf, seg, cwd in commands if (v := tool_at(seg, "cargo deny")) is not None
                 and "check" in v and not ({"advisories", "licenses", "sources"} & set(v[v.index("check") + 1:])
                                           and "bans" not in v)]
    deny_bans = None
    for wf, seg, cwd in deny_runs:
        v = tool_at(seg, "cargo deny")
        at = posixpath.normpath(cwd or ".")
        given = next((v[i + 1] for i, w in enumerate(v[:-1]) if w in ("--config", "-c")), None)
        cfg = posixpath.normpath(posixpath.join(at, given)) if given else in_dir(at, "deny.toml")
        data = _toml(repo, cfg) if cfg in listed else None
        bans = (data or {}).get("bans")
        if isinstance(bans, dict) and bans.get("deny") and any(at == "." or f.startswith(at + "/") for f in built):
            deny_bans = f"{cfg} `[bans] deny` ({wf}: {seg})"
            break

    # dylint: lint libraries the workspace names (`[workspace.metadata.dylint]`, a dylint.toml), or a lint crate of
    # the repo's own (dylint_linting), run by `cargo dylint` in CI
    dylint = (found("dylint.toml") or any(DYLINT.search(_read(repo, f)) for f in files
                                          if posixpath.basename(f) == "Cargo.toml")) and any(
        tool_at(seg, "cargo dylint") is not None for _, seg, _ in commands)

    credited = ast_grep_rules(repo, files, mine)
    semgrep = semgrep_rules(repo, files, runs, mine)
    banned = GENERIC.ban_searches(runs, [f for f in mine if f.endswith(".rs")])

    # strict: the compiler's warnings are errors for this component (an unused Result, unreachable code, a
    # deprecated call fail the build): `-D warnings` on a CI compile step that reaches it (clippy's `-- -D warnings`
    # or RUSTFLAGS), `#![deny(warnings)]` in a crate root, or rustflags in a .cargo/config.toml. Rust's type checking
    # itself has no lax mode, so this is the only switch that makes the compiler stricter
    strict_ci = next((f"{wf}: {seg}" for wf, seg, _, t in reaching(COMPILERS)
                      if _denies(repo, files, wf, seg, tool_at(seg, t), ("warnings",))), None)
    strict_cfg = next((w for c in mine_crates if (w := _config_denies(repo, listed, c, ("warnings",)))), None)
    strict_src = strict_cfg or (f"warnings denied in {strict_ci}" if strict_ci else None)
    # a CI `cargo xtask <task>` of the workspace runs the repo's own Rust program, which may pass `-D warnings` to the
    # cargo it runs: the audit does not read that program, so with nothing else deciding, strict is unknown
    xtask_ci = None if strict_src else next((
        f"{wf}: {seg}" for wf, seg, cwd in commands if tool_at(seg, "cargo xtask") is not None
        and any(posixpath.normpath(cwd or ".") in ancestors(c) for c in mine_crates)
        and any(in_dir(d, "xtask/Cargo.toml") in listed or re.search(r"(?m)^\s*xtask\s*=", _read(repo, in_dir(d, ".cargo/config.toml")))
                for c in mine_crates for d in ancestors(c))), None)

    # a Tauri build compiles the crate of each tauri.conf.json under where it runs (src-tauri/ of the app); the CI
    # command that leads to one (`npm run build`, whose script runs `tauri build`) is the token
    def tauri_builds(seg: str, cwd: str | None) -> bool:
        at = posixpath.normpath(cwd or ".")
        return tauri_build(seg) and any(
            c in mine_crates and (at == "." or c == at or c.startswith(at + "/"))
            and any(in_dir(c, n) in listed for n in TAURI_CONFIGS) for c in crates)

    def leads_to_tauri(cmd: str, cwd: str | None) -> bool:
        return any(tauri_builds(seg, at) for c, at in follow_scripts(repo, [(cmd, cwd)], files=files)
                   for seg in segments(c))
    # the command and the Tauri CLI run it leads to (`npm run tauri build` is read through to `tauri`)
    tauri = [t for _, seg, cwd in commands if leads_to_tauri(seg, cwd)
             for c, _ in follow_scripts(repo, [(seg, cwd)], files=files) for t in segments(c)
             if tauri_build(t) or posixpath.basename((t.split() or [""])[0]) == "tauri"]

    # a workflow that gates no change (run only by hand, on a schedule or on pushed tags) that would lint or compile
    # this component is named in the in-CI fail, so the reader sees why it does not count
    idle = {}
    for name, wf in workflows(repo, files):
        if gates(wf):
            continue
        events = set(wf["triggers"]) - {"workflow_dispatch", "schedule", "workflow_call"}
        when = "only on pushed tags" if wf.get("tag_only") else f"only on {', '.join(sorted(events))}" if events \
            else "only by hand or on a schedule"
        for cmd, cwd in wf["runs"] + wf["conditional_runs"]:
            for seg in segments(cmd):
                for key, toks in (("linter", CLIPPY), ("typechecker", COMPILERS)):
                    if key not in idle and (leads_to_tauri(seg, cwd) and key == "typechecker" or any(
                            tool_at(seg, t) is not None and command_reaches(seg, cwd, t, mine, files) for t in toks)):
                        verb = "lints" if key == "linter" else "compiles"
                        idle[key] = (f"no CI workflow that gates changes {verb} this component: {_wf_name(name)} "
                                     f"runs `{seg}`, but {when}, so it checks no pull request or push")

    tokens = {"linter": CLIPPY + (["ast-grep", "sg scan"] if credited else []),
              "typechecker": COMPILERS + list(dict.fromkeys(tauri)), "boundary": []}
    compiled = bool(built)
    return {
        # the core credits `cargo clippy` CI runs on its own; `cross clippy` and `cargo hack clippy` are clippy too
        "linter": "clippy" if clippy_config or any(t != "cargo clippy" for *_, t in clippy_runs)
        else ("ast-grep" if credited else None),
        "typechecker": "cargo check" if compiled else None,
        "strict": compiled and strict_src is not None,
        "strict_source": strict_src,
        # warnings-as-errors is often a flag on the CI command: an unread command that carries it may set it
        "strict_flag": DENY.format("warnings") + r"|\bCARGO_BUILD_WARNINGS\s*=\s*['\"]?deny\b",
        "strict_unknown": (f"CI runs the repository's own cargo xtask ({xtask_ci}), whose Rust source the audit does "
                           "not read; it may build this component with warnings denied") if xtask_ci else None,
        "strict_unknown_remedy": ("Settle it with a \"declared\" entry citing the xtask source line that passes "
                                  "`-D warnings` to cargo for this component (see /slop-dr:audit)."),
        "strict_detail": "compiler and clippy warnings do not fail any build of this component: no `-D warnings` on "
                         "a CI cargo step that reaches it, in RUSTFLAGS, in a .cargo/config.toml or as "
                         "`#![deny(warnings)]` in its crate root",
        "boundaries": False,
        "banned_api": disallowed or deny_bans is not None or bool(banned_api_rules(repo, credited)) or bool(semgrep)
        or bool(banned),
        "banned_api_miss": disallowed_miss,
        "banned_api_tools": "clippy.toml disallowed-methods/-types/-macros (denied in CI) or cargo-deny `[bans] deny`",
        "custom_rules": disallowed and not local_only or dylint or bool(credited) or bool(semgrep) or bool(banned),
        "ci_tokens": {k: list(dict.fromkeys(v)) for k, v in tokens.items()},
        # the crate graph is the boundary (a crate uses only the crates its Cargo.toml names): no tool to read.
        # Rust files no crate builds (a fixture, a script) have no type checker the audit can see
        "unknown": ["boundaries"],  # .rs files no crate builds: no type checker reaches them (fail)
        "boundary_read": "cannot detect a boundary check (a crate reaches only the crates its Cargo.toml names)",
        "unrecognised": {},
        "unknown_ci": [],
        # a Tauri CLI run that builds this crate was read through: understood, not opaque
        "ci_followed": ["tauri"] if tauri else [],
        "idle_ci": idle,
    }
