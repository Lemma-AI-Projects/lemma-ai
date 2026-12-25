"""Seria P4 Offline Evaluation & Audit CLI.

Three subcommands (zero-DB / zero-LLM by default):

    python scripts/seria_eval.py bench [--mode deterministic|live] [--label NAME]
                                       [--scenarios a,b] [--out report.json]
                                       [--fail-on-threshold]

    python scripts/seria_eval.py compare <baseline.json> <candidate.json>
                                         [--tolerance 0.02] [--fail-on-regression]

    python scripts/seria_eval.py audit (--space <uuid> --user <uuid> | --snapshot file.json)
                                       [--dump-snapshot file.json] [--out audit.json]
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")

from evals.seria.compare import compare_reports, render_comparison_markdown
from evals.seria.db_loader import dump_snapshot, load_snapshot
from evals.seria.metrics import render_markdown_report
from evals.seria.runner import EvalRunConfig, audit_snapshot, run_benchmark
from evals.seria.types import EvalReport


def _write_json(path: str, payload: str) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(payload, encoding="utf-8")


async def _cmd_bench(args: argparse.Namespace) -> int:
    cfg = EvalRunConfig(
        mode=args.mode,
        label=args.label or f"seria-p4-{args.mode}",
        detour_cooldown_minutes=args.detour_cooldown,
        struggle_streak_threshold=args.streak_threshold,
        offline_daily_cap=args.daily_cap,
        min_near_horizon=args.min_near,
    )
    scenarios = (
        [s.strip() for s in args.scenarios.split(",") if s.strip()]
        if args.scenarios
        else None
    )
    report = await run_benchmark(cfg, scenario_names=scenarios)
    print(render_markdown_report(report))
    if args.out:
        _write_json(args.out, report.model_dump_json(indent=2))
        print(f"[saved JSON report -> {args.out}]")
    if args.fail_on_threshold and not report.all_passed:
        return 1
    return 0


def _cmd_compare(args: argparse.Namespace) -> int:
    baseline = EvalReport.model_validate_json(
        Path(args.baseline).read_text(encoding="utf-8")
    )
    candidate = EvalReport.model_validate_json(
        Path(args.candidate).read_text(encoding="utf-8")
    )
    comp = compare_reports(baseline, candidate, tolerance=args.tolerance)
    print(render_comparison_markdown(comp))
    if args.out:
        _write_json(args.out, comp.model_dump_json(indent=2))
    if args.fail_on_regression and not comp.passed:
        return 1
    return 0


async def _cmd_audit(args: argparse.Namespace) -> int:
    if args.snapshot:
        snapshot = load_snapshot(args.snapshot)
    else:
        if not args.space or not args.user:
            print("error: audit requires either --snapshot or both --space and --user", file=sys.stderr)
            return 2
        from core.database import AsyncSessionLocal, engine
        from evals.seria.db_loader import load_space_snapshot_from_db

        try:
            async with AsyncSessionLocal() as db:
                snapshot = await load_space_snapshot_from_db(
                    db,
                    space_id=uuid.UUID(args.space),
                    user_id=uuid.UUID(args.user),
                )
        finally:
            await engine.dispose()

        if args.dump_snapshot:
            dump_snapshot(snapshot, args.dump_snapshot)
            print(f"[dumped snapshot -> {args.dump_snapshot}]")

    report = audit_snapshot(snapshot, label=args.label)
    print(render_markdown_report(report))
    if args.out:
        _write_json(args.out, report.model_dump_json(indent=2))
        print(f"[saved audit report -> {args.out}]")
    if args.fail_on_threshold and not report.all_passed:
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Seria P4 Offline Eval & Audit CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_bench = sub.add_parser("bench", help="Run the 6 Golden simulated learner scenarios")
    p_bench.add_argument("--mode", choices=("deterministic", "live"), default="deterministic")
    p_bench.add_argument("--label", default=None)
    p_bench.add_argument("--scenarios", default=None, help="Comma-separated scenario names")
    p_bench.add_argument("--detour-cooldown", type=int, default=15)
    p_bench.add_argument("--streak-threshold", type=int, default=2)
    p_bench.add_argument("--daily-cap", type=int, default=2)
    p_bench.add_argument("--min-near", type=int, default=2)
    p_bench.add_argument("--out", default=None, help="Path to write JSON EvalReport")
    p_bench.add_argument("--fail-on-threshold", action="store_true")

    p_cmp = sub.add_parser("compare", help="Compare baseline vs candidate EvalReport JSON files")
    p_cmp.add_argument("baseline")
    p_cmp.add_argument("candidate")
    p_cmp.add_argument("--tolerance", type=float, default=0.02)
    p_cmp.add_argument("--out", default=None)
    p_cmp.add_argument("--fail-on-regression", action="store_true")

    p_audit = sub.add_parser("audit", help="Read-only replay & M2-M6 audit from DB or snapshot")
    p_audit.add_argument("--space", default=None, help="Space (project) UUID")
    p_audit.add_argument("--user", default=None, help="User UUID")
    p_audit.add_argument("--snapshot", default=None, help="Offline JSON snapshot path")
    p_audit.add_argument("--dump-snapshot", default=None, help="Save DB snapshot to JSON")
    p_audit.add_argument("--label", default=None)
    p_audit.add_argument("--out", default=None)
    p_audit.add_argument("--fail-on-threshold", action="store_true")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "bench":
        return asyncio.run(_cmd_bench(args))
    if args.command == "compare":
        return _cmd_compare(args)
    if args.command == "audit":
        return asyncio.run(_cmd_audit(args))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
