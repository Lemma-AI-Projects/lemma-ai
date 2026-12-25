"""Structured LLM output types for Seria P1 planners (`seria_init` & `seria_expand`).

Kept inside `ai/seria/` so `backend/seria/` stays 100% LLM-free. The planner
translates these structured plans into deterministic `PatchBatchRequest`
objects and validates them through `seria.apply_patches` (Zero-Trust).
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from seria.types import (
    ChunkKind,
    CompletionSpec,
    EdgeKind,
    PresentationKind,
    Priority,
)


class PlannedMilestone(BaseModel):
    """A coarse-grained far/near milestone group (composite container)."""

    id: str = Field(min_length=1, description="Short unique slug id like M1, M2")
    title: str = Field(min_length=1)
    objective: str = Field(default="")
    target_outcomes: list[str] = Field(default_factory=list)
    estimated_chunks: int | None = Field(default=None, ge=1)


class PlannedNearChunk(BaseModel):
    """A concrete, ready-to-teach near-horizon Leaf Chunk (5-15 min loop)."""

    id: str = Field(min_length=1, description="Short unique slug id like C1, C2")
    parent_milestone_id: str | None = Field(
        default=None,
        description="Id of the milestone_group this leaf belongs to, or null",
    )
    chunk_kind: ChunkKind = "concept_intro"
    title: str = Field(min_length=1)
    objective: str = Field(min_length=1)
    priority: Priority = "normal"
    method_hint: str | None = Field(
        default="direct_explanation",
        description="Must match a registered teaching method name",
    )
    presentation_kind: PresentationKind = "terrafly_board"
    kp_refs: list[str] = Field(default_factory=list)
    source_refs: list[str] = Field(default_factory=list)
    completion_spec: CompletionSpec
    payload: dict[str, Any] = Field(default_factory=dict)


class PlannedEdge(BaseModel):
    before_id: str = Field(min_length=1)
    after_id: str = Field(min_length=1)
    edge_kind: EdgeKind = "prerequisite"


class SeriaInitPlan(BaseModel):
    """LLM output for `AIUseCase.SERIA_INIT` (conversation or onboarding init)."""

    track_title: str = Field(min_length=1)
    track_priority: Priority = "high"
    milestones: list[PlannedMilestone] = Field(default_factory=list, max_length=6)
    near_chunks: list[PlannedNearChunk] = Field(min_length=2, max_length=4)
    edges: list[PlannedEdge] = Field(default_factory=list)
    reason: str = Field(min_length=1)


class SeriaExpandPlan(BaseModel):
    """LLM output for `AIUseCase.SERIA_EXPAND` (Rolling Horizon lazy expansion)."""

    milestone_id: str = Field(min_length=1)
    near_chunks: list[PlannedNearChunk] = Field(min_length=2, max_length=4)
    edges: list[PlannedEdge] = Field(default_factory=list)
    reason: str = Field(min_length=1)


class SeriaDetourPlan(BaseModel):
    """LLM output for `AIUseCase.SERIA_DETOUR` (1-2 focused remedial detour Chunks)."""

    detour_chunks: list[PlannedNearChunk] = Field(min_length=1, max_length=2)
    checkpoint_summary: str = Field(
        default="",
        description="Short Chinese summary of where the interrupted main chunk paused",
    )
    reason: str = Field(min_length=1)


class PlannedTrackCreate(BaseModel):
    """Optional request to open a new `review` or `exploration` track."""

    track_id: str = Field(min_length=1, description="Short slug id like trk_review")
    kind: str = Field(pattern="^(review|exploration)$")
    title: str = Field(min_length=1)
    priority: Priority = "normal"


class SeriaReplanPlan(BaseModel):
    """LLM output for `AIUseCase.SERIA_REPLAN` (minimal offline incremental adjustment)."""

    summary: str = Field(min_length=1, description="Short Chinese one-liner for user UI")
    reason: str = Field(min_length=1, description="Why these changes match learner signals")
    create_track: PlannedTrackCreate | None = None
    target_track_id: str | None = Field(
        default=None,
        description="Existing (or newly created) track_id where new_chunks should be appended",
    )
    new_chunks: list[PlannedNearChunk] = Field(default_factory=list, max_length=3)
    edges: list[PlannedEdge] = Field(default_factory=list)
    skip_chunk_ids: list[str] = Field(
        default_factory=list,
        max_length=3,
        description="Unstarted near chunks whose kp_refs are already mastered (routed as L2)",
    )
    reorder_track_id: str | None = None
    reorder_chunk_ids: list[str] = Field(default_factory=list)
