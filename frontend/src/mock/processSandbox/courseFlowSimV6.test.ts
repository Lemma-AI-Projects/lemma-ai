import { describe, expect, it } from 'vitest'

import {
  CONFIRM,
  CONFIRM_WORDS,
  FIRST_WORDS,
  HOLD_REVIEW,
  KEEP_PREVIOUS,
  PROGRESS_WORDS,
  QUESTION_WORDS,
  RETRY,
  REVISION_WORDS,
  sampleAnswers,
  TYPED_WORDS,
} from './courseFlowSampleV6'
import {
  advance,
  advanceUntil,
  buildView,
  CLOSING_MS,
  courseContent,
  createSim,
  hasOutput,
  isIdle,
  LEASE_MS,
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
  type TurnFailure,
} from './courseFlowSimV6'
import { COURSE_FLOW_STAGE_GROUPS, settledCourseFlowStage } from './courseFlowStagesV6'

// 模拟器照后端现在的规则做（12 月 3 日晚上那一版）。这里把每一条规则对一遍。

type Settings = Partial<SimSettings>

const turnEnded = (state: SimState) => state.turn === null
const view = (state: SimState) => buildView(state.course!)
const status = (state: SimState) => [view(state)!.step, view(state)!.status]
const last = (state: SimState) => state.messages.at(-1)!
const lastTool = (state: SimState) => last(state).tool
const shape = (state: SimState) =>
  state.messages.map((message) => `${message.role}:${message.tool?.type ?? 'text'}`)
const options = (state: SimState) => openQuestionnaire(state)?.questions[0].options ?? null

const asked = (settings?: Settings) => settle(sendText(createSim(settings), FIRST_WORDS))

function answer(state: SimState, picked?: string, failure: TurnFailure | null = null): SimState {
  const card = openQuestionnaire(state)
  if (!card) throw new Error('没有开着的问卷')
  const answers = picked ? { [card.questions[0].id]: [picked] } : sampleAnswers(card.questions)
  return sendAnswer(state, answers, failure)
}

const handedOver = (settings?: Settings) => advanceUntil(answer(asked(settings)), turnEnded)
const landed = (settings?: Settings) => settle(handedOver(settings))

describe('问需求', () => {
  it('不交问卷、直接打字：那份问卷关闭，这一轮另发一份', () => {
    const typing = sendText(asked(), TYPED_WORDS)
    expect(questionnaireStatus(typing, 1)).toBe('closed')
    const ended = settle(typing)
    expect([questionnaireStatus(ended, 1), questionnaireStatus(ended, 3)]).toEqual([
      'closed',
      'open',
    ])
  })

  it('首字前出错：什么都不写，问卷还开着，话还给输入框', () => {
    const failed = settle(sendText(asked(), TYPED_WORDS, 'before-output'))
    expect(failed.messages).toHaveLength(2)
    expect(questionnaireStatus(failed, 1)).toBe('open')
    expect(failed.restoredText).toBe(TYPED_WORDS)
  })
})

