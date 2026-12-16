"""What the ranking needs to know about a finding beyond what its producer says (an auxiliary tool, an
example suite, a condition the workflow explains), and three facts the audit read but only listed under Warnings or
"not graded": a check that waits for a pull request label, a security scanner that cannot fail, and suppression
comments that give no reason where the linter can demand one. Findings only: no check result changes here."""
import posixpath
import re
from pathlib import Path

from slopdr import config
from slopdr import findings as F
from slopdr.adapters import _wf_name, gates, workflows

# ------------------------------------------------------------------ item 2: auxiliary tools are group 4
# unused-code finders, commit-message linters, formatters and spell checkers: worth running, never the lead
AUX_TOOL = re.compile(r"(?<![\w-])(?:knip|ts-prune|unimported|vulture|deadcode|commitlint|gitlint|commitizen|prettier|"
                      r"black|isort|rustfmt|gofmt|gofumpt|goimports|dprint|typos|codespell|cspell|misspell)(?![\w-])")
NOT_RUN = re.compile(r"configured but (?:maybe )?not run|no CI (?:step|job|command|workflow)|in no CI|runs only in a "
                     r"local hook|gates nothing|not run in CI|never run")
# ------------------------------------------------------------------ item 4: what a suite is
NOT_PRODUCT = re.compile(r"(?i)(?<![\w-])(?:examples?|samples?|demos?|templates?|benchmarks?|docs|documentation|"
                         r"vendored|third[- ]party)(?![\w-])")
ABOUT_TESTS = re.compile(r"(?i)\btests?\b|\bsuites?\b|\btest (?:files?|modules?)\b")


def regroup(f: dict) -> int | None:
    """The group a finding takes whatever its kind says, or None: a configured auxiliary tool that does not run is
    group 4 (item 2); tests of examples, samples, demos, templates, benchmarks, docs or vendored code are group 5
    (item 4: the finding's own words say what they are). Read from the headline's first clause."""
    head = (f.get("headline") or "").split(";")[0]
    if ABOUT_TESTS.search(head) and NOT_PRODUCT.search(head):
        return 5
    if AUX_TOOL.search(head) and NOT_RUN.search(head):
        return 4
    return None


# ------------------------------------------------------------------ item 6: a condition the workflow explains
WHY = re.compile(r"(?i)(?<![\w-])(?:costs?|costly|expensive|optional|opt-in|bench\w*|perf|performance|codspeed)"
                 r"(?![\w-])")
JOB_WHY = re.compile(r"(?i)(?<![\w-])(?:bench\w*|perf|performance|codspeed)(?![\w-])")


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def deliberate(text: str, line: int) -> str | None:
    """Why a job's condition is deliberate, or None: a comment beside the `if:` (on it, or the comment lines just
    above it) names a reason (cost, optional, a benchmark), or the job's id or name, or the workflow's name, says it
    is a benchmark or perf job. `line` (1-based) is any line inside the job, or the workflow's `on:` line. The audit's
    conditional-gate finding and the hunt's class a read this one reader (spec item 6)."""
    lines = text.splitlines()
    if not 1 <= line <= len(lines):
        return None
    title = next((m[1] for x in lines if (m := re.match(r"name:\s*(.+)$", x))), "")
    if JOB_WHY.search(title):
        return f"the workflow is named {title.strip()!r}"
    start = next((i for i in range(line - 1, -1, -1) if lines[i].strip() and not lines[i].lstrip().startswith("#")
                  and 0 < _indent(lines[i]) <= 4 and re.match(r"\s*[\w-]+:\s*(#.*)?$", lines[i])
                  and any(re.match(r"jobs:\s*(#.*)?$", x) for x in lines[:i])), None)
    if start is None:
        return None
    col = _indent(lines[start])
    end = next((i for i in range(start + 1, len(lines)) if lines[i].strip() and not lines[i].lstrip().startswith("#")
                and _indent(lines[i]) <= col), len(lines))
    job_id = lines[start].strip().rstrip(":").split(":")[0]
    name = next((m[1] for x in lines[start + 1:end] if (m := re.match(r"\s*name:\s*(.+)$", x))
                 and _indent(x) == _indent(lines[start + 1])), "")
    if JOB_WHY.search(job_id) or JOB_WHY.search(name):
        return f"job {job_id} is a benchmark or perf job"
    at = next((i for i in range(start + 1, end) if re.match(r"\s*if:", lines[i]) and _indent(lines[i]) < 2 * col + 4),
              None)
    if at is None:
        return None
    said = [lines[at].split("#", 1)[1]] if "#" in lines[at] else []
    i = at - 1
    while i > start and lines[i].lstrip().startswith("#"):
        said.append(lines[i])
        i -= 1
    if m := WHY.search(" ".join(said)):
        return f"the comment beside the condition says why ({m[0]})"
    return None


