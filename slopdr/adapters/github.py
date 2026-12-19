"""A YAML subset reader and the GitHub Actions workflow parser built on it."""
import itertools
import posixpath
import re
import shlex
from functools import cache
from pathlib import Path

from slopdr.adapters.scripts import _script, tracked
from slopdr.adapters.shell import (
    BARE_ACTIONS,
    INSTALL,
    PUSH_OR_PR,
    PYTHON,
    _never_fails,
    runs_token,
    segments,
    split_commands,
    words_of,
)


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _uncomment(value: str) -> str:
    """A plain YAML value without its trailing comment."""
    return re.split(r"(?:^|\s)#", value, maxsplit=1)[0].strip()


def _items(value: str) -> list[str]:
    """The strings of a flow list ("[a, 'b']") or a single scalar."""
    value = _uncomment(value)
    if value.startswith("["):
        return [v.strip().strip("'\"") for v in value.strip("[]").split(",") if v.strip()]
    return [value.strip("'\"")] if value else []


def _flow(s: str, i: int = 0):
    """The flow collection or scalar at s[i:], and where it ends: a mapping as a dict, a sequence as a list, a scalar
    as its text as written (quotes kept), an empty value as None. A `${{ }}` expression stays whole. ValueError when
    s holds no complete one."""
    while i < len(s) and s[i] == " ":
        i += 1
    if i >= len(s):
        raise ValueError(s)
    if s[i] in "{[":
        close, out, i = "}" if s[i] == "{" else "]", {} if s[i] == "{" else [], i + 1
        while True:
            while i < len(s) and s[i] in " ,":
                i += 1
            if i >= len(s):
                raise ValueError(s)
            if s[i] == close:
                return out, i + 1
            if isinstance(out, list):
                value, i = _flow(s, i)
                out.append(value)
                continue
            key, i = _flow_scalar(s, i, key=True)
            value = None
            if i < len(s) and s[i] == ":":
                value, i = (None, i + 1) if s[i + 1:].lstrip(" ")[:1] in (",", "}") else _flow(s, i + 1)
            out[key.strip("'\"")] = value
    return _flow_scalar(s, i)


def _flow_scalar(s: str, i: int, key: bool = False) -> tuple[str, int]:
    """A quoted or plain scalar at s[i:] in a flow collection, and where it ends (a key ends at `: ` too)."""
    if s[i] in "'\"":
        end = s.find(s[i], i + 1)
        if end < 0:
            raise ValueError(s)
        return s[i:end + 1], end + 1
    start = i
    while i < len(s) and s[i] not in ",]}" and not (key and s[i] == ":" and s[i + 1:i + 2] in (" ", ",", "}", "")):
        if s.startswith("${{", i):
            end = s.find("}}", i)
            if end < 0:
                raise ValueError(s)
            i = end + 2
        elif s[i] in "{[":
            raise ValueError(s)
        else:
            i += 1
    return s[start:i].strip(), i


def _flow_lines(col: int, head: str, value) -> list[str]:
    """Block-style lines for `head` (a `key:` or a `-` at column col) followed by value."""
    if value is None:
        return [head]
    if isinstance(value, str):
        return [f"{head} {value}"]
    if not value:
        return [f"{head} {'{}' if isinstance(value, dict) else '[]'}"]
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return [f"{head} [{', '.join(value)}]"]
    pad = " " * (col + 2)
    if isinstance(value, list):
        return [head] + [line for v in value for line in _flow_lines(col + 2, pad + "-", v)]
    inner = [line for k, v in value.items() for line in _flow_lines(col + 2, f"{pad}{k}:", v)]
    if head.endswith("-"):  # a list item's mapping: its first key on the dash's line
        return [f"{head} {inner[0].lstrip()}"] + inner[1:]
    return [head] + inner


FLOW_LINE = re.compile(r"""(\s*(?:-\s+)?)((?:[^\s#'"{}\[\],:-][^#{}\[\],:]*?|"[^"]*"|'[^']*'):)?\s*([{\[].*)""")
BLOCK_SCALAR = re.compile(r"""\s*(?:-\s+)?(?:[^\s#'":][^#:]*?|"[^"]*"|'[^']*'):\s+[|>][-+0-9]*\s*(?:#.*)?$""")


def _block_style(lines: list[str]) -> list[str]:
    """The lines with each flow mapping (`on: { push: { branches: [main] } }`, `with: { a: b }`, `- { a: b }`) and
    each flow list holding one, or written over several lines, rewritten in the block style the line readers read;
    block scalars (`run: |`) and anything that does not parse are kept as written."""
    out, i, scalar = [], 0, None
    while i < len(lines):
        line = lines[i]
        i += 1
        if scalar is not None and (not line.strip() or _indent(line) > scalar):
            out.append(line)
            continue
        scalar = None
        if BLOCK_SCALAR.match(line):
            scalar = len(re.match(r"\s*(?:-\s+)?", line)[0])
        m = FLOW_LINE.fullmatch(line)
        if not m or m[3].startswith("{{"):
            out.append(line)
            continue
        text, end, value = _uncomment(m[3]), i, None
        while value is None and end - i < 200:
            try:
                value, stop = _flow(text)
                if text[stop:].strip():
                    raise ValueError(text)
            except ValueError:
                value = None
                if end >= len(lines):
                    break
                text += " " + _uncomment(lines[end])
                end += 1
        key = re.fullmatch(r"(\s*(?:-\s+)?)([^\s#'\"{}\[\],:-][^#{}\[\],:]*?:)\s*(?:#.*)?", out[-1]) if out else None
        if value is not None and not m[2] and not m[1].strip() and key and _indent(out[-1]) < _indent(line):
            # a flow collection on the lines after its key (`package:` then `[ "a", "b" ]`, a matrix)
            out[-1:] = _flow_lines(len(key[1]), key[1] + key[2], value)
            i = end
            continue
        if value is None or end == i and isinstance(value, list) and all(isinstance(v, str) for v in value):
            out.append(line)
            continue
        if m[2]:
            out += _flow_lines(len(m[1]), m[1] + m[2], value)
        elif m[1].strip():  # a list item: `- { a: b }`
            out += _flow_lines(len(m[1].rstrip()) - 1, m[1].rstrip(), value)
        else:  # a bare flow collection with no key
            out += lines[i - 1:end]
        i = end
    return out


def _triggers(lines: list[str], key: str = "paths") -> dict[str, list[str] | None]:
    """Trigger name -> its `paths:` (or the key's) globs, or None when it has no such filter. Read line by line."""
    for i, line in enumerate(lines):
        m = re.match(r"""(?:on|"on"|'on'|true):(.*)""", line)
        if m:
            break
    else:
        return {}
    inline = _uncomment(m[1])
    if inline:
        return {name: None for name in _items(inline)}
    triggers, current, top, collecting = {}, None, None, None
    anchors, aliases = {}, {}  # `paths: &name` -> its trigger; trigger -> the `*name` its filter aliases
    for line in lines[i + 1:]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = _indent(line)
        if indent == 0:
            break
        top = indent if top is None else top
        text = line.strip()
        if indent == top:
            current = re.match(r"-?\s*([\w-]+)", text)[1]
            triggers[current], collecting = None, None
        elif collecting is not None and indent > collecting and text.startswith("-"):
            triggers[current] = (triggers[current] or []) + _items(text[1:])
        elif (p := re.match(rf"{key}:(.*)", text)) and current:
            collecting, value = indent, _uncomment(p[1]).strip()
            # a YAML anchor (`paths: &shared`) names the list; an alias (`paths: *shared`) is that list
            if m := re.match(r"&([\w-]+)\s*(.*)", value):
                anchors[m[1]], value = current, m[2]
            elif m := re.fullmatch(r"\*([\w-]+)", value):
                aliases[current], value = m[1], ""
            triggers[current] = _items(value) or triggers[current]
        else:
            collecting = None
    for trigger, name in aliases.items():
        # an alias of an anchor not read here is taken as no filter: the workflow may run for any change
        triggers[trigger] = list(triggers.get(anchors[name]) or []) or None if name in anchors else None
    return triggers


WORKDIR = re.compile(r"(?:-\s+)?working-directory:\s*(.*)")


# a working directory outside the checkout: an absolute path, the home directory, the runner's temp directory
OUTSIDE_REPO = re.compile(r"[/~]|\$\{\{\s*runner\.temp\s*\}\}|\$\{?RUNNER_TEMP\b")


def _workdir(key: str) -> str | None:
    m = WORKDIR.fullmatch(key.strip())
    return _uncomment(m[1]).strip("'\"") or None if m else None


def _step_workdir(lines: list[str], at: int, end: int, col: int) -> str | None:
    """The `working-directory:` among the keys at column col of the step whose `run:` is lines[at] (its value
    ends before lines[end])."""
    return next((w for w in (_workdir(lines[k]) for k in _step_keys(lines, at, end, col)) if w), None)


