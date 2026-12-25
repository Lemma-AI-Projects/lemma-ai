"""Ready Frontier, Rolling Horizon detection, and 3-view projections.

Pure deterministic read computations over `SeriaState`:
- `reconcile_readiness`: unlocks `queued -> ready` when all `prerequisite`
  edges are satisfied (and demotes `ready -> queued` if a new unmet prereq
  was inserted before the chunk started).
- `compute_ready_frontier`: returns prioritized Top-N actionable entry cards
  for Wandering Mode.
- `rolling_horizon_status`: detects when an active track has fewer than
  `min_near` detailed near-horizon chunks while an unexpanded far-horizon
  milestone still awaits expansion.
- `project_for_view`: builds dedicated read projections for Grid (Goal /
  Exploration / Reflection), Canvas (immutable cognitive trajectory), and
  Wandering (active chunk + detour stack + launch frontier).
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Literal

from pydantic import BaseModel, Field

from seria.detour import detour_stack
from seria.fsm import is_terminal, satisfies_prerequisite
from seria.types import (
    DEFAULT_NEAR_HORIZON_MIN,
    SeriaChunk,
    SeriaEdge,
    SeriaState,
    SeriaTrack,
)

_PRIORITY_RANK = {"high": 0, "normal": 1, "low": 2}
_TRACK_KIND_RANK = {"primary_goal": 0, "review": 1, "exploration": 2}
_STATUS_FRONTIER_RANK = {"active": 0, "paused": 1, "ready": 2}

ViewMode = Literal["grid", "canvas", "wandering"]


class ReadyFrontierItem(BaseModel):
    chunk_id: str
    track_id: str
    track_kind: str
    title: str
    objective: str
    status: str
    chunk_kind: str
    presentation_kind: str
    method_hint: str | None
    pinned_by_user: bool
    has_checkpoint: bool
    checkpoint_summary: str | None = None
    is_detour: bool = False


class TrackHorizonStatus(BaseModel):
    track_id: str
    track_kind: str
    near_remaining_count: int
    unexpanded_milestone_ids: list[str] = Field(default_factory=list)
    needs_expansion: bool


def prerequisites_map(edges: list[SeriaEdge]) -> dict[str, list[str]]:
    """Map `after_id -> [before_id, ...]` for hard `prerequisite` edges only."""
    prereqs: dict[str, list[str]] = defaultdict(list)
    for edge in edges:
        if edge.edge_kind == "prerequisite":
            prereqs[edge.after_id].append(edge.before_id)
    return prereqs


def prerequisites_satisfied(
    chunks: dict[str, SeriaChunk],
    edges: list[SeriaEdge],
    chunk_id: str,
) -> bool:
    """Return True iff every `prerequisite` predecessor of `chunk_id` is terminal."""
    for edge in edges:
        if edge.edge_kind == "prerequisite" and edge.after_id == chunk_id:
            before = chunks.get(edge.before_id)
            if before is None or not satisfies_prerequisite(before.status):
                return False
    return True


def reconcile_readiness(
    tracks: dict[str, SeriaTrack],
    chunks: dict[str, SeriaChunk],
    edges: list[SeriaEdge],
) -> list[str]:
    """Deterministically unlock `queued -> ready` (or demote `ready -> queued`).

    Only operates on non-composite leaf chunks belonging to `active` tracks
    whose parent (if any) is not `draft`. Returns the IDs of chunks newly
    promoted to `ready`.
    """
    prereqs = prerequisites_map(edges)
    newly_ready: list[str] = []

    for chunk in sorted(chunks.values(), key=lambda c: (c.order_key, c.id)):
        if chunk.is_composite:
            continue
        track = tracks.get(chunk.track_id)
        if track is None or track.status != "active":
            continue
        if chunk.parent_id is not None:
            parent = chunks.get(chunk.parent_id)
            if parent is not None and parent.status == "draft":
                continue

        deps = prereqs.get(chunk.id, [])
        all_met = all(
            (before := chunks.get(dep_id)) is not None
            and satisfies_prerequisite(before.status)
            for dep_id in deps
        )

        if chunk.status == "queued" and all_met:
            chunk.status = "ready"
            newly_ready.append(chunk.id)
        elif chunk.status == "ready" and not all_met:
            chunk.status = "queued"

    return newly_ready


def compute_ready_frontier(
    state: SeriaState, *, limit: int = 3
) -> list[ReadyFrontierItem]:
    """Top-N immediately actionable Leaf Chunks for Wandering launch cards."""
    candidates: list[tuple[tuple[int, int, int, int, int, int, str], SeriaChunk]] = []

    for chunk in state.chunks.values():
        if chunk.is_composite:
            continue
        if chunk.status not in ("active", "paused", "ready"):
            continue
        track = state.tracks.get(chunk.track_id)
        if track is None or track.status != "active":
            continue
        if chunk.status == "ready" and not prerequisites_satisfied(
            state.chunks, state.edges, chunk.id
        ):
            continue

        sort_key = (
            _STATUS_FRONTIER_RANK[chunk.status],
            0 if chunk.detour_of is not None else 1,
            0 if chunk.pinned_by_user else 1,
            _PRIORITY_RANK[track.priority],
            _TRACK_KIND_RANK[track.kind],
            _PRIORITY_RANK[chunk.priority],
            f"{chunk.order_key:010d}:{chunk.id}",
        )
        candidates.append((sort_key, chunk))

    candidates.sort(key=lambda item: item[0])
    out: list[ReadyFrontierItem] = []
    for _, chunk in candidates[:limit]:
        track = state.tracks[chunk.track_id]
        out.append(
            ReadyFrontierItem(
                chunk_id=chunk.id,
                track_id=chunk.track_id,
                track_kind=track.kind,
                title=chunk.title,
                objective=chunk.objective,
                status=chunk.status,
                chunk_kind=chunk.chunk_kind,
                presentation_kind=chunk.presentation_kind,
                method_hint=chunk.method_hint,
                pinned_by_user=chunk.pinned_by_user,
                has_checkpoint=chunk.checkpoint is not None,
                checkpoint_summary=(
                    chunk.checkpoint.summary
                    if chunk.checkpoint and chunk.checkpoint.summary
                    else None
                ),
                is_detour=chunk.detour_of is not None,
            )
        )
    return out


def rolling_horizon_status(
    state: SeriaState, *, min_near: int = DEFAULT_NEAR_HORIZON_MIN
) -> list[TrackHorizonStatus]:
    """Inspect each active track for Rolling Horizon expansion needs."""
    children_by_parent: dict[str, list[SeriaChunk]] = defaultdict(list)
    for chunk in state.chunks.values():
        if chunk.parent_id is not None:
            children_by_parent[chunk.parent_id].append(chunk)

    statuses: list[TrackHorizonStatus] = []
    for track in sorted(state.tracks.values(), key=lambda t: t.id):
        if track.status != "active":
            continue

        track_chunks = [
            c for c in state.chunks.values() if c.track_id == track.id
        ]
        near_remaining = [
            c
            for c in track_chunks
            if not c.is_composite
            and c.horizon_tier == "near"
            and c.status in ("queued", "ready", "active", "paused", "detoured")
        ]

        unexpanded_milestones = [
            c.id
            for c in sorted(track_chunks, key=lambda c: (c.order_key, c.id))
            if c.is_composite
            and not is_terminal(c.status)
            and not any(
                not is_terminal(ch.status)
                for ch in children_by_parent.get(c.id, [])
            )
        ]

        statuses.append(
            TrackHorizonStatus(
                track_id=track.id,
                track_kind=track.kind,
                near_remaining_count=len(near_remaining),
                unexpanded_milestone_ids=unexpanded_milestones,
                needs_expansion=(
                    len(near_remaining) < min_near and len(unexpanded_milestones) > 0
                ),
            )
        )
    return statuses


def _chunk_brief(
    chunk: SeriaChunk, *, track_kind: str | None = None
) -> dict[str, Any]:
    brief: dict[str, Any] = {
        "id": chunk.id,
        "trackId": chunk.track_id,
        "parentId": chunk.parent_id,
        "detourOf": chunk.detour_of,
        "orderKey": chunk.order_key,
        "chunkKind": chunk.chunk_kind,
        "isComposite": chunk.is_composite,
        "title": chunk.title,
        "objective": chunk.objective,
        "status": chunk.status,
        "origin": chunk.origin,
        "priority": chunk.priority,
        "pinnedByUser": chunk.pinned_by_user,
        "methodHint": chunk.method_hint,
        "presentationKind": chunk.presentation_kind,
        "horizonTier": chunk.horizon_tier,
        "kpRefs": list(chunk.kp_refs),
        "createdRevision": chunk.created_revision,
        "updatedRevision": chunk.updated_revision,
        "hasCheckpoint": chunk.checkpoint is not None,
        "isDetour": chunk.detour_of is not None,
    }
    if track_kind is not None:
        brief["trackKind"] = track_kind
    return brief


def _track_summaries(state: SeriaState) -> list[dict[str, Any]]:
    horizon_by_track = {
        h.track_id: h for h in rolling_horizon_status(state)
    }
    out: list[dict[str, Any]] = []
    for track in sorted(
        state.tracks.values(),
        key=lambda t: (_TRACK_KIND_RANK[t.kind], _PRIORITY_RANK[t.priority], t.id),
    ):
        t_chunks = [c for c in state.chunks.values() if c.track_id == track.id]
        h = horizon_by_track.get(track.id)
        out.append(
            {
                "id": track.id,
                "kind": track.kind,
                "title": track.title,
                "status": track.status,
                "priority": track.priority,
                "completedCount": sum(
                    1 for c in t_chunks if not c.is_composite and c.status == "completed"
                ),
                "totalLeafCount": sum(1 for c in t_chunks if not c.is_composite),
                "remainingNearCount": h.near_remaining_count if h else 0,
                "unexpandedMilestoneCount": (
                    len(h.unexpanded_milestone_ids) if h else 0
                ),
                "needsExpansion": h.needs_expansion if h else False,
            }
        )
    return out


def project_for_view(
    state: SeriaState,
    mode: ViewMode,
    *,
    pending_proposals_count: int = 0,
) -> dict[str, Any]:
    """Build deterministic view projections for Grid, Canvas, or Wandering."""
    ordered_chunks = sorted(
        state.chunks.values(), key=lambda c: (c.order_key, c.id)
    )
    track_kind_map = {t.id: t.kind for t in state.tracks.values()}
    track_summaries = _track_summaries(state)
    horizon_list = [s.model_dump() for s in rolling_horizon_status(state)]
    frontier = [item.model_dump(by_alias=False) for item in compute_ready_frontier(state)]

    if mode == "grid":
        primary_track_ids = {
            t.id for t in state.tracks.values() if t.kind == "primary_goal"
        }
        exploration_track_ids = {
            t.id for t in state.tracks.values() if t.kind == "exploration"
        }
        review_track_ids = {
            t.id for t in state.tracks.values() if t.kind == "review"
        }

        goal_chunks = [c for c in ordered_chunks if c.track_id in primary_track_ids]
        goal_milestones = [
            _chunk_brief(c, track_kind=track_kind_map.get(c.track_id))
            for c in goal_chunks
            if c.is_composite
        ]
        goal_active = [
            _chunk_brief(c, track_kind=track_kind_map.get(c.track_id))
            for c in goal_chunks
            if not c.is_composite and c.status in ("active", "paused", "detoured", "ready")
        ]

        exploration_items = [
            _chunk_brief(c, track_kind=track_kind_map.get(c.track_id))
            for c in ordered_chunks
            if c.track_id in exploration_track_ids
            or c.origin == "user_branch"
            or c.chunk_kind == "meta_empty"
        ]

        reflection_items = [
            _chunk_brief(c, track_kind=track_kind_map.get(c.track_id))
            for c in ordered_chunks
            if c.chunk_kind == "synthesis_reflection"
            or c.track_id in review_track_ids
            or c.status == "completed"
        ]
        resolved_detours = [
            _chunk_brief(c, track_kind=track_kind_map.get(c.track_id))
            for c in ordered_chunks
            if c.detour_of is not None and c.status == "completed"
        ]

        return {
            "mode": "grid",
            "revision": state.revision,
            "pendingProposalsCount": pending_proposals_count,
            "tracks": track_summaries,
            "horizonStatus": horizon_list,
            "orientations": {
                "goal": {
                    "trackIds": sorted(primary_track_ids),
                    "milestones": goal_milestones,
                    "activeProgress": goal_active,
                    "recommendedNext": [
                        f for f in frontier if f["track_kind"] == "primary_goal"
                    ],
                },
                "exploration": {
                    "trackIds": sorted(exploration_track_ids),
                    "items": exploration_items,
                    "recommendedNext": [
                        f for f in frontier if f["track_kind"] == "exploration"
                    ],
                },
                "reflection": {
                    "trackIds": sorted(review_track_ids),
                    "completedCount": sum(
                        1 for c in ordered_chunks if c.status == "completed"
                    ),
                    "items": reflection_items,
                    "recommendedNext": [
                        f for f in frontier if f["track_kind"] == "review"
                    ],
                    "resolvedDetours": resolved_detours,
                },
            },
        }

    if mode == "canvas":
        # Immutable trajectory nodes + active frontier tip so Canvas shows real evolution.
        trajectory_nodes = [
            _chunk_brief(c, track_kind=track_kind_map.get(c.track_id))
            for c in sorted(
                state.chunks.values(),
                key=lambda c: (c.updated_revision, c.order_key, c.id),
            )
            if c.status in ("completed", "skipped", "archived", "active", "detoured")
        ]
        node_ids = {n["id"] for n in trajectory_nodes}
        trajectory_edges = [
            {
                "beforeId": e.before_id,
                "afterId": e.after_id,
                "edgeKind": e.edge_kind,
            }
            for e in state.edges
            if e.before_id in node_ids and e.after_id in node_ids
        ]
        detour_links = [
            {"fromChunkId": c.detour_of, "detourChunkId": c.id, "status": c.status}
            for c in ordered_chunks
            if c.detour_of is not None and c.id in node_ids
        ]
        return {
            "mode": "canvas",
            "revision": state.revision,
            "tracks": track_summaries,
            "nodes": trajectory_nodes,
            "edges": trajectory_edges,
            "detourLinks": detour_links,
        }

    # mode == "wandering"
    active_chunks = [
        _chunk_brief(c, track_kind=track_kind_map.get(c.track_id))
        for c in ordered_chunks
        if c.status == "active"
    ]
    return {
        "mode": "wandering",
        "revision": state.revision,
        "activeThreadId": state.active_thread_id,
        "tracks": track_summaries,
        "activeChunks": active_chunks,
        "detourStack": detour_stack(state),
        "readyFrontier": frontier,
        "horizonStatus": horizon_list,
    }
