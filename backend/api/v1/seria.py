"""Seria REST API: read state, projections, activate, checkpoint, patches, proposals, undo.

Mounted under `/projects/{project_id}/seria` alongside `/projects/{id}/goals`,
`/projects/{id}/trajectory`, and `/projects/{id}/knowledge` because Seria is
strictly Space-owned. Ownership is checked on every route via
`project_service.get_owned_project` (IDOR -> 404).

This thin router is the wiring boundary that injects registered teaching method
names (`ai.methods.method_names()`) into `backend/seria/`, keeping `seria/`
completely decoupled from `ai/`.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from ai.methods import method_names
from core.database import get_db
from core.security import CurrentUser, get_current_user
from schemas.seria import (
    SeriaActivateChunkIn,
    SeriaCheckpointChunkIn,
    SeriaCreateTrackIn,
    SeriaDetourIn,
    SeriaExpandIn,
    SeriaInitIn,
    SeriaManualPatchIn,
    SeriaPatchResultOut,
    SeriaProposalsOut,
    SeriaReplanCheckIn,
    SeriaReplanCheckOut,
    SeriaResolveProposalIn,
    SeriaResolveProposalOut,
    SeriaRevisionsOut,
    SeriaSnapshotOut,
    SeriaUndoIn,
)
from seria import (
    PatchBatchRequest,
    SeriaError,
    SeriaState,
    TransitionStatusPatch,
    ViewMode,
    commit_patches,
    compute_ready_frontier,
    detour_stack,
    list_proposals,
    list_revisions,
    load_state,
    project_for_view,
    resolve_proposal,
    rolling_horizon_status,
    undo_revision,
)
from services import project_service, seria_service

router = APIRouter(prefix="/projects", tags=["seria"])

_NOT_FOUND = HTTPException(
    status_code=status.HTTP_404_NOT_FOUND, detail="project_not_found"
)


async def _owned_or_404(
    db: AsyncSession, user: CurrentUser, project_id: uuid.UUID
) -> None:
    project = await project_service.get_owned_project(
        db, user_id=user.id, project_id=project_id
    )
    if project is None:
        raise _NOT_FOUND


def _to_http(exc: SeriaError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.to_detail())


async def _build_snapshot(
    db: AsyncSession, state: SeriaState
) -> SeriaSnapshotOut:
    pending = await list_proposals(
        db, space_id=state.space_id, status="pending"
    )
    ordered_tracks = sorted(state.tracks.values(), key=lambda t: t.id)
    ordered_chunks = sorted(
        state.chunks.values(), key=lambda c: (c.order_key, c.id)
    )
    return SeriaSnapshotOut(
        space_id=state.space_id,
        revision=state.revision,
        dirty_flags=list(state.dirty_flags),
        active_thread_id=state.active_thread_id,
        last_planned_at=state.last_planned_at,
        last_activity_at=state.last_activity_at,
        tracks=ordered_tracks,
        chunks=ordered_chunks,
        edges=list(state.edges),
        detour_stack=detour_stack(state),
        ready_frontier=compute_ready_frontier(state),
        horizon_status=rolling_horizon_status(state),
        pending_proposals=pending,
    )


@router.get("/{project_id}/seria", response_model=SeriaSnapshotOut)
async def get_seria(
    project_id: uuid.UUID,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SeriaSnapshotOut:
    """Return the Space's complete Seria snapshot (rev 0 if untouched)."""
    await _owned_or_404(db, current_user, project_id)
    state = await load_state(db, space_id=project_id, user_id=current_user.id)
    return await _build_snapshot(db, state)


