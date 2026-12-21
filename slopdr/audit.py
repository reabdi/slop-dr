"""Static audit: levels per component, ranked gaps, and metrics, written to .slop-dr/audit.{json,md}."""
import fnmatch
import functools
import json
import os
import posixpath
import re
import tempfile
import textwrap
import tomllib
from dataclasses import asdict, replace
from pathlib import Path

from slopdr import check, config, draft_kinds, findings, gitstats, hunt, jsonc, maps
from slopdr.adapters import (
    AWAY_WHY,
    ENCODE,
    JS_TEST_FILE,
    OTHER_CI,
    OTHER_CI_REMEDY,
    POINTS_AWAY,
    RULE_CHECKS,
    RUNNER_EXTS,
    SHELL_TEST,
    Check,
    ancestors,
    ast_grep_rules,
    ci_runs,
    ci_text,
    component_root,
    component_roots,
    gates,
    in_ci_detail,
    in_dir,
    layer3_checks,
    load_adapters,
    load_component_adapters,
    mentions,
    opaque_commands,
    opaque_reason,
    other_ci,
    outside_testpaths,
    register_ownership,
    shown,
    standard_checks,
    test_files,
    test_gate,
    unfollowed,
    unread_scripts,
    with_callees,
    words_of,
    workflows,
)
from slopdr.adapters.core import RULES_DIR, _rules_run
from slopdr.vendor import PR_TEMPLATES

RATCHET = ".slop-dr/bin/check.py"
NO_RATCHET = "no CI workflow for this component runs check.py"
VERIFY = ".slop-dr/bin/verify.py"
BLIND_VERIFY = ("CI may run this component's tests through a command or CI system the audit does not read: read what "
                "it runs, then settle it with a \"declared\" entry (see /slop-dr:audit).")
NO_TEST_FILES = "the component has no test files"
# A file named as a test by a convention no runner the audit
# knows reads; its runner (a package script, node itself) is not read, so the check is unknown, not na
OTHER_TEST_NAME = re.compile(r"(?:^|/)tests?[-_][^/]+\.(?:[cm]?[jt]sx?|sh|bash)$|[-_]tests?\.(?:[cm]?[jt]sx?|sh|bash)$")
ASSERTS = re.compile(r"\bnode:(?:test|assert)\b|\bassert(?:\.\w+)?\s*\(|\bexpect\s*\(|^\s*(?:assert|test)\s+-?\S", re.MULTILINE)
OTHER_TESTS = "test files no runner the audit knows reads ({}): what runs them is not read"
OUTSIDE_TESTPATHS = ("the only CI pytest run that could reach this component collects its config's testpaths, which "
                     "hold none of its test files ({}); a run of its own may exist where the audit cannot see it")
NO_RUST_TESTS = "the component has no tests: no #[test] function, no tests/ or benches/ file and no doctest in its Rust"
RUST_TEST_REMEDY = "Add tests (a #[test] function, a tests/ file or a doctest) for this crate; CI's cargo test runs them."
NO_GO_TESTS = "the component has no tests: no _test.go file in its Go"
GO_TEST_REMEDY = "Add tests (a _test.go file) for this package; CI's go test runs them."
NO_SCRIPT_TESTS = ("the component has no tests: no file a test runner reads, no test folder and no <x>_test.sh beside "
                   "its own <x>.sh")
SCRIPT_TEST_REMEDY = "Add tests (a <x>_test.sh beside the script <x>.sh it tests) and run them in a CI step."
# a test attribute (#[test], #[tokio::test], #[rstest], #[test_case(..)]) or a property-test macro
RUST_TEST = re.compile(r"#\[\s*(?:[\w:]+::)?\w*test\w*\b|\b(?:proptest|quickcheck)!")
# a code fence in a doc comment, and its info string; rustdoc runs or compiles one with none, `rust` or one of its
# own attributes. A README the docs include (`#![doc = include_str!(..)]`) may hold doctests too
RUST_DOC_FENCE = re.compile(r"(?m)^\s*//[/!]\s*```\s*([\w,-]*)")
RUST_DOCTEST_INFO = re.compile(r"(?:rust|no_run|should_panic|compile_fail|edition\d+)\b")
RUST_DOC_INCLUDE = re.compile(r"#!?\[\s*doc\s*=\s*include_str!")


def _doctest(text: str) -> bool:
    if RUST_DOC_INCLUDE.search(text):
        return True
    infos = [m[1] for m in RUST_DOC_FENCE.finditer(text)][::2]  # opening fences: every other one
    return any(not i or RUST_DOCTEST_INFO.match(i) for i in infos)
# Kinds with a verification adapter whose own test suite in CI still counts for l3.verify_in_ci: their adapters
# add contract, snapshot, case and migration checks on top of the repo's tests rather than replacing them.
SUITE_KINDS = ("api", "cli", "data-model")
SHELL_CLI_WHY = ("the component holds only shell scripts: the cli adapter's checks (pinned runs, error cases, "
                 "interface snapshots) are for a program's own command line")
HONEST_NO_TESTS = "no CI workflow for this component runs its test suite"
HONEST_TEST_REMEDY = "Run this component's test suite in a CI workflow."
TIER = ".slop-dr/bin/tier.py"
VERIFY_INIT = "/slop-dr:verify-init"
WEIGHTS = {1: 4, 2: 4, 3: 2}
IGNORED = ["audit.json", "audit.md", "audit.prev.json", "evidence/", "__pycache__/"]
LEVELS_FILE = "levels.json"  # committed: never in IGNORED
HEADLINE_WIDTH = 119
STEP_LINES = 2  # lines of one headline step: 1 + 5 (components) + 1 + 3 * 2 + 2 (adopting) = 15 at most
PROSE_LINE = re.compile(r"\s*(?:[-*]|\d+\.)\s")
FENCE = re.compile(r"\s*(```|~~~)")
PR_ONLY_WARNING = ("The ratchet runs only on pull requests, but other workflows run on push. "
                   "Commits pushed straight to a branch are not checked.")
CONDITIONAL_WARNING = ("Conditional CI jobs (if:): {n}. A check that only such a job passes says (in a "
                       "conditional job), and a job whose condition is false or names only another event is not "
                       "counted: {files}")
CONTINUE_WARNING = "{n} CI steps or jobs have continue-on-error and are not counted: {files}"
MANUAL_WARNING = "{n} {workflows} only on manual or scheduled triggers and {are} not counted: {files}"
TAG_WARNING = "{n} {workflows} only on pushed tags (a release, after the merge) and {are} not counted: {files}"
EVENT_WARNING = "{n} {workflows} on {events}, not on push or pull request, and {are} not counted: {files}"
MANUAL_TRIGGERS = {"workflow_dispatch", "schedule", "workflow_call"}
IGNORED_SKILL = "{} exists but is git-ignored, so it cannot be committed"
IGNORED_SKILL_WARNING = ("The verification skill {} is git-ignored, so it cannot be committed. Change .gitignore so "
                         "that it no longer ignores that path.")
JUDGEMENT = "_None recorded. Judgement findings do not affect the levels above._"
JUDGEMENT_FILE = ".slop-dr/judgement.md"
JUDGEMENT_NOTE = "_Judgement findings do not affect the levels above._"
GUARDRAILS_NOTE = ("Each cell counts the checks that pass for that layer. The level is the highest rung at which "
                   "every check passes; one failing basic check, or one the audit could not tell, holds it at 0.")
COULD_NOT_TELL = "Could not tell"
COULD_NOT_TELL_NOTE = ("_The audit could not judge these checks. They earn no credit and hold the level, but they "
                       "are not failures: tell the audit what each one names, then re-run it._")
DECLARED = "Declared"
DECLARED_NOTE = ("_These results rest on a reading of the repository recorded in the component's \"declared\" in "
                 f"{config.CONFIG_PATH}, not on the script. The audit re-checks each one's file and line every run._")
DECLARED_FAIL = ("Make CI run this check for the component, then update or remove its \"declared\" entry in "
                 f"{config.CONFIG_PATH} and re-run the audit.")
# A declared fail of a check no CI run settles (a contract file) is fixed where its evidence points
DECLARED_FIX = ("Fix what the declared evidence names for the component, then update or remove its \"declared\" "
                f"entry in {config.CONFIG_PATH} and re-run the audit.")
# A rule check declared failing is fixed by writing the rule, not by a CI step
DECLARED_RULE_FAIL = ("Write the rule with /slop-dr:encode, then update or remove its \"declared\" entry in "
                      f"{config.CONFIG_PATH} and re-run the audit.")
DECLARED_WINDOW = 3  # a quoted command must appear within this many lines of the line the evidence names
# Extensions counted as code when looking for code no stack adapter reads.
CODE_EXTENSIONS = (".py", ".pyi", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".kt", ".kts", ".java", ".scala",
                   ".groovy", ".rs", ".swift", ".m", ".mm", ".go", ".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".cs",
                   ".fs", ".rb", ".php", ".lua", ".sh", ".bash", ".dart", ".ex", ".exs", ".erl", ".hs", ".ml", ".clj",
                   ".jl", ".zig", ".vue", ".svelte", ".r", ".pl", ".tf")
