"""Does the gate bite? What runs before code lands, unpinned tools in gates, configured tools
no CI step runs, test folders CI never reaches, the agent harness and tracked junk.
Findings only: no check result changes here (audit.py's testpaths unknown is the test-folder one). Each finding names a
file:line, a count and one remedy; when the audit cannot tell, it says nothing."""
import json
import posixpath
import re
import subprocess
from pathlib import Path

from slopdr import findings as F
from slopdr import jsonc
from slopdr.adapters import (
    CIRCLECI,
    PY_TEST_FILE,
    _block_style,
    _entries,
    _indent,
    _key_body,
    _pytest_reached,
    _repo_of,
    _wf_name,
    ci_runs,
    follow_scripts,
    gates,
    holds_test,
    other_ci,
    owned_files,
    parse_workflow,
    runs_token,
    segments,
    tool_at,
    workflows,
)

# ------------------------------------------------------------------ what a gate runs

# lint, type check and test tools as a CI command names them (shell.tool_at reads launchers away)
LINT_TOOLS = ("eslint", "oxlint", "biome", "ruff", "flake8", "pylint", "golangci-lint", "staticcheck", "go vet",
              "cargo clippy", "rubocop", "swiftlint", "detekt", "ktlint", "shellcheck", "markdownlint", "stylelint")
TYPE_TOOLS = ("tsc", "vue-tsc", "svelte-check", "mypy", "pyright", "basedpyright", "pyrefly", "ty")
TEST_TOOLS = ("pytest", "jest", "vitest", "mocha", "playwright", "cypress", "go test", "cargo test", "cargo nextest",
              "tox", "nox", "phpunit", "rspec", "dotnet test", "ctest", "bun test", "deno test", "swift test")
GATE_TOOLS = LINT_TOOLS + TYPE_TOOLS + TEST_TOOLS
# a package, make or just target named for a gate (`npm run lint`, `make test`)
GATE_SCRIPT = re.compile(r"^(?:npm|pnpm|yarn|bun|make|just|task|mise\s+run|\./gradlew|gradle|mvn|\./mvnw)\s+"
                         r"(?:-\S+\s+)*(?:run\s+)?(?:[\w:.-]*:)?(test|tests|lint|check|typecheck|type-check|"
                         r"check-types|types|verify|ci)(?![\w-])")
TOOL_WORDS = re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(t.split()[-1]) for t in GATE_TOOLS if t != "ty")
                        + r"|lint-staged|pre-commit|prek|test|lint|typecheck)(?![\w-])")
# a `uses:` step that may lint, type-check or test (an action the audit does not read)
GATE_ACTION = re.compile(r"^\s*(?:-\s+)?uses:\s*['\"]?[^\s'\"]*(?:lint|ruff|mypy|pyright|biome|eslint|golangci|clippy|"
                         r"test|check(?!out)|pre-commit)[^\s'\"]*", re.IGNORECASE | re.MULTILINE)
REMOTE_CALL = re.compile(r"^\s*(?:-\s+)?uses:\s*['\"]?[\w.-]+/[\w.-]+/\.github/workflows/", re.MULTILINE)


def gate_tool(cmd: str) -> str | None:
    """The lint, type-check or test tool a command runs, or its gate-named package or make target; else None."""
    for seg in segments(cmd):
        if m := GATE_SCRIPT.match(seg.strip()):
            return m[0].split()[0] + " " + m[1]
        for tool in GATE_TOOLS:
            if tool_at(seg, tool) is not None:
                return tool
    return None


def _github(named) -> bool:
    return all(n.startswith(".github/workflows/") for n, _ in named)


def _tools(repo: Path, files: list[str], runs) -> set[str]:
    return {t for cmd, _ in follow_scripts(repo, runs, files=files) if (t := gate_tool(cmd))}


def _unread(repo: Path, name: str, wf: dict) -> bool:
    """The workflow may gate through what the audit does not read: an action named for a gate, a call of another
    workflow, or a command that is all expression (`run: ${{ matrix.cmd }}`)."""
    text = F._read(repo, name)
    return bool(GATE_ACTION.search(text) or REMOTE_CALL.search(text) or wf["calls"] or wf["conditional_calls"]
                or any(cmd.strip().startswith("$") for cmd in wf["commands"]))


# ------------------------------------------------------------------ G2.1a: only after the merge

STRAIGHT = re.compile(r"\b(?:commit|push|merge)\w*\b[^.;:\n]{0,40}?\b(?:directly|straight)\s+(?:in)?to\s+(?:the\s+)?"
                      r"`?(main|master|trunk|default branch)`?", re.IGNORECASE)
HOOK_CONFIGS = (".pre-commit-config.yaml", ".pre-commit-config.yml", ".husky/pre-commit", ".husky/pre-push",
                "lefthook.yml", "lefthook.yaml", ".lefthook.yml", ".githooks/pre-commit", ".githooks/pre-push",
                ".git-hooks/pre-commit", ".git-hooks/pre-push", ".simple-git-hooks.json")


# A sentence about force-pushes, releases or hotfixes says nothing of how everyday changes land
NOT_EVERYDAY = re.compile(r"(?i)\bforce|\brelease|\bhotfix|\btags?\b")


TOLD = {"please", "just", "always", "then", "simply", "and", "so", "you", "we", "i", "agents", "agent", "claude"}


LEAD_IN = re.compile(r"^\s*(?:[-*+]\s+|\d+\.\s+)?(?:\*\*|__)[^*_]+(?:\*\*|__)\s*[-:–—]*\s*")  # `**Skip PRs** - `


def _told(prefix: str) -> bool:
    """The words before the verb make it an instruction: none (`Commit directly to main`), or a few starting with
    a person or an adverb (`We push straight to main`), after any bolded lead-in (`**Skip the PR workflow** -`);
    never a description (`an MCP write pushes straight to ...`)."""
    words = re.findall(r"[A-Za-z']+", LEAD_IN.sub("", prefix))
    return not words or len(words) <= 4 and words[0].lower() in TOLD


# a condition before the instruction (`when the task is done, commit and merge directly to main`) keeps it one
CONDITION = {"when", "once", "after", "if", "whenever"}
BASE_VERB = re.compile(r"(?i)\b(?:commit|push|merge)\b[^.;:\n]{0,40}?\b(?:directly|straight)\b")


def _told_after_condition(sentence: str, start: int) -> bool:
    """`when <condition>, <verb in the base form> ... directly to main`: an instruction, not a description of what
    something does (`an MCP write pushes straight to ...`)."""
    words = re.findall(r"[A-Za-z']+", LEAD_IN.sub("", sentence[:start]))
    return bool(words) and words[0].lower() in CONDITION and len(words) <= 16 and bool(BASE_VERB.match(sentence, start))


# An instruction file that says the team works without pull requests or reviews
SOLO = re.compile(r"(?i)\b(?:there are|we have|we use|with|uses?) no (?:pull requests?|PRs|code reviews?|reviewers?)\b|"
                  r"\b(?:we|I) (?:do not|don['’]t) (?:use|open) (?:pull requests?|PRs)\b|"
                  r"\bsolo (?:project|developer|maintainer|repo(?:sitory)?)\b|"
                  r"\bskip (?:the )?(?:PR|pull[- ]request) (?:workflow|process|step|flow)s?\b|"
                  r"\bno (?:PRs|pull requests)\s*(?:[.;:,)!—–]|-\s|$)")


