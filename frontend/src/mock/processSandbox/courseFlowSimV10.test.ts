import { describe, expect, it } from 'vitest'

import {
  CONFIRM,
  CONFIRM_WORDS,
  FIRST_WORDS,
  HOLD_RETRY,
  HOLD_REVIEW,
  KEEP_PREVIOUS,
  PARTIAL_REVISION_WORDS,
  PROGRESS_WORDS,
  QUESTION_WORDS,
  RETRY,
  REVISION_STARTED_TEXT,
  REVISION_WORDS,
  sampleAnswers,
  TYPED_WORDS,
  UNCHANGED_UNMET,
  UNCHANGED_WORDS,
} from './courseFlowSampleV10'
import {
  advance,
  advanceUntil,
  buildOutputsForRun,
  buildView,
  cardRun,
  courseContent,
  createSim,
  deleteCourse,
  isIdle,
  openQuestionnaire,
  questionnaireStatus,
  revisionsDone,
  sendAnswer,
  sendText,
  settle,
  stopTurn,
  turnProgress,
  type SimSettings,
  type SimState,
  type SimTool,
  type TurnFailure,
} from './courseFlowSimV10'
import { COURSE_FLOW_STAGE_GROUPS, settledCourseFlowStage } from './courseFlowStagesV10'

type Settings = Partial<SimSettings>

const turnEnded = (state: SimState) => state.turn === null
const view = (state: SimState) => buildView(state.course!)!
const status = (state: SimState) => [view(state).step, view(state).status]
const runsOf = (state: SimState) => view(state).runs.map((run) => [run.kind, run.result])
const last = (state: SimState) => state.messages.at(-1)!
const lastTool = (state: SimState) => last(state).tool
const shape = (state: SimState) =>
  state.messages.map((message) => `${message.role}:${message.tool?.type ?? 'text'}`)
const options = (state: SimState) => openQuestionnaire(state)?.questions[0].options ?? null
const courseCards = (state: SimState) =>
  state.messages
    .map((message) => message.tool)
    .filter((tool): tool is Extract<SimTool, { type: 'course_build' }> => tool?.type === 'course_build')

const asked = (settings?: Settings) => settle(sendText(createSim(settings), FIRST_WORDS))

function answer(state: SimState, picked?: string, failure: TurnFailure | null = null): SimState {
  const card = openQuestionnaire(state)
  if (!card) throw new Error('没有开着的问卷')
  const answers = picked ? { [card.questions[0].id]: [picked] } : sampleAnswers(card.questions)
  return sendAnswer(state, answers, failure)
}

const handedOver = (settings?: Settings) => advanceUntil(answer(asked(settings)), turnEnded)
const landed = (settings?: Settings) => settle(handedOver(settings))

