"""HTTP request/response schemas for the Seria REST API (camelCase JSON)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from seria.frontier import ReadyFrontierItem, TrackHorizonStatus
from seria.precheck import PrecheckDecisionKind
from seria.types import (
    ActorKind,
    AutonomyLevel,
    Checkpoint,
    ChunkDraft,
    Priority,
    ProposalRecord,
    RevisionRecord,
    SeriaChunk,
    SeriaEdge,
    SeriaPatch,
    SeriaTrack,
    TriggerKind,
)


class _CamelModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
    )


class SeriaSnapshotOut(_CamelModel):
    """Full Space Seria state returned by `GET /projects/{project_id}/seria`."""

    space_id: uuid.UUID
    revision: int
    dirty_flags: list[str]
    active_thread_id: str | None
    last_planned_at: datetime | None
    last_activity_at: datetime | None
    tracks: list[SeriaTrack]
    chunks: list[SeriaChunk]
    edges: list[SeriaEdge]
    detour_stack: list[str]
    ready_frontier: list[ReadyFrontierItem]
    horizon_status: list[TrackHorizonStatus]
    pending_proposals: list[ProposalRecord]


class SeriaActivateChunkIn(_CamelModel):
    expected_revision: int = Field(ge=0)
    thread_id: str | None = None


class SeriaCheckpointChunkIn(_CamelModel):
    expected_revision: int = Field(ge=0)
    checkpoint: Checkpoint
    pause: bool = True


class SeriaManualPatchIn(_CamelModel):
    """User-initiated manual patch submission body (actor is always pinned to 'user')."""

    expected_revision: int = Field(ge=0)
    patches: list[SeriaPatch] = Field(min_length=1)
    reason: str = ""
    evidence_refs: list[str] = Field(default_factory=list)
    trigger_kind: Literal["init", "manual", "transition"] = "manual"


class SeriaPatchResultOut(_CamelModel):
    applied: bool
    revision: int
    escalated_to_proposal: bool = False
    proposal: ProposalRecord | None = None
    auto_returned_chunk_id: str | None = None
    newly_ready_chunk_ids: list[str] = Field(default_factory=list)
    snapshot: SeriaSnapshotOut


class SeriaResolveProposalIn(_CamelModel):
    decision: Literal["accept", "reject"]
    note: str | None = None


class SeriaResolveProposalOut(_CamelModel):
    proposal: ProposalRecord
    applied: bool
    revision: int
    snapshot: SeriaSnapshotOut


class SeriaUndoIn(_CamelModel):
    reason: str = "user_undo"


class SeriaRevisionsOut(_CamelModel):
    space_id: uuid.UUID
    revisions: list[RevisionRecord]


class SeriaInitIn(_CamelModel):
    """Initialize a Space's Seria via one of the 3 paths (blank / conversation / onboarding)."""

    mode: Literal["blank", "conversation", "onboarding"] = "blank"
    goal_summary: str | None = None
    starting_point: str | None = None
    plan_notes: str | None = None


class SeriaExpandIn(_CamelModel):
    """Lazily expand the next (or specified) unexpanded far-horizon milestone."""

    milestone_id: str | None = None


class SeriaDetourIn(_CamelModel):
    """Explicitly trigger a focused 1-2 step remedial Detour onto the active Chunk."""

    confusion_summary: str = Field(min_length=1)
    target_chunk_id: str | None = None
    kp_ref: str | None = None
    evidence_refs: list[str] = Field(default_factory=list)
    thread_id: str | None = None


class SeriaProposalsOut(_CamelModel):
    space_id: uuid.UUID
    proposals: list[ProposalRecord]


class SeriaCreateTrackIn(_CamelModel):
    """Create a secondary `exploration` or `review` track (V11 cap: <= 3 active tracks)."""

    kind: Literal["exploration", "review"]
    title: str = Field(min_length=1, max_length=120)
    priority: Priority = "normal"
    initial_chunks: list[ChunkDraft] = Field(default_factory=list)


class SeriaReplanCheckIn(_CamelModel):
    """On-demand offline precheck / replan trigger for a Space."""

    dry_run: bool = False
    ignore_grace: bool = False


class SeriaReplanCheckOut(_CamelModel):
    decision: PrecheckDecisionKind
    reason: str
    llm_called: bool
    applied: bool
    escalated_to_proposal: bool = False
    dirty_flags_cleared: bool = False
    revision: int
    proposal: ProposalRecord | None = None
    target_track_ids: list[str] = Field(default_factory=list)
    snapshot: SeriaSnapshotOut