# A sentence about who may open pull requests limits outsiders; it says nothing of how
# the team itself lands changes
OUTSIDERS = re.compile(r"(?i)\b(?:external|community|outside|third[- ]party|forks?|contributors?|strangers|public)\b"
                       r"|\bfrom (?!the (?:team|maintainers)\b)\w+")


# an instruction to the agent to skip pull requests is the team's own way of working, whatever triggers CI has
SKIP_PRS = re.compile(r"(?i)\bskip (?:the )?(?:PR|pull[- ]request) (?:workflow|process|step|flow)s?\b|"
                      r"\b(?:do not|don['’]t|never) open (?:a |any )?(?:pull requests?|PRs?)\b")


def uses_prs(repo: Path, files: list[str], review_only: bool = False) -> str | None:
    """Evidence the team works through pull requests: a pull request template, a CODEOWNERS file, or a
    workflow on pull_request or merge_group that runs a lint, type check or test. What it is, else None. With
    review_only, only the two review artefacts count (a pull_request trigger alone does not contradict an instruction
    to skip pull requests)."""
    from slopdr.audit import CODEOWNERS
    from slopdr.vendor import PR_TEMPLATES
    if found := next((f for f in PR_TEMPLATES + CODEOWNERS if f in files), None):
        return found
    if review_only:
        return None
    for name, wf in workflows(repo, files):
        if {"pull_request", "merge_group"} & set(wf["triggers"]) and _tools(repo, files, wf["runs"]):
            return name
    return None


def no_prs_said(repo: Path, files: list[str]) -> tuple[str, str, str] | None:
    """The one reader of "the team takes no pull requests" in the team's instruction files (a template's or
    an example's are not the team's), shared by the review checks' team shape (audit.prs_disabled) and
    gate_after_merge so they never disagree: (file:line, branch) of a sentence saying there are no pull requests or
    reviews, a solo project, to skip the PR workflow, or to commit, push or merge directly or straight to the default
    branch; never a ban of it, nor one about force-pushes, releases or hotfixes. The branch is the one named, else
    "default branch"; the last item says what the file says. A sentence limiting who may open them
    (outsiders, the community) is none, and a "no pull requests" sentence loses to uses_prs evidence."""
    shipped, solo, skip = _shipped(), [], []
    for f in files:
        if not F.agent_instructions(f) or shipped & set(f.split("/")[:-1]):
            continue
        for n, line in F.rule_lines(F._read(repo, f).splitlines()):
            for sentence in F.SENTENCE.split(line):
                if (m := STRAIGHT.search(sentence)) and not re.search(F.NEG, sentence[:m.end()], re.IGNORECASE) \
                        and not NOT_EVERYDAY.search(sentence) \
                        and (_told(sentence[:m.start()]) or _told_after_condition(sentence, m.start())):
                    return f"{f}:{n}", m[1].strip("`"), f"tells agents to commit straight to {m[1].strip('`')}"
            if (m := SOLO.search(line)) and not re.search(F.NEG, LEAD_IN.sub("", line[:m.end()]), re.IGNORECASE) \
                    and not OUTSIDERS.search(line):
                (skip if SKIP_PRS.search(line) else solo).append(f"{f}:{n}")
    # A "no pull requests" sentence loses to a pull request template, a CODEOWNERS file or pull request checks
    if skip and uses_prs(repo, files, review_only=True) is None:
        return skip[0], "default branch", "tells agents to skip pull requests"
    if solo and uses_prs(repo, files) is None:
        return solo[0], "default branch", "says the team works without pull requests"
    return None


def _straight(repo: Path, files: list[str]) -> tuple[str, str] | None:
    """(file:line, branch) of an instruction file's sentence telling agents to commit, push or merge straight to the
    default branch; never a ban of it, nor a sentence about force-pushes, releases or hotfixes."""
    shipped = _shipped()
    for f in files:
        if not F.agent_instructions(f) or shipped & set(f.split("/")[:-1]):
            continue
        for n, line in F.rule_lines(F._read(repo, f).splitlines()):
            for sentence in F.SENTENCE.split(line):
                if (m := STRAIGHT.search(sentence)) and not re.search(F.NEG, sentence[:m.end()], re.IGNORECASE) \
                        and not NOT_EVERYDAY.search(sentence) and _told(sentence[:m.start()]):
                    return f"{f}:{n}", m[1].strip("`")
    return None


def straight_to_main(repo: Path, files: list[str]) -> str | None:
    """'<file>:<line> tells agents to commit straight to main' from an instruction file, never a ban of it."""
    got = _straight(repo, files)
    return f"{got[0]} tells agents to commit straight to {got[1]}" if got else None


def no_check_before(repo: Path, files: list[str]) -> list[dict]:
    """An instruction file says to commit, push or merge straight to the default branch and no pre-commit
    or pre-push hook config runs lint, type checks or tests: the pull request workflows never fire for this team and
    the push ones run after the code has landed. One finding naming the CI's gate commands for a pre-push hook; none
    without a GitHub workflow that runs one."""
    got = no_prs_said(repo, files)
    if got is None or _hooks_run_gates(repo, files):
        return []
    cmds = []
    for _, wf in workflows(repo, files):
        for cmd, _ in wf["runs"]:
            for seg in segments(cmd):
                if gate_tool(seg) and (seg := " ".join(seg.split())) not in cmds:
                    cmds.append(seg)
    if not cmds:
        return []
    where, branch, said = got
    branch = "the default branch" if branch.lower() == "default branch" else branch
    said = said.replace("default branch", "the default branch")
    shown = ", ".join(f"`{c}`" for c in cmds[:4]) + (f" and {len(cmds) - 4} more" if len(cmds) > 4 else "")
    return [{"kind": "gate_after_merge", "component": None, "components": [], "evidence": where, "no_prs": True,
             "text": f"nothing checks a change before it is on {branch}: {where} {said}, so workflows on pull "
                     f"requests never run for this team and those on push run after the code has landed, and no pre-commit or pre-push hook runs the checks; add a pre-push hook "
                     f"running {shown}",
             "headline": f"nothing checks a change before it is on {branch} (add a pre-push hook)"}]


def _hooks_run_gates(repo: Path, files: list[str]) -> bool:
    return any(f in files and TOOL_WORDS.search(F._read(repo, f)) for f in HOOK_CONFIGS) or (
        "package.json" in files and re.search(r'"(?:pre-commit|pre-push|husky|simple-git-hooks)"\s*:',
                                              F._read(repo, "package.json")) is not None)


