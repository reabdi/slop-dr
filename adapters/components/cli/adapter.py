"""CLI component: pinned runs (a golden suite or scripted cases), an interface snapshot, and error paths.

Reads the component's config, its owned test files (through slopdr.assets), the case files directly in
verify.cases_dir, and .slop-dr/verify/<name>/measured.json. Starts no process. A detail names case ids (case file
names), file paths, step names and mutation names, never case content.
"""
import json
import posixpath
from pathlib import Path

from slopdr import assets
from slopdr.adapters import (
    Check,
    ci_evidence,
    diff_gate,
    id_list,
    layer3_checks,
    listed_json,
    measured_sabotage,
    measured_stability,
    owned_files,
    runs_a_step,
)
from slopdr.verify import _case_problems as _runner_problems

VERIFY_INIT = "/slop-dr:verify-init"
# a command that writes the CLI's help to a file (`x --help > docs/usage.txt`), or a generator named for the CLI's
# help, usage or reference docs (`make cli-docs`, `scripts/gen_cli_reference.py`)
HELP_REGEN = (r"(?<![\w-])(?:--help|-h|help)(?:\s+\S+)*\s*>\s*\S|(?i:(?:gen|generate|update|regen)\w*[-_ ]?(?:cli[-_]?)?"
              r"(?:help|usage|cli[-_]?(?:docs?|reference|ref))|(?:cli[-_]?(?:docs?|reference|help)|help|usage)[-_ ]?"
              r"(?:gen|generate|update|regen)\w*|(?<![\w-])cli[-_](?:docs|reference|help)(?![\w-]))")
SCAFFOLD = "the cli adapter's scaffold.md"
CAP = 10


def runnable(component: dict) -> bool:
    """verify.py ci has a step: one of the generic ones, or scripted cases (verify.cases_dir with commands.cli)."""
    return runs_a_step(component) or bool(component["verify"].get("cases_dir") and component["commands"].get("cli"))


