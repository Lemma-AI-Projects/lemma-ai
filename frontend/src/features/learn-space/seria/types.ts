/**
 * Seria P1 frontend types mirroring `backend/schemas/seria.py` + `backend/seria/types.py`.
 *
 * Note on wire casing:
 * - Outer HTTP envelopes (`SeriaSnapshot`, `SeriaPatchResult`, `SeriaInitIn`) use camelCase.
 * - Inner kernel domain structs (`SeriaTrack`, `SeriaChunk`, `ReadyFrontierItem`,
 *   `SeriaCheckpoint`, `TrackHorizonStatus`) serialize in snake_case directly from
 *   `backend/seria/types.py`. Keeping the exact wire shapes here prevents silent
 *   mapping drift.
 */

export type SeriaTrackKind = 'primary_goal' | 'exploration' | 'review'
export type SeriaTrackStatus = 'active' | 'paused' | 'archived'
export type SeriaPriority = 'high' | 'normal' | 'low'

export type SeriaChunkKind =
  | 'meta_empty'
  | 'milestone_group'
  | 'concept_intro'
  | 'guided_practice'
  | 'contrastive_drill'
  | 'reading_session'
  | 'synthesis_reflection'
  | 'mastery_check'

export type SeriaChunkStatus =
  | 'draft'
  | 'queued'
  | 'ready'
  | 'active'
  | 'paused'
  | 'detoured'
  | 'completed'
  | 'skipped'
  | 'archived'

export type SeriaPresentationKind =
  | 'terrafly_board'
  | 'pdf_reader'
  | 'practice_drill'
  | 'voice_dialogue'
  | 'conversation'
  | 'meta_onboarding'

export interface SeriaCompletionSpec {
  rule: string
  evidence_target: string
  min_correct_streak?: number | null
  min_mastery?: number | null
  allow_user_manual_complete?: boolean
}

export interface SeriaCheckpoint {
  thread_id?: string | null
  step_index: number
  surface_state_ref?: string | null
  summary: string
  saved_at?: string
}

export interface SeriaTrack {
  id: string
  kind: SeriaTrackKind
  title: string
  status: SeriaTrackStatus
  priority: SeriaPriority
}

export interface SeriaChunk {
  id: string
  track_id: string
  parent_id: string | null
  detour_of: string | null
  order_key: number
  chunk_kind: SeriaChunkKind
  is_composite: boolean
  title: string
  objective: string
  status: SeriaChunkStatus
  origin: string
  priority: SeriaPriority
  pinned_by_user: boolean
  method_hint: string | null
  presentation_kind: SeriaPresentationKind
  horizon_tier: 'near' | 'far'
  kp_refs: string[]
  source_refs: string[]
  completion_spec: SeriaCompletionSpec | null
  checkpoint: SeriaCheckpoint | null
  payload: Record<string, unknown>
  created_revision: number
  updated_revision: number
}

export interface SeriaEdge {
  before_id: string
  after_id: string
  edge_kind: 'prerequisite' | 'recommended'
}

export interface ReadyFrontierItem {
  chunk_id: string
  track_id: string
  track_kind: string
  title: string
  objective: string
  status: SeriaChunkStatus
  chunk_kind: SeriaChunkKind
  presentation_kind: SeriaPresentationKind
  method_hint: string | null
  pinned_by_user: boolean
  has_checkpoint: boolean
  checkpoint_summary: string | null
  is_detour: boolean
}

export interface TrackHorizonStatus {
  track_id: string
  track_kind: string
  near_remaining_count: number
  unexpanded_milestone_ids: string[]
  needs_expansion: boolean
}

export interface SeriaProposal {
  id: string
  space_id: string
  base_revision: number
  status: 'pending' | 'accepted' | 'rejected' | 'expired'
  actor: string
  summary: string
  reason: string
  patches: Record<string, unknown>[]
  evidence_refs: string[]
  resolution_note: string | null
  applied_revision: number | null
  created_at: string
  resolved_at: string | null
}