# The variables a runner reads its selection from, and the flag that selects the same: tox 4 reads each option from
# TOX_<OPTION> (TOXENV is the older name), nox reads NOXSESSION.
SELECTION_VARS = {"tox": (("TOX_ENV", "TOXENV"), "-e"), "nox": (("NOXSESSION",), "-s")}
ENV_KEY = re.compile(r"\s*(?:-\s+)?env:\s*(#.*)?$")


def _env_map(lines: list[str], i: int) -> dict[str, str]:
    """The plain values of the `env:` mapping whose key is lines[i]."""
    col, found, block = _indent(lines[i]), {}, None
    for line in lines[i + 1:]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if _indent(line) <= col:
            break
        if block is not None and _indent(line) > block[1]:  # a block scalar's text (`TOXENV: >-`)
            found[block[0]] = (found[block[0]] + " " + line.strip()).strip()
            continue
        block = None
        if m := re.match(r"\s*([\w-]+):\s*(.*)", line):
            found[m[1]] = _uncomment(m[2]).strip("'\"")
            if re.fullmatch(r"[>|][-+]?\d*", found[m[1]]):
                block, found[m[1]] = (m[1], _indent(line)), ""
    return found  # an empty value is a value: `${{ env.X }}` of `X:` is ""


def _own_env(lines: list[str], key: int) -> dict[str, str]:
    """The `env:` among the lines whose keys sit at column key (a workflow's top level, or a job's own keys)."""
    out = {}
    for i, line in enumerate(lines):
        if _indent(line) == key and ENV_KEY.match(line):
            out.update(_env_map(lines, i))
    return out


def _step_keys(lines: list[str], at: int, end: int, col: int) -> list[int]:
    """The line numbers of the keys at column col of the step whose `run:` is lines[at] (its value ends before
    lines[end])."""
    keys = []
    if lines[at][col - 2:col - 1] != "-":  # run: is not the step's first key: look back to the `- ` line
        for n in range(at - 1, -1, -1):
            line = lines[n]
            if not line.strip() or line.lstrip().startswith("#") or _indent(line) > col:
                continue
            head = line.lstrip().startswith("-")
            if _indent(line) < col and not head:
                break
            keys.append(n)
            if head:
                break
    for n in range(end, len(lines)):
        line = lines[n]
        if not line.strip() or line.lstrip().startswith("#") or _indent(line) > col:
            continue
        if _indent(line) < col or line.lstrip().startswith("-"):
            break
        keys.append(n)
    return keys


def _extra_args(lines: list[str], at: int, col: int) -> str | None:
    """The `with: extra_args:` (prek-action: `extra-args:`) of the pre-commit/action or prek-action step whose
    `uses:` key sits at column col, read from lines[at]; the action's default `--all-files` when it has none; None
    when the step only installs."""
    for line in lines[at:]:
        if line.strip() and not line.lstrip().startswith("#") and (
                _indent(line) < col or _indent(line) == col and line.lstrip().startswith("-")):
            break
        if re.match(r"\s*install-only:\s*['\"]?true", line):
            return None  # prek-action that only installs prek
        if m := re.match(r"\s*extra[-_]args:\s*(.*)", line):
            value = _uncomment(m[1]).strip("'\"")
            # ponytail: a block-scalar extra_args reads as the default
            return value if value and value[0] not in "|>" else "--all-files"
    return "--all-files"


def _with_value(lines: list[str], at: int, col: int, name: str) -> str | None:
    """The one-line `with:` input `name` of the step whose `uses:` key sits at column col, read from lines[at];
    None when the step does not set it (or sets it as a block scalar, which is not read)."""
    for line in lines[at:]:
        if line.strip() and not line.lstrip().startswith("#") and (
                _indent(line) < col or _indent(line) == col and line.lstrip().startswith("-")):
            break
        if m := re.match(rf"\s*{re.escape(name)}:\s*(.*)", line):
            value = _uncomment(m[1]).strip()
            if len(value) > 1 and value[0] in "'\"" and value[-1] == value[0]:  # a quoted scalar, not inner quotes
                value = value[1:-1]
            return value if value and value[0] not in "|>" else None
    return None


SUPER_LINTER = re.compile(r"(?:super-linter|github)/super-linter(?:/slim)?@")
# super-linter's linters for prose and config files: none lints, type-checks or tests code
DOCS_VALIDATORS = re.compile(r"VALIDATE_(?:MARKDOWN\w*|NATURAL_LANGUAGE|YAML\w*|JSON\w*|EDITORCONFIG|GITHUB_ACTIONS\w*)")


# what super-linter runs for a VALIDATE_<X> it is told to run (super-linter README), as the command it amounts to;
# "" for a validator that lints, type-checks or tests no code (formatters, security and secret scanners)
SUPER_LINTER_RUNS = {"BASH": "shellcheck .", "BASH_EXEC": "", "SHELL_SHFMT": "", "DOCKERFILE_HADOLINT": "hadolint .",
                     "PYTHON_RUFF": "ruff check .", "PYTHON_FLAKE8": "flake8 .", "PYTHON_PYLINT": "pylint .",
                     "PYTHON_MYPY": "mypy .", "PYTHON_BLACK": "", "PYTHON_ISORT": "", "PYTHON_RUFF_FORMAT": "",
                     "JAVASCRIPT_ES": "eslint .", "TYPESCRIPT_ES": "eslint .", "JSX": "eslint .", "TSX": "eslint .",
                     "JAVASCRIPT_PRETTIER": "", "TYPESCRIPT_PRETTIER": "", "CSS": "", "CSS_PRETTIER": "", "XML": "",
                     "HTML": "", "HTML_PRETTIER": "", "CHECKOV": "", "GITLEAKS": "", "TRIVY": "", "ENV": "",
                     "PROTOBUF": "", "SQLFLUFF": "", "TERRAFORM_FMT": "", "SPELL_CODESPELL": "", "GIT_MERGE_CONFLICT_MARKERS": "",
                     "GIT_COMMITLINT": ""}


def _super_linter_runs(lines: list[str], at: int, end: int, col: int, uses: str) -> list[str] | None:
    """The commands a super-linter step amounts to when its `env:` turns linters on (`VALIDATE_<X>: true`): then
    only those run (BASH, DOCKERFILE_HADOLINT, prose and config validators). None when none is turned on
    (every linter runs) or one turned on is not in SUPER_LINTER_RUNS or the docs validators (read as opaque)."""
    if not SUPER_LINTER.match(uses):
        return None
    env = {}
    for k in _step_keys(lines, at, end, col):
        if ENV_KEY.match(lines[k]):
            env.update(_env_map(lines, k))
    on = [k for k, v in env.items() if k.startswith("VALIDATE_") and k != "VALIDATE_ALL_CODEBASE"
          and v.strip("'\"").lower() == "true"]
    if not on or any(k[9:] not in SUPER_LINTER_RUNS and not DOCS_VALIDATORS.fullmatch(k) for k in on):
        return None
    return list(dict.fromkeys(SUPER_LINTER_RUNS[k[9:]] for k in on if SUPER_LINTER_RUNS.get(k[9:])))


def _docs_only_linter(lines: list[str], at: int, end: int, col: int, uses: str) -> bool:
    """A super-linter step whose `env:` turns on (`VALIDATE_<X>: true`) only linters of prose and config files:
    when any VALIDATE_ is true, only those run (VALIDATE_MARKDOWN alone runs only that)."""
    if not SUPER_LINTER.match(uses):
        return False
    env = {}
    for k in _step_keys(lines, at, end, col):
        if ENV_KEY.match(lines[k]):
            env.update(_env_map(lines, k))
    on = [k for k, v in env.items() if k.startswith("VALIDATE_") and v.strip("'\"").lower() == "true"]
    return bool(on) and all(DOCS_VALIDATORS.fullmatch(k) for k in on)


# A job calling another repo's reusable workflow, whose steps the audit cannot read
REMOTE_WORKFLOW = re.compile(r"[\w.-]+/[\w.-]+/\.github/workflows/[^@\s]+@")
# an input naming a tool's config (`golangci_path: .golangci.yml`) names the tool it runs
TOOL_INPUTS = {"golangci": "golangci-lint run ./...", "eslint": "eslint .", "ruff": "ruff check .", "mypy": "mypy .",
               "pyright": "pyright", "clippy": "cargo clippy --workspace"}
FALSE = {"", "false", "no", "off", "0", "''", '""'}


def _remote_inputs(lines: list[str], at: int, col: int, uses: str) -> list[str]:
    """The commands a reusable workflow from another repo is told to run by its `with:` inputs: an input named for
    a tool's config (`golangci_path`) runs that tool. A bare switch (`lint: true`) names no tool and no script, so
    it gives nothing: the call stays unread. ponytail: the called workflow is never fetched; these are inferences,
    shown as such"""
    inputs, inside = [], False
    for line in lines[at:]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if _indent(line) < col or _indent(line) == col and line.lstrip().startswith("-"):
            break
        if _indent(line) == col:
            inside = re.match(r"\s*with:\s*(#.*)?$", line) is not None
        elif inside and (m := re.match(r"\s*([\w-]+):\s*(.*)", line)):
            inputs.append((m[1], _uncomment(m[2]).strip().strip("'\"").lower()))
    out = []
    for key, value in inputs:
        if tool := next((t for k, t in TOOL_INPUTS.items() if k in key.lower() and value not in FALSE), None):
            out.append(_inferred(tool, uses, f"`{key}` in the call names {tool.split()[0]}"))
    return list(dict.fromkeys(out))


