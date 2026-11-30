import { describe, expect, it } from 'vitest'

import { buildStreamItems, type BuildStreamItem } from './buildStream'
import type { BuildRound, BuildStatus, BuildStep, CourseBuild } from './courseBuildApi'

const ROUND1: BuildRound = {
  round: 1,
  questions: [{ id: 'r1-1', question: '学到什么程度？', options: ['会做常规题', '能做难题'], answer: '会做常规题' }],
}
const ROUND2: BuildRound = {
  round: 2,
  questions: [{ id: 'r2-1', question: '先学哪一块？', options: ['速度', '加速度'], answer: '速度' }],
}

function build(
  step: BuildStep,
  status: BuildStatus,
  extra: Partial<CourseBuild> = {}
): CourseBuild {
  return {
    courseId: 'c1',
    step,
    status,
    error: status === 'failed' ? { code: 'ai_timeout', problems: [] } : null,
    originalRequest: '想学高一物理',
    name: null,
    questionnaire: null,
    submittedRounds: [],
    updatedAt: '2026-11-30T10:00:00Z',
    ...extra,
  }
}

/** 每一条的简写：request、status:文字、failure:文字、receipt:轮次、cards。 */
function shape(items: BuildStreamItem[]): string[] {
  return items.map((item) => {
    switch (item.kind) {
      case 'request':
        return 'request'
      case 'status':
        return `status:${item.text}`
      case 'failure':
        return `failure:${item.text}`
      case 'receipt':
        return `receipt:${item.round.round}`
      case 'cards':
        return 'cards'
    }
  })
}

const BOTH = { submittedRounds: [ROUND1, ROUND2] }

describe('buildStreamItems', () => {
  it.each<[BuildStep, BuildStatus, Partial<CourseBuild>, string[]]>([
    ['intake', 'running', {}, ['request', 'status:正在读你的话…']],
    ['intake', 'failed', {}, ['request', 'failure:读你的话没有完成：AI 超时了。']],
    ['answer_round1', 'waiting_user', { questionnaire: ROUND1 }, ['request']],
    ['followup', 'running', { submittedRounds: [ROUND1] }, ['request', 'receipt:1', 'status:正在准备第二轮问题…']],
    ['followup', 'failed', { submittedRounds: [ROUND1] }, ['request', 'receipt:1', 'failure:准备第二轮问题没有完成：AI 超时了。']],
    ['answer_round2', 'waiting_user', { submittedRounds: [ROUND1], questionnaire: ROUND2 }, ['request', 'receipt:1']],
    ['draw_map', 'running', BOTH, ['request', 'receipt:1', 'receipt:2', 'cards']],
    ['draw_map', 'failed', BOTH, ['request', 'receipt:1', 'receipt:2', 'failure:梳理知识地图没有完成：AI 超时了。']],
    ['cross_check_map', 'running', BOTH, ['request', 'receipt:1', 'receipt:2', 'cards']],
    ['cross_check_map', 'failed', BOTH, ['request', 'receipt:1', 'receipt:2', 'failure:梳理知识地图没有完成：AI 超时了。']],
    ['arrange_syllabus', 'running', BOTH, ['request', 'receipt:1', 'receipt:2', 'cards']],
    ['arrange_syllabus', 'failed', BOTH, ['request', 'receipt:1', 'receipt:2', 'failure:编排课表没有完成：AI 超时了。']],
    ['review', 'waiting_user', BOTH, ['request', 'receipt:1', 'receipt:2', 'cards']],
    ['done', 'done', BOTH, ['request', 'receipt:1', 'receipt:2', 'cards']],
  ])('%s / %s', (step, status, extra, expected) => {
    expect(shape(buildStreamItems(build(step, status, extra)))).toEqual(expected)
  })

  it('leaves out a first round that had no question', () => {
    expect(shape(buildStreamItems(build('answer_round2', 'waiting_user', { questionnaire: ROUND2 })))).toEqual([
      'request',
    ])
    expect(shape(buildStreamItems(build('review', 'waiting_user', { submittedRounds: [ROUND2] })))).toEqual([
      'request',
      'receipt:2',
      'cards',
    ])
  })

  it('names each failure reason', () => {
    const reasons: [string, string][] = [
      ['ai_rate_limited', 'AI 现在太忙了。'],
      ['ai_output_rejected', 'AI 交出的内容没有通过检查。'],
      ['stalled', '它中途停住了。'],
      ['enqueue_failed', '它没有跑起来。'],
      ['not_started', '它没有跑起来。'],
      ['ai_provider_error', '出了点问题。'],
      ['internal_error', '出了点问题。'],
    ]
    for (const [code, reason] of reasons) {
      const [, row] = buildStreamItems(build('intake', 'failed', { error: { code, problems: ['x'] } }))
      expect(row).toMatchObject({ kind: 'failure', text: `读你的话没有完成：${reason}`, problems: ['x'] })
    }
  })

  it('says the connection is lost while a step runs', () => {
    expect(shape(buildStreamItems(build('intake', 'running'), { connectionLost: true }))).toEqual([
      'request',
      'status:连接不上，正在重试…',
    ])
    expect(shape(buildStreamItems(build('draw_map', 'running', BOTH), { connectionLost: true }))).toEqual([
      'request',
      'receipt:1',
      'receipt:2',
      'cards',
      'status:连接不上，正在重试…',
    ])
    expect(shape(buildStreamItems(build('review', 'waiting_user', BOTH), { connectionLost: true }))).toEqual([
      'request',
      'receipt:1',
      'receipt:2',
      'cards',
    ])
  })
})
