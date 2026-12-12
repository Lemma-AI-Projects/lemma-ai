"""Read-only audit of Learner State scopes, plus the corpus view.

This module is the adapter `ai/knowledge_audit.py` deliberately is not: it knows
that evidence lives in Postgres, that a space is a `projects` row, and that
`response_ref` is a JSONB bag.

**It never writes, and that is a feature with a reason.** The natural shortcut is
`knowledge_service.compute_state`, which is what every production read uses — but
that function also persists channel ④'s counterexample counts (`revise` raises
them). An audit that quietly bumped a structure-revision counter would be able to
prove its own point by changing the data, so this reads the three tables directly
and calls `derive_state` itself. The consequence is stated where it matters: the
audit measures the structure **as it is stored**, not a replayed history of
revisions.

The corpus view is deliberately arithmetic rather than pooled inference. Two
spaces have two different prerequisite orders, so pooling their replay into one
AUC would be comparing two instruments as if they were one — the roll-up sums
counts and averages the Brier by evaluated events, and says that ECE and AUC stay
per scope.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai.knowledge import Edge, EdgeConfidence, Evidence, Item, Tier, Verdict
from ai.knowledge_audit import (
    REPLAY_EVENT_LIMIT,
    AuditRecord,
    AuditReport,
    audit,
)
from models import (
    KnowledgeEdge,
    KnowledgeEvidence,
    KnowledgeEvidenceFeature,
    KnowledgeItem,
    Project,
)
from services import knowledge_service

#: `response_ref` keys, read in this order. A *step* is the strongest identifier
#: available: the Coordinator's decision id names exactly one prompting step, so
#: two rows sharing it are one step written twice. Falls back to the generic
#: `{kind, id}` the write-door documents, then to nothing — never to a guess.
REF_DECISION = "decisionId"
REF_KIND = "kind"
REF_ID = "id"


def source_key(response_ref: dict[str, Any] | None) -> str | None:
    """The source step a row names, as a comparable string, or None.

    `None` means "this row does not say where it came from", which is a fact the
    report counts (`ref_missing`) rather than a value to invent.
    """
    ref = response_ref or {}
    decision = ref.get(REF_DECISION)
    if decision:
        return f"decision:{decision}"
    kind, identifier = ref.get(REF_KIND), ref.get(REF_ID)
    if kind and identifier:
        return f"{kind}:{identifier}"
    return None


def to_records(
    evidence: list[KnowledgeEvidence],
    features: dict[str, KnowledgeEvidenceFeature] | None = None,
) -> list[AuditRecord]:
    """ORM rows -> audit records, preserving everything the derivation reads.

    Two things must survive this translation, and both were learned the hard way:
    `response_ref` (or duplicate detection sees nothing) and the feature row
    (`attempt_no` — without it the audit's own derivation collapses nothing and then
    *reports* that nothing was collapsed, while `compute_state` collapsed a row. A
    false "0 duplicates" is worse than no number at all).
    """
    lookup = features or {}
    records: list[AuditRecord] = []
    for row in evidence:
        feature = lookup.get(str(row.id))
        records.append(
            AuditRecord(
                evidence=Evidence(
                    # A row with no item names no topic; the empty id keeps it in
                    # the counts and out of every item's, which is what
                    # `EvidenceProfile.off_item` reports.
                    item_id=str(row.item_id) if row.item_id is not None else "",
                    verdict=Verdict(row.verdict),
                    tier=Tier(row.tier),
                    independent=row.independent,
                    hint_used=row.hint_used,
                    reasoning=row.reasoning,
                    created_at=row.created_at,
                    attempt_no=feature.attempt_no if feature else None,
                    transfer=feature.transfer if feature else None,
                    elapsed_ms=feature.elapsed_ms if feature else None,
                    hint_level=feature.hint_level if feature else None,
                ),
                ref_key=source_key(row.response_ref),
            )
        )
    return records


def to_domain_structure(
    items: list[KnowledgeItem], edges: list[KnowledgeEdge]
) -> tuple[list[Item], list[Edge]]:
    """Same mapping `knowledge_service.to_domain` performs, without the evidence.

    Reused rather than restated in spirit: the one thing that must not drift is
    `counterexample_count` / `confidence`, because dropping either would change
    which edges `revise` would retire, and therefore what the audit is measuring.
    """
    domain_edges = [
        Edge(
            prerequisite_id=str(row.from_item_id),
            dependent_id=str(row.to_item_id),
            counterexample_count=row.counterexample_count,
            confidence=EdgeConfidence(row.confidence),
        )
        for row in edges
    ]
    return knowledge_service.to_domain(items, edges, [])[0], domain_edges


async def audit_scope(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    user_id: uuid.UUID,
    now: datetime | None = None,
    replay_limit: int = REPLAY_EVENT_LIMIT,
) -> AuditReport:
    """One scope: one space, one learner. Read-only, no commit anywhere."""
    items = await knowledge_service.list_items(db, project_id=project_id)
    edges = await knowledge_service.list_edges(db, project_id=project_id)
    evidence = await knowledge_service.list_evidence(
        db, project_id=project_id, user_id=user_id
    )
    features = await knowledge_service.list_features(db, [row.id for row in evidence])
    domain_items, domain_edges = to_domain_structure(items, edges)

    project = (
        await db.execute(select(Project.name).where(Project.id == project_id))
    ).scalar_one_or_none()

    return audit(
        domain_items,
        domain_edges,
        to_records(evidence, features),
        space=project or str(project_id),
        now=now,
        replay_limit=replay_limit,
    )


async def list_scopes(db: AsyncSession) -> list[tuple[uuid.UUID, uuid.UUID]]:
    """Every (space, learner) pair that ever produced evidence.

    Read off `knowledge_evidence` rather than `projects`, because a space with no
    records is a scope whose report would be all zeros — honest, and useless as a
    work queue. The corpus view is about what actually exists.
    """
    rows = await db.execute(
        select(KnowledgeEvidence.project_id, KnowledgeEvidence.user_id)
        .distinct()
        .order_by(KnowledgeEvidence.project_id)
    )
    return [(row[0], row[1]) for row in rows]


@dataclass
class CorpusReport:
    """Every scope, plus the sums and the one number that can be pooled.

    `replay_brier_all` is weighted by evaluated events, not averaged over scopes:
    a scope with three events must not weigh the same as one with three hundred.
    ECE and AUC stay out of the roll-up because they are properties of one
    predictor on one population — see the module docstring.
    """

    scopes: list[AuditReport] = field(default_factory=list)
    generated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @property
    def items_active(self) -> int:
        return sum(scope.structure.items_active for scope in self.scopes)

    @property
    def evidence_total(self) -> int:
        return sum(scope.evidence.total for scope in self.scopes)

    @property
    def assessed(self) -> int:
        return sum(scope.coverage.assessed for scope in self.scopes)

    @property
    def stale(self) -> int:
        return sum(scope.staleness.stale for scope in self.scopes)

    @property
    def events(self) -> int:
        return sum(scope.replay.events for scope in self.scopes)

    @property
    def evaluated(self) -> int:
        return sum(scope.replay.evaluated for scope in self.scopes)

    @property
    def replay_brier_all(self) -> float | None:
        weighted = [
            (scope.replay.brier_all, scope.replay.events)
            for scope in self.scopes
            if scope.replay.brier_all is not None and scope.replay.events
        ]
        total = sum(weight for _value, weight in weighted)
        if not total:
            return None
        return sum(value * weight for value, weight in weighted) / total

    def headline(self) -> list[str]:
        empty = [scope for scope in self.scopes if scope.evidence.total == 0]
        silent = [scope for scope in self.scopes if scope.coverage.assessed == 0]
        return [
            f"范围：{len(self.scopes)} 个（空间 × 学习者）作用域，"
            f"{self.items_active} 个在用知识点，{self.evidence_total} 条证据。",
            f"覆盖：已判定 {self.assessed} 项，其中 {self.stale} 项已过 90 天未确认。",
            f"重放：{self.events} 个事件、可判 {self.evaluated}；"
            f"可汇总的 Brier（按事件数加权）{_share(self.replay_brier_all)}。",
            f"注意：{len(empty)} 个作用域没有任何证据，{len(silent)} 个作用域一项都没判定 —— "
            "这是冷启动的形状，不是失败。",
        ]


async def audit_corpus(
    db: AsyncSession,
    *,
    now: datetime | None = None,
    replay_limit: int = REPLAY_EVENT_LIMIT,
    max_scopes: int | None = None,
) -> CorpusReport:
    """Every scope that has evidence. `max_scopes` bounds a first exploratory run.

    Deliberately sequential: each scope costs two queries and an O(n²) replay, and
    a Promise.all over 200 of those would exhaust the pool long before it finished
    (the engine is capped at 5 connections on purpose — see `core/database.py`).
    """
    moment = now or datetime.now(UTC)
    pairs = await list_scopes(db)
    if max_scopes is not None:
        pairs = pairs[:max_scopes]
    reports = [
        await audit_scope(
            db, project_id=project_id, user_id=user_id, now=moment, replay_limit=replay_limit
        )
        for project_id, user_id in pairs
    ]
    return CorpusReport(scopes=reports, generated_at=moment)


def _share(value: float | None) -> str:
    """Three decimals, or a dash. A bare 0.12962962962962962 in a headline reads as
    a level of precision this sample cannot support."""
    return "—" if value is None else f"{value:.3f}"