def _steps(lines: list[str], workdir: str | None = None, env: dict[str, str] | None = None,
           raw: list[str] | None = None, job: bool = False) -> list[tuple[str, str | None]]:
    """(command, working directory) of `run:` steps (single-line and block scalars, comment lines dropped), split
    on newlines, `&&`, `||`, and `;`, without install-only commands; then each `uses:` value. The working
    directory is the step's, else `workdir`, else None (the repo root). A tox or nox run that selects nothing itself
    selects what the step's `env:`, over env (the job's and the workflow's), sets in TOX_ENV, TOXENV or NOXSESSION.
    In a job (job=True), each third-party action is noted in BARE_ACTIONS: whether every job it was seen in has no
    actions/checkout step."""
    out, i, home = [], 0, _checkout_home(lines)
    bare = job and not any(CHECKOUT_USES.match(line) for line in lines)
    while i < len(lines):
        at = i
        m = re.match(r"(\s*(?:-\s+)?)(run|uses):\s?(.*)", lines[i])
        i += 1
        if not m:
            continue
        key_indent, value = len(m[1]), m[3]
        if m[2] == "uses":
            uses = _uncomment(value).strip("'\"")
            if _docs_only_linter(lines, at, i, key_indent, uses):
                continue
            if (selected := _super_linter_runs(lines, at, i, key_indent, uses)) is not None:
                out += [(c, None) for c in selected]
                continue
            if job and ACTION.fullmatch(uses) and not REMOTE_WORKFLOW.match(uses):  # a called workflow checks out
                BARE_ACTIONS[uses] = bare and BARE_ACTIONS.get(uses, True)
            out.append((uses, None))
            if REMOTE_WORKFLOW.match(uses):
                out += [(c, None) for c in _remote_inputs(lines, i, key_indent, uses)]
            for action, tool in (("pre-commit/action@", "pre-commit"), ("j178/prek-action@", "prek")):
                if uses.startswith(action) and (args := _extra_args(lines, i, key_indent)) is not None:
                    # the hooks the step's (or job's) env SKIPs do not run (`SKIP: ty,...`)
                    step_env = dict(env or {})
                    for k in _step_keys(lines, at, i, key_indent):
                        if ENV_KEY.match(lines[k]):
                            step_env.update(_env_map(lines, k))
                    skip = step_env.get("SKIP", "").strip("'\"")
                    out.append((f"{'SKIP=' + shlex.quote(skip) + ' ' if skip else ''}{tool} run {args}", None))
            if uses.startswith("docker://") and (args := _with_value(lines, i, key_indent, "args")):
                # a container step runs its `args:` (after `entrypoint:` when set) in the checkout
                # ponytail: an image's own ENTRYPOINT is not known, its args read as the command
                entry = _with_value(lines, i, key_indent, "entrypoint")
                out += tracked(split_commands(f"{entry} {args}" if entry else args, pipes=False), None)
            if uses.startswith("docker/build-push-action@"):
                # it builds `file` (else <context>/Dockerfile) in `context` (else the checkout): read as
                # `docker build`, which task_runs follows into the Dockerfile's RUN lines
                ctx = _with_value(lines, i, key_indent, "context") or "."
                dockerfile = _with_value(lines, i, key_indent, "file")
                out.append((_inferred(f"docker build {'-f ' + shlex.quote(dockerfile) + ' ' if dockerfile else ''}"
                                      f"{shlex.quote(ctx)}", uses, "its file and context"), None))
            if uses.startswith(FLAKE8_ACTIONS):  # flake8 on its `path` input, `.` by default
                out.append((f"flake8 {_with_value(lines, i, key_indent, 'path') or '.'}", None))
            if uses.startswith("astral-sh/ruff-action@"):  # runs `ruff <args> <src>`: `check` on `.` by default
                args, src = (_with_value(lines, i, key_indent, name) for name in ("args", "src"))
                out.append((f"ruff {args or 'check'} {src or '.'}", None))
            # Rust actions, read as the command each runs in its working directory
            if uses.startswith(CLIPPY_ACTIONS):  # `cargo clippy <args>`
                args = _with_value(lines, i, key_indent, "args") or _with_value(lines, i, key_indent, "clippy_flags")
                wd = _with_value(lines, i, key_indent, "working-directory") or _with_value(lines, i, key_indent, "workdir")
                out.append((_inferred(f"cargo clippy {args or ''}".strip(), uses, "its args"), _action_dir(wd)))
            if uses.startswith("tauri-apps/tauri-action@"):  # `tauri build <args>` in its projectPath
                args = _with_value(lines, i, key_indent, "args")
                out.append((_inferred(f"tauri build {args or ''}".strip(), uses, "its args"),
                            _action_dir(_with_value(lines, i, key_indent, "projectPath"))))
            if uses.startswith("EmbarkStudios/cargo-deny-action@"):  # `cargo deny <arguments> <command>`
                cmd = _with_value(lines, i, key_indent, "command") or "check"
                args = _with_value(lines, i, key_indent, "arguments") or ""
                out.append((_inferred(f"cargo deny {args} {cmd}".replace("  ", " "), uses, "its command"), None))
            continue
        if re.match(r"[|>][-+0-9]*\s*(#.*)?$", value):
            body = []
            while i < len(lines) and (not lines[i].strip() or _indent(lines[i]) > key_indent):
                body.append(lines[i])
                i += 1
            pad = min((_indent(b) for b in body if b.strip()), default=0)
            # a literal block keeps its lines (comment lines dropped); a folded one is folded as YAML folds it
            text = "\n".join(b.strip() for b in body if not b.lstrip().startswith("#")) if value.startswith(
                "|") else yaml_fold([b[pad:] for b in body], indented=True)
            text = text.replace("\\\n", " ")
        else:
            text, i = flow_scalar(value, lines, i, key_indent)
            # a quoted YAML scalar loses its quotes; a quote that only closes the command's last argument stays
            # (`bash x.sh "Coverage for ${{ github.sha }}"`, fastapi template)
            if len(text) > 1 and text[0] in "'\"" and text[-1] == text[0]:
                text = text[1:-1].replace("''", "'") if text[0] == "'" else text[1:-1]
        if re.search(r"shopt\s+-s\s+globstar", text):  # `**` then recurses: read its words as the tool's own globs
            text = re.sub(r"""(?<![^\s=])([^\s'"]*\*\*[^\s'";&|]*)""", r"'\1'", text)
        keys = _step_keys(lines, at, i, key_indent)
        if any((s := re.match(r"\s*(?:-\s+)?shell:\s*['\"]?([\w./-]+)", lines[k])) and PYTHON.fullmatch(s[1])
               for k in keys):
            # `shell: python3 {0}`: the run is a Python script, read as a here-document, not shell lines
            text = f"python3 - <<'SLOPDR_PY'\n{text}\nSLOPDR_PY"
        cwd = _rebased(next((w for w in (_workdir(lines[k]) for k in keys) if w), None) or workdir, home)
        if cwd and OUTSIDE_REPO.match(cwd):
            continue  # a step run in another tree (`git worktree add /tmp/base`) reaches nothing here
        step_env = dict(env or {})
        for k in keys:
            if ENV_KEY.match(lines[k]):
                step_env.update(_env_map(lines, k))
        if raw is not None:  # each run step's text as written, for ci_evidence's reading of `if` and `||`
            raw.append(text)
        # `${{ env.CARGO }}` is the step's, job's or workflow's env value. ponytail: a later step's
        # `echo X=y >> $GITHUB_ENV` override is not read
        text = ENV_REF.sub(lambda g, env=step_env: env.get(g[1], g[0]), text)
        changed, arrays = _changed_dirs(text), _arrays(text)
        for cmd, d in tracked(split_commands(text, pipes=False), cwd, env=step_env):
            # an install runs nothing to check, except pnpm's install lifecycle scripts (task_runs follows them)
            if not INSTALL.match(cmd) or _pnpm_install(words_of(cmd)):
                out += [(_with_selection(_with_changed(c, changed), step_env), d) for c in _expanded(cmd, arrays)]
    return out


def yaml_fold(rows: list[str], indented: bool = False) -> str:
    """The lines of a folded YAML scalar (a `>` block's lines less its indentation, or the lines of a
    multi-line plain or quoted scalar) as YAML folds them: a line break between two text lines is a space, each
    empty line a line break; in a `>` block (indented=True) a more-indented line keeps its line breaks."""
    out, prev = "", None
    for row in rows:
        text = row.strip()
        if not text:
            out, prev = out + "\n", "empty"
            continue
        more = indented and row[:1] in " \t"
        sep = "" if prev in (None, "empty") else "\n" if more or prev == "more" else " "
        out, prev = out + sep + (row.rstrip() if more else text), "more" if more else "text"
    return out


