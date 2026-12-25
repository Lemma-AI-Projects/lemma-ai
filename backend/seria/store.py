"""SQLAlchemy async persistence layer for the Seria kernel.

Concurrency & consistency discipline:
- Every mutating call begins with `SELECT ... FOR UPDATE` on `seria_spaces`
  (creating the root row lazily on first touch for an owned Space).
- Loads the full Space graph into a pure `SeriaState`, delegates all validation
  and state computation to `seria.engine.apply_patches`, and only then syncs
  changes atomically to Postgres in the same transaction.
- Writes an append-only row into `seria_revisions` (with `inverse_patches_json`)
  on every applied revision; routes L2 escalations into `seria_proposals`.
- Zero LLM imports.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import TypeAdapter
from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from models.seria import (
    SeriaChunkEdgeRow,
    SeriaChunkRow,
    SeriaProposalRow,
    SeriaRevisionRow,
    SeriaSpace,
    SeriaTrackRow,
)
from seria.engine import apply_patches, build_undo_request
from seria.errors import (
    ProposalNotFoundError,
    ProposalStateError,
    RevisionNotFoundError,
)
from seria.types import (
    DEFAULT_ACTIVE_GRACE_MINUTES,
    ApplyResult,
    Checkpoint,
    CompletionSpec,
    DirtyFlag,
    PatchBatchRequest,
    ProposalDraft,
    ProposalRecord,
    RevisionRecord,
    SeriaChunk,
    SeriaEdge,
    SeriaPatch,
    SeriaState,
    SeriaTrack,
)

_PATCH_LIST_ADAPTER = TypeAdapter(list[SeriaPatch])


def _row_to_track(row: SeriaTrackRow) -> SeriaTrack:
    return SeriaTrack(
        id=row.id,
        kind=row.kind,  # type: ignore[arg-type]
        title=row.title,
        status=row.status,  # type: ignore[arg-type]
        priority=row.priority,  # type: ignore[arg-type]
    )


def _row_to_chunk(row: SeriaChunkRow) -> SeriaChunk:
    return SeriaChunk(
        id=row.id,
        track_id=row.track_id,
        parent_id=row.parent_id,
        detour_of=row.detour_of,
        order_key=row.order_key,
        chunk_kind=row.chunk_kind,  # type: ignore[arg-type]
        is_composite=row.is_composite,
        title=row.title,
        objective=row.objective,
        status=row.status,  # type: ignore[arg-type]
        origin=row.origin,  # type: ignore[arg-type]
        priority=row.priority,  # type: ignore[arg-type]
        pinned_by_user=row.pinned_by_user,
        method_hint=row.method_hint,
        presentation_kind=row.presentation_kind,  # type: ignore[arg-type]
        horizon_tier=row.horizon_tier,  # type: ignore[arg-type]
        kp_refs=list(row.kp_refs_json or []),
        source_refs=list(row.source_refs_json or []),
        completion_spec=(
            CompletionSpec.model_validate(row.completion_spec_json)
            if row.completion_spec_json is not None
            else None
        ),
        checkpoint=(
            Checkpoint.model_validate(row.checkpoint_json)
            if row.checkpoint_json is not None
            else None
        ),
        payload=dict(row.payload_json or {}),
        created_revision=row.created_revision,
        updated_revision=row.updated_revision,
    )


def _row_to_revision(row: SeriaRevisionRow) -> RevisionRecord:
    return RevisionRecord(
        space_id=row.space_id,
        revision=row.revision,
        actor=row.actor,  # type: ignore[arg-type]
        autonomy_level=row.autonomy_level,  # type: ignore[arg-type]
        trigger_kind=row.trigger_kind,  # type: ignore[arg-type]
        reason=row.reason,
        evidence_refs=list(row.evidence_refs_json or []),
        patches=list(row.patches_json or []),
        inverse_patches=list(row.inverse_patches_json or []),
        undone_by_revision=row.undone_by_revision,
        created_at=row.created_at,
    )


def _row_to_proposal(row: SeriaProposalRow) -> ProposalRecord:
    return ProposalRecord(
        id=row.id,
        space_id=row.space_id,
        base_revision=row.base_revision,
        status=row.status,  # type: ignore[arg-type]
        actor=row.actor,  # type: ignore[arg-type]
        summary=row.summary,
        reason=row.reason,
        patches=list(row.patches_json or []),
        evidence_refs=list(row.evidence_refs_json or []),
        resolution_note=row.resolution_note,
        applied_revision=row.applied_revision,
        created_at=row.created_at,
        resolved_at=row.resolved_at,
    )


async def _ensure_space_row(
    db: AsyncSession,
    *,
    space_id: uuid.UUID,
    user_id: uuid.UUID,
    for_update: bool,
) -> SeriaSpace:
    stmt = select(SeriaSpace).where(SeriaSpace.space_id == space_id)
    if for_update:
        stmt = stmt.with_for_update()
    row = (await db.execute(stmt)).scalar_one_or_none()
    if row is not None:
        return row

    # Lazily provision the root row (savepoint handles concurrent first writes).
    try:
        async with db.begin_nested():
            row = SeriaSpace(space_id=space_id, user_id=user_id, revision=0)
            db.add(row)
            await db.flush()
    except IntegrityError:
        pass

    row = (await db.execute(stmt)).scalar_one()
    return row


async def _load_graph(
    db: AsyncSession,
    *,
    space_row: SeriaSpace,
) -> SeriaState:
    space_id = space_row.space_id
    track_rows = (
        await db.execute(
            select(SeriaTrackRow).where(SeriaTrackRow.space_id == space_id)
        )
    ).scalars().all()
    chunk_rows = (
        await db.execute(
            select(SeriaChunkRow).where(SeriaChunkRow.space_id == space_id)
        )
    ).scalars().all()
    edge_rows = (
        await db.execute(
            select(SeriaChunkEdgeRow).where(SeriaChunkEdgeRow.space_id == space_id)
        )
    ).scalars().all()

    return SeriaState(
        space_id=space_row.space_id,
        user_id=space_row.user_id,
        revision=space_row.revision,
        dirty_flags=list(space_row.dirty_flags_json or []),  # type: ignore[arg-type]
        last_planned_at=space_row.last_planned_at,
        last_activity_at=space_row.last_activity_at,
        active_thread_id=space_row.active_thread_id,
        tracks={r.id: _row_to_track(r) for r in track_rows},
        chunks={r.id: _row_to_chunk(r) for r in chunk_rows},
        edges=[
            SeriaEdge(
                before_id=r.before_id,
                after_id=r.after_id,
                edge_kind=r.edge_kind,  # type: ignore[arg-type]
            )
            for r in edge_rows
        ],
    )


async def _persist_state(
    db: AsyncSession,
    *,
    space_row: SeriaSpace,
    old_state: SeriaState,
    new_state: SeriaState,
    revision_record: RevisionRecord,
) -> None:
    space_id = new_state.space_id
    space_row.revision = new_state.revision
    space_row.dirty_flags_json = list(new_state.dirty_flags)
    space_row.last_planned_at = new_state.last_planned_at
    space_row.last_activity_at = new_state.last_activity_at
    space_row.active_thread_id = new_state.active_thread_id

    # Upsert tracks (tracks are never physically deleted).
    existing_tracks = {
        r.id: r
        for r in (
            await db.execute(
                select(SeriaTrackRow).where(SeriaTrackRow.space_id == space_id)
            )
        ).scalars().all()
    }
    for tid, track in new_state.tracks.items():
        row = existing_tracks.get(tid)
        if row is None:
            db.add(
                SeriaTrackRow(
                    space_id=space_id,
                    id=track.id,
                    kind=track.kind,
                    title=track.title,
                    status=track.status,
                    priority=track.priority,
                )
            )
        else:
            row.kind = track.kind
            row.title = track.title
            row.status = track.status
            row.priority = track.priority

    # Flush new tracks before chunks referencing them.
    await db.flush()

    existing_chunks = {
        r.id: r
        for r in (
            await db.execute(
                select(SeriaChunkRow).where(SeriaChunkRow.space_id == space_id)
            )
        ).scalars().all()
    }
    for cid, chunk in new_state.chunks.items():
        comp_json = (
            chunk.completion_spec.model_dump(mode="json")
            if chunk.completion_spec is not None
            else None
        )
        cp_json = (
            chunk.checkpoint.model_dump(mode="json")
            if chunk.checkpoint is not None
            else None
        )
        row = existing_chunks.get(cid)
        if row is None:
            db.add(
                SeriaChunkRow(
                    space_id=space_id,
                    id=chunk.id,
                    track_id=chunk.track_id,
                    parent_id=chunk.parent_id,
                    detour_of=chunk.detour_of,
                    order_key=chunk.order_key,
                    chunk_kind=chunk.chunk_kind,
                    is_composite=chunk.is_composite,
                    title=chunk.title,
                    objective=chunk.objective,
                    status=chunk.status,
                    origin=chunk.origin,
                    priority=chunk.priority,
                    pinned_by_user=chunk.pinned_by_user,
                    method_hint=chunk.method_hint,
                    presentation_kind=chunk.presentation_kind,
                    horizon_tier=chunk.horizon_tier,
                    kp_refs_json=list(chunk.kp_refs),
                    source_refs_json=list(chunk.source_refs),
                    completion_spec_json=comp_json,
                    checkpoint_json=cp_json,
                    payload_json=dict(chunk.payload),
                    created_revision=chunk.created_revision,
                    updated_revision=chunk.updated_revision,
                )
            )
        else:
            old_chunk = old_state.chunks.get(cid)
            if old_chunk != chunk:
                row.track_id = chunk.track_id
                row.parent_id = chunk.parent_id
                row.detour_of = chunk.detour_of
                row.order_key = chunk.order_key
                row.chunk_kind = chunk.chunk_kind
                row.is_composite = chunk.is_composite
                row.title = chunk.title
                row.objective = chunk.objective
                row.status = chunk.status
                row.origin = chunk.origin
                row.priority = chunk.priority
                row.pinned_by_user = chunk.pinned_by_user
                row.method_hint = chunk.method_hint
                row.presentation_kind = chunk.presentation_kind
                row.horizon_tier = chunk.horizon_tier
                row.kp_refs_json = list(chunk.kp_refs)
                row.source_refs_json = list(chunk.source_refs)
                row.completion_spec_json = comp_json
                row.checkpoint_json = cp_json
                row.payload_json = dict(chunk.payload)
                row.updated_revision = chunk.updated_revision

    await db.flush()

    # Sync edges (replace delta cleanly).
    old_edges = {(e.before_id, e.after_id): e.edge_kind for e in old_state.edges}
    new_edges = {(e.before_id, e.after_id): e.edge_kind for e in new_state.edges}
    if old_edges != new_edges:
        for before_id, after_id in set(old_edges) - set(new_edges):
            await db.execute(
                delete(SeriaChunkEdgeRow).where(
                    SeriaChunkEdgeRow.space_id == space_id,
                    SeriaChunkEdgeRow.before_id == before_id,
                    SeriaChunkEdgeRow.after_id == after_id,
                )
            )
        for (before_id, after_id), kind in new_edges.items():
            if (before_id, after_id) not in old_edges:
                db.add(
                    SeriaChunkEdgeRow(
                        space_id=space_id,
                        before_id=before_id,
                        after_id=after_id,
                        edge_kind=kind,
                    )
                )

    # Append immutable revision audit entry.
    db.add(
        SeriaRevisionRow(
            space_id=space_id,
            revision=revision_record.revision,
            actor=revision_record.actor,
            autonomy_level=revision_record.autonomy_level,
            trigger_kind=revision_record.trigger_kind,
            reason=revision_record.reason,
            evidence_refs_json=list(revision_record.evidence_refs),
            patches_json=list(revision_record.patches),
            inverse_patches_json=list(revision_record.inverse_patches),
        )
    )


# ---------- Public Store API -------------------------------------------------


async def load_state(
    db: AsyncSession,
    *,
    space_id: uuid.UUID,
    user_id: uuid.UUID,
) -> SeriaState:
    """Read-only snapshot of a Space's Seria (empty rev 0 if not yet initialized)."""
    row = (
        await db.execute(
            select(SeriaSpace).where(SeriaSpace.space_id == space_id)
        )
    ).scalar_one_or_none()
    if row is None:
        return SeriaState(space_id=space_id, user_id=user_id, revision=0)
    return await _load_graph(db, space_row=row)


