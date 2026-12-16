"""Other CI systems' config, read into the workflow shape: CircleCI, Buildkite, Woodpecker, GitLab CI."""
import itertools
import posixpath
import re

from slopdr.adapters.github import (
    _block_style,
    _entries,
    _flow,
    _indent,
    _key_body,
    _meaningful,
    _uncomment,
    _yaml_value_text,
    flow_scalar,
    parse_workflow,
    yaml_fold,
)

INPUT_REF = re.compile(r"\$\{\{\s*inputs\.([\w-]+)\s*\}\}")


def _with_inputs(wf: dict, given: list[dict[str, str]]) -> dict:
    """A called workflow with `${{ inputs.x }}` in its runs' commands and working directories replaced by what each
    caller passes; a run whose input no caller passes stays as written."""
    def each(run: tuple[str, str | None]) -> list[tuple[str, str | None]]:
        refs = set(INPUT_REF.findall(run[0] + " " + (run[1] or "")))
        if not refs:
            return [run]
        out = [tuple(t and INPUT_REF.sub(lambda g, d=d: d[g[1]], t) for t in run) for d in given
               if refs <= set(d)]
        return list(dict.fromkeys(out)) or [run]

    def sub(runs: list[tuple[str, str | None]]) -> list[tuple[str, str | None]]:
        return [r for run in runs for r in each(run)]
    return {**wf, "runs": sub(wf["runs"]), "conditional_runs": sub(wf["conditional_runs"]),
            "jobs": [(sub(job), cond, svc, *raw) for job, cond, svc, *raw in wf.get("jobs", [])]} if given else wf


def _circleci_step(step: list[str]) -> list[str]:
    """One CircleCI step as a GitHub step at column 6: `run:` as it is, a `run:` map with its `command:` as the
    step's `run:`; nothing for another step (checkout, caches, an orb's command), a background step or an
    on_fail one."""
    head = step[0]
    if not re.match(r"\s*-\s+run:", head):
        return []
    if _uncomment(head.split("run:", 1)[1]).strip():
        shift = _indent(head) - 6
        return [line[shift:] if shift >= 0 else " " * -shift + line for line in step]
    inner = _meaningful(step[1:])
    if not inner:
        return []
    col = _indent(inner[0])
    keys = [line.strip() for line in inner if _indent(line) == col]
    if any(re.match(r"background:\s*true|when:\s*on_fail", k) for k in keys):
        return []
    rename = {"command": "run", "working_directory": "working-directory", "environment": "env"}
    out = ["      - name: circleci"]
    for line in step[1:]:
        line = " " * 8 + line[col:] if _indent(line) >= col else line
        m = re.match(r"( {8})(\w+):(.*)", line)
        out.append(f"{m[1]}{rename.get(m[2], m[2])}:{m[3]}" if m else line)
    return out


def circleci_jobs(text: str) -> list[str]:
    """The jobs a CircleCI config runs on every push: those listed in a workflow with no `triggers:`, `when:` or
    `unless:`, without `filters:` and not an approval (a config with no `workflows:` runs its `build` job).
    ponytail: a filtered job is never counted (a branch filter may still run it on pull requests)."""
    lines = _block_style(text.splitlines())
    flows = _key_body(lines, "workflows")
    if flows is None:
        return ["build"]
    names = []
    for flow in _entries(flows):
        body = flow[1:]
        if _key_body(body, "jobs") is None or any(_key_body(body, k) is not None for k in ("triggers",)) or any(
                re.match(r"\s*(?:when|unless):", line) and _indent(line) == _indent(_meaningful(body)[0])
                for line in body):
            continue
        for entry in _entries(_key_body(body, "jobs")):
            m = re.match(r"\s*-\s+([^\s:#]+)", entry[0])
            rest = entry[1:]
            if m and not (rest and (_key_body(rest, "filters") is not None or re.search(
                    r"(?m)^\s*type:\s*approval", "\n".join(rest)))):
                names.append(m[1].strip("'\""))
    return names


