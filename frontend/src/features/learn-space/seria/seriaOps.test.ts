import { describe, expect, it } from 'vitest'

import {
  buildExitCheckpoint,
  computeStepReorderIds,
  computeTrackReorderIds,
  findActiveChunk,
  findResumableChunk,
  formatSurfacePageRef,
  isMetaOnlySnapshot,
  parseSurfacePageId,
} from './seriaOps'
import type { SeriaChunk, SeriaSnapshot } from './types'

function makeChunk(overrides: Partial<SeriaChunk> & { id: string }): SeriaChunk {
  return {
    track_id: 'T1',
    parent_id: null,
    detour_of: null,
    order_key: 1000,
    chunk_kind: 'concept_intro',
    is_composite: false,
    title: overrides.id,
    objective: 'obj',
    status: 'queued',
    origin: 'init',
    priority: 'normal',
    pinned_by_user: false,
    method_hint: 'direct_explanation',
    presentation_kind: 'terrafly_board',
    horizon_tier: 'near',
    kp_refs: [],
    source_refs: [],
    completion_spec: null,
    checkpoint: null,
    payload: {},
    created_revision: 1,
    updated_revision: 1,
    ...overrides,
  }
}

describe('seriaOps', () => {
  it('reorders only mutable non-composite chunks in track and excludes completed history', () => {
    const chunks = [
      makeChunk({ id: 'C1', order_key: 1000, status: 'completed' }),
      makeChunk({ id: 'M1', order_key: 1500, is_composite: true, chunk_kind: 'milestone_group' }),
      makeChunk({ id: 'C2', order_key: 2000, status: 'ready' }),
      makeChunk({ id: 'C3', order_key: 3000, status: 'queued' }),
      makeChunk({ id: 'C4', order_key: 4000, status: 'queued' }),
    ]

    expect(computeTrackReorderIds(chunks, 'T1', 'C4', 'C2')).toEqual(['C4', 'C2', 'C3'])
    // Dragging a completed chunk is refused
    expect(computeTrackReorderIds(chunks, 'T1', 'C1', 'C2')).toBeNull()
    // Step up/down moves cleanly within mutable slice
    expect(computeStepReorderIds(chunks, 'T1', 'C3', -1)).toEqual(['C3', 'C2', 'C4'])
    expect(computeStepReorderIds(chunks, 'T1', 'C2', -1)).toBeNull()
    expect(computeStepReorderIds(chunks, 'T1', 'C4', 1)).toBeNull()
  })

  it('round-trips page surface refs and builds exit checkpoints', () => {
    const ref = formatSurfacePageRef('page-uuid-123')
    expect(ref).toBe('page:page-uuid-123')
    expect(parseSurfacePageId(ref)).toBe('page-uuid-123')
    expect(parseSurfacePageId('board:frame-1')).toBeNull()

    const cp = buildExitCheckpoint({
      threadId: 'thr_1',
      pageId: 'page-uuid-123',
      stepIndex: 3,
      summary: '  读到第三段  ',
    })
    expect(cp).toEqual({
      thread_id: 'thr_1',
      step_index: 3,
      surface_state_ref: 'page:page-uuid-123',
      summary: '读到第三段',
    })
  })

  it('detects active/resumable chunks and meta-only snapshots', () => {
    const snap: SeriaSnapshot = {
      spaceId: 'spc_1',
      revision: 1,
      dirtyFlags: [],
      activeThreadId: null,
      lastPlannedAt: null,
      lastActivityAt: null,
      tracks: [],
      chunks: [makeChunk({ id: 'chk_meta_01', chunk_kind: 'meta_empty', status: 'ready' })],
      edges: [],
      detourStack: [],
      readyFrontier: [],
      horizonStatus: [],
      pendingProposals: [],
    }
    expect(isMetaOnlySnapshot(snap)).toBe(true)
    expect(findActiveChunk(snap)).toBeNull()

    const paused = makeChunk({
      id: 'C2',
      status: 'paused',
      checkpoint: { step_index: 2, summary: '停在例题 2' },
    })
    snap.chunks = [paused]
    expect(isMetaOnlySnapshot(snap)).toBe(false)
    expect(findResumableChunk(snap)?.id).toBe('C2')
  })
})
