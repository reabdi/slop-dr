"""Shell command parsing: split a CI command into the simple commands it runs and find the tool each runs."""
import itertools
import posixpath
import re
import shlex
from functools import cache

INSTALL = re.compile(r"(?:sudo\s+)?(?:(?:pip3?|python3?\s+-m\s+pip|uv\s+pip|uv\s+tool|uv\s+python|pipx|cargo|apt|apt-get|brew)"
                     r"\s+(?:-\S+\s+)*install|(?:npm|pnpm|yarn|bun|nub)\s+(?:-\S+\s+)*(?:install|add|ci|i)"
                     # a Go tool fetched by module path (`go install golang.org/x/vuln/cmd/govulncheck@latest`); a local
                     # `go install ./...` compiles the repo's own packages, so it stays
                     r"|go\s+(?:install|get)\s+(?:-\S+\s+)*[\w-]+(?:\.[\w-]+)+/\S*"
                     # an installer piped from the network into a shell (`curl -fsS https://x/install | bash`)
                     r"|(?:curl|wget)\s[^|]*\|\s*(?:sudo\s+(?:-\S+\s+)*)?(?:ba|z)?sh(?:\s.*)?$)(?!\S)")
PUSH_OR_PR = ("push", "pull_request", "pull_request_target", "merge_group")  # a merge queue gates too

# --- Command position: a tool counts only where it is the command being run. ---
SHELL_WORDS = {"if", "then", "else", "elif", "do", "while", "until", "!", "{", "(", "exec", "command", "nohup"}
# Launchers: words that run the command after them (design section 1), each with the flags that take a value.
LAUNCHERS = {("uv", "run"): {"--with", "--python", "-p", "--extra", "--group", "--package", "--directory",
                             "--project", "--env-file", "--with-requirements", "--index", "--only-group"},
             ("uvx",): {"--from", "--with", "--python", "-p", "--index"},
             ("poetry", "run"): {"-C", "--directory", "-P", "--project"}, ("pipx", "run"): {"--spec", "--python"},
             # ponytail: a Pipfile [scripts] entry of the same name would run instead; not read
             ("pipenv", "run"): {"--python"},
             ("hatch", "run"): set(), ("pdm", "run"): {"-p", "--project"}, ("npx",): {"-p", "--package"},
             ("npm", "exec"): {"-p", "--package", "-w", "--workspace"},
             ("pnpm", "exec"): {"-C", "--dir", "--filter", "-F"}, ("pnpm", "dlx"): {"--package"},
             ("pnpx",): {"--package"},  # pnpm's `pnpm dlx` under its own name
             ("yarn", "dlx"): {"-p", "--package"}, ("yarn", "exec"): set(), ("bunx",): {"-p", "--package"},
             ("bun", "x"): {"-p", "--package"}, ("nub", "exec"): set(), ("cargo",): set(), ("time",): {"-f", "-o"},
             ("xvfb-run",): {"-n", "--server-num", "-s", "--server-args", "-e", "--error-file", "-f", "--auth-file",
                             "-p", "--xauth-protocol"},
             ("sudo",): {"-u", "--user", "-g", "--group"}, ("env",): {"-u", "--unset", "-C", "--chdir"},
             ("cross-env",): set(),  # `cross-env A=1 nest start`: env for any shell
             ("dotenv",): {"-e", "-v", "-p"},  # dotenv-cli: `dotenv -e .env -- <command>`
             ("sfw",): set(),  # Socket Firewall: runs the command with its package downloads checked
             # JavaScript coverage wrappers: `c8 node --test`, `nyc mocha`
             ("c8",): {"-r", "--reporter", "-x", "--exclude", "-n", "--include", "-o", "--reports-dir", "--report-dir",
                       "--temp-directory", "--src", "-e", "--extension", "-c", "--config", "--lines", "--functions",
                       "--branches", "--statements"},
             ("nyc",): {"-r", "--reporter", "-x", "--exclude", "-n", "--include", "--report-dir", "-t", "--temp-dir",
                        "-e", "--extension", "-i", "--require", "--nycrc-path", "--cwd", "--lines", "--functions",
                        "--branches", "--statements"},
             ("coverage", "run"): {"--source", "--rcfile", "--include", "--omit", "--concurrency", "--context",
                                   "--data-file", "--debug"}}
# Package managers that also run a binary by its name (`pnpm eslint .`, `yarn tsc`): read through for tools only.
BIN_RUNNERS = {"yarn", "pnpm", "bun"}
PYTHON = re.compile(r"(?:.*/)?(?:python[\d.]*|py|pypy[\d.]*)(?:\.exe)?|\$.*")
SCRIPT_RUNNERS = re.compile(r"(?:.*/)?(?:python[\d.]*|node|bash|sh)")


