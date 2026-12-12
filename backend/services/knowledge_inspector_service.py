"""The read-only item inspector: why this item is where it is.

`learner-state-design.html` §11 asks for `GET /spaces/{id}/state/items/{item_id}`
and §06's state card is its UI: value, how many records, how old, where from, and
"查看依据". Everything needed has existed since Phase 1 — `/knowledge/structure`
already returns the whole derivation — but a whole-space response cannot answer
"why is *this* still unassessed" without the caller re-deriving. This module is
that answer for one item.

Three things it deliberately does:

* **Separates counted from uncounted.** The most common support question is "I
  answered it, why didn't it change?" — a hint-assisted success, a tier-C row, or a
  lone rubric judgement. Listing them separately, with `counted=false`, is the
  honest answer; a single list would look like the system ignored the record.
* **Shows the neighbours.** "Not mastered" is usually a fact about a prerequisite
  or a dependent, so both are listed with their own values rather than left to be
  looked up.
* **Says when it cannot schedule.** A mastered-but-inferred item has no clock;
  `review.reason` states that instead of returning a null that reads like "not due".

Read-only, and not by oversight: §12 puts a read-only inspector in P1 and the
correction channel (`POST /state/correct`) later. A user override that writes
evidence needs its own model of what an objection is worth, or "我有异议" becomes a
way to move a state by asserting.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from ai.knowledge import StateValue, is_evidence_admissible
from ai.knowledge_audit import STALE_AFTER
from ai.knowledge_review import interval_for
from schemas.knowledge import (
    ItemDetailOut,
    ItemEvidenceOut,
    ItemNeighborOut,
    ItemReviewOut,
    KnowledgeItemOut,
)
from services import knowledge_service


def _evidence_out(row, feature, *, counted: bool) -> ItemEvidenceOut:
    return ItemEvidenceOut(
        id=row.id,
        verdict=row.verdict,
        tier=row.tier,
        independent=row.independent,
        hint_used=row.hint_used,
        reasoning=row.reasoning,
        created_at=row.created_at,
        counted=counted,
        attempt_no=feature.attempt_no if feature else None,
        transfer=feature.transfer if feature else None,
        elapsed_ms=feature.elapsed_ms if feature else None,
        hint_level=feature.hint_level if feature else None,
    )


def _review_out(status, now: datetime) -> ItemReviewOut:
    """When this item is due, or the reason it cannot be.

    Mirrors `ai/knowledge_review.build_review_queue` for a single item rather than
    calling it, because the queue intentionally skips items that are not due and
    this surface has to say *when* they will be.
    """
    if status is None or status.value is StateValue.UNASSESSED:
        return ItemReviewOut(schedulable=False, reason="还没有结论，谈不上复习")
    if status.value is StateValue.NOT_MASTERED:
        return ItemReviewOut(schedulable=False, reason="还没掌握，属于「该学什么」而不是复习")
    if status.last_confirmed_at is None:
        return ItemReviewOut(schedulable=False, reason="由先修关系推出，没有确认时间，无法排期")

    confirmed = (
        status.last_confirmed_at
        if status.last_confirmed_at.tzinfo is not None
        else status.last_confirmed_at.replace(tzinfo=UTC)
    )
    interval = interval_for(status.evidence_count)
    due_at = confirmed + timedelta(days=interval)
    overdue = (now - due_at).total_seconds() / 86400.0
    age = (now - confirmed).total_seconds() / 86400.0
    return ItemReviewOut(
        schedulable=True,
        interval_days=interval,
        due_at=due_at,
        overdue_days=round(overdue, 1) if overdue > 0 else 0.0,
        stale=age * 86400 > STALE_AFTER.total_seconds(),
        reason=None,
    )


async def build_item_detail(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    user_id: uuid.UUID,
    item_id: uuid.UUID,
    now: datetime | None = None,
) -> ItemDetailOut | None:
    """One item's state and its support. None when the item is not in this space.

    Returning None (rather than raising) keeps the ownership check and the
    existence check as two separate 404s at the route, which is where the IDOR rule
    already lives.
    """
    moment = now or datetime.now(UTC)
    state, _fringes, item_rows, edge_rows = await knowledge_service.compute_state(
        db, project_id=project_id, user_id=user_id
    )
    row = next((candidate for candidate in item_rows if candidate.id == item_id), None)
    if row is None:
        return None

    evidence = await knowledge_service.list_evidence(
        db, project_id=project_id, user_id=user_id
    )
    features = await knowledge_service.list_features(db, [r.id for r in evidence])
    mine = [r for r in evidence if r.item_id == item_id]

    labels = {str(item.id): item.label for item in item_rows}
    values = {str(key): status.value.value for key, status in state.statuses.items()}

    counted: list[ItemEvidenceOut] = []
    uncounted: list[ItemEvidenceOut] = []
    for record in mine:
        feature = features.get(str(record.id))
        decision = is_evidence_admissible(_as_evidence(record, feature))
        target = counted if decision else uncounted
        target.append(_evidence_out(record, feature, counted=decision))

    prerequisites = [
        ItemNeighborOut(
            id=edge.from_item_id,
            label=labels.get(str(edge.from_item_id), str(edge.from_item_id)),
            value=values.get(str(edge.from_item_id), "unassessed"),
        )
        for edge in edge_rows
        if edge.to_item_id == item_id
    ]
    dependents = [
        ItemNeighborOut(
            id=edge.to_item_id,
            label=labels.get(str(edge.to_item_id), str(edge.to_item_id)),
            value=values.get(str(edge.to_item_id), "unassessed"),
        )
        for edge in edge_rows
        if edge.from_item_id == item_id
    ]
    violations = [
        (uuid.UUID(edge.prerequisite_id), uuid.UUID(edge.dependent_id))
        for edge in state.violations
        if item_id in (edge.prerequisite_id, edge.dependent_id)
    ]

    status = state.statuses.get(str(item_id))
    return ItemDetailOut(
        project_id=project_id,
        item=KnowledgeItemOut(
            id=row.id,
            project_id=row.project_id,
            label=row.label,
            kind=row.kind,
            origin=row.origin,
            status=row.status,
            source_ref=row.source_ref,
        ),
        value=status.value.value if status else "unassessed",
        origin=status.origin.value if status and status.origin else None,
        evidence_count=status.evidence_count if status else 0,
        last_confirmed_at=status.last_confirmed_at if status else None,
        evidence=sorted(counted, key=lambda row: row.created_at, reverse=True),
        uncounted=sorted(uncounted, key=lambda row: row.created_at, reverse=True),
        prerequisites=prerequisites,
        dependents=dependents,
        violations=violations,
        review=_review_out(status, moment),
        generated_at=moment,
    )


def _as_evidence(record, feature):
    """The domain record for one ORM row, reusing the service's own translation so
    the `counted` flag cannot disagree with what the fold actually did."""
    return knowledge_service.to_domain([], [], [record], {str(record.id): feature} if feature else {})[2][0]