def drop_deliberate(repo: Path, found: list[dict]) -> list[dict]:
    """The findings without a conditional gate the workflow explains (one check named, its evidence the `if:`)."""
    def why(f):
        if f["kind"] != "gate_conditional" or not f["text"].startswith("1 check "):
            return None
        path, _, n = f["evidence"].rpartition(":")
        return deliberate(F._read(repo, path), int(n)) if n.isdigit() and path.startswith(".github/") else None
    return [f for f in found if why(f) is None]


# ------------------------------------------------------------------ item 8: facts held, not shown
LABEL = re.compile(r"labels\.\*\.name\s*,\s*['\"]([^'\"]+)['\"]")
NEGATED_LABEL = re.compile(r"!\s*contains\s*\(\s*github\.event\.pull_request\.labels\.\*\.name")
FAILS = re.compile(r"(?m)^\s*exit\s+[1-9]")
TEST_JOB = re.compile(r"(?i)(?<![a-z])(?:tests?|lint\w*|checks?|e2e)(?![a-z])")


def _keys(job: list[str], *keys: str) -> list[str]:
    """The values of a job's own keys (not its steps')."""
    inner = [x for x in job[1:] if x.strip() and not x.lstrip().startswith("#")]
    col = _indent(inner[0]) if inner else 0
    return [m[1] for x in inner if _indent(x) == col and (m := re.match(rf"\s*(?:{'|'.join(keys)}):\s*(.+)$", x))]


NEEDS = re.compile(r"^\s*needs:\s*(\[[^\]]*\]|[^\n#\[]+|(?:\n\s+-\s*[\w-]+)+)", re.MULTILINE)


def _jobs(raw: list[str]) -> dict[str, tuple[int, list[str]]]:
    """Each job of a workflow: its id, its first line's index and its lines (comments kept)."""
    start = next((i for i, x in enumerate(raw) if re.match(r"jobs:\s*(#.*)?$", x)), None)
    if start is None:
        return {}
    heads = [i for i in range(start + 1, len(raw)) if raw[i].strip() and not raw[i].lstrip().startswith("#")]
    col = _indent(raw[heads[0]]) if heads else 0
    end = next((i for i in heads if _indent(raw[i]) == 0), len(raw))
    heads = [i for i in heads if i < end and _indent(raw[i]) == col and re.match(r"\s*[\w-]+:\s*(#.*)?$", raw[i])]
    return {raw[i].strip().split(":")[0]: (i, raw[i:j]) for i, j in zip(heads, heads[1:] + [end])}


def label_gates(repo: Path, files: list[str]) -> list[dict]:
    """A pull request workflow job with a step that fails (`exit 1`) when the pull request lacks a label, where other
    jobs that run tests or checks need it: they start only once someone adds the label (spec item 8; a job whose own
    `if:` needs the label is bite_gate.conditional_gates'). Never one the workflow explains (deliberate)."""
    out = []
    for name, wf in workflows(repo, files):
        if not name.startswith(".github/workflows/") or not gates(wf):
            continue
        raw = F._read(repo, name).splitlines()
        jobs = _jobs(raw)
        needs = {k: set(re.findall(r"[\w-]+", m[1])) if (m := NEEDS.search("\n".join(body))) else set()
                 for k, (_, body) in jobs.items()}
        for gid, (first, body) in jobs.items():
            at = next((k for k, x in enumerate(body) if re.match(r"\s*(?:-\s*)?if:", x) and NEGATED_LABEL.search(x)
                       and FAILS.search("\n".join(body[k + 1:k + 8]))), None)
            if at is None or not (label := LABEL.search(body[at])):
                continue
            behind, more = set(), {gid}
            while more:  # every job that needs the gate job, directly or through another
                more = {k for k in jobs if k not in behind and needs[k] & (more | behind)} - {gid}
                behind |= more
            # a job that runs whatever its needs did (`if: always()`) is not skipped: a summary job
            tested = sorted(k for k in behind if TEST_JOB.search(" ".join([k] + _keys(jobs[k][1], "name", "uses")))
                            and not any(re.search(r"always\(\)|failure\(\)|cancelled\(\)", v)
                                        for v in _keys(jobs[k][1], "if")))
            at = first + at + 1
            if not tested or deliberate("\n".join(raw), at):
                continue
            n, wfn = len(tested), _wf_name(name)
            shown = ", ".join(tested[:4]) + (f" and {n - 4} more" if n > 4 else "")
            out.append({"kind": "gate_conditional", "component": None, "components": [], "count": n,
                        "evidence": f"{name}:{at}",
                        "headline": f"{n} test and check jobs in {wfn} run only with the `{label[1]}` label",
                        "text": f"{n} test and check jobs in {wfn} ({shown}) run only with the `{label[1]}` label: "
                                f"without it a step of job {gid} exits 1 and every job that needs it is skipped, so a "
                                f"pull request gets no test result until someone adds the label: run the jobs that "
                                f"need no special runner on every pull request and keep the label for the costly ones"})
    return out