describe('生成和收尾', () => {
  it('交接之后：画知识地图，排课，然后内容好了、介绍还没写完', () => {
    const drawing = handedOver()
    expect(status(drawing)).toEqual(['draw_map', 'running'])

    const arranging = advanceUntil(drawing, (state) => view(state)!.step === 'arrange_syllabus')
    expect(status(arranging)).toEqual(['arrange_syllabus', 'running'])
    expect(courseContent(arranging.course!).knowledgePoints.length).toBeGreaterThan(0)

    const closing = advanceUntil(arranging, (state) => view(state)!.step === 'review')
    expect(status(closing)).toEqual(['review', 'running'])
    // 内容已经读得到，对话里还没有新消息。
    expect(courseContent(closing.course!).chapters.length).toBeGreaterThan(0)
    expect(closing.messages).toHaveLength(drawing.messages.length)
  })

  it('收尾：状态变成等过目的那一刻，系统通知和带过目问卷的介绍已经在对话里', () => {
    const before = handedOver()
    const done = landed()
    expect(status(done)).toEqual(['review', 'waiting_user'])
    expect(shape(done).slice(before.messages.length)).toEqual([
      'system:course_event',
      'assistant:questionnaire',
    ])
    expect(done.messages.at(-2)!.tool).toMatchObject({ type: 'course_event', event: 'ready' })
    // 收尾不是一个字一个字出来的，也没有思考。
    expect(last(done).reasoningText).toBeNull()
    expect(options(done)).toEqual([CONFIRM, HOLD_REVIEW])
  })

  it('生成失败：收尾写完才显示失败，带着重试问卷', () => {
    const closing = advanceUntil(
      handedOver({ buildOutcome: 'draw-failed' }),
      (state) => state.course!.run!.closing !== null
    )
    // 失败的收尾还在写的时候，页面看到的仍然是在进行。
    expect(status(closing)).toEqual(['draw_map', 'running'])

    const failed = settle(closing)
    expect(view(failed)).toMatchObject({
      step: 'draw_map',
      status: 'failed',
      error: { code: 'ai_output_rejected' },
    })
    expect(failed.messages.at(-2)!.tool).toMatchObject({ event: 'failed' })
    expect(options(failed)).toEqual([RETRY, '先不试了'])
  })

  it('后台任务中断：一直显示在进行，补完收尾才显示失败', () => {
    const dead = handedOver({ buildOutcome: 'dead' })
    const waiting = advance(dead, LEASE_MS - dead.course!.run!.elapsed - 100)
    expect(status(waiting)).toEqual(['draw_map', 'running'])

    const claimed = advance(waiting, 100 + CLOSING_MS / 2)
    expect(status(claimed)).toEqual(['draw_map', 'running'])
    expect(claimed.messages).toHaveLength(dead.messages.length)

    const closed = settle(claimed)
    expect(view(closed)).toMatchObject({ status: 'failed', error: { code: 'stalled' } })
    expect(options(closed)).toEqual([RETRY, '先不试了'])
  })

  it('生成期间用户说话：照进度回答，不发问卷', () => {
    const ended = advanceUntil(sendText(handedOver(), PROGRESS_WORDS), turnEnded)
    expect(lastTool(ended)).toBeNull()
  })

  it('介绍写下时正好有一轮回答在进行：排在用户那一条和回答之间，问卷一出现就关闭', () => {
    const closing = advanceUntil(handedOver(), (state) => view(state)!.step === 'review')
    const before = closing.messages.length
    const done = settle(sendText(closing, PROGRESS_WORDS))
    expect(shape(done).slice(before)).toEqual([
      'user:text',
      'system:course_event',
      'assistant:questionnaire',
      'assistant:text',
    ])
    expect(questionnaireStatus(done, before + 2)).toBe('closed')
    expect(openQuestionnaire(done)).toBeNull()
    expect(status(done)).toEqual(['review', 'waiting_user'])
  })
})