def _closed(rows: list[str], quote: str) -> bool:
    """Whether the quoted scalar opened by the first row's quote is closed in rows (single: by an undoubled `'`;
    double: by an unescaped `"`)."""
    body = "\n".join(rows)[1:]
    return quote in (body.replace("''", "") if quote == "'" else re.sub(r"\\.", "", body))


def flow_scalar(value: str, lines: list[str], i: int, col: int) -> tuple[str, int]:
    """A plain or quoted YAML scalar whose first line is value (the text after its key) read
    on over lines[i:] while they are indented past col, folded, and the index after it (`run: cd frontend && npm
    ci &&` then `npm run check` on the next line). A quoted one ends at its closing quote (its quotes and the text
    after them kept, a trailing comment dropped); a plain one at a comment line or at a line that is a key or a
    list item (a nested node, never a scalar's line). An unclosed quoted one is value as written. ponytail: a
    double-quoted escaped line end (`\\` last) is folded as a space."""
    quote = value.strip()[:1] if value.strip()[:1] in "'\"" else ""
    rows, j = [value.strip() if quote else _uncomment(value)], i
    while j < len(lines) and not (quote and _closed(rows, quote)) and (
            not lines[j].strip() or _indent(lines[j]) > col):
        if not quote and lines[j].strip() and (lines[j].lstrip().startswith("#") or re.match(
                r"""\s*(?:-(?:\s|$)|[^\s#'"][^#]*?:(?:\s|$))""", lines[j])):
            break
        rows.append(lines[j] if quote else _uncomment(lines[j]))
        j += 1
    while len(rows) > 1 and not rows[-1].strip():
        rows.pop()
    if len(rows) == 1 or quote and not _closed(rows, quote):
        return (_yaml_value_text(rows[0]) if quote and len(rows) == 1 else value.strip() if quote else rows[0]), i
    text = yaml_fold(rows)
    return (_yaml_value_text(text) if quote else text), j


ARRAY_SET = re.compile(r"(?<![\w$])(\w+)=\(([^()]*)\)")


def _arrays(text: str) -> dict[str, list[str]]:
    """Each shell array a step sets (`e2e=(yarn workspace web playwright test)`), with every value it is set to
    (once per case arm)."""
    out: dict[str, list[str]] = {}
    for name, value in ARRAY_SET.findall(text):
        out.setdefault(name, []).append(value.strip())
    return out


def _expanded(cmd: str, arrays: dict[str, list[str]]) -> list[str]:
    """The command once per value of the array it expands whole (`"${e2e[@]}"`), else the command."""
    m = next((m for m in re.finditer(r'''"\$\{(\w+)\[@\]\}"''', cmd) if m[1] in arrays), None)
    if m is None:
        return [cmd]
    return [_inferred(cmd[:m.start()] + v + cmd[m.end():], cmd, f"`{m[1]}` set to `{v}`") for v in arrays[m[1]]]


# a changed-files list kept to some top directories (`git diff --name-only ... | grep -E '^(api|client)/.*\.ts$'`)
CHANGED_FILTER = re.compile(r"""\bgrep\b[^\n|]*?['"]\^\(?([\w.-]+(?:\|[\w.-]+)*)\)?/""")
ARRAY_WORD = re.compile(r"""(?<![^\s])"\$\{\w+\[@\]\}"(?!\S)""")


def _changed_dirs(text: str) -> list[str] | None:
    """The directories a step's changed-files list is kept to: one `git diff` and one grep for `^(a|b)/`, else None."""
    if "git diff" not in text or len(found := CHANGED_FILTER.findall(text)) != 1:
        return None
    return found[0].split("|")


def _with_changed(cmd: str, dirs: list[str] | None) -> str:
    """A command given the step's changed-files array (`"${FILES[@]}"`) with those files' directories in its place
    (ESLint on the changed files of api, client and packages reaches no other directory)."""
    if not dirs or not ARRAY_WORD.search(cmd):
        return cmd
    return _inferred(ARRAY_WORD.sub(" ".join(dirs), cmd), cmd, f"the changed files under {', '.join(dirs)}")


ENV_REF = re.compile(r"\$\{\{\s*env\.([\w-]+)\s*\}\}")
CHECKOUT_USES = re.compile(r"\s*(?:-\s+)?uses:\s*['\"]?actions/checkout@")


def _checkout_home(lines: list[str]) -> str | None:
    """The `path:` a job's actions/checkout of this repository (no `repository:`, or github.repository) puts the
    repo at, as written; None when it checks out at the workspace root."""
    for i, line in enumerate(lines):
        if not CHECKOUT_USES.match(line):
            continue
        col = len(line) - len(line.lstrip(" -"))  # the step's keys
        path, foreign = None, False
        for inner in lines[i + 1:]:
            if inner.strip() and not inner.lstrip().startswith("#") and _indent(inner) < col:
                break
            if m := re.match(r"\s*path:\s*(.*)", inner):
                path = _uncomment(m[1]).strip("'\"") or None
            elif m := re.match(r"\s*repository:\s*(.*)", inner):
                foreign = "github.repository" not in m[1]
        if path and not foreign:
            return path.rstrip("/")
    return None


def _rebased(cwd: str | None, home: str | None) -> str | None:
    """A working directory read from the repo's root when the job checked the repo out at home: home itself is the
    root (`working-directory` and the checkout `path` both `${{ env.GOPATH }}/src/...`)."""
    if not cwd or not home:
        return cwd
    c = cwd.strip().rstrip("/")
    return None if c == home else c[len(home) + 1:] if c.startswith(home + "/") else cwd


def _with_selection(cmd: str, env: dict[str, str]) -> str:
    """A tox or nox command that selects no env or session itself, with the flag added that selects what the
    environment sets for it (`TOX_ENV=lint` -> `tox -e lint`)."""
    for runner, (names, flag) in SELECTION_VARS.items():
        value = next((env[n] for n in names if n in env), None)
        if not value or not runs_token(cmd, runner):
            continue
        words = words_of(cmd)
        flags = ("-e", "--env") if runner == "tox" else ("-s", "-e", "--session", "--sessions")
        if any(w in flags or w.startswith(tuple(f + "=" for f in flags)) for w in words[:words.index("--")
                                                                                     if "--" in words else None]):
            return cmd
        if "--" in words and " -- " not in cmd:
            return cmd
        name = next(n for n in names if n in env)
        shown_value = (m[1].strip() if (m := re.fullmatch(r"\$\{\{(.*)\}\}", value)) else value)
        # before a `--`: what follows it is passed on (nox's posargs, tox's test command)
        rebuilt = cmd.replace(" -- ", f" {flag} {value} -- ", 1) if "--" in words else f"{cmd} {flag} {value}"
        return _inferred(rebuilt, cmd, f"{name} from env: selects `{shown_value}`")
    return cmd


# A command the audit rebuilt from a step (a selection taken from env: or the matrix) -> (the step's own text, what
# the audit inferred), so that reasons quote what the workflow file holds. ponytail: keyed by the rebuilt text,
# bounded like _PARSED
_INFERRED: dict[str, tuple[str, str]] = {}


CLIPPY_ACTIONS = ("actions-rs/clippy-check@", "giraffate/clippy-action@", "auguwu/clippy-action@",
                  "clechasseur/rs-clippy-check@")


def _action_dir(value: str | None) -> str | None:
    """An action's working-directory input as the step's directory (None: the repo root)."""
    d = posixpath.normpath(value.removeprefix("./")) if value and "$" not in value else None
    return None if d in (None, ".") else d


def _inferred(rebuilt: str, written: str, note: str) -> str:
    if len(_INFERRED) > 4096:
        _INFERRED.clear()
    before = _INFERRED.get(written)
    _INFERRED[rebuilt] = (before[0], f"{before[1]}, {note}") if before else (written, note)
    return rebuilt


def shown(cmd: str, tick: str = "`") -> str:
    """A CI command for a reason: as the workflow step writes it, then what the audit inferred, in parentheses."""
    if cmd in _INFERRED:
        written, note = _INFERRED[cmd]
        return f"{tick}{written}{tick} ({note})"
    return f"{tick}{cmd}{tick}"


# A job condition that never holds on a push or a pull request: `false`, or one other event (group 1, else "").
NEVER = re.compile(r"""if:\s*(?:\$\{\{\s*)?(?:false|github\.event_name\s*==\s*['"](\w+)['"])(?:\s*\}\})?\s*(?:#.*)?$""")
CONTINUE_ON_ERROR = re.compile(r"""(?:-\s+)?continue-on-error:\s*(?:true|'true'|"true")\s*(?:#.*)?$""")


def _blocks(lines: list[str], first: int) -> list[list[str]]:
    """Split lines into blocks, each starting at a meaningful line indented `first`; blank and comment lines
    stay with the block before them."""
    blocks = []
    for line in lines:
        if line.strip() and not line.lstrip().startswith("#") and _indent(line) == first:
            blocks.append([])
        if blocks:
            blocks[-1].append(line)
    return blocks


def _meaningful(lines: list[str]) -> list[str]:
    return [line for line in lines if line.strip() and not line.lstrip().startswith("#")]