SEMGREP_RUN = re.compile(r"semgrep(?:\s+scan)?(?:\s+-|\s*$)")
ZIZMOR_ACTION = re.compile(r"^\s*(?:-\s*)?uses:\s*['\"]?zizmorcore/zizmor-action@", re.MULTILINE)


def soft_scanners(repo: Path, files: list[str]) -> list[dict]:
    """A security scanner a gating workflow runs where a finding never fails the step (spec item 8): `semgrep` or
    `semgrep scan` without `--error` (semgrep exits 0 on findings; `semgrep ci` fails on blocking ones), and
    zizmor-action without `advanced-security: false` (it uploads SARIF and passes). ponytail: these two shapes;
    a SARIF upload of another scanner is left to the reader (its exit flags differ per tool)."""
    out = []
    for name, wf in workflows(repo, files):
        if not name.startswith(".github/workflows/") or not gates(wf):
            continue
        raw = F._read(repo, name).splitlines()
        lines = [re.sub(r"(?:^|\s)#.*$", "", x) for x in raw]
        cmd = next((c for c, _ in wf["runs"] if SEMGREP_RUN.match(c) and "--error" not in c), None)
        if cmd and (at := next((i for i, x in enumerate(lines, 1) if cmd[:40] in x), None)):
            out.append(("semgrep", f"{name}:{at}", f"`{cmd}` has no `--error`, so semgrep exits 0 on findings",
                        "add `--error` to the semgrep run (or run `semgrep ci`)"))
        text = "\n".join(lines)
        if (m := ZIZMOR_ACTION.search(text)) and not re.search(r"advanced-security:\s*['\"]?false", text):
            at = text[:m.start()].count("\n") + 1 + (text[m.start()] == "\n")
            out.append(("zizmor", f"{name}:{at}", "zizmor-action uploads its findings as SARIF and passes "
                        "(advanced-security is on by default)", "set `advanced-security: false` on the action so a "
                        "finding fails the job, or make the code-scanning check a required one"))
    return [{"kind": "cannot_fail", "component": None, "components": [], "evidence": where,
             "headline": f"{tool} (a security scanner) runs in CI but cannot fail",
             "text": f"{tool} runs in CI but cannot fail: {why} in {_wf_name(where.rsplit(':', 1)[0])}: {fix}"}
            for tool, where, why, fix in out]


# ------------------------------------------------------------------ item 9: suppressions that give no reason
UNREASONED_MIN = 25  # ponytail: fewer bare suppressions are a chore, not a finding; tuned on 30 public repos
NOT_OWN = {"examples", "example", "samples", "sample", "demo", "demos", "templates", "template", "benchmarks", "bench",
           "docs", "doc", "vendor", "vendored", "third_party", "thirdparty", "extern", "fixtures", "testdata",
           "generated", "public", "dist", "build", "scripts", "e2e"}
# rule name of the hit -> (is this line's comment bare, how the report names it)
# (the comment words spelt apart: this repo's own suppression scan reads the source)
BARE = {"noqa": (re.compile(r"#\s*no" + r"qa(?!\s*:)", re.IGNORECASE), "bare `# " + "noqa`"),
        "type-ignore": (re.compile(r"#\s*type:\s*ig" + r"nore(?!\[)"), "`# type: " + "ignore` without an error code"),
        "eslint-disable": (re.compile(r"eslint-disable(?:-next-line|-line)?\b(?![^\n]*?\s--\s)"),
                           "`eslint-disable` without a description"),
        "allow": (re.compile(r"#!?\[allow\((?![^\]]*\breason\s*=)"), "`#[allow]` without a reason")}


def _ruff_selects(repo: Path, comps: list[dict], code: str) -> bool | None:
    """None when no component has a ruff config, else whether one of them selects the code (or a prefix, or ALL)
    and does not ignore it."""
    got = [lint for c in comps if (lint := F._first(repo, c, F._ruff)) is not None]
    if not got:
        return None
    def on(lint, keys):
        return any(code.startswith(s) or s == "ALL" for k in keys for s in F._items(lint.get(k, [])))
    return any(on(lint, ("select", "extend-select")) and not on(lint, ("ignore", "extend-ignore")) for lint in got)