def words_of(cmd: str) -> list[str]:
    return list(_words(cmd))


# ponytail: CI text is re-read for every component and tool, so the pure command parsers are memoized on their
# string arguments (each public one returns a fresh list, so no caller can change a cached result); unbounded is
# fine for one audit's commands
@cache
def _words(cmd: str) -> tuple[str, ...]:
    try:
        return tuple(shlex.split(cmd))
    except ValueError:
        return tuple(cmd.split())


HEREDOC = re.compile(r"<<-?\s*(['\"]?)([\w.-]+)\1")
# command with a here-document -> every body it was seen with. ponytail: process-wide, so one process auditing
# several repos reads a command's script as unsafe when any repo's is: never a pass, at worst an unknown
HEREDOC_BODIES: dict[str, set[str]] = {}
# third-party action -> True while every workflow job it was seen in has no actions/checkout step: it reads no file of
# the repo, so it can run no check on the repo's code (a CLA Assistant). ponytail: process-wide like
# HEREDOC_BODIES, so one checkout job anywhere makes the action opaque again: never a pass, at worst an unknown
BARE_ACTIONS: dict[str, bool] = {}


def split_commands(text: str, pipes: bool = True, span: bool = True) -> list[str]:
    cmds, bodies = _split_commands(text, pipes, span)
    for owner, body in bodies:  # every body a command was seen with this audit: _harmless reads inline scripts
        HEREDOC_BODIES.setdefault(owner, set()).add(body)
    return list(cmds)


@cache
def _split_commands(text: str, pipes: bool, span: bool) -> tuple[tuple[str, ...], tuple[tuple[str, str], ...]]:
    """The commands of a shell text, split on line breaks, `&&`, `||`, `;` and (with pipes) `|`, outside quotes and
    `$( )`. A quoted string may span lines, unless the text leaves a quote open (an apostrophe in prose): then each
    line's quotes end with it. The body of a here-document is data, not commands: it is dropped."""
    out, lines, i, cur, quote, bodies, ops = [], text.replace("\\\n", " ").split("\n"), 0, [], None, [], []
    in_case = False  # inside `case ... in` ... `esac`
    while i < len(lines):
        line, depth, j, group = lines[i], 0, 0, 0
        i += 1
        while j < len(line):
            c, step = line[j], 1
            if quote:
                quote = None if c == quote else quote
                step += c == "\\" and quote == '"'
            elif c in "'\"`":
                quote = c
            elif c == "\\":
                step = 2
            elif line.startswith("${{", j) and (end := line.find("}}", j)) > 0:
                step = end + 2 - j  # a workflow expression is one word: its `||` is not the shell's
            elif line.startswith(("((", "[["), j) and (j == 0 or line[j - 1] in " \t;&|!(") and not depth:
                group, step = group + 1, 2  # `(( a && b ))`, `[[ a && b ]]` are one test
            elif group and line.startswith(("))", "]]"), j) and not depth:
                group, step = group - 1, 2
            elif line.startswith("$(", j):
                depth, step = depth + 1, 2
            elif c == ")" and depth:
                depth -= 1
            elif group:
                pass
            elif not depth and c == "|" and not line.startswith("||", j) and (in_case or CASE_OPEN.search(
                    "".join(cur))) and CASE_HEAD.search("".join(cur)) and CASE_TAIL.match(line, j + 1):
                pass  # a case pattern's alternatives (`auto|standard)`), no pipe
            elif not depth and (line.startswith(("&&", "||"), j) or c == ";" or pipes and c == "|"):
                in_case = (in_case or bool(CASE_OPEN.search("".join(cur)))) and not ESAC.search("".join(cur))
                out.append("".join(cur))
                ops.append(line[j:j + 2] if line.startswith(("&&", "||"), j) else c)
                cur, step = [], 1 + line.startswith(("&&", "||"), j)
                j += step
                continue
            cur.append(line[j:j + step])
            j += step
        if quote and span:
            cur.append("\n")
            continue
        in_case = (in_case or bool(CASE_OPEN.search("".join(cur)))) and not ESAC.search("".join(cur))
        out.append("".join(cur))
        ops.append("\n")
        cur, quote = [], None
        if m := HEREDOC.search(line):
            start = i
            while i < len(lines) and lines[i].strip() != m[2]:
                i += 1
            owner = next((s.strip() for s in reversed(out) if "<<" in s), None)
            if owner:
                bodies.append((owner, "\n".join(lines[start:i])))
            i += 1
    if quote:
        return _split_commands(text, pipes, False)
    return tuple(s for s in map(_unparened, _subshells(_can_fail(out, ops))) if s), tuple(bodies)