@router.get("/{project_id}/seria/projections")
async def get_seria_projection(
    project_id: uuid.UUID,
    mode: ViewMode = Query("wandering"),
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return deterministic view projection for Grid, Canvas, or Wandering."""
    await _owned_or_404(db, current_user, project_id)
    state = await load_state(db, space_id=project_id, user_id=current_user.id)
    pending = await list_proposals(db, space_id=project_id, status="pending")
    return project_for_view(
        state, mode, pending_proposals_count=len(pending)
    )


@router.get("/{project_id}/seria/revisions", response_model=SeriaRevisionsOut)
async def get_seria_revisions(
    project_id: uuid.UUID,
    limit: int = Query(50, ge=1, le=200),
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SeriaRevisionsOut:
    """Audit ledger of Seria revisions (newest first)."""
    await _owned_or_404(db, current_user, project_id)
    revs = await list_revisions(db, space_id=project_id, limit=limit)
    return SeriaRevisionsOut(space_id=project_id, revisions=revs)


@router.post(
    "/{project_id}/seria/chunks/{chunk_id}/activate",
    response_model=SeriaPatchResultOut,
)
async def activate_chunk(
    project_id: uuid.UUID,
    chunk_id: str,
    body: SeriaActivateChunkIn,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SeriaPatchResultOut:
    """Enter or resume a `ready` / `paused` / `detoured` Chunk."""
    await _owned_or_404(db, current_user, project_id)
    req = PatchBatchRequest(
        expected_revision=body.expected_revision,
        actor="user",
        autonomy_level="user",
        trigger_kind="transition",
        reason=f"activate chunk {chunk_id}",
        patches=[
            TransitionStatusPatch(
                chunk_id=chunk_id,
                to_status="active",
                thread_id=body.thread_id,
            )
        ],
    )
    try:
        result, prop = await commit_patches(
            db,
            space_id=project_id,
            user_id=current_user.id,
            request=req,
            known_methods=method_names(),
        )
    except SeriaError as exc:
        raise _to_http(exc) from exc
    snap = await _build_snapshot(db, result.new_state)
    return SeriaPatchResultOut(
        applied=result.applied,
        revision=result.new_state.revision,
        escalated_to_proposal=result.escalated_to_proposal,
        proposal=prop,
        auto_returned_chunk_id=result.auto_returned_chunk_id,
        newly_ready_chunk_ids=result.newly_ready_chunk_ids,
        snapshot=snap,
    )


@router.post(
    "/{project_id}/seria/chunks/{chunk_id}/checkpoint",
    response_model=SeriaPatchResultOut,
)
async def checkpoint_chunk(
    project_id: uuid.UUID,
    chunk_id: str,
    body: SeriaCheckpointChunkIn,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SeriaPatchResultOut:
    """Save a resume cursor on an active Chunk (optionally pausing it)."""
    await _owned_or_404(db, current_user, project_id)
    req = PatchBatchRequest(
        expected_revision=body.expected_revision,
        actor="user",
        autonomy_level="user",
        trigger_kind="thread_exit" if body.pause else "transition",
        reason=f"checkpoint chunk {chunk_id}",
        patches=[
            TransitionStatusPatch(
                chunk_id=chunk_id,
                to_status="paused" if body.pause else "active",
                checkpoint=body.checkpoint,
            )
        ],
    )
    try:
        result, prop = await commit_patches(
            db,
            space_id=project_id,
            user_id=current_user.id,
            request=req,
            known_methods=method_names(),
        )
    except SeriaError as exc:
        raise _to_http(exc) from exc
    snap = await _build_snapshot(db, result.new_state)
    return SeriaPatchResultOut(
        applied=result.applied,
        revision=result.new_state.revision,
        escalated_to_proposal=result.escalated_to_proposal,
        proposal=prop,
        auto_returned_chunk_id=result.auto_returned_chunk_id,
        newly_ready_chunk_ids=result.newly_ready_chunk_ids,
        snapshot=snap,
    )


@router.post(
    "/{project_id}/seria/patches",
    response_model=SeriaPatchResultOut,
)
async def apply_seria_patches(
    project_id: uuid.UUID,
    body: SeriaManualPatchIn,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SeriaPatchResultOut:
    """Apply an atomic batch of Seria patches (manual edits, pins, transitions, etc.)."""
    await _owned_or_404(db, current_user, project_id)
    req = PatchBatchRequest(
        expected_revision=body.expected_revision,
        actor="user",
        autonomy_level="user",
        trigger_kind=body.trigger_kind,
        reason=body.reason,
        evidence_refs=body.evidence_refs,
        patches=body.patches,
        allow_l2_escalation=False,
    )
    try:
        result, prop = await commit_patches(
            db,
            space_id=project_id,
            user_id=current_user.id,
            request=req,
            known_methods=method_names(),
        )
    except SeriaError as exc:
        raise _to_http(exc) from exc
    snap = await _build_snapshot(db, result.new_state)
    return SeriaPatchResultOut(
        applied=result.applied,
        revision=result.new_state.revision,
        escalated_to_proposal=result.escalated_to_proposal,
        proposal=prop,
        auto_returned_chunk_id=result.auto_returned_chunk_id,
        newly_ready_chunk_ids=result.newly_ready_chunk_ids,
        snapshot=snap,
    )


@router.post(
    "/{project_id}/seria/proposals/{proposal_id}/resolve",
    response_model=SeriaResolveProposalOut,
)
async def resolve_seria_proposal(
    project_id: uuid.UUID,
    proposal_id: uuid.UUID,
    body: SeriaResolveProposalIn,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SeriaResolveProposalOut:
    """Accept or reject a pending L2 Seria proposal."""
    await _owned_or_404(db, current_user, project_id)
    try:
        proposal, result = await resolve_proposal(
            db,
            space_id=project_id,
            user_id=current_user.id,
            proposal_id=proposal_id,
            decision=body.decision,
            note=body.note,
            known_methods=method_names(),
        )
    except SeriaError as exc:
        raise _to_http(exc) from exc
    if result is not None:
        state = result.new_state
    else:
        state = await load_state(db, space_id=project_id, user_id=current_user.id)
    snap = await _build_snapshot(db, state)
    return SeriaResolveProposalOut(
        proposal=proposal,
        applied=result is not None and result.applied,
        revision=state.revision,
        snapshot=snap,
    )


@router.post(
    "/{project_id}/seria/revisions/{revision}/undo",
    response_model=SeriaPatchResultOut,
)
async def undo_seria_revision(
    project_id: uuid.UUID,
    revision: int,
    body: SeriaUndoIn | None = None,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SeriaPatchResultOut:
    """Undo a previous reversible revision by applying its stored inverse patches."""
    await _owned_or_404(db, current_user, project_id)
    reason = body.reason if body is not None else "user_undo"
    try:
        result = await undo_revision(
            db,
            space_id=project_id,
            user_id=current_user.id,
            target_revision=revision,
            reason=reason,
            known_methods=method_names(),
        )
    except SeriaError as exc:
        raise _to_http(exc) from exc
    snap = await _build_snapshot(db, result.new_state)
    return SeriaPatchResultOut(
        applied=result.applied,
        revision=result.new_state.revision,
        auto_returned_chunk_id=result.auto_returned_chunk_id,
        newly_ready_chunk_ids=result.newly_ready_chunk_ids,
        snapshot=snap,
    )


@router.post(
    "/{project_id}/seria/init",
    response_model=SeriaPatchResultOut,
)
async def init_seria(
    project_id: uuid.UUID,
    body: SeriaInitIn,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SeriaPatchResultOut:
    """Initialize a Space's Seria (`blank` zero-LLM Meta Chunk, `conversation`, or `onboarding`)."""
    await _owned_or_404(db, current_user, project_id)
    try:
        result = await seria_service.initialize_space_seria(
            db,
            space_id=project_id,
            user_id=current_user.id,
            mode=body.mode,
            goal_summary=body.goal_summary,
            starting_point=body.starting_point,
            plan_notes=body.plan_notes,
        )
    except SeriaError as exc:
        raise _to_http(exc) from exc
    snap = await _build_snapshot(db, result.new_state)
    return SeriaPatchResultOut(
        applied=result.applied,
        revision=result.new_state.revision,
        auto_returned_chunk_id=result.auto_returned_chunk_id,
        newly_ready_chunk_ids=result.newly_ready_chunk_ids,
        snapshot=snap,
    )


@router.post(
    "/{project_id}/seria/expand",
    response_model=SeriaPatchResultOut,
)
async def expand_seria(
    project_id: uuid.UUID,
    body: SeriaExpandIn | None = None,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SeriaPatchResultOut:
    """Lazily expand the next (or specified) unexpanded far-horizon milestone."""
    await _owned_or_404(db, current_user, project_id)
    milestone_id = body.milestone_id if body is not None else None
    try:
        result = await seria_service.expand_space_seria(
            db,
            space_id=project_id,
            user_id=current_user.id,
            milestone_id=milestone_id,
            trigger_kind="manual",
        )
    except SeriaError as exc:
        raise _to_http(exc) from exc
    snap = await _build_snapshot(db, result.new_state)
    return SeriaPatchResultOut(
        applied=result.applied,
        revision=result.new_state.revision,
        auto_returned_chunk_id=result.auto_returned_chunk_id,
        newly_ready_chunk_ids=result.newly_ready_chunk_ids,
        snapshot=snap,
    )


@router.get("/{project_id}/seria/proposals", response_model=SeriaProposalsOut)
async def get_seria_proposals(
    project_id: uuid.UUID,
    status_filter: str = Query("pending", alias="status"),
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SeriaProposalsOut:
    """List pending (or all) L2 proposals for this Space."""
    await _owned_or_404(db, current_user, project_id)
    proposals = await list_proposals(
        db,
        space_id=project_id,
        status=None if status_filter == "all" else status_filter,
    )
    return SeriaProposalsOut(space_id=project_id, proposals=proposals)


@router.post(
    "/{project_id}/seria/detour",
    response_model=SeriaPatchResultOut,
)
async def push_seria_detour(
    project_id: uuid.UUID,
    body: SeriaDetourIn,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SeriaPatchResultOut:
    """Plan and push 1-2 focused remedial Detour Chunks onto the active Leaf Chunk."""
    await _owned_or_404(db, current_user, project_id)
    try:
        result, prop = await seria_service.trigger_detour(
            db,
            space_id=project_id,
            user_id=current_user.id,
            confusion_summary=body.confusion_summary,
            target_chunk_id=body.target_chunk_id,
            kp_ref=body.kp_ref,
            evidence_refs=body.evidence_refs,
            thread_id=body.thread_id,
        )
    except SeriaError as exc:
        raise _to_http(exc) from exc
    snap = await _build_snapshot(db, result.new_state)
    return SeriaPatchResultOut(
        applied=result.applied,
        revision=result.new_state.revision,
        escalated_to_proposal=result.escalated_to_proposal,
        proposal=prop,
        auto_returned_chunk_id=result.auto_returned_chunk_id,
        newly_ready_chunk_ids=result.newly_ready_chunk_ids,
        snapshot=snap,
    )


@router.post(
    "/{project_id}/seria/tracks",
    response_model=SeriaPatchResultOut,
)
async def create_seria_track(
    project_id: uuid.UUID,
    body: SeriaCreateTrackIn,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SeriaPatchResultOut:
    """Create a secondary `exploration` or `review` track (bounded by V11 <= 3)."""
    await _owned_or_404(db, current_user, project_id)
    try:
        result, prop = await seria_service.create_space_track(
            db,
            space_id=project_id,
            user_id=current_user.id,
            kind=body.kind,
            title=body.title,
            priority=body.priority,
            initial_chunks=body.initial_chunks or None,
            actor="user",
        )
    except SeriaError as exc:
        raise _to_http(exc) from exc
    snap = await _build_snapshot(db, result.new_state)
    return SeriaPatchResultOut(
        applied=result.applied,
        revision=result.new_state.revision,
        escalated_to_proposal=result.escalated_to_proposal,
        proposal=prop,
        auto_returned_chunk_id=result.auto_returned_chunk_id,
        newly_ready_chunk_ids=result.newly_ready_chunk_ids,
        snapshot=snap,
    )


@router.post(
    "/{project_id}/seria/replan/check",
    response_model=SeriaReplanCheckOut,
)
async def check_seria_replan(
    project_id: uuid.UUID,
    body: SeriaReplanCheckIn | None = None,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SeriaReplanCheckOut:
    """Run the Zero-LLM offline precheck gate (and optionally execute EXPAND / REPLAN)."""
    await _owned_or_404(db, current_user, project_id)
    dry_run = body.dry_run if body is not None else False
    ignore_grace = body.ignore_grace if body is not None else False
    try:
        outcome = await seria_service.run_offline_replan_for_space(
            db,
            space_id=project_id,
            user_id=current_user.id,
            force_ignore_grace=ignore_grace,
            dry_run=dry_run,
        )
    except SeriaError as exc:
        raise _to_http(exc) from exc
    state = await load_state(db, space_id=project_id, user_id=current_user.id)
    snap = await _build_snapshot(db, state)
    return SeriaReplanCheckOut(
        decision=outcome.decision,
        reason=outcome.reason,
        llm_called=outcome.llm_called,
        applied=outcome.applied,
        escalated_to_proposal=outcome.escalated_to_proposal,
        dirty_flags_cleared=outcome.dirty_flags_cleared,
        revision=state.revision,
        proposal=outcome.proposal,
        target_track_ids=outcome.target_track_ids,
        snapshot=snap,
    )
