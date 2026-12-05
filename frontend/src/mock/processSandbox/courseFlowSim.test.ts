import { describe, expect, it } from 'vitest'

import { FIRST_WORDS, sampleAnswers, TYPED_WORDS } from './courseFlowSample'
import {
  advance,
  advanceUntil,
  ARRANGE_MS,
  buildView,
  confirmCourse,
  courseContent,
  createSim,
  DRAW_MS,
  hasOutput,
  LEASE_MS,
  openQuestionnaire,
  POLL_MS,
  questionnaireStatus,
  retryBuild,
  sendAnswer,
  sendText,
  settle,
  stopTurn,
  turnProgress,
  type SimSettings,
  type SimState,
  type TurnFailure,
} from './courseFlowSim'
import { COURSE_FLOW_STAGE_GROUPS, settledCourseFlowStage } from './courseFlowStages'

// 模拟器照着后端的规则做。这里把每一条规则对一遍，依据写在各自的用例上。

const turnEnded = (state: SimState) => state.turn === null

const asked = (settings?: Partial<SimSettings>) =>
  settle(sendText(createSim(settings), FIRST_WORDS))

function answer(state: SimState, failure: TurnFailure | null = null): SimState {
  const card = openQuestionnaire(state)
  if (!card) throw new Error('没有开着的问卷')
  return sendAnswer(state, sampleAnswers(card.questions), failure)
}

const handedOver = (settings?: Partial<SimSettings>) =>
  advanceUntil(answer(asked(settings)), turnEnded)

// 一轮回答从头到尾，页面依次看到了哪几种东西。
function seenInOrder(state: SimState): string[] {
  const seen: string[] = []
  let current = state
  let shown = { reasoning: 0, content: 0, tool: false }
  while (current.turn) {
    const progress = turnProgress(current.turn)
    if (progress.reasoningText.length > shown.reasoning && seen.at(-1) !== 'reasoning') {
      seen.push('reasoning')
    }
    if (progress.content.length > shown.content && seen.at(-1) !== 'delta') seen.push('delta')
    if (progress.tool && !shown.tool) seen.push('tool')
    shown = {
      reasoning: progress.reasoningText.length,
      content: progress.content.length,
      tool: progress.tool !== null,
    }
    current = advance(current, 100)
  }
  // 问卷卡片一到这一轮就结束了，它是从写下的那条消息上看到的。
  if (!shown.tool && current.messages.at(-1)?.tool) seen.push('tool')
  return seen
}

const toolTypes = (state: SimState) => state.messages.map((message) => message.tool?.type ?? null)

describe('一轮回答', () => {
  it('发问卷的一轮：思考，正文，最后才是问卷；结束之前什么都没写下', () => {
    const started = sendText(createSim(), FIRST_WORDS)
    expect(seenInOrder(started)).toEqual(['reasoning', 'delta', 'tool'])

    const midway = advance(started, 10_000)
    expect(midway.messages).toEqual([])
    expect(hasOutput(turnProgress(midway.turn!))).toBe(true)

    const ended = settle(started)
    expect(toolTypes(ended)).toEqual([null, 'questionnaire'])
    expect(questionnaireStatus(ended, 1)).toBe('open')
  })

  it('开始的几秒什么都收不到', () => {
    const waiting = advance(sendText(createSim(), FIRST_WORDS), 2000)
    expect(turnProgress(waiting.turn!)).toEqual({
      reasoningText: '',
      content: '',
      tool: null,
      ended: null,
    })
  })

  it('交接的一轮：课程卡片先出来，然后才有正文；卡片一出来课程就在生成了', () => {
    const started = answer(asked())
    expect(seenInOrder(started)).toEqual(['reasoning', 'tool', 'reasoning', 'delta'])

    const cardOut = advanceUntil(
      started,
      (state) => turnProgress(state.turn!).tool !== null
    )
    expect(turnProgress(cardOut.turn!).content).toBe('')
    expect(buildView(cardOut.course!)).toEqual({ step: 'draw_map', status: 'running', error: null })

    expect(toolTypes(handedOver())).toEqual([
      null,
      'questionnaire',
      'questionnaire_answer',
      'course_build',
    ])
  })

  it('首字前出错：什么都不写，话还给输入框', () => {
    const failed = settle(sendText(createSim(), FIRST_WORDS, 'before-output'))
    expect(failed.messages).toEqual([])
    expect(failed.error).toEqual({ code: 'ai_timeout', retryText: null })
    expect(failed.restoredText).toBe(FIRST_WORDS)
  })

  it('首字后出错：已经出来的留下，可以用同一句话重试', () => {
    const failed = settle(sendText(createSim(), FIRST_WORDS, 'after-output'))
    expect(failed.messages).toHaveLength(2)
    expect(failed.messages[1].content.length).toBeGreaterThan(0)
    expect(failed.messages[1].tool).toBeNull()
    expect(failed.error).toEqual({ code: 'ai_timeout', retryText: FIRST_WORDS })
    // 还没问过，重试的这一轮照样发问卷。
    expect(openQuestionnaire(settle(sendText(failed, FIRST_WORDS)))).not.toBeNull()
  })

  it('停止：首字前当作没发生过；卡片之后没有正文，补一句固定的话', () => {
    const early = stopTurn(advance(sendText(createSim(), FIRST_WORDS), 3000))
    expect(early.messages).toEqual([])
    expect(early.error).toBeNull()
    expect(early.restoredText).toBe(FIRST_WORDS)

    const cardOut = advanceUntil(answer(asked()), (state) => turnProgress(state.turn!).tool !== null)
    const stopped = stopTurn(cardOut)
    expect(stopped.messages.at(-1)).toMatchObject({
      content: '课程开始生成了，进度看下面的课程卡片。',
      tool: { type: 'course_build' },
    })
  })
})