def _default_workdir(lines: list[str], key: int) -> str | None:
    """`defaults: run: working-directory:` among lines whose keys are at column key."""
    for i, line in enumerate(lines):
        if _indent(line) == key and re.match(r"\s*defaults:\s*(#.*)?$", line):
            for inner in lines[i + 1:]:
                if inner.strip() and not inner.lstrip().startswith("#") and _indent(inner) <= key:
                    break
                if w := _workdir(inner):
                    return w
    return None


# A shell text that can exit non-zero: `exit <n>` or `false` anywhere, also inside `then exit 1; fi` on one line.
# One pattern for both users: _reraised (a later step failing the job on an outcome) and the diff gates in
# evidence.py (an `if` branch that exits). The single adapters.py module once defined FAILS twice and the
# second, this one, won at run time; the first (anchored at the end of a line) was dead and is gone.
FAILS = re.compile(r"\bexit\s+[1-9]\d*\b|(?<![\w-])false(?![\w-])")


def _reraised(own: list[str], later: list[tuple[list[str], list[str]]]) -> bool:
    """A `continue-on-error: true` step (its own keys) still gates: a later step of the job fails the job on its
    outcome (`if: steps.<id>.outcome == 'failure'` or `!= 'success'`, then a run that exits non-zero)."""
    sid = next((m[1] for k in own if (m := re.match(r"(?:-\s+)?id:\s*['\"]?([\w-]+)", k))), None)
    if sid is None:
        return False
    cond = re.compile(rf"""steps\.{re.escape(sid)}\.outcome\s*(?:==\s*['"]failure['"]|!=\s*['"]success['"])""")
    # or a later summary step hands the outcome to its script (`env: ESLINT: ${{ steps.eslint.outcome }}`) and can
    # exit non-zero, its script reading that variable and naming "failure" (a "Summarize static check
    # failures"). ponytail: a text match over the script, not what it does with the value
    handed = re.compile(rf"""^\s*([\w-]+):\s*['"]?\$\{{\{{\s*steps\.{re.escape(sid)}\.outcome\s*\}}\}}""")

    def reads(step: list[str]) -> bool:
        text = "\n".join(line for line in step if not line.lstrip().startswith("#"))
        return "failure" in text and any(re.search(rf"\$\{{?{re.escape(m[1])}\b", text)
                                         for line in step if (m := handed.match(line)))
    return any((any(re.match(r"(?:-\s+)?if:", k) and cond.search(k) for k in keys) or reads(step))
               and FAILS.search("\n".join(line.strip() for line in step if not line.lstrip().startswith("#")))
               for step, keys in later)


def _foreign_checkout(step: str) -> bool:
    """A step checks out another repository into the workspace root (`actions/checkout` with `repository:` and no
    `path:`): the job's commands then run on that tree, not this one."""
    repo = re.search(r"(?m)^\s*repository:\s*(.*)$", step)
    return (re.search(r"(?m)^\s*(?:-\s+)?uses:\s*['\"]?actions/checkout@", step) is not None and repo is not None
            and "github.repository" not in repo[1] and re.search(r"(?m)^\s*path:", step) is None)


def _jobs(lines: list[str]) -> tuple[list[tuple[list[str], str | None, bool]], int, int, list[str], list[str],
                                     list[tuple[list[str], str | None]]]:
    """Per job, the lines of it and its steps that can fail the build, with its default working directory and
    whether it has a job-level `if:`; how many jobs have such an `if:` and how many steps or jobs were left out
    for `continue-on-error: true`; the local workflows the unconditional and the conditional jobs call
    (job-level `uses: ./.github/workflows/<file>`); and the lines (with the default working directory) of the
    jobs and steps left out for `continue-on-error`. Read line by line; a file with no top-level `jobs:` is kept
    whole."""
    start = next((i for i, line in enumerate(lines) if re.match(r"jobs:\s*(#.*)?$", line)), None)
    top = _default_workdir(lines, 0)
    if start is None:
        return [(lines, top, False)], 0, 0, [], [], []
    body = []
    for line in lines[start + 1:]:
        if line.strip() and not line.lstrip().startswith("#") and _indent(line) == 0:
            break
        body.append(line)
    meaningful = _meaningful(body)
    if not meaningful:
        return [], 0, 0, [], [], []
    chunks, conditional, ignored, calls, conditional_calls, advisory = [], 0, 0, [], [], []
    for job in _blocks(body, _indent(meaningful[0])):
        inner = _meaningful(job[1:])
        key = _indent(inner[0]) if inner else 0
        keys = [line.strip() for line in inner if _indent(line) == key]
        if any(CONTINUE_ON_ERROR.match(k) for k in keys):
            ignored += 1
            advisory.append((job, _default_workdir(job[1:], key) or top))
            continue
        # a job-level `if:` (an empty-matrix or label guard) still runs the job for some changes: it counts,
        # marked conditional; unless it never runs on a push or a pull request
        cond = any(re.match(r"if:", k) for k in keys)
        conditional += cond
        if any(NEVER.match(k) and NEVER.match(k)[1] not in PUSH_OR_PR for k in keys):
            continue
        kept = []
        chunks.append((kept, _default_workdir(job[1:], key) or top, cond))
        (conditional_calls if cond else calls).extend(
            _uncomment(m[1]).strip("'\"")[2:] for k in keys
            if (m := re.match(r"uses:\s*(['\"]?[.$]/\.github/workflows/.*)", k)))
        i = next((n for n, line in enumerate(job) if _indent(line) == key and re.match(r"\s*steps:", line)), None)
        if i is None:
            kept += job
            continue
        # steps: the lines after `steps:` indented deeper, or at the same indent when they are list items
        end = i + 1
        while end < len(job) and (not job[end].strip() or job[end].lstrip().startswith("#")
                                  or _indent(job[end]) > key or job[end].lstrip().startswith("-")
                                  and _indent(job[end]) == key):
            end += 1
        kept += job[:i + 1] + job[end:]
        items = _meaningful(job[i + 1:end])
        steps = []
        for step in _blocks(job[i + 1:end], _indent(items[0])) if items else []:
            head = step[0]
            col = len(re.match(r"\s*(?:-\s+)?", head)[0])  # the column of the step's own keys
            own = [head.strip()] + [line.strip() for line in _meaningful(step[1:]) if _indent(line) == col]
            steps.append((step, own))
        if any(_foreign_checkout("\n".join(step)) for step, _ in steps):
            chunks.pop()  # its commands run on another repository's tree (a downstream project's tests)
            continue
        for n, (step, own) in enumerate(steps):
            # an action told to exit 0 whatever it finds (`args: --issues-exit-code=0`) is continue-on-error
            # golangci-lint-action given `args: --new-from-rev HEAD` too
            uses = next((k for k in own if re.match(r"(?:-\s+)?uses:", k)), None)
            soft = uses is not None and _never_fails(("golangci-lint " if "golangci-lint-action@" in uses else "")
                                                     + (_with_value(step, 1, col, "args") or ""))
            if (soft or any(CONTINUE_ON_ERROR.match(k) for k in own)) and not _reraised(own, steps[n + 1:]):
                ignored += 1
                advisory.append((step, chunks[-1][1]))
            else:
                kept += step
    return chunks, conditional, ignored, calls, conditional_calls, advisory


def _matrix(lines: list[str]) -> dict[str, list[str]]:
    """The values each key of a job's `strategy: matrix:` takes, from its lists (flow lists over several lines too)
    and its `include:` entries; a key with a value set by an expression is left out. Read line by line."""
    # ponytail: `exclude:` is not read, so a value it removes from every combination still counts
    s = next((i for i, line in enumerate(lines) if re.match(r"\s*strategy:\s*(#.*)?$", line)), None)
    m = None if s is None else next((i for i in range(s + 1, len(lines)) if _indent(lines[i]) > _indent(lines[s])
                                     and re.match(r"\s*matrix:\s*(#.*)?$", lines[i])), None)
    if m is None:
        return {}
    body = []
    for line in lines[m + 1:]:
        if line.strip() and not line.lstrip().startswith("#"):
            if _indent(line) <= _indent(lines[m]):
                break
            body.append(line)
    out, key, flow = {}, None, None
    for line in body:
        text = line.strip()
        if flow is not None:  # a flow list continued on the next lines
            flow[1] += " " + _uncomment(text)
            if "]" in text:
                out.setdefault(flow[0], []).extend(_items(flow[1]))
                flow = None
        elif _indent(line) == _indent(body[0]) and not text.startswith("-"):  # `- x` there is an item
            key, _, value = text.partition(":")
            key, value = key.strip(), _uncomment(value)
            if value.startswith("[") and "]" not in value:
                flow = [key, value]
            elif value and key not in ("include", "exclude"):
                out.setdefault(key, []).extend(_items(value))
        elif key == "include" and (fm := re.fullmatch(r"-\s*\{(.*)\}", _uncomment(text))):
            # a flow mapping entry (`- { name: "3.11", tox: py311 }`)
            # ponytail: split on commas, a quoted value holding a comma is cut
            for kv in re.finditer(r"([\w-]+)\s*:\s*([^,]+)", fm[1]):
                out.setdefault(kv[1], []).extend(_items(kv[2].strip()))
        elif key == "include" and (kv := re.match(r"(?:-\s+)?([\w-]+):\s*(.*)", text)) and _uncomment(kv[2]):
            out.setdefault(kv[1], []).extend(_items(kv[2]))
        elif key not in ("include", "exclude") and text.startswith("-"):
            out.setdefault(key, []).extend(_items(text[1:]))
    return {k: list(dict.fromkeys(v)) for k, v in out.items() if v and not any("${{" in x for x in v)}


