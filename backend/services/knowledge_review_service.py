"""Review queue as a surface: rows -> derived state -> today's re-checks.

Thin on purpose. Everything that decides *what* is due lives in
`ai/knowledge_review.py` (pure, tested without a database), and everything that
knows how to read the three tables lives in `services/knowledge_service.py`. This
module only joins the two and shapes the wire contract, which is the smallest
amount of code a new surface needs.

It goes through `knowledge_service.compute_state` — the one derivation path every
consumer uses — rather than calling `derive_state` on its own rows. That is the
opposite of the audit module's choice, and for a reason: the audit must not write
anything, while this endpoint must agree exactly with what `/knowledge/brief` and
`/knowledge/structure` show in the same session. Agreeing with the product wins
over avoiding the counterexample write-back, which is channel ④'s normal read
behaviour.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from ai.knowledge import Edge, Item
from ai.knowledge_review import MAX_REVIEW_PER_DAY, build_review_queue
from schemas.knowledge import ReviewItemOut, ReviewQueueOut, UnschedulableOut
from services import knowledge_service


async def build_queue_out(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    user_id: uuid.UUID,
    now: datetime | None = None,
    per_day: int = MAX_REVIEW_PER_DAY,
) -> ReviewQueueOut:
    """Today's queue for one learner in one space.

    `compute_state` returns the ORM rows alongside the derived state so the queue
    can be assembled without a second read; that is why this function does not
    query anything itself.
    """
    state, _fringes, item_rows, edge_rows = await knowledge_service.compute_state(
        db, project_id=project_id, user_id=user_id
    )
    domain_items = [
        Item(id=str(row.id), label=row.label, active=row.status == "active")
        for row in item_rows
    ]
    domain_edges = [
        Edge(prerequisite_id=str(row.from_item_id), dependent_id=str(row.to_item_id))
        for row in edge_rows
    ]

    queue = build_review_queue(
        state,
        domain_items,
        domain_edges,
        now or datetime.now(UTC),
        per_day=per_day,
    )
    return ReviewQueueOut(
        project_id=project_id,
        generated_at=queue.generated_at,
        items=[
            ReviewItemOut(
                id=uuid.UUID(row.item_id),
                label=row.label,
                last_confirmed_at=row.last_confirmed_at,
                interval_days=row.interval_days,
                due_at=row.due_at,
                overdue_days=round(row.overdue_days, 1),
                dependents=row.dependents,
                difficulty=row.difficulty,
                score=round(row.score, 2),
                evidence_count=row.evidence_count,
                reasons=list(row.reasons),
            )
            for row in queue.items
        ],
        unschedulable=[
            UnschedulableOut(id=uuid.UUID(row.item_id), label=row.label, reason=row.reason)
            for row in queue.unschedulable
        ],
        not_mastered=queue.not_mastered,
        unassessed=queue.unassessed,
        deferred=queue.deferred,
        due_total=queue.due_total,
    )
