"""Read-only PostgreSQL loader & portable JSON snapshot serializer for Seria P4.

Never mutates any database table. Follows `scripts/learner_state_audit.py`:
snapshot files let any engineer reproduce an audit report byte-for-byte on a
machine with no Postgres connection.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path

from evals.seria.types import EvidenceOutcomeSample, SpaceAuditSnapshot


def dump_snapshot(snapshot: SpaceAuditSnapshot, path: str | Path) -> Path:
    """Serialize a `SpaceAuditSnapshot` to deterministic UTF-8 JSON."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        snapshot.model_dump_json(indent=2),
        encoding="utf-8",
    )
    return target


def load_snapshot(path: str | Path) -> SpaceAuditSnapshot:
    """Load a `SpaceAuditSnapshot` from JSON (zero DB / SQLAlchemy imports)."""
    raw = Path(path).read_text(encoding="utf-8")
    return SpaceAuditSnapshot.model_validate_json(raw)


async def load_space_snapshot_from_db(
    db,
    *,
    space_id: uuid.UUID,
    user_id: uuid.UUID,
    revision_limit: int = 2000,
) -> SpaceAuditSnapshot:
    """Read-only SELECT of one Space's Seria ledger, proposals, chunks & evidence."""
    from sqlalchemy import select

    from models import KnowledgeEvidence, KnowledgeItem, Project
    from models.seria import (
        SeriaChunkRow,
        SeriaProposalRow,
        SeriaRevisionRow,
        SeriaSpace,
    )
    from seria.store import _row_to_chunk, _row_to_proposal, _row_to_revision

    space_name = (
        await db.execute(
            select(Project.name).where(
                Project.id == space_id, Project.user_id == user_id
            )
        )
    ).scalar_one_or_none()
    if space_name is None:
        raise ValueError(f"space {space_id} not found for user {user_id}")

    space_row = (
        await db.execute(
            select(SeriaSpace).where(
                SeriaSpace.space_id == space_id,
                SeriaSpace.user_id == user_id,
            )
        )
    ).scalar_one_or_none()

    rev_rows = (
        await db.execute(
            select(SeriaRevisionRow)
            .where(SeriaRevisionRow.space_id == space_id)
            .order_by(SeriaRevisionRow.revision.asc())
            .limit(revision_limit)
        )
    ).scalars().all()

    prop_rows = (
        await db.execute(
            select(SeriaProposalRow)
            .where(SeriaProposalRow.space_id == space_id)
            .order_by(SeriaProposalRow.created_at.asc())
        )
    ).scalars().all()

    chunk_rows = (
        await db.execute(
            select(SeriaChunkRow)
            .where(SeriaChunkRow.space_id == space_id)
            .order_by(SeriaChunkRow.order_key.asc(), SeriaChunkRow.id.asc())
        )
    ).scalars().all()

    item_rows = (
        await db.execute(
            select(KnowledgeItem.id, KnowledgeItem.label).where(
                KnowledgeItem.project_id == space_id
            )
        )
    ).all()
    label_by_id = {row[0]: row[1] for row in item_rows}

    ev_rows = (
        await db.execute(
            select(KnowledgeEvidence)
            .where(
                KnowledgeEvidence.project_id == space_id,
                KnowledgeEvidence.user_id == user_id,
            )
            .order_by(KnowledgeEvidence.created_at.asc())
            .limit(revision_limit)
        )
    ).scalars().all()

    evidence_outcomes = [
        EvidenceOutcomeSample(
            item_id=str(ev.item_id) if ev.item_id is not None else "",
            item_label=label_by_id.get(ev.item_id, "") if ev.item_id else "",
            verdict=ev.verdict,  # type: ignore[arg-type]
            independent=bool(ev.independent),
            created_at=ev.created_at,
        )
        for ev in ev_rows
    ]

    return SpaceAuditSnapshot(
        space_id=space_id,
        user_id=user_id,
        space_name=space_name,
        captured_at=datetime.now(UTC),
        current_revision=space_row.revision if space_row is not None else 0,
        revisions=[_row_to_revision(r) for r in rev_rows],
        proposals=[_row_to_proposal(p) for p in prop_rows],
        chunks=[_row_to_chunk(c) for c in chunk_rows],
        evidence_outcomes=evidence_outcomes,
    )