def after_merge(repo: Path, files: list[str], earlier: list[dict]) -> list[dict]:
    """No workflow that lints, type-checks or tests runs on a pull request (or merge group): each runs on a push to
    named branches only, while some other workflow does run on pull requests (with none, findings._ci_triggers
    says it), and no pre-commit or pre-push hook config runs them. GitHub workflows only, every one read. earlier:
    the ci_triggers findings, which gain the instruction file's "commit straight to main" and stand for this one."""
    if variant := no_check_before(repo, files):
        return variant
    straight = straight_to_main(repo, files)
    said = [f for f in earlier if F.AFTER_MERGE in f["text"] or "no workflow runs on pull requests" in f["text"]]
    if said:
        if straight:
            for f in said:
                f["text"] += f"; {straight}"
        return []
    named = workflows(repo, files)
    if not named or CIRCLECI in files or other_ci(files) or not _github(named):
        return []
    gating, before = [], False
    for name, wf in named:
        lines = _block_style(F._read(repo, name).splitlines())
        push_only = F._push_only(lines, wf["triggers"])
        tools = _tools(repo, files, wf["runs"] + wf["conditional_runs"])
        if not push_only and gates(wf):
            if tools or _unread(repo, name, wf) or "workflow_call" in wf["triggers"]:
                return []  # something may gate a pull request
            before = True
        elif push_only and tools and not wf.get("tag_push"):  # a push of tags is a release, said elsewhere
            gating.append((name, sorted(tools)))
    if not gating or not before or _hooks_run_gates(repo, files):
        return []
    first = gating[0][0]
    tools = sorted({t for _, ts in gating for t in ts})
    shown = ", ".join(_wf_name(n) for n, _ in gating[:3]) + (f" and {len(gating) - 3} more" if len(gating) > 3 else "")
    n = len(gating)
    text = (f"checks run only after code is on main: {', '.join(tools[:4])} run{'s' * (len(tools) == 1)} in {shown}, "
            f"which run{'s' * (n == 1)} on a push to named branches only, never on a pull request, and no pre-commit "
            f"or pre-push hook runs them; add `pull_request:` to the triggers of {_wf_name(first)}")
    return [{"kind": "gate_after_merge", "component": None, "components": [],
             "evidence": f"{first}:{F._on_line(F._read(repo, first).splitlines())}",
             "text": text + (f"; {straight}" if straight else ""),
             "headline": "checks run only after code is on main"}]


# ------------------------------------------------------------------ G2.1b: only under a label or by hand

CHECK_NAME = re.compile(r"(?i)(?<![a-z])(?:tests?|lint\w*|checks?|ci|types?|typecheck|e2e|integration)(?![a-z])")
RELEASE_NAME = re.compile(r"(?i)release|publish|deploy|build|desktop|nightly|docker|image")
LABEL_IF = re.compile(r"github\.event\.(?:pull_request\.)?labels?\b|github\.event\.label\.name")
# an alternative that holds on no pull request event: a push, schedule or manual run (after the merge, or by hand)
NOT_PR = re.compile(r"""^\s*\(?\s*github\.event_name\s*(?:==\s*['"](?:push|schedule|workflow_dispatch|merge_group|"""
                    r"""release|workflow_run)['"]|!=\s*['"]pull_request(?:_target)?['"])\s*\)?\s*$""")


def _needs(expr: str, rx: re.Pattern) -> bool:
    """On a pull request the expression holds only when rx's term does: every `||` alternative either needs it (one
    of its `&&` terms is it, or a parenthesized part that needs it) or holds on no pull request event (NOT_PR), and
    one alternative names it. A negated term (`!contains(...)`) needs nothing."""
    from slopdr.adapters import _top_split
    expr = re.sub(r"^\s*['\"]?\s*\$\{\{|\}\}\s*['\"]?\s*$", "", expr.strip()).strip()

    def term(t: str) -> bool:
        t = t.strip()
        if t.startswith("(") and t.endswith(")"):
            return _needs(t[1:-1], rx)
        return bool(rx.search(t)) and not t.startswith("!")
    alts = _top_split(expr, "||")
    return any(rx.search(a) for a in alts) and all(
        NOT_PR.match(a) or any(term(p) for p in _top_split(a, "&&")) for a in alts)


def _job_if(job: list[str]) -> tuple[str, int] | None:
    """A job's own `if:` (its continuation lines too) and its offset in the job's lines."""
    inner = [line for line in job[1:] if line.strip() and not line.lstrip().startswith("#")]
    if not inner:
        return None
    col = _indent(inner[0])
    for i, line in enumerate(job[1:], 1):
        if _indent(line) == col and (m := re.match(r"\s*if:\s*(.*)", line)):
            more = [x.strip() for x in job[i + 1:] if x.strip() and _indent(x) > col]
            return " ".join([m[1], *more[:5]]) if not m[1].strip() or m[1].strip()[0] in "|>" else m[1], i
    return None


def _job_commands(job: list[str], col: int) -> list[str]:
    """The commands a job's steps run, read as a one-job workflow without its `if:`."""
    body = [line for line in job if not (_indent(line) == col and re.match(r"\s*if:", line))]
    return parse_workflow("on: [push]\njobs:\n" + "\n".join(body))["commands"]


def conditional_gates(repo: Path, files: list[str]) -> list[dict]:
    """A lint, type-check or test tool that runs only in a job whose `if:` needs a pull request label or a manual
    start, or only in a workflow started by hand (workflow_dispatch only), and in no unconditional job of a workflow
    that gates changes. One finding naming each."""
    named = workflows(repo, files)
    if not named or not _github(named):
        return []
    always = set().union(*(_tools(repo, files, wf["runs"]) for _, wf in named if gates(wf)))
    if any(_unread(repo, n, wf) for n, wf in named if gates(wf)):
        return []  # an unread gate may run the same tool on every pull request
    hits = []  # (tool, where, why, evidence)
    for name, wf in named:
        raw = F._read(repo, name).splitlines()
        lines = _block_style(raw)
        triggers = wf["triggers"]
        if triggers and set(triggers) == {"workflow_dispatch"}:
            # a release or build run by hand tests on the way (a desktop build's vitest): only one named as a check
            title = re.search(r"(?m)^name:\s*(.+)$", "\n".join(raw))
            said = posixpath.basename(name) + " " + (title[1] if title else "")
            if not CHECK_NAME.search(said) or RELEASE_NAME.search(
                    posixpath.basename(name) + " " + (title[1] if title else "")):
                continue
            for t in sorted(_tools(repo, files, wf["runs"] + wf["conditional_runs"]) - always):
                hits.append((t, _wf_name(name), "only when started by hand", f"{name}:{F._on_line(raw)}"))
            continue
        if not any(t in triggers for t in F.PR_EVENTS):
            continue
        for job in _entries(_key_body(lines, "jobs")):
            got = _job_if(job)
            if got is None or not _needs(got[0], LABEL_IF):  # a scheduled or manual job is by design
                continue
            col = _indent(job[got[1]])
            cmds = _job_commands(job, col)
            tools = {t for cmd, _ in follow_scripts(repo, [(c, None) for c in cmds], files=files)
                     if (t := gate_tool(cmd))} - always
            jname = job[0].strip().rstrip(":")
            line = next((i for i, x in enumerate(raw, 1) if x.strip() == job[got[1]].strip()), 1)
            from slopdr.bite_rank import (
                deliberate,  # the reader the hunt shares
            )
            if deliberate("\n".join(raw), line):
                continue
            why = "only with a pull request label"
            hits += [(t, f"{_wf_name(name)} job `{jname}`", why, f"{name}:{line}") for t in sorted(tools)]
    if not hits:
        return []
    shown = "; ".join(f"{t} in {where} ({why})" for t, where, why, _ in hits[:4]) + (
        f" and {len(hits) - 4} more" if len(hits) > 4 else "")
    n = len(hits)
    return [{"kind": "gate_conditional", "component": None, "components": [], "evidence": hits[0][3],
             "text": f"{n} check{'s' * (n != 1)} run only under a label or by hand, never on every pull request: "
                     f"{shown}; a change without the label merges unchecked: drop the condition or run "
                     f"{'it' if n == 1 else 'them'} in a job every pull request triggers",
             "headline": f"{hits[0][0]} runs only {hits[0][2].removeprefix('only ')}, not on every pull request"}]


