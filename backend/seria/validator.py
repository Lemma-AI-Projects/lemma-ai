"""Zero-Trust deterministic validator enforcing all 12 Seria invariants.

Every PatchBatchRequest — whether produced by a human user or an LLM planner —
is validated against the candidate post-state BEFORE anything touches Postgres.
Any hard violation aborts the entire batch cleanly; valid batches that exceed
L3 autonomy (touching a pinned chunk, exceeding near-horizon churn cap, or
creating an extra track autonomously) are flagged with `escalates_to_l2=True`
so the engine can route them into `seria_proposals`.

Zero LLM imports: registered teaching method names are injected as an optional
`known_methods` collection by the caller so `backend/seria/` stays decoupled
from `backend/ai/`.
"""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Collection

from pydantic import ValidationError

from seria.detour import detour_depth
from seria.errors import ValidationViolation
from seria.frontier import prerequisites_satisfied
from seria.fsm import can_transition, is_terminal
from seria.types import (
    MAX_ACTIVE_TRACKS,
    MAX_DETOUR_DEPTH,
    MAX_NEAR_CHURN_PER_PATCH,
    MAX_TREE_DEPTH,
    PatchBatchRequest,
    SeriaChunk,
    SeriaEdge,
    SeriaState,
    validate_chunk_payload,
)


def _tree_depth(chunks: dict[str, SeriaChunk], chunk_id: str) -> int:
    """Return 1 for root chunks, 2 for children of composites, etc. Cycle-safe."""
    depth = 1
    seen: set[str] = {chunk_id}
    current = chunks.get(chunk_id)
    while current is not None and current.parent_id is not None:
        pid = current.parent_id
        if pid in seen:
            return len(chunks) + 1
        seen.add(pid)
        depth += 1
        current = chunks.get(pid)
    return depth


def _has_cycle(chunk_ids: Collection[str], edges: list[SeriaEdge]) -> bool:
    """Kahn's topological sort check; returns True iff `edges` contain a cycle."""
    in_degree: dict[str, int] = {cid: 0 for cid in chunk_ids}
    adj: dict[str, list[str]] = defaultdict(list)

    for edge in edges:
        if edge.before_id == edge.after_id:
            return True
        if edge.before_id not in in_degree or edge.after_id not in in_degree:
            continue
        adj[edge.before_id].append(edge.after_id)
        in_degree[edge.after_id] += 1

    queue: deque[str] = deque(cid for cid, deg in in_degree.items() if deg == 0)
    visited = 0
    while queue:
        node = queue.popleft()
        visited += 1
        for nxt in adj[node]:
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                queue.append(nxt)
    return visited != len(in_degree)


def _content_changed(old: SeriaChunk, new: SeriaChunk) -> bool:
    """True when immutable content/structural fields changed between snapshots."""
    return (
        old.track_id != new.track_id
        or old.parent_id != new.parent_id
        or old.detour_of != new.detour_of
        or old.order_key != new.order_key
        or old.chunk_kind != new.chunk_kind
        or old.is_composite != new.is_composite
        or old.title != new.title
        or old.objective != new.objective
        or old.priority != new.priority
        or old.method_hint != new.method_hint
        or old.presentation_kind != new.presentation_kind
        or old.horizon_tier != new.horizon_tier
        or old.kp_refs != new.kp_refs
        or old.source_refs != new.source_refs
        or old.completion_spec != new.completion_spec
        or old.checkpoint != new.checkpoint
        or old.payload != new.payload
    )