describe('过目', () => {
  it('在问卷里确认：这一轮开始之前课程就已经确认，AI 不发卡片', () => {
    const confirming = answer(landed(), CONFIRM)
    expect(status(confirming)).toEqual(['done', 'done'])
    expect(hasOutput(turnProgress(confirming.turn!))).toBe(false)

    const done = settle(confirming)
    expect(lastTool(done)).toBeNull()
    expect(courseContent(done.course!).scheduledLessons).toHaveLength(7)
  })

  it('确认之后 AI 出错：这一轮照样写下，以结束收场，说的是程序准备的那一句', () => {
    const done = settle(answer(landed(), CONFIRM, 'before-output'))
    expect(done.error).toBeNull()
    expect(last(done).content).toBe('已经确认，课程排进日程了。')
    expect(done.messages.at(-2)!.tool).toMatchObject({ type: 'questionnaire_answer' })
  })

  it('确认之后用户点了停止：回答也写下了，不会回滚', () => {
    const stopped = stopTurn(advance(answer(landed(), CONFIRM), 200))
    expect(stopped.messages.at(-2)!.tool).toMatchObject({ type: 'questionnaire_answer' })
    expect(status(stopped)).toEqual(['done', 'done'])
  })

  it('确认时日程被占用：请求被拒绝，什么都没写，问卷还开着，再交就成了', () => {
    const before = landed({ confirmBusy: true })
    const rejected = settle(answer(before, CONFIRM))
    expect(rejected.error).toEqual({ code: 'resource_busy', retryText: null })
    expect(rejected.messages).toHaveLength(before.messages.length)
    expect(status(rejected)).toEqual(['review', 'waiting_user'])
    expect(options(rejected)).toEqual([CONFIRM, HOLD_REVIEW])

    expect(status(settle(answer(rejected, CONFIRM)))).toEqual(['done', 'done'])
  })

  it('先不确认：什么都不做，这一轮不发问卷，之后没有问卷开着', () => {
    const held = settle(answer(landed(), HOLD_REVIEW))
    expect(status(held)).toEqual(['review', 'waiting_user'])
    expect(lastTool(held)).toBeNull()
    expect(openQuestionnaire(held)).toBeNull()
    // 再说一句话，问卷又会发出来。
    expect(options(settle(sendText(held, QUESTION_WORDS)))).toEqual([CONFIRM, HOLD_REVIEW])
  })

  it('打字问课程内容：原来的问卷关闭，回答之后重新发过目问卷', () => {
    const before = landed()
    const ended = settle(sendText(before, QUESTION_WORDS))
    expect(questionnaireStatus(ended, before.messages.length - 1)).toBe('closed')
    expect(options(ended)).toEqual([CONFIRM, HOLD_REVIEW])
    expect(status(ended)).toEqual(['review', 'waiting_user'])
  })

  it('打字说确认不算数', () => {
    const ended = settle(sendText(landed(), CONFIRM_WORDS))
    expect(status(ended)).toEqual(['review', 'waiting_user'])
    expect(options(ended)).toEqual([CONFIRM, HOLD_REVIEW])
  })
})