# Extensions the python and typescript stacks read; every other code extension is drafted by language.
# Files the plugin installs in a verification skill; .slop-dr/ files are never owned.
PLUGIN_FILES = ".claude/skills/verify-*/*"
STACK_EXTENSIONS = (".py", ".pyi", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts")
LANGUAGES = {".kt": "kotlin", ".kts": "kotlin", ".java": "java", ".scala": "scala", ".groovy": "groovy",
             ".rs": "rust", ".swift": "swift", ".m": "objc", ".mm": "objc", ".go": "go", ".c": "c", ".h": "c",
             ".cc": "cpp", ".cpp": "cpp", ".cxx": "cpp", ".hpp": "cpp", ".cs": "csharp", ".fs": "fsharp",
             ".rb": "ruby", ".php": "php", ".lua": "lua", ".sh": "shell", ".bash": "shell", ".dart": "dart",
             ".ex": "elixir", ".exs": "elixir", ".erl": "erlang", ".hs": "haskell", ".ml": "ocaml", ".clj": "clojure",
             ".jl": "julia", ".zig": "zig", ".vue": "vue", ".svelte": "svelte", ".r": "r", ".pl": "perl",
             ".tf": "terraform"}
DRAFT_MIN_FILES = 5
# languages drafted with a stack of their own; every other one is drafted with the generic stack
DRAFT_STACKS = ("python", "typescript", "go", "rust")
DRAFT_MAX_DIRS = 8
DRAFT_MIN_ROOT = 3  # fewer source files of its stack, beside other components, and the root is no component
DRAFT_BUILD_FILES = {"package.json", "go.mod", "Cargo.toml", "pyproject.toml", "setup.py", "setup.cfg"}
# Never drafted from or owned by default: test fixtures, vendored code, generated code, docs. Code in them, and
# generated files anywhere, are drafted into `exclude`.
DRAFT_SKIP_DIRS = {"fixtures", "testdata", "__fixtures__", "vendor", "_vendor", "vendored", "extern", "third_party",
                   "node_modules", ".venv", "generated", "docs"}
# A `docs` folder below one of these is part of an app's source (a docs feature's components, a `/docs` route), kept.
DRAFT_SOURCE_TREES = {"src", "app", "components"}
# A build file under one of these is test data of the enclosing component, never a component root of its own.
DRAFT_TEST_DIRS = {"test", "tests", "__tests__", "spec", "testing"}
# Example, demo, and sample apps and project templates, skipped like fixtures when they are at the repository root
# or hold a build file; elsewhere such a name is often product code (`core/playground/`, `routes/demo/`).
# `templates/` is skipped only when it holds a build file: at the root it is often web templates.
DRAFT_EXAMPLE_DIRS = {"example", "examples", "demo", "demos", "sample", "samples", "playground", "sandbox",
                      "cookbook", "templates"}
# Benchmark and end-to-end test trees: every package in one (one per scenario and framework) is one component
DRAFT_BENCH_DIRS = {"benchmark", "benchmarks", "bench", "e2e"}
DRAFT_MAX_SIBLINGS = 8  # more roots of one stack under one parent are drafted as one component over the parent
DRAFT_MAX_SPLIT = 25  # above this many drafted components, members and configured packages fold too
DRAFT_SKIP_FILES = ("*_pb2.py", "*.gen.*")
NAMED_FIXTURES = re.compile(r"[\w.-]+[-_]fixtures")
# a parent folder of vendored packages (an external-crates/): its packages are one component
DRAFT_VENDORED = re.compile(r"externals?(?:[-_][a-z]+)?|_?vendored")  # packages/_vendored
DRAFT_RUNNER = re.compile(r"\.?(vitest|jest|playwright|cypress|karma|mocharc|ava)\b")  # a test runner's config file
VENDORED_WHY = ("folded {n} vendored packages under `{parent}/` (copies of other projects' code) into one component. To "
                "split one back out, remove its `<package>/**` glob from these paths and add a component with that glob.")
SHARED_WHY = ("folded {n} published packages under `{parent}/` that share stack and tooling (no linter or type checker "
              "config of their own, the same tsconfig chain and strictness, the same test runners) into one component. To "
              "split one back out, remove its `<package>/**` glob from these paths and add a component with that glob.")
FAMILY_WHY = ("folded {n} published packages under `{parent}/` that share stack and tooling (the same linter and type "
              "checker config files with the same content, the same tsconfig chain and strictness, the same test runners "
              "and package script names) into one component. To split one back out, remove its `<package>/**` glob from "
              "these paths and add a component with that glob.")
DRAFT_FAMILY_MIN = DRAFT_MAX_SPLIT + 1  # this many packages with their own identical configs fold into one
INTERNAL_WHY = ("folded {n} internal crates (`publish = false`) under `{parent}/` into one component. To split one back "
                "out, add a component with its `<crate>/**` glob.")
SHEBANG = re.compile(r"#!\S*(?:/|env\s+)(?:ba|z|da|k)?sh\b")
VIM_DIRS = {"plugin", "autoload"}
BENCH_WHY = "benchmarks of the package `{root}`, not a package of its own"
EXAMPLE_TREE_WHY = "example, demo or sample project (its folder is named for one), not a package of the product"
TEST_UTILS = re.compile(r"_?test[-_]?utils?|_?testing[-_]utils?")  # a family's shared test helpers package
EXAMPLE_WHY = "example or test-data project inside the package `{root}`, not a package of its own"
TEST_FIXTURE_WHY = "test fixtures of the crate `{crate}`: cargo builds no file in this folder"
# A package holding one of these has a linter or type checker config of its own and is never folded with siblings.
DRAFT_CONFIG_FILES = ("ruff.toml", ".ruff.toml", "mypy.ini", ".mypy.ini", "pyrightconfig.json", "ty.toml",
                      ".eslintrc*", "eslint.config.*", ".oxlintrc*", "oxlintrc*", "oxlint.config.*", "biome.json",
                      "biome.jsonc")
DRAFT_PY_TOOLS = {"ruff", "mypy", "pyright", "basedpyright", "pylint", "ty"}  # pyproject.toml [tool.*] tables
DRAFT_GLOB = re.compile(r"(\*\*|\*|\?)")
CI_PATH = re.compile(r"(?<![\w./-])(?:\./)?[\w.-]+(?:/[\w.-]+)*\.(?:sh|bash|py|mjs|cjs|js|ts)\b")  # a script CI names
UNSUPPORTED_NOTE = ("Give that code its own component with stack `generic`, or a dedicated stack when one exists, "
                    "so its checks are counted.")
# Gaps of equal priority are fixed in this order: what a later check builds on comes first.
# Steps about adopting Slop Doctor itself, kept out of the headline and Top gaps until the config is committed.
ADOPTION = {"l1.suppressions_ratcheted", "l2.ratchet_in_ci", "review.tier_in_ci"}
ADOPTING = "Adopting Slop Doctor"
ADOPTING_NOTE = ("_These steps set up Slop Doctor itself. They join Top gaps once "
                 f"{config.CONFIG_PATH} is committed._")


def _adoption(cid: str) -> bool:
    return cid in ADOPTION or cid.startswith("l3.")


def _split(result: dict) -> tuple[list[dict], list[dict]]:
    """(gaps shown in the headline and Top gaps, adoption gaps shown on their own): every gap is shown as usual
    once the config is committed."""
    # A rule gap no finding names a concrete candidate for (findings._generic_advice) is no step
    gaps = [g for g in result.get("gaps", []) if not g.get("generic")]
    if result.get("config_committed", True):
        return gaps, []
    return ([g for g in gaps if not g.get("adoption")], [g for g in gaps if g.get("adoption")])


PREREQUISITES = ["l2.linter_configured", "l2.typechecker_configured", "l1.banned_api_list", "l1.boundaries_declared",
                 "l3.kind_set", "l3.verify_skill_present", "l3.doctor_command", "l3.maps_wellformed"]


CODEOWNERS = [".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS"]  # GitHub reads the first one found
HEADING_LINE = re.compile(r" {0,3}#{1,6}\s+(.*)")
# section name -> words, any of which in a heading (case-insensitive) makes that heading the section
PR_SECTIONS = {"risk": ("risk",), "how to revert": ("revert", "undo", "roll back", "rollback")}
# any line of a template (heading, checklist item, comment) with one of these asks how the change was tested:
# "Tested locally", "added a test", "## Verification", "## Validation", "Test plan", "How tested"
TESTING_PROMPT = re.compile(r"\btest|\bverif|\bvalidat", re.IGNORECASE)
URL = re.compile(r"\S+://\S+")  # a link is no prompt: pydantic's `docs/validation/...` contributing guide


def asks_testing(text: str) -> bool:
    return bool(TESTING_PROMPT.search(URL.sub(" ", text)))
OBSERVED_NOTE = "_Observed checks are reported with their result and do not affect the levels above._"


def _codeowners_rules(text: str) -> list[tuple[re.Pattern, bool, bool, list[str]]]:
    """Per CODEOWNERS line, in order: (regex, matches a file itself, matches what is below a directory it
    matches, owners). An empty owner list un-assigns."""
    rules = []
    for line in text.splitlines():
        tokens = line.split()
        if not tokens or tokens[0].startswith("#"):
            continue
        owners = []
        for t in tokens[1:]:
            if t.startswith("#"):
                break
            owners.append(t)
        pattern = tokens[0]
        dir_only = pattern.endswith("/")
        pattern = pattern.rstrip("/")
        anchored = "/" in pattern  # a leading or inner slash anchors at the root, as in .gitignore
        pattern = pattern.lstrip("/")
        if not pattern:
            continue
        out = "".join({"**/": "(?:.*/)?", "/**": "/.*", "**": ".*", "*": "[^/]*", "?": "[^/]"}.get(p, re.escape(p))
                      for p in re.split(r"(\*\*/|/\*\*$|\*\*|\*|\?)", pattern))
        # a literal last segment (`/src`, `apps/`) also owns what is below that directory; `docs/*` owns only the
        # files directly in docs, as GitHub documents
        nested = dir_only or not any(ch in pattern.rsplit("/", 1)[-1] for ch in "*?")
        rules.append((re.compile(("" if anchored else "(?:.*/)?") + out), not dir_only, nested, owners))
    return rules


@functools.lru_cache(maxsize=1 << 16)
def _matches(regex: re.Pattern, path: str) -> bool:
    return regex.fullmatch(path) is not None  # the same folders recur for every file below them


def _owners(rules: list, path: str) -> list[str]:
    """The owners the last matching rule gives path (GitHub semantics), or [] when none matches."""
    parents = ["/".join(path.split("/")[:k]) for k in range(1, path.count("/") + 1)]
    for regex, files, nested, owners in reversed(rules):
        if (files and regex.fullmatch(path)) or (nested and any(_matches(regex, d) for d in parents)):
            return owners
    return []


CONTRIBUTING = ("CONTRIBUTING.md", ".github/CONTRIBUTING.md", "docs/CONTRIBUTING.md")
# "Pull requests are currently disabled", "we do not accept pull requests"
NO_PRS = re.compile(r"(?i)\bpull requests? (?:are|is) (?:currently |temporarily )?(?:not accepted|disabled|closed|"
                    r"turned off|not being accepted)|\b(?:do|does|will) not accept (?:any )?pull requests?|"
                    r"\bnot accepting (?:any )?pull requests?")


def prs_refused(repo: Path, files: list[str]) -> str | None:
    """Where a contributing guide says the repo takes no pull requests (file:line), else None: from outsiders, as a
    rule (maintainers may still open them, so only the advice to add a template is dropped)."""
    for f in CONTRIBUTING:
        if f in files:
            for i, line in enumerate((repo / f).read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if NO_PRS.search(line):
                    return f"{f}:{i}"
    return None


def prs_disabled(repo: Path, files: list[str]) -> str | None:
    """Where the team itself works without pull requests (file:line), else None: an agent instruction file says so (no
    pull requests or reviews, a solo project, commit straight to main), or a contributing guide turns them off for
    everyone, naming no outsiders, and nothing in the repo (a template, CODEOWNERS, pull request checks) says
    otherwise."""
    from slopdr import bite_gate
    got = bite_gate.no_prs_said(repo, files)  # the one reader gate_after_merge uses too
    if got:
        return got[0]
    where = prs_refused(repo, files)
    if where is None:
        return None
    f, _, n = where.rpartition(":")
    line = (repo / f).read_text(encoding="utf-8", errors="replace").splitlines()[int(n) - 1]
    return where if not bite_gate.OUTSIDERS.search(line) and bite_gate.uses_prs(repo, files) is None else None


def _review_checks(repo: Path, files: list[str], comps: list[dict], owned: dict[str, list[str]]) -> list[dict]:
    """The repo-wide review-process checks, all observed, sorted by id. A repo whose contributing guide says it
    takes no pull requests has no pull request review to check: each is not applicable."""
    if where := prs_disabled(repo, files):
        return [{"id": cid, "result": "na", "detail": f"the repository takes no pull requests ({where})", "remedy": "",
                 "observed": True}
                for cid in ("review.codeowners", "review.pr_template", "review.review_md", "review.tier_in_ci")]
    rows = []
    template = next((t for t in PR_TEMPLATES if t in files), None)
    if template is None:
        missing, detail = None, "no pull request template"
    else:
        text = (repo / template).read_text(encoding="utf-8", errors="replace")
        headings = [m[1].lower() for line in text.splitlines() if (m := HEADING_LINE.fullmatch(line.rstrip()))]
        missing = ([] if asks_testing(text) else ["testing"]) + [
            name for name, words in PR_SECTIONS.items() if not any(w in h for h in headings for w in words)]
        detail = (f"{template} has no section for: {', '.join(missing)}" if missing
                  else f"{template} has sections for testing, risk, and how to revert")
    rows.append(("review.pr_template", template is not None and not missing, detail,
                 f"Add a pull request template (one of {', '.join(PR_TEMPLATES)}) with a heading for each of: "
                 "how it was tested, the risk, and how to revert the change."))

    owners_file = next((f for f in CODEOWNERS if f in files), None)
    if owners_file is None:
        unowned, detail = None, "no CODEOWNERS file"
    else:
        rules = _codeowners_rules((repo / owners_file).read_text(encoding="utf-8", errors="replace"))
        targets = {f for f in files if f.startswith(".github/workflows/")}
        # the config steers the audit (its `declared` entries too), so it needs an owner; the other .slop-dr/ files
        # are generated or vendored and never counted
        targets |= {config.CONFIG_PATH} if (repo / config.CONFIG_PATH).is_file() else set()
        targets |= {f for c in comps if c.get("sensitive") for f in owned[c["name"]]}
        unowned = sorted(f for f in targets if not _owners(rules, f))
        detail = (f"{len(unowned)} paths have no owner in {owners_file}: {', '.join(unowned[:5])}" if unowned
                  else f"{owners_file} assigns an owner to every workflow, the Slop Doctor config, and every file of "
                       "a sensitive component")
    owns = f"assigns an owner to .github/workflows/, {config.CONFIG_PATH}, and every sensitive component's paths."
    rows.append(("review.codeowners", owners_file is not None and not unowned, detail,
                 f"Add a CODEOWNERS file ({', '.join(CODEOWNERS)}) that {owns}" if owners_file is None
                 else f"Extend {owners_file} so that it {owns}"))

    present = "REVIEW.md" in files
    rows.append(("review.review_md", present, "REVIEW.md exists" if present else
                 IGNORED_SKILL.format("REVIEW.md") if (repo / "REVIEW.md").is_file() else "no REVIEW.md",
                 "Add a short REVIEW.md at the repository root that tells reviewers what matters in this repo: "
                 "the risky areas, what must be tested by hand, and what to reject."))

    named = workflows(repo, files)
    on_pr = with_callees(named, {name for name, wf in named if "pull_request" in wf["triggers"]})
    runner = next((posixpath.basename(name) for name, wf in named
                   if name in on_pr and mentions("\n".join(wf["commands"]), [TIER])), None)
    rows.append(("review.tier_in_ci", runner is not None,
                 f"{runner} runs {TIER} on pull requests" if runner else f"no CI workflow runs {TIER} on pull requests",
                 (f"Run `slopdr vendor --repo .` to add .github/workflows/slop-dr-tier.yml, or add a step running "
                  f"`python3 {TIER} --base-ref <base> --github` to a workflow that runs on pull_request.")))
    out = [{"id": cid, "result": "pass" if ok else "fail", "detail": detail, "remedy": "" if ok else remedy,
            "observed": True} for cid, ok, detail, remedy in rows]
    # A guide that refuses outside pull requests gets no "add a template" advice; the rest is computed
    if template is None and (where := prs_refused(repo, files)):
        out = [{**r, "result": "na", "remedy": "", "detail": f"the contributing guide refuses outside pull requests "
                f"({where}): no template for them"} if r["id"] == "review.pr_template" else r for r in out]
    return sorted(out, key=lambda r: r["id"])


def _covers(cwd: str, root: str) -> bool:
    """A check entry run in cwd covers the component at root: cwd is ".", the root, a parent of it, or inside it."""
    cwd = posixpath.normpath(cwd)
    return "." in (cwd, root) or cwd == root or root.startswith(cwd + "/") or cwd.startswith(root + "/")


FORMAT_TOOL = {"golangci": "golangci-lint", "ast_grep": "ast-grep", "eslint": "eslint", "mypy": "mypy",
               "pyright": "pyright", "ruff": "ruff", "tsc": "tsc"}  # the tool a check entry's normalizer reads


def _entry_covers(entry, comp: dict, adapters: dict, has_rules: bool, owned: list[str]) -> bool:
    """A check entry covers the component when its cwd relates to the component's root, its `paths` (when
    given) match a file the component owns, and its tool can see the component: ast-grep needs a rule credited
    to it; another tool some stack adapter lists must be listed by the component's own stack adapter (a Go tool run
    above the component's own go.mod does not reach it); a tool no adapter lists is credited only when the entry says
    which files it reads, with `paths`."""
    if not (isinstance(entry, dict) and isinstance(entry.get("cwd"), str)
            and _covers(entry["cwd"], component_root(comp))):
        return False
    if "paths" in entry and not any(config.path_matches(f, entry["paths"]) for f in owned):
        return False
    tool = entry.get("tool")
    known = any(tool in a.meta.get("tools", []) for a in adapters.values())
    if not known and entry.get("format") in FORMAT_TOOL:
        # an entry renamed per module (`golangci-lint-tools`, as the Go scaffold names a nested module's) runs
        # the tool its format reads
        tool, known = FORMAT_TOOL[entry["format"]], True
    if tool == "ast-grep":
        return has_rules
    own = adapters[comp["stack"]].meta.get("tools", []) if comp["stack"] in adapters else []
    if comp["stack"] == "go" and tool in own:
        # a Go tool's `./...` stops at a nested go.mod: run above the component's own module, it lints none of it
        cwd = posixpath.normpath(entry["cwd"])
        inner = [d for f in owned if posixpath.basename(f) == "go.mod" and (d := posixpath.dirname(f) or ".") != cwd
                 and (cwd == "." or d.startswith(cwd + "/"))]
        gos = [f for f in owned if f.endswith(".go")]
        if inner and gos and all(any(f.startswith(d + "/") for d in inner) for f in gos):
            return False
    return tool in own or (not known and "paths" in entry)


def _ratchet_broken(repo: Path, files: list[str], entries) -> str | None:
    """Why check.py fails on every run whatever the change: a check entry without a string tool, format, command
    or cwd (check.py refuses the config), or an ast-grep entry with no sgconfig.yml at or above its cwd that lists
    .slop-dr/rules (`ast-grep scan` finds no project). None when neither."""
    for i, e in enumerate(entries if isinstance(entries, list) else []):
        missing = [k for k in ("tool", "format", "command", "cwd") if not isinstance(e, dict) or not isinstance(
            e.get(k), str)]
        if missing:
            return f"check entry {i} has no string {', '.join(missing)} (check.py refuses the config)"
        if e["tool"] == "ast-grep" or e["format"] == "ast_grep":
            here = [f for d in ancestors(posixpath.normpath(e["cwd"]))
                    for f in (in_dir(d, "sgconfig.yml"), in_dir(d, "sgconfig.yaml")) if f in files]
            if not _rules_run(repo, here):
                return (f"the ast-grep check entry cannot run: no sgconfig.yml at or above its cwd ({e['cwd']}) lists "
                        f"{RULES_DIR} in ruleDirs, so `ast-grep scan` finds no project")
    return None


def _core_checks(repo: Path, files: list[str], comp: dict, ci: str, suppressions: dict[str, int],
                 ratcheted: set[str], note: str, covered: bool) -> list[Check]:
    # the skill must be in the file list (tracked, or untracked and not ignored) so it can be committed
    skill = f"{maps.skill_dir(comp)}/SKILL.md"
    # A baseline for one kind of suppression comment does not ratchet another kind.
    loose = sorted(rule for rule in suppressions if rule not in ratcheted)
    in_ci = mentions(ci, [RATCHET])
    broken, covered = (covered, False) if isinstance(covered, str) else (None, covered)
    ratchet_remedy = " ".join(([] if in_ci else [f"Add `python3 {RATCHET} check` to a CI workflow."])
                              + ([] if covered else [f"Add a check entry for this component with {ENCODE}."]))
    # (id, layer, rung, passed, description, remedy, finding when failing)
    rows = [
        ("l1.suppressions_ratcheted", 1, 3, in_ci and not loose,
         in_ci_detail("suppression comments are ratcheted in CI", ci, [RATCHET]),
         f"Run {RATCHET} in CI and record a suppressions baseline (check.py baseline --tool suppressions).",
         f"{sum(suppressions[r] for r in loose)} suppression comments with no baseline ({', '.join(loose)})"
         if in_ci else NO_RATCHET),
        ("l2.ratchet_in_ci", 2, 3, in_ci and covered,
         in_ci_detail("the Slop Doctor ratchet runs in CI and a check entry covers this component", ci, [RATCHET]),
         ratchet_remedy,
         f"CI runs check.py, but it fails on every run: {broken}" if in_ci and broken else
         "CI runs check.py but no entry in checks covers this component (an entry for a tool no stack adapter "
         "lists counts only when it has \"paths\"" + ("; a Go entry run above the component's own go.mod does not "
                                                     "reach it" if comp["stack"] == "go" else "") + ")"
         if in_ci else NO_RATCHET),
        ("l3.verify_skill_present", 3, 1, skill in files,
         "a verification skill exists for this component", f"Run {VERIFY_INIT} for this component.",
         IGNORED_SKILL.format(skill) if (repo / skill).is_file() else f"no {skill}"),
    ]
    return [Check(cid, layer, rung, comp["name"], "pass" if ok else "fail", "" if ok else remedy,
                  (desc + (f" ({note})" if note else "")) if ok else "; ".join(t for t in (finding, note) if t))
            for cid, layer, rung, ok, desc, remedy, finding in rows]


# what a generic component's maps need not cover: dotfiles, docs, lockfiles, manifests and config files
NOT_SOURCE = re.compile(r"(?:^|/)(?:\.[^/]*|docs?/.*|(?:LICEN[CS]E|COPYING|NOTICE|CHANGELOG|README)[^/]*|go\.sum|go\.mod"
                        r"|[^/]*\.(?:md|mdx|rst|txt|adoc|lock|lockb|toml|ya?ml|json|jsonc|ini|cfg|conf))$", re.IGNORECASE)


def _layer3_checks(repo: Path, files: list[str], comp: dict, ci: str, comp_adapter, source_globs: list[str],
                   kinds: list[str], gate: str | None = None, components=None) -> tuple[list[Check], dict | None]:
    """The layer 3 checks, and, when the maps are well formed, how many mapped entries can be exercised."""
    skill = maps.skill_dir(comp)
    kind_ok = comp_adapter is not None
    commands = comp["commands"]
    doctor = bool(commands.get("doctor"))
    verify_ci = mentions(ci, [VERIFY])
    # a component adapter may say what else verify.py runs for its kind with a `runnable(component)` hook
    hook = getattr(comp_adapter.module, "runnable", None) if comp_adapter else None
    runnable = bool(commands.get("verify")) or bool(hook and hook(comp)) or (
        comp["kind"] == "agent-pipeline" and bool(commands.get("index")) and bool(commands.get("replay")))
    verify_remedy = " ".join(
        ([] if verify_ci else [f"Add `python3 {VERIFY} ci` to a CI workflow."])
        + ([] if runnable else [
            f"Set commands.verify for this component (or commands.drift, commands.migrate or a verify.snapshots "
            f"entry{', or verify.cases_dir with commands.cli' if comp['kind'] == 'cli' else ''}) with {VERIFY_INIT}."
            if hook else f"Set commands.verify for this component (for an agent pipeline, commands.index "
                         f"and commands.replay) with {VERIFY_INIT}."]))
    rows = [
        ("l3.kind_set", 1, kind_ok, False,
         f"component kind {comp['kind']!r} has a component adapter" if kind_ok
         else f"component kind {comp['kind']!r} has no component adapter",
         f"Set this component's kind in {config.CONFIG_PATH} to one of: "
         f"{', '.join(kinds + [k for k in config.KINDS if k not in kinds and k != 'unclassified'])}. "
         f"{(', '.join(kinds[:-1]) + ' and ' + kinds[-1]) if len(kinds) > 1 else kinds[0]} {'has' if len(kinds) == 1 else 'have'} a verification adapter; "
         f"the others are honest kinds whose layer 3 scores only their tests in CI yet (native-app for a desktop or mobile app, "
         f"library for code that other code imports and that has no app of its own)."),
        ("l3.doctor_command", 1, doctor, False,
         "a doctor command is set" if doctor else "commands.doctor is not set",
         f"Set commands.doctor for this component with {VERIFY_INIT}."),
        ("l3.verify_in_ci", 2, (verify_ci and runnable) or gate is not None, False,
         # an existing test suite CI already runs is wrapped, not rewritten, so it counts as verification in CI
         f"CI runs this component's existing test suite ({gate})" if gate and not (verify_ci and runnable) else
         in_ci_detail("the verification runner runs in CI and this component registers something for it to run",
                      ci, [VERIFY])
         if verify_ci and runnable else
         "CI runs verify.py but this component registers nothing for it to run" if verify_ci
         else "no CI workflow for this component runs verify.py",
         verify_remedy),
    ]
    if not kind_ok:
        rows += [("l3.maps_wellformed", 1, False, True, "not checked: the component kind has no adapter", ""),
                 ("l3.maps_cover_paths", 3, False, True, "not checked: the maps are not well formed", "")]
        return layer3_checks(comp, rows), None

    map_files = maps.load_maps(repo, files, comp, comp_adapter.meta["map_headings"])
    errors = [f"{m.file}: {e}" for m in map_files for e in m.errors]
    wellformed = bool(map_files) and not errors
    rows.append(("l3.maps_wellformed", 1, wellformed, False,
                 f"{len(map_files)} well-formed map file{'s' * (len(map_files) != 1)}" if wellformed
                 else "; ".join(errors[:3]) or f"no map files in {skill}/references/",
                 f"Write or fix the map files in {skill}/references/ with {VERIFY_INIT}."))
    reachable = None
    if wellformed:
        codes = [code for m in map_files for code in m.unreachable.values()]
        reachable = {"entries": sum(len(m.entries) for m in map_files),
                     "unreachable": {code: codes.count(code) for code in sorted(set(codes))}}
        # source a map describes: never a test file, and for the generic stack (whose globs take every file) only
        # code, not docs, lockfiles, manifests or dotfiles
        code = [f for f in files if not findings.test_file(f) and (source_globs != ["*"] or not NOT_SOURCE.search(f))]
        cov = maps.coverage(code, comp, source_globs, map_files, exclude=comp["verify"]["coverage_exclude"])
        uncovered = cov["uncovered_files"]
        counts = f"{cov['matched']} of {cov['files']}"
        detail = (f"{counts} source files are matched by a map; not matched: {', '.join(uncovered[:5])}"
                  + (f" and {len(uncovered) - 5} more" if len(uncovered) > 5 else "") if uncovered
                  else f"every source file of the component is matched by a map ({counts})")
        if cov["excluded"]:
            detail += f"; {cov['excluded']} file{'s' * (cov['excluded'] != 1)} excluded by verify.coverage_exclude"
        rows.append(("l3.maps_cover_paths", 3, not uncovered, False, detail,
                     f"Add maps for the unmatched source files with {VERIFY_INIT}."))
    else:
        rows.append(("l3.maps_cover_paths", 3, False, True, "not checked: the maps are not well formed", ""))
    return layer3_checks(comp, rows) + comp_adapter.module.checks(repo, files, comp, ci, components), reachable


def _is_ci_config(path: str) -> bool:
    return bool(re.fullmatch(r"\.github/workflows/[^/]+\.ya?ml", path)) or any(
        path.startswith(name) if name.endswith("/") else path == name for name in OTHER_CI)


def _stale(repo: Path, listed: set[str], evidence: str, cid: str) -> str | None:
    """Why a declaration's evidence no longer holds, or None. Each hop of the chain is checked against its own
    file: the file must be listed, its line must exist, and each backquoted snippet of that hop must appear within
    DECLARED_WINDOW lines of it. Evidence for an "in CI" check must start in a CI config."""
    chain = config.hops(evidence)
    if cid.endswith("_in_ci") and not _is_ci_config(config.EVIDENCE.match(chain[0])[1]):
        return (f"evidence for {cid} must start in a CI config (a .github/workflows file or another CI system's "
                f"config), not {config.EVIDENCE.match(chain[0])[1]}")
    for hop in chain:
        m = config.EVIDENCE.match(hop)
        path, n = m[1], int(m[2])
        if path not in listed:
            return f"{path} is not in the repository"
        try:
            lines = (repo / path).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return f"{path} cannot be read as a file"
        if not 1 <= n <= len(lines):
            return f"{path} has no line {n}"
        near = "\n".join(lines[max(0, n - 1 - DECLARED_WINDOW):n + DECLARED_WINDOW])
        # a hunt claim's snippet must still end where it did: `cargo test` is gone once the line reads
        # `cargo test --locked` (the fix), though it is still a substring
        missing = [cmd for cmd in config.snippets(hop[m.end():]) if cmd not in near or cid == "hunt" and not
                   re.search(re.escape(cmd) + r"(?![^\S\n]+-|[\w-])", near)]
        if missing:
            return f"`{missing[0]}` is not within {DECLARED_WINDOW} lines of {path}:{n}"
    return None


def _declare(repo: Path, listed: set[str], comp: dict, checks: list[Check]) -> tuple[list[Check], list[dict]]:
    """Apply the component's declarations to the checks the audit computed as unknown: (checks, one record per
    declaration with its status: "applied", "stale", or "not needed" when the audit computed the result)."""
    by_id = {c.id: c for c in checks}
    out, records = [], []
    for c in checks:
        d = comp["declared"].get(c.id)
        if d is None or c.result != "unknown":
            out.append(c)
            continue
        why = _stale(repo, listed, d["evidence"], c.id)
        if why:
            out.append(replace(c, detail=f"declaration stale: {why}; {c.detail}"))
        else:
            out.append(replace(c, result=d["result"], remedy=(DECLARED_RULE_FAIL if c.id in RULE_CHECKS
                                                                  else DECLARED_FAIL if "_in_ci" in c.id else DECLARED_FIX)
                               if d["result"] == "fail" else "",
                               detail=f"{d['result']} (declared): {d['evidence']} (by {d['by']}, {d['date']})"))
        records.append({"component": comp["name"], "id": c.id, **d, "status": "stale" if why else "applied",
                        "why": why})
    for cid, d in sorted(comp["declared"].items()):
        computed = by_id[cid].result if cid in by_id else "na"
        if computed != "unknown":  # a computed result wins
            records.append({"component": comp["name"], "id": cid, **d, "status": "not needed", "computed": computed})
    return out, records


def _level(checks: list[Check], layer: int) -> int | None:
    scored = [c for c in checks if c.layer == layer and c.result != "na" and not c.observed]
    if not scored:
        return None
    level = 0
    for n in (1, 2, 3):
        upto = [c for c in scored if c.rung <= n]
        if not all(c.result == "pass" for c in upto):
            break
        if upto:  # a rung with nothing applicable at or below it is not reached vacuously
            level = n
    return level


def _prose_lines(repo: Path, files: list[str]) -> int:
    """Prose lines of the agent instruction files and the files they point their reader to, as garden reads them."""
    count = 0
    chosen = [f for f in files if findings.agent_instructions(f)]
    for f in chosen + findings._pointed(repo, files, chosen):
        fenced = False
        for line in (repo / f).read_bytes().decode("utf-8", "replace").splitlines():
            if FENCE.match(line):
                fenced = not fenced
            elif not fenced and PROSE_LINE.match(line):
                count += 1
    return count


def _ledger(repo: Path) -> tuple[int, float | None, list[tuple[set[str], dict]]]:
    """Entry count, share at rung 1 to 3, and (the components it names, the entry) for each entry at rung 1 to 3
    (an entry's `component` is a name or a list of names)."""
    entries = sorted((repo / ".slop-dr/ledger").glob("*.json"))
    low, enforced = 0, []
    for e in entries:
        try:
            data = json.loads(e.read_text())
        except (OSError, ValueError):
            continue  # an unreadable entry counts as an entry, not as rung 1 to 3
        if isinstance(data, dict) and data.get("rung") in (1, 2, 3) and not isinstance(data.get("rung"), bool):
            low += 1
            names = data.get("component")
            enforced.append(({n for n in (names if isinstance(names, list) else [names]) if isinstance(n, str)}, data))
    return len(entries), (round(low / len(entries), 4) if entries else None), enforced


def _empty_globs(files: list[str], cfg: dict) -> list[str]:
    """A warning for each `exclude` or component `paths` glob that matches no file: usually a typo or a moved folder."""
    named = [("\"exclude\"", g) for g in cfg["exclude"]] + [
        (f"Component {c['name']!r} \"paths\"", g) for c in sorted(cfg["components"], key=lambda c: c["name"])
        for g in c["paths"]]
    matches = _glob_hits(files)
    return [f"{where} glob {g!r} matches no file in the repository; check its spelling."
            for where, g in named if not matches(g)]


def _glob_hits(files: list[str]):
    """A test whether a glob matches any of `files`."""
    # a glob without wildcards (`folder/**`, a file) is looked up; only the others are matched file by file
    names = {os.path.normcase(f) for f in files}
    dirs = {f[:i] for f in files for i, c in enumerate(f) if c == "/"}

    def matches(g: str) -> bool:
        if g.endswith("/**") and not config._wild(g[:-3]):
            return g[:-3] in dirs
        if not config._wild(g):
            return os.path.normcase(g) in names
        return any(config._glob_matches(f, g) for f in files)
    return matches


def _warnings(repo: Path, files: list[str], comps: list[dict], adapters: dict) -> list[str]:
    found = []
    named = workflows(repo, files)
    flows = [wf for _, wf in named if gates(wf)]
    # a workflow that only a counted workflow calls is counted too
    counted = with_callees(named, {name for name, wf in named if gates(wf)})
    ratchet = [wf for wf in flows if mentions("\n".join(wf["commands"]), [RATCHET])]
    if ratchet and not any("push" in wf["triggers"] for wf in ratchet) and any(
            "push" in wf["triggers"] for wf in flows if wf not in ratchet):
        found.append(PR_ONLY_WARNING)
    # jobs and workflows that never gate a change are not counted as running in CI; say which
    for template, count in ((CONDITIONAL_WARNING, lambda name, wf: wf["conditional"] if name in counted else 0),
                            (CONTINUE_WARNING, lambda name, wf: wf["continue_on_error"] if name in counted else 0)):
        hits = [(posixpath.basename(name), count(name, wf)) for name, wf in named if count(name, wf)]
        if hits:
            found.append(template.format(n=sum(n for _, n in hits), files=", ".join(sorted(f for f, _ in hits))))
    # a reusable workflow runs when called, with its caller's triggers: not manual; one that runs on other events
    # (issues, labels, releases) is named by them
    idle: dict[str, list[str]] = {}
    for name, wf in named:
        if name not in counted and list(wf["triggers"]) != ["workflow_call"]:
            events = ", ".join(sorted(set(wf["triggers"]) - MANUAL_TRIGGERS))
            # a push of tags only (a release.yml) is named as such, not "on push, not on push"
            idle.setdefault("tags" if wf.get("tag_only") else events, []).append(posixpath.basename(name))
    for events, names in sorted(idle.items(), key=lambda kv: (kv[0] != "", kv[0])):
        one = len(names) == 1
        found.append((TAG_WARNING if events == "tags" else EVENT_WARNING if events else MANUAL_WARNING).format(
            n=len(names), workflows="workflow runs" if one else "workflows run", are="is" if one else "are",
            events=events, files=", ".join(sorted(names))))
    found += [f"Component {c['name']!r} has stack {c['stack']!r}, which has no adapter; only the core checks apply. "
              "Use 'generic' to get ast-grep rule support." for c in sorted(comps, key=lambda c: c["name"])
              if c["stack"] not in adapters]
    skills = [f"{maps.skill_dir(c)}/SKILL.md" for c in sorted(comps, key=lambda c: c["name"])]
    found += [IGNORED_SKILL_WARNING.format(s) for s in skills if s not in files and (repo / s).is_file()]
    return found


# a tool's config file at the repository root: `eslint.config.js`, `vite.config.ts`, `.prettierrc.cjs`
ROOT_TOOL_CONFIG = re.compile(r"[\w.-]+\.config\.[cm]?[jt]s|\.[\w-]+rc\.[cm]?js")


def _unsupported(owned: dict[str, list[str]], unowned: list[str], comps: list[dict], adapters: dict) -> list[dict]:
    """Per component (then for unowned files), code files by extension that the component's stack does not read.
    A stack with no adapter reads nothing; the generic stack's `*` reads everything."""
    def counts(paths: list[str], globs: list[str]) -> dict[str, int]:
        found: dict[str, int] = {}
        for f in paths:
            if fnmatch.fnmatchcase(f, PLUGIN_FILES) or ROOT_TOOL_CONFIG.fullmatch(f):
                continue  # the plugin's own driver, a tool's config at the root (eslint.config.js): not stray code
            base = posixpath.basename(f)
            ext = posixpath.splitext(base)[1].lower()
            if ext in CODE_EXTENSIONS and not any(fnmatch.fnmatchcase(base, g) for g in globs):
                found[ext] = found.get(ext, 0) + 1
        return dict(sorted(found.items(), key=lambda kv: (-kv[1], kv[0])))

    rows = [{"component": c["name"], "stack": c["stack"], "counts": counts(
                owned[c["name"]], adapters[c["stack"]].meta["source_globs"] if c["stack"] in adapters else [])}
            for c in sorted(comps, key=lambda c: c["name"])]
    rows.append({"component": None, "stack": None, "counts": counts(unowned, [])})
    return [r for r in rows if r["counts"]]


def _draft_languages(files: list[str], drafted: list[dict], adapters: dict) -> list[dict]:
    """One generic component per other language with at least DRAFT_MIN_FILES code files, over the shallowest
    directories that hold its files and no source file of a drafted component. A file whose directories all hold
    such source, and which its owner does not read, adds its top directory's extension glob (`scripts/*.sh`)."""
    blocked = set()  # every directory holding (at any depth) a source file a drafted component reads
    unread = set()
    by_lang: dict[str, list[str]] = {}
    for f in files:
        if f.startswith(".slop-dr/"):
            continue
        owner = config.component_for(f, drafted)
        # a generic root is a root crate (draft): its own code is its Rust, other languages in it are drafted apart
        # a crate's other files (C examples, Lua resources) are its own: a Rust component reads them all, as generic did
        reads = ["*.rs"] if owner is not None and owner["stack"] in ("generic", "rust") and owner["paths"] == ["**"] \
            else ["*"] if owner is not None and owner["stack"] == "rust" \
            else adapters[owner["stack"]].meta["source_globs"] if owner is not None else []
        if owner is not None and any(fnmatch.fnmatchcase(posixpath.basename(f), g) for g in reads):
            parts = f.split("/")[:-1]
            blocked.update("/".join(parts[:k]) for k in range(1, len(parts) + 1))
        else:
            unread.add(f)
        lang = LANGUAGES.get(posixpath.splitext(f)[1].lower())
        if lang in ("vue", "svelte") and owner is not None and owner["stack"] == "typescript":
            continue  # part of its TypeScript package: never split a package by extension
        # a Go component's TypeScript or Python code (a web frontend under the root go.mod) is drafted with its own
        # stack. ponytail: under a Go owner only; other owners' unread Python or TypeScript stays a warning
        if owner is not None and owner["stack"] == "go" and _lang(f) in ("python", "typescript", "vue", "svelte"):
            lang = "python" if _lang(f) == "python" else "typescript"
        if lang:
            by_lang.setdefault(lang, []).append(f)

    def globs_of(paths: list[str]) -> set[str]:
        found = set()
        for f in paths:  # a file at the repository root adds none
            parts = f.split("/")[:-1]
            for k in range(1, len(parts) + 1):
                if "/".join(parts[:k]) not in blocked:
                    found.add("/".join(parts[:k]) + "/**")
                    break
            else:
                if parts and f in unread:
                    found.add(parts[0] + "/*" + posixpath.splitext(f)[1])
                elif not parts and f in unread and _lang(f) in ("python", "typescript"):
                    found.add("*" + posixpath.splitext(f)[1])  # a Go root's own config files (vite.config.ts)
        # a glob that owns no file beside the drafted components (`apps/*.sh`, whose files
        # apps/web/scripts/*.sh the longer `apps/web/**` keeps) is dropped
        return {g for g in found if any(config.component_for(f, drafted + [cand]) is cand
                                        for cand in [{"paths": [g]}] for f in paths)}

    @functools.cache
    def mostly(g: str, lang: str) -> bool:
        """An extension glob, or a `<dir>/**` glob whose code is at least half `lang`'s."""
        if not g.endswith("/**"):
            return True
        langs = [x for f in files if f.startswith(g[:-2]) and (x := _lang(f))]
        return 2 * sum(x == lang for x in langs) >= len(langs)

    groups = {lang: (paths, globs_of(paths)) for lang, paths in by_lang.items()}
    if "kotlin" in groups and "java" in groups and groups["kotlin"][1] == groups["java"][1]:
        groups["kotlin"] = (groups["kotlin"][0] + groups.pop("java")[0], groups["kotlin"][1])
    taken = {g for c in drafted for g in c["paths"]}
    packages = [c for c in drafted if c["paths"] != ["**"]]  # not the root's catch-all
    out = []
    # the language with more files claims a shared glob first
    for lang, (paths, found) in sorted(groups.items(), key=lambda kv: (-len(kv[1][0]), kv[0])):
        globs = sorted(g for g in found if g not in taken)
        if lang == "shell" and sum(config.component_for(f, packages) is None for f in paths) < DRAFT_MIN_FILES:
            continue  # a few scattered scripts stay with the component around them
        # a few stray Python or TypeScript files (a commitlint.config.js, two .mjs scripts, a launcher, one test in
        # a folder of shell scripts) are no component a maintainer tracks: they stay unowned. Tool config does not
        # count, nor a file under a `<dir>/**` glob whose code is mostly another language's
        if lang in ("python", "typescript"):  # a Go module's go.mod makes even one file a module
            cands = [{"paths": [g]} for g in globs]
            owners = [config.component_for(f, drafted + cands) for f in paths if ".config." not in posixpath.basename(f)]
            if sum(any(o is c for c in cands) and mostly(o["paths"][0], lang) for o in owners) < DRAFT_MIN_FILES:
                continue
        if len(paths) >= DRAFT_MIN_FILES and 1 <= len(found) <= DRAFT_MAX_DIRS and globs:
            taken.update(globs)
            out.append({"name": lang, "stack": lang if lang in DRAFT_STACKS and lang in adapters else "generic",
                        "paths": globs})
    return out


def _parents(path: str) -> list[str]:
    """The folders above `path`, innermost first, not the repository root."""
    parts = path.split("/")[:-1]
    return ["/".join(parts[:k]) for k in range(len(parts), 0, -1)]


def _read_head(repo: Path, rel: str, size: int = 65536) -> str:
    try:
        with open(repo / rel, encoding="utf-8", errors="replace") as fh:
            return fh.read(size)
    except OSError:
        return ""


def _lang(path: str) -> str | None:
    ext = posixpath.splitext(path)[1].lower()
    return "python" if ext in (".py", ".pyi") else "typescript" if ext in STACK_EXTENSIONS else LANGUAGES.get(ext)


def _skipped_dir(path: str, extra: set[str] = frozenset(), keep: set[str] = frozenset(), start: int = 0) -> str | None:
    """The outermost directory of `path` that drafting never owns (fixtures, vendored, generated, docs, examples,
    or one of the directories in `extra`; not one in `keep`), or None. A `keep` folder below a skipped one (a module
    CI builds inside `docs/`) is not skipped; then the skipped folder is the outermost one on the way to `path` that
    holds no kept folder, or `path` itself when every folder on the way holds one."""
    parts = path.split("/")[:-1]
    k = next((k for k, p in enumerate(parts) if k >= start and (
              p in DRAFT_SKIP_DIRS and "/".join(parts[:k + 1]) not in keep
              and not (p == "docs" and DRAFT_SOURCE_TREES & set(parts[:k]))
              or p == "artifacts" and k and parts[k - 1] in DRAFT_TEST_DIRS  # test/artifacts: sample projects
              or "/".join(parts[:k + 1]) in extra and "/".join(parts[:k + 1]) not in keep)), None)
    if k is None:
        return None
    d = "/".join(parts[:k + 1])
    inner = [m for m in keep if m.startswith(d + "/")]
    if not inner:
        return d
    if m := next((m for m in inner if path.startswith(m + "/")), None):
        return _skipped_dir(path, extra, keep, m.count("/") + 1)
    for j in range(k + 1, len(parts)):
        e = "/".join(parts[:j + 1])
        if not any(m == e or m.startswith(e + "/") for m in inner):
            return e
    return path


def _source_fixtures(files: list[str]) -> set[str]:
    """`fixtures` directories that are part of a Python package's own source (it and its parent hold an
    `__init__.py`, and no test folder is above it): shipped code, such as a library's testing helpers."""
    listed = set(files)
    return {d for f in files if posixpath.basename(d := posixpath.dirname(f)) == "fixtures"
            and f"{d}/__init__.py" in listed and f"{posixpath.dirname(d)}/__init__.py" in listed
            and not {"test", "tests", "__tests__", "spec"} & set(d.split("/"))}


def _docs_packages(files: list[str]) -> set[str]:
    """`docs`, `doc` or `website` directories holding a package.json or pyproject.toml and code besides a Sphinx
    `conf.py`: a package (a docs generator, a site), drafted like any other."""
    return {d for f in files if posixpath.basename(f) in ("package.json", "pyproject.toml")
            and posixpath.basename(d := posixpath.dirname(f)) in ("docs", "doc", "website")
            and any(g.startswith(d + "/") and _lang(g) and posixpath.basename(g) != "conf.py" for g in files)}


def _sphinx_docs(repo: Path, files: list[str]) -> set[str]:
    """The outermost directory below the root over a Sphinx `conf.py` whose only code is `conf.py` files and that
    holds .rst or .md files: a docs tree, never a component."""
    out = set()
    for c in files:
        if posixpath.basename(c) != "conf.py" or "/" not in c:
            continue
        try:
            text = (repo / c).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "sphinx" not in text.lower() and "html_theme" not in text:
            continue
        d, best = posixpath.dirname(c), None
        while d:
            under = [f for f in files if f.startswith(d + "/")]
            if any(_lang(f) and posixpath.basename(f) != "conf.py" for f in under):
                break
            if any(f.endswith((".rst", ".md")) for f in under):
                best = d
            d = posixpath.dirname(d)
        out |= {best} if best else set()
    return out


# A generated file says so in its first lines (Go's `Code generated ... DO NOT EDIT.`, Meta's `@generated`).
GENERATED_MARK = re.compile(r"\bAUTOGENERATED\b|\bDO NOT EDIT\b|(?<![\w@])@generated\b")
GENERATED_LINES = 5
# a call with two quoted paths in an unasync script: `unasync_dir("pkg/_async", "pkg/_sync")` writes the second
UNASYNC_PAIR = re.compile(r"\(\s*(['\"])([^'\"\n]+)\1\s*,\s*(['\"])([^'\"\n]+)\3")


def _generated(repo: Path, files: list[str]) -> dict[str, str]:
    """{exclude glob: why} for generated code: a tree an unasync script writes from another (both directories
    exist), and files whose first lines say generated, as the outermost folder all of whose code says so."""
    dirs = {f.rsplit("/", n)[0] for f in files for n in range(1, f.count("/") + 1)}
    out = {}
    for s in files:
        # ponytail: openapi-generator's own marker folder only; other generators' output needs their header line
        if "/.openapi-generator/" in s:
            d = s.split("/.openapi-generator/")[0]
            out[f"{d}/**"] = f"generated: openapi-generator wrote it ({d}/.openapi-generator/)"
        if s.endswith(".py") and "unasync" in posixpath.basename(s):
            for m in UNASYNC_PAIR.finditer(_head_text(repo / s, None)):
                src, dst = (posixpath.normpath(m[i].removeprefix("./")) for i in (2, 4))
                if src in dirs and dst in dirs and src != dst:
                    out[f"{dst}/**"] = f"generated: {s} writes it from {src}"
    # code drafting already keeps out (a skipped folder, `*_pb2.py`) needs no reason of its own
    code = [f for f in files if _lang(f) and not config.path_matches(f, list(out)) and _skipped_dir(f) is None
            and not any(fnmatch.fnmatchcase(posixpath.basename(f), g) for g in DRAFT_SKIP_FILES)]
    marked = {f for f in code if GENERATED_MARK.search(_head_text(repo / f, GENERATED_LINES))}
    total, hits = {}, {}  # code files, and marked ones, under each folder
    for f in code:
        for n in range(1, f.count("/") + 1):
            d = f.rsplit("/", n)[0]
            total[d] = total.get(d, 0) + 1
            hits[d] = hits.get(d, 0) + (f in marked)
    for f in marked:
        d, best = posixpath.dirname(f), f
        while d and hits[d] == total[d]:
            best, d = d + "/**", posixpath.dirname(d)
        out[best] = "generated: its first lines say so (AUTOGENERATED, DO NOT EDIT or @generated)"
    return out


def _head_text(path: Path, lines: int | None) -> str:
    """The file's first `lines` lines (all of it when None), or "" when it cannot be read."""
    try:
        with path.open(encoding="utf-8", errors="replace") as fh:
            return fh.read() if lines is None else "".join(next(fh, "") for _ in range(lines))
    except OSError:
        return ""


PIN = re.compile(r"([A-Za-z0-9][\w.-]*)(?:\[[^\]]*\])?==\S+")  # `name==version` in a vendoring manifest
VENDORED_TREE_WHY = "vendored: {manifest} pins the copied projects it holds"


def _vendored(repo: Path, files: list[str]) -> dict[str, str]:
    """{folder: why} for folders below the root holding a vendoring manifest (`_vendor/vendor.txt`,
    `patched/patched.txt`): a .txt file of `name==version` pins only, at least half of which name a package folder
    or module beside it. A `requirements.txt` pinning tools (`docs/requirements.txt`: sphinx) names none."""
    listed = set(files)
    dirs = {f.rsplit("/", n)[0] for f in files for n in range(1, f.count("/") + 1)}
    out = {}
    for f in files:
        d = posixpath.dirname(f)
        if not d or not f.endswith(".txt"):
            continue
        lines = [ln.split("#")[0].strip() for ln in _head_text(repo / f, 400).splitlines()]
        pins = [PIN.fullmatch(ln) for ln in lines if ln]
        if not pins or not all(pins):
            continue
        pins = [m[1] for m in pins]
        here = sum(any(f"{d}/{n}" in dirs or f"{d}/{n}.py" in listed for n in {
            p.lower().replace("-", "_"), p.lower().replace("-", "_").split(".")[0],
            p.lower().removeprefix("python-").replace("-", "_")}) for p in pins)
        if 2 * here >= len(pins):
            out[d] = VENDORED_TREE_WHY.format(manifest=f)
    return out


def _repo_names(repo: Path) -> set[str]:
    """The repository's folder name and the names its root manifests give it (package.json `name` without its
    scope, pyproject `[project] name`, Cargo `[package] name`, go.mod's last module segment)."""
    out = {repo.resolve().name}
    try:
        name = json.loads((repo / "package.json").read_text(encoding="utf-8")).get("name")
        out |= {name.rsplit("/", 1)[-1]} if isinstance(name, str) else set()
    except (OSError, ValueError, AttributeError):
        pass
    for manifest, key in (("pyproject.toml", "project"), ("Cargo.toml", "package")):
        table = _toml(repo / manifest).get(key)
        out |= {table["name"]} if isinstance(table, dict) and isinstance(table.get("name"), str) else set()
    if m := re.search(r"^module\s+(\S+)", _head_text(repo / "go.mod", 20), re.MULTILINE):
        out.add(m[1].rstrip("/").rsplit("/", 1)[-1])
    return out


NESTED_GO_WHY ="a nested Go module (its own go.mod) that no CI step builds or tests"
NESTED_GO_NOTE = ("a nested Go module (its own go.mod) that no CI step builds or tests: the root's `./...` stops at "
                  "its go.mod, so nothing in CI lints, compiles or tests it. Add a CI job with `working-directory: {d}`,"
                  " or exclude it if it is not product code.")
GOWORK_OFF = (" The repo's go.work does not list it, so give that job `GOWORK=off` in its env (else `go` refuses to "
              "run inside the module).")
TUTORIAL_DIRS = {"tutorial", "tutorials"}
TEST_APP_WHY = "a test app: a few files a test image builds (it has a Dockerfile), not a component"
LONE_FILE_WHY = "a lone {lang} file at the top of a {stack} repository: tool config, not a {lang} component"
FIXTURES_WHY = "fixtures: a package in a folder named for fixtures, test input rather than code of its own"
NON_MEMBER_WHY = "a crate inside a cargo workspace that is no member of it and that no CI step builds"
DATA_SUITE_WHY = "test data: {manifest} has no dependencies, scripts or entry points, and the folder is mostly JSON"
PACKAGE_CODE_KEYS = ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies", "scripts", "bin",
                     "main", "module", "exports", "workspaces")
DATA_RATIO = 10  # JSON files per code file


def _cargo_built(ci: str, d: str) -> bool:
    """Whether CI text builds the crate at `d`: `--manifest-path <d>/Cargo.toml`, a `working-directory:` of it, or
    `cd <d> && cargo ...`."""
    # a prefix counts: uv's `working-directory: ${{ env.UV_WORKSPACE }}/crates/uv-trampoline`
    at = r"['\"]?(?:[^\n]*/)?" + re.escape(d) + r"/?['\"]?"
    return bool(re.search(r"--manifest-path[=\s]+['\"]?(?:[^\n]*/)?" + re.escape(d) + r"/Cargo\.toml", ci) or re.search(
        rf"working-directory:\s*{at}\s*$", ci, re.MULTILINE) or re.search(rf"\bcd\s+{at}\s*(?:&&|;)\s*cargo\b", ci))


def _go_built(ci: str, d: str) -> bool:
    """Whether CI text runs in Go module `d`: a `working-directory:` of it (a step's, or a reusable workflow's input),
    `cd <d> && go build|test|vet|install|run` (or such a go command on one of the next lines of a script, before
    another `cd`), or `go -C <d>`. ponytail: `cd <d> && go mod tidy` builds nothing."""
    at = r"['\"]?(?:\./)?" + re.escape(d) + r"/?['\"]?"
    return bool(re.search(rf"working-directory:\s*{at}\s*$", ci, re.MULTILINE) or re.search(
        rf"\bcd\s+{at}\s*(?:&&|;|\n)(?:(?![^\n]*\bcd\s)[^\n]*\n){{0,10}}?[^\n]*?\bgo\s+(?:build|test|vet|install|run)\b",
        ci) or re.search(rf"\bgo\s+-C\s+{at}(?:\s|$)", ci))


def _published(repo: Path, d: str) -> bool:
    """A package.json at `d` with a name and a version and not private: a package the repo publishes."""
    try:
        data = json.loads((repo / d / "package.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and isinstance(data.get("name"), str) and "version" in data \
        and data.get("private") is not True


def _go_package(listed: set[str], d: str) -> bool:
    """Folder `d` holds Go files and a `_test.go` file of its own, inside a Go module (a go.mod above it, none in it)."""
    mine = [f for f in listed if posixpath.dirname(f) == d and f.endswith(".go")]
    return any(f.endswith("_test.go") for f in mine) and len(mine) > 1 and f"{d}/go.mod" not in listed and any(
        f"{a}/go.mod".lstrip("/") in listed for a in _parents(d + "/x") + [""])


def _draft_exclude(files: list[str], extra: set[str] = frozenset(), keep: set[str] = frozenset()) -> list[str]:
    """`exclude` globs for the code no drafted component should own: a skipped directory or a generated file."""
    out = set()
    for f in files:
        if _lang(f) and not f.startswith(".slop-dr/"):
            skipped = _skipped_dir(f, extra, keep)
            out.update([skipped if skipped == f else f"{skipped}/**"] if skipped else
                       [g for g in DRAFT_SKIP_FILES if fnmatch.fnmatchcase(posixpath.basename(f), g)])
    return sorted(out)


def _root_paths(code: list[str], others: list[dict]) -> list[str]:
    """The root component's paths beside `others`: the shallowest directories holding code no other component
    owns and that hold no other component, else that code's extension glob in its directory."""
    claimed = [g[:-2] for c in others for g in c["paths"] if g.endswith("/**")]
    out = set()
    for f in code:
        if config.component_for(f, others) is not None:
            continue
        parts = f.split("/")[:-1]
        k = 1
        while k <= len(parts) and any(c.startswith("/".join(parts[:k]) + "/") for c in claimed):
            k += 1
        ext_glob = "".join(p + "/" for p in parts) + "*" + posixpath.splitext(f)[1]
        out.add("/".join(parts[:k]) + "/**" if k <= len(parts) else ext_glob)
    return sorted(out)


def _contains(outer: dict, inner: dict) -> bool:
    """Every paths glob of `inner` lies under a `<dir>/**` glob of `outer`."""
    return all(any(g.endswith("/**") and g != h and (h.split("*")[0].split("?")[0].rstrip("/") + "/").startswith(g[:-2])
                   for g in outer["paths"]) for h in inner["paths"])


def _toml(path: Path) -> dict:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def _tool_tables(path: Path) -> set[str]:
    tool = _toml(path).get("tool")
    return set(tool) if isinstance(tool, dict) else set()


def _yaml_list(text: str, key: str) -> list[str]:
    """The items of the top-level block list `key:` in a YAML file."""
    # ponytail: block lists only (`key:` then `- item` lines); a flow list `key: [a, b]` reads as empty
    out, inside = [], False
    for line in text.splitlines():
        stripped = line.split(" #")[0].strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not line[0].isspace() and not stripped.startswith("-"):
            inside = stripped == f"{key}:"
        elif inside and stripped.startswith("-"):
            out.append(stripped[1:].strip().strip("'\""))
    return out


def _members(repo: Path, files: list[str]) -> set[str]:
    """Directories a workspace lists as members (pnpm `packages:`, npm/yarn `workspaces`, uv
    `[tool.uv.workspace]`, cargo `[workspace]`; each member holds the workspace's manifest), and Nx projects."""
    manifests: dict[str, list[str]] = {}  # manifest name -> directories holding one
    for f in files:
        manifests.setdefault(posixpath.basename(f), []).append(posixpath.dirname(f))
    found = {posixpath.dirname(f) for f in files if posixpath.basename(f) == "project.json"} - {""}
    for f in files:
        at, base, globs = posixpath.dirname(f), posixpath.basename(f), []
        if base == "pnpm-workspace.yaml":
            try:
                globs = _yaml_list((repo / f).read_text(encoding="utf-8", errors="replace"), "packages")
            except OSError:
                pass
        elif base == "package.json":
            try:
                globs = json.loads((repo / f).read_text(encoding="utf-8")).get("workspaces") or []
            except (OSError, ValueError, AttributeError):
                pass
            if isinstance(globs, dict):
                globs = globs.get("packages") or []
        elif base in ("pyproject.toml", "Cargo.toml"):
            table = _toml(repo / f)
            try:
                table = (table["tool"]["uv"] if base == "pyproject.toml" else table)["workspace"]
                globs = list(table.get("members", [])) + ["!" + g for g in table.get("exclude", [])]
            except (KeyError, TypeError, AttributeError):
                pass
        if not isinstance(globs, list) or not globs:  # no member glob: no member (the common case, every file)
            continue
        globs = [g.removeprefix("./").strip("/") for g in globs if isinstance(g, str)]
        regex = [(g.startswith("!"), re.compile("".join({"**": ".*", "*": "[^/]*", "?": "[^/]"}.get(p, re.escape(p))
                                                         for p in DRAFT_GLOB.split(g.lstrip("!")))))
                 for g in globs]
        manifest = "package.json" if base == "pnpm-workspace.yaml" else base
        for d in manifests.get(manifest, []):
            rel = d[len(at) + 1:] if at else d
            if (d.startswith(at + "/") or not at) and d != at and \
                    any(r.fullmatch(rel) for neg, r in regex if not neg) and \
                    not any(r.fullmatch(rel) for neg, r in regex if neg):
                found.add(d)
    return found


def _own_config(repo: Path, d: str, here: set[str]) -> bool:
    """Whether directory `d` (holding the file names `here`) has a linter or type checker config of its own."""
    if any(fnmatch.fnmatchcase(n, g) for n in here for g in DRAFT_CONFIG_FILES):
        return True
    if "pyproject.toml" in here and _tool_tables(repo / d / "pyproject.toml") & DRAFT_PY_TOOLS:
        return True
    try:
        tsconfig = jsonc.loads((repo / d / "tsconfig.json").read_text(encoding="utf-8")) if "tsconfig.json" in here \
            else None
    except (OSError, ValueError):
        tsconfig = None
    return isinstance(tsconfig, dict) and "compilerOptions" in tsconfig


def _python_part(code: list[str], d: str) -> tuple[list[str], list[str]]:
    """For a package `d` that mixes Rust and Python, the Python part's globs (the shallowest directories below `d`
    holding more Python than Rust, else the file's extension glob in its directory) and the Rust part's extension
    globs for the Rust files inside those directories."""
    inside = [f for f in code if f.startswith(d + "/") and _lang(f) in ("rust", "python")]
    rust: dict[str, int] = {}  # directory -> Rust files minus Python files under it
    for f in inside:
        p = f.split("/")[:-1]
        for k in range(1, len(p) + 1):
            rust["/".join(p[:k])] = rust.get("/".join(p[:k]), 0) + (1 if _lang(f) == "rust" else -1)
    py, rs = set(), set()
    for f in inside:
        parts = f.split("/")[:-1]
        k = next((k for k in range(d.count("/") + 2, len(parts) + 1) if rust["/".join(parts[:k])] < 0), None)
        if _lang(f) == "python":
            py.add("/".join(parts[:k]) + "/**" if k else "/".join(parts) + "/*.py")
        elif k:
            rs.add("/".join(parts) + "/*.rs")
    return sorted(py), sorted(rs)


def draft(repo: Path, files: list[str], adapters: dict) -> dict:
    """A config drafted from the repository: a component per code root (a directory with its own build file;
    roots of one language holding all the code under their parent are one), the root's own code, other
    languages; and an `exclude` for code no component should own. Directories starting with a dot are not
    drafted from, nor are test folders; more than DRAFT_MAX_SIBLINGS roots of one stack under one parent are one
    component over the parent."""
    every = files  # `files` is narrowed below; CI and its scripts are read from all of them
    generated = _generated(repo, files)
    skills = {m[1] for f in files if f.startswith(".claude/skills/verify-")
              and (m := re.fullmatch(r"\.claude/skills/verify-([\w.-]+)/SKILL\.md", f))}
    files = [f for f in files if not config.path_matches(f, list(generated))]
    ci_text: list[str] = []  # read once, when first needed
    ci_scripts: set[str] = set()  # the scripts CI runs, found with it

    def ci() -> str:
        """The CI configs' text and that of the repository files they name by path (`./scripts/validate.sh`), and of
        the files those name, three steps deep (a pipeline generator naming its step scripts)."""
        if not ci_text:
            listed, texts = set(every), [_head_text(repo / f, None) for f in every if _is_ci_config(f)]
            new = texts
            for _ in range(3):
                named = sorted({p.removeprefix("./") for t in new for p in CI_PATH.findall(t)} & listed - ci_scripts)
                ci_scripts.update(named)
                new = [_head_text(repo / f, None) for f in named]
                texts = texts + new
            ci_text.append("\n".join(texts))
        return ci_text[0]
    # A Go module or crate in a folder skipped by its
    # name (docs, examples, templates) that CI builds or tests is product code: kept, and the rest of the folder skipped
    named_skip = DRAFT_EXAMPLE_DIRS | {"docs"}
    rescued = {
        d for f in files if posixpath.basename(f) in ("go.mod", "Cargo.toml") and (d := posixpath.dirname(f))
        and (s := _skipped_dir(f, {d for d in _parents(f) if posixpath.basename(d) in named_skip}))
        and posixpath.basename(s) in named_skip and (_go_built if f.endswith("go.mod") else _cargo_built)(ci(), d)}
    source = _source_fixtures(files) | _docs_packages(files) | rescued
    # `rescued`, with the published members added below: kept inside a skipped folder, never folded over its parent

    def kept(paths: list[str], extra: set[str] = frozenset()) -> list[str]:
        return [f for f in paths if _skipped_dir(f, extra, source) is None
                and not any(p.startswith(".") for p in f.split("/")[:-1])
                and not any(fnmatch.fnmatchcase(posixpath.basename(f), g) for g in DRAFT_SKIP_FILES)]

    # a symlinked manifest (requirements/pyproject.toml -> ../pyproject.toml) is another root's build file
    seeds = [f for f in kept(files) if not (repo / f).is_symlink()]
    found = [r for name in sorted(adapters) for r in adapters[name].module.detect(repo, seeds)]
    members = _members(repo, seeds)
    # crates: folders whose Cargo.toml has a [package] (a virtual workspace's has none)
    crates = {posixpath.dirname(f) or "." for f in seeds if posixpath.basename(f) == "Cargo.toml"
              and isinstance(_toml(repo / f).get("package"), dict)}
    # a top-level example folder, or a test sandbox (a `manual-testing-sandbox`: sample files to try by hand).
    # A root crate's examples/ is its own code: cargo builds it (`--all-targets`); one holding crates of its own is
    # skipped below like any example project
    examples = {top for f in files if "/" in f and ((top := f.split("/")[0]) in DRAFT_EXAMPLE_DIRS - {"templates"} or (
                set(words := re.split(r"[-_]", top)) & DRAFT_TEST_DIRS and set(words) & DRAFT_EXAMPLE_DIRS))
                and not (top == "examples" and "." in crates)}
    packages = {r["root"] for r in found} - {"."} | members
    reasons = dict(generated)
    # a crate's tests/<dir> that cargo never builds (no main.rs, mod.rs or tests/<dir>.rs) and that holds code of
    # another language: fixtures of the crate (a tests/syntax-tests of samples in 40 languages). One of Rust only is
    # the crate's own compile tests (trybuild cases), and one holding a crate is a test app (a
    # bench/tests/*): both kept
    listed_seeds, built = set(seeds), adapters["generic"].module.crate_target if "generic" in adapters else None
    for c in sorted(crates if built else ()):
        name = _toml(repo / c / "Cargo.toml")["package"].get("name") or c
        t = "tests" if c == "." else f"{c}/tests"
        depth = t.count("/") + 2  # the parts of `<t>/<dir>`
        for d in sorted({"/".join(f.split("/")[:depth]) for f in files
                         if f.startswith(t + "/") and f.count("/") >= depth and _lang(f) not in (None, "rust")}):
            if not built(repo, listed_seeds, c, f"{d}/main.rs") and not any(
                    f.startswith(d + "/") and f.endswith("/Cargo.toml") for f in seeds):
                examples.add(d)
                reasons.setdefault(f"{d}/**", TEST_FIXTURE_WHY.format(crate=name))
    # a crate inside a cargo workspace that is no member of it (not in `members`, no path dependency of a member or
    # the workspace root, no [workspace] of its own) and that no CI step builds: a stale sample (a
    # guide/src/for_developers/<sample> crate). One in a test folder is the enclosing crate's test app, kept
    manifests = [f for f in seeds if posixpath.basename(f) == "Cargo.toml"]
    workspaces = {posixpath.dirname(f) or "." for f in manifests if "workspace" in _toml(repo / f)}
    deps = {posixpath.normpath(posixpath.join(posixpath.dirname(f), p)) for f in manifests
            if (posixpath.dirname(f) or ".") in members | workspaces
            for p in re.findall(r"""\bpath\s*=\s*["']([^"']+)["']""", _head_text(repo / f, None))}
    for c in sorted(crates - workspaces - members - deps):
        if any(w == "." or c.startswith(w + "/") for w in workspaces) and not DRAFT_TEST_DIRS & set(c.split("/")) \
                and not _cargo_built(ci(), c):
            examples.add(c)
            reasons.setdefault(f"{c}/**", NON_MEMBER_WHY)
    # a package.json with no dependencies, scripts or entry points over a folder that is mostly JSON files: vendored
    # test data (a vendored test suite in json/), not a package
    for f in seeds:
        if posixpath.basename(f) != "package.json" or not (d := posixpath.dirname(f)):
            continue
        try:
            pkg = json.loads(_head_text(repo / f, None))
        except ValueError:
            continue
        if isinstance(pkg, dict) and not any(pkg.get(k) for k in PACKAGE_CODE_KEYS):
            under = [g for g in files if g.startswith(d + "/")]
            if sum(g.endswith(".json") for g in under) >= DATA_RATIO * max(1, sum(bool(_lang(g)) for g in under)):
                examples.add(d)
                reasons.setdefault(f"{d}/**", DATA_SUITE_WHY.format(manifest=f))
    # a package root in a folder named for fixtures (scripts/type-error-fixtures: broken files a script
    # type-checks on purpose) is no component
    for root in [r["root"] for r in found] + sorted(members):
        parts = root.split("/")
        if (k := next((k for k, p in enumerate(parts) if NAMED_FIXTURES.fullmatch(p)), None)) is not None:
            examples.add(d := "/".join(parts[:k + 1]))
            reasons.setdefault(f"{d}/**", FIXTURES_WHY)
    # a folder inside a crate, with no package.json of its own, that a package.json script names by path (a
    # root `eslint crates/<crate>/front-end/*js`): the crate's front-end, a TypeScript component of its own
    front_ends = set()
    # Only inside a crate (a scan of every file per script word took 56 s), folders by a set
    folders = {d for f in files for d in _parents(f)} if crates else set()
    for f in seeds if "typescript" in adapters and crates else ():
        if posixpath.basename(f) != "package.json":
            continue
        try:
            scripts = json.loads(_head_text(repo / f, None)).get("scripts")
        except (ValueError, AttributeError):
            continue
        for cmd in scripts.values() if isinstance(scripts, dict) else ():
            for tok in cmd.split() if isinstance(cmd, str) else ():
                d = posixpath.normpath(posixpath.join(posixpath.dirname(f), DRAFT_GLOB.split(tok.strip("'\""))[0]))
                d = d if d in folders else posixpath.dirname(d)
                if d not in ("", ".") and f"{d}/package.json" not in listed_seeds and not DRAFT_TEST_DIRS & set(
                        d.split("/")) and any(c == "." or d.startswith(c + "/") for c in crates) and sum(
                        g.startswith(d + "/") and _lang(g) == "typescript" for g in files) >= DRAFT_MIN_FILES:
                    front_ends.add(d)
    for root in [r["root"] for r in found] + sorted(members):  # the outermost example directory holding a build file
        parts = root.split("/")
        # an example word anywhere in a folder's name counts inside another package (a
        # `libs/cli/js-monorepo-example`, `libs/cli/uv-examples`): test data of the package's own tool
        # Below the top, `_examples` is an example folder too (at the
        # top the nested-Go rule decides it, module by module)
        k = next((k for k, p in enumerate(parts) if p in DRAFT_EXAMPLE_DIRS or k and p.lstrip("_") in DRAFT_EXAMPLE_DIRS or (
            set(re.split(r"[-_]", p)) & DRAFT_EXAMPLE_DIRS and "/".join(parts[:k]) in packages)), None)
        # a workspace member named for a playground or demo, below the top, with test files of its own, is product
        # code its team tests (a packages/playground)
        if k is not None and k == len(parts) - 1 and k and root in members and any(
                f.startswith(root + "/") and findings.test_file(f) for f in files):
            continue
        # A published workspace member in a `templates`
        # folder is a product template (what `create-app` copies): kept, the rest of the folder skipped. A published
        # package in an examples folder is still sample code (packages/examples: kept out)
        if k is not None and parts[k] == "templates" and root in members and _published(repo, root):
            source.add(root)
            rescued.add(root)
        # (internal/templates): a folder whose own Go files, tests among them, belong to the Go module
        # above it is a package that module's `go test ./...` tests: kept, with the packages in it
        if k is not None and _go_package(listed_seeds, d := "/".join(parts[:k + 1])):
            source.add(d)
            continue
        if k is not None:
            examples.add(d := "/".join(parts[:k + 1]))
            owner = next((o for j in range(k, 0, -1) if (o := "/".join(parts[:j])) in packages), None)
            # never excluded silently (a packages/playground once had no reason)
            reasons.setdefault(f"{d}/**", EXAMPLE_WHY.format(root=owner) if owner else EXAMPLE_TREE_WHY)
    # a package's own benchmark workspace (packages/*/bench): throwaway harnesses, excluded. A top-level bench
    # (bench/) is still drafted
    for root in [r["root"] for r in found] + sorted(members):
        parts = root.split("/")
        k = next((k for k, p in enumerate(parts) if p in DRAFT_BENCH_DIRS - {"e2e"}), None)
        if k and (owner := next((o for j in range(k, 0, -1) if (o := "/".join(parts[:j])) in packages), None)):
            examples.add(d := "/".join(parts[:k + 1]))
            reasons.setdefault(f"{d}/**", BENCH_WHY.format(root=owner))
    # A package (such as a 13-line module a test image builds) of under
    # DRAFT_MIN_FILES code files, with a Dockerfile, in or named for a test tree is a test fixture, not a component
    for root in sorted({r["root"] for r in found} - {"."}):
        words = {w for p in root.split("/") for w in re.split(r"[-_]", p)}
        if (words & (DRAFT_TEST_DIRS | {"integration"}) or "test" in posixpath.basename(root).lower()) and any(
                f.startswith(root + "/") and posixpath.basename(f).startswith("Dockerfile") for f in files) and sum(
                bool(_lang(f)) for f in files if f.startswith(root + "/")) < DRAFT_MIN_FILES:
            examples.add(root)
            reasons.setdefault(f"{root}/**", TEST_APP_WHY)
    examples |= _sphinx_docs(repo, files)  # skipped like a docs folder
    # a vendored tree is excluded whole (a `<pkg>/patched/**`, not only the `_vendor` inside it)
    for d, why in _vendored(repo, files).items():
        examples.add(d)
        reasons.setdefault(f"{d}/**", why)
    # a nested Go module (its own go.mod inside another module's tree, which a root `go test ./...` never enters) is a
    # component when CI builds it (examples built with `working-directory: ./examples`). One CI never
    # builds is excluded when named for examples or tutorials (tutorials/, _examples/rest), else a
    # component with a note (a published remote/: excluding it hid the gap)
    go_mods = {r["root"] for r in found if r["stack"] == "go"}
    unbuilt: set[str] = set()
    for d in sorted(go_mods - {"."}):
        if not any(a in go_mods for a in [d.rsplit("/", n)[0] for n in range(1, d.count("/") + 1)] + ["."]):
            continue
        mine = [f for f in files if f.startswith(d + "/") and _lang(f)]
        if not mine or 2 * sum(_lang(f) == "go" for f in mine) <= len(mine):
            continue  # mostly other code (C wasm builders, say): the other rules decide
        if _go_built(ci(), d):
            examples.discard(d)
        elif _skipped_dir(d + "/", examples, source) is None and not DRAFT_TEST_DIRS & set(d.split("/")):
            if {w for p in d.split("/") for w in re.split(r"[-_]", p)} & (DRAFT_EXAMPLE_DIRS | TUTORIAL_DIRS):
                examples.add(d)
                reasons.setdefault(f"{d}/**", NESTED_GO_WHY)
            else:
                unbuilt.add(d)
    exclude = _draft_exclude(files, examples, source) + list(generated)
    files = kept(files, examples)

    listed = set(files)

    def published(d: str) -> bool:
        """A package.json with a name and a version and not private: a package the repo publishes."""
        return f"{d}/package.json" in listed and _published(repo, d)

    def cargo_publish(d: str):
        """The `publish` value of the crate at `d`, read from the workspace's `[workspace.package]` for
        `publish.workspace = true` (None when unset or unreadable)."""
        value = (_toml(repo / d / "Cargo.toml").get("package") or {}).get("publish")
        if isinstance(value, dict) and value.get("workspace") is True:
            for a in [d.rsplit("/", n)[0] for n in range(1, d.count("/") + 1)] + [""]:
                if (ws := _toml(repo / a / "Cargo.toml").get("workspace")) is not None:
                    return ((ws.get("package") or {}) if isinstance(ws, dict) else {}).get("publish")
            return None
        return value

    def foreign(d: str) -> bool:
        """Most of d's code is a language no detected root around d has a stack for (a TypeScript
        `tests/e2e` in a Python repo): a package of its own, not test data of the component around it."""
        counts: dict[str, int] = {}
        for f in files:
            if f.startswith(d + "/") and (lang := _lang(f)):
                counts[lang] = counts.get(lang, 0) + 1
        around = {r["stack"] for r in found if r["root"] != d and (r["root"] == "." or d.startswith(r["root"] + "/"))}
        top = min(counts, key=lambda lang: (-counts[lang], lang)) if counts else None
        return top in ("python", "typescript") and top not in around

    def placed(d: str) -> bool:
        """Not skipped, and in no test folder, unless a published workspace member named for one (a
        `packages/testing`). A package inside a test folder (a `test/fixture`) is the enclosing component's
        test data, unless it is foreign to it."""
        parts = d.split("/")
        return _skipped_dir(d + "/", examples, source) is None and (
            not DRAFT_TEST_DIRS & set(parts) or (foreign(d) if DRAFT_TEST_DIRS & set(parts[:-1])
                                                 else d in members and published(d)))

    found = [r for r in found if placed(r["root"])]
    members = {d for d in members if placed(d)}
    code = [f for f in files if _lang(f)]
    # a package's own code: not its setup.py, not a symlink into other code
    real = [f for f in code if posixpath.basename(f) != "setup.py" and not (repo / f).is_symlink()]
    here: dict[str, set[str]] = {}
    for f in files:
        here.setdefault(posixpath.dirname(f), set()).add(posixpath.basename(f))

    @functools.cache  # asked for the same folders again and again (1528 scans of all code on one repo)
    def langs(d: str) -> dict[str, int]:
        counts: dict[str, int] = {}
        for f in code:
            if f.startswith(d + "/"):
                lang = "typescript" if _lang(f) in ("vue", "svelte") else _lang(f)  # never split a package by extension
                counts[lang] = counts.get(lang, 0) + 1
        return counts

    def top(counts: dict[str, int]) -> str:
        return min(counts, key=lambda lang: (-counts[lang], lang))

    def stack(lang: str) -> str:
        return lang if lang in adapters and lang in DRAFT_STACKS else "generic"

    # Roots, outermost first: a build file inside another root is part of that root unless a workspace lists it as
    # a member. A root with no code of its own (only a setup.py, or symlinks to other code) is none.
    roots = []
    for d in sorted({r["root"] for r in found} - {"."} | members, key=lambda d: (d.count("/"), d)):
        if any(f.startswith(d + "/") for f in real) and (
                d in members or not any(d.startswith(r + "/") for r in roots)):
            roots.append(d)

    def tiny_js(d: str) -> bool:
        """An unpublished package of JavaScript only, no tsconfig, and one source file besides its `*.config.*` files
        and `scripts/`: a tool folder (a size-check), folded into the code around it. A published one is folded
        when it is a launcher: a `bin` that runs a prebuilt binary from its optionalDependencies (an npm CLI)."""
        mine = [f[len(d) + 1:] for f in code if f.startswith(d + "/")]
        return (not published(d) or launcher(d)) and "tsconfig.json" not in here.get(d, set()) and all(
            _lang(f) == "typescript" and not f.endswith((".ts", ".tsx", ".mts", ".cts")) for f in mine) and len(
            [f for f in mine if ".config." not in posixpath.basename(f) and not f.startswith("scripts/")]) <= 1

    def launcher(d: str) -> bool:
        try:
            pkg = json.loads((repo / d / "package.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        return isinstance(pkg, dict) and bool(pkg.get("bin")) and bool(pkg.get("optionalDependencies"))

    def base_only(d: str) -> bool:
        """A folder with a tsconfig.json and no package.json that another tsconfig `extends` (a `lib`): the
        shared base config of the package around it, not a package of its own."""
        if d in members or f"{d}/package.json" in listed or "tsconfig.json" not in here.get(d, set()):
            return False
        for f in files:
            if posixpath.basename(f) == "tsconfig.json" and not f.startswith(d + "/"):
                try:
                    ext = jsonc.loads((repo / f).read_text(encoding="utf-8")).get("extends")
                except (OSError, ValueError, AttributeError):
                    continue
                for e in [ext] if isinstance(ext, str) else ext if isinstance(ext, list) else []:
                    target = posixpath.normpath(posixpath.join(posixpath.dirname(f), e)) if isinstance(e, str) else ""
                    if e.startswith(".") and target in (d, f"{d}/tsconfig.json"):
                        return True
        return False

    def lint_preset(d: str) -> bool:
        """An unpublished ESLint shareable config (named `eslint-config`, `eslint-config-*` or `@scope/eslint-config`,
        eslint.org "Share configurations") of JavaScript only: presets the packages use, not a package of its own."""
        try:
            name = json.loads((repo / d / "package.json").read_text(encoding="utf-8")).get("name")
        except (OSError, ValueError, AttributeError):
            return False
        return isinstance(name, str) and bool(re.fullmatch(r"(?:@[\w.-]+/)?eslint-config(?:-[\w.-]+)?", name)) and not (
            published(d)) and all(f.endswith((".js", ".cjs", ".mjs")) for f in code if f.startswith(d + "/"))

    presets = [d for d in roots if lint_preset(d)]  # drafted out, like a tsconfig-only package
    exclude += [f"{d}/**" for d in presets]
    code = [f for f in code if not any(f.startswith(d + "/") for d in presets)]
    roots = [d for d in roots if not tiny_js(d) and not base_only(d) and d not in presets]
    # A package mixing Rust and Python is two components; it and a package with its own linter or type checker
    # config are never folded with siblings; a workspace member is never folded into its parent.
    mixed = {d: _python_part(code, d) for d in roots if {"Cargo.toml", "pyproject.toml"} <= here.get(d, set()) and (
             "maturin" in _tool_tables(repo / d / "pyproject.toml") or any(f.startswith(d + "/python/") for f in code))}
    mixed = {d: parts for d, parts in mixed.items() if parts[0]}
    configured = {d for d in roots if d in mixed or _own_config(repo, d, here.get(d, set()))}

    def bench_of(d: str) -> str | None:
        parts = d.split("/")
        # A folder named for e2e tests is one too
        return next(("/".join(parts[:k + 1]) for k, p in enumerate(parts) if p in DRAFT_BENCH_DIRS
                     or "e2e" in re.split(r"[-_]", p)), None)

    public = {d for d in roots if bench_of(d) is None and published(d)}
    # a crate cargo never publishes (`publish = false` or `[]`): an internal piece of the crate or folder over it
    internal = {d for d in roots if "Cargo.toml" in here.get(d, set()) and cargo_publish(d) in (False, [])}
    # a Python package with a named pyproject (`[project] name`) is its own component below the fold threshold,
    # never merged over its parent (a packages/*). ponytail: Python only; crates keep the parent merge
    named = {d for d in roots if "pyproject.toml" in here.get(d, set()) and isinstance(
        (_toml(repo / d / "pyproject.toml").get("project") or {}).get("name"), str)}
    by_parent: dict[str, list[str]] = {}
    for d in roots:
        by_parent.setdefault(posixpath.dirname(d), []).append(d)

    def assemble(split: bool) -> dict:
        """The drafted config. With `split`, workspace members and packages with their own config are never folded
        and a folded component is `<parent>/**`; without, they fold like the rest, and a folded component lists
        one glob per package it holds, so the config at or above each package is still found."""
        unfolded, kept = (configured | members | named, configured) if split else (set(mixed), set(mixed))
        unfolded, kept = unfolded | public | rescued, kept | public  # a published package is always its own component
        pairs = []  # (directory, stack, paths) per component
        for parent, ds in sorted(by_parent.items()):
            # roots of one language that hold all the code under their parent are one component over the parent
            inside = sum(sum(langs(d).values()) for d in ds)
            if parent and len({top(langs(d)) for d in ds}) == 1 and sum(langs(parent).values()) == inside and not (
                    set(ds) & unfolded):
                pairs.append((parent, stack(top(langs(parent))), [f"{parent}/**"] if split else
                              [f"{d}/**" for d in ds]))
            else:
                # a crate whose code is mostly C or shell (a build.sh and dummy.c beside its one .rs) is still Rust
                pairs += [(d, stack("rust") if stack(top(langs(d))) == "generic" and "Cargo.toml" in here.get(d, set())
                           else stack(top(langs(d))), [f"{d}/**"]) for d in ds]
        # Packages one parent folds into one component named for it, listing a glob per package: vendored ones
        # (external-crates/*), and, past DRAFT_MAX_SPLIT, the largest set of published packages of one
        # stack that share their tooling (74 providers and bridges under packages/*).
        groups = [(parent, ds, VENDORED_WHY) for parent, ds in by_parent.items()
                  if DRAFT_VENDORED.fullmatch(posixpath.basename(parent))]
        # internal crates directly under a crate fold into that crate's component (a
        # src/rust/<crate>-*). ponytail: a crate parent only; under a plain `crates/` folder the sibling rules
        # decide (a reviewer kept one `crates`, published and internal alike)
        groups += [(parent, sorted(set(ds) & internal), INTERNAL_WHY) for parent, ds in sorted(by_parent.items())
                   if parent in roots and "Cargo.toml" in here.get(parent, set()) and set(ds) & internal]
        if not split:
            shared: dict[tuple[str, str], dict[tuple, list[str]]] = {}
            for d in sorted(public - set(mixed)):
                if posixpath.dirname(d) and (sig := tooling(d)) is not None:
                    shared.setdefault((posixpath.dirname(d), stack(top(langs(d)))), {}).setdefault(sig, []).append(d)
            groups += [(parent, max(sorted(sigs.values()), key=len), SHARED_WHY)
                       for (parent, _), sigs in sorted(shared.items())]
            # Published packages (749 of them, each with its own .eslintrc.json and tsconfig)
            # with configs of their own fold too when at least DRAFT_FAMILY_MIN of them share every config's content;
            # each such family is one component (`community`, `community-2`, ...), a package whose tooling differs
            # stays its own. One literal glob per package, so each package's own config is still the one found
            families: dict[tuple[str, str], dict[tuple, list[str]]] = {}
            for d in sorted(public - set(mixed)):
                if posixpath.dirname(d) and tooling(d) is None and (sig := tooling(d, own=True)) is not None:
                    families.setdefault((posixpath.dirname(d), stack(top(langs(d)))), {}).setdefault(sig, []).append(d)
            for (parent, _), sigs in sorted(families.items()):
                big = sorted((ds for ds in sigs.values() if len(ds) >= DRAFT_FAMILY_MIN), key=lambda ds: (-len(ds), ds))
                groups += [(parent, ds, FAMILY_WHY, parent if not k else f"{parent}-{k + 1}") for k, ds in enumerate(big)]
        # A family's shared test helpers join the family's fold
        groups = [(parent, ds + [d for d in by_parent.get(parent, []) if d not in ds
                                 and TEST_UTILS.fullmatch(posixpath.basename(d))], why, *at)
                  for parent, ds, why, *at in groups]
        for parent, ds, why, *at in groups:
            at = at[0] if at else parent  # where the folded component sits: its name and its key in `kept`
            own = [p for p in pairs if p[0] == parent] if why is INTERNAL_WHY else []
            ps = [p for p in pairs if p[0] in ds] + own
            if len(ps) >= 2 and len({p[1] for p in ps}) == 1:
                globs = {g for p in ps for g in p[2]}
                globs = sorted(g for g in globs if not any(h != g and h.endswith("/**") and g.startswith(h[:-2])
                                                           for h in globs))
                pairs = [p for p in pairs if p not in ps] + [(at, ps[0][1], globs)]
                kept = kept | {at}
                folds[at] = (globs[0], why.format(n=len(ps) - len(own), parent=parent))
        # a benchmark or e2e tree is one component per stack, listing a glob per package it holds
        benched: dict[tuple[str, str], list[tuple]] = {}
        for p in pairs:
            if (b := bench_of(p[0])) is not None:
                benched.setdefault((b, p[1]), []).append(p)
        for (b, s), ps in benched.items():
            pairs = [p for p in pairs if p not in ps] + [(b, s, sorted({g for p in ps for g in p[2]}))]
        kept = kept | {b for b, _ in benched}
        # Many sibling components of one stack (packages/*, libs/*) are one component over their parent, deepest
        # parent first so a collapsed parent counts as one sibling of its own parent. The parent takes the stack with
        # the most siblings and absorbs every component under it of a stack over the limit; a component of another
        # stack, or one kept, keeps its own, more specific, glob.
        while True:
            siblings: dict[str, dict[str, int]] = {}
            for d, s, _ in pairs:
                if d not in kept:
                    counts = siblings.setdefault(posixpath.dirname(d), {})
                    counts[s] = counts.get(s, 0) + 1
            over = [(p, [s for s, n in c.items() if n > DRAFT_MAX_SIBLINGS]) for p, c in siblings.items() if p]
            over = [(p, big) for p, big in over if big]
            if not over:
                break
            parent, big = max(over, key=lambda o: (o[0].count("/"), o[0]))
            absorbed = [p for p in pairs if p[0] not in kept and p[1] in big and p[0].startswith(parent + "/")]
            # a parent that is itself a package (a nested workspace's root) takes them in
            absorbed += [p for p in pairs if p[0] == parent]
            pairs = [p for p in pairs if p not in absorbed] + [
                (parent, top({s: siblings[parent][s] for s in big}),
                 [f"{parent}/**"] if split else sorted({g for p in absorbed for g in p[2]}))]
        comps = []
        for d, s, paths in pairs:
            name = posixpath.basename(d)
            if d in mixed:
                comps += [{"name": name, "stack": stack("rust"), "paths": [f"{d}/**", *mixed[d][1]]},
                          {"name": f"{name}-python", "stack": "python", "paths": mixed[d][0]}]
            else:
                comps.append({"name": name, "stack": s, "paths": paths})
        # a component never contains another of its stack: the outer one keeps only the code it owns, globbed
        # around every other component
        claims = {}
        for c in comps:
            if any(_contains(c, o) for o in comps if o is not c and o["stack"] == c["stack"]):
                others = [o for o in comps if o is not c]
                claims[id(c)] = _root_paths([f for f in code if config.component_for(f, comps) is c], others)
        comps = [{**c, "paths": claims.get(id(c), c["paths"])} for c in comps if claims.get(id(c), True)]

        comps += [{"name": posixpath.basename(d), "stack": "typescript", "paths": [f"{d}/**"]} for d in sorted(front_ends)
                  if not any(c["stack"] == "typescript" and config.component_for(f"{d}/x.js", [c]) for c in comps)]
        rest = {}
        for f in code:
            if config.component_for(f, comps) is None and stack(_lang(f)) != "generic":
                rest[_lang(f)] = rest.get(_lang(f), 0) + 1
        if "." not in crates:  # Rust outside a root crate is drafted by its language below
            rest.pop("rust", None)
        root = None
        if rest:
            # the stack of the root's own build file when it has code, else the more common one
            at_root = {r["stack"] for r in found if r["root"] == "."} & set(rest)
            root = {"name": "root", "stack": top({k: rest[k] for k in at_root} or rest), "paths": ["**"]}
        elif "." in crates and any(_lang(f) == "rust" and config.component_for(f, comps) is None for f in code):
            # a root crate (a [package] in the root Cargo.toml) with no other stack's code around it is the root
            root = {"name": "root", "stack": stack("rust"), "paths": ["**"]}
        # Go files inside another stack's component (a frontend/assets.go, a ui/*.go: embed
        # shims) are code of the Go module whose go.mod is nearest above them, when it is a drafted Go component
        embeds = set()  # the root's, added again once its paths are drafted
        for f in code:
            if _lang(f) != "go" or (o := config.component_for(f, comps + ([root] if root else []))) is None \
                    or o["stack"] == "go":
                continue
            mod = next((d for d in _parents(f) + [""] if f"{d}/go.mod".lstrip("/") in listed), None)
            g = posixpath.dirname(f) + "/*.go"
            if mod == "" and root and root["stack"] == "go":
                embeds.add(g)
            elif mod and (c := next((c for c in comps if c["stack"] == "go" and f"{mod}/**" in c["paths"]), None)):
                c["paths"] = [*c["paths"], g] if g not in c["paths"] else c["paths"]
        if root and embeds:
            root["paths"] = [*root["paths"], *sorted(embeds)]
        others = comps + _draft_languages(files, comps + ([root] if root else []), adapters)
        # extensionless shell scripts at the root (install, uninstall) join the shell component; a Vim plugin's
        # runtime folders (plugin/, autoload/) are a component of their own, however few their files
        # as do the root's .sh files (a setup.sh)
        if shell := next((c for c in others if c["name"] == "shell"), None):
            shell["paths"] = [*shell["paths"], *(f for f in files if "/" not in f and (_lang(f) == "shell" or "." not in f
                                                 and SHEBANG.match(_head_text(repo / f, 1))))]
        vim = sorted({vd for f in files if f.endswith(".vim") and (vd := f.split("/")[0]) in VIM_DIRS
                      and config.component_for(f, others) is None})
        if vim and "vim" not in {c["name"] for c in others}:
            others.append({"name": "vim", "stack": "generic", "paths": [f"{d}/**" for d in vim]})
        config_only = []
        if root and others:
            # a root crate owns its Rust; the scripts around it (ci/, pkg/) stay with no component
            root["paths"] = _root_paths([f for f in code if root["stack"] not in ("generic", "rust") or _lang(f) == "rust"],
                                        others) + sorted(embeds)
            # a root whose own code is only tool config at the top (a prettier.config.mjs, reset.d.ts)
            # is no component: those files are excluded, but never a linter or type checker config the audit reads
            # (an oxlint.config.ts: excluded, the audit never read the linter config)
            mine = [f for f in code if config.component_for(f, others + [root]) is root]
            if mine and all("/" not in f and (".config." in f or f.endswith(".d.ts") or f.startswith("."))
                             for f in mine):
                root, config_only = None, [f for f in mine if not any(fnmatch.fnmatchcase(f, g)
                                                                      for g in DRAFT_CONFIG_FILES)]
            # a workspace root that is no package itself, with under DRAFT_MIN_ROOT source files of its stack (tool
            # config does not count), none at the top or in a folder with a build file of its own, is no component:
            # its folders fold into no parent and their code stays unowned (a scripts/ of three .sh and one
            # .mjs; a CSS-only tailwind-config, whose one JS file is postcss.config.js, beside setup.sh)
            src = [f for f in mine if _lang(f) == root["stack"] and ".config." not in posixpath.basename(f)
                   and not f.endswith(".d.ts")] if root and root["stack"] != "generic" and workspace_only() else None
            if src is not None and len(src) < DRAFT_MIN_ROOT and not any(
                    "/" not in f or any(here.get(d, set()) & DRAFT_BUILD_FILES for d in _parents(f)) for f in src):
                root = None
        # A config file or two at the top in another
        # stack's language, with none of it deeper, is tool config: excluded with the reason, never the root's `*.ts`
        if root and root["stack"] != "generic":
            mine = [f for f in code if config.component_for(f, others + [root]) is root]
            for lang in sorted({_lang(f) for f in mine} - {root["stack"]}):
                lone = [f for f in mine if _lang(f) == lang]
                if stack(lang) == "generic" or len(lone) > 2 or any("/" in f or "config" not in f.lower() for f in lone):
                    continue  # tool config by its name (`release-config.ts`); a lone `b.js` may be code
                root["paths"] = [g for g in root["paths"] if not ("/" not in g and any(
                    fnmatch.fnmatchcase(f, g) for f in lone) and all(f in lone for f in mine if fnmatch.fnmatchcase(f, g)))]
                for f in lone:
                    if not any(fnmatch.fnmatchcase(f, g) for g in DRAFT_CONFIG_FILES):
                        config_only.append(f)
                        reasons.setdefault(f, LONE_FILE_WHY.format(lang=lang, stack=root["stack"]))
        # a top-level `tests/<name>` of the package's language is the tests of the package in the top-level folder
        # <name> (backend/ and tests/backend). ponytail: top-level only; a test/nuxt that tests src/, not
        # playgrounds/nuxt
        for c in comps:
            for t in (f"{d}/{g[:-3]}" for d in ("test", "tests") for g in c["paths"][:1]
                      if g.endswith("/**") and "/" not in g[:-3]):
                if any(f.startswith(t + "/") for f in code) and stack(top(langs(t))) == c["stack"]:
                    c["paths"] = [*c["paths"], f"{t}/**"]
        out = config.draft_config([], others + ([root] if root else []), exclude + config_only)
        # what was folded, keyed by the final name of the component holding the parent's first package
        notes = {c["name"]: why for first, why in folds.values() for c in out["components"] if first in c["paths"]}
        return {**out, "folded": notes} if notes else out

    def workspace_only() -> bool:
        """The repository root's build files are a JS workspace's (pnpm-workspace.yaml, or `workspaces` in its
        package.json) or a virtual cargo workspace's, and none builds a package of its own."""
        top = here.get("", set())
        try:
            pkg = json.loads((repo / "package.json").read_text(encoding="utf-8")) if "package.json" in top else {}
        except (OSError, ValueError):
            return False
        js = "package.json" not in top or "pnpm-workspace.yaml" in top or isinstance(pkg, dict) and "workspaces" in pkg
        return js and "." not in crates and not top & (DRAFT_BUILD_FILES - {"package.json", "Cargo.toml"})

    def tooling(d: str, own: bool = False) -> tuple | None:
        """What lints, type-checks and tests package `d` (the tsconfig it extends and its strictness flags, the
        test runners its config files name), or None when it has a linter or type checker config of its own. With
        `own`, a package with JavaScript linter configs of its own gets one too: each config's content (its own folder
        and name written alike) and its package script names besides."""
        names = here.get(d, set())
        mine = sorted(n for n in names if any(fnmatch.fnmatchcase(n, g) for g in DRAFT_CONFIG_FILES))
        if "pyproject.toml" in names and _tool_tables(repo / d / "pyproject.toml") & DRAFT_PY_TOOLS or (
                mine and not own) or own and not mine:
            return None
        configs = []
        for n in mine:  # ponytail: content compared as written (JSON by value); two spellings of one rule differ
            text = re.sub(rf"(?<![\w.-]){re.escape(posixpath.basename(d))}(?![\w.-])", "<package>",
                          _head_text(repo / d / n, None).removeprefix("﻿").replace(d, "<dir>"))
            try:
                configs.append((n, json.dumps(jsonc.loads(text), sort_keys=True)))
            except ValueError:
                configs.append((n, " ".join(text.split())))
        try:
            scripts = json.loads(_head_text(repo / d / "package.json", None)).get("scripts") if own else {}
        except (ValueError, AttributeError):
            return None
        chain = None
        if "tsconfig.json" in names:
            try:
                ts = jsonc.loads((repo / d / "tsconfig.json").read_text(encoding="utf-8-sig"))
                ext, opts = ts.get("extends"), ts.get("compilerOptions") or {}
            except (OSError, ValueError, AttributeError):
                return None
            if not isinstance(ext, str) or not isinstance(opts, dict):
                return None  # a chain of its own (or one this cannot read)
            chain = (posixpath.normpath(posixpath.join(d, ext)) if ext.startswith(".") and "node_modules" not in ext
                     else ext.rsplit("node_modules/", 1)[-1],
                     *(json.dumps(opts.get(k)) for k in ("strict", "noImplicitAny", "strictNullChecks")))
        runners = frozenset(m[1] for n in names if (m := DRAFT_RUNNER.match(n)))
        if not own:
            return chain, runners
        return chain, runners, tuple(configs), tuple(sorted(scripts)) if isinstance(scripts, dict) else None

    folds: dict[str, tuple[str, str]] = {}  # parent -> (its first package's glob, the note)
    drafted = assemble(split=True)
    if len(drafted["components"]) > DRAFT_MAX_SPLIT:
        folds = {}
        drafted = assemble(split=False)
    # the root takes the repo's name when the repo has a verify skill for it (`verify-<repo>`), so
    # l3.verify_skill_present finds it
    names = {c["name"] for c in drafted["components"]}

    def rename(old: str, new: str) -> None:
        next(c for c in drafted["components"] if c["name"] == old)["name"] = new
        drafted["components"].sort(key=lambda c: c["name"])
        if old in drafted.get("folded", {}):
            drafted["folded"][new] = drafted["folded"].pop(old)
        names.discard(old)
        names.add(new)

    # the root crate's component (the generic root, else the drafted `rust`) takes the crate's name
    crate = (_toml(repo / "Cargo.toml").get("package") or {}).get("name") if "." in crates else None
    rooted = next((c["name"] for c in drafted["components"] if c["name"] == "root" and c["stack"] in ("generic", "rust")),
                  "rust" if "rust" in names else None)
    if isinstance(crate, str) and rooted and crate not in names:
        rename(rooted, crate)
    if "root" in names and (mine := sorted((skills & _repo_names(repo)) - names)):
        rename("root", mine[0])
    owns: dict[str, list[str]] = {}
    for f in files:
        if (c := config.component_for(f, drafted["components"])) is not None:
            owns.setdefault(c["name"], []).append(f)
    # adapter kinds the reviewer may pick, with `kind` unclassified; a library is set (no adapter: an honest kind that
    # lets l3.kind_set pass); `sensitive` stays true, the privacy default only the user lowers
    for c in drafted["components"]:
        if c["name"] in DRAFT_BENCH_DIRS or not (got := draft_kinds.proposed(repo, owns.get(c["name"], []))):
            continue
        if "library" in got:
            c["kind"] = "library"
        else:
            c["proposed_kinds"] = got
    # a folder skipped around a kept module is excluded by its other parts: each takes the folder's reason
    for g in [g for g in reasons if g.endswith("/**") and g not in drafted["exclude"]]:
        parts = [e for e in drafted["exclude"] if e.startswith(g[:-2]) and e not in reasons]
        reasons.update({e: reasons[g] for e in parts})
        if parts or g[:-3] in source:
            del reasons[g]
    # A script CI runs that no
    # component owns joins the component named for its language (`shell`, `typescript`, `python`; new when there is
    # none) by its folder's extension glob, or by its own path at the repository root
    ci()
    comps = drafted["components"]
    for f in sorted(ci_scripts):
        lang = _lang(f)
        if lang not in ("shell", "python", "typescript") or config.path_matches(f, drafted["exclude"]) or \
                config.component_for(f, comps) is not None:
            continue
        g = f"{posixpath.dirname(f)}/*{posixpath.splitext(f)[1]}" if "/" in f else f
        if (c := next((c for c in comps if c["name"] == lang and c["stack"] == stack(lang)), None)) is None:
            if lang in {c["name"] for c in comps}:
                continue  # ponytail: a package named for the language; the script stays unowned
            comps.append(c := config.draft_config([], [{"name": lang, "stack": stack(lang), "paths": []}])["components"][0])
            comps.sort(key=lambda c: c["name"])
        c["paths"] = [*c["paths"], g]
    # a glob that matches no file is never drafted (the audit would warn about it), nor a component left without one
    hits = _glob_hits(every)
    for c in comps:
        c["paths"] = [g for g in c["paths"] if hits(g)]
    drafted["components"] = [c for c in comps if c["paths"]]
    drafted["exclude"] = [g for g in drafted["exclude"] if hits(g)]
    if reasons:
        drafted["exclude_reasons"] = reasons
    # the component of the module, or one whose single folder holds it (`tools/**` over tools/linkcheck); a go.work
    # that does not list the module makes `go` refuse to run inside it unless GOWORK=off
    work = _read_head(repo, "go.work") if "go.work" in every else ""
    used = {posixpath.normpath(u) for u in re.findall(r"(?m)^\s*(?:use\s+)?\(?\s*(\.[\w./-]*)", work)}
    notes = {c["name"]: NESTED_GO_NOTE.format(d=d) + (GOWORK_OFF if work and d not in used else "")
             for c in drafted["components"] for d in sorted(unbuilt) if len(c["paths"]) == 1
             and (c["paths"][0] == f"{d}/**" or c["paths"][0].endswith("/**") and d.startswith(c["paths"][0][:-2]))}
    if notes:
        drafted["notes"] = notes
    return drafted


def _fmt(value) -> str:
    return "-" if value is None else str(value)


def _cell(level, progress: list[int]) -> str:
    return "-" if not progress[1] else f"{progress[0]} of {progress[1]} (level {level})"


TESTS_CELL = {"pass": "tests run in CI", "fail": "tests not run in CI", "unknown": "tests in CI: could not tell"}


def _tests_only(c: dict) -> str | None:
    """For a kind with no verification adapter, whose only scored layer 3 checks are l3.kind_set (passed) and
    l3.verify_in_ci, that check's result: its layer 3 says whether the tests run in CI, not a level. Else None."""
    # ponytail: a kind with an adapter always scores its verify-skill checks and unclassified fails l3.kind_set, so
    # the checks alone tell an honest kind apart
    scored = {k["id"]: k["result"] for k in c["checks"] if k["layer"] == 3 and k["result"] != "na" and not k["observed"]}
    return scored["l3.verify_in_ci"] if sorted(scored) == ["l3.kind_set", "l3.verify_in_ci"] and \
        scored["l3.kind_set"] == "pass" else None


def _layer_cell(c: dict, n: str) -> str:
    tests = _tests_only(c) if n == "3" else None
    return TESTS_CELL[tests] if tests else _cell(c["levels"][n], c["progress"][n])


def _head(repo: Path) -> str | None:
    """The HEAD commit's SHA, or None outside git or with no commits."""
    proc = gitstats._git(repo, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
    return proc.stdout.strip() or None if proc.returncode == 0 else None


def _previous(path: Path) -> dict | None:
    """The last audit.json: per component, (passed, applicable, level) per layer and each check's result; and
    the commit it was made at. None when there is no previous audit or it cannot be read."""
    try:
        data = json.loads(path.read_text())
        commit = data.get("commit")
        review = data.get("review_process")  # absent before 0.6.0, as is each check's "observed"
        return {"commit": commit if isinstance(commit, str) else None,
                "review": {r["id"]: r["result"] for r in review} if isinstance(review, list) else {},
                "components": {c["name"]: {"cells": {n: (*c["progress"][n], c["levels"][n]) for n in ("1", "2", "3")},
                                           "checks": {k["id"]: k["result"] for k in c["checks"]},
                                           "observed": {k["id"] for k in c["checks"] if k.get("observed")}}
                               for c in data["components"]}}
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError):
        return None


def _ancestral(repo: Path, previous: dict | None) -> dict | None:
    """The previous audit, when the commit it was made at is HEAD or an ancestor of it; None for one made on
    another branch (a change there is no regression here)."""
    if previous is None or not previous["commit"]:
        return previous
    proc = gitstats._git(repo, "merge-base", "--is-ancestor", previous["commit"], "HEAD")
    return previous if proc.returncode == 0 else None


def _changes(previous: dict | None, components: list[dict], review: list[dict] | None = None) -> dict | None:
    """What changed since the last audit, or None when there is no readable previous audit or nothing changed.
    Cells and checks are compared only for components in both audits; the others are listed as added or
    removed, so a config change does not read as regressions. An observed check (on either side) is not in
    now_passing or now_failing; its result change is listed under observed (component None for a repo-wide one)
    when both audits have it."""
    if previous is None:
        return None
    current = {c["name"]: {"cells": {n: (*c["progress"][n], c["levels"][n]) for n in ("1", "2", "3")},
                           "checks": {k["id"]: k["result"] for k in c["checks"]},
                           "observed": {k["id"] for k in c["checks"] if k.get("observed")}} for c in components}
    before_all = previous["components"]
    changes = {"cells": [], "now_passing": [], "now_failing": [], "now_applicable": [], "observed": [],
               "added": sorted(set(current) - set(before_all), key=str),
               "removed": sorted(set(before_all) - set(current), key=str)}
    for name in sorted(set(before_all) & set(current), key=str):
        before, after = before_all[name], current[name]
        for n in ("1", "2", "3"):
            b, a = before["cells"].get(n), after["cells"].get(n)
            # a cell that reads the same on both sides (such as "-" with an old level) is not a change
            if b != a and _side(_named(b)) != _side(_named(a)):
                changes["cells"].append({"component": name, "layer": int(n), **{
side: _named(cell) for side, cell in (("before", b), ("after", a))}})
        for cid in sorted(set(before["checks"]) | set(after["checks"]), key=str):
            b, a = before["checks"].get(cid), after["checks"].get(cid)
            if cid in after["observed"] | before.get("observed", set()):
                if cid in after["observed"] and None not in (a, b) and a != b:
                    changes["observed"].append({"component": name, "id": cid, "before": b, "after": a})
                continue
            if b in (None, "na") and a in ("pass", "fail"):
                # absent or not applicable before (a kind was set, a tool configured): new with the change, so no
                # regression nor fix
                changes["now_applicable"].append({"component": name, "id": cid, "result": a})
                continue
            for result, key in (("pass", "now_passing"), ("fail", "now_failing")):
                if a == result != b:
                    changes[key].append({"component": name, "id": cid})
    for r in review or []:
        b = previous.get("review", {}).get(r["id"])
        if b is not None and b != r["result"]:
            changes["observed"].append({"component": None, "id": r["id"], "before": b, "after": r["result"]})
    return {**changes, "since": previous["commit"]} if any(changes.values()) else None


def _named(cell: tuple | None) -> dict | None:
    return None if cell is None else dict(zip(("passed", "applicable", "level"), cell))


def _side(cell: dict | None) -> str:
    return "-" if cell is None else _cell(cell["level"], [cell["passed"], cell["applicable"]])


WEAK_FINDINGS = ("prose_rule", "suppressions")
PROSE_SHOWN = 10  # ponytail: prose rules the default report lists before it gives the count; --full lists all
# findings from an observed check (no level effect): never ranked above a scored gap
OBSERVED_FINDINGS = ("unowned_package", "no_test_prompt")


# Usefulness design C: the headline's first line is one item, the top of one ranked list, with the cost class of
# its kind from this fixed table (never an estimate).
FIRST_KINDS = ("not_in_ci", "partial_scope", "strict_holes")
COST = {"not_in_ci": "enable a CI step", "partial_scope": "widen the paths of an existing CI step",
        "strict_holes": "one setting in the existing type-checker config"}
NEW_STEP_COST = "add a CI step"
OPTIONAL = re.compile(r"\bis optional\b")  # a gap whose detail calls the step optional (JavaScript type checks)
SCRIPT_COST = "one line in a package.json"  # a not_in_ci finding whose package lacks the task runner's script
# a strict hole that turns strictNullChecks on: every possibly-null use becomes an error, a migration
MIGRATION_COST = "a code migration: strictNullChecks flags every possibly-null use"
COVERED_GAPS = "None beyond the findings above: each failing check is one of them."
SOLO_LINE = "Pull request checks (template, CODEOWNERS, review process) are left out: {}."
WELL_GUARDED = "Lint, types and tests gate every component in CI."
# the same, where a component of code has no test files at all: the sentence must hold for every component
WELL_GUARDED_UNTESTED = "Lint and types gate every component in CI; tests gate all but {names}, which {have} no test files."
# a component whose every test skips on every run: its CI test step can never fail
WELL_GUARDED_SKIPPED = "Lint and types gate every component in CI; tests gate all but {names}."
SKIPS_ALWAYS = "{} (every test skips on every run)"
NO_TEST_NAMED = "{} (no test files)"
# no failing lint, type or test check among what the audit read, and some it could not read
NOTHING_READ = ("No failing lint, type or test check in the CI the audit read; {n} check{s} it could not read "
                "{are} under Could not tell.")
NOT_FIRST_ONLY = "Next steps: none beyond optional, strictness or docs-only items (under Findings and Top gaps)."
TEST_PARTS = {"test", "tests", "testing", "example", "examples"}
NO_FIRST = "No one CI change stands out; the next steps follow."
NO_TOOLS = "No linter or type checker in this repository; the next steps follow."
CORE_IN_CI = ("l2.linter_in_ci", "l2.typechecker_in_ci", "l3.verify_in_ci")
IN_CI = CORE_IN_CI + ("l1.boundaries_in_ci",)
NO_CI = "No CI: no workflow runs lint, type checks or tests on pull requests (no CI configuration in the repo)."


def _untested(c: dict) -> bool:
    """A component of code with no test files at all (its `l3.verify_in_ci` is na for that): "tests gate every
    component" is false for it, though a small one is no finding."""
    return c.get("code_files", 1) > 0 and any(
        k["id"] == "l3.verify_in_ci" and k["result"] == "na" and (k.get("detail") or "").startswith(NO_TEST_FILES)
        for k in c["checks"])


def _all_run(c: dict) -> bool:
    """Lint, types and tests run in CI for the component: its linter and type checker are configured and in CI (or
    both not applicable), and its tests run in CI or it has none (_untested says which have none, for the headline).
    An in-CI check that is na because nothing is configured is not a pass (no linter, no type checker, yet
    "Nothing stands out" was once the headline)."""
    got = {k["id"]: k["result"] for k in c["checks"] if not k["observed"]}
    tools = all(got.get(f"l2.{t}_configured", "pass") == got.get(f"l2.{t}_in_ci", "pass") in ("pass", "na")
                for t in ("linter", "typechecker"))
    # a pass that rests on a run after the merge (findings._post_merge) is no pre-merge gate
    return tools and got.get("l3.verify_in_ci", "pass") in ("pass", "na") and not any(
        k.get("post_merge") for k in c["checks"])


def _test_only(f: dict) -> bool:
    """A strict hole whose relaxing override or config covers only tests or examples (a `tests.*`)."""
    m = re.search(r"override for (\S+) sets|but (\S+) sets", f.get("text") or "")
    return bool(m) and bool(TEST_PARTS & set(re.split(r"[./,]", m[1] or m[2])))


def _size(item: dict, result: dict) -> int:
    """How much code a finding or gap is about: its source files, else the code files of its components (shell
    scripts aside); a finding that names no component is about all of it."""
    code = {c["name"]: c.get("code_files", 0) for c in result.get("components", [])}
    names = item.get("components") or ([item["component"]] if item.get("component") else [])
    if "id" not in item and not names:
        return sum(code.values()) or 1
    return max(item.get("sources", 0), sum(code.get(n, 0) for n in names))


# A failing in-CI check is a gate that never runs (group 1); a missing linter or type checker on code
# is group 3, as is a test check that fails for want of any test
NO_TESTS_DETAILS = (NO_TEST_FILES, NO_RUST_TESTS, NO_GO_TESTS, NO_SCRIPT_TESTS)


def _group(kind: str, item: dict, result: dict) -> int:
    """The item's group in the report's order (findings.GROUPS); anything about no code at all (docs, shell
    wrappers, config) and optional advice is group 5."""
    if kind == "finding":
        g = findings.group(item)
    elif OPTIONAL.search(item.get("detail") or ""):
        g = 5
    elif item["id"] in IN_CI:
        g = 3 if item["id"] == "l3.verify_in_ci" and (item.get("detail") or "").startswith(NO_TESTS_DETAILS) else 1
    else:
        g = 3 if item["id"] in ("l2.linter_configured", "l2.typechecker_configured") else 5
    if g == 5:
        return 5
    size = _size(item, result)
    # A component of a few files of code (a CI helper folder, a script or two) is no lead either;
    # in a repo of twice that much code (a hand-made result has no code_files: no floor)
    every = sum(c.get("code_files", 0) for c in result.get("components", []))
    floor = findings.REAL_CODE if every >= 2 * findings.REAL_CODE and (
        item.get("components") or item.get("component")) else 1
    return g if size >= floor else 5


NO_CHECKER = "no type checker config found"


def _config_gap_up(result: dict, ranked: list[tuple[str, dict]]) -> list[tuple[str, dict]]:
    """A component of real code with no type checker at all (group 3, effort L) leads when every
    item of groups 1 and 2 is about less code, and else takes the headline's third place at the latest, never
    Top gaps only; only for a component holding half the repo's code or more. ponytail: the first such gap only;
    code files compared, as test counts and code are no one unit."""
    at = next((i for i, (k, g) in enumerate(ranked) if k == "gap" and g["id"] == "l2.typechecker_configured"
               and (g.get("detail") or "").startswith(NO_CHECKER) and _group(k, g, result) == 3), None)
    every = sum(c.get("code_files", 0) for c in result.get("components", []))
    if at is None or 2 * (size := _size(ranked[at][1], result)) < every or size < findings.REAL_CODE:  # main code
        return ranked
    above = [r for r in ranked[:at] if _group(*r, result) <= 2]
    to = 0 if all(_size(i, result) < size for _, i in above) else min(at, 2)
    return ranked[:to] + [ranked[at]] + [r for r in ranked[to:] if r is not ranked[at]]


# Listed with the gates, never the pick: the tag's commit may have passed CI before the release
NEVER_PICKED = ("untested_release",)


def _first(result: dict) -> dict | None:
    """The one thing worth doing: the top of the ranked list when it is a finding of groups 1 to 4 about code (or
    the whole repo), never a strict hole in tests or examples only, nor an uncertain or informational one. Observed
    checks, gaps and adoption steps are never picked; with none, None."""
    ranked = _ranked(result, pick=False)
    if picks := hunt.lead_picks(result, ranked):  # the agent's pick leads, whatever the order says
        return picks[0][1] if picks[0][0] == "finding" else None
    top = next((r for r in ranked if r[0] != "finding" or r[1]["kind"] not in NEVER_PICKED), None)
    if top is not None and top[0] == "finding" and not _never_first(top[1]) and _group("finding", top[1], result) <= 4:
        return top[1]
    # a strict hole (one setting) is the pick when nothing of groups 1 to 3 is there, though never Next step 1
    if any(_group(k, i, result) < 4 and not _never_first(i) for k, i in ranked):
        return None
    return next((i for k, i in ranked if k == "finding" and i["kind"] == "strict_holes" and not _test_only(i)
                 and _group(k, i, result) == 4), None)


def _real_lead(result: dict) -> bool:
    """A strong finding, or a shown gap that is a failing lint, type or test check (not advice to write a rule, an
    optional step or adopting Slop Doctor): either leads the headline before checks the audit could not read."""
    strong = any(f["kind"] not in WEAK_FINDINGS + OBSERVED_FINDINGS + ("security_scans",) and not f.get("uncertain")
                 and not f.get("informational") and not f.get("vacuous") for f in result.get("findings", []))
    shown, _ = _split(result)
    return strong or any(g["id"] not in RULE_CHECKS and not g.get("adoption") and not OPTIONAL.search(g.get("detail") or "")
                         for g in shown)


def _cost(f: dict) -> str | None:
    if f["kind"] == "hunt":  # the effort the agent estimated
        return f"{f['effort']}, {hunt.EFFORT[f['effort']]}"
    if f["kind"] == "strict_holes" and "strictNullChecks" in f["text"]:
        return MIGRATION_COST
    if f["kind"] == "partial_scope" and findings.ONLY_BUILD.split("`")[0] in f["text"]:
        return NEW_STEP_COST  # no step of that tool to widen
    if "cannot fail" in f.get("headline", ""):
        return None  # a step that runs and cannot fail is no step to enable
    return SCRIPT_COST if f["kind"] == "not_in_ci" and re.search(r"has no \S+ script", f["text"]) else COST.get(f["kind"])


def _covered(result: dict) -> set[tuple[str, str]]:
    """(component, check id) of each failing check a finding stands for (findings._grouped's covers)."""
    return {(c, cid) for f in result.get("findings", []) for c, cid in f.get("covers", [])}


def _merged_gaps(gaps: list[dict]) -> list[dict]:
    """One item per check, detail and remedy, naming every component it fails for (one fact, one line)."""
    same: dict[tuple, list[dict]] = {}
    for g in gaps:
        same.setdefault((g["id"], g.get("detail"), g.get("remedy")), []).append(g)
    return [gs[0] if len(gs) == 1 else {**gs[0], "component": ", ".join(g["component"] for g in gs),
                                       "components": [g["component"] for g in gs]} for gs in same.values()]


def _ranked(result: dict, pick: bool = True) -> list[tuple[str, dict]]:
    """The headline's one ranked list: the findings and shown gaps by group (findings.GROUPS, _group);
    within groups 1 to 4 the most code first, then the larger count, a finding before a gap; group 5 keeps the old
    order: strong findings, gaps, uncertain findings, observed and weak findings, optional gaps. A gap a finding
    stands for is left out. Optional strictness and components that ship no code come last; the pick (_first) leads."""
    shown, _ = _split(result)
    covered = _covered(result)
    gaps = _merged_gaps([g for g in shown if (g["component"], g["id"]) not in covered])
    found = [f for f in result.get("findings", []) if f["kind"] != "security_scans"]  # named, never a step

    def tail(kind: str, item: dict) -> int:  # group 5's order
        if kind == "gap":
            return 5 if OPTIONAL.search(item.get("detail") or "") else 1
        if findings.cosmetic(item):
            return 6  # formatting hooks: the last line of all
        if item.get("uncertain") or item.get("informational") or item.get("vacuous"):
            return 2
        return 3 if item["kind"] in OBSERVED_FINDINGS else 4 if item["kind"] in WEAK_FINDINGS else 0

    items = [("finding", f) for f in found] + [("gap", g) for g in gaps]

    def key(i_item):
        i, (kind, item) = i_item
        g = _group(kind, item, result)
        if g == 5:
            return (5, tail(kind, item), 0, 0, 0, i)
        return (g, kind == "gap" or not findings.reach_lead(item),  # code, count, then effort (findings.reach)
                *findings.reach(item if kind == "finding" else {}, _size(item, result)), kind == "gap", i)
    ranked = _config_gap_up(result, [r for _, r in sorted(enumerate(items), key=key)])
    # An optional strictness change or a component with no shipped code never comes first
    ranked = [r for r in ranked if not _never_first(r[1])] + [r for r in ranked if _never_first(r[1])]
    if picks := hunt.lead_picks(result, ranked):  # the agent's picks, in its order, then the rest
        return picks + [r for r in ranked if not any(r[1] is p[1] for p in picks)]
    first = _first(result) if pick else None
    return ([("finding", first)] + [r for r in ranked if r[1] is not first]) if first else ranked


# a component whose name says it ships no code: docs sites, evals, fixtures, vendored code, examples, benchmarks
# ponytail: by name only (the component's paths are not in audit.json); a name is how a reviewer sees it too
UNSHIPPED = re.compile(r"(?:^|[-_./])(?:docs?|documentation|website|evals?|fixtures?|testdata|vendor(?:ed)?|"
                       r"third[-_]party|examples?|samples?|benchmarks?|bench)(?:$|[-_./])", re.IGNORECASE)


def _never_first(item: dict) -> bool:
    """A step that is never Next step 1: optional advice, a strictness change, or one about a component that ships
    no code (docs, evals, fixtures: reviewers called those leads noise)."""
    names = item.get("components") or [item.get("component")]
    return (bool(OPTIONAL.search(item.get("detail") or "")) or item.get("id") == "l2.typechecker_strict"
            or item.get("kind") == "strict_holes"
            or bool(names) and all(n and UNSHIPPED.search(n) for n in names))


DECLARED_DETAIL = re.compile(r"(fail|pass|unknown|na) \(declared\): (.*)", re.DOTALL)
CITED = re.compile(r"[\w./-]+\.[\w-]+:\d+")  # a file:line the evidence cites
# A check's plain name, for a headline line whose detail is no sentence
CHECK_NAMES = {"l1.banned_api_list": "banned-API list", "l1.boundaries_declared": "import boundaries",
               "l1.boundaries_in_ci": "import boundaries in CI", "l2.linter_configured": "linter",
               "l2.linter_in_ci": "linter in CI", "l2.typechecker_configured": "type checker",
               "l2.typechecker_in_ci": "type checker in CI", "l2.typechecker_strict": "strict type checking",
               "l2.custom_rules_present": "custom lint rules", "l3.verify_in_ci": "tests in CI"}


def _headline(result: dict, adopting: list[str] | None) -> list[str]:
    """At most 15 lines under 120 characters: the components, the first three top gaps, and (in a dry run) what
    adopting would write."""
    comps = result["components"]
    marker = "" if result["config_reviewed"] else " [drafted, not yet reviewed]"
    listed = f"{len(comps)} component{'s' * (len(comps) != 1)}: " + ", ".join(
        f"{c['name']} ({c['stack']}, {c['kind']})" for c in comps)
    lines = textwrap.TextWrapper(HEADLINE_WIDTH, subsequent_indent="  ", max_lines=4, break_on_hyphens=False,
                                 placeholder=" ...").wrap(listed)
    if len(lines[-1] + marker) <= HEADLINE_WIDTH:
        lines[-1] += marker
    elif marker:
        lines.append("  " + marker.strip())
    def wrapped(head: str, text: str, tail: str) -> list[str]:
        # a step wraps onto a second line; only a longer one is cut, and never its tail (the command, the evidence)
        # a long head ("Worth doing first (<cost>): ") indents its second line by two: under the head, a short text
        # was cut to "..."
        wrap = textwrap.TextWrapper(HEADLINE_WIDTH, subsequent_indent=" " * (len(head) if len(head) <= 4 else 2),
                                    break_on_hyphens=False)
        if len(out := wrap.wrap(head + text + tail)) <= STEP_LINES:
            return out
        # else the longest whole clause that fits, before a parenthesis or a semicolon; the
        # rest stays in Top gaps
        cuts = sorted({m.start() for m in re.finditer(r" \(|; ", text)}, reverse=True)
        for short in (text[:at].rstrip(",;: ") for at in cuts):
            if short.count("(") == short.count(")") and len(out := wrap.wrap(head + short + tail)) <= STEP_LINES:
                return out
        # a tail too long to share the last line (a hunt entry citing three files: the width went negative and the
        # audit crashed) goes on lines of its own, whole
        apart = len(tail) > HEADLINE_WIDTH // 2
        wrap.width, wrap.max_lines, wrap.placeholder = HEADLINE_WIDTH - (0 if apart else len(tail)), STEP_LINES, "..."
        out = wrap.wrap(head + text)
        if apart:
            return out + textwrap.wrap(tail.strip(), HEADLINE_WIDTH, initial_indent="  ", subsequent_indent="  ",
                                       break_on_hyphens=False)
        return out[:-1] + [out[-1] + tail]
    def step(i: int, g: dict) -> list[str]:
        # What is wrong in this repo, plus the command that fixes it when the remedy names one; the full remedy is in
        # Top gaps (it can point at files inside the plugin that a newcomer has never seen).
        command = re.search(r"/slop-dr:[a-z-]+", g["remedy"] or "")
        fix = f" (fix: {command[0]})" if command else ""
        # A declared result is the check's name, what it is and the first file the evidence cites, never
        # the bare result ("npm-tsrs: fail" was the cut of "fail (declared): <evidence>")
        if m := DECLARED_DETAIL.match(g.get("detail") or ""):
            cited = CITED.search(m[2])
            return wrapped(f"{i}. ", f"{g['component']}: {CHECK_NAMES.get(g['id'], g['id'])} "
                           f"{'fails' if m[1] == 'fail' else 'is ' + m[1]} (declared)",
                           f" ({cited[0]})" if cited else fix)
        return wrapped(f"{i}. ", f"{g['component']}: {_plain(g['detail']) or CHECK_NAMES.get(g['id'], g['id'])}", fix)
    def finding(i: int, f: dict) -> list[str]:
        return wrapped(f"{i}. ", f["headline"], f" ({f['evidence']})")
    # The strong findings first, then the repo's own gaps; prose rules and suppression hot spots are leads, not
    # defects, so they fill what is left. One ranked list: its top (design C) is the first line, and Next steps shows
    # the next two, so the headline holds three items as before.
    _, adopting_gaps = _split(result)
    order = _ranked(result)
    led = bool(hunt.lead_picks(result, order))  # the agent chose the lead; no rule of the order overrides it
    ranked = [(finding if kind == "finding" else step, item) for kind, item in order]
    pick = _first(result)
    room = 3  # three items in all, as before design C
    if REDRAFTED in result.get("warnings", ()):  # a silent re-draft over an earlier adoption hid the deletion
        lines += wrapped("", REDRAFTED_HEAD, "")
    if not result.get("ci_found", True):
        lines.append(NO_CI)
    if blind := _foreign_waits(result):
        # Said once, not as one unknown per component
        lines += wrapped("", f"{len(blind)} in-CI check{'s are' if len(blind) != 1 else ' is'} not graded: "
                         f"{result['other_ci']} (under {COULD_NOT_TELL}).", "")
    well = bool(comps) and result.get("ci_found", True) and not any(
        (f["kind"] in FIRST_KINDS or findings.group(f) == 1) and not findings.cosmetic(f)
        for f in result.get("findings", [])) and all(
        map(_all_run, comps))
    if pick and (led or not (well and findings.group(pick) > 1)):
        cost = _cost(pick)
        lines += wrapped(f"Worth doing first ({cost}): " if cost else "Worth doing first: ", pick["headline"],
                         f" ({pick['evidence']})")
        ranked, room = ranked[1:], 2
    elif led:
        pass  # the first pick is a failing check: Next steps shows the picks
    elif well:
        untested = [c["name"] for c in comps if _untested(c)]
        skipping = [c["name"] for c in comps if c.get("skip_only") and not _untested(c)]
        lines += wrapped("", WELL_GUARDED_UNTESTED.format(names=", ".join(untested), have="has" if len(
            untested) == 1 else "have") if untested and not skipping else WELL_GUARDED_SKIPPED.format(
            names=", ".join([NO_TEST_NAMED.format(n) for n in untested] + [SKIPS_ALWAYS.format(n) for n in skipping]))
            if skipping else WELL_GUARDED, "")
        room = 2
        # A well-guarded repo's sharp edge is its one config-level item (the top of the order,
        # a dead suppression or an unpinned tool, when there is one)
        if edge := pick or next((f for f in result.get("findings", []) if f["kind"] == "weakened_gate"
                                 and not f.get("uncertain") and not f.get("informational")), None):
            lines += wrapped("Sharpest edge: ", edge["headline"], f" ({edge['evidence']})")
            ranked, room = [r for r in ranked if r[1] is not edge], 1
    elif result.get("ci_found", True):
        # no component has a linter or a type checker (each `configured` check fails or is not applicable, and
        # one of each fails): that is the lead, not "no one CI change"
        tools = [{k["result"] for c in comps for k in c["checks"] if k["id"] == f"l2.{t}_configured"
                  and not k["observed"]} for t in ("linter", "typechecker")]
        unsettled = _unsettled(comps)
        # a headline line always (every core check unknown once left neither line, and the report read as "no
        # guardrails"), but never "settle N checks", which is homework: that line leads Could not tell;
        # and none over a real lead, which Next steps shows first ("No one CI change stands
        # out" over a failing check read as false)
        if all("fail" in got and got <= {"fail", "na"} for got in tools):
            lines.append(NO_TOOLS)
        elif not _real_lead(result):
            lines.append(NOTHING_READ.format(n=len(unsettled), s="s" * (len(unsettled) != 1),
                                             are="are" if len(unsettled) != 1 else "is")
                         if any(k["id"] != "l3.verify_in_ci" for k in unsettled) else NO_FIRST)
    # two checks that fail for one reason (the ratchet in CI and the suppressions it ratchets) are one step
    said: set = set()
    ranked = [r for r in ranked if r[0] is not step or (k := (r[1].get("component"), _plain(r[1].get("detail"))))
              not in said and not said.add(k)]
    # An optional strictness change or a docs, evals or fixtures component is never Next step 1
    shown = [] if ranked and _never_first(ranked[0][1]) and not led else ranked[:room]
    steps = [line for i, (show, item) in enumerate(shown, 1) for line in show(i, item)]
    unknown = sum(k["result"] == "unknown" and not k["observed"] for c in comps for k in c["checks"])
    # the closing words agree with the table: failing rule checks with no concrete candidate are named, not denied
    hidden = _hidden_rules(result)
    rules = f"; {hidden}" if hidden else ""
    led_line = any(line.startswith(("Worth doing first", "Sharpest edge")) for line in lines)
    lines += (["Next steps:"] + steps if steps else
              [NOT_FIRST_ONLY] if ranked else
              [f"Next steps: none found; {unknown} check{'s' * (unknown != 1)} listed under {COULD_NOT_TELL}{rules}."]
              if unknown else [f"Next steps: none outside {ADOPTING}{rules}."] if adopting_gaps
              else [f"Next steps: none{rules}."] if hidden
              else ["Next steps: nothing else." if led_line else "Next steps: none found."] if result["gaps"]
              else ["Next steps: nothing else; every scored check passes." if led_line
                    else "Next steps: none, every scored check passes."])
    if adopting is not None:
        lines += textwrap.TextWrapper(HEADLINE_WIDTH, subsequent_indent="  ", max_lines=2, break_on_hyphens=False,
                                      placeholder=" ...").wrap(
            ("Adopting writes: " if result.get("config_drafted", True) else "Without --dry-run, the audit writes: ")
            + ", ".join(adopting))
    return ["# Slop Doctor audit"] + lines


def _hidden_rules(result: dict) -> str:
    """How many failing rule checks the report leaves out for want of a concrete candidate (_split), and where they
    are; "" when none."""
    n = sum(bool(g.get("generic")) for g in result.get("gaps", []))
    return f"{n} rule check{'s' * (n != 1)} fail{'s' * (n == 1)} with no concrete candidate (see --full)" if n else ""


def _foreign_waits(result: dict) -> list[tuple[str, str]]:
    """(component, check id) of each unknown in-CI check that waits on another CI system's config the audit does
    not read and nothing else (its reason is other_ci's)."""
    why = result.get("other_ci")
    return [(c["name"], k["id"]) for c in result["components"] for k in c["checks"] if why and k["id"] in IN_CI
            and k["result"] == "unknown" and not k["observed"] and k.get("detail") == why]


def _unsettled(comps: list[dict]) -> list[dict]:
    """The in-CI lint, type and test checks the audit could not tell, a lint or type check first."""
    return sorted([k for c in comps for k in c["checks"] if k["id"] in CORE_IN_CI and k["result"] == "unknown"
                   and not k["observed"]], key=lambda k: k["id"] == "l3.verify_in_ci")


def _settle_line(comps: list[dict]) -> str:
    """The first line of Could not tell (it was the headline's "First, settle N checks"): how many
    lint, type or test checks wait on CI the audit could not read, and on what. None
    when every one is a test step. Checks that all wait on the same unread
    commands are one question, named once as such."""
    ordered = _unsettled(comps)
    if not any(k["id"] != "l3.verify_in_ci" for k in ordered):
        return ""
    core = len(ordered)
    what = next(filter(None, map(_unread_named, ordered)), None)
    every = [_unread_all(k) for k in ordered]
    shared = [w for w in every[0] if all(w in e for e in every[1:])]
    lead = ": " if core == 1 else ", all on " if shared else ", such as "
    what = lead + (shared[0] if shared else what) if what else ""
    return f"Settle first: {core} lint, type or test check{'s' * (core != 1)} the audit could not read{what}."


UNREAD_NAMED = re.compile(r"([\w.-]+\.ya?ml): (?:`([^`]+)`|([^`),;]+))")  # (main.yml: `npx ava`), (test.yml: make vet)


def _unread_all(k: dict) -> list[str]:
    """Every CI command an unknown check's detail names as unread, as _unread_named shows one."""
    return [f"`{(m[2] or m[3]).strip()}` in {m[1]}" for m in UNREAD_NAMED.finditer(_plain(k.get("detail")))]


def _unread_named(k: dict) -> str | None:
    """What an unknown check could not read, as its detail names it: the first CI command (`make vet` in test.yml),
    else the config file it starts with (eslint.config.mjs)."""
    detail = _plain(k.get("detail"))
    if m := UNREAD_NAMED.search(detail):
        return f"`{(m[2] or m[3]).strip()}` in {m[1]}"
    if m := re.match(r"([\w./-]+\.\w+) ", detail):
        return f"`{m[1]}`"
    return f"`{m[1]}`" if (m := re.search(r"`([^`]{1,80})`", detail)) else None  # CI runs `pnpm turbo ...`


EXPRESSION = re.compile(r"\$\{\{.*?\}\}")  # a GitHub Actions expression, which reads as noise in a reason
MORE_UNREAD = re.compile(r"; and (\d+) more\)")  # the tail of opaque_reason's list of unread CI commands


# every quoted span, paired left to right: _cut shortens one of many lines or over 100 characters (matching
# only long spans paired a closing backquote with the next opening one and cut prose mid-word)
LONG_SPAN = re.compile(r"`([^`]*)`")
UNREAD_SCRIPT = re.compile(r"CI runs (\S+) \(([\w.-]+): (.*)\), which the audit cannot read \(([^()]*)\)", re.DOTALL)


def _cut(span: re.Match) -> str:
    if len(span[1]) <= 100 and "\n" not in span[1]:
        return span[0]
    first = span[1].strip().split("\n", 1)[0].rstrip()
    return f"`{first[:100].rstrip()} ...`" if first != span[1] or len(first) > 100 else span[0]


def _plain(text: str | None) -> str:
    """A reason as the report shows it: GitHub expressions as `<expression>`, a cut list of unread CI commands
    pointing at the full list in audit.json, and each quoted command cut to one line of at most 100 characters
    (a 40-line `docker run` was once pasted into every unknown check)."""
    return LONG_SPAN.sub(_cut, MORE_UNREAD.sub(r"; and \1 more, all under unread_ci in .slop-dr/audit.json)",
                                               EXPRESSION.sub("<expression>", text or "")))


def _one_per_script(reasons: list[str]) -> list[str]:
    """Not one reason per workflow, which named one unreadable script up to seven times per check: one reason
    per script, command and cause, naming the first workflow and then the others that run it."""
    merged: dict[tuple, list[str]] = {}
    for r in reasons:
        m = UNREAD_SCRIPT.fullmatch(r)
        merged.setdefault((m[1], m[3], m[4]) if m else (r,), []).append(m[2] if m else "")
    return [key[0] if len(key) == 1 else
            f"CI runs {key[0]} ({wfs[0]}: {key[1]}" + (f"; also in {', '.join(wfs[1:])}" if wfs[1:] else "")
            + f"), which the audit cannot read ({key[2]})" for key, wfs in merged.items()]


def _top_gaps(gaps: list[dict], limit: int = 10, headline: str = "") -> list[str]:
    """The first `limit` gaps, one line per check and remedy naming every component it fails for (in gap order);
    the detail is kept when the components share it, unless the headline's next steps already show all of it."""
    grouped: dict[tuple, list[dict]] = {}
    for g in gaps:
        grouped.setdefault((g["id"], g["remedy"]), []).append(g)
    lines = []
    for i, ((cid, remedy), same) in enumerate(list(grouped.items())[:limit], 1):
        names = ", ".join(f"**{g['component']}**" for g in same)
        details = {g["detail"] for g in same}
        detail = _plain(details.pop()) if len(details) == 1 else ""
        detail = "" if detail and " ".join(detail.split()) in headline else detail
        lines.append(f"{i}. {names} `{cid}`: {remedy}" + (f" ({detail})" if detail else ""))
    return lines


def _could_not_tell(same: dict[str, list[tuple[str, str]]]) -> list[str]:
    """The lines of "Could not tell": one per reason, naming each (component, check) waiting on it. The
    rule checks' reasons differ only in what the rule would be (a
    banned-API list, an import boundary, project-specific rules), so those unknown for the same components fold
    into one line that names the components once, then the checks."""
    def template(reason: str, pairs: list[tuple[str, str]]) -> tuple | None:
        ids = {cid for _, cid in pairs}
        cid = pairs[0][1]
        if len(ids) != 1 or cid not in RULE_CHECKS or reason.count(RULE_CHECKS[cid]) != 1:
            return None
        return tuple(name for name, _ in pairs), reason.replace(RULE_CHECKS[cid], "{}")
    groups: dict[tuple, list[str]] = {}
    for reason, pairs in same.items():
        if (key := template(reason, pairs)) is not None:
            groups.setdefault(key, []).append(pairs[0][1])
    out, done = [], set()
    for reason, pairs in same.items():
        key = template(reason, pairs)
        ids = groups.get(key, [])
        if key in done:
            continue
        if len(ids) > 1:
            done.add(key)
            whats = [RULE_CHECKS[cid] for cid in ids]
            out.append("- " + ", ".join(f"**{name}**" for name in key[0]) + " " + ", ".join(f"`{cid}`" for cid in ids)
                       + ": " + key[1].replace("{}", ", ".join(whats[:-1]) + " or " + whats[-1]))
        else:
            out.append("- " + ", ".join(f"**{name}** `{cid}`" for name, cid in pairs) + f": {reason}")
    return out


def _markdown(result: dict, judgement: str, adopting: list[str] | None = None, full: bool = False) -> str:
    if not full:  # a bare suppression count names no action; audit.json and --full keep it
        result = {**result, "findings": [f for f in result.get("findings", []) if not f.get("bare")]}
    out = _headline(result, adopting) + [""]
    # The default report is the headline, findings, warnings, could not tell and top gaps;
    # the level table, adoption steps, review-process checks and metrics fold into one closing line. audit.json keeps
    # everything, and --full shows it
    fold = not full
    if result.get("findings"):
        shown, prose = result["findings"], [f for f in result["findings"] if f["kind"] == "prose_rule"]
        if not full and len(prose) > PROSE_SHOWN:  # a long instruction file: the first ones, and the count
            keep = {id(f) for f in prose[:PROSE_SHOWN]}
            shown = [f for f in shown if f["kind"] != "prose_rule" or id(f) in keep]
        # a text that already ends with its citation is not cited twice
        out += ["## Findings", ""] + [f"- {_plain(f['text'])}" + ("" if _plain(f["text"]).endswith(
            f"({f['evidence']})") else f" ({f['evidence']})") for f in shown] + (
            [(f"- {len(prose) - PROSE_SHOWN} more prose rules a check could enforce, {len(prose)} in all: "
              f"`slopdr audit --full` lists every one")] if len(shown) < len(result["findings"]) else []) + [""]
    if result.get("enforced"):  # the repo's own guardrails the audit saw (findings._enforced_here)
        out += ["## Already enforced here", ""] + [f"- {e['text']} ({e['evidence']})" for e in result["enforced"]] + [""]
    shown, adopting_gaps = _split(result)
    tier = [] if result.get("config_committed", True) else [r for r in result["review_process"] if r["id"] in ADOPTION]
    if result["warnings"]:
        out += ["## Warnings", ""] + [f"- {w}" for w in result["warnings"]] + [""]
    if full:
        out += ["## Guardrails", "",
               "| Component | Stack | Layer 1 | Layer 2 | Layer 3 |", "|---|---|---|---|---|"]
        for c in result["components"]:
            cells = " | ".join(_layer_cell(c, n) for n in ("1", "2", "3"))
            out.append(f"| {c['name']} | {c['stack']} | {cells} |")
        out += ["", GUARDRAILS_NOTE]
        blocks = []
        for c in result["components"]:
            for n in ("1", "2", "3"):
                if c["levels"][n] not in (None, 3):
                    scored = [k for k in c["checks"] if str(k["layer"]) == n and not k["observed"]]
                    failing = [k for k in scored if k["result"] == "fail"]
                    if not failing:  # only checks the audit could not tell hold this level
                        continue
                    rung = min(k["rung"] for k in failing)
                    ids = ", ".join(sorted(k["id"] for k in failing if k["rung"] == rung))
                    # fixing the lowest failing rung reaches that rung (rungs below it pass or have no applicable check),
                    # unless a check the audit could not tell sits below it
                    held = min((k["rung"] for k in scored if k["result"] == "unknown"), default=None)
                    blocks.append((c["name"], f"layer 3: {ids} ({TESTS_CELL['fail']})" if n == "3" and _tests_only(c)
                                   else f"layer {n}: {ids} (the level stays at {c['levels'][n]} until the "
                                   f"checks under {COULD_NOT_TELL} are settled)" if held is not None and held <= rung
                                   else f"layer {n} -> level {rung}: {ids}"))
        proposed = [f"- {c['name']} (proposed kind {p['kind']}, not scored until the kind is set): `{p['id']}` fails: "
                    f"{_plain(p['detail'])}. {p['remedy']}"
                    + (f" ({p['more']} more {p['kind']} check{'s' * (p['more'] != 1)} fail after it)" if p["more"] else "")
                    for c in result["components"] for p in c.get("proposed", [])]
        if blocks or proposed:
            # grouped by check, as Top gaps is: one line names every component the same step applies to
            grouped: dict[str, list[str]] = {}
            for name, step in blocks:
                grouped.setdefault(step, []).append(name)
            out += ["", "## Next steps", ""] + [f"- {', '.join(names)} {step}" for step, names in grouped.items()]
            out += proposed
    # one line per reason: the checks waiting on the same unread commands are named together
    same: dict[str, list[tuple[str, str]]] = {}
    # The in-CI checks waiting on another CI system fold into one line
    foreign = set(_foreign_waits(result))
    for c in result["components"]:
        for k in c["checks"]:
            if k["result"] == "unknown" and not k["observed"] and (c["name"], k["id"]) not in foreign:
                same.setdefault(f"{_plain(k['detail'])}. {k['remedy']}", []).append((c["name"], k["id"]))
    unknown = _could_not_tell(same)
    if foreign:
        names = list(dict.fromkeys(name for name, _ in sorted(foreign)))
        unknown.insert(0, f"- {len(foreign)} in-CI check{'s' * (len(foreign) != 1)} of " + ", ".join(
            f"**{n}**" for n in names) + f": {result['other_ci']}, and it may run them. " + OTHER_CI_REMEDY.format(
            "linter, type checker, boundary check or tests"))
    if unknown:
        settle = _settle_line(result["components"])
        out += ["", f"## {COULD_NOT_TELL}", ""] + ([settle, ""] if settle else []) + unknown + ["", COULD_NOT_TELL_NOTE]
    if result.get("declared"):
        out += ["", f"## {DECLARED}", ""]
        for d in result["declared"]:
            status = {"applied": f"{d['result']} (declared)",
                      "stale": f"declared {d['result']}, stale ({d.get('why')}), so still unknown",
                      # a declaration the computed result contradicts is a disagreement, not a settled question
                      "not needed": f"declared {d['result']}, no longer needed: the audit now computes "
                                    f"{d.get('computed')}; remove the declaration" if d.get("computed") == d["result"]
                      else f"declared {d['result']}, but the audit computes {d.get('computed')}, and a computed "
                           f"result wins: if the reading behind the declaration is right, the check is wrong here "
                           f"(say so in an issue); else remove the declaration"}[d["status"]]
            out.append(f"- **{d['component']}** `{d['id']}`: {status}. Evidence: {d['evidence']} "
                       f"(by {d['by']}, {d['date']})")
        out += ["", DECLARED_NOTE]
    out += hunt.not_shown(result) + hunt.lead_not_shown(result, _ranked(result))
    out += hunt.aside_lines(result)  # the hunt, the lead, prose rules set aside

    def observed_line(label: str, k: dict) -> str:
        return (f"- {label}`{k['id']}` (observed): {k['result']}" + (f": {k['detail']}" if k["detail"] else "")
                + (f". {k['remedy']}" if k["remedy"] else ""))
    review = ([observed_line("", r) for r in result["review_process"] if r not in tier]
              + [observed_line(f"**{c['name']}** ", k) for c in result["components"] for k in c["checks"] if k["observed"]])
    solo = findings.no_prs(result)
    if solo:  # no pull requests, so no template, CODEOWNERS or review step to check
        review = [observed_line(f"**{c['name']}** ", k) for c in result["components"] for k in c["checks"]
                  if k["observed"]]
    if not fold:
        out += ["", "## Review process (observed)", ""] + ([f"{SOLO_LINE.format(solo)}", ""] if solo else []) + review \
            + ["", OBSERVED_NOTE]
    ch = result["changes"] if full else None
    if ch:
        out += ["", "## Since the last audit", ""]
        out += [f"Compared with the audit at {ch['since'][:7]}.", ""] if ch["since"] else []
        out += [f"- new component: {name}" for name in ch["added"]]
        out += [f"- removed component: {name}" for name in ch["removed"]]
        # an honest kind's tests-only layer 3 reads as whether the tests run in CI, as in the Guardrails table
        tests = {c["name"]: _tests_only(c) for c in result["components"]}
        out += [f"- {c['component']} layer {c['layer']}: {_side(c['before'])} -> "
                + (TESTS_CELL[tests[c['component']]] if str(c["layer"]) == "3" and tests.get(c["component"])
                   else _side(c["after"]))
                for c in ch["cells"]]
        out += [f"- now passing: {k['component']} {k['id']}" for k in ch["now_passing"]]
        out += [f"- now failing: {k['component']} {k['id']}" for k in ch["now_failing"]]
        out += [f"- now applicable ({k['result']}): {k['component']} {k['id']}" for k in ch.get("now_applicable", [])]
        out += [f"- observed: {k['component'] + ' ' if k['component'] else ''}{k['id']} {k['before']} -> {k['after']}"
                for k in ch["observed"]]
    exercised = []
    for c in result["components"]:
        r = c["reachable"]
        if r is not None:
            cannot = sum(r["unreachable"].values())
            ranked = sorted(r["unreachable"].items(), key=lambda kv: (-kv[1], kv[0]))
            exercised.append(
                f"- {c['name']}: " + (f"all {r['entries']} mapped behaviours can be exercised in the standard setup"
                                      if not cannot else
                                      f"{r['entries'] - cannot} of {r['entries']} mapped behaviours can be exercised "
                                      f"in the standard setup; {cannot} cannot ("
                                      + ", ".join(f"{n} {code}" for code, n in ranked) + ")"))
    if exercised and full:
        out += ["", "## What can be exercised", ""] + exercised
    if result["unsupported"] and full:
        out += ["", "## Code outside its component's stack", ""]
        for u in result["unsupported"]:
            label = f"{u['component']} ({u['stack']})" if u["component"] is not None else "unowned files"
            out.append(f"- {label}: " + ", ".join(f"{n} {ext}" for ext, n in u["counts"].items()))
        out += ["", UNSUPPORTED_NOTE]
    out += ["", "## Top gaps", ""]
    # A gap a finding stands for is said once, under Findings
    covered = _covered(result)
    left = [g for g in shown if (g["component"], g["id"]) not in covered]
    out += _top_gaps(left, headline=" ".join(" ".join(out[:out.index("")]).split())) or (
        [COVERED_GAPS] if shown else [f"No gaps listed; {_hidden_rules(result)}."]
        if _hidden_rules(result) else ["No gaps found."])
    tier = [r for r in tier if r["result"] == "fail"]
    numbered = _top_gaps(adopting_gaps, limit=len(adopting_gaps))
    if (adopting_gaps or tier) and not fold:
        out += ["", f"## {ADOPTING}", ""] + numbered
        out += [f"{i}. " + observed_line("", r)[2:] for i, r in enumerate(tier, len(numbered) + 1)]
        out += ["", ADOPTING_NOTE]
    m = result["metrics"]
    shallow = m.get("shallow_commits")
    window = (f"shallow clone: {shallow} commit{'s' * (shallow != 1)} read" if shallow is not None
              else f"last {m['revert_window']}")
    out += [] if fold else ["", "## Metrics", "", f"- Suppression comments: {m['suppressions']}",
            f"- Prose instruction lines: {m['prose_instruction_lines']}",
            f"- Ledger entries: {m['ledger_entries']}",
            f"- Ledger share at rung 1 to 3: {_fmt(m['ledger_rung_1_3_share'])}",
            f"- Revert rate ({window}{'' if shallow is not None else ' commits'}): {_fmt(m['revert_rate'])}",
            f"- Verified commits ({window}): {m['verified_commits']['proven']} of "
            f"{m['verified_commits']['commits']} carry proven evidence for their own tree "
            f"({m['verified_commits']['stamped']} stamped; merge commits skipped)",
            "- Reverts answered by a ledger entry ({}): {answered} of {reverts}".format(
                window, **m["reverts_answered"])]
    if judgement or full:
        out += ["", "## Judgement findings", ""]
        out += [judgement, "", JUDGEMENT_NOTE] if judgement else [JUDGEMENT]
    if not result["config_reviewed"]:
        out += ["", "## Config not reviewed", "",
                "Review the component names, their kinds, their paths, and the `sensitive` flag, "
                f"then set `\"reviewed\": true` in `{config.CONFIG_PATH}`."]
    if fold:
        # a missing or partial CODEOWNERS is worth a line of its own, folded or not (the rest of review is --full)
        owners = next((r for r in result["review_process"] if r["id"] == "review.codeowners"), None)
        if owners and owners["result"] == "fail" and not solo:
            out += ["", f"CODEOWNERS (`review.codeowners`, observed): {owners['detail']}."]
        steps = len(numbered) + len(tier)
        checks = sum("(observed): na" not in line for line in review)  # a check that does not apply is no step
        hidden = ["the Guardrails table and its next steps"] + [f"{steps} adoption step{'s' * (steps != 1)}"] * bool(
            steps) + [f"{checks} review-process check{'s' * (checks != 1)}"] * bool(checks)
        out += ["", f"Not shown: {', '.join(hidden)} and the metrics (see audit.json, or --full)."]
        out += [SOLO_LINE.format(solo)] if solo else []
    # a section left out leaves two blank lines in a row
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out) + "\n")


def _levels_text(components: list[dict]) -> str:
    """The committed scorecard the tier reads from the base; kept out of IGNORED, written only when it changes."""
    return json.dumps({"version": 1, "components": {c["name"]: {"levels": c["levels"], "progress": c["progress"]}
                                                    for c in components}}, sort_keys=True, indent=2) + "\n"


def _gitignore_text(repo: Path) -> str:
    path = repo / ".slop-dr/.gitignore"
    lines = path.read_text().splitlines() if path.exists() else []
    missing = [e for e in IGNORED if e not in lines]
    return "".join(f"{line}\n" for line in lines + missing) if missing else path.read_text()


ONLY_SYMLINKS = "the component holds no files of its own (only symlinks)"
# `*.test-d.ts` (tsd, vitest) and a test file named for types: `types.test.tsx`, `middlewareTypes.test.tsx`
# `types` must start the name or a word in it: `prototype.test.ts` is a runtime test, not a type test
TYPE_TEST_FILE = re.compile(r"\.(?i:test-d)\.[cm]?[jt]sx?$|(?:(?:^|[/._-])(?i:types?)|(?<=[a-z])Types?)\.(?i:test)\.[cm]?[jt]sx?$")
TYPE_TEST_DIRS = ("dts-test", "type-tests", "types-tests", "test/types", "tests/types")
RUNTIME_TEST = re.compile(r"(?<![\w$.])(describe|it|test)(\.\w+)*\s*\(")
TYPE_ASSERTION = re.compile(r"\b(expectTypeOf|assertType|expectType|expectError)\b")
# Test data: inputs a test reads, not code the team writes (a tests/data, jest's __fixtures__, Go's testdata)
TEST_DATA_DIRS = ("__fixtures__", "testdata", "test/data", "tests/data", "test/fixtures", "tests/fixtures")


def _in_dirs(path: str, dirs: tuple[str, ...]) -> bool:
    d = "/" + posixpath.dirname(path) + "/"
    return any(f"/{x}/" in d for x in dirs)


def type_test(path: str, text: str) -> bool:
    """A type test, whose `@ts-expect-error` lines are its assertions, not suppressions: a tsd/vitest `*.test-d.ts`,
    a test file named for types, a file in a type-test folder (`dts-test/`, `type-tests/`, `tests/types/`), or a
    test file (its `text`) that asserts types and runs no test."""
    # ponytail: "runs no test" is a name match on describe/it/test calls; a runtime test without them still counts
    return bool(TYPE_TEST_FILE.search(path)) or _in_dirs(path, TYPE_TEST_DIRS) or (
        # a test file in a `type` or `types` folder: test/type/*.ts, `__tests__/types/`
        bool(JS_TEST_FILE.search(path)) and bool({"type", "types"} & set(path.split("/")[:-1]))) or (
        bool(JS_TEST_FILE.search(path)) and bool(TYPE_ASSERTION.search(text)) and not RUNTIME_TEST.search(text))


def in_string(line: str, at: int) -> bool:
    """Position `at` of a source line is inside a string literal ('', "", ``), read left to right; a comment
    (`#`, `//`, `/*`) that starts first ends the reading: what follows is a comment, no string."""
    # ponytail: one line only; a match inside a multi-line string or docstring still counts
    quote, i = None, 0
    while i < at:
        c = line[i]
        if quote:
            if c == "\\":
                i += 1
            elif c == quote:
                quote = None
        elif c in "'\"`":
            quote = c
        elif c == "#" or line.startswith(("//", "/*"), i):
            return False
        i += 1
    return quote is not None


def counted(repo: Path, hits: list[dict], patterns: list[dict]) -> list[dict]:
    """The suppression hits that are suppressions: not in a type test, not in test data, not inside a string, not in
    a proc macro's output (`quote!`), which is code the crate emits for its users."""
    regex = {p["name"]: re.compile(p["regex"]) for p in patterns}
    texts: dict[str, list[str]] = {}
    generated: dict[str, set[int]] = {}
    out = []
    for s in hits:
        if _in_dirs(s["path"], TEST_DATA_DIRS):
            continue
        if s["path"] not in texts:
            text = (repo / s["path"]).read_text(encoding="utf-8", errors="replace")
            texts[s["path"]] = [] if type_test(s["path"], text) else text.splitlines()
            generated[s["path"]] = quoted_lines(text) if s["path"].endswith(".rs") else set()
        lines = texts[s["path"]]
        line = lines[s["line"] - 1] if s["line"] <= len(lines) and s["line"] not in generated[s["path"]] else None
        if line is not None and not all(in_string(line, m.start()) for m in regex[s["rule"]].finditer(line)) and not (
                s["rule"] in TS_DIRECTIVES and JS_TEST_FILE.search(s["path"]) and _asserts_type(lines, s["line"])):
            out.append(s)
    return out


TS_DIRECTIVES = ("ts-expect-error", "ts-ignore")
QUOTE = re.compile(r"\bquote(?:_spanned)?!\s*([({\[])")
CLOSE = {"(": ")", "{": "}", "[": "]"}


def quoted_lines(text: str) -> set[int]:
    """The 1-based lines inside a `quote!` / `quote_spanned!` body: tokens a proc macro emits, not the crate's code.
    ponytail: brackets counted without reading strings or comments; a stray bracket in a string ends the body early"""
    out: set[int] = set()
    for m in QUOTE.finditer(text):
        opener, depth, i = m[1], 0, m.start(1)
        while i < len(text):
            depth += (text[i] == opener) - (text[i] == CLOSE[opener])
            if depth == 0:
                break
            i += 1
        out.update(range(text.count("\n", 0, m.start(1)) + 1, text.count("\n", 0, i) + 2))
    return out


def _asserts_type(lines: list[str], at: int) -> bool:
    """The statement after the directive on line `at` (1-based), past blank and comment lines, asserts a type
    (`expectTypeOf`, `assertType`): in a runtime test, that directive is the type test's assertion."""
    nxt = next((t for t in (x.strip() for x in lines[at:]) if t and not t.startswith(("//", "/*", "*"))), "")
    return bool(TYPE_ASSERTION.search(nxt))


def _go_untested(owned: list[str]) -> bool:
    """The component's code is Go (shell scripts aside) and no file is a _test.go: no
    suite for CI to run, whatever CI the audit cannot read."""
    code = [f for f in owned if _lang(f)]
    return any(f.endswith(".go") for f in code) and all(_lang(f) in ("go", "shell") for f in code) and not any(
        f.endswith("_test.go") for f in code)


GO_TEST_FUNC = re.compile(r"^func (?:Test|Fuzz)\w*\(\w+ \*testing\.[TF]\) \{\n((?:[ \t]*(?://.*)?\n)*)[ \t]*(.*)",
                          re.MULTILINE)
PY_TEST_FUNC = re.compile(r"((?:^[ \t]*@.*\n)*)^[ \t]*(?:async )?def test\w*\(.*\n(?:[ \t]*(?:#.*)?\n)*[ \t]*(.*)", re.MULTILINE)
ALWAYS_SKIP = re.compile(r"\w+\.Skip(?:f|Now)?\(|pytest\.skip\(|self\.skipTest\(")
SKIP_MARK = re.compile(r"@(?:pytest\.mark\.skip|unittest\.skip)\b(?![A-Za-z])")


def _skip_only(repo: Path, owned: list[str]) -> bool:
    """Every test of the component's Go or Python test files skips on every run (its first statement is `t.Skip(`,
    `pytest.skip(`, or a plain skip mark): its tests never fail, so they gate nothing. False when it has none."""
    # ponytail: Go and Python test functions, first statement or own decorator; a class-level or module-level skip
    # mark and JavaScript's it.skip are not read
    from slopdr.findings import test_file  # lazy: findings imports this module
    seen = False
    for f in owned:
        if f.endswith("_test.go"):
            heads = [m[2] for m in GO_TEST_FUNC.finditer(_head_text(repo / f, None))]
            if any(not ALWAYS_SKIP.match(h) for h in heads):
                return False
        elif f.endswith(".py") and test_file(f):
            heads = list(PY_TEST_FUNC.finditer(_head_text(repo / f, None)))
            if any(not ALWAYS_SKIP.match(m[2]) and not SKIP_MARK.search(m[1]) for m in heads):
                return False
        else:
            continue
        seen |= bool(heads)
    return seen


def _named_by(comp: dict, owned: list[str], commands: list[str]) -> bool:
    """A command's word names the component's folder (or a path under it) or one of its scripts by file name."""
    roots = {r for r in component_roots(comp) if r not in (".", "")}
    scripts = {posixpath.basename(f) for f in owned if _lang(f)}
    for cmd in commands:
        for w in words_of(cmd):
            p = posixpath.normpath(w) if w and "$" not in w else ""
            if p in roots or any(p.startswith(r + "/") for r in roots) or posixpath.basename(p) in scripts:
                return True
    return False


def _script_untested(repo: Path, files: list[str], comp: dict, owned: list[str]) -> bool:
    """No file a test runner reads, its code (if any) is shell, and no file is a
    test: none in a test folder or named as one, no `<x>_test.sh` beside its own `<x>.sh` (the one test form the
    in-CI check reads for such a component). Nor does a test file elsewhere name one of its scripts or its folder
    (Go tests that run the plugin hooks' scripts). No suite for CI to run, whatever CI the audit cannot read."""
    from slopdr.findings import test_file  # lazy: findings imports this module
    have = set(owned)
    if not owned or any(f.endswith(RUNNER_EXTS) or _lang(f) not in (None, "shell") for f in owned) or any(
            test_file(f) or f.endswith(".bats") or (m := SHELL_TEST.fullmatch(f)) and f"{m[1]}.{m[2]}" in have
            for f in owned):
        return False
    names = {posixpath.basename(f) for f in owned if _lang(f)} | {
        f"{r}/" for r in component_roots(comp) if r not in (".", "")}
    # ponytail: a plain text search of every test file for those names; a common name (install.sh) leaves it as before
    return not any(n in text for f in files if f not in have and (test_file(f) or f.endswith(("_test.go", ".bats"))
                                                                  or SHELL_TEST.fullmatch(posixpath.basename(f)))
                   for text in [_head_text(repo / f, None)] for n in names)


def _rust_untested(repo: Path, owned: list[str]) -> bool:
    """The component's code is Rust (shell scripts aside) and none of it is a test: no file under a tests/ folder,
    no test attribute or property-test macro, no doctest. Benches count as tests:
    `cargo test --benches` or `--all-targets` runs them once (clap_bench)."""
    code = [f for f in owned if _lang(f)]
    rs = [f for f in code if f.endswith(".rs")]
    return bool(rs) and all(_lang(f) in ("rust", "shell") for f in code) and not any(
        {"tests", "benches"} & set(f.split("/")[:-1]) or RUST_TEST.search(text := _head_text(repo / f, None))
        or _doctest(text) for f in rs)


BINDING_DEPS = ("napi", "napi-derive", "pyo3", "wasm-bindgen")
BUILD_SCRIPT_EXTS = (".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".json", ".py")  # where a host names its cdylib
BINDING_HOST = "a binding crate ({crate}) whose host package {host} has tests of its own, which may call it"


def _binding_host(repo: Path, files: list[str], owned: list[str]) -> str | None:
    """For a binding crate (a napi, napi-derive, pyo3 or wasm-bindgen dependency, or crate-type cdylib) the folder
    of its host package (the nearest package.json or pyproject.toml at or above the crate) when that package has
    test files: those tests may call the binding (a packages/cli vitest over its napi crate), or None.
    A cdylib with none of those crates has no generated glue, so it is the host's binding only
    when a script or manifest of the host (JavaScript, TypeScript, JSON or Python, outside the crate) names the crate
    by its package name (also with `_` for `-`): forge's platforms.mjs builds forge-library for its tests; a
    repo-root manifest whose files never name a wasm editor extension does not call it."""
    from slopdr.findings import test_file  # lazy: findings imports this module
    crate = next((d for f in owned if f.endswith(".rs") for d in ancestors(posixpath.dirname(f) or ".")
                  if in_dir(d, "Cargo.toml") in files), None)
    if crate is None:
        return None
    toml = _toml(repo / in_dir(crate, "Cargo.toml"))
    deps = {k for t in ("dependencies", "dev-dependencies") for k in (toml.get(t) or {})}
    glue = bool(deps & set(BINDING_DEPS))
    if not (glue or "cdylib" in ((toml.get("lib") or {}).get("crate-type") or [])):
        return None
    host = next((d for d in ancestors(crate) if in_dir(d, "package.json") in files
                 or in_dir(d, "pyproject.toml") in files), None)
    under = (lambda f: True) if host == "." else (lambda f: f.startswith(host + "/"))
    name = (toml.get("package") or {}).get("name")
    names = {n for n in (name, name.replace("-", "_")) if n} if isinstance(name, str) else set()
    if host is None or not glue and not any(
            under(f) and not f.startswith(crate + "/") and f.endswith(BUILD_SCRIPT_EXTS)
            and any(n in _head_text(repo / f, None) for n in names) for f in files):
        return None
    return host if any(under(f) and test_file(f) for f in files if not f.endswith(".rs")) else None


def _only_symlinks(repo: Path, comp: dict, owned: list[str], globs: list[str]) -> bool:
    """The component holds no source file of its own, only symlinks: a packaging folder whose code is a link to
    another component's folder. Its owned files have no symlinks in them already."""
    # ponytail: setup.py is the package's build script, not its code; a real package of setup.py alone is rare
    if any(fnmatch.fnmatchcase(b, g) for f in owned if (b := posixpath.basename(f)) != "setup.py" for g in globs):
        return False
    # git lists a symlink to a directory as one entry, which list_files drops (it is no file): look on disk
    for root in component_roots(comp):
        for d, dirs, names in os.walk(repo / root):
            if any((Path(d) / n).is_symlink() and config.path_matches((Path(d) / n).relative_to(repo).as_posix(),
                                                                       comp["paths"]) for n in dirs + names):
                return True
    return False


RULE_TEST_PASS = "a test CI runs with the suite parses this component's source and fails on a finding ({})"
BOUNDARY_TEST_PASS = "a test CI runs with the suite asserts this component's imports ({})"
BOUNDARY_TEST_CI = "the import-boundary test runs in CI with the test suite ({})"


def _credit_rule_tests(repo: Path, comp: dict, owned: list[str], checks: list[Check]) -> list[Check]:
    """Where CI runs the component's tests (`l3.verify_in_ci` passes), a test that parses its source and
    fails on a finding (findings.rule_tests) passes a failing `l2.custom_rules_present`, and one that asserts its
    imports passes a failing `l1.boundaries_declared` (and `l1.boundaries_in_ci`, not applicable for want of a
    boundary, with it). Python and Go; TypeScript's import-rule tests already count in its stack."""
    got = {c.id: c for c in checks}
    verify = got.get("l3.verify_in_ci")
    if comp["stack"] not in ("python", "go") or verify is None or verify.result != "pass":
        return checks
    custom, imports = findings.rule_tests(repo, owned, comp["stack"])
    if custom is None:
        return checks
    out = []
    for c in checks:
        if c.id == "l2.custom_rules_present" and c.result == "fail":
            c = replace(c, result="pass", remedy="", detail=RULE_TEST_PASS.format(custom))
        elif imports and c.id == "l1.boundaries_declared" and c.result == "fail":
            c = replace(c, result="pass", remedy="", detail=BOUNDARY_TEST_PASS.format(imports))
        elif imports and c.id == "l1.boundaries_in_ci" and c.result == "na" and got.get(
                "l1.boundaries_declared", c).result == "fail":
            c = replace(c, result="pass", remedy="", detail=BOUNDARY_TEST_CI.format(imports))
        out.append(c)
    return out


OWN_SCRIPT_PASS = "the repo's own boundary check, which CI runs, covers this component ({})"


def _credit_own_scripts(repo: Path, comp: dict, comps: list[dict], checks: list[Check],
                        scripts: list[str]) -> list[Check]:
    """A repo's own CI boundary script is a declared boundary: a boundary check script a
    gating CI command runs passes a failing `l1.boundaries_declared`, and `l1.boundaries_in_ci` with it, for each
    component whose folder the script names, when it names two or more (a boundary lies between two; a script that
    checks import spelling, or one package's imports, names fewer: a `check-esm-imports`). The audit read
    that the script exists, runs and names the folders, not which imports it forbids."""
    def named(c: dict, text: str) -> bool:
        # the folder as a path or a quoted name ('web', "apps/web", packages/web/): a bare word (docs, root) is prose
        return any(r != "." and re.search(rf"""['"`/]{re.escape(posixpath.basename(r))}['"`/]""", text)
                   for r in findings.component_roots(c))
    for path in scripts:
        text = findings._read(repo, path)
        if named(comp, text) and sum(named(c, text) for c in comps) >= 2:
            return [replace(c, result="pass", remedy="", detail=OWN_SCRIPT_PASS.format(path))
                    if c.id == "l1.boundaries_declared" and c.result == "fail"
                    or c.id == "l1.boundaries_in_ci" and c.result in ("na", "fail") and any(
                        k.id == "l1.boundaries_declared" and k.result == "fail" for k in checks) else c for c in checks]
    return checks


def _sizes(files: list[str], comps: list[dict]) -> dict[str, int]:
    """The files each component's paths match. Files (797 components times 38,000 files is too slow per file)
    under each folder are counted once, and a component of literal, unnested `<dir>/**` globs is sized by lookup."""
    under: dict[str, int] = {}
    for f in files:
        i = f.find("/")
        while i != -1:
            under[f[:i]] = under.get(f[:i], 0) + 1
            i = f.find("/", i + 1)
    out = {}
    for comp in comps:
        folders = [g[:-3] for g in comp["paths"] if g.endswith("/**") and not config._wild(g[:-3])]
        if len(folders) == len(comp["paths"]) == len(set(folders)) and not any(
                a.startswith(b + "/") for a in folders for b in folders):
            out[comp["name"]] = sum(under.get(d, 0) for d in folders)
        else:
            out[comp["name"]] = sum(config.path_matches(f, comp["paths"]) for f in files)
    return out


# a config drafted beside the baselines or ledger of an earlier adoption: the old config was likely deleted
REDRAFTED = (f"No {config.CONFIG_PATH} was found, so a new one was drafted, but .slop-dr/ holds the baselines or "
             f"ledger of an earlier adoption: if the config was deleted by mistake, restore it from git "
             f"(git checkout -- {config.CONFIG_PATH}).")
REDRAFTED_HEAD = (f"No {config.CONFIG_PATH}, so this one is a new draft, though .slop-dr/ holds an earlier adoption's "
                  f"baselines or ledger: restore the config from git if it was deleted.")


def run_audit(repo: Path, write: bool = True, full: bool = False) -> dict:
    """Audit the repo and write the config draft (when there is none), the reports, levels.json, and
    .slop-dr/.gitignore. With write=False nothing is written: a missing config is drafted in memory."""
    repo = Path(repo)
    adapters = load_adapters()
    comp_adapters = load_component_adapters()
    kinds = [k for k in config.KINDS if k in comp_adapters]
    files = check.list_files(repo)
    listed = set(files)  # declarations name files by this list, excludes not applied
    drafted = not (repo / config.CONFIG_PATH).exists()
    # ponytail: a dry run drafts into a scratch folder so load_config validates it as usual; a
    # config.parse(raw) split in config.py would avoid the round trip
    scratch = None if write or not drafted else tempfile.TemporaryDirectory()
    target = Path(scratch.name) if scratch else repo
    if drafted:
        config.write_config(target, draft(repo, files, adapters))
    try:
        cfg = config.load_config(target)
    finally:
        if scratch:
            scratch.cleanup()
    files = [f for f in files if not config.path_matches(f, cfg["exclude"])]
    comps = cfg["components"]

    owned: dict[str, list[str]] = {c["name"]: [] for c in comps}
    unowned = []
    owner_of = config.owner_of(comps)  # the globs read once, not per file
    for f in files:
        if f.startswith(".slop-dr/") or (repo / f).is_symlink():  # a link is another file's code, not the owner's
            continue
        owner = owner_of(f)
        (owned[owner["name"]] if owner is not None else unowned).append(f)
    register_ownership(files, owned)  # component adapters' checks read it through owned_files

    in_use = sorted({c["stack"] for c in comps} & set(adapters))
    # observed patterns (test skips, retries) are the ratchet's to report; they are not suppression comments, unless
    # the config's enforce_patterns makes the ratchet fail on them
    patterns = config.ratcheted([p for name in in_use for p in adapters[name].meta.get("suppressions", [])], cfg)
    found = check.scan_suppressions(repo, patterns, [f for f in files if not f.startswith(".slop-dr/")])
    found = counted(repo, found, patterns)
    per_comp: dict[str, dict[str, int]] = {}
    for s in found:
        owner = owner_of(s["path"])
        if owner is not None:
            rules = per_comp.setdefault(owner["name"], {})
            rules[s["rule"]] = rules.get(s["rule"], 0) + 1
    ratcheted = {rule for tool, rule in check.load_baselines(repo) if tool == check.SUPPRESSIONS_TOOL}
    reverts = gitstats.revert_stats(repo, cfg["revert_window"], comps)
    found_reverts = gitstats.reverts(repo, cfg["revert_window"])

    ledger_entries, ledger_share, ledger_components = _ledger(repo)
    check_tools = {e.get("tool") for e in cfg["checks"] if isinstance(e, dict)} if isinstance(cfg["checks"], list) else set()
    components, gaps, declared = [], [], []
    sizes = _sizes(files, comps)
    foreign = other_ci(files, repo)
    own_scripts = findings.own_boundary_scripts(repo, files)
    broken_ratchet = _ratchet_broken(repo, files, cfg["checks"])
    for comp in sorted(comps, key=lambda c: c["name"]):
        adapter = adapters.get(comp["stack"])
        ci = ci_text(repo, files, comp, owned[comp["name"]])
        runs = ci_runs(repo, files, comp, owned[comp["name"]])
        checks, facts = [], {}
        # CI the audit cannot read: another CI system's config, and in-repo scripts CI runs that it cannot read
        unread = _one_per_script(unread_scripts(repo, runs))
        blind = ([foreign] if foreign else []) + unread
        if adapter:
            facts = adapter.module.facts(repo, files, comp, owned[comp["name"]])
            # a ledger entry at rung 1 to 3 for this component is an enforced project-specific rule while the ratchet
            # runs in CI; not a suppressions count, nor a ruff, ESLint or ast-grep rule the config no longer turns on
            facts["custom_rules"] = facts["custom_rules"] or mentions(ci, [RATCHET]) and any(
                comp["name"] in names and findings.ledger_credits(repo, files, comp, e, check_tools)
                for names, e in ledger_components)
            # CI the audit cannot follow, as the stack adapter and the CI commands themselves show it
            facts["unknown_ci"] = facts.get("unknown_ci", []) + unfollowed(repo, files, runs,
                                                                           facts.get("followed_runners")) + unread
            facts["other_ci"] = foreign
            facts["opaque_ci"] = opaque_commands(
                repo, files, runs, owned[comp["name"]],
                [t for kind in facts["ci_tokens"].values() for t in kind] + list(comp.get("tools", {}).values())
                + facts.get("ci_followed", []),
                facts.get("followed_runners"), facts.get("ci_scripts", []))
            checks = standard_checks(comp, facts, ci, owned[comp["name"]], files, runs)
            if _only_symlinks(repo, comp, owned[comp["name"]], adapter.meta["source_globs"]):
                checks = [replace(c, result="na", remedy="", detail=f"not applicable: {ONLY_SYMLINKS}") for c in checks]
        note = "" if adapter else f"no adapter for stack {comp['stack']!r}; only core checks apply"
        has_rules = bool(ast_grep_rules(repo, files, owned[comp["name"]]))
        covered = broken_ratchet or any(_entry_covers(e, comp, adapters, has_rules, owned[comp["name"]])
                                        for e in (cfg["checks"] if isinstance(cfg["checks"], list) else []))
        checks += _core_checks(repo, files, comp, ci, per_comp.get(comp["name"], {}), ratcheted, note, covered)
        globs = adapter.meta["source_globs"] if adapter else ["*"]
        # An existing test suite counts as verification for a kind with no verification adapter, and for the kinds
        # whose adapters build on the repo's own tests (api, cli, data-model); a ui or agent-pipeline component is
        # verified by its adapter's contract, or by what it registers.
        # The cli adapter judges a program's own command line; a component of shell scripts only (a
        # wrapper, a cron job) is scored as an honest kind
        shell_cli = comp["kind"] == "cli" and {_lang(f) for f in owned[comp["name"]]} - {None} == {"shell"}
        kind_adapters = {k: v for k, v in comp_adapters.items() if not (shell_cli and k == "cli")}
        suite_counts = comp["kind"] not in kind_adapters or comp["kind"] in SUITE_KINDS
        suite = test_gate(runs + facts.get("ci_scripts", []), owned[comp["name"]], files)
        # A root pytest run whose testpaths leave out this component's tests reaches none: unknown
        outside = None if suite else outside_testpaths(runs + facts.get("ci_scripts", []), owned[comp["name"]], files)
        gate = suite if suite_counts else None
        layer3, reachable = _layer3_checks(repo, files, comp, ci, kind_adapters.get(comp["kind"]), globs, kinds, gate,
                                           comps)
        if suite and not suite_counts:
            # the same tests run whatever the kind: say so, so setting the kind does not read as losing them
            layer3 = [replace(c, detail=f"{c.detail}; CI does run this component's test suite ({suite}), which a "
                                        f"{comp['kind']} component's layer 3 counts only through verify.py")
                      if c.id == "l3.verify_in_ci" and c.result == "fail" else c for c in layer3]
        # closed world: CI the audit could not follow, or a command it cannot read, may run the tests (only where
        # the tests count: a kind with a verification adapter is verified by verify.py, which the audit always reads)
        blind += facts.get("unknown_ci", []) if adapter else unfollowed(repo, files, runs)
        opaque = facts["opaque_ci"] if adapter else opaque_commands(repo, files, runs, owned[comp["name"]], [])
        # A command naming only other components' paths holds no test of this one
        away = [o for o in opaque if o[2] == POINTS_AWAY]
        opaque = [o for o in opaque if o[2] != POINTS_AWAY]
        blind += [opaque_reason(opaque, "tests")] if opaque else []
        blind = list(dict.fromkeys(blind))
        # a kind whose layer 3 is its adapter's (ui) scores verify.py, not the tests; whether CI runs its test suite
        # is still a fact, read as for any other kind (a set kind must not hide tests that never run)
        # (a command built from an expression, `npm run ${{ matrix.command }}`, may run them: no claim)
        suite_in_ci = "pass" if suite else "unknown" if (outside or blind or away or any(
            "${{" in cmd for _, cmd, _ in runs)) else "fail"
        # a component with nothing to test is not failed for not testing it (JavaScript/TypeScript only: Python
        # tests often live outside the package). A _test.go file is a test file too,
        # so a Go component with a stray .js file keeps its Go tests (and its in-CI check)
        no_tests = gate is None and suite_counts and test_files(owned[comp["name"]]) is False and not any(
            f.endswith("_test.go") for f in owned[comp["name"]])
        odd = [f for f in owned[comp["name"]] if OTHER_TEST_NAME.search(f) and ASSERTS.search(
            _read_head(repo, f))] if no_tests else []
        no_tests = no_tests and not odd
        # a Rust crate with no test at all has no suite for CI to run: a fail, whatever CI the audit cannot read,
        # and even when a CI test run reaches it (a workspace-wide `cargo test` compiles it and runs nothing of it)
        untested = suite_counts and _rust_untested(repo, owned[comp["name"]])
        host = _binding_host(repo, listed, owned[comp["name"]]) if untested else None
        go_untested = gate is None and suite_counts and not untested and _go_untested(owned[comp["name"]])
        # A script or config component with no test anywhere, where no CI command names its folder or one
        # of its scripts (`./bin/selftest scripts`, a `bash www/install.sh` smoke run may be its tests), and
        # either shell code or CI it cannot read
        # (a command it reads names it only by a script: `helm lint helm/x` lints the chart, it runs no test)
        script_untested = gate is None and suite_counts and (
            blind or any(_lang(f) == "shell" for f in owned[comp["name"]])) and not _named_by(
            comp, owned[comp["name"]], [cmd for _, cmd, _ in opaque]) and not _named_by(
            {**comp, "paths": []}, owned[comp["name"]], [cmd for _, cmd, _ in [*runs, *facts.get("ci_scripts", [])]]
        ) and _script_untested(repo, listed, comp, owned[comp["name"]])
        checks += [replace(c, result="na", remedy="", detail=NO_TEST_FILES)
                   if no_tests and c.id == "l3.verify_in_ci" and c.result != "pass"
                   else replace(c, result="unknown", remedy=BLIND_VERIFY, detail=OTHER_TESTS.format(", ".join(sorted(odd)[:3]) + (" ..." if len(odd) > 3 else "")))
                   if odd and c.id == "l3.verify_in_ci" and c.result != "pass"
                   else replace(c, result="unknown", remedy=BLIND_VERIFY, detail=BINDING_HOST.format(
                       crate=comp["name"], host=host))
                   if host is not None and c.id == "l3.verify_in_ci" and c.result != "pass"
                   else replace(c, result="fail", detail=NO_RUST_TESTS, remedy=RUST_TEST_REMEDY)
                   if untested and c.id == "l3.verify_in_ci" and (c.result != "pass" or gate is not None and host is None)
                   else replace(c, result="fail", detail=NO_GO_TESTS, remedy=GO_TEST_REMEDY)
                   if go_untested and c.id == "l3.verify_in_ci" and c.result != "pass"
                   else replace(c, result="fail", detail=NO_SCRIPT_TESTS, remedy=SCRIPT_TEST_REMEDY)
                   if script_untested and c.id == "l3.verify_in_ci" and c.result != "pass"
                   else replace(c, result="unknown", detail=OUTSIDE_TESTPATHS.format(outside), remedy=BLIND_VERIFY)
                   if outside and c.id == "l3.verify_in_ci" and c.result == "fail" and suite_counts
                   else replace(c, result="unknown", detail="; ".join(blind), remedy=BLIND_VERIFY)
                   if blind and c.id == "l3.verify_in_ci" and c.result == "fail" and suite_counts
                   else replace(c, detail=f"{c.detail}: no CI step reaches this component (the commands the audit cannot "
                                          f"read, such as `{shown(away[0][1], '')}` in {away[0][0]}, "
                                          f"{AWAY_WHY[POINTS_AWAY]})")
                   if away and c.id == "l3.verify_in_ci" and c.result == "fail" and suite_counts
                   else c for c in layer3]
        if comp["kind"] != "unclassified" and comp["kind"] not in kind_adapters:
            # an honest kind with no verification adapter: its kind is set, its verify-skill checks are not scored
            # rather than failed, and its tests in CI are judged by the test gate, as for unclassified
            reason = SHELL_CLI_WHY if shell_cli else f"no verification adapter for kind '{comp['kind']}' yet"
            checks = [(replace(c, detail=HONEST_NO_TESTS, remedy=HONEST_TEST_REMEDY)
                       if c.result == "fail" and c.detail not in (NO_RUST_TESTS, NO_GO_TESTS, NO_SCRIPT_TESTS)
                       else c) if c.id == "l3.verify_in_ci"
                      else replace(c, result="pass", remedy="", detail=f"component kind '{comp['kind']}' is set ({reason})")
                      if c.id == "l3.kind_set"
                      else replace(c, result="na", remedy="", detail=reason) if c.layer == 3 else c for c in checks]
            # with no tests to run either, layer 3 has nothing to score: a set kind alone is not a verified layer
            if any(c.id == "l3.verify_in_ci" and c.result == "na" for c in checks):
                checks = [replace(c, result="na", remedy="", detail=f"{NO_TEST_FILES}; nothing in layer 3 to verify")
                          if c.id == "l3.kind_set" else c for c in checks]
        # a drafted kind the reviewer may pick: when its adapter's first check fails (the API contract, the CLI's
        # pinned runs, the data schema: what the kind's other checks build on), it shows, not scored (a missing
        # committed API contract showed only after kind = api)
        checks = _credit_rule_tests(repo, comp, owned[comp["name"]], checks)
        checks = _credit_own_scripts(repo, comp, comps, checks, own_scripts)
        proposed = []
        for kind in comp.get("proposed_kinds") or {} if comp["kind"] == "unclassified" else ():
            got = comp_adapters[kind].module.checks(repo, files, {**comp, "kind": kind}, ci, comps) \
                if kind in comp_adapters else []
            if got and got[0].result == "fail":
                more = sum(c.result == "fail" and not c.observed for c in got) - 1
                proposed.append({"kind": kind, "id": got[0].id, "detail": got[0].detail, "remedy": got[0].remedy,
                                 "more": more})
        checks = _path_skipped(repo, files, comp, owned[comp["name"]], facts, checks)
        checks, records = _declare(repo, listed, comp, checks)
        declared += records
        applied = {r["id"] for r in records if r["status"] == "applied"}
        checks.sort(key=lambda c: c.id)
        components.append({
            "name": comp["name"], "stack": comp["stack"], "kind": comp["kind"],
            "levels": {str(n): _level(checks, n) for n in (1, 2, 3)},
            "progress": {str(n): [sum(c.layer == n and c.result == "pass" and not c.observed for c in checks),
                                  sum(c.layer == n and c.result != "na" and not c.observed for c in checks)]
                         for n in (1, 2, 3)},
            "revert_rate": reverts["by_component"][comp["name"]],
            "reachable": reachable,
            # every CI command the audit could not read for this component: the "and N more" of a reason, in full
            "unread_ci": [{"workflow": wf, "command": cmd} for wf, cmd, _ in opaque],
            "checks": [{**{k: v for k, v in asdict(c).items() if k != "component"},
                        **({"declared": True} if c.id in applied else {})} for c in checks],
            **({"proposed": proposed} if proposed else {}),
            "suite_in_ci": suite_in_ci,
            **({"skip_only": True} if _skip_only(repo, owned[comp["name"]]) else {}),
        })
        gaps += [{"component": c.component, "id": c.id, "layer": c.layer, "rung": c.rung,
                  "priority": WEIGHTS[c.layer] * (4 - c.rung), "remedy": c.remedy, "detail": c.detail,
                  "adoption": _adoption(c.id)}
                 for c in checks if c.result == "fail" and not c.observed]
    rank = {cid: i for i, cid in enumerate(PREREQUISITES)}
    gaps.sort(key=lambda g: (-g["priority"], rank.get(g["id"], len(rank)), "" if g["id"] in rank else g["id"],
                             -sizes[g["component"]], g["component"], g["id"]))

    out = repo / ".slop-dr"
    # Compare with the last audit that differed. A re-run with nothing new keeps showing that change,
    # so running the audit twice does not erase what a session of work moved.
    last, kept = out / "audit.json", out / "audit.prev.json"
    review = _review_checks(repo, files, comps, owned)
    changes = _changes(_ancestral(repo, _previous(last)), components, review)
    if changes is None:
        changes = _changes(_ancestral(repo, _previous(kept)), components, review)
    result = {
        "version": 1,
        "changes": changes,
        "commit": _head(repo),
        "config_drafted": drafted,
        "config_reviewed": cfg["reviewed"],
        # tracked by git: until then the steps that adopt Slop Doctor are listed apart from the repo's own gaps
        "config_committed": bool(gitstats._git(repo, "ls-files", "--", config.CONFIG_PATH).stdout.strip()),
        "components": components,
        "gaps": gaps,
        "declared": declared,
        "review_process": review,
        "warnings": _warnings(repo, files, comps, adapters) + _empty_globs(sorted(listed), cfg) + (
            [REDRAFTED] if drafted and any(any((repo / ".slop-dr" / d).glob("*.json")) for d in ("baseline", "ledger"))
            else []),
        "unsupported": _unsupported(owned, unowned, comps, adapters),
        # any CI at all: a workflow, pre-commit.ci, or another CI system's config
        "ci_found": bool(foreign or workflows(repo, files)),
        # another CI system's config the audit does not read (other_ci's reason), else absent
        **({"other_ci": foreign} if foreign else {}),
        "metrics": {
            "suppressions": len(found),
            "prose_instruction_lines": _prose_lines(repo, files),
            "ledger_entries": ledger_entries,
            "ledger_rung_1_3_share": ledger_share,
            "revert_rate": reverts["repo_rate"],
            "revert_window": cfg["revert_window"],
            # a shallow clone holds part of the history: the commits read, so no rate passes for the repo's own
            "shallow_commits": reverts["window"] if gitstats._git(
                repo, "rev-parse", "--is-shallow-repository").stdout.strip() == "true" else None,
            "verified_commits": gitstats.stamp_stats(repo, cfg["revert_window"]),
            "reverts_answered": {"reverts": len(found_reverts),
                                 "answered": len(gitstats.answered(found_reverts, gitstats.ledger_entries(repo)))},
        },
    }
    result["findings"] = findings.collect(repo, files, cfg, result, found, every=listed)
    findings.concrete_remedies(repo, files, cfg, result)
    fell = {(k["component"], k["id"]) for k in (changes or {}).get("now_failing", [])}
    for g in result["gaps"]:
        if g.get("generic") and (g["component"], g["id"]) in fell:
            g["generic"] = False  # a rule check that passed at the last audit and fails now is a regression: shown
    result["findings"], result["hunt"] = hunt.apply(repo, listed, result)  # the agent's hunt entries
    result["findings"], result["aside"] = hunt.set_aside(repo, result)  # prose rules set aside
    result["lead"] = hunt.read_lead(repo)  # what the agent chose to lead with
    if write:
        out.mkdir(exist_ok=True)
        for rel, text in _writes(repo, result, full=full).items():
            (repo / rel).write_text(text)
    return result


IN_CI_TOKENS = {"l2.linter_in_ci": "linter", "l2.typechecker_in_ci": "typechecker", "l1.boundaries_in_ci": "boundary"}
PATH_SKIPPED = "; CI skips {} when only this component's files change: its paths filter matches none of them"


def _path_skipped(repo: Path, files: list[str], comp: dict, owned: list[str], facts: dict,
                  checks: list[Check]) -> list[Check]:
    """A failing in-CI check that a workflow would run, were its push and pull request
    `paths:` filter not to match none of the component's files, says so. The result stays a fail."""
    failing = [c for c in checks if c.result == "fail" and (c.id in IN_CI_TOKENS or c.id == "l3.verify_in_ci")]
    skipped = ci_runs(repo, files, comp, owned, skipped=True) if failing else []
    if not skipped:
        return checks

    def where(cid: str) -> str | None:
        if cid == "l3.verify_in_ci":
            return test_gate(skipped, owned, files)
        tokens = facts.get("ci_tokens", {}).get(IN_CI_TOKENS[cid], [])
        return next((f"{wf}: {cmd}" for wf, cmd, _ in skipped if tokens and mentions(cmd, tokens)), None)
    return [replace(c, detail=c.detail + PATH_SKIPPED.format(f"`{at}`")) if c in failing and (at := where(c.id))
            else c for c in checks]


def _writes(repo: Path, result: dict, adopting: list[str] | None = None, full: bool = False) -> dict[str, str]:
    """What a normal audit writes after the config draft, by repo-relative path, in write order."""
    out = repo / ".slop-dr"
    last = out / "audit.json"
    writes = {}
    if _changes(_previous(last), result["components"], result["review_process"]) is not None:
        writes[".slop-dr/audit.prev.json"] = last.read_text()  # the last audit that differed
    judgement_path = repo / JUDGEMENT_FILE
    judgement = judgement_path.read_text(encoding="utf-8", errors="replace").strip() if judgement_path.is_file() else ""
    writes[".slop-dr/audit.json"] = json.dumps(result, sort_keys=True, indent=2) + "\n"
    writes[".slop-dr/audit.md"] = _markdown(result, judgement, adopting, full)
    for rel, text in ((f".slop-dr/{LEVELS_FILE}", _levels_text(result["components"])),
                      (".slop-dr/.gitignore", _gitignore_text(repo))):
        if not (repo / rel).is_file() or (repo / rel).read_text() != text:  # written only when it changes
            writes[rel] = text
    return writes


LEVEL_STEPS = "What each level needs"


def dry_run(repo: Path, full: bool = False) -> str:
    """The audit.md a normal audit would write, with what adopting would write, and nothing written."""
    repo = Path(repo)
    result = run_audit(repo, write=False)
    adopting = ([config.CONFIG_PATH] if result["config_drafted"] else []) + list(_writes(repo, result))
    md = _writes(repo, result, adopting, full)[".slop-dr/audit.md"]
    if not result["hunt"]:  # nothing written, so no hunt yet; just above the closing "Not shown" line
        head, sep, last = md.rstrip("\n").rpartition("\n\nNot shown: ")
        md = f"{head}\n\n{hunt.NOT_DONE}{sep}{last}\n" if sep else f"{md}\n{hunt.NOT_DONE}\n"
    md = md.replace("(see audit.json, or --full)", "(see --full)")  # a dry run writes no audit.json
    # the headline's "Next steps:" are the steps; the per-layer section is named for what it shows
    return md.replace("\n## Next steps\n", f"\n## {LEVEL_STEPS}\n", 1)