CASE_LABEL = re.compile(r"\s*[^\s()]+\)\s*")  # `drizzle-orm)`, `*)`: a case pattern, not a command
# A pattern of alternatives (`success:true:success | success:false:skipped) ;;`), inside a case
CASE_ALTS = re.compile(r"\s*\(?\s*[^\s()|]+(?:\s*\|\s*[^\s()|]+)+\s*\)\s*")
# a case arm's pattern before its command on the same line (`e2e-web) run=(yarn test) ;;`), alternatives
# too (`a|b)`), inside `case ... in` ... `esac`
CASE_ARM = re.compile(r"\s*\(?\s*[^\s()|]+(?:\s*\|\s*[^\s()|]+)*\s*\)\s+")
CASE_OPEN = re.compile(r"case\s.*\sin")
# a case pattern so far (`case "$P" in auto`, or one word after `;;`) and the rest of it up to its `)`
CASE_HEAD = re.compile(r"""(?:\bin\s+|^\s*\(?\s*)[^\s()|;'"]*\s*$""")
CASE_TAIL = re.compile(r"""\s*[^\s()|;'"]+(?:\s*\|\s*[^\s()|;'"]+)*\s*\)""")
ESAC = re.compile(r"(?<![\w-])esac(?![\w-])")


def _subshells(cmds: list[str]) -> list[str]:
    """The commands with a `cd` inside parentheses read as `pushd` and the closing parenthesis as `popd`: a subshell's
    directory change ends with it (`(cd .. && pnpm test)` in one case branch moved the next branch's run to
    the root). A case pattern outside a subshell is dropped, also the one before a command on its arm's line."""
    out, opened, cases = [], [], 0  # per open subshell, how many times it moved; open case statements
    for c in cmds:
        s = c.strip()
        if CASE_OPEN.fullmatch(s):
            cases += 1
        elif s == "esac":
            cases = max(cases - 1, 0)
        elif cases and not opened and not s.startswith("((") and (m := CASE_ARM.match(s)):
            c = s = s[m.end():]
        while s.startswith("(") and not s.startswith("(("):
            s = s[1:].lstrip()
            opened.append(0)
        if not opened and (CASE_LABEL.fullmatch(s) or cases and CASE_ALTS.fullmatch(s)):
            out.append("")
            continue
        if opened and re.match(r"cd(?:\s|$)", s):
            c, opened[-1] = "pushd" + s[2:], opened[-1] + 1
        out.append(c)
        while s.endswith(")") and s.count(")") > s.count("(") and opened:
            s = s[:-1].rstrip()
            out += ["popd"] * opened.pop()
    return out


# what always succeeds after `||`: the commands before it in the same and-or list can never fail the step
NEVER_FAILS = re.compile(r"(?:true|:|echo|printf|exit\s+0)(?![\w-])")
# a linter told to exit 0 whatever it finds (ruff check, flake8, pylint): it can never fail, like `|| true`
# golangci-lint's `--issues-exit-code=0` too
EXIT_ZERO = re.compile(r"(?<!\S)(?:--exit-zero(?![\w-])|--issues-exit-code[=\s]+['\"]?0(?![\w.-]))")
# golangci-lint told to report only issues in uncommitted changes (`--new`) or in changes since HEAD: a CI checkout has
# none, so it can never fail (a hook script that runs `golangci-lint run --new-from-rev HEAD`). A rev other than
# HEAD (`origin/main`), --new-from-patch, --new-from-merge-base and the action's only-new-issues lint a pull
# request's changed lines, which can fail: still a gate
NEW_ONLY = re.compile(r"(?<!\S)(?:--new(?:=true)?|--new-from-rev[=\s]+['\"]?(?:HEAD|@)['\"]?)(?!\S)")


def _never_fails(c: str) -> bool:
    return bool(EXIT_ZERO.search(c) or "golangci-lint" in c and NEW_ONLY.search(c))