describe('修改', () => {
  const revising = (settings?: Settings) =>
    advanceUntil(answer(landed(settings), REVISION_WORDS), turnEnded)

  it('在「其他」里写意见：这一轮开始之前什么都没做，AI 开始修改之后才是修改中', () => {
    const started = answer(landed(), REVISION_WORDS)
    expect(status(started)).toEqual(['review', 'waiting_user'])

    const ended = advanceUntil(started, turnEnded)
    expect(status(ended)).toEqual(['revise', 'running'])
    expect(ended.course!.revisions.at(-1)).toEqual({ words: REVISION_WORDS, outcome: null })
    // 这一轮不发问卷；修改中读到的还是上一版。
    expect(lastTool(ended)).toBeNull()
    expect(courseContent(ended.course!).chapters.flatMap((c) => c.units)).toHaveLength(6)
  })

  it('打字提意见走的是同一条路', () => {
    const ended = advanceUntil(sendText(landed(), REVISION_WORDS), turnEnded)
    expect(status(ended)).toEqual(['revise', 'running'])
  })

  it('改好了：内容换成新的一版，收尾说明改了什么，再发过目问卷', () => {
    const closing = advanceUntil(revising(), (state) => view(state)!.step === 'review')
    expect(status(closing)).toEqual(['review', 'running'])

    const done = settle(closing)
    expect(status(done)).toEqual(['review', 'waiting_user'])
    expect(done.messages.at(-2)!.tool).toMatchObject({ event: 'revised' })
    expect(revisionsDone(done.course!)).toBe(1)
    expect(courseContent(done.course!).knowledgePoints).toHaveLength(14)
    expect(options(done)).toEqual([CONFIRM, HOLD_REVIEW])
  })

  it('再改一次：次数照算，内容换到另一版', () => {
    const once = settle(revising())
    const twice = settle(sendText(once, REVISION_WORDS))
    expect(revisionsDone(twice.course!)).toBe(2)
    expect(courseContent(twice.course!).knowledgePoints).toHaveLength(16)
  })

  it('开始修改之后这一轮首字前出错：修改照样开始，这一轮没写下；再交那份问卷被拒绝', () => {
    const before = landed()
    const failed = advanceUntil(answer(before, REVISION_WORDS, 'before-output'), turnEnded)
    expect(status(failed)).toEqual(['revise', 'running'])
    expect(failed.messages).toHaveLength(before.messages.length)

    // 问卷还显示开着，可是课程已经在修改了。
    const refused = advanceUntil(answer(failed, CONFIRM), turnEnded)
    expect(refused.error).toEqual({ code: 'step_mismatch', retryText: null })
    expect(refused.messages).toHaveLength(before.messages.length)
    expect(status(refused)).toEqual(['revise', 'running'])
  })

  it('没有改动：不算次数，内容没变', () => {
    const done = settle(revising({ reviseOutcome: 'unchanged' }))
    expect(done.messages.at(-2)!.tool).toMatchObject({ event: 'unchanged' })
    expect(revisionsDone(done.course!)).toBe(0)
    expect(courseContent(done.course!).knowledgePoints).toHaveLength(16)
  })

  it('修改失败：旧版本还在；再试一次用的还是那条意见', () => {
    const failed = settle(revising({ reviseOutcome: 'failed' }))
    expect(view(failed)).toMatchObject({ step: 'revise', status: 'failed' })
    expect(failed.messages.at(-2)!.tool).toMatchObject({ event: 'revise_failed' })
    expect(courseContent(failed.course!).knowledgePoints).toHaveLength(16)
    expect(options(failed)).toEqual([RETRY, KEEP_PREVIOUS])

    const retrying = answer(failed, RETRY)
    expect(status(retrying)).toEqual(['revise', 'running'])
    const done = settle(retrying)
    expect(done.course!.revisions).toEqual([{ words: REVISION_WORDS, outcome: 'revised' }])
  })

  it('不改了，用上一版：回到过目，这一轮带着过目问卷', () => {
    const failed = settle(revising({ reviseOutcome: 'failed' }))
    const kept = settle(answer(failed, KEEP_PREVIOUS))
    expect(status(kept)).toEqual(['review', 'waiting_user'])
    expect(kept.course!.revisions.at(-1)!.outcome).toBe('dropped')
    expect(options(kept)).toEqual([CONFIRM, HOLD_REVIEW])
  })

  it('再试一次（生成失败）：这一轮开始之前就重新开始了', () => {
    const retrying = answer(landed({ buildOutcome: 'draw-failed' }), RETRY)
    expect(status(retrying)).toEqual(['draw_map', 'running'])
    expect(status(settle(retrying))).toEqual(['review', 'waiting_user'])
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

  it('每个环节重播一遍都不超过 5 秒', () => {
    for (const group of COURSE_FLOW_STAGE_GROUPS) {
      for (const stage of group.stages) {
        let state = stage.start(null)
        let elapsed = 0
        while (!stage.stop(state) && !isIdle(state)) {
          state = advance(state, 50)
          elapsed += 50
        }
        expect(elapsed, stage.label).toBeLessThanOrEqual(5000)
      }
    }
  })

  it('修改次数用完之后再提意见：不开始修改，重新发过目问卷', () => {
    const stage = COURSE_FLOW_STAGE_GROUPS.flatMap((group) => group.stages).find(
      (item) => item.id === 'used-up'
    )!
    const state = settledCourseFlowStage(stage)
    expect(status(state)).toEqual(['review', 'waiting_user'])
    expect(options(state)).toEqual([CONFIRM, HOLD_REVIEW])
  })
})
