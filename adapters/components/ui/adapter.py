"""UI component: a browser driver, a proof bar, and a deterministic verify command."""
from pathlib import Path

from slopdr.adapters import Check, layer3_checks
from slopdr.maps import skill_dir

DRIVERS = ("control.mjs", "control.js", "control.ts", "control.py")
VERIFY_INIT = "/slop-dr:verify-init"


def _missing(repo: Path, path: str) -> str:
    """Why a file the audit needs is not in its file list: on disk but git-ignored, or absent."""
    return (f"{path} exists but is git-ignored, so it cannot be committed" if (Path(repo) / path).is_file()
            else f"no {path}")


def _proof_bar(repo: Path, files: list[str], skill: str) -> str | None:
    """None when the skill states a proof bar, else what is missing."""
    path = f"{skill}/SKILL.md"
    if path not in files:
        return _missing(repo, path)
    text = (Path(repo) / path).read_text(encoding="utf-8", errors="replace")
    if any(line.startswith("## ") and line[3:].strip().startswith("Proof bar") for line in text.splitlines()):
        return None
    return f"{path} has no \"## Proof bar\" section"


def _driver(repo: Path, files: list[str], skill: str) -> tuple[str | None, str | None]:
    """(the browser driver in the file list, None) when there is one, else (None, what is missing)."""
    found = next((f"{skill}/{d}" for d in DRIVERS if f"{skill}/{d}" in files), None)
    if found:
        return found, None
    ignored = next((f"{skill}/{d}" for d in DRIVERS if (Path(repo) / skill / d).is_file()), None)
    return None, (_missing(repo, ignored) if ignored
                  else f"no browser driver in {skill}/ (looked for {', '.join(DRIVERS)})")


def checks(repo: Path, files: list[str], component: dict, ci: str, components: list[dict] | None = None) -> list[Check]:
    skill = skill_dir(component)
    (found, driver), proof = _driver(repo, files, skill), _proof_bar(repo, files, skill)
    verify = bool(component.get("commands", {}).get("verify"))
    e2e = component["verify"].get("e2e") is True
    # (id, rung, passed, pass detail, fail detail, remedy)
    rows = [
        ("l3.ui_driver_present", 1, driver is None,
         f"a browser driver is installed in the verification skill: {found}", driver,
         f"Install the browser driver in {skill}/ with {VERIFY_INIT}."),
        ("l3.ui_proof_bar", 1, proof is None,
         f"{skill}/SKILL.md has a \"## Proof bar\" section", proof,
         f"Add a \"## Proof bar\" section to {skill}/SKILL.md with {VERIFY_INIT}."),
        ("l3.ui_verify_command", 2, verify,
         "commands.verify is set", "commands.verify is not set",
         f"Set commands.verify to the existing end-to-end suite's command, or to a deterministic check the "
         f"team agrees on, with {VERIFY_INIT}."),
        ("l3.ui_verify_e2e", 3, e2e,
         "verify.e2e is true: commands.verify is declared an end-to-end suite that drives the app",
         "verify.e2e is not true in this component's config",
         "Register an end-to-end suite that drives the app as commands.verify and set \"e2e\": true in this "
         "component's verify settings. A stand-in such as unit tests, a type check, or a lint keeps layer 3 "
         "at level 2."),
    ]
    return layer3_checks(component, [(cid, rung, ok, False, passed if ok else failed, remedy)
                                     for cid, rung, ok, passed, failed, remedy in rows])