# ------------------------------------------------------------------ G2.1c: a recorded pass; G2.1d: runs no test

RECORDED = re.compile(r"""\$\(\s*cat\s+['"]?([\w./-]+)['"]?\s*\)['"]?\s*!?==?\s*['"]?[\w.-]+"""
                      r"""|(?:^|\s)(?:sha\d*sum|shasum|md5sum)\s+(?:-a\s+\d+\s+)?(?:-c|--check)\s+['"]?([\w./-]+)""")
TEST_RUN = re.compile(r"(?<![\w-])(?:pytest|jest|vitest|mocha|tox|nox|playwright|cypress|phpunit|rspec|ctest|ava)"
                      r"(?![\w-])|\b(?:go|cargo|npm|pnpm|yarn|bun|deno|dotnet|mix|swift|gradle|gradlew|mvn|make|just)"
                      r"\b[^\n]*\btest")
NO_TOOL = {"echo", "printf", "grep", "egrep", "fgrep", "test", "[", "[[", "ls", "cat", "cd", "true", "mkdir", "touch",
           "head", "tail", "wc", "sort", "export", "set", "exit", "pwd", "date", "env", "printenv", "]"}
TEST_NAME = re.compile(r"(?i)(?<![a-z])(?:tests?|smoke|e2e|integration)(?![a-z])")
# A workflow that cancels runs, or reports a required check for changes the real test workflows skip, is named
# for the tests it stands beside and is meant to run none (a "Cancel PR Tests on Close", a "PR Test Finish")
STAND_IN = re.compile(r"(?i)(?<![a-z])(?:cancel\w*|finish|placeholder|no-?op|skip(?:ped)?|stub)(?![a-z])")
STAND_IN_TRIGGER = re.compile(r"(?m)^\s+paths-ignore:|^\s+types:\s*\[\s*closed\s*\]")
SETUP_ACTION = re.compile(r"actions/(?:checkout|cache|upload-artifact|download-artifact|setup-[\w-]+)@")


def recorded_or_empty(repo: Path, files: list[str]) -> list[dict]:
    """G2.1c: a gating workflow that compares a committed file's content to a fixed value (`test "$(cat
    .test-status)" = PASS`, `sha256sum -c results.sha256`) and runs no test. G2.1d: a workflow named like a test or
    smoke run whose every step is echo, grep, test -f and the like, with no action beyond checkout and setup."""
    listed = set(files)
    out = []
    for name, wf in workflows(repo, files):
        if not name.startswith(".github/workflows/") or not gates(wf) or wf["calls"] or wf["conditional_calls"]:
            continue
        raw = F._read(repo, name)
        cmds = [c for c, _ in follow_scripts(repo, wf["runs"] + wf["conditional_runs"], files=files)
                if not F.ACTION_REF.fullmatch(c)]  # a step's `uses:`: the actions are judged from the text below
        if any(TEST_RUN.search(c) for c in cmds):
            continue
        for c in cmds:
            m = RECORDED.search(c)
            if m and (m[1] or m[2]) in listed:
                line = next((i for i, x in enumerate(raw.splitlines(), 1) if (m[1] or m[2]) in x), 1)
                out.append({"kind": "gate_recorded", "component": None, "components": [], "evidence": f"{name}:{line}",
                            "text": f"{_wf_name(name)} passes on a committed value, not a run: it compares "
                                    f"{m[1] or m[2]} to an expected value and runs no test (1 step); run the "
                                    f"suite in the workflow instead",
                            "headline": f"{_wf_name(name)} checks a committed value and runs no test"})
                break
        else:
            title = re.search(r"(?m)^name:\s*['\"]?(.+?)['\"]?\s*$", raw)
            uses = re.findall(r"(?m)^\s*(?:-\s+)?uses:\s*['\"]?(\S+?)['\"]?\s*$", raw)
            words = [w for c in cmds for seg in segments(c) if (w := seg.split()[:1])]
            label = posixpath.basename(name) + " " + (title[1] if title else "")
            if (cmds and TEST_NAME.search(label) and not STAND_IN.search(label) and not STAND_IN_TRIGGER.search(raw)
                    and all(SETUP_ACTION.match(u) for u in uses) and all(w[0] in NO_TOOL for w in words)):
                line = next((i for i, x in enumerate(raw.splitlines(), 1) if re.match(r"\s*(?:-\s+)?run:", x)), 1)
                n = len(cmds)
                out.append({"kind": "gate_no_test", "component": None, "components": [], "evidence": f"{name}:{line}",
                            "text": f"{_wf_name(name)} is named as a test run but runs no test: its {n} "
                                    f"command{'s' * (n != 1)} only echo, grep or test for files; run the test suite "
                                    f"in it, or rename it",
                            "headline": f"{_wf_name(name)} runs no test"})
    return out[:2]


# ------------------------------------------------------------------ unpinned tools in gates

PIN_TOOLS = {"ruff", "mypy", "pyright", "basedpyright", "ty", "pytest", "flake8", "pylint", "pyrefly", "eslint",
             "oxlint", "biome", "@biomejs/biome", "tsc", "typescript", "vitest", "jest", "mocha", "vue-tsc",
             "svelte-check", "stylelint", "markdownlint-cli", "markdownlint-cli2", "golangci-lint", "staticcheck",
             "tox", "nox", "pre-commit", "prek"}
FETCHERS = re.compile(r"^(uvx|uv\s+tool\s+run|pipx\s+run|pnpm\s+dlx|pnpx|yarn\s+dlx|npx|bunx)\s+(.*)$")
LOCAL_FIRST = ("npx", "bunx")  # they run the installed binary when the package is a dependency
GO_LATEST = re.compile(r"\bgo\s+(?:install|run)\s+(\S*?(golangci-lint|staticcheck|gofumpt|revive|goimports)\S*)@latest")
AT_LATEST = re.compile(r"(?<![\w-])((?:@[\w-]+/)?[\w.-]+)@latest\b")
IMAGE = re.compile(r"^\s*(?:-\s+)?(?:image:|container:|uses:\s*['\"]?docker://)\s*['\"]?([\w./:-]+?)['\"]?\s*$")
SECRET = re.compile(r"\$\{\{\s*secrets\.(?!GITHUB_TOKEN\b)\w+")


def _js_deps(repo: Path, files: list[str]) -> set[str]:
    out = set()
    for f in files:
        if posixpath.basename(f) == "package.json" and "node_modules/" not in f:
            try:
                data = json.loads(F._read(repo, f) or "{}")
            except ValueError:
                continue
            for key in F.DEP_KEYS if isinstance(data, dict) else ():
                if isinstance(data.get(key), dict):
                    out |= set(data[key])
    return out


def _fetched(seg: str, deps) -> str | None:
    """`uvx ruff` -> 'ruff'; None when the tool is pinned (`ruff@0.6.9`, `--from ruff==0.6.9`), no gate tool, or
    npx/bunx run a package the repo depends on."""
    m = FETCHERS.match(seg.strip())
    if not m:
        return None
    lead, words = " ".join(m[1].split()), m[2].split()
    pinned = any(re.search(r"(?:==|@)\d", w) for w in words[:4])
    while words and words[0].startswith("-"):
        flag = words.pop(0)
        if flag in ("--from", "-p", "--package", "--with", "--python") and words:
            words.pop(0)
    if not words:
        return None
    name = words[0]
    if name.endswith("@latest"):
        return f"{lead} {name}" if name.removesuffix("@latest") in PIN_TOOLS else None
    base = re.sub(r"(?<=.)@.*$", "", name)
    if base not in PIN_TOOLS or pinned or re.search(r"(?<=.)@", name):
        return None
    if lead in LOCAL_FIRST and ({base, "typescript" if base == "tsc" else base} & deps()):
        return None
    return f"{lead} {base}"


