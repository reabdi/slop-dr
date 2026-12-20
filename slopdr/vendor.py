"""Copy the standalone scripts and their data into a repository so plain CI can run them without the plugin."""
import fnmatch
import hashlib
import json
import os
import re
import subprocess
import sys
import tomllib
from collections import Counter, defaultdict
from pathlib import Path

from slopdr import VERSION
from slopdr.adapters import load_adapters
from slopdr.check import (
    SUPPRESSIONS_TOOL,
    baseline_path,
    list_files,
    load_baselines,
    scan_suppressions,
    write_baseline,
)
from slopdr.config import ConfigError, load_config, path_matches, ratcheted
from slopdr.data import data_dir

PACKAGE = Path(__file__).resolve().parent
TEMPLATES = data_dir("templates")
TEMPLATE = TEMPLATES / "slop-dr.yml"
WORKFLOW = ".github/workflows/slop-dr.yml"
TIER = PACKAGE / "tier.py"
TIER_TEMPLATE = TEMPLATES / "slop-dr-tier.yml"
TIER_WORKFLOW = ".github/workflows/slop-dr-tier.yml"
SECTION = TEMPLATES / "pull_request_section.md"
PR_TEMPLATE = TEMPLATES / "pull_request_template.md"
PR_TEMPLATES = [".github/pull_request_template.md", ".github/PULL_REQUEST_TEMPLATE.md",
                "pull_request_template.md", "docs/pull_request_template.md"]
HEADING = "## Verification evidence"
STAMP = "# slop-dr: managed "
START = "# slop-dr: your steps (kept on upgrade)"
END = "# slop-dr: end of your steps"
DRAFTED = "  # slop-dr: drafted, check it"
# ponytail: a lockfile under one of these folders is someone else's or a test's, never this repo's install
NOT_INSTALLS = {"node_modules", ".venv", "venv", "vendor", "third_party", "fixtures", "testdata", "__fixtures__"}
PY_TOOLS = ("mypy", "pyright", "ruff")
MATCHED_ACTIONS = ("actions/checkout", "actions/setup-python", "actions/setup-node", "actions/setup-go")
TODO = "# slop-dr: TODO"
NODE_RUNNERS = {"npx", "npm", "pnpm", "yarn", "bunx", "bun", "node"}
# Copies of the scripts carry these lines, so the repo's own Python linters and formatters skip them: the code is Slop
# Doctor's, and a team's line length or rule set is not meant for it. A Ruff config that selects PGH004 flags the
# blanket `# ruff: noqa` itself; notes() tells that repo to exclude the folder instead.
OWN_FILE_MARKER = (b"# Copied in by Slop Doctor (slopdr vendor): its linters and formatters skip this file.\n"
                   b"# ruff: noqa\n# flake8: noqa\n# pylint: skip-file\n# fmt: off\n")


def marked(data: bytes) -> bytes:
    """A vendored Python file with OWN_FILE_MARKER after its shebang line, if it has one."""
    head, sep, rest = data.partition(b"\n")
    if head.startswith(b"#!") and sep:
        return head + sep + OWN_FILE_MARKER + rest
    return OWN_FILE_MARKER + data


def _git_ok(repo: Path, *args: str) -> str | None:
    try:
        proc = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
    except OSError:
        return None
    return proc.stdout.strip() if proc.returncode == 0 else None


def _unquote(value: str) -> str:
    value = value.strip()
    return value[1:-1] if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"" else value


def _uncomment(line: str) -> str:
    # ponytail: a '#' after whitespace starts a comment, even inside quotes; branch and runner names rarely hold one
    return re.split(r"\s#", line, maxsplit=1)[0].rstrip()


