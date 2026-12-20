import argparse
import datetime
import json
import sys
from pathlib import Path

from slopdr import (
    VERSION,
    audit,
    garden,
    harvest,
    install_agent,
    ledger,
    prove,
    remove,
    scorecard,
    vendor,
)
from slopdr.config import CONFIG_PATH, ConfigError, repo_problem


def main(argv: list[str]) -> int:
    # harvest and scorecard have their own parsers; they are listed below only for `slopdr --help`.
    if argv[:1] == ["harvest"]:
        return harvest.cli(argv[1:])
    if argv[:1] == ["scorecard"]:
        return scorecard.cli(argv[1:])
    if argv[:1] == ["remove"]:
        return remove.cli(argv[1:])
    if argv[:1] == ["install-agent"]:
        return install_agent.cli(argv[1:])
    parser = argparse.ArgumentParser(prog="slopdr")
    parser.add_argument("--version", action="version", version=VERSION)
    sub = parser.add_subparsers(dest="command", required=True)
    version = sub.add_parser("version", help="print the version")
    version.add_argument("--repo", default=".", help="target repository (default: .)")
    sub.add_parser("harvest", help="list reverts and resolved review threads as candidate checks", add_help=False)
    sub.add_parser("scorecard", help="score the audit against hand-checked answer keys", add_help=False)
    sub.add_parser("remove", help="list (or with --yes, delete) what Slop Doctor added to the repo", add_help=False)
    sub.add_parser("install-agent", help="add the skills and slash commands to opencode (--remove deletes them)",
                   add_help=False)
    run = sub.add_parser("audit", help="audit the repository and write .slop-dr/audit.md")
    run.add_argument("--repo", type=Path, default=Path("."), help="target repository (default: .)")
    run.add_argument("--dry-run", action="store_true",
                     help="write nothing; draft the config in memory if there is none and print the report")
    run.add_argument("--full", action="store_true",
                     help="also show the Guardrails table, the next steps per level, the adoption steps, review-process checks "
                          "and the metrics (audit.json always has them)")
    gard = sub.add_parser("garden", help="report what has decayed: levels, baselines, maps, ledger, rules files")
    gard.add_argument("--repo", type=Path, default=Path("."), help="target repository (default: .)")
    gard.add_argument("--json", action="store_true", help="print the report as JSON")
    vend = sub.add_parser("vendor", help="copy the ratchet and the CI workflow into the repository")
    vend.add_argument("--repo", type=Path, default=Path("."), help="target repository (default: .)")
    vend.add_argument("--pr-template", action="store_true",
                      help="also add the verification evidence section to the pull request template")
    led = sub.add_parser("ledger", help="the correction ledger")
    led_sub = led.add_subparsers(dest="ledger_command", required=True)
    add = led_sub.add_parser("add", help="record a correction turned into a check")
    add.add_argument("--repo", type=Path, default=Path("."), help="target repository (default: .)")
    add.add_argument("--correction", required=True)
    add.add_argument("--source", required=True)
    add.add_argument("--rung", type=int, required=True)
    add.add_argument("--tool")
    add.add_argument("--rule")
    add.add_argument("--baseline-count", type=int, default=0)
    add.add_argument("--bad")
    add.add_argument("--good")
    add.add_argument("--prose-removed")
    add.add_argument("--component", action="append",
                     help="a component the rule enforces; repeat for each component")
    add.add_argument("--subject", help="what the rule is about when its rule id is shared, e.g. asyncio.create_task")
    add.add_argument("--source-ref", help="where the correction came from, e.g. CLAUDE.md:57")
    add.add_argument("--trigger-path", action="append",
                     help="a glob whose change raises the question (rung 5 only); repeat for each glob")
    add.add_argument("--trigger-added", help="a regex an added line in a matched file must match")
    add.add_argument("--question", help="the question `prove plan` asks when the trigger matches")
    add.add_argument("--date", type=datetime.date.fromisoformat, default=datetime.date.today(),
                     help="YYYY-MM-DD (default: today)")
    prv = sub.add_parser("prove", help="plan and summarise verification evidence for a change")
    prv_sub = prv.add_subparsers(dest="prove_command", required=True)
    prv_plan = prv_sub.add_parser("plan", help="write plan.json: the components and map entries a change touches")
    prv_plan.add_argument("--repo", type=Path, default=Path("."), help="target repository (default: .)")
    prv_plan.add_argument("--base", help="base ref (default: origin/HEAD when it exists, else HEAD)")
    prv_summary = prv_sub.add_parser("summary", help="write summary.md from plan.json and the recorded evidence")
    prv_summary.add_argument("--repo", type=Path, default=Path("."), help="target repository (default: .)")
    prv_status = prv_sub.add_parser("status", help="say whether the plan's evidence is for the working tree as it is")
    prv_status.add_argument("--repo", type=Path, default=Path("."), help="target repository (default: .)")
    args = parser.parse_args(argv)
    if args.command != "version" and not args.repo.is_dir():
        print(f"slopdr: {args.repo}: not a directory", file=sys.stderr)
        return 2
    dry_run = args.command == "audit" and args.dry_run
    if args.command != "version" and (problem := repo_problem(args.repo, outside_git_ok=dry_run)):
        print(f"slopdr: {problem}", file=sys.stderr)
        return 2
    if args.command in ("garden", "vendor") and not (args.repo / CONFIG_PATH).exists():
        print(f"slopdr: {CONFIG_PATH}: file not found; run `slopdr audit` first, which drafts it", file=sys.stderr)
        return 2
    if args.command == "version":
        print(VERSION)
    elif args.command == "audit":
        base = garden.baselines(args.repo)  # the audit reads them, and would stop at an unreadable one
        if base and "error" in base[0]:
            print(f"slopdr: {base[0]['error']}", file=sys.stderr)
            return 2
        try:
            report = audit.dry_run(args.repo, args.full) if args.dry_run else audit.run_audit(args.repo, full=args.full)
        except ConfigError as e:
            print(f"slopdr: {e}", file=sys.stderr)
            return 2
        print(report, end="") if args.dry_run else print(args.repo / ".slop-dr" / "audit.md")
    elif args.command == "garden":
        try:
            report = garden.run(args.repo)
        except ConfigError as e:
            print(f"slopdr: {e}", file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(report, sort_keys=True, indent=2))
        else:
            print(garden.render(report), end="")
    elif args.command == "vendor":
        existed = (args.repo / vendor.WORKFLOW).exists()
        try:
            written = vendor.vendor(args.repo, pr_template=args.pr_template)
        except ConfigError as e:
            print(f"slopdr: {e}", file=sys.stderr)
            return 2
        for rel in written:
            print(rel)
        if vendor.WORKFLOW in written and not existed:  # an upgrade keeps the branch and runner it had
            branch, runs_on = vendor.workflow_choice(args.repo)
            print(f"note: workflow runs on pushes to {branch} and on {runs_on}; check both", file=sys.stderr)
        for note in vendor.notes(args.repo):
            print(f"note: {note}", file=sys.stderr)
    elif args.command == "ledger":
        if (args.bad is None) != (args.good is None):
            print("slopdr: --bad and --good must be given together", file=sys.stderr)
            return 2
        trigger = None
        if args.trigger_path or args.trigger_added is not None:
            trigger = {"paths": args.trigger_path or []}
            if args.trigger_added is not None:
                trigger["added"] = args.trigger_added
        try:
            path = ledger.add_entry(
                args.repo, correction=args.correction, source=args.source, rung=args.rung, tool=args.tool,
                rule=args.rule, baseline_count=args.baseline_count,
                fixtures=None if args.bad is None else {"bad": args.bad, "good": args.good},
                prose_removed=args.prose_removed, date=args.date.isoformat(), component=args.component,
                subject=args.subject, source_ref=args.source_ref,
                trigger=trigger, question=args.question)
        except (ValueError, ConfigError) as e:
            print(f"slopdr: {e}", file=sys.stderr)
            return 2
        print(path)
    elif args.command == "prove":
        trailer = None
        try:
            if args.prove_command == "status":
                code, line = prove.status(args.repo)
                print(line)
                return code
            if args.prove_command == "plan":
                result = prove.plan(args.repo, args.base)
                if args.base is None and result["base"] == "HEAD":
                    print("note: no origin/HEAD; comparing against HEAD covers only uncommitted and untracked "
                          "changes. Pass --base <ref> to include commits.", file=sys.stderr)
                name = "plan.json"
            else:
                _, trailer = prove.summary_with_trailer(args.repo)
                name = "summary.md"
        except (ValueError, ConfigError) as e:
            print(f"slopdr: {e}", file=sys.stderr)
            return 2
        print(args.repo / prove.evidence_dir(args.repo) / name)
        if trailer:
            print(trailer)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
