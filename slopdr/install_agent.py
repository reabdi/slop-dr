"""Install the Slop Doctor skills and slash commands into opencode, or remove them.

Writes one symlink, `<config>/skills/slop-dr` to this clone's `skills/`, and one command file per skill,
`<config>/commands/slop-dr-<skill>.md`. `<config>` is opencode's global config folder, or `<repo>/.opencode`
with --repo. Nothing else is touched; --remove deletes only those paths, and only when they are ours.
"""
import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # the clone: skills/ and bin/ live here
SKILLS = ("audit", "encode", "garden", "prove", "verify-init")
MARK = "<!-- written by `slopdr install-agent opencode`; `slopdr install-agent opencode --remove` deletes it -->"


def config_dir(repo: Path | None) -> Path:
    if repo is not None:
        return repo.resolve() / ".opencode"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "opencode"


def _paths(base: Path) -> tuple[Path, dict[str, Path]]:
    return base / "skills" / "slop-dr", {s: base / "commands" / f"slop-dr-{s}.md" for s in SKILLS}


def _ours(path: Path) -> bool:
    try:
        return MARK in path.read_text()
    except (OSError, UnicodeDecodeError):
        return False


def _command(skill: str) -> str:
    folder = ROOT / "skills" / skill
    text = (folder / "SKILL.md").read_text()
    description = next(line for line in text.splitlines() if line.startswith("description:"))
    first = description.split(":", 1)[1].strip().split(". ")[0].rstrip(".")
    return (f"---\ndescription: \"Slop Doctor {skill}: {first.replace(chr(34), '')}\"\n---\n{MARK}\n"
            # the skill tool loads it without the permission a read outside the project needs
            f"Load the `{skill}` skill with the skill tool and follow it. It is Slop Doctor's, at "
            f"`{folder / 'SKILL.md'}`; if the skill tool gives you a different file, read that one instead. "
            # opencode (1.18 and 2.6) cuts a long tool output (audit's SKILL.md), and the base-directory line with it
            "If the skill tool's output is cut short, read the rest from the file it names first. Its base "
            f"directory is `{folder}`, so the Slop Doctor CLI is `python3 \"{ROOT / 'bin' / 'slopdr'}\"`.\n\n"
            "$ARGUMENTS\n")


def install(base: Path) -> list[Path]:
    link, commands = _paths(base)
    # refuse before writing anything: a real folder or someone else's command file is never replaced
    if link.exists() and not link.is_symlink():
        raise ValueError(f"{link}: exists and is not a symlink")
    for path in commands.values():
        if (path.exists() or path.is_symlink()) and not _ours(path):
            raise ValueError(f"{path}: exists and was not written by slopdr")
    link.parent.mkdir(parents=True, exist_ok=True)
    if link.is_symlink():
        link.unlink()  # an earlier install, maybe from a clone that moved
    link.symlink_to(ROOT / "skills", target_is_directory=True)
    commands[SKILLS[0]].parent.mkdir(parents=True, exist_ok=True)
    for skill, path in commands.items():
        path.write_text(_command(skill))
    return [link, *commands.values()]


def remove(base: Path) -> list[Path]:
    link, commands = _paths(base)
    gone = []
    if link.is_symlink():
        link.unlink()
        gone.append(link)
    for path in commands.values():
        if path.is_file() and _ours(path):
            path.unlink()
            gone.append(path)
    for folder in (link.parent, commands[SKILLS[0]].parent, base):
        try:
            folder.rmdir()  # only when empty, so only a folder install made
        except OSError:
            pass
    return gone


def cli(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="slopdr install-agent",
                                     description="add the Slop Doctor skills and slash commands to opencode")
    parser.add_argument("agent", choices=["opencode"])
    parser.add_argument("--repo", type=Path,
                        help="install into <repo>/.opencode instead of opencode's global config folder")
    parser.add_argument("--remove", action="store_true", help="delete what an install wrote")
    args = parser.parse_args(argv)
    if not (ROOT / "skills").is_dir():  # an installed wheel carries no skills
        print("slopdr: install-agent links the skills of a clone; run `bin/slopdr` from a clone of the repository",
              file=sys.stderr)
        return 2
    if args.repo is not None and not args.repo.is_dir():
        print(f"slopdr: {args.repo}: not a directory", file=sys.stderr)
        return 2
    base = config_dir(args.repo)
    try:
        paths = remove(base) if args.remove else install(base)
    except (OSError, ValueError) as e:
        print(f"slopdr: {e}", file=sys.stderr)
        return 2
    for path in paths:
        print(f"removed: {path}" if args.remove else path)
    return 0
