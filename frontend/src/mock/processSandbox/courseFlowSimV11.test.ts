import { describe, expect, it } from 'vitest'

import {
  CONFIRM,
  FIRST_WORDS,
  KEEP_PREVIOUS,
  RETRY,
  REVISION_WORDS,
  sampleAnswers,
  UNCHANGED_WORDS,
} from './courseFlowSampleV11'
import {
  advance,
  advanceUntil,
  buildView,
  cardRun,
  closingVersionRunId,
  createSim,
  deleteCourse,
  isIdle,
  openQuestionnaire,
  reloadSim,
  sendAnswer,
  sendText,
  settle,
  versionCardView,
  type SimSettings,
  type SimState,
  type SimTool,
  type TurnFailure,
} from './courseFlowSimV11'
import { COURSE_FLOW_STAGE_GROUPS, settledCourseFlowStage } from './courseFlowStagesV11'

type Settings = Partial<SimSettings>

const turnEnded = (state: SimState) => state.turn === null
const asked = (settings?: Settings) => settle(sendText(createSim(settings), FIRST_WORDS))

function answer(state: SimState, picked?: string, failure: TurnFailure | null = null): SimState {
  const card = openQuestionnaire(state)
  if (!card) throw new Error('没有开着的问卷')
  const answers = picked ? { [card.questions[0].id]: [picked] } : sampleAnswers(card.questions)
  return sendAnswer(state, answers, failure)
}

const handedOver = (settings?: Settings) => advanceUntil(answer(asked(settings)), turnEnded)
const landed = (settings?: Settings) => settle(handedOver(settings))

function versionViews(state: SimState) {
  return state.messages.flatMap((_, index) => {
    const runId = closingVersionRunId(state, index)
    if (!runId) return []
    const view = versionCardView(state, runId)
    return [
      {
        runId,
        state: view.state,
        lessons: view.outline
          ? view.outline.chapters.reduce(
              (sum, ch) => sum + ch.units.reduce((uSum, u) => uSum + u.lessons.length, 0),
              0
            )
          : null,
        hasPlan: view.plan !== null,
        scheduleMode: view.scheduleMode,
        scheduledLessons: view.schedule?.lessons.length ?? null,
      },
    ]
  })
}

function processRuns(state: SimState) {
  return state.messages
    .map((m) => m.tool)
    .filter((t): t is Extract<SimTool, { type: 'course_build' }> => t?.type === 'course_build')
    .map((t) => cardRun(state, t.runId))
}