def _enforcer(repo: Path, files: list[str], comps: list[dict], rule: str) -> str | None:
    """The lint rule that would make each comment of this kind say why, when the repo has that linter and does not
    turn the rule on yet; else None."""
    if rule in ("noqa", "type-ignore"):
        code = "PGH004" if rule == "noqa" else "PGH003"
        ruff = _ruff_selects(repo, comps, code)
        mypy = [m for c in comps if (m := F._first(repo, c, F._mypy)) is not None]
        if rule == "type-ignore" and any("ignore-without-code" in F._items(m.get("enable_error_code", []))
                                         for m in mypy):
            return None
        if ruff is False:
            return f"ruff {code}"
        if rule == "type-ignore" and mypy and ruff is None:
            return "mypy `enable_error_code = [\"ignore-without-code\"]`"
        return None
    js = rule == "eslint-disable"
    if not any(posixpath.basename(f) in (F.ESLINT_CONFIGS if js else ("Cargo.toml",)) for f in files):
        return None  # no ESLint, no cargo: no linter here to ask
    # where the rule may be on: an ESLint config or shared config package, the cargo lint tables, a crate root's
    # `#![deny(..)]`, a CI or make line passing it (ponytail: by name, at any level, warn included)
    where = [f for f in files if (re.search(r"(?i)eslint", f) and f.endswith((".js", ".cjs", ".mjs", ".ts", ".json"))
                                  if js else posixpath.basename(f) in ("Cargo.toml", "clippy.toml", ".clippy.toml",
                                                                       "config.toml", "Makefile", "justfile")
                                  or re.search(r"(?:^|/)src/(?:lib|main)\.rs$", f))
             or f.startswith(".github/workflows/")][:400]
    if any(("require-description" if js else "allow_attributes_without_reason") in F._read(repo, f) for f in where):
        return None
    return ("`@eslint-community/eslint-comments/require-description`" if js
            else "clippy `allow_attributes_without_reason`, with `#[expect(.., reason = \"..\")]`")


def unreasoned(repo: Path, files: list[str], comps: dict, hits: list[dict]) -> list[dict]:
    """One finding: the suppression comments that name no reason, by kind, where the repo's linter has a rule that
    demands one and it is off (spec item 9). Generated files aside."""
    texts: dict[str, list[str]] = {}
    bare: dict[str, list[tuple[str, int]]] = {}
    for h in hits:
        # the team's own source: tests, examples, docs, vendored and built files have looser habits and other owners
        if h["rule"] not in BARE or F.test_file(h["path"]) or set(h["path"].lower().split("/")[:-1]) & NOT_OWN:
            continue
        if h["path"] not in texts:
            texts[h["path"]] = [] if F._generated(repo, h["path"]) else F._read(repo, h["path"]).splitlines()
        lines = texts[h["path"]]
        line = " ".join(lines[h["line"] - 1:h["line"] + 2]) if h["rule"] == "allow" and h["line"] <= len(lines) else (
            lines[h["line"] - 1] if h["line"] <= len(lines) else "")
        if line and BARE[h["rule"]][0].search(line):
            bare.setdefault(h["rule"], []).append((h["path"], h["line"]))
    owned = list(comps.values())
    kinds = [(rule, got, rx) for rule, got in sorted(bare.items(), key=lambda kv: -len(kv[1]))
             if (rx := _enforcer(repo, files, owned, rule))]
    total = sum(len(got) for _, got, _ in kinds)
    if total < UNREASONED_MIN:
        return []
    every = [p for _, got, _ in kinds for p in got]
    top = max(sorted({p for p, _ in every}), key=lambda p: sum(q == p for q, _ in every))
    names = sorted({c["name"] for p, _ in every if (c := config.component_for(p, owned))})
    said = ", ".join(f"{len(got)} {BARE[rule][1]} ({rx})" for rule, got, rx in kinds)
    return [{"kind": "unreasoned_suppression", "component": names[0] if len(names) == 1 else None,
             "components": names, "count": total, "evidence": f"{top}:{next(n for p, n in every if p == top)}",
             "headline": f"{total} suppression comments give no reason, and no lint rule asks for one",
             "text": f"{total} suppression comments give no reason: {said}: turn on "
                     f"{'that rule' if len(kinds) == 1 else 'those rules'} so each one must name what it silences "
                     f"and why, fixing or explaining the existing ones first"}]


def collect(repo: Path, files: list[str], comps: dict, hits: list[dict] | None) -> list[dict]:
    """The findings this module adds to findings.collect's list (ranking is findings.rank's)."""
    return label_gates(repo, files) + soft_scanners(repo, files) + unreasoned(repo, files, comps, hits or [])
