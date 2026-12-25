import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import { SeriaActiveBar } from './SeriaActiveBar'
import { SeriaWanderingLauncher } from './SeriaWanderingLauncher'
import type { SeriaSnapshot } from './types'

const noop = () => undefined

function baseSnapshot(): SeriaSnapshot {
  return {
    spaceId: 'spc_1',
    revision: 4,
    dirtyFlags: ['thread_exited'],
    activeThreadId: 'thr_1',
    lastPlannedAt: null,
    lastActivityAt: null,
    tracks: [
      { id: 'T1', kind: 'primary_goal', title: '不定积分', status: 'active', priority: 'high' },
    ],
    chunks: [
      {
        id: 'C1',
        track_id: 'T1',
        parent_id: null,
        detour_of: null,
        order_key: 1000,
        chunk_kind: 'concept_intro',
        is_composite: false,
        title: '第一类换元法',
        objective: '凑微分',
        status: 'completed',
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
        updated_revision: 2,
      },
      {
        id: 'C2',
        track_id: 'T1',
        parent_id: null,
        detour_of: null,
        order_key: 2000,
        chunk_kind: 'reading_session',
        title: '分部积分讲义',
        is_composite: false,
        objective: '掌握 LIATE 法则',
        status: 'paused',
        origin: 'init',
        priority: 'high',
        pinned_by_user: false,
        method_hint: 'socratic',
        presentation_kind: 'pdf_reader',
        horizon_tier: 'near',
        kp_refs: [],
        source_refs: [],
        completion_spec: null,
        checkpoint: {
          thread_id: 'thr_1',
          step_index: 2,
          surface_state_ref: 'page:pg_2',
          summary: '停在分部积分例题 2',
        },
        payload: {},
        created_revision: 1,
        updated_revision: 4,
      },
      {
        id: 'C3',
        track_id: 'T1',
        parent_id: null,
        detour_of: null,
        order_key: 3000,
        chunk_kind: 'guided_practice',
        title: '三角换元练习',
        is_composite: false,
        objective: '练习 sin/tan 换元',
        status: 'ready',
        origin: 'init',
        priority: 'normal',
        pinned_by_user: true,
        method_hint: 'socratic',
        presentation_kind: 'terrafly_board',
        horizon_tier: 'near',
        kp_refs: [],
        source_refs: [],
        completion_spec: null,
        checkpoint: null,
        payload: {},
        created_revision: 1,
        updated_revision: 3,
      },
    ],
    edges: [],
    detourStack: [],
    readyFrontier: [
      {
        chunk_id: 'C2',
        track_id: 'T1',
        track_kind: 'primary_goal',
        title: '分部积分讲义',
        objective: '掌握 LIATE 法则',
        status: 'paused',
        chunk_kind: 'reading_session',
        presentation_kind: 'pdf_reader',
        method_hint: 'socratic',
        pinned_by_user: false,
        has_checkpoint: true,
        checkpoint_summary: '停在分部积分例题 2',
        is_detour: false,
      },
    ],
    horizonStatus: [
      {
        track_id: 'T1',
        track_kind: 'primary_goal',
        near_remaining_count: 1,
        unexpanded_milestone_ids: ['M2'],
        needs_expansion: true,
      },
    ],
    pendingProposals: [],
  }
}

describe('SeriaWanderingLauncher & SeriaActiveBar（静态渲染断言）', () => {
  it('renders resume checkpoint card, frontier card, drag/pin controls, and expand CTA', () => {
    const html = renderToStaticMarkup(
      <SeriaWanderingLauncher
        snapshot={baseSnapshot()}
        onInit={noop}
        onActivateChunk={noop}
        onCompleteChunk={noop}
        onTogglePin={noop}
        onReorderTrack={noop}
        onExpandMilestone={noop}
      />
    )

    expect(html).toContain('data-seria-resume-card')
    expect(html).toContain('停在分部积分例题 2')
    expect(html).toContain('继续学习')
    expect(html).toContain('data-seria-frontier-card="C2"')
    expect(html).toContain('展开下一阶段')
    expect(html).toContain('aria-label="固定 分部积分讲义"')
    expect(html).toContain('aria-label="取消固定 三角换元练习"')
    expect(html).toContain('aria-label="上移 三角换元练习"')
    // Completed C1 must NOT render drag/pin buttons
    expect(html).not.toContain('aria-label="固定 第一类换元法"')
  })

  it('renders blank + onboarding init form when uninitialized', () => {
    const html = renderToStaticMarkup(
      <SeriaWanderingLauncher
        snapshot={undefined}
        onInit={noop}
        onActivateChunk={noop}
        onCompleteChunk={noop}
        onTogglePin={noop}
        onReorderTrack={noop}
        onExpandMilestone={noop}
      />
    )
    expect(html).toContain('data-seria-init-panel')
    expect(html).toContain('生成学习序列')
    expect(html).toContain('先自由探索（空白起手）')
  })

  it('renders active bar with checkpoint & complete controls', () => {
    const active = { ...baseSnapshot().chunks[1], status: 'active' as const }
    const html = renderToStaticMarkup(
      <SeriaActiveBar
        chunk={active}
        onSaveCheckpoint={noop}
        onComplete={noop}
      />
    )
    expect(html).toContain('data-seria-active-bar')
    expect(html).toContain('分部积分讲义')
    expect(html).toContain('存断点暂停')
    expect(html).toContain('完成此步')
  })
})
