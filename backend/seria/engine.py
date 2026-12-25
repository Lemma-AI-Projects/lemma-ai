"""Pure functional Seria Patch Engine (apply_patches + deterministic undo).

Given `(old_state, PatchBatchRequest)`, computes the candidate `new_state`,
exact `inverse_patches` (which are themselves legal `SeriaPatch` objects),
detour rebounds, prerequisite unlocks, and runs all 12 Zero-Trust invariants
before returning `ApplyResult`. Never touches I/O or LLMs.
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import UTC, datetime
from typing import Any

from seria.detour import resolve_detour_completion
from seria.errors import (
    ChunkNotFoundError,
    SeriaValidationError,
    StaleRevisionError,
    TrackNotFoundError,
    UndoNotAllowedError,
    ValidationViolation,
)
from seria.frontier import reconcile_readiness, rolling_horizon_status
from seria.fsm import is_terminal
from seria.types import (
    ApplyResult,
    ArchiveMilestonePatch,
    AppendChunksPatch,
    ChunkDraft,
    ChunkMetaUpdate,
    ChunkStatus,
    CreateTrackPatch,
    InsertAfterPatch,
    PatchBatchRequest,
    ProposalDraft,
    PushDetourPatch,
    ReorderChunksPatch,
    RevisionRecord,
    SeriaChunk,
    SeriaEdge,
    SeriaPatch,
    SeriaState,
    SeriaTrack,
    SetPinPatch,
    TransitionStatusPatch,
    UpdateChunkMetaPatch,
    new_chunk_id,
    new_track_id,
)
from seria.validator import validate_transition

_ORDER_STEP = 1000


def _next_order_key(state: SeriaState, track_id: str) -> int:
    keys = [c.order_key for c in state.chunks.values() if c.track_id == track_id]
    return (max(keys) + _ORDER_STEP) if keys else _ORDER_STEP


def _materialize_draft(
    draft: ChunkDraft,
    *,
    track_id: str,
    order_key: int,
    revision: int,
    parent_id: str | None = None,
    detour_of: str | None = None,
    default_status: ChunkStatus | None = None,
) -> SeriaChunk:
    chunk_id = (draft.id.strip() if draft.id else "") or new_chunk_id()
    is_composite = draft.is_composite or draft.chunk_kind == "milestone_group"
    if draft.status is not None:
        status: ChunkStatus = draft.status
    elif default_status is not None:
        status = default_status
    elif is_composite and draft.horizon_tier == "far":
        status = "draft"
    else:
        status = "queued"

    return SeriaChunk(
        id=chunk_id,
        track_id=track_id,
        parent_id=parent_id,
        detour_of=detour_of,
        order_key=order_key,
        chunk_kind=draft.chunk_kind,
        is_composite=is_composite,
        title=draft.title,
        objective=draft.objective,
        status=status,
        origin=draft.origin,
        priority=draft.priority,
        pinned_by_user=draft.pinned_by_user,
        method_hint=draft.method_hint,
        presentation_kind=draft.presentation_kind,
        horizon_tier=draft.horizon_tier,
        kp_refs=list(draft.kp_refs),
        source_refs=list(draft.source_refs),
        completion_spec=draft.completion_spec,
        checkpoint=None,
        payload=dict(draft.payload),
        created_revision=revision,
        updated_revision=revision,
    )


def _dump_patch(patch: SeriaPatch) -> dict[str, Any]:
    """Serialize a patch for revisions/proposals without injecting unset nulls."""
    if isinstance(patch, UpdateChunkMetaPatch):
        return {
            "op": patch.op,
            "chunk_id": patch.chunk_id,
            "patch_fields": patch.patch_fields.model_dump(
                mode="json", exclude_unset=True
            ),
        }
    return patch.model_dump(mode="json")


def _add_dirty_flag(state: SeriaState, flag: str) -> None:
    if flag not in state.dirty_flags:
        state.dirty_flags.append(flag)  # type: ignore[arg-type]


def apply_patches(
    state: SeriaState,
    request: PatchBatchRequest,
    *,
    known_methods: Collection[str] | None = None,
    now: datetime | None = None,
) -> ApplyResult:
    """Deterministically validate and apply a batch of patches to `state`."""
    if request.expected_revision != state.revision:
        raise StaleRevisionError(request.expected_revision, state.revision)

    ts = now or datetime.now(UTC)
    next_rev = state.revision + 1
    new_state = state.copy_deep()

    touched_near: set[str] = set()
    pinned_touched: set[str] = set()
    created_track_ids: list[str] = []
    explicit_transitions: list[tuple[str, str, str]] = []
    inverse_patches: list[SeriaPatch] = []
    newly_ready: list[str] = []
    auto_returned_chunk_id: str | None = None

    for patch in request.patches:
        if isinstance(patch, CreateTrackPatch):
            tid = (patch.track_id.strip() if patch.track_id else "") or new_track_id()
            if tid in new_state.tracks:
                raise SeriaValidationError(
                    [
                        ValidationViolation(
                            rule="V11_TRACK_DUPLICATE",
                            track_id=tid,
                            message=f"track {tid!r} already exists",
                        )
                    ]
                )
            new_state.tracks[tid] = SeriaTrack(
                id=tid,
                kind=patch.kind,
                title=patch.title,
                status="active",
                priority=patch.priority,
            )
            created_track_ids.append(tid)

        elif isinstance(patch, AppendChunksPatch):
            if patch.track_id not in new_state.tracks:
                raise TrackNotFoundError(f"track {patch.track_id!r} not found")
            if patch.parent_id is not None and patch.parent_id not in new_state.chunks:
                raise ChunkNotFoundError(f"parent chunk {patch.parent_id!r} not found")

            base_order = _next_order_key(new_state, patch.track_id)
            created_ids: list[str] = []
            for idx, draft in enumerate(patch.chunks):
                chunk = _materialize_draft(
                    draft,
                    track_id=patch.track_id,
                    order_key=base_order + idx * _ORDER_STEP,
                    revision=next_rev,
                    parent_id=patch.parent_id,
                )
                if chunk.id in new_state.chunks:
                    raise SeriaValidationError(
                        [
                            ValidationViolation(
                                rule="V04_DUPLICATE_CHUNK_ID",
                                chunk_id=chunk.id,
                                message=f"chunk id {chunk.id!r} already exists",
                            )
                        ]
                    )
                new_state.chunks[chunk.id] = chunk
                created_ids.append(chunk.id)
                if chunk.horizon_tier == "near" and not chunk.is_composite:
                    touched_near.add(chunk.id)

            for edge in patch.edges:
                new_state.edges.append(edge.model_copy())

            # Inverse of adding unstarted chunks: mark them skipped (never hard delete).
            for cid in reversed(created_ids):
                inverse_patches.append(
                    TransitionStatusPatch(chunk_id=cid, to_status="skipped")
                )

        elif isinstance(patch, InsertAfterPatch):
            anchor = new_state.chunks.get(patch.anchor_chunk_id)
            if anchor is None:
                raise ChunkNotFoundError(
                    f"anchor chunk {patch.anchor_chunk_id!r} not found"
                )
            track_id = anchor.track_id
            # Build contiguous order sequence with inserted items right after anchor.
            track_chunks = sorted(
                (c for c in new_state.chunks.values() if c.track_id == track_id),
                key=lambda c: (c.order_key, c.id),
            )
            anchor_idx = next(
                i for i, c in enumerate(track_chunks) if c.id == anchor.id
            )
            # Touching order right next to pinned items is fine unless a pinned
            # item's relative order with existing items changes (we only shift keys).
            created_chunks: list[SeriaChunk] = []
            for draft in patch.chunks:
                chunk = _materialize_draft(
                    draft,
                    track_id=track_id,
                    order_key=0,
                    revision=next_rev,
                    parent_id=anchor.parent_id,
                )
                if chunk.id in new_state.chunks:
                    raise SeriaValidationError(
                        [
                            ValidationViolation(
                                rule="V04_DUPLICATE_CHUNK_ID",
                                chunk_id=chunk.id,
                                message=f"chunk id {chunk.id!r} already exists",
                            )
                        ]
                    )
                new_state.chunks[chunk.id] = chunk
                created_chunks.append(chunk)
                if chunk.horizon_tier == "near" and not chunk.is_composite:
                    touched_near.add(chunk.id)

            rebuilt = (
                track_chunks[: anchor_idx + 1]
                + created_chunks
                + track_chunks[anchor_idx + 1 :]
            )
            # Only update order_key on non-terminal chunks so frozen past never moves.
            # If anchor itself is terminal, place newly inserted chunks strictly after it.
            prev_key = anchor.order_key
            for idx, item in enumerate(rebuilt):
                if idx <= anchor_idx:
                    continue
                if is_terminal(item.status):
                    prev_key = max(prev_key, item.order_key)
                    continue
                next_key = prev_key + _ORDER_STEP
                item.order_key = next_key
                item.updated_revision = next_rev
                prev_key = next_key

            for edge in patch.edges:
                new_state.edges.append(edge.model_copy())

            for chunk in reversed(created_chunks):
                inverse_patches.append(
                    TransitionStatusPatch(chunk_id=chunk.id, to_status="skipped")
                )

        elif isinstance(patch, PushDetourPatch):
            target = new_state.chunks.get(patch.target_chunk_id)
            if target is None:
                raise ChunkNotFoundError(
                    f"detour target chunk {patch.target_chunk_id!r} not found"
                )
            if target.is_composite:
                raise SeriaValidationError(
                    [
                        ValidationViolation(
                            rule="V06_ACTIVE_AND_DETOUR_LIMITS",
                            chunk_id=target.id,
                            message="cannot push detour onto a composite chunk",
                        )
                    ]
                )
            if target.status != "active":
                raise SeriaValidationError(
                    [
                        ValidationViolation(
                            rule="V03_ILLEGAL_TRANSITION",
                            chunk_id=target.id,
                            message=(
                                f"push_detour requires target chunk to be 'active', "
                                f"got {target.status!r}"
                            ),
                        )
                    ]
                )

            # Suspend target chunk to `detoured`, preserving/updating checkpoint.
            explicit_transitions.append((target.id, target.status, "detoured"))
            target.status = "detoured"
            if patch.checkpoint is not None:
                target.checkpoint = patch.checkpoint.model_copy(deep=True)
            target.updated_revision = next_rev

            base_order = _next_order_key(new_state, target.track_id)
            created_detour_ids: list[str] = []
            prev_detour_id: str | None = None
            for idx, draft in enumerate(patch.detour_chunks):
                # First detour chunk becomes active immediately; subsequent steps
                # queue behind it via prerequisite edges.
                detour_status: ChunkStatus = "active" if idx == 0 else "queued"
                d_chunk = _materialize_draft(
                    draft.model_copy(update={"origin": "remedial_detour"}),
                    track_id=target.track_id,
                    order_key=base_order + idx * _ORDER_STEP,
                    revision=next_rev,
                    parent_id=None,
                    detour_of=target.id,
                    default_status=detour_status,
                )
                if d_chunk.id in new_state.chunks:
                    raise SeriaValidationError(
                        [
                            ValidationViolation(
                                rule="V04_DUPLICATE_CHUNK_ID",
                                chunk_id=d_chunk.id,
                                message=f"chunk id {d_chunk.id!r} already exists",
                            )
                        ]
                    )
                if idx == 0 and target.checkpoint and target.checkpoint.thread_id:
                    d_chunk.checkpoint = d_chunk.checkpoint or target.checkpoint.model_copy(
                        update={"step_index": 0, "summary": "", "saved_at": ts}
                    )
                new_state.chunks[d_chunk.id] = d_chunk
                created_detour_ids.append(d_chunk.id)
                if d_chunk.horizon_tier == "near":
                    touched_near.add(d_chunk.id)
                if prev_detour_id is not None:
                    new_state.edges.append(
                        SeriaEdge(
                            before_id=prev_detour_id,
                            after_id=d_chunk.id,
                            edge_kind="prerequisite",
                        )
                    )
                prev_detour_id = d_chunk.id

            # Undoing a detour skips all pushed detour chunks, which triggers
            # `resolve_detour_completion` and automatically rebounds `target` -> active!
            for cid in reversed(created_detour_ids):
                inverse_patches.append(
                    TransitionStatusPatch(chunk_id=cid, to_status="skipped")
                )

        elif isinstance(patch, UpdateChunkMetaPatch):
            chunk = new_state.chunks.get(patch.chunk_id)
            if chunk is None:
                raise ChunkNotFoundError(f"chunk {patch.chunk_id!r} not found")
            if chunk.pinned_by_user:
                pinned_touched.add(chunk.id)
            updates = patch.patch_fields.model_dump(exclude_unset=True)
            _nullable_meta_fields = frozenset({"method_hint", "completion_spec"})
            prior_fields: dict[str, Any] = {}
            for field_name, new_val in updates.items():
                if new_val is None and field_name not in _nullable_meta_fields:
                    raise SeriaValidationError(
                        [
                            ValidationViolation(
                                rule="V08_NEAR_HORIZON_CONTRACT",
                                chunk_id=chunk.id,
                                message=f"field {field_name!r} cannot be set to null",
                            )
                        ]
                    )
                prior_fields[field_name] = getattr(chunk, field_name)
                setattr(chunk, field_name, new_val)
            chunk.updated_revision = next_rev
            if chunk.horizon_tier == "near" and not chunk.is_composite:
                touched_near.add(chunk.id)
            if prior_fields:
                inverse_patches.append(
                    UpdateChunkMetaPatch(
                        chunk_id=chunk.id,
                        patch_fields=ChunkMetaUpdate.model_validate(prior_fields),
                    )
                )

        elif isinstance(patch, ReorderChunksPatch):
            if patch.track_id not in new_state.tracks:
                raise TrackNotFoundError(f"track {patch.track_id!r} not found")
            if len(set(patch.ordered_ids)) != len(patch.ordered_ids):
                raise SeriaValidationError(
                    [
                        ValidationViolation(
                            rule="V04_DUPLICATE_REORDER",
                            track_id=patch.track_id,
                            message="ordered_ids contains duplicate chunk ids",
                        )
                    ]
                )
            target_chunks: list[SeriaChunk] = []
            for cid in patch.ordered_ids:
                ch = new_state.chunks.get(cid)
                if ch is None:
                    raise ChunkNotFoundError(f"chunk {cid!r} not found")
                if ch.track_id != patch.track_id:
                    raise SeriaValidationError(
                        [
                            ValidationViolation(
                                rule="V05_TREE_DEPTH_EXCEEDED",
                                chunk_id=cid,
                                track_id=patch.track_id,
                                message=f"chunk {cid!r} does not belong to track {patch.track_id!r}",
                            )
                        ]
                    )
                target_chunks.append(ch)

            old_order = [
                c.id
                for c in sorted(target_chunks, key=lambda c: (c.order_key, c.id))
            ]
            old_keys = sorted(c.order_key for c in target_chunks)
            # Ensure strictly increasing keys if keys were tied.
            if len(set(old_keys)) != len(old_keys):
                base = min(old_keys) if old_keys else _ORDER_STEP
                old_keys = [base + i * _ORDER_STEP for i in range(len(target_chunks))]

            for new_idx, cid in enumerate(patch.ordered_ids):
                ch = new_state.chunks[cid]
                if old_order[new_idx] != cid:
                    if ch.pinned_by_user:
                        pinned_touched.add(cid)
                    if ch.horizon_tier == "near" and not ch.is_composite:
                        touched_near.add(cid)
                if ch.order_key != old_keys[new_idx]:
                    ch.order_key = old_keys[new_idx]
                    ch.updated_revision = next_rev

            if old_order != list(patch.ordered_ids):
                inverse_patches.append(
                    ReorderChunksPatch(
                        track_id=patch.track_id, ordered_ids=old_order
                    )
                )

        elif isinstance(patch, SetPinPatch):
            if request.actor != "user":
                raise SeriaValidationError(
                    [
                        ValidationViolation(
                            rule="V07_PINNED_PROTECTED",
                            chunk_id=patch.chunk_id,
                            message="only user actor may set or clear pinned_by_user",
                        )
                    ]
                )
            chunk = new_state.chunks.get(patch.chunk_id)
            if chunk is None:
                raise ChunkNotFoundError(f"chunk {patch.chunk_id!r} not found")
            prev_pin = chunk.pinned_by_user
            chunk.pinned_by_user = patch.pinned
            chunk.updated_revision = next_rev
            if prev_pin != patch.pinned:
                inverse_patches.append(
                    SetPinPatch(chunk_id=chunk.id, pinned=prev_pin)
                )

        elif isinstance(patch, TransitionStatusPatch):
            chunk = new_state.chunks.get(patch.chunk_id)
            if chunk is None:
                raise ChunkNotFoundError(f"chunk {patch.chunk_id!r} not found")
            old_status = chunk.status
            if chunk.pinned_by_user and patch.to_status == "skipped":
                pinned_touched.add(chunk.id)
            explicit_transitions.append((chunk.id, old_status, patch.to_status))
            chunk.status = patch.to_status
            if patch.checkpoint is not None:
                chunk.checkpoint = patch.checkpoint.model_copy(deep=True)
            elif patch.thread_id is not None and patch.to_status == "active":
                if chunk.checkpoint is not None:
                    chunk.checkpoint = chunk.checkpoint.model_copy(
                        update={"thread_id": patch.thread_id}
                    )
                else:
                    chunk.checkpoint = None
                new_state.active_thread_id = patch.thread_id
            if patch.checkpoint is not None and patch.checkpoint.thread_id is not None:
                new_state.active_thread_id = patch.checkpoint.thread_id

            chunk.updated_revision = next_rev
            if patch.to_status in ("completed", "skipped"):
                _, returned_id = resolve_detour_completion(new_state.chunks, chunk.id)
                if returned_id is not None:
                    auto_returned_chunk_id = returned_id
                    new_state.chunks[returned_id].updated_revision = next_rev
                # Unlock downstream dependents immediately so a later patch in
                # the same atomic batch can activate the newly ready chunk.
                for unlocked_id in reconcile_readiness(
                    new_state.tracks, new_state.chunks, new_state.edges
                ):
                    new_state.chunks[unlocked_id].updated_revision = next_rev
                    if unlocked_id not in newly_ready:
                        newly_ready.append(unlocked_id)
            if patch.to_status == "paused" or request.trigger_kind == "thread_exit":
                _add_dirty_flag(new_state, "thread_exited")
            if patch.to_status == "completed":
                _add_dirty_flag(new_state, "state_changed")
            if patch.to_status in ("completed", "skipped"):
                if any(
                    h.needs_expansion
                    for h in rolling_horizon_status(new_state)
                ):
                    _add_dirty_flag(new_state, "horizon_low")
            if patch.to_status == "skipped" and chunk.horizon_tier == "near":
                touched_near.add(chunk.id)

        elif isinstance(patch, ArchiveMilestonePatch):
            comp = new_state.chunks.get(patch.composite_chunk_id)
            if comp is None:
                raise ChunkNotFoundError(
                    f"composite chunk {patch.composite_chunk_id!r} not found"
                )
            if not comp.is_composite:
                raise SeriaValidationError(
                    [
                        ValidationViolation(
                            rule="V03_ILLEGAL_TRANSITION",
                            chunk_id=comp.id,
                            message="archive_milestone requires a composite chunk",
                        )
                    ]
                )
            children = [
                c for c in new_state.chunks.values() if c.parent_id == comp.id
            ]
            unfinished = [c.id for c in children if not is_terminal(c.status)]
            if unfinished:
                raise SeriaValidationError(
                    [
                        ValidationViolation(
                            rule="V03_ILLEGAL_TRANSITION",
                            chunk_id=comp.id,
                            message=(
                                f"cannot archive milestone {comp.id!r}; unfinished "
                                f"children: {', '.join(sorted(unfinished))}"
                            ),
                        )
                    ]
                )
            for child in children:
                if child.status != "archived":
                    explicit_transitions.append((child.id, child.status, "archived"))
                    child.status = "archived"
                    child.updated_revision = next_rev
            # Composite milestone moves cleanly to archived once all children finish.
            comp.status = "archived"
            comp.updated_revision = next_rev

    # Deterministic prerequisite unlocking across the updated graph.
    for cid in reconcile_readiness(
        new_state.tracks, new_state.chunks, new_state.edges
    ):
        new_state.chunks[cid].updated_revision = next_rev
        if cid not in newly_ready:
            newly_ready.append(cid)

    # Run all 12 Zero-Trust deterministic invariants on candidate post-state.
    violations = validate_transition(
        state,
        new_state,
        request,
        touched_near_chunk_ids=touched_near,
        pinned_touched_chunk_ids=pinned_touched,
        created_track_ids=created_track_ids,
        explicit_transitions=explicit_transitions,
        known_methods=known_methods,
    )

    if violations:
        hard_violations = [v for v in violations if not v.escalates_to_l2]
        if hard_violations:
            raise SeriaValidationError(violations)
        # Only L2-escalation violations remain -> route to Proposal if allowed.
        if request.allow_l2_escalation and request.actor != "user":
            proposal = ProposalDraft(
                base_revision=state.revision,
                actor=request.actor,  # type: ignore[arg-type]
                summary=request.proposal_summary or request.reason[:200],
                reason=request.reason,
                patches=[_dump_patch(p) for p in request.patches],
                evidence_refs=list(request.evidence_refs),
                escalation_reasons=[f"[{v.rule}] {v.message}" for v in violations],
            )
            return ApplyResult(
                applied=False,
                new_state=state,
                escalated_to_proposal=True,
                proposal_draft=proposal,
                touched_near_chunk_ids=sorted(touched_near),
            )
        raise SeriaValidationError(violations)

    # Commit metadata on pure post-state.
    new_state.revision = next_rev
    if request.actor == "user" or request.trigger_kind in ("transition", "detour"):
        new_state.last_activity_at = ts
    if request.trigger_kind in ("init", "offline_replan"):
        new_state.last_planned_at = ts
        if request.trigger_kind == "offline_replan":
            new_state.dirty_flags = []

    # Reverse inverse_patches so undoing multi-patch batches unwinds LIFO.
    inverse_patches.reverse()

    revision_record = RevisionRecord(
        space_id=state.space_id,
        revision=next_rev,
        actor=request.actor,
        autonomy_level=request.autonomy_level,
        trigger_kind=request.trigger_kind,
        reason=request.reason,
        evidence_refs=list(request.evidence_refs),
        patches=[_dump_patch(p) for p in request.patches],
        inverse_patches=[_dump_patch(p) for p in inverse_patches],
        created_at=ts,
    )

    return ApplyResult(
        applied=True,
        new_state=new_state,
        revision_record=revision_record,
        auto_returned_chunk_id=auto_returned_chunk_id,
        newly_ready_chunk_ids=newly_ready,
        touched_near_chunk_ids=sorted(touched_near),
    )


def build_undo_request(
    current_state: SeriaState,
    target_revision: RevisionRecord,
    *,
    reason: str = "user_undo",
) -> PatchBatchRequest:
    """Validate that `target_revision` can still be undone and build its PatchBatch.

    Refuses undo if:
    - Revision was already undone;
    - Revision has no reversible inverse patches (e.g., pure completion transition);
    - Any chunk that the inverse patch would mutate has since reached `completed`
      or `archived` (frozen learning history is never erased by undo).
    """
    if target_revision.undone_by_revision is not None:
        raise UndoNotAllowedError(
            f"revision {target_revision.revision} was already undone by "
            f"revision {target_revision.undone_by_revision}"
        )
    if not target_revision.inverse_patches:
        raise UndoNotAllowedError(
            f"revision {target_revision.revision} has no reversible inverse patches"
        )

    from pydantic import TypeAdapter

    adapter = TypeAdapter(list[SeriaPatch])
    patches = adapter.validate_python(target_revision.inverse_patches)

    for patch in patches:
        chunk_id = getattr(patch, "chunk_id", None)
        if chunk_id is not None:
            ch = current_state.chunks.get(chunk_id)
            if ch is None:
                raise UndoNotAllowedError(
                    f"cannot undo revision {target_revision.revision}: "
                    f"chunk {chunk_id!r} missing"
                )
            if ch.status in ("completed", "archived"):
                raise UndoNotAllowedError(
                    f"cannot undo revision {target_revision.revision}: "
                    f"chunk {chunk_id!r} is already {ch.status!r}"
                )

    return PatchBatchRequest(
        expected_revision=current_state.revision,
        actor="user",
        autonomy_level="user",
        trigger_kind="undo",
        reason=f"{reason} (undo rev {target_revision.revision})",
        patches=patches,
    )