def _can_fail(out: list[str], ops: list[str]) -> list[str]:
    """The commands, those before a `|| true` (`|| echo ...`, `|| exit 0`) in the same and-or list and those run with
    `--exit-zero` behind `true # `:
    that list exits 0 whatever they do, so they run no check that can fail (`grep ... || true | cut ...
    > file`). ponytail: kept as text, so a pattern search still sees a step that only has to run (a regenerate step
    before `git diff --exit-code`); a command in command position, which credits a tool, is `true`"""
    # a `bash -c '...'` string is split later, so its own commands are judged then
    keep, start = [f"true # {c.strip()}" if _never_fails(c) and not c.startswith("true # ")
                   and not re.match(r"\s*(?:\S*/)?(?:ba)?sh\s+-", c) else c for c in out], 0
    for n, op in enumerate(ops):
        if op == "||" and n + 1 < len(out) and NEVER_FAILS.match(out[n + 1].strip()):
            keep[start:n + 1] = [f"true # {c.strip()}" if c.strip() and not c.startswith("true # ") else c
                                 for c in keep[start:n + 1]]
        if op in (";", "&", "\n"):
            start = n + 1
    # a script whose last command is `exit 0` (`lint; exit 0`) exits 0 whatever ran before it. ponytail: a GitHub
    # Actions step's default `bash -e` stops at the first failure first; read as no gate (a false fail, not a pass)
    last = next((n for n in range(len(out) - 1, -1, -1) if out[n].strip()), None)
    if last and re.fullmatch(r"exit\s+0", out[last].strip()) and ops[last - 1] in (";", "\n"):
        keep[:last] = [f"true # {c.strip()}" if c.strip() and not c.startswith("true # ") else c for c in keep[:last]]
    # `tests; true` written on one line swallows the line's failures the same way. ponytail:
    # that line only; under `bash -e` a failure stops the step before the `true`, so this too errs to no gate
    for n in range(1, len(out)):
        if out[n].strip() in ("true", ":") and ops[n - 1] == ";" and (n + 1 == len(out) or ops[n] == "\n"):
            first = next((i + 1 for i in range(n - 1, -1, -1) if ops[i] == "\n"), 0)
            keep[first:n] = [f"true # {c.strip()}" if c.strip() and not c.startswith("true # ") else c
                             for c in keep[first:n]]
    return keep


def _unparened(seg: str) -> str:
    """A command without the subshell parentheses the split left on it: `(echo hi` and `exit 1)`."""
    seg = seg.strip()
    while seg.startswith("(") and not seg.startswith("(("):
        seg = seg[1:].lstrip()
    while seg.endswith(")") and seg.count(")") > seg.count("("):
        seg = seg[:-1].rstrip()
    return seg


def segments(cmd: str) -> list[str]:
    """The simple commands of a compound command: split on `&&`, `||`, `;`, `|`, and line breaks; a `bash -c` or
    `sh -c` string is read as the commands it holds."""
    return list(_segments(cmd))


@cache
def _segments(cmd: str) -> tuple[str, ...]:
    out = []
    for seg in split_commands(cmd):
        words = words_of(seg) if re.match(r"(?:\S*/)?(?:ba)?sh\s+-", seg) else []
        if not words and " -c " in seg and (m := re.match(r"\s*(\S+)\s", seg)) and WAIT_WRAPPER.fullmatch(
                posixpath.basename(m[1])):
            # The shell string behind a wrapper (`timeout 600 sh -c 'until ...; done'`)
            got = _launched(words_of(seg))
            words = got[0] if got and re.fullmatch(r"(?:.*/)?(?:ba)?sh", got[0][0]) else []
        at = next((i for i, w in enumerate(words[1:], 1) if re.fullmatch(r"-[a-z]*c[a-z]*", w)), None)
        out += segments(words[at + 1]) if at is not None and at + 1 < len(words) else [seg]
    return tuple(out)


def _bare(words: list[str]) -> list[str]:
    """A simple command's words without leading shell keywords and `VAR=value` assignments."""
    i = 0
    while i < len(words) and (words[i] in SHELL_WORDS or re.fullmatch(r"\w+\+?=.*", words[i])):
        i += 1
    return words[i:]


def _unassigned(cmd: str) -> str:
    """A simple command without its leading `VAR=value` assignments, read as the shell does: a value may hold
    quotes and `$( )` with spaces (`v=$(cat "a b")`)."""
    while m := re.match(r"\s*\w+\+?=", cmd):
        j, quote, depth = m.end(), None, 0
        while j < len(cmd) and (quote or depth or not cmd[j].isspace()):
            c = cmd[j]
            if quote:
                quote = None if c == quote else quote
            elif c in "'\"`":
                quote = c
            elif c in "({":  # `$( )`, an array `( )`, `${ }` and a workflow expression `${{ }}` hold spaces
                depth += 1
            elif c in ")}" and depth:
                depth -= 1
            j += 1
        cmd = cmd[j:]
    return cmd


WAIT_WRAPPER = re.compile(r"g?timeout|[\w.-]*retry[\w.-]*")
DURATION = re.compile(r"\d+(?:\.\d+)?[smhd]?")


