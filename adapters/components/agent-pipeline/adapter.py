"""Agent pipeline component: grade an eval suite from its committed case index and measurements.

Reads only the component's config, .slop-dr/verify/<name>/cases.json, and measured.json. A
detail names criterion ids, tags, case ids, and model names, never case content.
"""
import re
from datetime import datetime
from pathlib import Path

from slopdr.adapters import (
    Check,
    id_list,
    layer3_checks,
    listed_json,
    measured_sabotage,
    measured_stability,
)
from slopdr.verify import validate_index

VERIFY_INIT = "/slop-dr:verify-init"
SCAFFOLD = "the agent-pipeline adapter's scaffold.md"
CAP = 10


def _index(repo: Path, files: list[str], rel: str) -> tuple[dict | None, str]:
    if rel not in files or not (Path(repo) / rel).is_file():
        return None, f"the case index {rel} is missing"
    data = listed_json(repo, files, rel)
    if data is None:
        return None, f"the case index {rel} is not valid JSON"
    problems = validate_index(data)
    if problems:
        shown = "; ".join(problems[:CAP]) + (f"; and {len(problems) - CAP} more" if len(problems) > CAP else "")
        return None, f"the case index {rel} is invalid: {shown}"
    return data, f"the case index {rel} is present and valid"


def _pinned(model: str) -> bool:
    """A heuristic: a name is pinned when it carries a date stamp (2024-06-01, or 20240601 that parses as a
    date) or a version after @ or : (name@2, name:2024-06), and does not say latest."""
    if "latest" in model.lower():
        return False
    if re.search(r"\d{4}-\d{2}-\d{2}", model) or re.search(r"[@:]v?\d", model):
        return True
    for stamp in re.findall(r"(?<!\d)\d{8}(?!\d)", model):
        try:
            datetime.strptime(stamp, "%Y%m%d")
            return True
        except ValueError:
            pass
    return False


def _unversioned(version: str) -> bool:
    return version.strip().lower() in ("", "unversioned")


def _local_dir_problem(repo: Path, files: list[str], local) -> str:
    """Empty when the local case directory is unset, outside the repo, or holds no listed file."""
    if local is None:
        return ""
    if not isinstance(local, str) or not local:
        return "verify.local_cases_dir must be a path or null"
    root = Path(repo).resolve()
    where = (root / local).resolve()  # an absolute local replaces root
    if not where.is_relative_to(root):
        return ""
    rel = where.relative_to(root).as_posix()
    prefix = "" if rel == "." else rel + "/"
    # File names under it may themselves identify records, so only the count is reported.
    listed = sum(f.startswith(prefix) for f in files)
    if listed:
        return f"verify.local_cases_dir {local} is inside the repository and holds {listed} listed files"
    return ""


def _section(measured, key: str, shape) -> dict | None:
    section = measured.get(key) if isinstance(measured, dict) else None
    return section if shape(section) else None


def _strs(x) -> bool:
    return isinstance(x, list) and all(isinstance(v, str) for v in x)


def _count(x) -> bool:
    return isinstance(x, int) and not isinstance(x, bool)


