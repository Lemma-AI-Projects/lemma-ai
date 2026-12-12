"""P0's command line: audit Learner State, from the database or a snapshot.

`spirit plan/learner-state-design.html` §12 stage P0 asks for "数据审计 + 重放",
and its gate is a sentence, not a dashboard: *for every derived status, how many
records stand behind it and how long ago was it confirmed.* This prints that
sentence, then the per-item lines it is made of.

Two sources, one report:

    python scripts/learner_state_audit.py --space "AI for Math" --user <uuid>
    python scripts/learner_state_audit.py --all
    python scripts/learner_state_audit.py --snapshot dump.json       # no DB, no deps
    python scripts/learner_state_audit.py --space <uuid> --user <uuid> \\
        --dump-snapshot dump.json

**Snapshot mode is what makes a P0 number quotable.** The report is a pure
function of (items, edges, evidence, now), so the same snapshot plus the same
`--now` reproduces it byte for byte — the difference between a measurement and a
screenshot.

Nothing here writes to the database. The audit reads the three tables and derives
its own state; it does not go through `compute_state`, because that read path also
persists structure-revision counters.

Imports are deliberately lazy: `--snapshot` must work on a machine with no
SQLAlchemy, no asyncpg and no `ai` framework (see `ai/knowledge/PORTABLE.md`), and
a module-level import would take that away.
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

# Windows consoles default to a codepage that cannot encode the Chinese labels.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")

#: Mirrors `ai.knowledge_audit.REPLAY_EVENT_LIMIT`; restated because importing the
#: module is what snapshot mode must be able to postpone.
DEFAULT_REPLAY_LIMIT = 2000


def _print_report(report, *, show_items: int) -> None:
    print(f"# {report.space} — {report.generated_at.isoformat(timespec='seconds')}")
    for line in report.headline():
        print(f"- {line}")

    if report.findings:
        print("\n## 需要人看的事实")
        for finding in report.findings:
            print(f"- {finding}")

    if report.items:
        lines = sorted(
            report.items,
            key=lambda row: (row.value, -(row.evidence_count or 0), row.label),
        )
        shown = lines[:show_items] if show_items > 0 else lines
        print(f"\n## 逐项状态（{len(shown)}/{len(lines)}）")
        print("| 结论 | 来源 | 证据 | 距上次确认 | 项目 |")
        print("| --- | --- | --- | --- | --- |")
        for row in shown:
            age = "—" if row.days_since_confirmed is None else f"{row.days_since_confirmed:.0f}d"
            print(
                f"| {row.value} | {row.origin or '—'} | {row.evidence_count} | {age} | {row.label} |"
            )
    print()


async def _run_db(args: argparse.Namespace) -> int:
    from core.database import AsyncSessionLocal
    from services import knowledge_audit_service as audit_service

    async with AsyncSessionLocal() as db:
        if args.all:
            corpus = await audit_service.audit_corpus(
                db, now=args.now, max_scopes=args.max_scopes
            )
            if args.json:
                print(
                    json.dumps(
                        {
                            "generatedAt": corpus.generated_at.isoformat(),
                            "headline": corpus.headline(),
                            "scopes": [scope.to_dict() for scope in corpus.scopes],
                        },
                        ensure_ascii=False,
                        default=str,
                        indent=2,
                    )
                )
                return 0
            for line in corpus.headline():
                print(f"- {line}")
            print()
            for report in corpus.scopes:
                _print_report(report, show_items=args.items)
            return 0

        if args.space is None or args.user is None:
            print("需要 --space 与 --user（或使用 --all / --snapshot）", file=sys.stderr)
            return 2

        project_id = await _resolve_space(db, args.space)
        if project_id is None:
            print(f"找不到空间：{args.space!r}", file=sys.stderr)
            return 3
        try:
            user_id = uuid.UUID(args.user)
        except ValueError:
            print(f"--user 不是 uuid：{args.user!r}", file=sys.stderr)
            return 2

        if args.dump_snapshot:
            await _dump(db, project_id, user_id, Path(args.dump_snapshot))
            return 0

        report = await audit_service.audit_scope(
            db,
            project_id=project_id,
            user_id=user_id,
            now=args.now,
            replay_limit=args.replay_limit,
        )
        if args.json:
            print(json.dumps(report.to_dict(), ensure_ascii=False, default=str, indent=2))
        else:
            _print_report(report, show_items=args.items)
        return 0


async def _resolve_space(db, name_or_id: str) -> uuid.UUID | None:
    """A space by uuid, or by exact name. No fuzzy matching: an audit pointed at
    the wrong space produces a fully convincing report about nobody."""
    from sqlalchemy import select

    from models import Project

    try:
        return uuid.UUID(name_or_id)
    except ValueError:
        pass
    return (
        await db.execute(select(Project.id).where(Project.name == name_or_id).limit(1))
    ).scalar_one_or_none()


def _ref_key(response_ref: dict | None) -> str | None:
    """Same rule as `knowledge_audit_service.source_key`, kept in step by hand:
    the CLI must not import the service layer just to write a snapshot."""
    ref = response_ref or {}
    if ref.get("decisionId"):
        return f"decision:{ref['decisionId']}"
    if ref.get("kind") and ref.get("id"):
        return f"{ref['kind']}:{ref['id']}"
    return None


def _feature_value(features: dict, evidence_id, field: str):
    """A feature column, or None when this row has no feature row at all.

    Not `getattr(feature, field, None)` on a missing object: the whole point of the
    side table is that absence is a different statement from a falsy value, and a
    dump is the place that distinction is most easily lost.
    """
    feature = features.get(str(evidence_id))
    return getattr(feature, field) if feature is not None else None


async def _dump(db, project_id: uuid.UUID, user_id: uuid.UUID, path: Path) -> None:
    """Write a snapshot the offline path can replay. Read-only against the DB."""
    from services import knowledge_service

    items = await knowledge_service.list_items(db, project_id=project_id)
    edges = await knowledge_service.list_edges(db, project_id=project_id)
    evidence = await knowledge_service.list_evidence(
        db, project_id=project_id, user_id=user_id
    )
    # The P1 dimensions live in a side table; a dump without them would report
    # "no duplicate attempts" for a space that has plenty, and would hide every
    # transfer record. One query for the whole set.
    features = await knowledge_service.list_features(db, [row.id for row in evidence])
    payload = {
        "space": str(project_id),
        "items": [
            {"id": str(row.id), "label": row.label, "active": row.status == "active"}
            for row in items
        ],
        "edges": [
            {
                "prerequisite_id": str(row.from_item_id),
                "dependent_id": str(row.to_item_id),
                "confidence": row.confidence,
                "counterexample_count": row.counterexample_count,
            }
            for row in edges
        ],
        "evidence": [
            {
                "item_id": str(row.item_id) if row.item_id else None,
                "verdict": row.verdict,
                "tier": row.tier,
                "independent": row.independent,
                "hint_used": row.hint_used,
                "reasoning": row.reasoning,
                "created_at": row.created_at.isoformat() if row.created_at else None,
                # Provenance is what duplicate detection reads, so the snapshot
                # must carry it — a dump without it would make the duplicate rate
                # look like zero.
                "ref": _ref_key(row.response_ref),
                # Absent rather than defaulted when no feature row exists: "not
                # stated" must survive the round trip (see `parse_snapshot`).
                "attempt_no": _feature_value(features, row.id, "attempt_no"),
                "transfer": _feature_value(features, row.id, "transfer"),
                "elapsed_ms": _feature_value(features, row.id, "elapsed_ms"),
                "hint_level": _feature_value(features, row.id, "hint_level"),
            }
            for row in evidence
        ],
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"写出快照：{path}（{len(payload['evidence'])} 条证据）")


def _run_snapshot(args: argparse.Namespace) -> int:
    from ai.knowledge_audit import audit, parse_snapshot

    path = Path(args.snapshot)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"读不出快照：{exc}", file=sys.stderr)
        return 4
    try:
        items, edges, records, space = parse_snapshot(payload)
    except ValueError as exc:
        print(f"快照不合法：{exc}", file=sys.stderr)
        return 5

    report = audit(
        items,
        edges,
        records,
        space=args.space or space,
        now=args.now,
        replay_limit=args.replay_limit,
    )
    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, default=str, indent=2))
    else:
        _print_report(report, show_items=args.items)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit Learner State (P0).")
    parser.add_argument("--space", help="空间名或 uuid")
    parser.add_argument("--user", help="学习者 uuid")
    parser.add_argument("--all", action="store_true", help="审计所有有证据的作用域")
    parser.add_argument("--max-scopes", type=int, default=None)
    parser.add_argument("--snapshot", help="离线快照 JSON")
    parser.add_argument("--dump-snapshot", help="审计前先把作用域导出成快照")
    parser.add_argument("--now", type=datetime.fromisoformat, default=None, help="基准时间（ISO）")
    parser.add_argument("--replay-limit", type=int, default=DEFAULT_REPLAY_LIMIT)
    parser.add_argument("--items", type=int, default=40, help="逐项表最多打印几行，0 为全部")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    if args.now is not None and args.now.tzinfo is None:
        args.now = args.now.replace(tzinfo=UTC)

    if args.snapshot:
        return _run_snapshot(args)
    return asyncio.run(_run_db(args))


if __name__ == "__main__":
    raise SystemExit(main())