def _plugins(repo: Path, files: list[str]) -> list[tuple[str, str]]:
    """Marketplaces .claude/settings.json adds from a repository or URL with no ref: whatever its default branch
    holds next is what an agent loads."""
    path = ".claude/settings.json"
    if path not in files:
        return []
    try:
        data = jsonc.loads(F._read(repo, path))
    except ValueError:
        return []
    out = []
    for name, entry in (data.get("extraKnownMarketplaces") or {}).items() if isinstance(data, dict) else ():
        src = entry.get("source") if isinstance(entry, dict) else None
        if isinstance(src, dict) and (src.get("repo") or src.get("url")) and not any(
                src.get(k) for k in ("ref", "sha", "commit", "tag")) and not re.search(r"[#@]", str(src.get("url"))):
            line = next((i for i, x in enumerate(F._read(repo, path).splitlines(), 1) if f'"{name}"' in x), 1)
            out.append((f"plugin marketplace `{name}` (no ref)", f"{path}:{line}"))
    return out


def unpinned(repo: Path, files: list[str], earlier: list[dict]) -> list[dict]:
    """One finding listing each gate tool CI fetches at whatever version is newest (`uvx ruff`, `npx eslint`
    with no eslint dependency, `@latest`, golangci-lint-action `version: latest`), each container image by tag in a
    workflow that holds secrets, and each agent plugin marketplace with no ref. Actions pinned by tag are not named.
    earlier: findings._unpinned_linter's golangci-lint finding, which this one extends."""
    read: list[set[str]] = []

    def deps() -> set[str]:  # the package.json files are read only when an npx or bunx run is seen
        if not read:
            read.append(_js_deps(repo, files))
        return read[0]
    items: list[tuple[str, str]] = []
    for name, lines, runs in F._workflows(repo, files):
        secret = SECRET.search("\n".join(lines))
        for i, line in enumerate(lines, 1):
            for seg in segments(line.split("run:", 1)[1]) if re.match(r"\s*(?:-\s+)?run:", line) else [line]:
                if got := _fetched(seg, deps) or ((m := GO_LATEST.search(seg)) and f"{m[2]}@latest"):
                    items.append((f"`{got}`", f"{name}:{i}"))
                elif (m := AT_LATEST.search(seg)) and re.sub(r"^@[\w-]+/", "", m[1]) in PIN_TOOLS | {"biome"}:
                    items.append((f"`{m[0]}`", f"{name}:{i}"))
            # a job's container or a docker:// step (never a service's image) by tag, where secrets are in reach
            # ponytail: a moving tag only (none, `latest`, a word such as `stable`); a version tag is taken as a pin
            if secret and (m := IMAGE.match(line)) and "$" not in m[1] and "@sha256:" not in line and (
                    "docker://" in line or _container_image(lines, i - 1)) and not re.search(
                    r":[^/]*\d", m[1]) and not any(m[1] in label for label, _ in items):
                items.append((f"image `{m[1]}` by a moving tag in a workflow with secrets", f"{name}:{i}"))
        for cmd, _ in runs:  # what the steps' scripts and package scripts run
            for seg in segments(cmd):
                if (got := _fetched(seg, deps)) and not any(got in label for label, _ in items):
                    items.append((f"`{got}`", f"{name} (through a script)"))
    items += [("golangci-lint `version: latest`", f["evidence"]) for f in earlier]
    items += _plugins(repo, files)
    seen: dict[str, tuple[str, str]] = {}
    for label, where in items:
        seen.setdefault(label, (label, where))
    items = list(seen.values())
    if not items or (len(items) == len(earlier) and not _plugins(repo, files)):
        return earlier
    n = len(items)
    shown = ", ".join(f"{label} ({where})" for label, where in items[:5]) + (f" and {n - 5} more" if n > 5 else "")
    return [{"kind": "unpinned_linter", "component": None, "components": [], "evidence": items[0][1].split(" ")[0],
             "text": f"{n} gate tool{'s' * (n != 1)}, image{'s' * (n != 1)} or plugin source{'s' * (n != 1)} "
                     f"run unpinned: {shown}: a new "
                     f"release can change what CI or an agent runs, and fail or pass a pull request, with no change "
                     f"in the "
                     f"repo; pin each to the version the lockfile or dev dependencies hold (`uvx ruff@<version>`, an "
                     f"`@<version>`, a ref, an image digest)",
             "headline": f"{n} gate tool{'s' * (n != 1)} run unpinned in CI ({items[0][0]})"}]


def _container_image(lines: list[str], i: int) -> bool:
    """A job's container: an `image:` line under a `container:` key (not a service's), or a `container: <image>`
    line that is no action input (`with:`) or variable (`env:`)."""
    col = _indent(lines[i])
    parent = next((lines[j] for j in range(i - 1, -1, -1) if lines[j].strip() and _indent(lines[j]) < col), "")
    if re.match(r"\s*(?:-\s+)?image:", lines[i]):
        return bool(re.match(r"\s*container:\s*$", parent))
    return not re.match(r"\s*(?:-\s+)?(?:with|env|inputs|outputs):", parent)


# ------------------------------------------------------------------ configured tools no CI step runs

GRADLE_CHECK = re.compile(r"(?<![\w-])(?:\./)?gradlew?(?:\.bat)?\b[^\n]*?(?<![\w:-])(?:[\w:-]*:)?"
                          r"(?:check|build|detekt\w*)"
                          r"(?![\w-])")


def configs_not_run(repo: Path, files: list[str], comps: dict, result: dict) -> list[tuple]:
    """findings._configs_not_run's items for two linters it does not know: a detekt config with a baseline, which
    no CI step runs (`detekt`, or a gradle check or build, which runs it), and a .swiftlint.yml that no CI step runs
    (nor an Xcode build phase, a SwiftPM plugin or a Fastfile). Judged on the configured tool, whatever the
    component's declared linter is; never where the credited linter already is that tool."""
    configs = [f for f in files if posixpath.basename(f) in ("detekt.yml", "detekt.yaml", ".swiftlint.yml")
               and not f.startswith(".slop-dr/")]
    if not configs:
        return []
    runs, text, _ = F._ci_commands(repo, files)
    every = "\n".join(c for c, _ in runs) + "\n" + text
    credited = " ".join(k["detail"] or "" for c in result["components"] for k in c["checks"]
                        if k["id"] == "l2.linter_configured" and k["result"] == "pass"
                        and "(declared)" not in (k["detail"] or "")[:20])  # a declaration names no tool
    items = []
    for f in configs:
        tool = "swiftlint" if f.endswith(".swiftlint.yml") else "detekt"
        comp = F.config.component_for(f, list(comps.values()))
        if comp is None or re.search(rf"(?<![\w-]){tool}(?![\w-])", credited) or F._tool_runs(
                tool, ".", runs, text, None):
            continue
        if tool == "detekt":
            baseline = [b for b in files if re.search(r"baseline[^/]*\.xml$", b)
                        and "<SmellBaseline" in F._read(repo, b)]
            if not baseline or GRADLE_CHECK.search(every):
                continue
            what = f"detekt is configured ({f}, baseline {baseline[0]})"
        else:
            if any((f2.endswith((".pbxproj", "Package.swift", "Fastfile")) and "swiftlint" in F._read(repo, f2).lower())
                   for f2 in files):
                continue  # a build phase or plugin runs it with the build
            what = f"swiftlint is configured ({f})"
        items.append((comp["name"], f"{what} but no CI workflow runs it", f"{tool} configured but not run in CI", f))
    return items


