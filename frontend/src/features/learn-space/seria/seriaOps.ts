/**
 * Pure deterministic helpers for Seria Wandering Mode UI.
 *
 * Kept UI-free so drag-and-drop reorder math, terminal immutability guards,
 * and checkpoint surface-ref round-trips can be pinned with fast Vitest specs.
 */

import type {
  SeriaCheckpoint,
  SeriaChunk,
  SeriaChunkStatus,
  SeriaSnapshot,
} from './types'

const TERMINAL_STATUSES: ReadonlySet<SeriaChunkStatus> = new Set([
  'completed',
  'skipped',
  'archived',
])

const PAGE_REF_PREFIX = 'page:'

export function isTerminalStatus(status: SeriaChunkStatus): boolean {
  return TERMINAL_STATUSES.has(status)
}

/**
 * Compute the new `ordered_ids` array for a `reorder_chunks` patch when a
 * learner drags `sourceId` onto `targetId` within `trackId`.
 *
 * Terminal chunks (`completed` / `skipped` / `archived`) and composite
 * milestones are excluded so immutable learning history is never sent to
 * `reorder_chunks` (which V02 would refuse). Returns `null` when the move is
 * invalid or leaves the order unchanged.
 */
export function computeTrackReorderIds(
  chunks: readonly SeriaChunk[],
  trackId: string,
  sourceId: string,
  targetId: string
): string[] | null {
  if (sourceId === targetId) return null

  const mutable = chunks
    .filter(
      (chunk) =>
        chunk.track_id === trackId &&
        !chunk.is_composite &&
        !isTerminalStatus(chunk.status)
    )
    .sort((a, b) =>
      a.order_key !== b.order_key
        ? a.order_key - b.order_key
        : a.id.localeCompare(b.id)
    )

  const fromIdx = mutable.findIndex((chunk) => chunk.id === sourceId)
  const toIdx = mutable.findIndex((chunk) => chunk.id === targetId)
  if (fromIdx < 0 || toIdx < 0 || fromIdx === toIdx) return null

  const ids = mutable.map((chunk) => chunk.id)
  const [moved] = ids.splice(fromIdx, 1)
  ids.splice(toIdx, 0, moved)
  return ids
}

/**
 * Move `chunkId` up (`-1`) or down (`+1`) among mutable non-composite chunks in
 * its track. Accessible keyboard/button equivalent of drag-and-drop.
 */
export function computeStepReorderIds(
  chunks: readonly SeriaChunk[],
  trackId: string,
  chunkId: string,
  delta: -1 | 1
): string[] | null {
  const mutable = chunks
    .filter(
      (chunk) =>
        chunk.track_id === trackId &&
        !chunk.is_composite &&
        !isTerminalStatus(chunk.status)
    )
    .sort((a, b) =>
      a.order_key !== b.order_key
        ? a.order_key - b.order_key
        : a.id.localeCompare(b.id)
    )

  const index = mutable.findIndex((chunk) => chunk.id === chunkId)
  const targetIndex = index + delta
  if (index < 0 || targetIndex < 0 || targetIndex >= mutable.length) return null

  return computeTrackReorderIds(
    chunks,
    trackId,
    chunkId,
    mutable[targetIndex].id
  )
}

export function formatSurfacePageRef(pageId: string | null | undefined): string | null {
  const trimmed = pageId?.trim()
  return trimmed ? `${PAGE_REF_PREFIX}${trimmed}` : null
}

export function parseSurfacePageId(surfaceRef: string | null | undefined): string | null {
  if (!surfaceRef) return null
  if (!surfaceRef.startsWith(PAGE_REF_PREFIX)) return null
  const id = surfaceRef.slice(PAGE_REF_PREFIX.length).trim()
  return id || null
}

export function buildExitCheckpoint(params: {
  threadId?: string | null
  pageId?: string | null
  stepIndex?: number
  summary?: string
}): SeriaCheckpoint {
  return {
    thread_id: params.threadId ?? null,
    step_index: Math.max(0, params.stepIndex ?? 0),
    surface_state_ref: formatSurfacePageRef(params.pageId),
    summary: (params.summary ?? '').trim(),
  }
}

export function findActiveChunk(snapshot: SeriaSnapshot | null | undefined): SeriaChunk | null {
  if (!snapshot) return null
  return (
    snapshot.chunks.find((c) => !c.is_composite && c.status === 'active') ?? null
  )
}

export function findResumableChunk(
  snapshot: SeriaSnapshot | null | undefined
): SeriaChunk | null {
  if (!snapshot) return null
  const active = findActiveChunk(snapshot)
  if (active) return active
  return (
    snapshot.chunks.find((c) => !c.is_composite && c.status === 'paused') ?? null
  )
}

export function isMetaOnlySnapshot(snapshot: SeriaSnapshot | null | undefined): boolean {
  if (!snapshot) return false
  const nonTerminal = snapshot.chunks.filter(
    (c) => !c.is_composite && !isTerminalStatus(c.status)
  )
  return nonTerminal.length === 1 && nonTerminal[0].chunk_kind === 'meta_empty'
}

export const CHUNK_KIND_LABELS: Record<string, string> = {
  meta_empty: '探索起点',
  milestone_group: '阶段目标',
  concept_intro: '概念引入',
  guided_practice: '引导练习',
  contrastive_drill: '对比辨析',
  reading_session: '精读伴学',
  synthesis_reflection: '复盘联结',
  mastery_check: '掌握检验',
}

export const CHUNK_STATUS_LABELS: Record<SeriaChunkStatus, string> = {
  draft: '远期草案',
  queued: '等待先修',
  ready: '可开始',
  active: '进行中',
  paused: '已暂停',
  detoured: '绕路挂起',
  completed: '已完成',
  skipped: '已跳过',
  archived: '已归档',
}

export const MAX_ACTIVE_TRACKS = 3

export const TRACK_KIND_LABELS: Record<string, string> = {
  primary_goal: '主目标',
  exploration: '探索',
  review: '复习',
}
