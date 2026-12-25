"""Core Pydantic models for the pure deterministic Seria kernel.

Zero LLM dependencies: this module defines the complete vocabulary for tracks,
chunks (strict Core + polymorphic Payload by `chunk_kind`), dependency edges,
9 atomic Patch operations, revisions, proposals, and view projections.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

# ---------- Hard kernel guardrails (P0 defaults, aligned with S2/S3/S4) ------

MAX_ACTIVE_TRACKS = 3
MAX_TREE_DEPTH = 2  # Depth 1 = root chunk; Depth 2 = child of composite chunk
MAX_DETOUR_DEPTH = 2  # Active chunk -> detour (1) -> nested detour (2)
MAX_NEAR_CHURN_PER_PATCH = 4  # Non-user/non-init near-horizon cap before L2
DEFAULT_NEAR_HORIZON_MIN = 2
DEFAULT_NEAR_HORIZON_TARGET = 3
DEFAULT_OFFLINE_DAILY_CAP = 2
DEFAULT_ACTIVE_GRACE_MINUTES = 5

# ---------- Closed enumerations ----------------------------------------------

TrackKind = Literal["primary_goal", "exploration", "review"]
TrackStatus = Literal["active", "paused", "archived"]

ChunkKind = Literal[
    "meta_empty",
    "milestone_group",
    "concept_intro",
    "guided_practice",
    "contrastive_drill",
    "reading_session",
    "synthesis_reflection",
    "mastery_check",
]

ChunkStatus = Literal[
    "draft",
    "queued",
    "ready",
    "active",
    "paused",
    "detoured",
    "completed",
    "skipped",
    "archived",
]

ChunkOrigin = Literal[
    "init",
    "remedial_detour",
    "user_branch",
    "offline_replan",
    "milestone",
    "user_manual",
]

Priority = Literal["high", "normal", "low"]

PresentationKind = Literal[
    "terrafly_board",
    "pdf_reader",
    "practice_drill",
    "voice_dialogue",
    "conversation",
    "meta_onboarding",
]

HorizonTier = Literal["near", "far"]
EdgeKind = Literal["prerequisite", "recommended"]
ActorKind = Literal["user", "global_agent", "offline_replan", "system"]
AutonomyLevel = Literal["L0", "L1", "L2", "L3", "user"]
TriggerKind = Literal[
    "init",
    "manual",
    "detour",
    "thread_exit",
    "state_event",
    "offline_replan",
    "proposal_accept",
    "undo",
    "transition",
]
ProposalStatus = Literal["pending", "accepted", "rejected", "expired"]
DirtyFlag = Literal[
    "thread_exited",
    "state_changed",
    "deadline_shifted",
    "state_decayed",
    "horizon_low",
]

ScaffoldingLevel = Literal["high", "medium", "low", "none"]
CompletionRuleKind = Literal[
    "evidence_threshold",
    "step_completed",
    "reading_progress",
    "user_confirmed",
    "open_exploration",
]


def new_chunk_id() -> str:
    return f"chk_{uuid.uuid4().hex[:16]}"


def new_track_id() -> str:
    return f"trk_{uuid.uuid4().hex[:12]}"


# ---------- Sub-structures on Chunk Core -------------------------------------


class CompletionSpec(BaseModel):
    """Machine-checkable exit condition for a Chunk."""

    rule: CompletionRuleKind = "evidence_threshold"
    evidence_target: str = Field(min_length=1)
    min_correct_streak: int | None = Field(default=None, ge=1)
    min_mastery: float | None = Field(default=None, ge=0.0, le=1.0)
    allow_user_manual_complete: bool = True

    @field_validator("evidence_target")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("evidence_target must not be blank")
        return stripped


class Checkpoint(BaseModel):
    """Durable resume cursor captured when pausing or detouring a Chunk."""

    thread_id: str | None = None
    step_index: int = Field(default=0, ge=0)
    surface_state_ref: str | None = None
    summary: str = ""
    saved_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


# ---------- Polymorphic Payload schemas (strict per chunk_kind + extra) ------


class BaseChunkPayload(BaseModel):
    """Common envelope for every typed Chunk payload."""

    model_config = ConfigDict(extra="forbid")

    schema_version: int = Field(default=1, ge=1)
    extra: dict[str, Any] = Field(default_factory=dict)


class MetaEmptyPayload(BaseChunkPayload):
    seed_prompts: list[str] = Field(default_factory=list)
    profile_hints: list[str] = Field(default_factory=list)


class MilestoneGroupPayload(BaseChunkPayload):
    target_outcomes: list[str] = Field(default_factory=list)
    estimated_chunks: int | None = Field(default=None, ge=1)


class ConceptIntroPayload(BaseChunkPayload):
    key_ideas: list[str] = Field(default_factory=list)
    modalities: list[str] = Field(default_factory=list)
    scaffolding_level: ScaffoldingLevel = "high"


class GuidedPracticePayload(BaseChunkPayload):
    problem_refs: list[str] = Field(default_factory=list)
    modalities: list[str] = Field(default_factory=list)
    scaffolding_level: ScaffoldingLevel = "medium"


class ContrastiveDrillPayload(BaseChunkPayload):
    contrast_pairs: list[dict[str, Any]] = Field(default_factory=list)
    modalities: list[str] = Field(default_factory=list)
    scaffolding_level: ScaffoldingLevel = "high"


class ReadingSessionPayload(BaseChunkPayload):
    document_ref: str | None = None
    page_range: str | None = None
    focus_questions: list[str] = Field(default_factory=list)


class SynthesisReflectionPayload(BaseChunkPayload):
    reflection_prompts: list[str] = Field(default_factory=list)
    link_chunk_ids: list[str] = Field(default_factory=list)


class MasteryCheckPayload(BaseChunkPayload):
    assessed_kp_refs: list[str] = Field(default_factory=list)
    scaffolding_level: Literal["low", "none"] = "low"
    min_items: int = Field(default=1, ge=1)


PAYLOAD_SCHEMA_BY_KIND: dict[ChunkKind, type[BaseChunkPayload]] = {
    "meta_empty": MetaEmptyPayload,
    "milestone_group": MilestoneGroupPayload,
    "concept_intro": ConceptIntroPayload,
    "guided_practice": GuidedPracticePayload,
    "contrastive_drill": ContrastiveDrillPayload,
    "reading_session": ReadingSessionPayload,
    "synthesis_reflection": SynthesisReflectionPayload,
    "mastery_check": MasteryCheckPayload,
}


def validate_chunk_payload(
    chunk_kind: ChunkKind, payload: dict[str, Any]
) -> BaseChunkPayload:
    """Validate a raw payload dict against the schema for `chunk_kind`."""
    schema = PAYLOAD_SCHEMA_BY_KIND[chunk_kind]
    return schema.model_validate(payload)


# ---------- Graph domain models ----------------------------------------------


class SeriaTrack(BaseModel):
    id: str = Field(min_length=1)
    kind: TrackKind
    title: str = Field(min_length=1)
    status: TrackStatus = "active"
    priority: Priority = "normal"

    @field_validator("id", "title")
    @classmethod
    def _strip_non_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("must not be blank")
        return stripped


class SeriaChunk(BaseModel):
    """Complete Chunk (strict Core fields + validated polymorphic payload dict)."""

    id: str = Field(min_length=1)
    track_id: str = Field(min_length=1)
    parent_id: str | None = None
    detour_of: str | None = None
    order_key: int = 0
    chunk_kind: ChunkKind
    is_composite: bool = False
    title: str = Field(min_length=1)
    objective: str = ""
    status: ChunkStatus = "queued"
    origin: ChunkOrigin = "init"
    priority: Priority = "normal"
    pinned_by_user: bool = False
    method_hint: str | None = None
    presentation_kind: PresentationKind = "terrafly_board"
    horizon_tier: HorizonTier = "near"
    kp_refs: list[str] = Field(default_factory=list)
    source_refs: list[str] = Field(default_factory=list)
    completion_spec: CompletionSpec | None = None
    checkpoint: Checkpoint | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    created_revision: int = 0
    updated_revision: int = 0

    @field_validator("id", "track_id", "title")
    @classmethod
    def _strip_non_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("must not be blank")
        return stripped


class ChunkDraft(BaseModel):
    """Input shape for creating a new Chunk in a Patch."""

    id: str | None = None
    chunk_kind: ChunkKind
    is_composite: bool = False
    title: str = Field(min_length=1)
    objective: str = ""
    status: ChunkStatus | None = None  # Defaults deterministically by horizon/kind
    origin: ChunkOrigin = "init"
    priority: Priority = "normal"
    pinned_by_user: bool = False
    method_hint: str | None = None
    presentation_kind: PresentationKind = "terrafly_board"
    horizon_tier: HorizonTier = "near"
    kp_refs: list[str] = Field(default_factory=list)
    source_refs: list[str] = Field(default_factory=list)
    completion_spec: CompletionSpec | None = None
    payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("title")
    @classmethod
    def _strip_title(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("title must not be blank")
        return stripped


class SeriaEdge(BaseModel):
    before_id: str = Field(min_length=1)
    after_id: str = Field(min_length=1)
    edge_kind: EdgeKind = "prerequisite"


class SeriaState(BaseModel):
    """Complete deterministic in-memory snapshot of one Learn Space's Seria."""

    space_id: uuid.UUID
    user_id: uuid.UUID
    revision: int = 0
    dirty_flags: list[DirtyFlag] = Field(default_factory=list)
    last_planned_at: datetime | None = None
    last_activity_at: datetime | None = None
    active_thread_id: str | None = None
    tracks: dict[str, SeriaTrack] = Field(default_factory=dict)
    chunks: dict[str, SeriaChunk] = Field(default_factory=dict)
    edges: list[SeriaEdge] = Field(default_factory=list)

    def copy_deep(self) -> SeriaState:
        return self.model_copy(deep=True)