export interface SeriaSnapshot {
  spaceId: string
  revision: number
  dirtyFlags: string[]
  activeThreadId: string | null
  lastPlannedAt: string | null
  lastActivityAt: string | null
  tracks: SeriaTrack[]
  chunks: SeriaChunk[]
  edges: SeriaEdge[]
  detourStack: string[]
  readyFrontier: ReadyFrontierItem[]
  horizonStatus: TrackHorizonStatus[]
  pendingProposals: SeriaProposal[]
}

export interface SeriaPatchResult {
  applied: boolean
  revision: number
  escalatedToProposal: boolean
  proposal: SeriaProposal | null
  autoReturnedChunkId: string | null
  newlyReadyChunkIds: string[]
  snapshot: SeriaSnapshot
}

export type SeriaInitMode = 'blank' | 'conversation' | 'onboarding'

export interface SeriaInitInput {
  mode: SeriaInitMode
  goalSummary?: string | null
  startingPoint?: string | null
  planNotes?: string | null
}

// ---------- P3: Multi-track, Projections (Grid/Canvas) & Offline Replan ------

export interface SeriaTrackSummary {
  id: string
  kind: SeriaTrackKind
  title: string
  status: SeriaTrackStatus
  priority: SeriaPriority
  completedCount: number
  totalLeafCount: number
  remainingNearCount: number
  unexpandedMilestoneCount: number
  needsExpansion: boolean
}

export interface SeriaProjectedChunk {
  id: string
  trackId: string
  trackKind?: SeriaTrackKind
  parentId: string | null
  detourOf: string | null
  orderKey: number
  chunkKind: SeriaChunkKind
  isComposite: boolean
  title: string
  objective: string
  status: SeriaChunkStatus
  origin: string
  priority: SeriaPriority
  pinnedByUser: boolean
  methodHint: string | null
  presentationKind: SeriaPresentationKind
  horizonTier: 'near' | 'far'
  kpRefs: string[]
  createdRevision: number
  updatedRevision: number
  hasCheckpoint: boolean
  isDetour: boolean
}

export type SeriaGridOrientation = 'goal' | 'exploration' | 'reflection'

export interface SeriaGridProjection {
  mode: 'grid'
  revision: number
  pendingProposalsCount: number
  tracks: SeriaTrackSummary[]
  horizonStatus: TrackHorizonStatus[]
  orientations: {
    goal: {
      trackIds: string[]
      milestones: SeriaProjectedChunk[]
      activeProgress: SeriaProjectedChunk[]
      recommendedNext: ReadyFrontierItem[]
    }
    exploration: {
      trackIds: string[]
      items: SeriaProjectedChunk[]
      recommendedNext: ReadyFrontierItem[]
    }
    reflection: {
      trackIds: string[]
      completedCount: number
      items: SeriaProjectedChunk[]
      recommendedNext: ReadyFrontierItem[]
      resolvedDetours: SeriaProjectedChunk[]
    }
  }
}

export interface SeriaCanvasEdge {
  beforeId: string
  afterId: string
  edgeKind: 'prerequisite' | 'recommended'
}

export interface SeriaCanvasDetourLink {
  fromChunkId: string
  detourChunkId: string
  status: SeriaChunkStatus
}

export interface SeriaCanvasProjection {
  mode: 'canvas'
  revision: number
  tracks: SeriaTrackSummary[]
  nodes: SeriaProjectedChunk[]
  edges: SeriaCanvasEdge[]
  detourLinks: SeriaCanvasDetourLink[]
}

export interface SeriaCreateTrackInput {
  kind: 'exploration' | 'review'
  title: string
  priority?: SeriaPriority
}

export interface SeriaReplanCheckResult {
  decision: 'NO_OP' | 'EXPAND' | 'REPLAN'
  reason: string
  llmCalled: boolean
  applied: boolean
  escalatedToProposal: boolean
  dirtyFlagsCleared: boolean
  revision: number
  proposal: SeriaProposal | null
  targetTrackIds: string[]
  snapshot: SeriaSnapshot
}