def parse_circleci(text: str) -> dict:
    """A CircleCI config read as a GitHub workflow run on every push and pull request: the `run:` steps of the
    jobs circleci_jobs names. ponytail: reusable `commands:` and job parameters are not expanded (their steps
    are left out)."""
    lines = _block_style(text.splitlines())
    wanted = set(circleci_jobs(text))
    out = ["on: [push, pull_request]", "jobs:"]
    for job in _entries(_key_body(lines, "jobs")):
        name = re.match(r"\s*([^\s:#]+)", job[0])[1].strip("'\"")
        if name not in wanted:
            continue
        out += [f"  {name}:", "    steps:"]
        for step in _entries(_key_body(job[1:], "steps")):
            out += _circleci_step(step)
    return parse_workflow("\n".join(out) + "\n")


BUILDKITE = (".buildkite/pipeline.yml", ".buildkite/pipeline.yaml")  # read as a workflow (parse_buildkite)
YAML_ANCHOR = re.compile(r"(?m)(?:^|[\s:-])&([\w-]+)[ \t]+(\S.*?)[ \t]*$")


def _yaml_plain(value: str, anchors: dict[str, str]) -> str:
    """A YAML scalar as its text: an alias as the scalar it names, quotes off."""
    value = _uncomment(value).strip() if not value.strip().startswith(("'", '"')) else value.strip()
    if value.startswith("*"):
        value = anchors.get(value[1:], "")
    if len(value) > 1 and value[0] == value[-1] and value[0] in "'\"":
        value = value[1:-1].replace("''", "'") if value[0] == "'" else value[1:-1].replace('\\"', '"')
    return value


def _buildkite_steps(lines: list[str] | None, anchors: dict[str, str]) -> list[list[str]]:
    """The commands of each command step under a Buildkite `steps:` (a group's steps too), in order."""
    out = []
    for step in _entries(lines):
        col = len(re.match(r"\s*(?:-\s+)?", step[0])[0])
        body = [" " * col + step[0][col:], *step[1:]]
        if (inner := _key_body(body, "steps")) is not None:
            out += _buildkite_steps(inner, anchors)
            continue
        if any(_indent(line) == col and re.match(r"\s*(?:if|branches):", line) for line in body):
            continue
        for i, line in enumerate(body):
            m = re.match(r"\s*commands?:(.*)", line) if _indent(line) == col else None
            if not m:
                continue
            under = []
            for nxt in body[i + 1:]:
                if nxt.strip() and not nxt.lstrip().startswith("#") and (_indent(nxt) < col or _indent(
                        nxt) == col and not nxt.lstrip().startswith("- ")):
                    break
                under.append(nxt)
            value = _uncomment(m[1]).strip()
            if re.fullmatch(r"[|>][-+0-9]*", value):
                pad = min((_indent(line) for line in under if line.strip()), default=0)
                cmds = [line.strip() for line in under if line.strip()] if value[0] == "|" else yaml_fold(
                    [line[pad:] for line in under], True).splitlines()
            elif value:
                cmds = [_yaml_plain(flow_scalar(m[1], body, i + 1, col)[0], anchors)]
            else:
                # list items; the lines of an item written as a block scalar (`- |`) are commands too
                cmds = [_yaml_plain(line.lstrip()[1:], anchors) if line.lstrip().startswith("- ") else line.strip()
                        for line in under if line.strip() and not line.lstrip().startswith("#")]
            # Buildkite interpolates `$VAR` itself and passes `$$` on to the shell as `$`
            out.append([c.replace("$$", "$") for c in cmds if c and not re.fullmatch(r"[|>][+-]?", c)])
    return [cmds for cmds in out if cmds]


def parse_buildkite(text: str) -> dict:
    """A Buildkite pipeline read as a GitHub workflow run on every push and pull request: each
    command step a job whose one run step holds its `command:` / `commands:` (a string, a block scalar, or a list;
    a `*alias` of a scalar anchored anywhere in the file is read as that scalar). ponytail: a step with `if:` or
    `branches:` is left out (Buildkite's own condition language: it may never hold on a pull request); plugins,
    `trigger:` steps and pipelines uploaded while the build runs are not read; when a build starts is set in
    Buildkite, outside the repository."""
    anchors = {m[1]: _yaml_plain(m[2], {}) for m in YAML_ANCHOR.finditer(text)
               if not re.fullmatch(r"[|>][+-]?", m[2].strip())}
    out = ["on: [push, pull_request]", "jobs:"]
    for n, cmds in enumerate(_buildkite_steps(_key_body(text.splitlines(), "steps"), anchors)):
        out += [f"  step{n}:", "    steps:", "      - run: |"] + [f"          {line}" for c in cmds
                                                                    for line in c.splitlines()]
    return parse_workflow("\n".join(out) + "\n")