# ------------------------------------------------------------------ test files CI never reaches

def partly_run(files: list[str], comp: dict, tests: list[str]) -> str | None:
    """'N of M test files run in CI (<workflow>, path-filtered); not reached: a/, b/' when a path-filtered workflow's
    pytest runs some of the component's test files although l3.verify_in_ci fails (test_gate credits a part of the
    suite only from a workflow that runs on every change): never "no CI workflow runs them" then."""
    repo = _repo_of(files)
    if repo is None:
        return None
    owned = owned_files(files, comp)
    reached: set[str] = set()
    where = None
    for wf, cmd, cwd in ci_runs(repo, files, comp, owned):
        if runs_token(cmd, "pytest") and _selects_unread(cmd):
            return None  # the count cannot follow the selection
        if runs_token(cmd, "pytest") and (got := _pytest_reached(cmd, cwd, owned, files)):
            reached |= got & set(tests)
            where = where or wf
    if not reached:
        return None
    return (f"{len(reached)} of {len(tests)} test files run in CI ({where}, a path-filtered workflow); not reached: "
            f"{_dirs([t for t in tests if t not in reached])}")


def _dirs(paths: list[str]) -> str:
    counts: dict[str, int] = {}
    for p in paths:
        d = posixpath.dirname(p) or "."
        counts[d] = counts.get(d, 0) + 1
    shown = [f"{d}/ ({n})" for d, n in sorted(counts.items(), key=lambda x: -x[1])]
    return ", ".join(shown[:3]) + (f" and {len(shown) - 3} more" if len(shown) > 3 else "")


def unreached_tests(repo: Path, files: list[str], comps: dict, result: dict) -> list[dict]:
    """A component whose CI pytest runs name paths that leave out some of its test files (l3.verify_in_ci passes
    with "N of M test files"), or whose tests sit outside the testpaths of the only pytest run that could reach them
    (audit.OUTSIDE_TESTPATHS): one finding each, with counts and the folders not reached."""
    from slopdr.audit import OUTSIDE_TESTPATHS
    out = []
    head = OUTSIDE_TESTPATHS.split("(")[0]
    for c in result["components"]:
        k = next((k for k in c["checks"] if k["id"] == "l3.verify_in_ci"), None)
        comp = comps.get(c["name"])
        if comp is None or k is None:
            continue
        owned = owned_files(files, comp)
        tests = [f for f in owned if PY_TEST_FILE.search(f) and holds_test(repo, f)]
        detail = k["detail"] or ""
        if k["result"] == "unknown" and detail.startswith(head):
            where = detail.rsplit("(", 1)[-1].split(")")[0]
            out.append({"kind": "tests_unreached", "component": c["name"], "components": [c["name"]],
                        "evidence": tests[0] if tests else where.split(":")[0],
                        "text": f"{c['name']}: none of its {len(tests)} test files is under the testpaths of the CI "
                                f"pytest run that could reach them ({where}): CI collects other tests; add their "
                                f"folder to testpaths or run pytest on it in CI",
                        "headline": f"{c['name']}: 0 of {len(tests)} test files run in CI (outside testpaths)"})
        elif k["result"] == "pass" and (m := re.search(r"(\d+) of (\d+) test files", detail)):
            ran, total = int(m[1]), int(m[2])
            reached: set[str] = set()
            pytests = [(wf, cmd, cwd) for wf, cmd, cwd in ci_runs(repo, files, comp, owned) if runs_token(cmd, "pytest")]
            if any(_selects_unread(cmd) for _, cmd, _ in pytests):
                continue  # a marker, keyword, plugin or matrix selection the count cannot follow
            for _, cmd, cwd in pytests:
                if (got := _pytest_reached(cmd, cwd, owned, files)) is not None:
                    reached |= got
            missed = [t for t in tests if t not in reached]
            if not missed:
                continue
            # The remedy names the command to add, over the folders it would reach
            roots = sorted({"/".join(t.split("/")[:2]) if t.count("/") >= 2 else posixpath.dirname(t) or t
                            for t in missed})
            add = " ".join(roots[:4]) + (" ..." if len(roots) > 4 else "")
            wf, cmd, _ = pytests[0] if pytests else ("CI", "pytest", None)
            shown = next((" ".join(v) for seg in segments(cmd) if (v := tool_at(seg, "pytest"))), "pytest")
            out.append({"kind": "tests_unreached", "component": c["name"], "components": [c["name"]],
                        "evidence": missed[0],
                        "text": f"{c['name']}: {ran} of {total} test files run in CI; not reached: {_dirs(missed)}: "
                                f"CI runs only `{shown[:80]}` ({wf}); add a CI step running `pytest {add}`",
                        "headline": f"{c['name']}: {ran} of {total} test files run in CI"})
    return out


def outside_testpaths_part(repo: Path, files: list[str], comps: dict, result: dict) -> list[dict]:
    """A test folder outside the testpaths of every CI pytest run, while CI runs the component's other tests (its
    l3.verify_in_ci passes) and no CI command names that folder: one finding per component, citing the testpaths
    line. Said only when every pytest run is read: a bare run in its ini file's directory (testpaths, no glob) or a
    run naming paths; never with a selection, a config or rootdir flag, or a `$` in it."""
    from slopdr.adapters import _under, pytest_testpaths
    from slopdr.audit import DRAFT_SKIP_DIRS
    listed = frozenset(files)
    out = []
    for c in result["components"]:
        k = next((k for k in c["checks"] if k["id"] == "l3.verify_in_ci"), None)
        comp = comps.get(c["name"])
        if comp is None or k is None or k["result"] != "pass" or re.search(r"\d+ of \d+ test files", k["detail"] or "") \
                or any(re.search(r"(?i)pytest|\btests?\b|\b[nt]ox\b", u["command"]) for u in c.get("unread_ci", [])):
            continue  # a CI command the audit cannot read, whose words name tests, may run that folder
        owned = owned_files(files, comp)
        tests = [f for f in owned if PY_TEST_FILE.search(f) and not DRAFT_SKIP_DIRS & set(f.split("/")[:-1])
                 and holds_test(repo, f)]
        raw = [(cmd, cwd) for _, cmd, cwd in ci_runs(repo, files, comp, owned)]
        runs = follow_scripts(repo, raw, files=files)
        reached, ini, read = set(), None, True
        for cmd, cwd in runs:
            for seg in segments(cmd):
                if (view := tool_at(seg, "pytest")) is None:
                    continue
                d = posixpath.normpath(cwd or ".")
                if _selects_unread(seg) or "$" in d or any(w.split("=")[0] in ("-c", "--config-file", "--rootdir",
                                                                            "--pyargs", "--inifile") for w in view[1:]):
                    read = False
                    continue
                if (got := _pytest_reached(" ".join(view), cwd, owned, files)) is not None:
                    reached |= got
                    continue
                here = pytest_testpaths(repo, listed, d)
                if here is None or here[1] is None:
                    reached |= {t for t in tests if d == "." or _under(t, d)}  # collects everything below d
                elif (posixpath.dirname(here[0]) or ".") != d or any(re.search(r"[*?\[$]", t) for t in here[1]):
                    read = False
                else:
                    ini = ini or here
                    reached |= {t for t in tests if any(_under(t, posixpath.normpath(posixpath.join(d, r)))
                                                        for r in here[1])}
        if not read or ini is None or not reached:
            continue
        words = " ".join(cmd for cmd, _ in raw + runs)
        missed = [t for t in tests if t not in reached and not re.search(
            rf"(?<![\w./-])(?:\./)?{re.escape(posixpath.dirname(t))}(?![\w-])", words)]
        if not missed:
            continue
        text = F._read(repo, ini[0])
        line = next((i for i, row in enumerate(text.splitlines(), 1) if re.match(r"\s*testpaths\b", row)), 1)
        n, total = len(missed), len(tests)
        out.append({"kind": "tests_unreached", "component": c["name"], "components": [c["name"]],
                    "evidence": f"{ini[0]}:{line}",
                    "text": f"{c['name']}: {total - n} of {total} test files run in CI; not reached: {_dirs(missed)}, "
                            f"outside the testpaths ({', '.join(ini[1])}) of CI's pytest run, and no CI command names "
                            f"that folder: add it to testpaths or run pytest on it in CI",
                    "headline": f"{c['name']}: {total - n} of {total} test files run in CI"})
    return out