def checks(repo: Path, files: list[str], component: dict, ci: str, components: list[dict] | None = None) -> list[Check]:
    name = component["name"]
    commands = component.get("commands", {})
    verify = component["verify"]
    base = f".slop-dr/verify/{name}"
    index, index_detail = _index(repo, files, f"{base}/cases.json")
    no_index = index is None
    measure_hint = (f"{base}/measured.json is missing or malformed; run the measure step: "
                    f"python3 .slop-dr/bin/verify.py measure --component {name}")

    rows = [
        ("l3.ap_run_command", 1, bool(commands.get("run")), False,
         "a run command is set" if commands.get("run") else "commands.run is not set",
         f"Write a run command that wraps the existing eval harness, as {SCAFFOLD} describes, with {VERIFY_INIT}."),
        ("l3.ap_index_present", 1, not no_index, False, index_detail,
         f"Write an index command and commit its output as {base}/cases.json with {VERIFY_INIT}."),
        ("l3.ap_replay_command", 2, bool(commands.get("replay")), False,
         "a replay command is set" if commands.get("replay") else "commands.replay is not set",
         f"Add a replay command that serves model calls from saved responses, as {SCAFFOLD} describes."),
    ]

    if no_index:
        na = "not checked: there is no valid case index"
        rows += [(cid, rung, False, True, na, "") for cid, rung in [
            ("l3.ap_structural_gate", 1), ("l3.ap_criteria_covered", 2), ("l3.ap_bad_input_cases", 2),
            ("l3.ap_models_pinned", 2), ("l3.ap_cases_versioned", 2), ("l3.ap_levels", 2),
            ("l3.ap_data_separated", 2), ("l3.ap_stable", 3), ("l3.ap_replay_agrees", 3),
            ("l3.ap_sabotage_caught", 3)]]
        return layer3_checks(component, rows)

    cases = index["cases"]
    pack = index["pack"]
    structural = [c for c in cases if c["judge"] == "structural"]
    not_met = set(verify["not_met_outcomes"])

    gate = [c for c in structural if c["expected"]]
    rows.append(("l3.ap_structural_gate", 1, bool(gate), False,
                 f"{len(gate)} structural cases with expected outcomes" if gate
                 else "no case is judged structurally with expected outcomes; model-judged cases do not gate",
                 f"Give at least one case structured expected outcomes and judge structural, as {SCAFFOLD} describes."))

    no_not_met = [k for k in pack["criteria"]
                  if not any(c["expected"].get(k) in not_met for c in structural)]
    no_met = [k for k in pack["criteria"]
              if not any(k in c["expected"] and c["expected"][k] not in not_met for c in structural)]
    gaps = ([f"criteria with no structural not-met case: {id_list(no_not_met)}"] if no_not_met else []) + \
           ([f"criteria with no structural met case: {id_list(no_met)}"] if no_met else [])
    rows.append(("l3.ap_criteria_covered", 2, not gaps, False,
                 "; ".join(gaps) or "every pack criterion has a met and a not-met structural case",
                 f"Add structural cases for the named criteria with {VERIFY_INIT}, as {SCAFFOLD} describes."))

    tagged = {t for c in structural for t in c["tags"]}
    missing_tags = [t for t in verify["required_tags"] if t not in tagged]
    rows.append(("l3.ap_bad_input_cases", 2, not missing_tags, False,
                 f"no structural case is tagged: {id_list(missing_tags)}" if missing_tags
                 else "every required bad-input tag has a structural case",
                 f"Add synthetic bad-input cases with the named tags, as {SCAFFOLD} describes."))

    models = index["settings"].get("models")
    if models == []:
        rows.append(("l3.ap_models_pinned", 2, False, True, "the index declares no model calls", ""))
    else:
        if not (_strs(models) and models):
            pinned, models_detail = False, "settings.models in the index is not a non-empty list of model names"
        else:
            floating = sorted({m for m in models if not _pinned(m)})
            pinned = not floating
            shown = ", ".join(floating[:5]) + (f" and {len(floating) - 5} more" if len(floating) > 5 else "")
            models_detail = (f"models with no date or snapshot version (a name heuristic): {shown}" if floating
                             else "every model in settings.models is pinned")
        rows.append(("l3.ap_models_pinned", 2, pinned, False, models_detail,
                     f"Pin exact model versions in the eval config and list them in the index's settings.models, as {SCAFFOLD} describes."))

    unversioned = {c["id"] for c in structural if _unversioned(c["pack_version"])}
    stale = [c["id"] for c in cases if c["pack_version"] != pack["version"] and c["id"] not in unversioned]
    problems = ((["the criteria pack has no version"] if _unversioned(pack["version"]) else [])
                + ([f"{len(unversioned)} structural cases have pack_version unversioned"] if unversioned else [])
                + ([f"cases not at pack version {pack['version']}: {id_list(stale)}"] if stale else []))
    rows.append(("l3.ap_cases_versioned", 2, not problems, False,
                 "; ".join(problems) or f"every case is at pack version {pack['version']}",
                 f"Version the criteria pack, review the named cases against it and update their pack_version, as {SCAFFOLD} describes."))

    levels = {c["level"] for c in structural}
    missing_levels = [lv for lv in ("agent", "pipeline") if lv not in levels]
    rows.append(("l3.ap_levels", 2, not missing_levels, False,
                 f"no structural case at level: {id_list(missing_levels)}" if missing_levels
                 else "there are structural cases for single agents and for the whole pipeline",
                 f"Add structural cases at the missing level, as {SCAFFOLD} describes."))

    if component.get("sensitive", True):
        real = [c["id"] for c in cases if c["origin"] == "real"]
        problems = ([f"committed cases of origin real: {id_list(real)}"] if real else []) + \
                   [p for p in [_local_dir_problem(repo, files, verify.get("local_cases_dir"))] if p]
        rows.append(("l3.ap_data_separated", 2, not problems, False,
                     "; ".join(problems) or "real case data is kept out of the committed set",
                     f"Move real cases to a local set outside git and set verify.local_cases_dir, as {SCAFFOLD} describes."))
    else:
        rows.append(("l3.ap_data_separated", 2, False, True,
                     "not checked: the component is not sensitive", ""))

    measured = listed_json(repo, files, f"{base}/measured.json")
    measure_remedy = f"Run the measure step in {SCAFFOLD}, then fix what it reports."

    stable, stable_detail = measured_stability(measured, measure_hint, "unstable cases",
                                               "every case gave the same outcomes")
    rows.append(("l3.ap_stable", 3, stable, False, stable_detail, measure_remedy))

    agreement = _section(measured, "replay_agreement", lambda s: isinstance(s, dict) and _count(s.get("cases"))
                         and _strs(s.get("disagree")))
    if agreement is None:
        agrees, agree_detail = False, measure_hint
    elif agreement["disagree"]:
        agrees, agree_detail = False, f"replay disagrees with live runs on: {id_list(agreement['disagree'])}"
    elif agreement["cases"] < 1:
        agrees, agree_detail = False, "replay agreement was measured over no cases"
    else:
        agrees, agree_detail = True, f"replay agrees with live runs on {agreement['cases']} cases"
    rows.append(("l3.ap_replay_agrees", 3, agrees, False, agree_detail, measure_remedy))

    caught, sabotage_detail = measured_sabotage(measured, measure_hint)
    rows.append(("l3.ap_sabotage_caught", 3, caught, False, sabotage_detail,
                 f"Run the sabotage test in {SCAFFOLD} and harden the suite until every mutation fails it."))

    return layer3_checks(component, rows)