def _launched(words: list[str]) -> tuple[list[str], str] | None:
    """The words a launcher at the start of words runs, and the launcher's first word, or None."""
    if not words:
        return None
    if PYTHON.fullmatch(words[0]):  # python -m <module>, after python's own flags
        i = 1
        # -m may close a cluster of python's flags that take no value (`python -Im pytest`)
        while i < len(words) and words[i].startswith("-") and not re.fullmatch(r"-[bBdEiIOPqsSuv]*m", words[i]):
            i += 1 + (words[i] in ("-W", "-X"))
        return (words[i + 1:], "python") if i + 1 < len(words) and re.fullmatch(
            r"-[bBdEiIOPqsSuv]*m", words[i]) else None
    if WAIT_WRAPPER.fullmatch(posixpath.basename(words[0])):
        # A retry or timeout wrapper (`kit-retry 3 5 bun install`, `timeout 25m pnpm nx ...`)
        # runs the command after its own flags and its counts or durations
        i = 1
        while i < len(words) and (words[i].startswith("-") or DURATION.fullmatch(words[i])):
            i += 1 + (words[i] in ("-k", "--kill-after", "-s", "--signal"))
        return (words[i:], posixpath.basename(words[0])) if i < len(words) else None
    if (got := _container_cmd(words)) is not None:
        return got, "docker"
    if (got := _find_exec(words)) is not None:
        return got, "find"
    for launcher, valued in LAUNCHERS.items():
        n = len(launcher)
        if tuple(posixpath.basename(w) for w in words[:n]) != launcher:
            continue
        i = n
        while i < len(words) and (words[i].startswith(("-", "+")) or launcher in (("env",), ("cross-env",)) and "=" in words[i]):
            if words[i] == "--":
                i += 1
                break
            i += 1 + (words[i] in valued)
        return words[i:], launcher[0]
    return None


CONTAINER_VALUED = {"-e", "--env", "--env-file", "-u", "--user", "-w", "--workdir", "-v", "--volume", "-p",
                    "--publish", "--name", "-l", "--label", "--network", "--detach-keys"}


def _container_cmd(words: list[str]) -> list[str] | None:
    """The command `docker exec <container> <cmd>` or `docker compose run|exec <service> <cmd>`
    (podman's too) runs, when the command line gives it and the audit can place it; None for any other command, a
    detached run, or one whose `--entrypoint` is set (the image's command is not read)."""
    first = posixpath.basename(words[0])
    if first in ("docker", "podman") and words[1:2] == ["exec"]:
        i = 2
    elif first in ("docker", "podman") and words[1:2] == ["compose"] or first in ("docker-compose", "podman-compose"):
        i = 2 if words[1:2] == ["compose"] else 1
        while i < len(words) and words[i].startswith("-"):
            i += 1 + (words[i] in COMPOSE_VALUED)
        if i >= len(words) or words[i] not in ("run", "exec"):
            return None
        i += 1
    else:
        return None
    while i < len(words) and words[i].startswith("-"):
        if words[i].startswith("--entrypoint") or re.fullmatch(r"--detach|-[a-ce-z]*d[a-ce-z]*", words[i]):
            return None
        i += 1 + (words[i] in CONTAINER_VALUED)
    cmd = words[i + 1:]
    # ponytail: paths in the container are relative to its workdir, which the audit does not read: only an in-repo
    # script run with no arguments (`docker exec app ./run_tests.sh`) is read, from where CI runs the command
    return cmd if len(cmd) == 1 and cmd[0].startswith("./") else None


def _find_exec(words: list[str]) -> list[str] | None:
    """`find <paths> ... -exec <cmd> {} +` (or `-execdir`, `;`) as `<cmd> <paths>`: it runs
    on files under those paths (`.` when none is named); None for any other command."""
    if posixpath.basename(words[0]) != "find":
        return None
    at = next((i for i, w in enumerate(words) if w in ("-exec", "-execdir")), None)
    if at is None:
        return None
    paths = list(itertools.takewhile(lambda w: not w.startswith(("-", "(", "!", "\\(")), words[1:]))
    cmd = list(itertools.takewhile(lambda w: w not in (";", "\\;", "+"), words[at + 1:]))
    cmd = [w for w in cmd if w != "{}"]
    return cmd + (paths or ["."]) if cmd else None


def stages(cmd: str) -> list[tuple[list[str], str]]:
    """Each view of a simple command as the command it runs: its words, then after each launcher, with the
    launcher that led there ("" for the command as written)."""
    return [(list(words), via) for words, via in _stages(cmd)]


# A variable glued to the program name is a path prefix (`${PREFIX}ruff`, `$VENV/bin/mypy`): the program follows it.
PATH_PREFIX = re.compile(r"\$\{?\w+\}?(?=[\w./-])")