async def list_proposals(
    db: AsyncSession,
    *,
    space_id: uuid.UUID,
    status: str | None = None,
) -> list[ProposalRecord]:
    stmt = (
        select(SeriaProposalRow)
        .where(SeriaProposalRow.space_id == space_id)
        .order_by(SeriaProposalRow.created_at.desc())
    )
    if status is not None:
        stmt = stmt.where(SeriaProposalRow.status == status)
    rows = (await db.execute(stmt)).scalars().all()
    return [_row_to_proposal(r) for r in rows]


async def list_revisions(
    db: AsyncSession,
    *,
    space_id: uuid.UUID,
    limit: int = 50,
) -> list[RevisionRecord]:
    rows = (
        await db.execute(
            select(SeriaRevisionRow)
            .where(SeriaRevisionRow.space_id == space_id)
            .order_by(SeriaRevisionRow.revision.desc())
            .limit(limit)
        )
    ).scalars().all()
    return [_row_to_revision(r) for r in rows]


async def commit_patches(
    db: AsyncSession,
    *,
    space_id: uuid.UUID,
    user_id: uuid.UUID,
    request: PatchBatchRequest,
    known_methods: Collection[str] | None = None,
) -> tuple[ApplyResult, ProposalRecord | None]:
    """Lock the Space row, validate/apply `request`, and commit atomically.

    If `request.allow_l2_escalation=True` and the pure kernel escalates the
    batch to L2, creates and commits a `pending` row in `seria_proposals` and
    returns `(result, proposal_record)` without incrementing `revision`.
    """
    space_row = await _ensure_space_row(
        db, space_id=space_id, user_id=user_id, for_update=True
    )
    old_state = await _load_graph(db, space_row=space_row)

    result = apply_patches(
        old_state,
        request,
        known_methods=known_methods,
    )

    if result.escalated_to_proposal and result.proposal_draft is not None:
        draft = result.proposal_draft
        prop_row = SeriaProposalRow(
            space_id=space_id,
            base_revision=draft.base_revision,
            status="pending",
            actor=draft.actor,
            summary=draft.summary,
            reason=draft.reason,
            patches_json=list(draft.patches),
            evidence_refs_json=list(draft.evidence_refs),
        )
        db.add(prop_row)
        await db.commit()
        await db.refresh(prop_row)
        return result, _row_to_proposal(prop_row)

    assert result.revision_record is not None
    await _persist_state(
        db,
        space_row=space_row,
        old_state=old_state,
        new_state=result.new_state,
        revision_record=result.revision_record,
    )
    await db.commit()
    return result, None