def _matrix_rows(lines: list[str]) -> list[dict[str, str]] | None:
    """The combinations a job's `strategy: matrix:` runs, GitHub's way: the product of its key lists, each `include:`
    entry merged into every combination whose values it does not change, else added as its own; each `exclude:`
    entry first removes the combinations it matches. None when there is no matrix, or one the audit does not read
    whole (a value set by an expression, a nested value)."""
    s = next((i for i, line in enumerate(lines) if re.match(r"\s*strategy:\s*(#.*)?$", line)), None)
    m = None if s is None else next((i for i in range(s + 1, len(lines)) if _indent(lines[i]) > _indent(lines[s])
                                     and re.match(r"\s*matrix:\s*(#.*)?$", lines[i])), None)
    if m is None:
        return None
    body = []
    for line in _meaningful(lines[m + 1:]):
        if _indent(line) <= _indent(lines[m]):
            break
        body.append(line)
    if not body:
        return None
    keys: dict[str, list] = {}
    entries: dict[str, list[dict[str, str]]] = {"include": [], "exclude": []}
    key, item, stack, pending = None, None, [], None
    for line in body:
        text = _uncomment(line.strip())
        if key not in entries and item is not None and _indent(line) > _indent(body[0]) and not text.startswith(
                "-") and (kv := re.fullmatch(r"([\w-]+):\s*(.*)", text)):
            # a key of a list item that is a mapping (`PYTHON: [{VERSION: "3.14", OPENSSL: {TYPE: x}}]`): read
            # as `PYTHON.VERSION`, `PYTHON.OPENSSL.TYPE`
            ind = _indent(line)
            if pending and ind > stack[-1][0]:
                stack.append((ind, pending))
            while len(stack) > 1 and stack[-1][0] > ind:
                stack.pop()
            pending = None
            if kv[2]:
                item[stack[-1][1] + kv[1]] = kv[2].strip("'\"")
            else:
                pending = stack[-1][1] + kv[1] + "."
            continue
        item = None
        if _indent(line) == _indent(body[0]) and not text.startswith("-"):  # `- x` there is an item
            key, _, value = (p.strip() for p in text.partition(":"))
            if key in entries:
                if value:  # `include: ${{ fromJSON(...) }}`: not read
                    return None
            else:
                keys[key] = _items(value)
        elif key in entries:
            kv = re.fullmatch(r"(-\s+)?([\w-]+):\s*(.*)", text)
            if not kv or not kv[3] or kv[3][0] in "[{|>":
                return None
            if kv[1]:
                entries[key].append({})
            elif not entries[key]:
                return None
            entries[key][-1][kv[2]] = kv[3].strip("'\"")
        elif kv := re.fullmatch(r"-\s+([\w-]+):\s*(.*)", text):
            item, pending = {}, None
            stack = [(_indent(line) + len(text) - len(text[1:].lstrip()), key + ".")]
            keys[key].append(item)
            if kv[2]:
                item[key + "." + kv[1]] = kv[2].strip("'\"")
            else:
                pending = key + "." + kv[1] + "."
        elif text.startswith("-"):
            keys[key].extend(_items(text[1:]))
        else:
            return None
    include, exclude = entries["include"], entries["exclude"]
    values = [v for vs in keys.values() for x in vs for v in (x.values() if isinstance(x, dict) else [x])] + [
        v for row in include + exclude for v in row.values()]
    if any("${{" in v for v in values) or any(not vs for vs in keys.values()):
        return None
    rows = [{k: v for key, x in zip(keys, combo) for k, v in (x.items() if isinstance(x, dict) else [(key, x)])}
            for combo in itertools.product(*keys.values())] if keys else []
    # exclude applies before include: an entry removes each combination that matches it on all its keys
    rows = [r for r in rows if not any(all(r.get(k) == v for k, v in ex.items()) for ex in exclude)]
    base = list(rows)
    for extra in include:
        fits = [r for r in base if all(r[k] == v for k, v in extra.items() if k in keys)]
        if fits:
            for r in fits:
                r.update({k: v for k, v in extra.items() if k not in keys})
        else:
            rows.append(dict(extra))
    return rows or None


# a `${{ }}` term the audit evaluates per matrix row: `matrix.x`, a quoted string, `format('...{0}', term, ...)`
_EXPR_TERM = re.compile(r"""\s*(?:matrix\.([\w.-]+)|'([^']*)'|format\(\s*'([^']*)'((?:\s*,\s*(?:matrix\.[\w-]+|'[^']*'))*)\s*\))\s*""")


def _matrix_expr(expr: str, row: dict[str, str]) -> str | None:
    """The value of a `${{ }}` expression (its inside) for one matrix row: `||` alternatives of terms, each a
    matrix key (empty when the row does not set it), a quoted string, or `format(...)`; None when it holds anything
    else or comes out empty."""
    def term(t: str) -> str | None:
        m = _EXPR_TERM.fullmatch(t)
        if not m:
            return None
        if m[1] is not None:
            return row.get(m[1], "")
        if m[2] is not None:
            return m[2]
        args = [term(a) for a in re.findall(r"matrix\.[\w.-]+|'[^']*'", m[4])]
        return None if None in args else re.sub(r"\{(\d+)\}", lambda g: args[int(g[1])] if int(g[1]) < len(args)
                                                 else g[0], m[3])
    for alt in expr.split("||"):
        value = term(alt)
        if value is None:
            return None
        if value:
            return value
    return None


MATRIX_REF = re.compile(r"\$\{\{\s*matrix\.([\w.-]+)\s*\}\}")  # `matrix.PYTHON.NOXSESSION`: a mapping row's key
# the env (tox) or session (nox) a runner's selection flag names, `${{ }}` expressions kept whole
_SELECTION = re.compile(r"((?:^|\s)(?:-e|--env|-s|--sessions?)(?:\s+|=))((?:\$\{\{.*?\}\}|[^\s$'\"])+)")


def _with_matrix(cmd: str, matrix: dict[str, list[str]], rows: list[dict[str, str]] | None = None) -> str:
    """A tox or nox command whose env or session selection uses `${{ matrix.x }}`, with each value of x the job's
    matrix gives (tox: one comma list; nox: several names), when every reference is to a key the matrix lists; or
    a whole `${{ }}` expression over the matrix (`matrix.tox || format('py{0}', matrix.python)`) when every one of
    the job's matrix rows resolves it."""
    runner = re.search(r"(?<![\w-])([tn]ox)(?![\w-])", cmd)
    if not (matrix or rows) or not runner or "matrix." not in cmd:
        return cmd
    join = "," if runner[1] == "tox" else " "

    def expand(m: re.Match) -> str:
        refs = list(dict.fromkeys(MATRIX_REF.findall(m[2])))
        whole = re.fullmatch(r"\$\{\{(.*)\}\}", m[2])
        if whole and rows and "}}" not in whole[1] and not MATRIX_REF.fullmatch(m[2]):
            got = [_matrix_expr(whole[1], row) for row in rows]
            return m[0] if None in got else m[1] + join.join(dict.fromkeys(got))
        if not refs or "${{" in MATRIX_REF.sub("", m[2]) or any(r not in matrix for r in refs):
            return m[0]
        words = [m[2]]
        for r in refs:
            ref = re.compile(rf"\$\{{\{{\s*matrix\.{re.escape(r)}\s*\}}\}}")
            words = [ref.sub(lambda _, v=v: v, w) for w in words for v in matrix[r]]
        return m[1] + join.join(dict.fromkeys(words))
    out = _SELECTION.sub(expand, cmd)
    if out != cmd:
        gave = " ".join(m[2] for m in _SELECTION.finditer(out) if m[2] not in cmd)
        _inferred(out, cmd, f"which the job's matrix gives as {gave}")
    return out


def _per_row(cmd: str, cwd: str | None, rows: list[dict[str, str]] | None) -> list[tuple[str, str | None]]:
    """A run whose command or working directory still holds `${{ matrix.x }}`, once per distinct value the job's
    matrix rows give (`poe --directory ${{ matrix.package }} mypy`); as written when a row lacks a key,
    except a key of a mapping row (`matrix.PYTHON.NOXARGS`), which is empty there, as on GitHub."""
    refs = set(MATRIX_REF.findall(cmd + " " + (cwd or "")))
    if not refs or not rows or any(r not in row and "." not in r for row in rows for r in refs):
        return [(cmd, cwd)]
    out = []
    for row in rows:
        got = tuple(t and MATRIX_REF.sub(lambda g, row=row: row.get(g[1], ""), t) for t in (cmd, cwd))
        if got not in out:
            out.append(got)
            if got[0] != cmd:
                _inferred(got[0], cmd, "with " + ", ".join(f"matrix.{r} = {row.get(r, '')}" for r in sorted(refs)))
    return out