def _selects_unread(cmd: str) -> bool:
    """A pytest run whose selection the audit does not follow: a marker or keyword expression, a plugin that may
    select (`-p x`, not `-p no:x`), a deselect, or an expression or variable in its words (a matrix entry)."""
    for seg in segments(cmd):
        if (view := tool_at(seg, "pytest")) is None:
            continue
        words = view[1:]
        for i, w in enumerate(words):
            flag, _, val = w.partition("=")
            nxt = val or (words[i + 1] if i + 1 < len(words) else "")
            if "$" in w or flag in ("-m", "-k", "--deselect") or flag.startswith(("-m", "-k")) and len(flag) > 2 \
                    and not flag.startswith("--") or flag in ("-p", "--plugin") and not nxt.startswith("no:"):
                return True
    return False


# ------------------------------------------------------------------ the agent harness

AGENT_NAMES = ("CLAUDE.md", "AGENTS.md", "GEMINI.md", ".cursorrules", ".windsurfrules",
               ".github/copilot-instructions.md")
STATED = re.compile(r"(?<![\w@/.-])([A-Za-z][\w.-]*[A-Za-z0-9])\s+(?:v(\d+)(?:\.\d+)*|(\d+)\.x)(?![\w.])")
# a ban of a command line: a program and at least one argument in a code span (`any`, `getattr` are no command)
BANNED_COMMAND = re.compile(r"\b(?:never|do not|don['’]t)\s+(?:run|execute|pipe\s+[^`]{0,30}?\s+(?:in)?to)"
                            r"\s+`([a-z][\w.-]*\s+[^`]{1,60})`", re.IGNORECASE)


def _shipped() -> set[str]:
    """Folders of instruction files the repo ships for others (a template, an example), not its own."""
    from slopdr.audit import DRAFT_EXAMPLE_DIRS, DRAFT_SKIP_DIRS
    return (DRAFT_SKIP_DIRS - {"docs"}) | DRAFT_EXAMPLE_DIRS | {"template", "templates", "scaffold", "fixture",
                                                                 "outputs"}


def _git(repo: Path, *args: str) -> list[str] | None:
    try:
        got = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return got.stdout.splitlines() if got.returncode in (0, 1) else None


def _major(spec: str) -> int | None:
    """The major version a manifest's specifier pins or starts at (`^19.0.0`, `>=2,<3`, `~=2.1`, `19.x`)."""
    m = re.match(r"\s*(?:[\^~]|>=|==|~=|=)?\s*v?(\d+)(?:[.\s,]|$)", spec)
    return int(m[1]) if m and not re.search(r"\|\||\s-\s", spec) else None


def _manifest_majors(repo: Path, files: list[str]) -> dict[str, set[int]]:
    """Dependency name (lowercase) -> the majors package.json and pyproject.toml files ask for."""
    out: dict[str, set[int]] = {}
    for f in files:
        base = posixpath.basename(f)
        if "node_modules/" in f or base not in ("package.json", "pyproject.toml"):
            continue
        pairs: list[tuple[str, str]] = []
        if base == "package.json":
            try:
                data = json.loads(F._read(repo, f) or "{}")
            except ValueError:
                continue
            pairs = [(n, v) for k in (F.DEP_KEYS if isinstance(data, dict) else ())
                     if isinstance(data.get(k), dict) for n, v in data[k].items()
                     if isinstance(v, str)]
        else:
            data = F._read_toml(repo / f)
            reqs = list((data.get("project") or {}).get("dependencies") or [])
            for group in ((data.get("project") or {}).get("optional-dependencies") or {}).values():
                reqs += group
            for r in reqs:
                if isinstance(r, str) and (m := re.match(r"\s*([A-Za-z][\w.-]*)(?:\[[^]]*\])?\s*([^;]*)", r)):
                    pairs.append((m[1], m[2]))
            poetry = ((data.get("tool") or {}).get("poetry") or {}).get("dependencies") or {}
            pairs += [(n, v) for n, v in poetry.items() if isinstance(v, str)]
        for name, spec in pairs:
            if (major := _major(spec)) is not None:
                out.setdefault(name.lower(), set()).add(major)
    return out


def _settings_cover(repo: Path, files: list[str], command: str) -> bool | None:
    """Whether .claude/settings.json denies the command or has a PreToolUse hook (which may block it); None when
    there is no readable settings file."""
    path = ".claude/settings.json"
    if path not in files:
        return False
    try:
        data = jsonc.loads(F._read(repo, path))
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    if (data.get("hooks") or {}).get("PreToolUse"):
        return True
    deny = [d for d in ((data.get("permissions") or {}).get("deny") or []) if isinstance(d, str)]
    head = " ".join(command.split()[:2])
    return any(re.match(r"Bash\((.*)\)$", d) and (head.startswith(re.match(r"Bash\((.*)\)$", d)[1].split(":")[0]
                                                                .rstrip("* ")) or re.match(r"Bash\((.*)\)$", d)[1]
                                                  .split(":")[0].rstrip("* ") == "") for d in deny)


def _commented_ignore(repo: Path, src: str) -> bool:
    """The ignore line (`.gitignore:12`, as check-ignore -v names it) sits in a block of lines
    with a comment: the team ignores the file on purpose and says so."""
    path, _, line = src.rpartition(":")
    if not line.isdigit() or not path or path.startswith(("/", "..")):
        return False
    lines = F._read(repo, path).splitlines()
    i = int(line) - 1
    while 0 <= i < len(lines) and lines[i].strip():
        if lines[i].lstrip().startswith("#"):
            return True
        i -= 1
    return False