def _pm_quiet(words: list[str]) -> list[str]:
    """A package manager command without the global flags before its subcommand that change only its output
    (`pnpm -s exec vitest`). ponytail: flags that pick a directory or packages (`-r`, `-C dir`, `--filter
    x`) stay: the package-script reader reads those, and a launcher behind one reads as unknown, not as run here"""
    if len(words) < 2 or posixpath.basename(words[0]) not in PACKAGE_MANAGERS:
        return words
    i = 1
    while i < len(words) and (words[i] in PM_QUIET or words[i].startswith(("--reporter=", "--loglevel="))):
        i += 1
    return [words[0], *words[i:]] if i > 1 else words


PM_QUIET = {"-s", "--silent", "-q", "--quiet"}


VP_PM = {"run", "exec", "install", "i", "add", "remove", "dlx"}
VP_TOOLS = {"test": ["vitest"], "build": ["vite", "build"], "fmt": ["oxfmt"]}


def _vite_plus(words: list[str]) -> list[str]:
    """A vite-plus command as the command it stands for (viteplus.dev): `vp [-C
    <dir>] run|exec|install|add|dlx ...` is the package manager's, `vp test` runs Vitest, `vp build` Vite's build
    and `vp fmt` oxfmt. `vp lint` and `vp check` stay as written: the TypeScript stack reads them."""
    at = 3 if words[1:2] == ["-C"] and len(words) > 3 else 1
    head, sub = words[1:at], words[at] if at < len(words) else ""
    if sub in VP_PM:
        return ["pnpm", *words[1:]]
    if tool := VP_TOOLS.get(sub):
        return ["pnpm", *head, "exec", *tool, *words[at + 1:]] if head else [*tool, *words[at + 1:]]
    return words


@cache
def _stages(cmd: str) -> tuple[tuple[tuple[str, ...], str], ...]:
    words, via, out = _pm_quiet(_bare(words_of(_unassigned(cmd)))), "", []
    if words and (m := PATH_PREFIX.match(words[0])):
        words = [words[0][m.end():], *words[1:]]
    if words and posixpath.basename(words[0]) == "vp":
        words = _vite_plus(words)
    while words:
        out.append((tuple(words), via))
        if PYTHON.fullmatch(words[0]) and len(words) > 2 and words[1] != "-m" and (nxt := _launched(words)):
            # Without python's own flags (`python3 -B -m unittest`), as `python -m <module>`
            out.append(((words[0], "-m", *words[len(words) - len(nxt[0]):]), via))
        nxt = _launched(words)
        if nxt is None:
            break
        words, via = _bare(nxt[0]), nxt[1]
    return tuple(out)


def versioned(word: str, name: str) -> bool:
    """word is a path to the program name installed under a versioned file name
    (`build/tools/golangci-lint-v2.6.2`)."""
    return "/" in word and re.fullmatch(rf"{re.escape(name)}-v?\d+(?:\.\d+)+", posixpath.basename(word)) is not None


def _starts(words: list[str], token: list[str]) -> bool:
    """words begin with the token's words; the first compared by its name (`.venv/bin/mypy` runs mypy)."""
    if len(words) < len(token) or not token:
        return False
    # prek is pre-commit under another name: same CLI, same .pre-commit-config.yaml
    first = "pre-commit" if posixpath.basename(words[0]) in ("prek", "prek.exe") else words[0]
    if not (first == token[0] or posixpath.basename(first) in (token[0], token[0] + ".exe")
            or "/" in token[0] and first.endswith("/" + token[0].lstrip("./")) or versioned(first, token[0])):
        return False
    return words[1:len(token)] == token[1:]


# `-v` prints the version only for these; for pytest, cargo, vitest, jest or mocha it is verbose (a
# `coverage run -m pytest -v` runs the suite)
V_IS_VERSION = {"node", "npm", "pnpm", "yarn", "bun", "deno"}


def _version_print(words: list[str]) -> bool:
    return len(words) == 2 and (words[1] in ("--version", "-V", "version")
                                or words[1] == "-v" and posixpath.basename(words[0]) in V_IS_VERSION)


# pre-commit (and prek) commands that set hooks up and run none (`uv run pre-commit install`)
PRE_COMMIT_SETUP = {"install", "install-hooks", "uninstall", "autoupdate", "clean", "gc", "init-templatedir",
                    "migrate-config", "sample-config", "validate-config", "validate-manifest", "help"}


def _no_check(view) -> bool:
    """`tsc --noCheck` (and its wrappers'): an emit with type checking off, which checks nothing; `ruff
    --fix-only`, which reports and fails on fixable violations only, so no unfixable rule can fail it."""
    return (posixpath.basename(view[0]) in TSC_LIKE and "--noCheck" in view
            or posixpath.basename(view[0]) == "ruff" and "--fix-only" in view)