describe('问卷', () => {
  it('交卷：这一轮一开始就算已答；首字前失败则重新开着，可以再交', () => {
    const submitting = answer(asked(), 'before-output')
    expect(questionnaireStatus(submitting, 1)).toBe('answered')

    const failed = settle(submitting)
    expect(failed.messages).toHaveLength(2)
    expect(questionnaireStatus(failed, 1)).toBe('open')
    expect(failed.restoredText).toBeNull()
    expect(settle(answer(failed)).course).not.toBeNull()
  })

  it('交卷的一轮首字后出错：问卷已经算答过，不能一键重试', () => {
    const failed = settle(answer(asked(), 'after-output'))
    expect(questionnaireStatus(failed, 1)).toBe('answered')
    expect(failed.error).toEqual({ code: 'ai_timeout', retryText: null })
    expect(openQuestionnaire(failed)).toBeNull()
  })

  it('不交、直接打字：那份问卷关闭，这一轮另发一份只问还空着的', () => {
    const typing = sendText(asked(), TYPED_WORDS)
    expect(questionnaireStatus(typing, 1)).toBe('closed')

    const ended = settle(typing)
    expect(toolTypes(ended)).toEqual([null, 'questionnaire', null, 'questionnaire'])
    expect([questionnaireStatus(ended, 1), questionnaireStatus(ended, 3)]).toEqual([
      'closed',
      'open',
    ])
    expect(openQuestionnaire(ended)!.questions).toHaveLength(2)
    // 交的是新的那一份。
    const answered = settle(answer(ended))
    expect([questionnaireStatus(answered, 1), questionnaireStatus(answered, 3)]).toEqual([
      'closed',
      'answered',
    ])
  })

  it('打字的一轮首字前失败：什么都没写，问卷还开着', () => {
    const failed = settle(sendText(asked(), TYPED_WORDS, 'before-output'))
    expect(questionnaireStatus(failed, 1)).toBe('open')
    expect(failed.restoredText).toBe(TYPED_WORDS)
  })
})