class NotRead(ValueError):
    """A CI file (or a part of one) the audit does not read."""


SPLICE = "\0splice"  # yaml_doc: a list item that is a merged sequence, spliced into its list
YAML_MAP_KEY = re.compile(r"""('(?:[^']|'')*'|"(?:[^"\\]|\\.)*"|[^\s'"#\-?][^#]*?|-[^\s#][^#]*?|<<)\s*:(?:\s+(.*)|$)""")


def yaml_doc(text: str):
    """The block mappings, sequences and scalars of a YAML document (a Woodpecker or GitLab pipeline),
    with anchors, aliases and `<<` merges resolved; flow collections, block scalars and quoted scalars read.
    Scalars stay strings; a tag (`!reference [a, b]`) is kept in its scalar's text. ValueError when a line is not
    read (ponytail: no multi-line flow collections, no `? ` keys; a multi-line plain or quoted scalar is folded,
    as YAML does)."""
    lines = [line.replace("\t", "    ") for line in text.splitlines()]
    anchors: dict = {}

    def skip(i):
        while i < len(lines) and (not lines[i].strip() or lines[i].lstrip().startswith("#")
                                  or lines[i].strip() in ("---", "...")):
            i += 1
        return i

    def scalar(v: str):
        if v[:1] in "[{":
            got, end = _flow(v)
            if v[end:].strip():
                raise NotRead(v)
            return unflow(got)
        if len(v) > 1 and v[0] == v[-1] and v[0] in "'\"":
            return v[1:-1].replace("''", "'") if v[0] == "'" else re.sub(r"\\(.)", lambda m: {
                "n": "\n", "t": "\t"}.get(m[1], m[1]), v[1:-1])
        return v

    def unflow(v):
        if isinstance(v, dict):
            return {scalar(k): unflow(x) for k, x in v.items()}
        if isinstance(v, list):
            return [unflow(x) for x in v]
        return None if v is None else alias(v) if v.startswith("*") else scalar(v)

    def alias(v: str):
        if v[1:] not in anchors:
            raise NotRead(v)
        return anchors[v[1:]]

    def value(v: str, i: int, col: int):
        """The node a `key:` or `-` at col holds: v is the text after it, i the next line."""
        name = None
        if m := re.match(r"&([^\s\[\]{},]+)\s*(.*)", v):
            name, v = m[1], m[2]
        if v.startswith("*"):
            node = alias(v)
        elif re.fullmatch(r"[|>][-+0-9]*", v):
            body = []
            while i < len(lines) and (not lines[i].strip() or _indent(lines[i]) > col):
                body.append(lines[i])
                i += 1
            while body and not body[-1].strip():
                body.pop()
            pad = min((_indent(b) for b in body if b.strip()), default=0)
            node = "\n".join(b[pad:] for b in body) if v[0] == "|" else yaml_fold([b[pad:] for b in body], True)
        elif v[:1] and v[:1] in "[{":
            node = scalar(v)
        elif v:
            v, i = flow_scalar(v, lines, i, col)  # a plain or quoted scalar over several lines
            node = scalar(v)
        else:
            j = skip(i)
            if j < len(lines) and (_indent(lines[j]) > col or _indent(lines[j]) == col
                                   and re.match(r"\s*-(?:\s|$)", lines[j])):
                node, i = block(j)
            else:
                node = None
        if name:
            anchors[name] = node
        return node, i

    def block(i: int):
        col = _indent(lines[i])
        if re.match(r"\s*-(?:\s|$)", lines[i]):
            out = []
            while (i := skip(i)) < len(lines) and _indent(lines[i]) == col and re.match(r"\s*-(?:\s|$)", lines[i]):
                rest = _yaml_value_text(lines[i].strip()[1:])
                inner = col + len(lines[i].strip()) - len(lines[i].strip()[1:].lstrip()) if rest else col
                if rest[:1] not in ("", "[", "{", "&", "*") and YAML_MAP_KEY.fullmatch(rest):  # `- key: value`
                    lines[i] = " " * inner + lines[i].strip()[1:].lstrip()
                    node, i = block(i)
                else:
                    node, i = value(rest, i + 1, col)
                if isinstance(node, dict) and SPLICE in node:
                    out.extend(node[SPLICE])
                else:
                    out.append(node)
            return out, i
        out = {}
        while (i := skip(i)) < len(lines) and _indent(lines[i]) == col:
            m = YAML_MAP_KEY.fullmatch(_yaml_value_text(lines[i].strip()))
            if not m:
                raise NotRead(lines[i])
            key = scalar(m[1])
            node, i = value((m[2] or "").strip(), i + 1, col)
            if key == "<<" and isinstance(node, list) and not any(isinstance(p, dict) for p in node):
                # Woodpecker's YAML splices a sequence merged into a list item (`- <<: *paths`) into that list
                out.setdefault(SPLICE, []).extend(node)
            elif key == "<<":
                for part in node if isinstance(node, list) else [node]:
                    if not isinstance(part, dict):
                        raise NotRead("merge")
                    for k, v in part.items():
                        out.setdefault(k, v)
            else:
                out[key] = node
        if i < len(lines) and _indent(lines[i]) > col:
            raise NotRead(lines[i])
        if SPLICE in out and len(out) > 1:
            raise NotRead("merge")
        return out, i

    start = skip(0)
    if start >= len(lines):
        return None
    node, end = block(start)
    if skip(end) < len(lines):
        raise NotRead(lines[skip(end)])
    return node