async def create_proposal(
    db: AsyncSession,
    *,
    space_id: uuid.UUID,
    user_id: uuid.UUID,
    draft: ProposalDraft,
) -> tuple[ProposalRecord, bool]:
    """Persist a pending L2 proposal (idempotent on identical pending patches).

    Returns `(proposal_record, created)` so repeated triggers do not spam the
    learner's proposal inbox with duplicates.
    """
    await _ensure_space_row(
        db, space_id=space_id, user_id=user_id, for_update=True
    )
    existing_pending = (
        await db.execute(
            select(SeriaProposalRow)
            .where(
                SeriaProposalRow.space_id == space_id,
                SeriaProposalRow.status == "pending",
            )
            .order_by(SeriaProposalRow.created_at.desc())
        )
    ).scalars().all()
    for row in existing_pending:
        if list(row.patches_json or []) == list(draft.patches):
            return _row_to_proposal(row), False

    prop_row = SeriaProposalRow(
        space_id=space_id,
        base_revision=draft.base_revision,
        status="pending",
        actor=draft.actor,
        summary=draft.summary,
        reason=draft.reason,
        patches_json=list(draft.patches),
        evidence_refs_json=list(draft.evidence_refs),
    )
    db.add(prop_row)
    await db.commit()
    await db.refresh(prop_row)
    return _row_to_proposal(prop_row), True


