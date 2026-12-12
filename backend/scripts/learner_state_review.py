"""Print today's review queue — from a snapshot, or from the database.

The queue is a pure function of (items, edges, evidence, now) since §07 makes
staleness a flag rather than a decay. That means the P1 surface can be developed
and reviewed before the frontend exists:

    python scripts/learner_state_review.py --snapshot dump.json --now 2026-12-12T09:00:00+08:00
    python scripts/learner_state_review.py --space "<空间名>" --user <uuid>

`--now` is injectable for the same reason as in the audit: an ordering that only
exists at run time cannot be regression-tested, and "why is this item first"
needs a reproducible answer.

Nothing here writes. Withdrawing an item, marking it reviewed, or lowering a
state are all absent by design: the only way out of the queue is new evidence.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")


def _print_queue(queue, *, show_reasons: bool) -> None:
    print(f"# 复习队列 — {queue.generated_at.isoformat(timespec='seconds')}")
    if not queue.items and not queue.deferred:
        print("- 今天没有到期的项。")
    for index, row in enumerate(queue.items, start=1):
        print(
            f"{index}. {row.label} · 过期 {row.overdue_days:.0f} 天"
            f"（间隔 {row.interval_days} 天）· 依赖 {row.dependents} · 分数 {row.score:.1f}"
        )
        if show_reasons:
            for reason in row.reasons:
                print(f"   - {reason}")
    if queue.deferred:
        print(f"…另有 {queue.deferred} 项到期，超出今日上限。")
    if queue.unschedulable:
        print("\n## 无法排期（已掌握但没有确认时间）")
        for row in queue.unschedulable:
            print(f"- {row.label}：{row.reason}")
    print(
        f"\n其余：未掌握 {queue.not_mastered} 项、未测 {queue.unassessed} 项 —— "
        "它们属于「该学什么」，不在这张表里。"
    )


def _queue_from_snapshot(path: Path, now: datetime | None, per_day: int):
    from ai.knowledge import derive_state
    from ai.knowledge_audit import parse_snapshot
    from ai.knowledge_review import build_review_queue

    payload = json.loads(path.read_text(encoding="utf-8"))
    items, edges, records, _space = parse_snapshot(payload)
    evidence = [record.evidence for record in records]
    state = derive_state(items, edges, evidence)
    return build_review_queue(
        state,
        items,
        edges,
        now or datetime.now(UTC),
        per_day=per_day,
    )


async def _queue_from_db(args: argparse.Namespace):
    from sqlalchemy import select

    from core.database import AsyncSessionLocal
    from models import Project
    from services import knowledge_review_service

    async with AsyncSessionLocal() as db:
        try:
            project_id = uuid.UUID(args.space)
        except ValueError:
            project_id = (
                await db.execute(
                    select(Project.id).where(Project.name == args.space).limit(1)
                )
            ).scalar_one_or_none()
        if project_id is None:
            raise SystemExit(f"找不到空间：{args.space!r}")
        return await knowledge_review_service.build_queue_out(
            db,
            project_id=project_id,
            user_id=uuid.UUID(args.user),
            now=args.now,
            per_day=args.limit,
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Print the Learner State review queue.")
    parser.add_argument("--snapshot", help="离线快照 JSON")
    parser.add_argument("--space", help="空间名或 uuid（数据库模式）")
    parser.add_argument("--user", help="学习者 uuid（数据库模式）")
    parser.add_argument("--now", type=datetime.fromisoformat, default=None)
    parser.add_argument("--limit", type=int, default=8)
    parser.add_argument("--no-reasons", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    if args.now is not None and args.now.tzinfo is None:
        args.now = args.now.replace(tzinfo=UTC)

    if args.snapshot:
        queue = _queue_from_snapshot(Path(args.snapshot), args.now, args.limit)
    elif args.space and args.user:
        queue = asyncio.run(_queue_from_db(args))
    else:
        parser.error("需要 --snapshot，或 --space 与 --user")

    if args.json:
        print(
            json.dumps(
                {
                    "generatedAt": queue.generated_at.isoformat(),
                    "items": [row.__dict__ for row in queue.items],
                    "unschedulable": [row.__dict__ for row in queue.unschedulable],
                    "notMastered": queue.not_mastered,
                    "unassessed": queue.unassessed,
                    "deferred": queue.deferred,
                    "dueTotal": queue.due_total,
                },
                ensure_ascii=False,
                default=str,
                indent=2,
            )
        )
    else:
        _print_queue(queue, show_reasons=not args.no_reasons)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