WOODPECKER = (".woodpecker.yml", ".woodpecker.yaml")  # or .woodpecker/*.yml|yaml: read by parse_woodpecker
GATE_EVENTS = ("push", "pull_request")
WP_CONDITION_KEYS = {"event", "path", "branch", "status"}  # the `when:` keys parse_woodpecker reads


def woodpecker_files(files: list[str]) -> list[str]:
    """The pipelines Woodpecker runs: the top-level `.woodpecker/*.yml|yaml` files, else `.woodpecker.yml|yaml`."""
    folder = sorted(f for f in files if re.fullmatch(r"\.woodpecker/[^/]+\.ya?ml", f))
    return folder or [f for f in WOODPECKER if f in files][:1]


def _wp_paths(spec) -> list[str] | None:
    """A `path:` condition as GitHub paths globs (`!` for an exclude); ValueError when it is not read."""
    if isinstance(spec, str):
        spec = [spec]
    if isinstance(spec, dict):
        inc, exc = spec.get("include", ["**"]), spec.get("exclude", [])
        inc, exc = [inc] if isinstance(inc, str) else inc, [exc] if isinstance(exc, str) else exc
        if not (isinstance(inc, list) and isinstance(exc, list)):
            raise NotRead(spec)
        spec = list(inc) + [f"!{g}" for g in exc if isinstance(g, str)]
    if not isinstance(spec, list) or not all(isinstance(g, str) for g in spec):
        raise NotRead(spec)
    return spec


def _wp_when(when) -> list[tuple[set[str], list[str] | None]] | None:
    """A `when:` as its alternatives that run on a push or a pull request: (those events, the paths globs or None
    for any change). None when some such alternative is not read (an `evaluate:`, a `ref:`, a status without
    success)."""
    if when is None:
        return [(set(GATE_EVENTS), None)]
    out = []
    for cond in when if isinstance(when, list) else [when]:
        if not isinstance(cond, dict):
            return None
        events = cond.get("event", list(GATE_EVENTS))
        events = set(GATE_EVENTS) & set([events] if isinstance(events, str) else events or [])
        if not events:
            continue
        status = cond.get("status", "success")
        if set(cond) - WP_CONDITION_KEYS or "success" not in ([status] if isinstance(status, str) else status):
            return None
        try:
            out.append((events, _wp_paths(cond["path"]) if "path" in cond else None))
        except ValueError:
            return None
    return out