# Actions that commit a job's changes back (autofix.ci, git-auto-commit, add-and-commit, pre-commit.ci lite, a
# pull request of the changes), and benchmark actions whose `run:` is a benchmark, not the test suite (CodSpeed).
COMMIT_ACTION = re.compile(r"(?:autofix-ci/action|stefanzweifel/git-auto-commit-action|EndBug/add-and-commit"
                           r"|pre-commit-ci/lite-action|peter-evans/create-pull-request)@", re.IGNORECASE)
BENCH_ACTION = re.compile(r"CodSpeedHQ/action@", re.IGNORECASE)
# a linter or formatter run that rewrites the files (ruff/eslint/oxlint --fix, biome --write or --apply)
FIX_FLAG = re.compile(r"(?<![\w-])--(?:fix|fix-only|write|apply|apply-unsafe)(?![\w-])")
# a test runner run only for benchmarks (pytest-codspeed, pytest-benchmark)
BENCH_FLAG = re.compile(r"(?<![\w-])--(?:codspeed|benchmark-only)(?![\w-])")


def _commits(job: list[tuple[str, str | None]]) -> bool:
    """The job commits or pushes what it changed (a commit action, or `git commit` / `git push`), and no step fails
    it when something changed (`git diff --exit-code`, as a merge queue job can)."""
    def git(cmd: str, rx: str) -> bool:
        return any(re.match(rf"git\s+(?:-[Cc]\s+\S+\s+|-\S+\s+)*{rx}", seg) for seg in segments(cmd))
    return any(COMMIT_ACTION.match(cmd) or git(cmd, r"(?:commit|push)\b") for cmd, _ in job) and not any(
        git(cmd, r"diff\b.*\s--(?:exit-code|quiet)\b") for cmd, _ in job)


def _benchmark(job: list[tuple[str, str | None]]) -> bool:
    return any(BENCH_ACTION.match(cmd) for cmd, _ in job)


PATHS_FILTER = re.compile(r"""\s*(?:-\s+)?uses:\s*['"]?dorny/paths-filter@""")
OUTPUT_REF = re.compile(r"\$\{\{\s*steps\.([\w-]+)\.outputs\.([\w-]+)\s*\}\}")


def _filter_globs(lines: list[str]) -> dict[str, list[str] | None]:
    """A paths-filter `filters:` YAML: each filter's globs; None for one the audit does not read (anchors, change
    types, a single string)."""
    out: dict[str, list[str] | None] = {}
    name = None
    for line in _meaningful(lines):
        text = _uncomment(line.strip())
        if _indent(line) == _indent(_meaningful(lines)[0]):
            name, _, value = text.partition(":")
            name = name.strip().strip("'\"")
            out[name] = None if value.strip() else []
        elif name is not None and out.get(name) is not None and (m := re.fullmatch(
                r"-\s*(?:'([^']+)'|\"([^\"]+)\"|([^&*'\"\s:][^\s:]*))", text)):  # an unquoted `*x` is an alias
            out[name].append(m[1] or m[2] or m[3])
        elif name is not None:
            out[name] = None
    return {k: v or None for k, v in out.items()}


def _path_outputs(lines: list[str]) -> dict[str, tuple]:
    """`needs.<job>.outputs.<name>` -> the filter behind it, for each job output a dorny/paths-filter step sets:
    ("globs", globs), or ("file", path, filter) for filters kept in a file of the repo."""
    out = {}
    for job in _entries(_key_body(lines, "jobs")):
        jname = re.match(r"\s*([^\s:#]+)", job[0])[1].strip("'\"")
        filters = {}
        for step in _entries(_key_body(job[1:], "steps")):
            if not any(PATHS_FILTER.match(line) for line in step):
                continue
            sid = next((m[1] for line in step if (m := re.match(r"\s*(?:-\s+)?id:\s*['\"]?([\w-]+)", line))), None)
            at = next((i for i, line in enumerate(step) if re.match(r"\s*filters:", line)), None)
            if sid is None or at is None:
                continue
            value = _uncomment(step[at].split(":", 1)[1]).strip().strip("'\"")
            if value[:1] in "|>":
                body = [line for line in step[at + 1:] if not line.strip() or _indent(line) > _indent(step[at])]
                body = body[:next((i for i, line in enumerate(body) if line.strip() and _indent(line) <= _indent(
                    step[at])), len(body))]
                filters[sid] = ("globs", _filter_globs(body))
            elif value:
                filters[sid] = ("file", value)
        for line in _key_body(job[1:], "outputs") or []:
            if (m := re.match(r"\s*([\w-]+):\s*(.*)", line)) and (ref := OUTPUT_REF.fullmatch(
                    _uncomment(m[2]).strip().strip("'\""))) and ref[1] in filters:
                kind, *src = filters[ref[1]]
                out[f"needs.{jname}.outputs.{m[1]}"] = (
                    ("globs", src[0].get(ref[2])) if kind == "globs" else ("file", src[0], ref[2]))
    return out


def _job_gate(kept: list[str], outputs: dict[str, tuple]) -> list[list[tuple]] | None:
    """What a job's one-line `if:` needs to run, as alternatives (`||`), each the paths filters that must all match
    (`&&`); None when some alternative needs no paths filter, or the condition is not read (parentheses, `!`)."""
    if not outputs:
        return None
    col = _indent((_meaningful(kept[1:]) or [""])[0])
    cond = next((m[1] for line in kept[1:] if _indent(line) == col and (m := re.match(r"\s*if:\s*(.*)", line))), None)
    if cond is None:
        return None
    cond = _uncomment(cond).strip()
    if len(cond) > 1 and cond[0] in "'\"" and cond[-1] == cond[0]:
        cond = cond[1:-1]
    cond = re.sub(r"^\$\{\{(.*)\}\}$", r"\1", cond.strip()).strip()
    if re.search(r"[()!]", cond.replace("!=", "").replace("always()", "")):
        return None
    gate = []
    for alt in cond.split("||"):
        needs = []
        for term in alt.split("&&"):
            m = re.fullmatch(r"\s*(needs\.[\w-]+\.outputs\.[\w-]+)\s*(?:==\s*(['\"])true\2\s*)?", term)
            if m and m[1] in outputs:
                needs.append(outputs[m[1]])
        if not needs:
            return None
        gate.append(needs)
    return gate


def _braces(glob: str) -> list[str]:
    """picomatch's brace expansion (`a/{b,c}/**` -> `a/b/**`, `a/c/**`), nested braces too."""
    m = re.search(r"\{([^{}]*)\}", glob)
    if not m:
        return [glob]
    return [g for alt in m[1].split(",") for g in _braces(glob[:m.start()] + alt + glob[m.end():])]


# Job conditions that hold only on a deploy, a tag or a manual run: a
# manual, release or scheduled event, a commit-message marker (`[deploy]`), a tag ref
DEPLOY_TERM = re.compile(r"""(?:github\.event_name\s*==\s*['"](?:workflow_dispatch|release|schedule|repository_dispatch|"""
                         r"""workflow_run|deployment)['"]|contains\(\s*github\.event\.head_commit\.message\s*,|"""
                         r"""startsWith\(\s*github\.ref\s*,\s*['"]refs/tags/|github\.ref_type\s*==\s*['"]tag['"]|"""
                         r"""github\.event\.action\s*==\s*['"](?:published|released|created)['"])""")


def _top_split(text: str, op: str) -> list[str]:
    """The parts of an expression between the operator op outside parentheses and quotes."""
    out, depth, quote, cur, i = [], 0, None, "", 0
    while i < len(text):
        c = text[i]
        if quote:
            quote = None if c == quote else quote
        elif c in "'\"":
            quote = c
        elif c in "([":
            depth += 1
        elif c in ")]":
            depth -= 1
        elif depth == 0 and text.startswith(op, i):
            out.append(cur)
            cur, i = "", i + len(op)
            continue
        cur += c
        i += 1
    return out + [cur]


def _deploy_only(kept: list[str]) -> bool:
    """The job's own `if:` holds only on a deploy, tag or manual condition: each `||` alternative has a
    `&&` term that is one (DEPLOY_TERM, not negated). Such a job gates no change, and what it runs holds no gate
    unknown."""
    col = _indent((_meaningful(kept[1:]) or [""])[0])
    at = next((k for k, line in enumerate(kept) if k and _indent(line) == col and re.match(r"\s*if:", line)), None)
    if at is None:
        return False
    value = kept[at].split("if:", 1)[1]
    if re.match(r"\s*[|>][-+0-9]*\s*(#.*)?$", value):
        text = " ".join(r.strip() for r in itertools.takewhile(
            lambda line: not line.strip() or _indent(line) > col, kept[at + 1:]))
    else:
        text = flow_scalar(value, kept, at + 1, col)[0]
    text = re.sub(r"^\s*['\"]?\s*\$\{\{|\}\}\s*['\"]?\s*$", "", text.strip()).strip()

    def wrapped(t: str) -> bool:  # `( ... )` with the first parenthesis closing last
        depth = 0
        for i, c in enumerate(t):
            depth += (c == "(") - (c == ")")
            if depth == 0:
                return i == len(t) - 1 and t[0] == "("
        return False

    def holds(expr: str) -> bool:
        return all(any(wrapped(t := part.strip()) and holds(t[1:-1]) or DEPLOY_TERM.match(t)
                       for part in _top_split(alt, "&&")) for alt in _top_split(expr, "||"))
    return bool(text) and holds(text)


