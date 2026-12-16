"""Load the language adapters; the Check type; component roots, owned files and ast-grep rules."""
import fnmatch
import importlib.util
import json
import posixpath
import re
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

from slopdr import config
from slopdr.data import data_dir

ADAPTERS_ROOT = data_dir("adapters")
ENCODE = "/slop-dr:encode"


@dataclass(frozen=True)
class Check:
    id: str
    layer: int
    rung: int
    component: str
    result: str  # "pass", "fail", "unknown" (the audit cannot tell: no credit, never a gap), or "na"
    remedy: str
    detail: str
    observed: bool = False  # reported with its result, left out of levels, counts, and gaps


@dataclass
class Adapter:
    name: str
    kind: str  # "stack" or "component"
    path: Path
    meta: dict
    module: ModuleType


def _load(root: Path, pattern: str, prefix: str) -> dict[str, Adapter]:
    found = {}
    for meta_file in sorted(Path(root).glob(pattern)):
        meta = json.loads(meta_file.read_text())
        folder = meta_file.parent
        module_name = prefix + re.sub(r"\W", "_", meta["name"])
        spec = importlib.util.spec_from_file_location(module_name, folder / "adapter.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        found[meta["name"]] = Adapter(meta["name"], meta["kind"], folder, meta, module)
    return found


def load_adapters(root: Path = ADAPTERS_ROOT) -> dict[str, Adapter]:
    return _load(root, "stacks/*/adapter.json", "slopdr_adapter_")


def load_component_adapters(root: Path = ADAPTERS_ROOT) -> dict[str, Adapter]:
    """Component adapters keyed by the component kind they serve; {} when there is no components directory."""
    return _load(root, "components/*/adapter.json", "slopdr_component_adapter_")


def _path_root(glob: str) -> str:
    """Leading glob-free segments of a paths glob ("web/**" -> "web", "**" -> ".")."""
    parts = []
    for part in glob.split("/"):
        if any(c in part for c in "*?["):
            break
        parts.append(part)
    return "/".join(parts) or "."


def component_root(component: dict) -> str:
    """The root of the component's first paths glob."""
    return _path_root(component["paths"][0])


def component_roots(component: dict) -> list[str]:
    """The root of each of the component's paths globs, in order, without repeats."""
    return list(dict.fromkeys(_path_root(g) for g in component["paths"]))


def lookup_dirs(component: dict) -> list[str]:
    """Where linters and type checkers are looked for: from the root of each path in order, that root and each
    parent up to the repo root, without repeats. The first directory with a config wins."""
    return list(dict.fromkeys(d for root in component_roots(component) for d in ancestors(root)))


def ancestors(root: str) -> list[str]:
    """The component root, then each parent up to the repo root ("."): where linters and type checkers look."""
    dirs = []
    while root not in (".", ""):
        dirs.append(root)
        root = posixpath.dirname(root)
    return dirs + ["."]


def in_dir(d: str, name: str) -> str:
    return name if d == "." else f"{d}/{name}"


AST_GREP_LANGUAGES = {
    "python": (".py", ".pyi"), "py": (".py", ".pyi"),
    "typescript": (".ts", ".mts", ".cts"), "ts": (".ts", ".mts", ".cts"), "tsx": (".tsx",),
    "javascript": (".js", ".jsx", ".mjs", ".cjs"), "js": (".js", ".jsx", ".mjs", ".cjs"), "jsx": (".js", ".jsx"),
    "kotlin": (".kt", ".kts"), "kt": (".kt", ".kts"), "rust": (".rs",), "rs": (".rs",), "swift": (".swift",),
    "go": (".go",), "golang": (".go",), "java": (".java",), "c": (".c", ".h"),
    "cpp": (".cpp", ".cc", ".cxx", ".hpp", ".hh", ".hxx", ".h"), "c++": (".cpp", ".cc", ".cxx", ".hpp", ".hh", ".hxx", ".h"),
    "csharp": (".cs",), "cs": (".cs",), "c#": (".cs",), "ruby": (".rb",), "rb": (".rb",), "php": (".php",),
    "html": (".html", ".htm"), "css": (".css",), "bash": (".sh", ".bash"), "sh": (".sh", ".bash"),
    "lua": (".lua",), "scala": (".scala", ".sc"), "hcl": (".hcl", ".tf"),
}


# The audit's ownership per file list (by the list's identity, like _LISTED): component adapters' checks are handed
# only the file list, so owned_files reads which files the core gave each component (the most specific path wins)
_OWNERSHIP: dict[int, tuple[list[str], dict[str, list[str]]]] = {}


def register_ownership(files: list[str], owned: dict[str, list[str]]) -> None:
    if len(_OWNERSHIP) > 8:
        _OWNERSHIP.clear()
    _OWNERSHIP[id(files)] = (files, owned)


def owned_files(files: list[str], component: dict, owned: list[str] | None = None) -> list[str]:
    """The files the component owns: as the audit passes them, or as the audit assigned them for this file list
    (register_ownership), else those its paths match (outside .slop-dr/)."""
    if owned is not None:
        return owned
    hit = _OWNERSHIP.get(id(files))
    if hit is not None and hit[0] is files and component.get("name") in hit[1]:
        return hit[1][component["name"]]
    return [f for f in files if not f.startswith(".slop-dr/") and config.path_matches(f, component["paths"])]


def _rule_scope(text: str) -> list[tuple[str, list[str]]]:
    """(language, files globs) of each YAML document in an ast-grep rule file, read line by line. A rule with
    `severity: off` reports nothing, so it has no scope."""
    scopes = []
    for doc in re.split(r"(?m)^---\s*$", text):
        if re.search(r"""(?m)^severity:\s*['"]?off['"]?\s*(?:#.*)?$""", doc):
            continue
        language, globs, in_files = None, [], False
        for line in doc.splitlines():
            if m := re.match(r"language:\s*['\"]?([^'\"#\s]+)", line):
                language, in_files = m[1].lower(), False
            elif m := re.match(r"files:\s*(.*)", line):
                in_files = True
                globs += [g.strip().strip("'\"") for g in m[1].strip().strip("[]").split(",") if g.strip()]
            elif in_files and (m := re.match(r"\s+-\s*(.+)", line)):
                globs.append(m[1].split(" #")[0].strip().strip("'\""))
            elif line[:1] not in ("", " ", "\t", "#"):
                in_files = False
        if language:
            scopes.append((language, globs))
    return scopes


_RULE_FILES: dict[int, tuple[list[str], list[str]]] = {}


RULES_DIR = ".slop-dr/rules"


def _rules_run(repo: Path, files: list[str]) -> bool:
    """An ast-grep project config (sgconfig.yml) in the repo lists .slop-dr/rules among its `ruleDirs`: without
    one, `ast-grep scan` finds no project and runs none of the rules. ponytail: a block or flow list of plain
    paths, read line by line"""
    for f in files:
        if posixpath.basename(f) not in ("sgconfig.yml", "sgconfig.yaml"):
            continue
        try:
            text = (Path(repo) / f).read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        m = re.search(r"(?ms)^ruleDirs:\s*(\[[^\]]*\]|(?:\n\s+-[^\n]*)+)", text)
        dirs = re.findall(r"""[\[,-]\s*['"]?([^'",\]\s#]+)""", m[1]) if m else []
        if any(posixpath.normpath(posixpath.join(posixpath.dirname(f), d)) == RULES_DIR for d in dirs):
            return True
    return False


def ast_grep_rules(repo: Path, files: list[str], owned: list[str]) -> list[str]:
    """The .slop-dr/rules/*.yml (or .yaml) files that can see at least one owned file: their language's extensions,
    and their `files:` globs when present. A rule whose language cannot be read credits nothing, and no rule
    counts unless an sgconfig.yml lists the folder (ast-grep runs none without one) or with `severity: off`."""
    credited = []
    # The rule files, found once per file list (each component asks twice), when ast-grep can run them
    for rule in _per_list(_RULE_FILES, files, lambda: [f for f in files if f.startswith(".slop-dr/rules/")
                                                        and re.fullmatch(r"\.slop-dr/rules/[^/]+\.ya?ml", f)]
                          if _rules_run(repo, files) else []):
        try:
            text = (Path(repo) / rule).read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        for language, globs in _rule_scope(text):
            exts = AST_GREP_LANGUAGES.get(language, ())
            # ast-grep `files:` globs are relative to the project root, and `*` crosses `/`, as fnmatch does
            if exts and any(f.endswith(exts) and (not globs or any(fnmatch.fnmatch(f, g) for g in globs))
                            for f in owned):
                credited.append(rule)
                break
    return credited


def _marked_banned(text: str) -> bool:
    """True when the rule file has a top-level `metadata:` block with `slop-dr: banned-api`, read line by line."""
    inside = False
    for line in text.splitlines():
        if line[:1] not in ("", " ", "\t", "#"):
            inside = re.match(r"metadata:\s*(#.*)?$", line) is not None
        elif inside and re.match(r"""\s+slop-dr:\s*['"]?banned-api['"]?\s*(#.*)?$""", line):
            return True
    return False


def banned_api_rules(repo: Path, rules: list[str]) -> list[str]:
    """The ast-grep rule files among `rules` that declare themselves a banned-API list."""
    marked = []
    for rule in rules:
        try:
            if _marked_banned((Path(repo) / rule).read_text(encoding="utf-8-sig", errors="replace")):
                marked.append(rule)
        except OSError:
            continue
    return marked


def _per_list(store: dict, files: list[str], make):
    hit = store.get(id(files))
    if hit is None or hit[0] is not files:
        if len(store) > 8:
            store.clear()
        hit = store[id(files)] = (files, make(files) if make is frozenset else make())
    return hit[1]