async def resolve_proposal(
    db: AsyncSession,
    *,
    space_id: uuid.UUID,
    user_id: uuid.UUID,
    proposal_id: uuid.UUID,
    decision: str,
    note: str | None = None,
    known_methods: Collection[str] | None = None,
) -> tuple[ProposalRecord, ApplyResult | None]:
    """Accept or reject a pending L2 proposal under the Space row lock."""
    space_row = await _ensure_space_row(
        db, space_id=space_id, user_id=user_id, for_update=True
    )
    prop_row = (
        await db.execute(
            select(SeriaProposalRow)
            .where(
                SeriaProposalRow.id == proposal_id,
                SeriaProposalRow.space_id == space_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if prop_row is None:
        raise ProposalNotFoundError(f"proposal {proposal_id} not found")
    if prop_row.status != "pending":
        raise ProposalStateError(
            f"proposal {proposal_id} is already {prop_row.status!r}"
        )

    now = datetime.now(UTC)
    if decision == "reject":
        prop_row.status = "rejected"
        prop_row.resolution_note = note
        prop_row.resolved_at = now
        await db.commit()
        await db.refresh(prop_row)
        return _row_to_proposal(prop_row), None

    if decision != "accept":
        raise ProposalStateError(f"unsupported proposal decision {decision!r}")

    old_state = await _load_graph(db, space_row=space_row)
    patches = _PATCH_LIST_ADAPTER.validate_python(prop_row.patches_json)
    apply_req = PatchBatchRequest(
        expected_revision=old_state.revision,
        actor=prop_row.actor,  # type: ignore[arg-type]
        autonomy_level="L2",
        trigger_kind="proposal_accept",
        reason=prop_row.reason,
        evidence_refs=list(prop_row.evidence_refs_json or []),
        patches=patches,
        approved_proposal=True,
        allow_l2_escalation=False,
    )
    result = apply_patches(
        old_state, apply_req, known_methods=known_methods, now=now
    )
    assert result.revision_record is not None
    await _persist_state(
        db,
        space_row=space_row,
        old_state=old_state,
        new_state=result.new_state,
        revision_record=result.revision_record,
    )
    prop_row.status = "accepted"
    prop_row.resolution_note = note
    prop_row.applied_revision = result.new_state.revision
    prop_row.resolved_at = now
    await db.commit()
    await db.refresh(prop_row)
    return _row_to_proposal(prop_row), result


async def undo_revision(
    db: AsyncSession,
    *,
    space_id: uuid.UUID,
    user_id: uuid.UUID,
    target_revision: int,
    reason: str = "user_undo",
    known_methods: Collection[str] | None = None,
) -> ApplyResult:
    """Undo a previous reversible revision by applying its stored inverse patches."""
    space_row = await _ensure_space_row(
        db, space_id=space_id, user_id=user_id, for_update=True
    )
    rev_row = (
        await db.execute(
            select(SeriaRevisionRow)
            .where(
                SeriaRevisionRow.space_id == space_id,
                SeriaRevisionRow.revision == target_revision,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if rev_row is None:
        raise RevisionNotFoundError(f"revision {target_revision} not found")

    old_state = await _load_graph(db, space_row=space_row)
    undo_req = build_undo_request(
        old_state, _row_to_revision(rev_row), reason=reason
    )
    result = apply_patches(old_state, undo_req, known_methods=known_methods)
    assert result.revision_record is not None

    await _persist_state(
        db,
        space_row=space_row,
        old_state=old_state,
        new_state=result.new_state,
        revision_record=result.revision_record,
    )
    rev_row.undone_by_revision = result.new_state.revision
    await db.commit()
    return result


async def mark_space_dirty(
    db: AsyncSession,
    *,
    space_id: uuid.UUID,
    user_id: uuid.UUID,
    flags: Sequence[DirtyFlag],
    create_if_missing: bool = False,
) -> list[DirtyFlag]:
    """Idempotently append dirty flags on `seria_spaces` without bumping revision.

    When `create_if_missing` is False (default for cross-service hooks like
    Goal updates), untouched Spaces without a `seria_spaces` row are left alone.
    """
    if not flags:
        return []
    if create_if_missing:
        space_row = await _ensure_space_row(
            db, space_id=space_id, user_id=user_id, for_update=True
        )
    else:
        space_row = (
            await db.execute(
                select(SeriaSpace)
                .where(SeriaSpace.space_id == space_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if space_row is None:
            return []

    current: list[str] = list(space_row.dirty_flags_json or [])
    changed = False
    for flag in flags:
        if flag not in current:
            current.append(flag)
            changed = True
    if changed:
        space_row.dirty_flags_json = current
        await db.commit()
    return list(current)  # type: ignore[return-value]


async def clear_space_dirty_flags(
    db: AsyncSession,
    *,
    space_id: uuid.UUID,
    user_id: uuid.UUID,
    expected_revision: int,
    planned_at: datetime | None = None,
) -> bool:
    """Clear stale dirty flags on a NO_OP offline precheck without bumping revision.

    Returns False if the Space's revision changed concurrently so the caller
    never wipes fresh flags produced by an overlapping live session.
    """
    space_row = (
        await db.execute(
            select(SeriaSpace)
            .where(
                SeriaSpace.space_id == space_id,
                SeriaSpace.user_id == user_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if space_row is None or space_row.revision != expected_revision:
        return False
    space_row.dirty_flags_json = []
    space_row.last_planned_at = planned_at or datetime.now(UTC)
    await db.commit()
    return True


async def list_dirty_candidate_spaces(
    db: AsyncSession,
    *,
    now: datetime | None = None,
    grace_minutes: int = DEFAULT_ACTIVE_GRACE_MINUTES,
    limit: int = 20,
) -> list[tuple[uuid.UUID, uuid.UUID]]:
    """Return `(space_id, user_id)` pairs that have dirty flags and are idle past grace."""
    ts = now or datetime.now(UTC)
    cutoff = ts - timedelta(minutes=grace_minutes)
    rows = (
        await db.execute(
            select(SeriaSpace.space_id, SeriaSpace.user_id)
            .where(
                func.jsonb_array_length(SeriaSpace.dirty_flags_json) > 0,
                or_(
                    SeriaSpace.last_activity_at.is_(None),
                    SeriaSpace.last_activity_at <= cutoff,
                ),
            )
            .order_by(SeriaSpace.updated_at.asc())
            .limit(limit)
        )
    ).all()
    return [(row[0], row[1]) for row in rows]


async def count_offline_replans_today(
    db: AsyncSession,
    *,
    space_id: uuid.UUID,
    now: datetime | None = None,
) -> int:
    """Count today's (UTC) offline replan revisions + offline proposals for daily cap."""
    ts = now or datetime.now(UTC)
    day_start = ts.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)

    rev_count = (
        await db.execute(
            select(func.count())
            .select_from(SeriaRevisionRow)
            .where(
                SeriaRevisionRow.space_id == space_id,
                SeriaRevisionRow.trigger_kind == "offline_replan",
                SeriaRevisionRow.created_at >= day_start,
            )
        )
    ).scalar_one()

    prop_count = (
        await db.execute(
            select(func.count())
            .select_from(SeriaProposalRow)
            .where(
                SeriaProposalRow.space_id == space_id,
                SeriaProposalRow.actor == "offline_replan",
                SeriaProposalRow.created_at >= day_start,
            )
        )
    ).scalar_one()

    return int(rev_count or 0) + int(prop_count or 0)