def _gate_sees(repo: Path, listed: frozenset[str], gate: list[list[tuple]] | None, owned: list[str]) -> bool:
    """A paths-filter gate lets its job run for a change to some owned file; a filter not read lets it run."""
    if gate is None:
        return True
    for needs in gate:
        ok = True
        for src in needs:
            globs = src[1]
            if src[0] == "file":
                lines, _ = _script(repo, src[1]) if src[1] in listed else (None, "")
                globs = _filter_globs(lines).get(src[2]) if lines else None
            if globs is not None and not _paths_match([b for g in globs for b in _braces(g)], owned):
                ok = False
        if ok:
            return True
    return False


def parse_workflow(text: str) -> dict:
    """What the audit reads from a workflow: the commands of the steps that can fail the build (all of them, and
    split into the (command, working directory) runs of unconditional jobs and of jobs with a job-level `if:`),
    its triggers, how many `if:` jobs it has and how many jobs and steps were left out for `continue-on-error:
    true`, and the local workflows its unconditional and conditional jobs call."""
    lines = _block_style(text.splitlines())
    chunks, conditional, ignored, calls, conditional_calls, advisory = _jobs(lines)
    triggers = _triggers(lines)
    top = _own_env(lines[:next((i for i, line in enumerate(lines) if re.match(r"jobs:", line)), len(lines))], 0)
    texts: list[list[str]] = [[] for _ in chunks]
    jobs = [([run for cmd, d in _steps(kept, workdir, {**top, **_own_env(kept, key)}, raw, job=True)
              for run in _per_row(_with_matrix(cmd, matrix, rows), d, rows)], cond)
            for (kept, workdir, cond), raw in zip(chunks, texts, strict=True)
            for matrix, rows in [(_matrix(kept), _matrix_rows(kept))]
            for key in [_indent((_meaningful(kept[1:]) or [""])[0])]]
    # a job that commits what it changed is judged once its scripts are followed (_gating); a benchmark job is none
    runs = [(r, cond) for job, cond in jobs if not _commits(job) and not _benchmark(job) for r in job]
    # per counted job: its runs, whether it has a job-level `if:`, and whether it declares `services:` (a database
    # container its commands can run against)
    per_job = [(job, cond, any(_indent(line) == _indent((_meaningful(kept[1:]) or [""])[0])
                               and re.match(r"\s*services:", line) for line in kept[1:]), raw)
               for (job, cond), (kept, _, _), raw in zip(jobs, chunks, texts, strict=True)
               if not _commits(job) and not _benchmark(job)]
    # per counted conditional job, in conditional_runs' order: what changes it runs for (a paths-filter gate) and
    # its runs
    outputs = _path_outputs(lines)
    gated = [(_job_gate(kept, outputs), job) for (job, cond), (kept, _, _) in zip(jobs, chunks, strict=True)
             if cond and not _commits(job) and not _benchmark(job)]
    # in gated's order: whether the job runs only on a deploy, tag or manual condition (_deploy_only)
    deploy = [_deploy_only(kept) for (job, cond), (kept, _, _) in zip(jobs, chunks, strict=True)
              if cond and not _commits(job) and not _benchmark(job)]
    return {"service_runs": [r for job, _, svc, _ in per_job if svc for r in job], "jobs": per_job,
            "commands": [cmd for job, _ in jobs for cmd, _ in job], "runs": [r for r, cond in runs if not cond],
            "conditional_runs": [r for r, cond in runs if cond], "triggers": triggers,
            "gated": gated if any(g is not None for g, _ in gated) else [],
            "deploy_jobs": [(d, job) for d, (_, job) in zip(deploy, gated, strict=True)] if any(deploy) else [],
            "committing": [(job, cond) for job, cond in jobs if _commits(job) and not _benchmark(job)],
            "ignored": _triggers(lines, "paths-ignore"),
            # pushed tags only (a release or docs build), no branch push and no pull request
            "tag_only": not any(t in triggers for t in PUSH_OR_PR if t != "push") and "push" in triggers
            and bool(_triggers(lines, "tags").get("push")) and not _triggers(lines, "branches").get("push"),
            # its push trigger fires on tags only: a release, after the merge
            "tag_push": bool(_triggers(lines, "tags").get("push")) and not _triggers(lines, "branches").get("push"),
            "conditional": conditional, "continue_on_error": ignored, "calls": calls,
            # the runs of the jobs and steps marked continue-on-error: they run, and never fail the build
            "advisory_runs": [r for step, wd in advisory for r in _steps(step, wd, top)],
            "conditional_calls": conditional_calls, "call_inputs": _call_inputs(text.splitlines())}


def _call_inputs(lines: list[str]) -> dict[str, list[dict[str, str]]]:
    """Per local workflow a job calls (`uses: ./.github/workflows/x.yml`), the `with:` inputs it passes, once per
    row of the job's matrix (`working-directory: ${{ matrix.working-directory }}`)."""
    out: dict[str, list[dict[str, str]]] = {}
    for job in _entries(_key_body(_block_style(lines), "jobs")):
        body = job[1:]
        col = _indent((_meaningful(body) or [""])[0])
        uses = next((m[1] for line in body if _indent(line) == col and (m := re.match(
            r"""\s*uses:\s*['"]?\./(\.github/workflows/[^\s'"#]+)""", line))), None)
        if not uses:
            continue
        given = _key_body(body, "with") or []
        top = _indent((_meaningful(given) or [""])[0])
        values = {m[1]: _uncomment(m[2]).strip().strip("'\"") for line in given
                  if _indent(line) == top and (m := re.match(r"\s*([\w-]+):\s*(.*)", line))}
        for row in _matrix_rows(job) or [{}]:
            out.setdefault(uses, []).append(
                {k: MATRIX_REF.sub(lambda g, row=row: row.get(g[1], g[0]), v) for k, v in values.items()})
    return out


def _key_body(lines: list[str], key: str) -> list[str] | None:
    """The lines under the first `key:` at the shallowest column of lines, or None when there is none."""
    meaningful = _meaningful(lines)
    col = _indent(meaningful[0]) if meaningful else 0
    for i, line in enumerate(lines):
        if _indent(line) == col and re.match(rf"\s*(?:-\s+)?{key}:\s*(#.*)?$", line):
            out = []
            for inner in lines[i + 1:]:
                if inner.strip() and not inner.lstrip().startswith("#") and _indent(inner) <= col:
                    break
                out.append(inner)
            return out
    return None


def _entries(lines: list[str] | None) -> list[list[str]]:
    meaningful = _meaningful(lines or [])
    return _blocks(lines, _indent(meaningful[0])) if meaningful else []


def _yaml_value_text(raw: str) -> str:
    """A YAML value without its trailing comment; a `#` inside quotes is kept."""
    quote = None
    for i, ch in enumerate(raw):
        if quote:
            quote = None if ch == quote else quote
        elif ch in "'\"" and (i == 0 or raw[i - 1] in " [{,:-"):
            quote = ch
        elif ch == "#" and (i == 0 or raw[i - 1] in " \t"):
            return raw[:i].strip()
    return raw.strip()


@cache
def _github_rx(glob: str) -> re.Pattern:
    rx = ""
    for token in re.findall(r"\*\*/|\*\*|\*|\?|[^*?]+", glob):
        rx += {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}.get(token) or re.escape(token)
    return re.compile(rx)


def github_glob(glob: str, path: str) -> bool:
    """GitHub's filter glob: `*` and `?` stop at `/`, `**` crosses it."""
    return _github_rx(glob).fullmatch(path) is not None


def _paths_match(globs: list[str], owned: list[str]) -> bool:
    """True when some owned file is included by the globs; a later `!glob` excludes again, as GitHub does."""
    for f in owned:
        hit = False
        for g in globs:
            if g.startswith("!"):
                hit = hit and not github_glob(g[1:], f)
            elif github_glob(g, f):
                hit = True
        if hit:
            return True
    return False


ACTION = re.compile(r"[\w.-]+/[\w./-]+@\S+|docker://\S+")
FLAKE8_ACTIONS = ("julianwachholz/flake8-action@", "py-actions/flake8@", "TrueBrain/actions-flake8@")


def _pnpm_install(words: list[str]) -> bool:
    """A plain `pnpm install` / `pnpm i`: no package named, lifecycle scripts on, not filtered or moved."""
    args = [w for w in words[1:] if not w.startswith("-")]
    return posixpath.basename(words[0]) == "pnpm" and args in (["install"], ["i"]) and not any(
        w.partition("=")[0] in ("--ignore-scripts", "--filter", "-F", "--prefix", "-C", "--dir") for w in words)