def _workflow_facts(repo: Path) -> tuple[Counter, Counter, dict[str, Counter]]:
    """Branch names under on: push: branches:, plain runs-on values, and the versions of MATCHED_ACTIONS, across
    the repo's other workflows.

    Read line by line by indentation, without a YAML library.
    """
    branches, runners, actions = Counter(), Counter(), defaultdict(Counter)
    folder = Path(repo) / ".github" / "workflows"
    files = sorted(f for f in folder.glob("*") if f.suffix in (".yml", ".yaml")
                   and f.name not in (Path(WORKFLOW).name, Path(TIER_WORKFLOW).name))
    for file in files:
        try:
            lines = file.read_text(errors="replace").splitlines()
        except OSError:
            continue
        section = []  # (indent, key) of the open mapping keys above the current line
        for raw in lines:
            line = _uncomment(raw)
            for m in USES.finditer(line):
                name, version = m[0].split(":", 1)[1].strip().rsplit("@", 1)
                if name in MATCHED_ACTIONS:
                    actions[name][version] += 1
            if not line.strip():
                continue
            indent = len(line) - len(line.lstrip())
            body = line.strip()
            item = body.startswith("- ")
            # a block sequence item may sit at its key's own indent
            while section and (section[-1][0] > indent or (section[-1][0] == indent and not item)):
                section.pop()
            keys = [_unquote(k) for _, k in section]
            if item:
                if keys == ["on", "push", "branches"]:
                    branches[_unquote(body[2:])] += 1
                continue
            m = re.match(r"""('[^']*'|"[^"]*"|[^\s:'"][^:]*):(?:\s+(.*))?$""", body)
            if not m:
                continue
            key, value = _unquote(m.group(1)), (m.group(2) or "").strip()
            if keys == ["on", "push"] and key == "branches" and value.startswith("[") and value.endswith("]"):
                branches.update(_unquote(b) for b in value[1:-1].split(",") if b.strip())
            # a plain or quoted scalar, or a one-line flow list; never an expression, mapping or block scalar
            if (key == "runs-on" and value and "${{" not in value and value[0] not in "{|>&*!"
                    and (not value.startswith("[") or value.endswith("]"))):
                runners[value] += 1
            if not value:
                section.append((indent, m.group(1)))
    for name in [b for b in branches if not b or "*" in b or b.startswith("!")]:
        del branches[name]
    return branches, runners, actions