def validate_transition(
    old_state: SeriaState,
    new_state: SeriaState,
    request: PatchBatchRequest,
    *,
    touched_near_chunk_ids: set[str],
    pinned_touched_chunk_ids: set[str],
    created_track_ids: list[str],
    explicit_transitions: list[tuple[str, str, str]],
    known_methods: Collection[str] | None = None,
) -> list[ValidationViolation]:
    """Run all 12 deterministic invariants against `(old_state -> new_state)`.

    Returns an empty list when the candidate state is completely valid.
    """
    violations: list[ValidationViolation] = []
    known_method_set = set(known_methods) if known_methods is not None else None
    is_autonomous = (
        request.actor != "user"
        and not request.approved_proposal
        and request.trigger_kind not in ("init", "proposal_accept", "undo")
    )

    # V01: Optimistic revision match
    if request.expected_revision != old_state.revision:
        violations.append(
            ValidationViolation(
                rule="V01_STALE_REVISION",
                message=(
                    f"expected_revision={request.expected_revision} does not "
                    f"match current revision={old_state.revision}"
                ),
            )
        )

    # V02: Terminal statuses are immutable (except completed/skipped -> archived)
    for cid, old_chunk in old_state.chunks.items():
        if not is_terminal(old_chunk.status):
            continue
        new_chunk = new_state.chunks.get(cid)
        if new_chunk is None:
            violations.append(
                ValidationViolation(
                    rule="V02_TERMINAL_IMMUTABLE",
                    chunk_id=cid,
                    message=f"terminal chunk {cid!r} ({old_chunk.status}) cannot be removed",
                )
            )
            continue
        if _content_changed(old_chunk, new_chunk):
            violations.append(
                ValidationViolation(
                    rule="V02_TERMINAL_IMMUTABLE",
                    chunk_id=cid,
                    message=f"terminal chunk {cid!r} ({old_chunk.status}) cannot be modified",
                )
            )
        if old_chunk.status != new_chunk.status and not can_transition(
            old_chunk.status, new_chunk.status
        ):
            violations.append(
                ValidationViolation(
                    rule="V02_TERMINAL_IMMUTABLE",
                    chunk_id=cid,
                    message=(
                        f"terminal chunk {cid!r} cannot transition "
                        f"{old_chunk.status} -> {new_chunk.status}"
                    ),
                )
            )

    # V03: Legal FSM transitions + cannot activate composite or blocked chunk
    for cid, from_status, to_status in explicit_transitions:
        if from_status == to_status:
            continue
        if not can_transition(from_status, to_status):  # type: ignore[arg-type]
            violations.append(
                ValidationViolation(
                    rule="V03_ILLEGAL_TRANSITION",
                    chunk_id=cid,
                    message=f"illegal status transition {from_status} -> {to_status}",
                )
            )
        chunk = new_state.chunks.get(cid)
        if chunk is not None and to_status == "active":
            if chunk.is_composite:
                violations.append(
                    ValidationViolation(
                        rule="V03_ILLEGAL_TRANSITION",
                        chunk_id=cid,
                        message="composite chunk cannot be activated directly",
                    )
                )
            elif not prerequisites_satisfied(new_state.chunks, new_state.edges, cid):
                violations.append(
                    ValidationViolation(
                        rule="V03_ILLEGAL_TRANSITION",
                        chunk_id=cid,
                        message=f"chunk {cid!r} has unmet prerequisite edges",
                    )
                )

    # V04: Edge endpoints exist, no self-loops, and DAG is strictly acyclic
    seen_edges: set[tuple[str, str]] = set()
    for edge in new_state.edges:
        if edge.before_id == edge.after_id:
            violations.append(
                ValidationViolation(
                    rule="V04_DAG_CYCLE",
                    chunk_id=edge.before_id,
                    message=f"self-loop edge on chunk {edge.before_id!r}",
                )
            )
            continue
        if edge.before_id not in new_state.chunks or edge.after_id not in new_state.chunks:
            violations.append(
                ValidationViolation(
                    rule="V04_DAG_CYCLE",
                    message=(
                        f"edge ({edge.before_id!r} -> {edge.after_id!r}) "
                        "references unknown chunk"
                    ),
                )
            )
        pair = (edge.before_id, edge.after_id)
        if pair in seen_edges:
            violations.append(
                ValidationViolation(
                    rule="V04_DAG_CYCLE",
                    message=f"duplicate edge ({edge.before_id!r} -> {edge.after_id!r})",
                )
            )
        seen_edges.add(pair)

    if _has_cycle(new_state.chunks.keys(), new_state.edges):
        violations.append(
            ValidationViolation(
                rule="V04_DAG_CYCLE",
                message="seria_chunk_edges contains a dependency cycle",
            )
        )

    # V05: Tree depth <= 2, parent exists, parent is composite & same track
    for cid, chunk in new_state.chunks.items():
        if chunk.track_id not in new_state.tracks:
            violations.append(
                ValidationViolation(
                    rule="V05_TREE_DEPTH_EXCEEDED",
                    chunk_id=cid,
                    track_id=chunk.track_id,
                    message=f"chunk {cid!r} references missing track {chunk.track_id!r}",
                )
            )
        if chunk.chunk_kind == "milestone_group" and not chunk.is_composite:
            violations.append(
                ValidationViolation(
                    rule="V05_TREE_DEPTH_EXCEEDED",
                    chunk_id=cid,
                    message="milestone_group chunk must have is_composite=True",
                )
            )
        if chunk.parent_id is not None:
            parent = new_state.chunks.get(chunk.parent_id)
            if parent is None:
                violations.append(
                    ValidationViolation(
                        rule="V05_TREE_DEPTH_EXCEEDED",
                        chunk_id=cid,
                        message=f"parent_id {chunk.parent_id!r} does not exist",
                    )
                )
            else:
                if not parent.is_composite:
                    violations.append(
                        ValidationViolation(
                            rule="V05_TREE_DEPTH_EXCEEDED",
                            chunk_id=cid,
                            message=(
                                f"parent {parent.id!r} is a leaf chunk; "
                                "only composite chunks may have children"
                            ),
                        )
                    )
                if parent.track_id != chunk.track_id:
                    violations.append(
                        ValidationViolation(
                            rule="V05_TREE_DEPTH_EXCEEDED",
                            chunk_id=cid,
                            message=(
                                f"chunk {cid!r} track {chunk.track_id!r} disagrees "
                                f"with parent track {parent.track_id!r}"
                            ),
                        )
                    )
                depth = _tree_depth(new_state.chunks, cid)
                if depth > MAX_TREE_DEPTH:
                    violations.append(
                        ValidationViolation(
                            rule="V05_TREE_DEPTH_EXCEEDED",
                            chunk_id=cid,
                            message=(
                                f"chunk {cid!r} tree depth {depth} exceeds "
                                f"MAX_TREE_DEPTH={MAX_TREE_DEPTH}"
                            ),
                        )
                    )

    # V06: Single active Leaf per thread + detour stack depth <= MAX_DETOUR_DEPTH
    active_by_thread: dict[str, list[str]] = defaultdict(list)
    for cid, chunk in new_state.chunks.items():
        if chunk.status == "active" and not chunk.is_composite:
            thread_key = (
                chunk.checkpoint.thread_id
                if chunk.checkpoint and chunk.checkpoint.thread_id
                else new_state.active_thread_id or "__default__"
            )
            active_by_thread[thread_key].append(cid)
        if chunk.detour_of is not None:
            target = new_state.chunks.get(chunk.detour_of)
            if target is None:
                violations.append(
                    ValidationViolation(
                        rule="V06_ACTIVE_AND_DETOUR_LIMITS",
                        chunk_id=cid,
                        message=f"detour_of target {chunk.detour_of!r} does not exist",
                    )
                )
            elif target.is_composite:
                violations.append(
                    ValidationViolation(
                        rule="V06_ACTIVE_AND_DETOUR_LIMITS",
                        chunk_id=cid,
                        message=f"detour_of target {target.id!r} cannot be composite",
                    )
                )
            d_depth = detour_depth(new_state.chunks, cid)
            if d_depth > MAX_DETOUR_DEPTH:
                violations.append(
                    ValidationViolation(
                        rule="V06_ACTIVE_AND_DETOUR_LIMITS",
                        chunk_id=cid,
                        message=(
                            f"detour nesting depth {d_depth} exceeds "
                            f"MAX_DETOUR_DEPTH={MAX_DETOUR_DEPTH}"
                        ),
                    )
                )

    for thread_key, active_ids in active_by_thread.items():
        if len(active_ids) > 1:
            violations.append(
                ValidationViolation(
                    rule="V06_ACTIVE_AND_DETOUR_LIMITS",
                    message=(
                        f"thread {thread_key!r} has {len(active_ids)} active leaf "
                        f"chunks ({', '.join(sorted(active_ids))}); maximum is 1"
                    ),
                )
            )

    # V07: Pinned protection lock (non-user without L2 approval -> escalates to L2)
    if is_autonomous and pinned_touched_chunk_ids:
        for cid in sorted(pinned_touched_chunk_ids):
            violations.append(
                ValidationViolation(
                    rule="V07_PINNED_PROTECTED",
                    chunk_id=cid,
                    message=(
                        f"chunk {cid!r} is pinned_by_user and cannot be modified "
                        "or reordered without L2 user approval"
                    ),
                    escalates_to_l2=True,
                )
            )

    # V08 & V09: Near-horizon contract fields + Method registry + Polymorphic payload
    for cid, chunk in new_state.chunks.items():
        # Validate newly added or modified chunks (and all active/near chunks)
        old_chunk = old_state.chunks.get(cid)
        is_new_or_changed = old_chunk is None or _content_changed(old_chunk, chunk)
        if not is_new_or_changed:
            continue

        # V09: Polymorphic Payload schema validation
        try:
            validate_chunk_payload(chunk.chunk_kind, chunk.payload)
        except ValidationError as exc:
            violations.append(
                ValidationViolation(
                    rule="V09_PAYLOAD_SCHEMA",
                    chunk_id=cid,
                    message=(
                        f"payload invalid for chunk_kind={chunk.chunk_kind!r}: "
                        f"{exc.errors()[0]['msg']}"
                    ),
                )
            )

        # V08: Near-horizon leaf completeness + strict Method registry check
        if chunk.method_hint is not None and known_method_set is not None:
            if chunk.method_hint not in known_method_set:
                violations.append(
                    ValidationViolation(
                        rule="V08_NEAR_HORIZON_CONTRACT",
                        chunk_id=cid,
                        message=(
                            f"unknown method_hint {chunk.method_hint!r}; "
                            f"registered methods: {sorted(known_method_set)}"
                        ),
                    )
                )

        if (
            chunk.horizon_tier == "near"
            and not chunk.is_composite
            and chunk.chunk_kind != "meta_empty"
        ):
            if not chunk.objective.strip():
                violations.append(
                    ValidationViolation(
                        rule="V08_NEAR_HORIZON_CONTRACT",
                        chunk_id=cid,
                        message="near-horizon leaf chunk requires non-empty objective",
                    )
                )
            if chunk.completion_spec is None:
                violations.append(
                    ValidationViolation(
                        rule="V08_NEAR_HORIZON_CONTRACT",
                        chunk_id=cid,
                        message="near-horizon leaf chunk requires completion_spec",
                    )
                )

    # V10: Anti-churn guard (autonomous near-horizon cap -> escalates to L2)
    if is_autonomous and len(touched_near_chunk_ids) > MAX_NEAR_CHURN_PER_PATCH:
        violations.append(
            ValidationViolation(
                rule="V10_CHURN_LIMIT",
                message=(
                    f"patch touches {len(touched_near_chunk_ids)} near-horizon chunks, "
                    f"exceeding MAX_NEAR_CHURN_PER_PATCH={MAX_NEAR_CHURN_PER_PATCH}"
                ),
                escalates_to_l2=True,
            )
        )

    # V11: Active track cap <= MAX_ACTIVE_TRACKS (+ non-first autonomous track -> L2)
    active_tracks = [t for t in new_state.tracks.values() if t.status == "active"]
    if len(active_tracks) > MAX_ACTIVE_TRACKS:
        violations.append(
            ValidationViolation(
                rule="V11_TRACK_LIMIT",
                message=(
                    f"space has {len(active_tracks)} active tracks, exceeding "
                    f"MAX_ACTIVE_TRACKS={MAX_ACTIVE_TRACKS}"
                ),
            )
        )
    if is_autonomous and created_track_ids and len(old_state.tracks) > 0:
        for tid in created_track_ids:
            violations.append(
                ValidationViolation(
                    rule="V11_TRACK_L2_REQUIRED",
                    track_id=tid,
                    message=(
                        f"autonomous creation of additional track {tid!r} "
                        "requires L2 user approval"
                    ),
                    escalates_to_l2=True,
                )
            )

    # V12: Provenance reason required for all non-user actors
    if request.actor != "user" and not request.reason.strip():
        violations.append(
            ValidationViolation(
                rule="V12_MISSING_REASON",
                message=f"actor={request.actor!r} must supply a non-empty reason",
            )
        )

    return violations