def _gotestsum(words: list[str]) -> list[str] | None:
    """`go test <args>` for `gotestsum [flags] [-- <args>]` (also `go tool
    gotestsum`): it runs `go test` with the arguments after `--`, on `./...` when it names no package. None for any
    other command, and with `--raw-command`, which runs the command given instead."""
    at = 2 if words[:2] == ["go", "tool"] else 0
    if posixpath.basename(words[at]) != "gotestsum" if at < len(words) else True:
        return None
    if "--raw-command" in words or _version_print(words[at:]):
        return None
    own = words[:words.index("--")] if "--" in words else words
    args = words[len(own) + 1:]
    packages = [p for n, w in enumerate(own) for p in (
        own[n + 1] if w == "--packages" and n + 1 < len(own) else w[11:] if w.startswith("--packages=") else "").split()]
    named = packages or any(not w.startswith("-") and ("/" in w or w == ".") for w in args)
    return ["go", "test", *args, *(packages if named else ["./..."])]


def tool_at(cmd: str, token: str) -> list[str] | None:
    """The words from the token on, when a simple command runs the token in command position (after launchers,
    or a package manager running a binary or an interpreter running a script by path), else None. A version print
    runs nothing."""
    view = _tool_at(cmd, token)
    return None if view is None else list(view)


@cache
def _tool_at(cmd: str, token: str) -> tuple[str, ...] | None:
    token_words = _bare(words_of(token))
    for words, _ in stages(cmd):
        views = [words]
        if words[0] in BIN_RUNNERS and len(words) > 1:
            views.append(words[1:])
            if words[1] == "run":  # `yarn run -T eslint src`: run falls back to a binary when no script has the name
                rest = words[2:]
                while rest and rest[0].startswith("-"):
                    rest = rest[1:]
                views.append(rest)
        if SCRIPT_RUNNERS.fullmatch(words[0]) and len(words) > 1 and (
                "/" in words[1] or PYTHON.fullmatch(words[0]) and words[1].endswith(".py")):
            views.append(words[1:])
        # `go run honnef.co/go/tools/cmd/staticcheck@v0.7.0 ./...` runs that module's
        # command, named by its last path segment (a local `go run ./x` stays itself)
        views += [[posixpath.basename(v[k].split("@")[0]), *v[k + 1:]] for v in views
                  if len(v) > 2 and posixpath.basename(v[0]) == "go" and v[1] == "run"
                  for k in [next((i for i in range(2, len(v)) if not v[i].startswith("-")), 0)]
                  if k and re.match(r"[\w-]+\.[\w.-]+/\S*[\w-]$", v[k].split("@")[0])]
        # `cargo +stable check`: a rustup toolchain name is no subcommand
        views += [[v[0], *v[2:]] for v in views if len(v) > 2 and v[1].startswith("+")
                  and posixpath.basename(v[0]) == "cargo"]
        views += [hack for v in views if (hack := _cargo_hack_test(v)) is not None]
        views += [got for v in views if (got := _gotestsum(v)) is not None]
        views += [got for v in views if (got := _jvm_test(v)) is not None]
        # `cargo run` builds the package first: it type-checks what `cargo build` with its flags would
        views += [["cargo", "build", *v[2:v.index("--") if "--" in v else len(v)]] for v in views
                  if len(v) > 1 and posixpath.basename(v[0]) == "cargo" and v[1] == "run"]
        for view in views:
            # `ruff format`, `biome format` only format: they run no linter (the token itself still matches)
            if _starts(view, token_words) and not _version_print(view) and not (
                    token_words in (["ruff"], ["biome"]) and list(view[1:2]) == ["format"]) and not _no_check(view) and not (
                    token_words[0] == "pre-commit" and view[1:2] and view[1] in PRE_COMMIT_SETUP):
                return tuple(view)
    return None


def ran(seg: str, names: set[str]) -> list[str]:
    """The words of a simple command from the program on, when it runs one of the named programs in command
    position (after launchers, or as `pnpm <program>`), else []."""
    for words, _ in stages(seg):
        for view in (words, words[1:]) if words[0] in BIN_RUNNERS else (words,):
            if view and posixpath.basename(view[0]) in names:
                return view
    return []


@cache
def runs_token(cmd: str, token: str) -> bool:
    """A command (compound or not) runs the token in command position in one of its simple commands."""
    return any(_tool_at(seg, token) is not None for seg in _segments(cmd))


def runs_any(text: str, tokens: list[str]) -> bool:
    """Some command of a command list (CI text, a script body, a make recipe) runs one of the tokens."""
    return _runs_any(text, tuple(tokens))