def workflow_choice(repo: Path) -> tuple[str, str]:
    """The branch the workflow runs on pushes to, and its runs-on value."""
    branches, runners, _ = _workflow_facts(repo)
    origin = _git_ok(repo, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD")
    if origin and origin.startswith("origin/") and origin != "origin/":
        branch = origin[len("origin/"):]
    elif branches:
        branch = branches.most_common(1)[0][0]
    else:
        local = [b for b in ("main", "master")
                 if _git_ok(repo, "show-ref", "--verify", "--quiet", f"refs/heads/{b}") is not None]
        branch = local[0] if local else _git_ok(repo, "symbolic-ref", "--quiet", "--short", "HEAD") or "main"
    return branch, runners.most_common(1)[0][0] if runners else "ubuntu-latest"


def _split(text: str) -> tuple[str | None, list[str], list[str], list[str]]:
    """A workflow's stamp, its managed lines up to the person's part, the person's part, and the managed rest."""
    lines = text.splitlines(keepends=True)
    stamp = lines.pop(0)[len(STAMP):].strip() if lines and lines[0].startswith(STAMP) else None
    starts = [i for i, line in enumerate(lines) if line.strip() == START]
    ends = [i for i, line in enumerate(lines) if line.strip() == END]
    if len(starts) == 1 and len(ends) == 1 and starts[0] < ends[0]:
        s, e = starts[0], ends[0]
        return stamp, lines[:s + 1], lines[s + 1:e], lines[e:]
    return stamp, lines, [], []


USES = re.compile(r"(uses:\s*[^@\s]+)@\S+")


def _digest(before: list[str], after: list[str]) -> str:
    # Action versions are left out, so a Dependabot bump of a `uses:` line is not an edit.
    return hashlib.sha256(USES.sub(r"\1@", "".join(before + after)).encode()).hexdigest()[:12]


def _keep_versions(lines: list[str], old: str) -> list[str]:
    """The template's managed lines with each action at the version the existing workflow already uses."""
    pinned = {m[1]: m[0] for m in USES.finditer(old)}
    return [USES.sub(lambda m: pinned.get(m[1], m[0]), line) for line in lines]


def _stamped(before: list[str], mine: list[str], after: list[str]) -> bytes:
    return (f"{STAMP}{_digest(before, after)}\n" + "".join(before + mine + after)).encode()


def _current(path: Path) -> list[str] | None:
    """The person's part of a workflow whose managed part still matches its stamp, else None."""
    try:
        stamp, before, mine, after = _split(path.read_text())
    except (OSError, UnicodeDecodeError):
        return None
    return mine if stamp is not None and stamp == _digest(before, after) else None


def _exists_exactly(repo: Path, rel: str) -> bool:
    """rel exists with exactly this spelling. On a case-insensitive file system (macOS, Windows) is_file() would
    also find .github/PULL_REQUEST_TEMPLATE.md when asked for .github/pull_request_template.md."""
    path = repo / rel
    try:
        return path.is_file() and path.name in os.listdir(path.parent)
    except OSError:
        return False


def _kept_choice(path: Path) -> dict[str, str]:
    """The push branch (as written, a YAML scalar) and the runs-on value of an unedited stamped workflow."""
    return _choice_in(path.read_text()) if _current(path) is not None else {}


def _choice_in(text: str) -> dict[str, str]:
    found = {}
    if m := re.search(r"(?m)^ {4}branches: \[(.+)\]$", text):
        found["branch"] = m[1]
    if m := re.search(r"(?m)^ {4}runs-on: (.+)$", text):
        found["runs_on"] = m[1]
    return found


def _dev_extra(path: Path) -> bool:
    try:
        data = tomllib.loads(path.read_text())
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return False
    extras = data.get("project", {}).get("optional-dependencies", {})
    return isinstance(extras, dict) and "dev" in extras


def _other_workflows(repo: Path) -> list[str]:
    """The uncommented lines of the repo's workflows other than Slop Doctor's own."""
    folder = Path(repo) / ".github" / "workflows"
    lines = []
    for f in sorted(folder.glob("*")):
        if f.suffix in (".yml", ".yaml") and f.name not in (Path(WORKFLOW).name, Path(TIER_WORKFLOW).name):
            try:
                lines += [_uncomment(raw) for raw in f.read_text(errors="replace").splitlines()]
            except OSError:
                continue
    return lines


def _ci_setting(ci: list[str], key: str) -> str | None:
    """The `<key>: <value>` or `<key>-file: <value>` line the repo's CI uses most, never an expression or a list."""
    found = Counter()
    for line in ci:
        m = re.match(rf"\s*({key}(?:-file)?):\s*(\S.*)$", line)
        if m and "${{" not in m[2] and not m[2].startswith("["):
            found[f"{m[1]}: {m[2]}"] += 1
    return found.most_common(1)[0][0] if found else None


def _golangci_version(ci: list[str]) -> str | None:
    """The golangci-lint v2 version the repo's CI installs, else the one on this machine."""
    text = "\n".join(ci)
    m = re.search(r"golangci-lint/v2/cmd/golangci-lint@v?(2[\d.]*)", text)
    if not m and "golangci-lint-action" in text:
        m = re.search(r"^\s*version:\s*[\'\"]?v?(2\.[\d.]+)", text, re.MULTILINE)
    version = m[1] if m else _local_version("golangci-lint")
    return version if version and version.startswith("2.") else None  # v1 cannot read current Go


def _node_version(repo: Path, ci: list[str]) -> str:
    """The `with:` line for actions/setup-node: the version the repo's CI uses most, else its version file."""
    found = Counter()
    for line in ci:
        m = re.match(r"\s*(node-version(?:-file)?):\s*(\S.*)$", line)
        # a matrix value or a list is not one version to copy
        if m and "${{" not in m[2] and not m[2].startswith("["):
            found[f"{m[1]}: {m[2]}"] += 1
    if found:
        return found.most_common(1)[0][0]
    for name in (".nvmrc", ".node-version"):
        if (Path(repo) / name).is_file():
            return f"node-version-file: {name}"
    return "node-version: lts/*"


# ponytail: one-line `run:` build steps only, copied without their working-directory; a multi-line script is skipped
BUILD = re.compile(r"\s*(?:-\s+)?run:\s*(?P<cmd>(?:npm run|pnpm(?: run)?|yarn(?: run)?|bun run) build(?:\s.*)?)$")


def _build_steps(ci: list[str]) -> list[str]:
    """The package-manager build commands the repo's CI runs, in order, each once."""
    return list(dict.fromkeys(_unquote(m["cmd"]) for line in ci if (m := BUILD.match(line))))


def _local_version(tool: str) -> str | None:
    """The version of `tool` on this machine, the one a baseline made here was made with."""
    try:
        proc = subprocess.run([tool, "--version"], check=False, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r"\b(\d+\.\d+(?:\.\d+)?)\b", proc.stdout) if proc.returncode == 0 else None
    return m[1] if m else None


def _pinned(tool: str, texts: list[str]) -> str | None:
    """An exact `tool==X` pin in the repo's requirements, pyproject or workflows."""
    for text in texts:
        if m := re.search(rf"(?<![\w-]){re.escape(tool)}\s*==\s*([\w.]+)", text):
            return m[1]
    return None


def first_word(check: dict) -> str:
    # a leading `NAME=value` (GOWORK=off) sets the environment; the program is the word after it
    return next((w for w in str(check.get("command", "")).split() if not re.match(r"\w+=", w)), "")


def _install_steps(repo: Path, cfg: dict) -> list[str]:
    """Install steps drafted from the repo's lockfiles, requirements, CI, and checks, each line marked as a guess.
    Where the right step cannot be read from the repo, a TODO comment says what to fill in."""
    ci = _other_workflows(repo)
    by_dir = defaultdict(set)
    for rel in list_files(repo):
        folder, _, name = rel.rpartition("/")
        if not NOT_INSTALLS & set(folder.split("/")) and not path_matches(rel, cfg.get("exclude", [])):
            by_dir[folder].add(name)
    steps, named = [], []
    # Node and the packages are drafted only when a command the workflow runs (a check, or a component's command,
    # which verify.py runs) starts with a Node runner; a lockfile alone is the app's, not the checks'.
    commands = [c for c in cfg.get("checks", []) if isinstance(c, dict)] + [
        {"command": cmd} for comp in cfg.get("components", []) if isinstance(comp, dict)
        for cmd in (comp.get("commands") or {}).values() if isinstance(cmd, str)]
    needs_node = any(first_word(c) in NODE_RUNNERS for c in commands)
    for folder in sorted(by_dir):
        names = by_dir[folder]
        where = [f"  working-directory: {json.dumps(folder)}"] if folder else []

        def run(*cmds, source=None, where=where, folder=folder):
            steps.extend(line for cmd in cmds for line in (f"- run: {cmd}", *where))
            if source:
                named.append((repo / folder / source).read_text(errors="replace"))
        if "uv.lock" in names:
            run("pip install uv", "uv sync --frozen", source="uv.lock")
        elif "poetry.lock" in names:
            run("pipx install poetry", "poetry install", source="poetry.lock")
        elif "pyproject.toml" in names and _dev_extra(repo / folder / "pyproject.toml"):
            run('pip install -e ".[dev]"', source="pyproject.toml")
        for name in sorted(n for n in names if fnmatch.fnmatchcase(n, "requirements*.txt")):
            run(f"pip install -r {name}", source=name)
        node = next((cmds for lock, cmds in (
            ("package-lock.json", ["npm ci"]),
            ("pnpm-lock.yaml", ["corepack enable", "pnpm install --frozen-lockfile"]),
            ("yarn.lock", ["corepack enable", "yarn install --immutable"])) if lock in names), None)
        if node and needs_node:
            if "- uses: actions/setup-node@v4" not in steps:
                steps.extend(["- uses: actions/setup-node@v4", "  with:", f"    {_node_version(repo, ci)}"])
            run(*node)
    node_installed = "- uses: actions/setup-node@v4" in steps
    if node_installed:
        steps.extend(f"- run: {cmd}" for cmd in _build_steps(ci))
    todo = []
    checks = sorted(cfg.get("checks", []), key=lambda c: (str(c.get("tool")), str(c.get("command"))))

    if "go.mod" in by_dir.get("", set()) or any(first_word(c) in ("go", "golangci-lint") for c in checks):
        version = _ci_setting(ci, "go-version") or ("go-version-file: go.mod" if "go.mod" in by_dir.get("", set())
                                                     else None)
        if version:
            steps.extend(["- uses: actions/setup-go@v5", "  with:", f"    {version}"])
        else:
            todo.append(f"{TODO} set up Go with actions/setup-go at the version this repo builds with")
    for check in checks:
        tool, first = check.get("tool"), first_word(check)
        if tool in PY_TOOLS:
            if any(re.search(rf"\b{tool}\b", text) for text in named):
                continue
            version = _pinned(tool, named + ["\n".join(ci)]) or _local_version(tool)
            line = f"- run: pip install {tool}=={version}" if version else \
                f"{TODO} install {tool} at the version the baseline was made with: pip install {tool}==<version>"
        elif tool == "ast-grep":
            # ast-grep is on PyPI as ast-grep-cli and on npm as @ast-grep/cli; the workflow sets up Python, so pip
            if any(re.search(r"(?<![\w-])(?:ast-grep-cli|@ast-grep/cli)\b", text) for text in named):
                continue  # a requirements file or lockfile the workflow installs pins it
            version = _pinned("ast-grep-cli", named + ["\n".join(ci)]) or _local_version("ast-grep")
            line = f"- run: pip install ast-grep-cli=={version}" if version else \
                f"{TODO} install ast-grep at the version the baseline was made with: " \
                "pip install ast-grep-cli==<version>"
        elif first == "golangci-lint":
            # The official prebuilt binary, as the repo's own CI installs it. `go install` would build it from source
            # on every run, and golangci-lint needs a newer Go to build than the repo's go.mod may name.
            version = _golangci_version(ci) or "<version>"
            action = next((m for line in ci if (m := re.search(r"uses:\s*(golangci/golangci-lint-action@(\S+))", line))),
                          None)
            script = next((line.split("run:", 1)[1].strip() for line in ci
                           if "run:" in line and "golangci-lint" in line and "install.sh" in line), None)
            if action and version != "<version>" and not re.fullmatch(r"v[1-5](\.\S*)?", action[2]):
                lint = ["- uses: " + action[1], "  with:", f"    version: v{version}", "    install-only: true"]
                if lint[0] not in steps:
                    steps.extend(lint)
                continue
            line = f"- run: {script}" if script else \
                f"{TODO} install golangci-lint v{version}, the version the baseline was made with, from its prebuilt " \
                "binary: golangci/golangci-lint-action with install-only: true, or its install script (go install " \
                "builds it from source and may need a newer Go than go.mod names)"
        elif first in NODE_RUNNERS:
            if node_installed:
                continue
            line = f"{TODO} install Node and this repo's packages, which `{check.get('command')}` needs"
        elif first in ("python", "python3", "cargo", "go"):
            continue  # Python is set up by the template, Go above; the runner has a Rust toolchain
        else:
            line = f"{TODO} install what `{check.get('command')}` needs, or run it through npx; it must be on PATH"
        if line not in steps + todo:
            (todo if line.startswith(TODO) else steps).append(line)
    return [f"      {line}{DRAFTED}\n" for line in steps] + [f"      {line}\n" for line in todo]


def vendor(repo: Path, pr_template: bool = False) -> list[str]:
    repo = Path(repo)
    cfg = load_config(repo)
    adapters = load_adapters()
    used = [adapters[n] for n in sorted({c["stack"] for c in cfg["components"]} | {"generic"}) if n in adapters]
    check_py, verify_py = (PACKAGE / "check.py").read_bytes(), (PACKAGE / "verify.py").read_bytes()
    tier_py = TIER.read_bytes()  # a missing tier.py raises before anything is written
    # The hash suffix changes whenever a vendored script changes, even when the plugin version did not.
    digest = hashlib.sha256(check_py + verify_py + tier_py).hexdigest()[:8]
    files = {
        ".slop-dr/bin/check.py": check_py,
        ".slop-dr/bin/verify.py": verify_py,
        ".slop-dr/bin/tier.py": tier_py,
        ".slop-dr/bin/VERSION": f"{VERSION}+{digest}\n".encode(),
    }
    for a in used:
        for norm in sorted((a.path / "normalizers").glob("*.py")):
            files[f".slop-dr/bin/normalizers/{norm.name}"] = norm.read_bytes()
    files = {rel: marked(data) if rel.endswith(".py") else data for rel, data in files.items()}
    patterns = sorted((p for a in used for p in a.meta.get("suppressions", [])), key=lambda p: p["name"])
    files[".slop-dr/bin/suppressions.json"] = (json.dumps(patterns, sort_keys=True, indent=2) + "\n").encode()
    branch, runs_on = workflow_choice(repo)
    for rel, template in ((WORKFLOW, TEMPLATE), (TIER_WORKFLOW, TIER_TEMPLATE)):
        # json.dumps gives a double-quoted YAML scalar, whatever the branch name holds. An upgrade keeps the push
        # branch and runner the workflow already has, so it never moves them without the person noticing.
        old = _kept_choice(repo / rel)
        _, before, mine, after = _split(template.read_text()
                                        .replace("__DEFAULT_BRANCH__", old.get("branch", json.dumps(branch)))
                                        .replace("__RUNS_ON__", old.get("runs_on", runs_on)))
        if not (repo / rel).exists():
            if rel == WORKFLOW:
                mine = _install_steps(repo, cfg) or mine
            # A new workflow matches the actions versions the repo's other workflows use most.
            used = "".join(f"uses: {a}@{v.most_common(1)[0][0]}\n" for a, v in _workflow_facts(repo)[2].items())
            before, mine, after = (_keep_versions(part, used) for part in (before, mine, after))
            files[rel] = _stamped(before, mine, after)
        elif (kept := _current(repo / rel)) is not None:  # an edited workflow is left alone; notes() says so
            old_text = (repo / rel).read_text()
            files[rel] = _stamped(_keep_versions(before, old_text), kept, _keep_versions(after, old_text))
    if pr_template:
        section = SECTION.read_text()
        template = next((rel for rel in PR_TEMPLATES if _exists_exactly(repo, rel)), None)
        if template is None:
            files[PR_TEMPLATES[0]] = (PR_TEMPLATE.read_text() + section).encode()
        else:
            text = (repo / template).read_text()
            if not text.strip():  # a blank template holds nothing to keep: treat it as missing
                files[template] = (PR_TEMPLATE.read_text() + section).encode()
            elif not any(line.startswith(HEADING) for line in text.splitlines()):
                files[template] = (text.rstrip("\n") + "\n\n" + section).encode()
    changed = sorted(rel for rel, data in files.items()
                     if not ((repo / rel).is_file() and (repo / rel).read_bytes() == data))
    added = _new_patterns(repo, files[".slop-dr/bin/suppressions.json"])
    for rel in changed:
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(files[rel])
    _baseline_new_patterns(repo, cfg, added)
    if said := exclude_fixtures(repo):
        print(said, file=sys.stderr if said.startswith("note:") else sys.stdout)
    return changed


def _new_patterns(repo: Path, new: bytes) -> list[dict]:
    """The patterns an upgrade adds to the vendored list. None on first adoption: then the
    adoption steps baseline every pattern, and vendor's note names the ones with comments."""
    try:
        old = {p.get("name") for p in json.loads((repo / ".slop-dr/bin/suppressions.json").read_text())}
    except (OSError, ValueError, AttributeError):
        return []
    return [p for p in json.loads(new) if p["name"] not in old]


def _baseline_new_patterns(repo: Path, cfg: dict, patterns: list[dict]) -> None:
    """Baseline the comments an upgrade's new patterns find, in the upgrade itself. Without it the upgrade passes
    (the base branch's copy judges it) and the next pull request fails on comments it never touched. A new baseline
    file is not growth: the ratchet compares only baselines the base already had."""
    patterns = ratcheted(patterns, cfg)  # an observed pattern the ratchet does not fail on needs no baseline
    if not patterns:
        return
    files = [f for f in list_files(repo) if not f.startswith(".slop-dr/") and not path_matches(f, cfg.get("exclude", []))]
    counts = defaultdict(Counter)
    for hit in scan_suppressions(repo, patterns, files):
        counts[hit["rule"]][hit["path"]] += 1
    for name, paths in sorted(counts.items()):
        if baseline_path(repo, SUPPRESSIONS_TOOL, name).exists():
            continue  # recorded already; rewriting it could raise it
        write_baseline(repo, SUPPRESSIONS_TOOL, name, dict(paths))
        print(f"baselined new suppression pattern {name}: {sum(paths.values())} existing")


def notes(repo: Path) -> list[str]:
    """Advice for changes vendor will not make by itself."""
    out = []
    workflow = Path(repo) / WORKFLOW
    if workflow.exists() and ".slop-dr/bin/verify.py" not in workflow.read_text(errors="replace"):
        out.append(f"Add this step to {WORKFLOW}: python3 .slop-dr/bin/verify.py ci")
    redo = "copy out the lines you added or changed, delete {rel}, run `slopdr vendor` again, and put them back"
    for rel, template in ((WORKFLOW, TEMPLATE), (TIER_WORKFLOW, TIER_TEMPLATE)):
        path = Path(repo) / rel
        if not path.exists() or _current(path) is not None:
            continue
        try:
            text = path.read_text()
        except (OSError, UnicodeDecodeError):
            text = ""
        stamp = _split(text)[0]
        if stamp is None:
            out.append(f'{rel} has no "{STAMP.strip()}" line, so vendor never upgrades it; to let it, '
                       + redo.format(rel=rel))
        elif stamp not in _template_digests(template, text, repo):
            # an edit alone is the person's business; only a template that changed since needs them
            out.append(f'{rel} was edited outside its "your steps" block, so vendor left it alone, and this '
                       f'version\'s template for it has changed; to take the change, ' + redo.format(rel=rel))
    if workflow.exists():
        for line in workflow.read_text(errors="replace").splitlines():
            if line.strip().startswith(TODO):
                out.append(f"fill in, then delete, this line of {WORKFLOW}: {line.strip()[len(TODO):].strip()}")
    return out + _missing_installs(Path(repo)) + _ruff_flags_marker(Path(repo)) + _unbaselined_suppressions(Path(repo))


def _missing_installs(repo: Path) -> list[str]:
    """A note per check entry whose tool the existing workflow never installs. Vendor drafts installs only into a new
    workflow and never rewrites the person's steps, so an entry added later would fail CI as `exited 127`."""
    try:
        cfg = load_config(repo)
        have = "\n".join(_uncomment(line) for line in (repo / WORKFLOW).read_text(errors="replace").splitlines())
    except (OSError, ConfigError):
        return []
    out = []
    for check in cfg.get("checks", []):
        tool = check.get("tool")
        name = tool if tool in PY_TOOLS or tool == "ast-grep" else first_word(check) if first_word(check) == "golangci-lint" \
            else None
        if not name or re.search(rf"(?<![\w-]){re.escape(name)}\b", have):
            continue
        items = []  # each step drafted for this entry alone: its first line and the lines under it
        for line in _install_steps(repo, {**cfg, "checks": [check]}):
            line = line.rstrip("\n").removesuffix(DRAFTED)
            if line.strip().startswith(("- ", "#")) or not items:
                items.append([line])
            else:
                items[-1].append(line)
        steps = [i for i in items if not (m := re.match(r"\s*- uses: ([^@\s]+)", i[0])) or m[1] not in have]
        steps = [i for i in steps if i[0].strip() not in have]
        if steps:
            out.append(f'{WORKFLOW} installs nothing for {name}, which a check entry runs; add to its "your steps" '
                       "block (drafted, check it):\n" + "\n".join(line for i in steps for line in i))
    return out


FIXTURES = ".slop-dr/rules/fixtures"
RUFF_TABLE = re.compile(r"^\s*\[tool\.ruff\]\s*(?:#.*)?$", re.MULTILINE)


def _ruff_config(repo: Path) -> tuple[str, dict] | None:
    """(file name, Ruff's settings in it) for the config Ruff reads at the root, or None."""
    for name in ("ruff.toml", ".ruff.toml", "pyproject.toml"):  # the first one Ruff would read
        try:
            data = tomllib.loads((repo / name).read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError):
            continue
        if name != "pyproject.toml":
            return name, data
        if isinstance(data.get("tool", {}).get("ruff"), dict):
            return name, data["tool"]["ruff"]
    return None


def _excluded(data: dict) -> bool:
    return any(isinstance(p, str) and p.strip("./").startswith("slop-dr") for k in ("exclude", "extend-exclude")
               for p in (data.get(k) if isinstance(data.get(k), list) else []))


def _watched_by(repo: Path, name: str) -> str | None:
    """The tool of the first check entry whose `paths` match the file, or None (also for an unreadable config)."""
    try:
        checks = load_config(repo)["checks"]
    except ConfigError:
        return None
    for entry in checks if isinstance(checks, list) else []:
        if isinstance(entry, dict) and "paths" in entry and path_matches(name, entry["paths"]):
            return str(entry.get("tool"))
    return None


def exclude_fixtures(repo: Path) -> str | None:
    """Add ".slop-dr" to Ruff's extend-exclude when bad Python fixtures sit under .slop-dr/rules/fixtures/ and the
    Ruff config does not exclude the folder, so the team's own `ruff check .` does not flag them (the proof commands
    name a fixture on the command line, which Ruff lints anyway). The line it printed, or None when there was nothing
    to do. A config it cannot edit safely (an extend-exclude already set, or a file that would not parse) is left
    alone, with the line to add, and so is a config one of the repo's own check entries reads (its `paths` match
    the file): such a check may forbid exclude entries, and the edit would fail the ratchet."""
    repo = Path(repo)
    found = _ruff_config(repo)
    if found is None or not any((repo / FIXTURES).rglob("*.py")) or _excluded(found[1]):
        return None
    name, data = found
    line = 'extend-exclude = [".slop-dr"]'
    by_hand = (f'note: Ruff here would lint the bad fixtures in {FIXTURES}/; add ".slop-dr" to extend-exclude in '
               f"{name}" + (", under [tool.ruff]" if name == "pyproject.toml" else ""))
    if "extend-exclude" in data:
        return by_hand
    if tool := _watched_by(repo, name):
        return (f"{by_hand}, if `ruff check` reaches {FIXTURES}/ and your `{tool}` check allows it (vendor left "
                f"{name} alone because that check reads it)")
    text = (repo / name).read_text(encoding="utf-8")
    if name != "pyproject.toml":  # a top-level key goes before the first table
        m = re.search(r"^\s*\[", text, re.MULTILINE)
        new = text[:m.start()] + line + "\n" + text[m.start():] if m else text.rstrip("\n") + "\n" + line + "\n"
    elif m := RUFF_TABLE.search(text):
        new = text[:m.end()] + "\n" + line + text[m.end():]
    else:  # only [tool.ruff.lint] and its kin: the parent table may follow them
        new = text.rstrip("\n") + "\n\n[tool.ruff]\n" + line + "\n"
    try:
        parsed = tomllib.loads(new)
    except ValueError:
        return by_hand
    if not _excluded(parsed.get("tool", {}).get("ruff", {}) if name == "pyproject.toml" else parsed):
        return by_hand
    (repo / name).write_text(new, encoding="utf-8")
    return (f'added ".slop-dr" to Ruff\'s extend-exclude in {name}, so `ruff check .` skips the bad fixtures in '
            f"{FIXTURES}/; commit it with them")


def _ruff_flags_marker(repo: Path) -> list[str]:
    """A note when the repo's Ruff config selects a rule that flags the `# ruff: noqa` line itself (PGH004, and
    RUF105 under preview). No comment both skips a file for Ruff and passes those rules, so the config must exclude
    the folder."""
    if (found := _ruff_config(repo)) is None:
        return []
    name, data = found
    where = "pyproject.toml, under [tool.ruff]" if name == "pyproject.toml" else f"{name}, at the top level"
    lint = data.get("lint") if isinstance(data.get("lint"), dict) else {}

    def codes(*keys):
        return [str(c) for d in (data, lint) for k in keys if isinstance(d.get(k), list) for c in d[k]]

    def hits(rule, listed):
        return any(c == "ALL" or rule.startswith(c) for c in listed if c[:1].isalpha())
    if any(p.strip("/").startswith(".slop-dr") for p in codes("exclude", "extend-exclude")):
        return []
    flagged = ["PGH004"] + (["RUF105"] if data.get("preview") or lint.get("preview") else [])
    flags = [r for r in flagged if hits(r, codes("select", "extend-select")) and not hits(r, codes("ignore", "extend-ignore"))]
    if not flags:
        return []
    return [(f"Ruff here selects {' and '.join(flags)}, which flag{'s' if len(flags) == 1 else ''} the `# ruff: noqa` "
             "line Slop Doctor's Python files start with; add \".slop-dr\" and \".claude/skills/verify-*\" to "
             f"extend-exclude in {where}")]


def _template_digests(template: Path, text: str, repo: Path) -> set[str]:
    """The stamps the current template would get with the push branch and runner the workflow names now, or the ones
    vendor would choose (the edit may be to those very lines)."""
    branch, runs_on = workflow_choice(repo)
    named = _choice_in(text)
    out = set()
    for b in {json.dumps(branch), named.get("branch", json.dumps(branch))}:
        for r in {runs_on, named.get("runs_on", runs_on)}:
            _, before, _, after = _split(template.read_text().replace("__DEFAULT_BRANCH__", b).replace("__RUNS_ON__", r))
            out.add(_digest(before, after))
    return out


def _unbaselined_suppressions(repo: Path) -> list[str]:
    """A note per suppression pattern that has comments in the repo and no baseline: the ratchet fails on them (on
    the next pull request after an upgrade adds the pattern, and on this one at first adoption)."""
    try:
        patterns = json.loads((repo / ".slop-dr/bin/suppressions.json").read_text())
        known = {rule for tool, rule in load_baselines(repo) if tool == SUPPRESSIONS_TOOL}
        cfg = load_config(repo)
        exclude = cfg.get("exclude", [])
    except (OSError, ValueError, ConfigError):  # nothing vendored yet, or a broken file the ratchet reports itself
        return []
    patterns = [p for p in ratcheted([p for p in patterns if isinstance(p, dict)], cfg) if p.get("name") not in known]
    files = [f for f in list_files(repo) if not f.startswith(".slop-dr/") and not path_matches(f, exclude)]
    counts = Counter(hit["rule"] for hit in scan_suppressions(repo, patterns, files))
    return [f"{n} `{name}` suppression comment{'s' if n > 1 else ''} and no baseline for them, so the ratchet fails "
            f"on them; record them before merging: python3 .slop-dr/bin/check.py baseline --tool suppressions "
            f"--rule {name}" for name, n in sorted(counts.items())]