describe('三种带课程卡片的轮次与独立运行记录', () => {
  it('交接：发出 kind 为 build 的课程卡片，运行记录实时对齐建课状态', () => {
    const drawing = handedOver()
    const [card] = courseCards(drawing)
    expect(card).toMatchObject({ type: 'course_build', kind: 'build', runId: view(drawing).runId })
    expect(cardRun(drawing, card.runId)).toMatchObject({
      kind: 'build',
      result: 'running',
      failedStep: null,
      error: null,
      revision: null,
    })

    const done = settle(drawing)
    expect(cardRun(done, card.runId)).toMatchObject({
      kind: 'build',
      result: 'succeeded',
      revision: null,
    })
  })

  it('修改成功：发出 kind 为 revise 的卡片，完成后带有 changes，旧卡片停在 succeeded', () => {
    const revising = advanceUntil(answer(landed(), REVISION_WORDS), turnEnded)
    const cards = courseCards(revising)
    expect(cards.map((c) => c.kind)).toEqual(['build', 'revise'])
    expect(runsOf(revising)).toEqual([
      ['build', 'succeeded'],
      ['revise', 'running'],
    ])
    expect(cardRun(revising, cards[1].runId)?.revision).toEqual({
      words: REVISION_WORDS,
      changes: [],
      unmet: [],
    })
    // 修改进行中，旧的生成卡片还能读到第一版课表。
    expect(buildOutputsForRun(revising.course!, cards[0].runId).chapters).toHaveLength(3)

    const done = settle(revising)
    expect(runsOf(done)).toEqual([
      ['build', 'succeeded'],
      ['revise', 'succeeded'],
    ])
    const run = cardRun(done, cards[1].runId)!
    expect(run.revision?.words).toBe(REVISION_WORDS)
    expect(run.revision?.changes.length).toBeGreaterThan(0)
    expect(run.revision?.unmet).toEqual([])
    // 修改成功覆盖课程库后，旧生成卡片不再把新版课表当成自己的产物。
    expect(buildOutputsForRun(done.course!, cards[0].runId)).toEqual({
      knowledgePoints: [],
      chapters: [],
    })
  })

  it('修改完成同时带 changes 与 unmet：两项都原样挂在这次运行上', () => {
    const done = settle(answer(landed(), PARTIAL_REVISION_WORDS))
    const cards = courseCards(done)
    const run = cardRun(done, cards[1].runId)!
    expect(run.result).toBe('succeeded')
    expect(run.revision?.changes.length).toBeGreaterThan(0)
    expect(run.revision?.unmet).toEqual(UNCHANGED_UNMET)
  })

  it('没有改动：运行结果是 unchanged，changes 为空、unmet 写明原因，不计入修改次数', () => {
    const done = settle(answer(landed({ reviseOutcome: 'unchanged' }), UNCHANGED_WORDS))
    const cards = courseCards(done)
    const run = cardRun(done, cards[1].runId)!
    expect(run.result).toBe('unchanged')
    expect(run.revision).toEqual({
      words: UNCHANGED_WORDS,
      changes: [],
      unmet: UNCHANGED_UNMET,
    })
    expect(revisionsDone(done.course!)).toBe(0)
  })

  it('生成失败后再试：再试的卡片 kind 是 retry、revision 是 null；旧卡片停在 failed', () => {
    const failed = landed({ buildOutcome: 'draw-failed' })
    const [firstCard] = courseCards(failed)
    expect(cardRun(failed, firstCard.runId)).toMatchObject({
      kind: 'build',
      result: 'failed',
      failedStep: 'draw_map',
      error: { code: 'ai_output_rejected' },
      revision: null,
    })

    // 再试一次在模型说话之前先发出卡片。
    const retrying = advance(answer(failed, RETRY), 500)
    expect(turnProgress(retrying.turn!).tool).toMatchObject({
      type: 'course_build',
      kind: 'retry',
    })

    const done = settle(retrying)
    const cards = courseCards(done)
    expect(cards.map((c) => [c.kind, cardRun(done, c.runId)?.result])).toEqual([
      ['build', 'failed'],
      ['retry', 'succeeded'],
    ])
    expect(cardRun(done, cards[0].runId)?.failedStep).toBe('draw_map')
    expect(cardRun(done, cards[1].runId)?.revision).toBeNull()
    expect(buildOutputsForRun(done.course!, cards[1].runId).knowledgePoints).toHaveLength(16)
  })

  it('修改失败后再试：retry 的 revision 带着原话，changes 属于真正改成的这一次', () => {
    const failed = settle(
      advanceUntil(answer(landed({ reviseOutcome: 'failed' }), REVISION_WORDS), turnEnded)
    )
    const done = settle(answer(failed, RETRY))
    const cards = courseCards(done)
    expect(cards.map((c) => [c.kind, cardRun(done, c.runId)?.result])).toEqual([
      ['build', 'succeeded'],
      ['revise', 'failed'],
      ['retry', 'succeeded'],
    ])
    const failedRevise = cardRun(done, cards[1].runId)!
    const retriedRevise = cardRun(done, cards[2].runId)!
    expect(failedRevise.failedStep).toBe('revise')
    expect(failedRevise.revision).toEqual({ words: REVISION_WORDS, changes: [], unmet: [] })
    expect(retriedRevise.revision?.words).toBe(REVISION_WORDS)
    expect(retriedRevise.revision?.changes.length).toBeGreaterThan(0)
  })

  it('修改失败后放弃：最后那次失败的修改变成 abandoned，保留 failedStep 和 error', () => {
    const failed = settle(
      advanceUntil(answer(landed({ reviseOutcome: 'failed' }), REVISION_WORDS), turnEnded)
    )
    const kept = settle(answer(failed, KEEP_PREVIOUS))
    const cards = courseCards(kept)
    expect(runsOf(kept)).toEqual([
      ['build', 'succeeded'],
      ['revise', 'abandoned'],
    ])
    expect(cardRun(kept, cards[1].runId)).toMatchObject({
      kind: 'revise',
      result: 'abandoned',
      failedStep: 'revise',
      error: { code: 'ai_timeout', problems: [] },
    })
    expect(options(kept)).toEqual([CONFIRM, HOLD_REVIEW])
  })

  it('课程删除后：每张课程卡片拿到的 run 都是 null', () => {
    const revised = settle(answer(landed(), REVISION_WORDS))
    const deleted = deleteCourse(revised)
    const cards = courseCards(deleted)
    expect(cards).toHaveLength(2)
    for (const card of cards) {
      expect(cardRun(deleted, card.runId)).toBeNull()
    }
  })
})