describe('课程结果卡片的五种状态与数据', () => {
  it('一次就确认：等待确认时日程是算出来的 preview，确认后变成 placed', () => {
    const ready = landed()
    expect(versionViews(ready)).toEqual([
      {
        runId: buildView(ready.course!)!.runId!,
        state: { kind: 'waiting' },
        lessons: 7,
        hasPlan: true,
        scheduleMode: 'preview',
        scheduledLessons: 7,
      },
    ])

    const done = settle(answer(ready, CONFIRM))
    expect(versionViews(done)).toEqual([
      {
        runId: buildView(done.course!)!.runId!,
        state: { kind: 'confirmed' },
        lessons: 7,
        hasPlan: true,
        scheduleMode: 'placed',
        scheduledLessons: 7,
      },
    ])
  })

  it('改一次再确认：修改中旧卡搁下（revising），改好后旧卡被取代无内容、新卡等待确认，确认后新卡定稿', () => {
    const revising = advanceUntil(answer(landed(), REVISION_WORDS), turnEnded)
    expect(versionViews(revising)).toMatchObject([
      {
        state: { kind: 'shelved', reason: 'revising' },
        lessons: 7,
        scheduleMode: 'preview',
      },
    ])

    // 收尾介绍还没写完的那一段，旧卡仍然保持搁下，不会提前变空。
    const closing = advanceUntil(revising, (s) => buildView(s.course!)?.step === 'review')
    expect(versionViews(closing)).toMatchObject([
      { state: { kind: 'shelved', reason: 'revising' } },
    ])

    const revised = settle(closing)
    expect(versionViews(revised)).toMatchObject([
      {
        state: { kind: 'superseded' },
        lessons: null,
        hasPlan: false,
        scheduleMode: null,
        scheduledLessons: null,
      },
      {
        state: { kind: 'waiting' },
        lessons: 6,
        hasPlan: true,
        scheduleMode: 'preview',
        scheduledLessons: 6,
      },
    ])

    const confirmed = settle(answer(revised, CONFIRM))
    expect(versionViews(confirmed)).toMatchObject([
      { state: { kind: 'superseded' }, lessons: null },
      { state: { kind: 'confirmed' }, lessons: 6, scheduleMode: 'placed', scheduledLessons: 6 },
    ])
  })

  it('没有改动：不出新卡片，原卡片恢复回等待确认', () => {
    const revising = advanceUntil(
      answer(landed({ reviseOutcome: 'unchanged' }), UNCHANGED_WORDS),
      turnEnded
    )
    expect(versionViews(revising)).toMatchObject([
      { state: { kind: 'shelved', reason: 'revising' } },
    ])

    const unchanged = settle(revising)
    expect(versionViews(unchanged)).toMatchObject([
      { state: { kind: 'waiting' }, lessons: 7, scheduleMode: 'preview' },
    ])
  })

  it('修改失败：原卡片搁下（revise_failed），不出新卡片；放弃修改后恢复回等待确认', () => {
    const failed = settle(
      advanceUntil(answer(landed({ reviseOutcome: 'failed' }), REVISION_WORDS), turnEnded)
    )
    expect(versionViews(failed)).toMatchObject([
      { state: { kind: 'shelved', reason: 'revise_failed' }, lessons: 7 },
    ])

    const kept = settle(answer(failed, KEEP_PREVIOUS))
    expect(versionViews(kept)).toMatchObject([
      { state: { kind: 'waiting' }, lessons: 7, scheduleMode: 'preview' },
    ])
  })

  it('修改失败后再试成功：旧卡片从搁下变成被取代，新卡片出现', () => {
    const failed = settle(
      advanceUntil(answer(landed({ reviseOutcome: 'failed' }), REVISION_WORDS), turnEnded)
    )
    const retrying = advance(answer(failed, RETRY), 500)
    expect(versionViews(retrying)).toMatchObject([
      { state: { kind: 'shelved', reason: 'revising' } },
    ])

    const succeeded = settle(retrying)
    expect(versionViews(succeeded)).toMatchObject([
      { state: { kind: 'superseded' }, lessons: null },
      { state: { kind: 'waiting' }, lessons: 6, scheduleMode: 'preview' },
    ])
  })

  it('生成失败的那一轮不出结果卡片；再试成功后才出一张', () => {
    const failed = landed({ buildOutcome: 'draw-failed' })
    expect(versionViews(failed)).toEqual([])

    const retried = settle(answer(failed, RETRY))
    expect(versionViews(retried)).toMatchObject([
      { state: { kind: 'waiting' }, lessons: 7, scheduleMode: 'preview' },
    ])
  })

  it('不排期的课：只有课表，没有排期计划和日程', () => {
    const unscheduled = landed({ hasPlan: false })
    expect(versionViews(unscheduled)).toMatchObject([
      {
        state: { kind: 'waiting' },
        lessons: 7,
        hasPlan: false,
        scheduleMode: null,
        scheduledLessons: null,
      },
    ])

    const confirmed = settle(answer(unscheduled, CONFIRM))
    expect(versionViews(confirmed)).toMatchObject([
      {
        state: { kind: 'confirmed' },
        lessons: 7,
        hasPlan: false,
        scheduleMode: null,
        scheduledLessons: null,
      },
    ])
  })

  it('课程被删除：所有版本的结果卡片都变成 deleted', () => {
    const revised = settle(answer(landed(), REVISION_WORDS))
    const deleted = deleteCourse(revised)
    expect(versionViews(deleted)).toMatchObject([
      { state: { kind: 'deleted' }, lessons: null },
      { state: { kind: 'deleted' }, lessons: null },
    ])
  })
})

describe('刷新一致性与环节时长', () => {
  it('每个环节在停稳后刷新，所有过程卡片与结果卡片的状态和数据保持不变', () => {
    for (const group of COURSE_FLOW_STAGE_GROUPS) {
      for (const stage of group.stages) {
        const before = settledCourseFlowStage(stage)
        expect(stage.stop(before), stage.label).toBe(true)
        expect(before.turn, stage.label).toBeNull()

        const after = reloadSim(before)
        expect(versionViews(after), stage.label).toEqual(versionViews(before))
        expect(processRuns(after), stage.label).toEqual(processRuns(before))
      }
    }
  })

  it('每个环节重播都在几秒内完成', () => {
    for (const group of COURSE_FLOW_STAGE_GROUPS) {
      for (const stage of group.stages) {
        let state = stage.start(null)
        let elapsed = 0
        while (!stage.stop(state) && !isIdle(state)) {
          state = advance(state, 50)
          elapsed += 50
        }
        expect(elapsed, stage.label).toBeLessThanOrEqual(5500)
      }
    }
  })
})
