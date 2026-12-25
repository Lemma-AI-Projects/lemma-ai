import { describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'

import { SeriaCanvasEvolutionView } from './SeriaCanvasEvolutionView'
import { SeriaGridOrientationPanel } from './SeriaGridOrientationPanel'
import { SeriaWanderingLauncher } from './SeriaWanderingLauncher'
import type {
  SeriaCanvasProjection,
  SeriaGridProjection,
  SeriaProposal,
  SeriaSnapshot,
} from './types'

const GRID_PROJECTION: SeriaGridProjection = {
  mode: 'grid',
  revision: 4,
  pendingProposalsCount: 1,
  tracks: [
    {
      id: 'trk_primary',
      kind: 'primary_goal',
      title: '微积分不定积分',
      status: 'active',
      priority: 'high',
      completedCount: 1,
      totalLeafCount: 3,
      remainingNearCount: 1,
      unexpandedMilestoneCount: 1,
      needsExpansion: true,
    },
    {
      id: 'trk_exp',
      kind: 'exploration',
      title: '几何直觉探索',
      status: 'active',
      priority: 'normal',
      completedCount: 0,
      totalLeafCount: 1,
      remainingNearCount: 1,
      unexpandedMilestoneCount: 0,
      needsExpansion: false,
    },
  ],
  horizonStatus: [
    {
      track_id: 'trk_primary',
      track_kind: 'primary_goal',
      near_remaining_count: 1,
      unexpanded_milestone_ids: ['M2'],
      needs_expansion: true,
    },
  ],
  orientations: {
    goal: {
      trackIds: ['trk_primary'],
      milestones: [
        {
          id: 'M1',
          trackId: 'trk_primary',
          trackKind: 'primary_goal',
          parentId: null,
          detourOf: null,
          orderKey: 1000,
          chunkKind: 'milestone_group',
          isComposite: true,
          title: '阶段一：基本积分',
          objective: '',
          status: 'queued',
          origin: 'milestone',
          priority: 'normal',
          pinnedByUser: false,
          methodHint: null,
          presentationKind: 'terrafly_board',
          horizonTier: 'near',
          kpRefs: [],
          createdRevision: 1,
          updatedRevision: 1,
          hasCheckpoint: false,
          isDetour: false,
        },
        {
          id: 'M2',
          trackId: 'trk_primary',
          trackKind: 'primary_goal',
          parentId: null,
          detourOf: null,
          orderKey: 2000,
          chunkKind: 'milestone_group',
          isComposite: true,
          title: '阶段二：分部积分',
          objective: '',
          status: 'draft',
          origin: 'milestone',
          priority: 'normal',
          pinnedByUser: false,
          methodHint: null,
          presentationKind: 'terrafly_board',
          horizonTier: 'far',
          kpRefs: [],
          createdRevision: 1,
          updatedRevision: 1,
          hasCheckpoint: false,
          isDetour: false,
        },
      ],
      activeProgress: [],
      recommendedNext: [
        {
          chunk_id: 'C2',
          track_id: 'trk_primary',
          track_kind: 'primary_goal',
          title: '第一类换元积分练习',
          objective: '独立识别凑微分结构',
          status: 'ready',
          chunk_kind: 'guided_practice',
          presentation_kind: 'terrafly_board',
          method_hint: 'socratic',
          pinned_by_user: false,
          has_checkpoint: false,
          checkpoint_summary: null,
          is_detour: false,
        },
      ],
    },
    exploration: {
      trackIds: ['trk_exp'],
      items: [
        {
          id: 'E1',
          trackId: 'trk_exp',
          trackKind: 'exploration',
          parentId: null,
          detourOf: null,
          orderKey: 1000,
          chunkKind: 'concept_intro',
          isComposite: false,
          title: '黎曼和面积直觉',
          objective: '从曲边梯形看积分',
          status: 'ready',
          origin: 'user_branch',
          priority: 'normal',
          pinnedByUser: false,
          methodHint: 'direct_explanation',
          presentationKind: 'terrafly_board',
          horizonTier: 'near',
          kpRefs: [],
          createdRevision: 2,
          updatedRevision: 2,
          hasCheckpoint: false,
          isDetour: false,
        },
      ],
      recommendedNext: [],
    },
    reflection: {
      trackIds: [],
      completedCount: 1,
      items: [
        {
          id: 'C1',
          trackId: 'trk_primary',
          trackKind: 'primary_goal',
          parentId: 'M1',
          detourOf: null,
          orderKey: 1000,
          chunkKind: 'concept_intro',
          isComposite: false,
          title: '原函数概念',
          objective: '理解原函数',
          status: 'completed',
          origin: 'init',
          priority: 'normal',
          pinnedByUser: false,
          methodHint: 'direct_explanation',
          presentationKind: 'terrafly_board',
          horizonTier: 'near',
          kpRefs: [],
          createdRevision: 1,
          updatedRevision: 3,
          hasCheckpoint: false,
          isDetour: false,
        },
      ],
      recommendedNext: [],
      resolvedDetours: [
        {
          id: 'D1',
          trackId: 'trk_primary',
          trackKind: 'primary_goal',
          parentId: null,
          detourOf: 'C1',
          orderKey: 1100,
          chunkKind: 'contrastive_drill',
          isComposite: false,
          title: '导数与原函数辨析补救',
          objective: '区分求导与积分方向',
          status: 'completed',
          origin: 'remedial_detour',
          priority: 'high',
          pinnedByUser: false,
          methodHint: 'socratic',
          presentationKind: 'terrafly_board',
          horizonTier: 'near',
          kpRefs: [],
          createdRevision: 2,
          updatedRevision: 3,
          hasCheckpoint: false,
          isDetour: true,
        },
      ],
    },
  },
}

const SAMPLE_PROPOSAL: SeriaProposal = {
  id: 'prop-1',
  space_id: 'space-1',
  base_revision: 4,
  status: 'pending',
  actor: 'offline_replan',
  summary: '建议新增薄弱项巩固复习轨',
  reason: '检测到分部积分先修概念遗忘回退',
  patches: [{ op: 'create_track', kind: 'review', title: '薄弱项巩固' }],
  evidence_refs: ['knowledge_evidence:ev-9'],
  resolution_note: null,
  applied_revision: null,
  created_at: '2026-12-25T10:00:00Z',
  resolved_at: null,
}

describe('SeriaGridOrientationPanel', () => {
  it('renders Goal orientation with next step, Rolling Horizon milestones, expand CTA, and L2 proposal inbox', () => {
    const html = renderToStaticMarkup(
      <SeriaGridOrientationPanel
        projection={GRID_PROJECTION}
        pendingProposals={[SAMPLE_PROPOSAL]}
        initialOrientation="goal"
        onOpenFocus={vi.fn()}
        onExpandMilestone={vi.fn()}
        onCreateTrack={vi.fn()}
        onResolveProposal={vi.fn()}
      />
    )
    expect(html).toContain('data-seria-grid-panel')
    expect(html).toContain('第一类换元积分练习')
    expect(html).toContain('阶段二：分部积分 (远期)')
    expect(html).toContain('展开下一阶段')
    expect(html).toContain('建议新增薄弱项巩固复习轨')
  })

  it('renders Exploration orientation and disables track creation when 3-track cap is reached', () => {
    const capped: SeriaGridProjection = {
      ...GRID_PROJECTION,
      tracks: [
        ...GRID_PROJECTION.tracks,
        {
          id: 'trk_rev',
          kind: 'review',
          title: '复习轨',
          status: 'active',
          priority: 'normal',
          completedCount: 0,
          totalLeafCount: 1,
          remainingNearCount: 1,
          unexpandedMilestoneCount: 0,
          needsExpansion: false,
        },
      ],
    }
    const html = renderToStaticMarkup(
      <SeriaGridOrientationPanel
        projection={capped}
        initialOrientation="exploration"
        onCreateTrack={vi.fn()}
      />
    )
    expect(html).toContain('data-seria-grid-exploration')
    expect(html).toContain('黎曼和面积直觉')
    expect(html).toContain('3/3 活跃轨道')
    expect(html).toContain('已达 3 条活跃轨道上限')
  })

  it('renders Reflection orientation with completed count and resolved detours', () => {
    const html = renderToStaticMarkup(
      <SeriaGridOrientationPanel
        projection={GRID_PROJECTION}
        initialOrientation="reflection"
        onOpenFocus={vi.fn()}
        onCreateTrack={vi.fn()}
      />
    )
    expect(html).toContain('data-seria-grid-reflection')
    expect(html).toContain('已完成 1 个单元')
    expect(html).toContain('导数与原函数辨析补救')
  })
})

describe('SeriaCanvasEvolutionView', () => {
  it('renders multi-track immutable nodes, prerequisite links, and detour rebound badges', () => {
    const projection: SeriaCanvasProjection = {
      mode: 'canvas',
      revision: 5,
      tracks: GRID_PROJECTION.tracks,
      nodes: [
        GRID_PROJECTION.orientations.reflection.items[0],
        GRID_PROJECTION.orientations.reflection.resolvedDetours[0],
      ],
      edges: [{ beforeId: 'C1', afterId: 'D1', edgeKind: 'prerequisite' }],
      detourLinks: [{ fromChunkId: 'C1', detourChunkId: 'D1', status: 'completed' }],
    }
    const html = renderToStaticMarkup(
      <SeriaCanvasEvolutionView projection={projection} onInspectChunk={vi.fn()} />
    )
    expect(html).toContain('data-seria-canvas-evolution')
    expect(html).toContain('原函数概念')
    expect(html).toContain('导数与原函数辨析补救')
    expect(html).toContain('补救支线 · 完成后回弹至「原函数概念」')
    expect(html).toContain('先修依赖')
  })

  it('renders honest empty state when no trajectory nodes exist', () => {
    const html = renderToStaticMarkup(
      <SeriaCanvasEvolutionView
        projection={{ mode: 'canvas', revision: 1, tracks: [], nodes: [], edges: [], detourLinks: [] }}
      />
    )
    expect(html).toContain('data-seria-canvas-empty')
  })
})

describe('SeriaWanderingLauncher multi-track filter', () => {
  it('shows track filter bar when >= 2 active tracks exist', () => {
    const snapshot: SeriaSnapshot = {
      spaceId: 'space-1',
      revision: 2,
      dirtyFlags: [],
      activeThreadId: null,
      lastPlannedAt: null,
      lastActivityAt: null,
      tracks: [
        { id: 'trk_primary', kind: 'primary_goal', title: '主目标', status: 'active', priority: 'high' },
        { id: 'trk_exp', kind: 'exploration', title: '几何探索', status: 'active', priority: 'normal' },
      ],
      chunks: [
        {
          id: 'C1',
          track_id: 'trk_primary',
          parent_id: null,
          detour_of: null,
          order_key: 1000,
          chunk_kind: 'concept_intro',
          is_composite: false,
          title: '原函数',
          objective: '理解原函数',
          status: 'ready',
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
        },
        {
          id: 'E1',
          track_id: 'trk_exp',
          parent_id: null,
          detour_of: null,
          order_key: 1000,
          chunk_kind: 'concept_intro',
          is_composite: false,
          title: '黎曼和',
          objective: '看几何面积',
          status: 'ready',
          origin: 'user_branch',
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
          created_revision: 2,
          updated_revision: 2,
        },
      ],
      edges: [],
      detourStack: [],
      readyFrontier: [],
      horizonStatus: [],
      pendingProposals: [],
    }
    const html = renderToStaticMarkup(
      <SeriaWanderingLauncher
        snapshot={snapshot}
        onInit={vi.fn()}
        onActivateChunk={vi.fn()}
        onCompleteChunk={vi.fn()}
        onTogglePin={vi.fn()}
        onReorderTrack={vi.fn()}
        onExpandMilestone={vi.fn()}
      />
    )
    expect(html).toContain('data-seria-track-filter')
    expect(html).toContain('全部轨道 (2)')
    expect(html).toContain('探索 · 几何探索')
  })
})