describe('模型出错、交错与固定选项边界', () => {
  it('revise_course 成功后模型首字前出错：卡片和保底句照样写下，以 done 收场，不带问卷', () => {
    const ended = advanceUntil(answer(landed(), REVISION_WORDS, 'before-output'), turnEnded)
    expect(ended.error).toBeNull()
    expect(last(ended).content).toBe(REVISION_STARTED_TEXT)
    expect(lastTool(ended)).toMatchObject({ type: 'course_build', kind: 'revise' })
    expect(openQuestionnaire(ended)).toBeNull()
  })

  it('修改失败后选「再试一次」且模型首字前出错：重试卡片在前，保底句是「已经重新开始修改。」', () => {
    const failed = settle(
      advanceUntil(answer(landed({ reviseOutcome: 'failed' }), REVISION_WORDS), turnEnded)
    )
    const retried = advanceUntil(answer(failed, RETRY, 'before-output'), turnEnded)
    expect(retried.error).toBeNull()
    expect(last(retried).content).toBe('已经重新开始修改。')
    expect(lastTool(retried)).toMatchObject({ type: 'course_build', kind: 'retry' })
  })

  it('生成期间打字且收尾在中途写下：这一轮末尾程序补发过目问卷，收尾那份是 closed', () => {
    const closing = advanceUntil(handedOver(), (state) => view(state).step === 'review')
    const before = closing.messages.length
    const done = settle(sendText(closing, PROGRESS_WORDS))
    expect(shape(done).slice(before)).toEqual([
      'user:text',
      'system:course_event',
      'assistant:questionnaire',
      'assistant:questionnaire',
    ])
    expect([questionnaireStatus(done, before + 2), questionnaireStatus(done, before + 3)]).toEqual([
      'closed',
      'open',
    ])
  })

  it('选了「先不确认」和「先不试了」的那一轮都不再发问卷', () => {
    const heldReview = settle(answer(landed(), HOLD_REVIEW))
    expect(lastTool(heldReview)).toBeNull()
    expect(openQuestionnaire(heldReview)).toBeNull()

    const heldRetry = settle(answer(landed({ buildOutcome: 'draw-failed' }), HOLD_RETRY))
    expect(lastTool(heldRetry)).toBeNull()
    expect(openQuestionnaire(heldRetry)).toBeNull()
  })

  it('不交问卷直接打字、打字说确认、打字问问题、确认排程、日程占用的行为保持一致', () => {
    const typed = settle(sendText(asked(), TYPED_WORDS))
    expect([questionnaireStatus(typed, 1), questionnaireStatus(typed, 3)]).toEqual([
      'closed',
      'open',
    ])

    const byWords = settle(sendText(landed(), CONFIRM_WORDS))
    expect(status(byWords)).toEqual(['review', 'waiting_user'])
    expect(options(byWords)).toEqual([CONFIRM, HOLD_REVIEW])

    const questioned = settle(sendText(landed(), QUESTION_WORDS))
    expect(options(questioned)).toEqual([CONFIRM, HOLD_REVIEW])

    const busy = settle(answer(landed({ confirmBusy: true }), CONFIRM))
    expect(busy.error).toEqual({ code: 'resource_busy', retryText: null })
    expect(options(busy)).toEqual([CONFIRM, HOLD_REVIEW])

    const ok = settle(answer(busy, CONFIRM))
    expect(status(ok)).toEqual(['done', 'done'])
    expect(courseContent(ok.course!).scheduledLessons).toHaveLength(7)

    const stopped = stopTurn(advance(answer(landed(), CONFIRM), 150))
    expect(status(stopped)).toEqual(['done', 'done'])
  })
})

describe('V10 环节', () => {
  it('每个环节都停得下来，停下时没有一轮回答还在跑', () => {
    for (const group of COURSE_FLOW_STAGE_GROUPS) {
      for (const stage of group.stages) {
        const state = settledCourseFlowStage(stage)
        expect(stage.stop(state), stage.label).toBe(true)
        expect(state.turn, stage.label).toBeNull()
      }
    }
  })

  it('每个环节重播一遍都在几秒内完成', () => {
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