def parse_woodpecker(text: str) -> list[tuple[str, dict]]:
    """A Woodpecker pipeline read as GitHub workflows, one per set of conditions its steps
    run under (as ("", wf) when one set covers every step, else (" (steps a, b)", wf)): each step with `commands:`
    a job with one run step in its `directory:`, run on push and pull_request as the pipeline's and the step's
    `when:` (event, branch, path) allow, with a `path:` filter as the workflow's paths; `failure: ignore` and
    detached steps are continue-on-error. A step whose condition is not read (`evaluate:`, or paths filters on
    both the pipeline and the step that differ) is a conditional job. ponytail: plugin steps (`settings:`, no
    commands) and services are not read; the pipeline's own `depends_on:` is not followed. ValueError when the
    file is not read."""
    doc = yaml_doc(text)
    steps = doc.get("steps", doc.get("pipeline")) if isinstance(doc, dict) else None
    if isinstance(steps, dict):
        steps = [{**s, "name": s.get("name", k)} if isinstance(s, dict) else s for k, s in steps.items()]
    if not isinstance(steps, list) or not all(isinstance(s, dict) for s in steps):
        raise NotRead("no steps")
    top = _wp_when(doc.get("when"))
    jobs = []
    for n, step in enumerate(steps):
        cmds = step.get("commands", step.get("command"))
        cmds = [cmds] if isinstance(cmds, str) else cmds
        if not cmds or not isinstance(cmds, list):
            continue
        mine, cond = _wp_when(step.get("when")), False
        triggers: dict[str, list[str] | None] = {}
        for (p_ev, p_paths), (s_ev, s_paths) in itertools.product(top or [], mine or []):
            paths = s_paths if p_paths is None else p_paths if s_paths is None or s_paths == p_paths else False
            if paths is False:
                # ponytail: two different paths filters (both must match) are not read; such an alternative can
                # only add runs, so it makes the step conditional only when no other alternative is read
                cond = cond or bool(p_ev & s_ev)
                continue
            for ev in p_ev & s_ev:
                triggers[ev] = None if paths is None or ev in triggers and triggers[ev] is None else (
                    triggers.get(ev) or []) + paths
        cond = top is None or mine is None or cond and not triggers
        if cond:
            triggers = {ev: None for ev in GATE_EVENTS}
        elif not triggers:
            continue
        soft = str(step.get("failure", "")).lower() == "ignore" or str(step.get("detach", "")).lower() == "true"
        cwd = step.get("directory") if isinstance(step.get("directory"), str) else None
        jobs.append((str(step.get("name", n)), [c.replace("$$", "$") for c in cmds if isinstance(c, str)], cwd,
                     triggers, cond, soft))
    return _as_workflows(jobs)


def _as_workflows(jobs: list[tuple[str, list[str], str | None, dict, bool, bool]]) -> list[tuple[str, dict]]:
    """Another CI system's jobs, each (name, commands, working directory, {event: paths globs or None}, whether it
    runs under a condition not read, whether its failure never fails the build), as GitHub workflows: one per
    set of triggers, labelled "" when there is one, else " (steps a, b)"."""
    groups: dict[tuple, list[str]] = {}
    for n, (name, cmds, cwd, triggers, cond, soft) in enumerate(jobs):
        key = tuple(sorted((ev, tuple(g) if g else None) for ev, g in triggers.items()))
        job = [f"  step{n}:"] + ["    if: other-ci-condition"] * cond + ["    continue-on-error: true"] * soft + [
            "    steps:", "      - run: |"] + [f"          {line}" for c in cmds for line in c.splitlines()]
        if cwd and cwd.strip("/."):
            job.append(f"        working-directory: '{cwd.strip('/')}'")
        groups.setdefault(key, [])
        groups[key] += [f"# {name}"] + job
    out = []
    for key, lines in groups.items():
        on = ["on:"]
        for ev, globs in key:
            on += [f"  {ev}:"] + (["    paths:"] + [f"      - '{g}'" for g in globs] if globs else [])
        names = [j[2:] for j in lines if j.startswith("# ")]
        label = "" if len(groups) == 1 else f" (step{'s' * (len(names) > 1)} {', '.join(names[:3])}" + (
            f" and {len(names) - 3} more)" if len(names) > 3 else ")")
        out.append((label, parse_workflow("\n".join(on + ["jobs:"] + [j for j in lines if not j.startswith("# ")])
                                            + "\n")))
    return out


GITLAB = ".gitlab-ci.yml"  # read by parse_gitlab
GITLAB_RESERVED = {"default", "include", "stages", "variables", "workflow", "image", "services", "before_script",
                   "after_script", "cache", "spec"}
# another project's (or a remote) template whose file name says it only builds or deploys: no lint or test job
FOREIGN_DEPLOY = re.compile(r"deploy|build|push|release|publish|helm|docker|image|k8s|kube", re.IGNORECASE)
FOREIGN_CHECKS = re.compile(r"test|lint|check|scan|sast|quality|verify|format", re.IGNORECASE)
GITLAB_NOT_GATING = {"tags", "schedules", "web", "api", "triggers", "pipelines", "external", "chat",
                     "external_pull_requests"}