def _case_problem(repo: Path, listed: set, folder: str, rel: str) -> tuple[dict | None, str]:
    """(the case, "") when it parses and names files that exist, else (None, why). The runner's own rules
    (verify._case_problems), and a golden file must also be listed by git, or CI would not have it."""
    try:
        case = json.loads((Path(repo) / rel).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, "not valid JSON"
    problems = _runner_problems(case, Path(repo) / folder)
    if problems:
        return None, problems[0]
    for stream in ("stdout", "stderr"):
        if stream in case and posixpath.normpath(posixpath.join(folder, case[stream])) not in listed:
            return None, f"its {stream} file is not listed by git"
    return case, ""


def _cases(repo: Path, files: list[str], cases_dir: str) -> tuple[dict, dict]:
    """({case id: case} for the valid cases, {case id: problem} for the rest); a case is a *.json directly in the dir."""
    folder = posixpath.normpath(cases_dir.strip("/"))
    listed = set(files)
    good, bad = {}, {}
    for rel in files:
        if posixpath.dirname(rel) == folder and rel.endswith(".json"):
            cid = posixpath.basename(rel)[:-5]
            case, why = _case_problem(repo, listed, folder, rel)
            if case is None:
                bad[cid] = why
            else:
                good[cid] = case
    return good, bad


def _scanned(status: str, paths: list[str], what: str) -> str:
    return (f"{what}: {id_list(paths)}" if status == "pass"
            else f"the asset scan cannot read these test files: {id_list(paths)}" if status == "unknown"
            else "")


def checks(repo: Path, files: list[str], component: dict, ci: str, components: list[dict] | None = None) -> list[Check]:
    name = component["name"]
    commands, verify = component["commands"], component["verify"]
    owned = owned_files(files, component)
    cases_dir = verify.get("cases_dir")
    good, bad = _cases(repo, files, cases_dir) if cases_dir else ({}, {})
    unknown_remedy = ("Read the unscanned test files. If one pins the CLI's output (or asserts a non-zero exit), "
                      "settle this check with a \"declared\" entry (see /slop-dr:audit); otherwise add scripted "
                      f"cases in verify.cases_dir, as {SCAFFOLD} describes.")

    golden, golden_paths = assets.result(repo, owned, "snapshot")
    if golden != "pass" and (pinned := assets.scan(repo, owned, "cli_output")):
        # a test that runs the CLI (main([...]), a harness, a subprocess) and compares its output exactly
        golden, golden_paths = "pass", pinned
    runs = bool(good) or golden == "pass"
    rows = [("l3.cli_runs_present", 1, runs, False,
             f"{len(good)} valid cases in {cases_dir}" if good and golden != "pass"
             else _scanned("pass", golden_paths, "snapshot, golden or output-pinning tests") if runs
             else "no snapshot or golden test and no valid scripted case",
             (f"Wrap the existing golden suite as commands.verify, or add scripted cases in verify.cases_dir with "
              f"{VERIFY_INIT}, as {SCAFFOLD} describes."),
             _scanned(golden, golden_paths, ""), unknown_remedy)]

    snapshots = [e["name"] for e in verify.get("snapshots") or [] if isinstance(e, dict) and e.get("name")]
    drift = bool(commands.get("drift"))
    # a committed help-snapshot suite: a snapshot test that runs --help or reads the usage
    helps = [] if snapshots or drift else assets.scan(repo, owned, "help_snapshot")
    # A CI job regenerates the CLI's help or reference docs and fails on `git diff --exit-code`
    regen = None if snapshots or drift or helps else ci_evidence(repo, files, component, [HELP_REGEN, diff_gate()],
                                                                 same_job=True)
    rows.append(("l3.cli_interface_snapshot", 2, bool(snapshots or drift or helps or regen), False,
                 f"snapshot entries: {id_list(snapshots)}" if snapshots else "commands.drift is set" if drift
                 else f"a committed help snapshot suite: {id_list(helps)}" if helps
                 else f"CI regenerates the help and diffs it: {regen}" if regen
                 else "no verify.snapshots entry, commands.drift is not set, and no snapshot test runs --help",
                 (f"Add a verify.snapshots entry that prints the --help output of every command, with {VERIFY_INIT}, "
                  f"as {SCAFFOLD} describes.")))

    if not cases_dir:
        rows.append(("l3.cli_cases_valid", 2, False, True, "not checked: verify.cases_dir is not set", ""))
    else:
        problems = [f"{cid} ({bad[cid]})" for cid in sorted(bad)]
        detail = (f"bad cases: {', '.join(problems[:CAP])}" + (f" and {len(problems) - CAP} more"
                                                                if len(problems) > CAP else "") if bad
                  else f"{cases_dir} holds no listed case file" if not good
                  else f"{len(good)} cases parse and name files that exist")
        rows.append(("l3.cli_cases_valid", 2, bool(good) and not bad, False, detail,
                     f"Fix the named case files in {cases_dir} so each matches the case format in {SCAFFOLD}."))

    errors = sorted(cid for cid, c in good.items() if c.get("exit", 0) != 0)
    exit_status, exit_paths = assets.result(repo, owned, "error_exit")
    rows.append(("l3.cli_error_cases", 3, bool(errors) or exit_status == "pass", False,
                 f"cases expecting a non-zero exit: {id_list(errors)}" if errors
                 else _scanned("pass", exit_paths, "tests asserting a non-zero exit") if exit_status == "pass"
                 else "no case expects a non-zero exit and no test asserts one",
                 (f"Add a case or test for a bad argument or bad input that expects a non-zero exit and a message, "
                  f"as {SCAFFOLD} describes."),
                 "" if errors else _scanned(exit_status, exit_paths, ""), unknown_remedy))

    base = f".slop-dr/verify/{name}"
    measured = listed_json(repo, files, f"{base}/measured.json")
    hint = (f"{base}/measured.json is missing or malformed; run the measure step: "
            f"python3 .slop-dr/bin/verify.py measure --component {name}")
    stable, detail = measured_stability(measured, hint, "unstable cases or steps",
                                        "every case and step gave the same result")
    rows.append(("l3.cli_stable", 3, stable, False, detail,
                 f"Run the measure step in {SCAFFOLD}, then fix or normalise what it reports."))

    caught, detail = measured_sabotage(measured, hint)
    rows.append(("l3.cli_sabotage_caught", 3, caught, False, detail,
                 (f"Run the sabotage test in {SCAFFOLD} (change a line of output, flip an exit code, rename a flag) "
                  "and harden the cases or suite until every mutation fails them.")))
    return layer3_checks(component, rows)