# ---------- 9 Atomic Patch Operations ----------------------------------------


class CreateTrackPatch(BaseModel):
    op: Literal["create_track"] = "create_track"
    track_id: str | None = None
    kind: TrackKind
    title: str = Field(min_length=1)
    priority: Priority = "normal"


class AppendChunksPatch(BaseModel):
    op: Literal["append_chunks"] = "append_chunks"
    track_id: str = Field(min_length=1)
    parent_id: str | None = None
    chunks: list[ChunkDraft] = Field(min_length=1)
    edges: list[SeriaEdge] = Field(default_factory=list)


class InsertAfterPatch(BaseModel):
    op: Literal["insert_after"] = "insert_after"
    anchor_chunk_id: str = Field(min_length=1)
    chunks: list[ChunkDraft] = Field(min_length=1)
    edges: list[SeriaEdge] = Field(default_factory=list)


class PushDetourPatch(BaseModel):
    op: Literal["push_detour"] = "push_detour"
    target_chunk_id: str = Field(min_length=1)
    detour_chunks: list[ChunkDraft] = Field(min_length=1)
    reason: str = Field(min_length=1)
    checkpoint: Checkpoint | None = None


class ChunkMetaUpdate(BaseModel):
    """Allowed metadata mutations for `update_chunk_meta` (non-terminal chunks)."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = None
    objective: str | None = None
    priority: Priority | None = None
    method_hint: str | None = None
    presentation_kind: PresentationKind | None = None
    horizon_tier: HorizonTier | None = None
    kp_refs: list[str] | None = None
    source_refs: list[str] | None = None
    completion_spec: CompletionSpec | None = None
    payload: dict[str, Any] | None = None


class UpdateChunkMetaPatch(BaseModel):
    op: Literal["update_chunk_meta"] = "update_chunk_meta"
    chunk_id: str = Field(min_length=1)
    patch_fields: ChunkMetaUpdate


class ReorderChunksPatch(BaseModel):
    op: Literal["reorder_chunks"] = "reorder_chunks"
    track_id: str = Field(min_length=1)
    ordered_ids: list[str] = Field(min_length=1)


class SetPinPatch(BaseModel):
    op: Literal["set_pin"] = "set_pin"
    chunk_id: str = Field(min_length=1)
    pinned: bool


class TransitionStatusPatch(BaseModel):
    op: Literal["transition_status"] = "transition_status"
    chunk_id: str = Field(min_length=1)
    to_status: ChunkStatus
    checkpoint: Checkpoint | None = None
    thread_id: str | None = None
    evidence_ref: str | None = None


class ArchiveMilestonePatch(BaseModel):
    op: Literal["archive_milestone"] = "archive_milestone"
    composite_chunk_id: str = Field(min_length=1)


SeriaPatch = Annotated[
    CreateTrackPatch
    | AppendChunksPatch
    | InsertAfterPatch
    | PushDetourPatch
    | UpdateChunkMetaPatch
    | ReorderChunksPatch
    | SetPinPatch
    | TransitionStatusPatch
    | ArchiveMilestonePatch,
    Field(discriminator="op"),
]


# ---------- Request / Result / Audit / Proposal Models -----------------------


class PatchBatchRequest(BaseModel):
    """Atomic batch of patches submitted to the deterministic engine."""

    expected_revision: int = Field(ge=0)
    actor: ActorKind
    autonomy_level: AutonomyLevel
    trigger_kind: TriggerKind
    reason: str = ""
    evidence_refs: list[str] = Field(default_factory=list)
    patches: list[SeriaPatch] = Field(min_length=1)
    approved_proposal: bool = False
    allow_l2_escalation: bool = False
    proposal_summary: str | None = None


class RevisionRecord(BaseModel):
    space_id: uuid.UUID
    revision: int
    actor: ActorKind
    autonomy_level: AutonomyLevel
    trigger_kind: TriggerKind
    reason: str
    evidence_refs: list[str] = Field(default_factory=list)
    patches: list[dict[str, Any]] = Field(default_factory=list)
    inverse_patches: list[dict[str, Any]] = Field(default_factory=list)
    undone_by_revision: int | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ProposalDraft(BaseModel):
    base_revision: int
    actor: Literal["global_agent", "offline_replan", "system"]
    summary: str
    reason: str
    patches: list[dict[str, Any]]
    evidence_refs: list[str] = Field(default_factory=list)
    escalation_reasons: list[str] = Field(default_factory=list)


class ProposalRecord(BaseModel):
    id: uuid.UUID
    space_id: uuid.UUID
    base_revision: int
    status: ProposalStatus
    actor: Literal["global_agent", "offline_replan", "system"]
    summary: str
    reason: str
    patches: list[dict[str, Any]]
    evidence_refs: list[str] = Field(default_factory=list)
    resolution_note: str | None = None
    applied_revision: int | None = None
    created_at: datetime
    resolved_at: datetime | None = None


class ApplyResult(BaseModel):
    """Outcome of `seria.engine.apply_patches`."""

    applied: bool
    new_state: SeriaState
    revision_record: RevisionRecord | None = None
    escalated_to_proposal: bool = False
    proposal_draft: ProposalDraft | None = None
    auto_returned_chunk_id: str | None = None
    newly_ready_chunk_ids: list[str] = Field(default_factory=list)
    touched_near_chunk_ids: list[str] = Field(default_factory=list)
