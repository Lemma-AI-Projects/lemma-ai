import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import { SeriaDetourBanner } from './SeriaDetourBanner'
import { SeriaProposalInbox } from './SeriaProposalInbox'
import type { SeriaChunk, SeriaProposal } from './types'

const noop = () => undefined

const sampleDetour: SeriaChunk = {
  id: 'D1',
  track_id: 'T1',
  parent_id: null,
  detour_of: 'C2',
  order_key: 4000,
  chunk_kind: 'contrastive_drill',
  is_composite: false,
  title: '短元音与长元音辨识',
  objective: '区分 كِتاب 与 كاتِب',
  status: 'active',
  origin: 'remedial_detour',
  priority: 'high',
  pinned_by_user: false,
  method_hint: 'socratic',
  presentation_kind: 'voice_dialogue',
  horizon_tier: 'near',
  kp_refs: ['kp_vowel'],
  source_refs: [],
  completion_spec: {
    rule: 'evidence_threshold',
    evidence_target: '连续答对 2 组对比',
  },
  checkpoint: null,
  payload: {},
  created_revision: 5,
  updated_revision: 5,
}

const sampleMain: SeriaChunk = {
  ...sampleDetour,
  id: 'C2',
  detour_of: null,
  title: '脱离中文释义的单词识别',
  status: 'detoured',
  origin: 'init',
  created_revision: 1,
}

const sampleProposal: SeriaProposal = {
  id: 'prop-1',
  space_id: 'spc-1',
  base_revision: 5,
  status: 'pending',
  actor: 'global_agent',
  summary: '建议跳过已掌握单元「短句阅读」',
  reason: '证据表明该单元覆盖的知识点已具备掌握（该单元已被你固定，仅作建议）',
  patches: [{ op: 'transition_status', chunk_id: 'C3', to_status: 'skipped' }],
  evidence_refs: ['knowledge_evidence:ev-1', 'kp:kp_sentence'],
  resolution_note: null,
  applied_revision: null,
  created_at: '2026-12-25T12:00:00Z',
  resolved_at: null,
}

describe('Seria P2 Governance UI（静态渲染断言）', () => {
  it('renders L3 Detour banner with return target, rationale toggle, and undo CTA', () => {
    const html = renderToStaticMarkup(
      <SeriaDetourBanner
        detourChunk={sampleDetour}
        returnTargetChunk={sampleMain}
        onUndoDetour={noop}
      />
    )
    expect(html).toContain('data-seria-detour-banner')
    expect(html).toContain('L3 临时补救')
    expect(html).toContain('短元音与长元音辨识')
    expect(html).toContain('脱离中文释义的单词识别')
    expect(html).toContain('查看依据')
    expect(html).toContain('撤销并返回主线')
  })

  it('renders nothing for empty L2 proposal inbox and full card for pending proposal', () => {
    expect(
      renderToStaticMarkup(<SeriaProposalInbox proposals={[]} onResolve={noop} />)
    ).toBe('')

    const html = renderToStaticMarkup(
      <SeriaProposalInbox proposals={[sampleProposal]} onResolve={noop} />
    )
    expect(html).toContain('data-seria-proposal-inbox')
    expect(html).toContain('待确认的序列建议（L2 · 1）')
    expect(html).toContain('建议跳过已掌握单元「短句阅读」')
    expect(html).toContain('状态变更 / 跳过（共 1 项操作）')
    expect(html).toContain('采纳变更')
    expect(html).toContain('拒绝')
  })
})