def _gitlab_if(expr) -> set[str] | None:
    """The push and pull request events a GitLab `rules: if:` holds on (merge requests as pull_request, branch
    pipelines as push), or None when the expression is not read."""
    if not isinstance(expr, str):
        return None
    alts = []
    for alt in expr.split("||"):
        terms = []
        for term in alt.split("&&"):
            t = term.strip().strip("()").strip()
            m = re.fullmatch(r"""\$CI_PIPELINE_SOURCE\s*==\s*['"]?(\w+)['"]?""", t)
            if m:
                terms.append({"merge_request_event": {"pull_request"}, "push": {"push"}}.get(m[1], set()))
            elif re.fullmatch(r"\$CI_MERGE_REQUEST_I?ID", t):
                terms.append({"pull_request"})
            elif re.fullmatch(r"""\$CI_COMMIT_BRANCH(?:\s*(?:==|=~)\s*\S+)?""", t):
                terms.append({"push"})
            elif re.fullmatch(r"""\$CI_COMMIT_TAG(?:\s*(?:==|=~)\s*\S+)?""", t):
                terms.append(set())
            else:
                terms.append(None)
        if any(t == set() for t in terms):
            alts.append(set())
        elif None in terms:
            return None
        else:
            alts.append(set.intersection(*terms))
    return set().union(*alts)


def _gitlab_paths(changes) -> list[str] | None:
    changes = changes.get("paths") if isinstance(changes, dict) else changes
    changes = [changes] if isinstance(changes, str) else changes
    if not isinstance(changes, list) or not all(isinstance(g, str) for g in changes):
        raise NotRead(changes)
    return changes


def _gitlab_when(job: dict) -> tuple[dict[str, list[str] | None], bool]:
    """A GitLab job's ({event: paths globs or None}, whether it runs under a condition not read), from its
    `rules:` (first match wins) or `only:`/`except:`; no events when it runs on tags, schedules or by hand only."""
    triggers: dict[str, list[str] | None] = {}

    def add(events, paths):
        for ev in events:
            triggers[ev] = None if paths is None or ev in triggers and triggers[ev] is None else (
                triggers.get(ev) or []) + paths

    rules = job.get("rules")
    if rules is not None:
        if not isinstance(rules, list):
            return {ev: None for ev in GATE_EVENTS}, True
        for rule in rules:
            if not isinstance(rule, dict) or "exists" in rule:
                return {ev: None for ev in GATE_EVENTS}, True
            when = str(rule.get("when", "on_success"))
            events = _gitlab_if(rule["if"]) if "if" in rule else set(GATE_EVENTS)
            if when == "never":
                if events is None or events:
                    # ponytail: a rule that excludes some pushes or merge requests is not read further
                    return {ev: None for ev in GATE_EVENTS}, True
                continue
            if events is None:
                return {ev: None for ev in GATE_EVENTS}, True
            if when in ("manual", "delayed"):
                continue
            try:
                add(events, _gitlab_paths(rule["changes"]) if "changes" in rule else None)
            except ValueError:
                return {ev: None for ev in GATE_EVENTS}, True
            if "if" not in rule and "changes" not in rule:
                break  # matches every pipeline: no later rule is reached
        return triggers, False
    only, never = job.get("only"), job.get("except")
    refs = only.get("refs") if isinstance(only, dict) else only
    refs = ["branches", "tags"] if refs is None else [refs] if isinstance(refs, str) else refs
    if not isinstance(refs, list) or isinstance(only, dict) and set(only) - {"refs", "changes"}:
        return {ev: None for ev in GATE_EVENTS}, True
    never = never.get("refs") if isinstance(never, dict) and set(never) == {"refs"} else never
    never = [never] if isinstance(never, str) else never
    if never is not None and (not isinstance(never, list) or set(map(str, never)) - GITLAB_NOT_GATING):
        return {ev: None for ev in GATE_EVENTS}, True
    events = {"pull_request" if r == "merge_requests" else "push" for r in map(str, refs)
              if r not in GITLAB_NOT_GATING}
    try:
        add(events, _gitlab_paths(only["changes"]) if isinstance(only, dict) and "changes" in only else None)
    except ValueError:
        return {ev: None for ev in GATE_EVENTS}, True
    return triggers, False