describe('后台生成', () => {
  const view = (state: SimState) => buildView(state.course!)
  const afterRun = (state: SimState, ms: number) => advance(state, ms - state.course!.run!.elapsed)

  it('画知识地图，排课，等确认；每一步做完才读得到它的内容', () => {
    const drawing = handedOver()
    expect(view(drawing)).toEqual({ step: 'draw_map', status: 'running', error: null })
    expect(courseContent(drawing.course!).knowledgePoints).toEqual([])

    const arranging = afterRun(drawing, DRAW_MS)
    expect(view(arranging)).toEqual({ step: 'arrange_syllabus', status: 'running', error: null })
    expect(courseContent(arranging.course!).knowledgePoints.length).toBeGreaterThan(0)
    expect(courseContent(arranging.course!).name).toBeNull()

    const review = afterRun(arranging, DRAW_MS + ARRANGE_MS)
    expect(view(review)).toEqual({ step: 'review', status: 'waiting_user', error: null })
    expect(courseContent(review.course!).chapters.length).toBeGreaterThan(0)
    expect(courseContent(review.course!).scheduledLessons).toEqual([])
  })

  it('变化要到下一次查询才看得到', () => {
    const justDrawn = afterRun(handedOver(), DRAW_MS - 1)
    expect(view(justDrawn)!.step).toBe('draw_map')
    expect(view(advance(justDrawn, 1))!.step).toBe('arrange_syllabus')
    expect(DRAW_MS % POLL_MS).toBe(0)
  })

  it('画知识地图失败带着逐条原因；重试从这一步重新做', () => {
    const failed = settle(handedOver({ buildOutcome: 'draw-failed' }))
    expect(view(failed)).toMatchObject({
      step: 'draw_map',
      status: 'failed',
      error: { code: 'ai_output_rejected' },
    })
    expect(view(failed)!.error!.problems).toHaveLength(2)

    const retried = retryBuild(failed)
    expect(view(retried)).toEqual({ step: 'draw_map', status: 'running', error: null })
    expect(view(settle(retried))!.step).toBe('review')
  })

  it('排课失败时知识地图还在；重试只重新排课', () => {
    const failed = settle(handedOver({ buildOutcome: 'arrange-failed' }))
    expect(view(failed)).toMatchObject({ step: 'arrange_syllabus', status: 'failed' })
    expect(courseContent(failed.course!).knowledgePoints.length).toBeGreaterThan(0)

    const retried = retryBuild(failed)
    expect(view(retried)!.status).toBe('running')
    expect(view(advance(retried, ARRANGE_MS))!.step).toBe('review')
  })

  it('任务死了：一直显示在生成，租约到期才显示中断', () => {
    const dead = handedOver({ buildOutcome: 'stalled' })
    expect(view(afterRun(dead, LEASE_MS - POLL_MS))!.status).toBe('running')
    expect(view(afterRun(dead, LEASE_MS))).toMatchObject({
      status: 'failed',
      error: { code: 'stalled' },
    })
  })

  it('没失败时重试什么都不做；没生成好时确认什么都不做', () => {
    const drawing = handedOver()
    expect(retryBuild(drawing)).toBe(drawing)
    expect(confirmCourse(drawing)).toBe(drawing)
  })
})

describe('确认', () => {
  const reviewing = (settings?: Partial<SimSettings>) => settle(handedOver(settings))

  it('确认之后排进日程，才有每节课的日期', () => {
    const done = settle(confirmCourse(reviewing()))
    expect(buildView(done.course!)).toEqual({ step: 'done', status: 'done', error: null })
    expect(courseContent(done.course!).scheduledLessons).toHaveLength(7)
  })

  it('没有排期计划的课程，确认之后没有日程', () => {
    const done = settle(confirmCourse(reviewing({ hasPlan: false })))
    expect(buildView(done.course!)!.step).toBe('done')
    expect(courseContent(done.course!).scheduledLessons).toEqual([])
  })

  it('日程被占用：什么都没变，可以再确认一次', () => {
    const busy = settle(confirmCourse(reviewing(), 'busy'))
    expect(buildView(busy.course!)!.step).toBe('review')
    expect(busy.course!.confirmError).toBe('resource_busy')

    const again = confirmCourse(busy)
    expect(again.course!.confirmError).toBeNull()
    expect(buildView(settle(again).course!)!.step).toBe('done')
  })
})

describe('环节', () => {
  it('每个环节都停得下来，停下时没有一轮回答还在跑', () => {
    for (const group of COURSE_FLOW_STAGE_GROUPS) {
      for (const stage of group.stages) {
        const state = settledCourseFlowStage(stage)
        expect(stage.stop(state), stage.label).toBe(true)
        expect(state.turn, stage.label).toBeNull()
      }
    }
  })
})