@cache
def command_words(text: str) -> frozenset[str]:
    """Every word of the simple commands runs_any reads in text: a token it finds there has all its words after the
    first among them (the first is compared by name), so a token with a word outside the set is not run."""
    said = frozenset(w for line in HEADER_LINE.sub("", text).splitlines() for seg in _segments(line)
                     for w in words_of(_unassigned(seg)))
    if {posixpath.basename(w) for w in said} & {"gotestsum", "gradle", "gradlew", "mvn", "mvnw"}:
        said |= {"test"}  # gotestsum is read as `go test` too, a Gradle or Maven lifecycle task as its `test`
    return said | {"build"} if {"cargo", "run"} <= said else said  # `cargo run` is read as `cargo build` too


@cache
def _runs_any(text: str, tokens: tuple[str, ...]) -> bool:
    # line by line: each line of CI text is a command already, and a here-document marker in one (its body was
    # dropped when the step was read) must not swallow the lines after it
    said = command_words(text)  # a token with a word after its first that text never says is not run there
    tokens = [t for t in tokens if said.issuperset(_bare(words_of(t))[1:])]
    return bool(tokens) and any(_tool_at(seg, t) is not None for line in HEADER_LINE.sub("", text).splitlines()
               for seg in _segments(line) for t in tokens)


BUILD_WRAPPERS = {"gradlew": "gradle", "mvnw": "mvn"}  # ./gradlew and ./mvnw download and run Gradle and Maven
# Gradle's lifecycle tasks and Maven's phases that run the tests (`check` depends on `test`, `build` on `check`;
# every phase from `test` on runs the ones before it)
JVM_TEST_TASKS = {"gradle": {"test", "check", "build"},
                  "mvn": {"test", "package", "verify", "install", "deploy", "integration-test"}}
JVM_SKIPS_TESTS = re.compile(r"-DskipTests(?:=true)?$|-Dmaven\.test\.skip(?:=true)?$")


def _jvm_test(words: list[str]) -> list[str] | None:
    """`gradle test` / `gradlew test` / `mvn test` (also `./gradlew check jar`) for a Gradle or
    Maven command (also by its wrapper) whose tasks or phases run the tests, read from the command's own words: a
    lifecycle task (a subproject's too: `:app:check`), not excluded with `-x test` nor skipped with `-DskipTests` or
    `-Dmaven.test.skip`. None for any other command."""
    name = posixpath.basename(words[0]).removesuffix(".bat").removesuffix(".cmd")
    tool = BUILD_WRAPPERS.get(name, name)
    if tool not in JVM_TEST_TASKS or len(words) < 2:
        return None
    tasks = {w.rpartition(":")[2] for w in words[1:] if not w.startswith("-")}
    excluded = any(a in ("-x", "--exclude-task") and b.rpartition(":")[2] in ("test", "check")
                   for a, b in itertools.pairwise(words))
    if not tasks & JVM_TEST_TASKS[tool] or excluded or any(JVM_SKIPS_TESTS.match(w) for w in words):
        return None
    return ["mvn" if tool == "mvn" else name, "test"]


HEADER_LINE = re.compile(r"(?m)^\0.*$")
TSC_LIKE = ("tsc", "vue-tsc", "ember-tsc", "glint", "tsrx-tsc", "tsrs", "tsgo")  # tsc's own command line, on the project named
COMPOSE_VALUED = {"-f", "--file", "-p", "--project-name", "--env-file", "--profile", "--project-directory",
                  "--ansi", "--progress", "--parallel"}
PACKAGE_MANAGERS = {"npm", "pnpm", "yarn", "bun", "nub"}  # nub: a Node toolkit with an npm/pnpm-style script runner


# cargo-hack's own flags that take a value (cargo-hack --help); its other flags pick feature sets
_HACK_VALUED = {"--features", "-F", "--exclude-features", "--skip", "--include-features", "--group-features",
                "--mutually-exclusive-features", "--at-least-one-of", "--depth", "--version-range", "--version-step",
                "-p", "--package", "--exclude", "--manifest-path", "--target", "--partition", "--keep-going-limit"}


def _cargo_hack_test(words: list[str]) -> list[str] | None:
    """`cargo test <args>` for `cargo hack [flags] test <args>`: it runs the tests once per feature set.
    None for any other command; another cargo hack subcommand (check, clippy) stays unread. ponytail: the hack
    flags before `test` go after it, read as cargo's"""
    if len(words) < 3 or posixpath.basename(words[0]) != "cargo" or words[1] != "hack":
        return None
    i = 2
    while i < len(words) and words[i].startswith("-"):
        i += 1 + (words[i] in _HACK_VALUED)
    return ["cargo", "test", *words[2:i], *words[i + 1:]] if words[i:i + 1] == ["test"] else None