def _deep_merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        out[k] = _deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def _script_lines(value) -> list[str] | None:
    """A GitLab script (a string or a list, nested lists flattened) as its lines; None when one is not read (a
    `!reference` tag)."""
    value = [value] if isinstance(value, str) else value
    if not isinstance(value, list):
        return None
    out = []
    for item in value:
        got = _script_lines(item) if isinstance(item, list) else [item] if isinstance(item, str) else None
        if got is None or any(g.startswith("!") for g in got):
            return None
        out += got
    return out


def parse_gitlab(text: str, read=None) -> tuple[list[tuple[str, dict]], bool]:
    """A .gitlab-ci.yml read as GitHub workflows (as parse_woodpecker), and whether all of it
    was read. Each job (not a hidden `.job`) runs its `before_script:` (or the default one) and `script:` from the
    repository root on the merge request and branch pipelines its `rules:` or `only:`/`except:` allow (`changes:`
    as paths filters; tags, schedules, manual and delayed jobs do not count); `extends:` of a job in the file is
    merged, `allow_failure: true` never fails the build. A `local:` include is read through read(path) -> text.
    Not read (the file counts as unread CI): a job that extends one defined elsewhere, unless every include of
    another project or a remote file names only build or deploy templates; a `trigger:` job; a `!reference`;
    an include of a GitLab template or component. ponytail: `workflow: rules:` is not read."""
    doc = yaml_doc(text)
    if not isinstance(doc, dict):
        raise NotRead("no jobs")
    unread, foreign = False, []
    includes = doc.get("include", [])
    for inc in includes if isinstance(includes, list) else [includes]:
        if isinstance(inc, str):
            inc = {"remote": inc} if re.match(r"https?://", inc) else {"local": inc}
        if not isinstance(inc, dict):
            unread = True
        elif "local" in inc:
            body = read(str(inc["local"]).lstrip("/")) if read and "*" not in str(inc["local"]) else None
            extra = yaml_doc(body) if body is not None else None
            if not isinstance(extra, dict):
                unread = True
                continue
            doc = {**{k: v for k, v in extra.items() if k != "include"}, **doc}
        elif "project" in inc or "remote" in inc:
            names = inc.get("file", inc.get("remote"))
            foreign += [str(n) for n in (names if isinstance(names, list) else [names])]
        else:
            unread = True
    deploy_only = all(FOREIGN_DEPLOY.search(posixpath.basename(n)) and not FOREIGN_CHECKS.search(posixpath.basename(n))
                      for n in foreign)
    unread = unread or not deploy_only
    default = doc.get("default") if isinstance(doc.get("default"), dict) else {}

    def resolve(job: dict, depth: int = 0) -> tuple[dict, bool]:
        ext = job.get("extends", [])
        merged, outside = {}, False
        for name in [ext] if isinstance(ext, str) else ext if isinstance(ext, list) else []:
            base = doc.get(name)
            if isinstance(base, dict) and depth < 10:
                got, out = resolve(base, depth + 1)
                merged, outside = _deep_merge(merged, got), outside or out
            else:
                outside = True
        return _deep_merge(merged, job), outside

    jobs = []
    for name, raw in doc.items():
        if name in GITLAB_RESERVED or str(name).startswith("."):
            continue
        if not isinstance(raw, dict):  # a key GitLab does not know
            unread = True
            continue
        job, outside = resolve(raw)
        if "trigger" in job:
            unread = True
            continue
        if str(job.get("when", "on_success")) in ("manual", "delayed", "never", "on_failure"):
            continue
        if "script" not in job:
            # a job built from another project's template: read only when that template is a build or deploy one
            unread = unread or not (outside and foreign)
            continue
        before = job.get("before_script", default.get("before_script", doc.get("before_script", [])))
        cmds = [_script_lines(before), _script_lines(job["script"])]
        if None in cmds:
            unread = True
            continue
        triggers, cond = _gitlab_when(job)
        if not triggers:
            continue
        soft = str(job.get("allow_failure", "false")).lower() == "true"
        jobs.append((str(name), cmds[0] + cmds[1], None, triggers, cond, soft))
    return _as_workflows(jobs), not unread