def harness(repo: Path, files: list[str]) -> list[dict]:
    """An agent instruction file that is gitignored or untracked while another is tracked; a dependency
    version an instruction file states (`name vN`, `name N.x`) that the manifests' entry of that name contradicts;
    and prose bans of a command (never run `x`) that .claude/settings.json neither denies nor hooks."""
    out = []
    tracked = set(_git(repo, "ls-files") or [])
    shipped = _shipped()
    agents = [f for f in files if F.agent_instructions(f) and not shipped & set(f.split("/")[:-1])]
    mains = [a for a in (*AGENT_NAMES, ".claude/CLAUDE.md") if a in tracked]  # never a lone .cursor/rules file
    if mains:
        missing = []
        for name in ("CLAUDE.md", "AGENTS.md"):  # another tool's file is often ignored on purpose
            if name in tracked or name == "CLAUDE.md" and ".claude/CLAUDE.md" in tracked:
                continue
            if name in files:
                missing.append((name, "untracked", name))
            elif got := _git(repo, "check-ignore", "--no-index", "-v", "--", name):
                src = got[0].split("\t")[0].rsplit(":", 1)[0] if got else ""
                if not _commented_ignore(repo, src):
                    missing.append((name, "gitignored", src or ".gitignore"))
        if missing:
            n = len(missing)
            other = mains[0]
            shown = ", ".join(f"{name} ({how})" for name, how, _ in missing)
            it = "them" if n != 1 else "it"
            # Claude Code reads CLAUDE.md, not AGENTS.md: an ignored CLAUDE.md leaves Claude with no instructions
            remedy = ("Claude Code does not read AGENTS.md, so Claude agents here get none of it: commit a CLAUDE.md "
                      "holding `@AGENTS.md` and keep personal notes in CLAUDE.local.md"
                      if missing[0][0] == "CLAUDE.md" and other == "AGENTS.md"
                      else f"agents in other clones never read {it}: commit {it} (or fold {it} into {other}) and "
                           f"drop the ignore rule")
            out.append({"kind": "agent_harness", "component": None, "components": [], "evidence": missing[0][2],
                        "text": f"{n} agent instruction file{'s are' if n != 1 else ' is'} not in the repo while "
                                f"{other} is: {shown}; {remedy}",
                        "headline": f"{missing[0][0]} is {missing[0][1]} while {other} is tracked",
                        "informational": True})  # often a choice; group 5
    majors = _manifest_majors(repo, files) if agents else {}
    drift = []
    for doc in agents:
        for n, line in F.rule_lines(F._read(repo, doc).splitlines()):
            for m in STATED.finditer(line):
                name, said = m[1].lower(), int(m[2] or m[3])
                got = majors.get(name)
                if got and said not in got and not F.MINIMUM.search(line[:m.start()]) \
                        and not F.OR_LATER.search(line[m.end():]):
                    drift.append((f"{m[0]} (manifest: {name} {'/'.join(str(v) for v in sorted(got))})", f"{doc}:{n}"))
    if drift:
        n = len(drift)
        out.append({"kind": "agent_harness", "component": None, "components": [], "evidence": drift[0][1],
                    "text": f"{n} version{'s' * (n != 1)} an instruction file states contradict{'s' * (n == 1)} the "
                            f"manifest: {'; '.join(f'{d} at {w}' for d, w in drift[:4])}: agents write code for the "
                            f"wrong major version; correct the instruction file",
                    "headline": f"an instruction file states {drift[0][0].split(' (')[0]}; the manifest disagrees"})
    claude = any(posixpath.basename(f) == "CLAUDE.md" or f.startswith(".claude/") for f in files)
    bans = []
    for doc in agents if claude else []:
        for n, line in F.rule_lines(F._read(repo, doc).splitlines()):
            for m in BANNED_COMMAND.finditer(line):
                command = m[1].strip()
                if _settings_cover(repo, files, command) is False and command not in [b for b, _ in bans]:
                    bans.append((command, f"{doc}:{n}"))
    if bans:
        n = len(bans)
        out.append({"kind": "agent_harness", "component": None, "components": [], "evidence": bans[0][1],
                    "text": f"{n} prose rule{'s' * (n != 1)} ban{'s' * (n == 1)} a command no agent setting enforces: "
                            f"{', '.join(f'`{b}` ({w})' for b, w in bans[:4])}; add "
                            f"`\"permissions\": {{\"deny\": [\"Bash({bans[0][0]}:*)\"]}}` "
                            f"(one per command) to "
                            f".claude/settings.json",
                    "headline": f"a prose ban of `{bans[0][0]}` that .claude/settings.json does not enforce"})
    return out


# ------------------------------------------------------------------ tracked junk

# (label, tracked path, how a "never commit" rule names it)
JUNK = (("macOS .DS_Store", re.compile(r"(?:^|/)\.DS_Store$"), re.compile(r"(?i)\.ds_store")),
        ("Thumbs.db", re.compile(r"(?:^|/)Thumbs\.db$"), re.compile(r"(?i)thumbs\.db")),
        ("log", re.compile(r"\.log$|(?:^|/)logs?/"), re.compile(r"(?i)\.log\b|\blogs?/|\blog files\b")),
        ("parquet", re.compile(r"\.parquet$"), re.compile(r"(?i)\.?parquet\b")),
        ("bytecode", re.compile(r"\.py[co]$|(?:^|/)__pycache__/"), re.compile(r"(?i)\.pyc\b|__pycache__")),
        ("editor swap", re.compile(r"\.sw[op]$"), re.compile(r"(?i)\.swp\b")))
COMMIT_BAN = re.compile(r"\b(?:never|do not|don['’]t)\s+commit\b", re.IGNORECASE)


def tracked_junk(repo: Path, files: list[str]) -> list[dict]:
    """Tracked logs, data dumps, .DS_Store or bytecode that a .gitignore excludes or an instruction file's
    "never commit" rule names: agents keep committing what is already tracked. One finding with counts."""
    listed = set(files)
    ignored = [f for f in _git(repo, "ls-files", "-ci", "--exclude-standard") or [] if f in listed]
    tracked = None
    rules = " ".join(line for f in files if F.agent_instructions(f) for _, line in F.rule_lines(
        F._read(repo, f).splitlines()) if COMMIT_BAN.search(line))
    hits: dict[str, list[str]] = {}
    for label, rx, said in JUNK:
        named = said.search(rules)
        pool = ignored
        if named:
            tracked = tracked if tracked is not None else _git(repo, "ls-files") or []
            pool = tracked
        got = [f for f in pool if rx.search(f) and "fixture" not in f and "testdata" not in f]
        if got:
            hits[label] = got
    if not hits:
        return []
    n = sum(map(len, hits.values()))
    first = next(iter(hits.values()))[0]
    shown = ", ".join(f"{len(v)} {k}" for k, v in hits.items())
    return [{"kind": "tracked_junk", "component": None, "components": [], "evidence": first,
             "text": f"{n} tracked file{'s' * (n != 1)} the repo says not to commit ({shown}; first {first}): "
                     f"agents copy what is already tracked; `git rm --cached` {'them' if n != 1 else 'it'}",
             "headline": f"{n} tracked file{'s' * (n != 1)} .gitignore excludes ({shown})"}]


# ------------------------------------------------------------------ hook

def collect(repo: Path, files: list[str], comps: dict, result: dict, found: list[list[dict]]) -> list[dict]:
    """The G2 findings findings.collect adds after its capped list (ranking is G3's): found is its kind lists, the
    first the ci_triggers findings."""
    return (after_merge(repo, files, found[0]) + conditional_gates(repo, files) + recorded_or_empty(repo, files)
            + unreached_tests(repo, files, comps, result) + outside_testpaths_part(repo, files, comps, result)
            + harness(repo, files) + tracked_junk(repo, files))


