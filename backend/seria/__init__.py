"""Seria: Space-level dynamic learning sequence state machine (pure kernel).

Public facade for `backend/seria/`. Zero LLM dependencies; all mutations are
validated deterministically via `apply_patches` and persisted atomically with
optimistic revision checks through `seria.store`.
"""

from seria.detour import detour_depth, detour_stack, non_terminal_detours_of
from seria.engine import apply_patches, build_undo_request
from seria.errors import (
    ChunkNotFoundError,
    ProposalNotFoundError,
    ProposalStateError,
    RevisionNotFoundError,
    SeriaError,
    SeriaValidationError,
    StaleRevisionError,
    TrackNotFoundError,
    UndoNotAllowedError,
    ValidationViolation,
)
from seria.frontier import (
    ReadyFrontierItem,
    TrackHorizonStatus,
    ViewMode,
    compute_ready_frontier,
    prerequisites_satisfied,
    project_for_view,
    reconcile_readiness,
    rolling_horizon_status,
)
from seria.fsm import (
    ALLOWED_TRANSITIONS,
    TERMINAL_STATUSES,
    can_transition,
    is_terminal,
    satisfies_prerequisite,
)
from seria.precheck import (
    LearnerStateSignal,
    PrecheckDecisionKind,
    PrecheckResult,
    evaluate_offline_replan,
)
from seria.reactions import (
    DEFAULT_DETOUR_COOLDOWN_MINUTES,
    DEFAULT_STRUGGLE_STREAK_THRESHOLD,
    CoordinatorFindingKind,
    EvidenceReactionSignal,
    ReactionDirective,
    ReactionKind,
    evaluate_evidence_reaction,
)
from seria.slice import DEFAULT_SERIA_SLICE_MAX_CHARS, render_seria_slice
from seria.types import (
    MAX_ACTIVE_TRACKS,
    MAX_DETOUR_DEPTH,
    MAX_NEAR_CHURN_PER_PATCH,
    MAX_TREE_DEPTH,
    ApplyResult,
    AppendChunksPatch,
    ArchiveMilestonePatch,
    Checkpoint,
    ChunkDraft,
    ChunkMetaUpdate,
    CompletionSpec,
    CreateTrackPatch,
    InsertAfterPatch,
    PatchBatchRequest,
    ProposalDraft,
    ProposalRecord,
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
    validate_chunk_payload,
)

__all__ = [
    "ALLOWED_TRANSITIONS",
    "DEFAULT_DETOUR_COOLDOWN_MINUTES",
    "DEFAULT_SERIA_SLICE_MAX_CHARS",
    "DEFAULT_STRUGGLE_STREAK_THRESHOLD",
    "MAX_ACTIVE_TRACKS",
    "MAX_DETOUR_DEPTH",
    "MAX_NEAR_CHURN_PER_PATCH",
    "MAX_TREE_DEPTH",
    "TERMINAL_STATUSES",
    "ApplyResult",
    "AppendChunksPatch",
    "ArchiveMilestonePatch",
    "Checkpoint",
    "ChunkDraft",
    "ChunkMetaUpdate",
    "ChunkNotFoundError",
    "CompletionSpec",
    "CoordinatorFindingKind",
    "CreateTrackPatch",
    "EvidenceReactionSignal",
    "InsertAfterPatch",
    "LearnerStateSignal",
    "PatchBatchRequest",
    "PrecheckDecisionKind",
    "PrecheckResult",
    "ProposalDraft",
    "ProposalNotFoundError",
    "ProposalRecord",
    "ProposalStateError",
    "PushDetourPatch",
    "ReactionDirective",
    "ReactionKind",
    "ReadyFrontierItem",
    "ReorderChunksPatch",
    "RevisionNotFoundError",
    "RevisionRecord",
    "SeriaChunk",
    "SeriaEdge",
    "SeriaError",
    "SeriaPatch",
    "SeriaState",
    "SeriaTrack",
    "SeriaValidationError",
    "SetPinPatch",
    "StaleRevisionError",
    "TrackHorizonStatus",
    "TrackNotFoundError",
    "TransitionStatusPatch",
    "UndoNotAllowedError",
    "UpdateChunkMetaPatch",
    "ValidationViolation",
    "ViewMode",
    "apply_patches",
    "build_undo_request",
    "can_transition",
    "clear_space_dirty_flags",
    "commit_patches",
    "compute_ready_frontier",
    "count_offline_replans_today",
    "create_proposal",
    "detour_depth",
    "detour_stack",
    "evaluate_evidence_reaction",
    "evaluate_offline_replan",
    "is_terminal",
    "list_dirty_candidate_spaces",
    "list_proposals",
    "list_revisions",
    "load_state",
    "mark_space_dirty",
    "non_terminal_detours_of",
    "prerequisites_satisfied",
    "project_for_view",
    "reconcile_readiness",
    "render_seria_slice",
    "resolve_proposal",
    "rolling_horizon_status",
    "satisfies_prerequisite",
    "undo_revision",
    "validate_chunk_payload",
]

_STORE_EXPORTS = frozenset(
    {
        "clear_space_dirty_flags",
        "commit_patches",
        "count_offline_replans_today",
        "create_proposal",
        "list_dirty_candidate_spaces",
        "list_proposals",
        "list_revisions",
        "load_state",
        "mark_space_dirty",
        "resolve_proposal",
        "undo_revision",
    }
)


def __getattr__(name: str):
    if name in _STORE_EXPORTS:
        from seria import store

        return getattr(store, name)
    raise AttributeError(f"module 'seria' has no attribute {name!r}")
