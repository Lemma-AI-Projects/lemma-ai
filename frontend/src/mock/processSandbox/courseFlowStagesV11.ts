import {
  CONFIRM,
  CONFIRM_WORDS,
  FIRST_WORDS,
  HOLD_REVIEW,
  KEEP_PREVIOUS,
  MAX_REVISIONS,
  PARTIAL_REVISION_WORDS,
  PROGRESS_WORDS,
  QUESTION_WORDS,
  RETRY,
  REVISION_WORDS,
  sampleAnswers,
  TYPED_WORDS,
  UNCHANGED_WORDS,
} from './courseFlowSampleV11'
import {
  advanceUntil,
  buildView,
  CLOSING_MS,
  createSim,
  deleteCourse,
  isIdle,
  LEASE_MS,
  openQuestionnaire,
  sendAnswer,
  sendText,
  settle,
  type SimSettings,
  type SimState,
  type TurnFailure,
} from './courseFlowSimV11'

// [sandbox] 建课流程演示（V11）的环节：覆盖课程结果卡片的全部五种样子及已删除状态，
// 每个环节的重播时长控制在几秒以内。

export interface CourseFlowStage {
  id: string
  label: string
  start: (failure: TurnFailure | null) => SimState
  stop: (state: SimState) => boolean
}

type Settings = Partial<SimSettings>

const turnEnded = (state: SimState) => state.turn === null
const build = (state: SimState) => (state.course ? buildView(state.course) : null)

const asked = (settings?: Settings) => settle(sendText(createSim(settings), FIRST_WORDS))

function answer(state: SimState, picked?: string, failure: TurnFailure | null = null): SimState {
  const card = openQuestionnaire(state)
  if (!card) return state
  const answers = picked ? { [card.questions[0].id]: [picked] } : sampleAnswers(card.questions)
  return sendAnswer(state, answers, failure)
}

const handedOver = (settings?: Settings) => advanceUntil(answer(asked(settings)), turnEnded)

const arranging = (settings?: Settings) =>
  advanceUntil(handedOver(settings), (state) => build(state)?.step === 'arrange_syllabus')

const closing = (settings?: Settings) =>
  advanceUntil(handedOver(settings), (state) => {
    const view = build(state)
    return view?.step === 'review' && view.status === 'running'
  })

const landed = (settings?: Settings) => settle(handedOver(settings))

const revising = (settings?: Settings) =>
  advanceUntil(answer(landed(settings), REVISION_WORDS), turnEnded)

const revised = (settings?: Settings) => settle(revising(settings))

const confirmed = (settings?: Settings) => settle(answer(landed(settings), CONFIRM))

function usedUp(state: SimState): SimState {
  if (!state.course) return state
  const revisions = Array.from({ length: MAX_REVISIONS }, (_, index) => ({
    words: `修改意见 ${index + 1}`,
    outcome: 'revised' as const,
    runId: null,
    changes: [],
    unmet: [],
  }))
  return { ...state, course: { ...state.course, revisions, revised: true } }
}

export const COURSE_FLOW_STAGE_GROUPS: { label: string; stages: CourseFlowStage[] }[] = [
  {
    label: '问需求与生成',
    stages: [
      { id: 'empty', label: '还没开始', start: () => createSim(), stop: isIdle },
      {
        id: 'first',
        label: '第一轮，发问卷',
        start: (failure) => sendText(createSim(), FIRST_WORDS, failure),
        stop: turnEnded,
      },
      {
        id: 'typed',
        label: '不交问卷，直接打字',
        start: (failure) => sendText(asked(), TYPED_WORDS, failure),
        stop: turnEnded,
      },
      {
        id: 'handover',
        label: '交卷，交接',
        start: (failure) => answer(asked(), undefined, failure),
        stop: turnEnded,
      },
      {
        id: 'arranging',
        label: '排课',
        start: () => handedOver(),
        stop: (state) =>
          build(state)?.step === 'arrange_syllabus' && (state.course?.run?.elapsed ?? 0) >= 600,
      },
      {
        id: 'closing',
        label: '准备课程介绍',
        start: () => arranging(),
        stop: (state) =>
          build(state)?.step === 'review' && (state.course?.run?.elapsed ?? 0) >= CLOSING_MS / 3,
      },
      {
        id: 'closing-typed',
        label: '介绍写下时正在回答',
        start: (failure) => sendText(closing(), PROGRESS_WORDS, failure),
        stop: isIdle,
      },
    ],
  },
  {
    label: '过目与确认',
    stages: [
      { id: 'review', label: '等待确认', start: () => closing(), stop: isIdle },
      {
        id: 'no-plan',
        label: '不排期的课',
        start: () => closing({ hasPlan: false }),
        stop: isIdle,
      },
      {
        id: 'confirm-once',
        label: '一次就确认',
        start: (failure) => answer(landed(), CONFIRM, failure),
        stop: turnEnded,
      },
      {
        id: 'confirm-no-plan',
        label: '确认，不排期',
        start: (failure) => answer(landed({ hasPlan: false }), CONFIRM, failure),
        stop: turnEnded,
      },
      {
        id: 'confirm-busy',
        label: '确认时日程被占用',
        start: () => answer(landed({ confirmBusy: true }), CONFIRM),
        stop: turnEnded,
      },
      {
        id: 'hold',
        label: '先不确认',
        start: (failure) => answer(landed(), HOLD_REVIEW, failure),
        stop: turnEnded,
      },
      {
        id: 'question',
        label: '打字问课程内容',
        start: (failure) => sendText(landed(), QUESTION_WORDS, failure),
        stop: turnEnded,
      },
      {
        id: 'confirm-by-words',
        label: '打字说确认',
        start: (failure) => sendText(landed(), CONFIRM_WORDS, failure),
        stop: turnEnded,
      },
    ],
  },
  {
    label: '修改与恢复',
    stages: [
      {
        id: 'revising',
        label: '修改中',
        start: (failure) => answer(landed(), REVISION_WORDS, failure),
        stop: turnEnded,
      },
      {
        id: 'revised',
        label: '改好了（旧卡收起，新卡出现）',
        start: (failure) => answer(landed(), REVISION_WORDS, failure),
        stop: isIdle,
      },
      {
        id: 'revise-and-confirm',
        label: '改一次再确认',
        start: (failure) => answer(revised(), CONFIRM, failure),
        stop: turnEnded,
      },
      {
        id: 'revised-partial',
        label: '改好了（含未照做项）',
        start: (failure) => answer(landed(), PARTIAL_REVISION_WORDS, failure),
        stop: isIdle,
      },
      {
        id: 'unchanged',
        label: '没有改动（展开回来）',
        start: (failure) =>
          answer(landed({ reviseOutcome: 'unchanged' }), UNCHANGED_WORDS, failure),
        stop: isIdle,
      },
      {
        id: 'revise-failed',
        label: '修改失败',
        start: () => revising({ reviseOutcome: 'failed' }),
        stop: isIdle,
      },
      {
        id: 'keep-previous',
        label: '修改失败后放弃（展开回来）',
        start: (failure) =>
          answer(settle(revising({ reviseOutcome: 'failed' })), KEEP_PREVIOUS, failure),
        stop: turnEnded,
      },
      {
        id: 'revise-retry',
        label: '修改失败后再试成功',
        start: (failure) =>
          answer(settle(revising({ reviseOutcome: 'failed' })), RETRY, failure),
        stop: isIdle,
      },
      {
        id: 'used-up',
        label: '修改次数用完',
        start: (failure) => sendText(usedUp(landed()), REVISION_WORDS, failure),
        stop: turnEnded,
      },
    ],
  },
  {
    label: '生成失败与之后',
    stages: [
      {
        id: 'draw-failed',
        label: '画知识地图失败',
        start: () => handedOver({ buildOutcome: 'draw-failed' }),
        stop: isIdle,
      },
      {
        id: 'arrange-failed',
        label: '排课失败',
        start: () => arranging({ buildOutcome: 'arrange-failed' }),
        stop: isIdle,
      },
      {
        id: 'build-retry',
        label: '生成失败后再试',
        start: (failure) => answer(landed({ buildOutcome: 'draw-failed' }), RETRY, failure),
        stop: isIdle,
      },
      {
        id: 'dead',
        label: '后台任务中断',
        start: () =>
          advanceUntil(
            handedOver({ buildOutcome: 'dead' }),
            (state) => (state.course?.run?.elapsed ?? LEASE_MS) >= LEASE_MS - 1200
          ),
        stop: isIdle,
      },
      {
        id: 'outline',
        label: '确认后问课程内容',
        start: (failure) => sendText(confirmed(), QUESTION_WORDS, failure),
        stop: turnEnded,
      },
      {
        id: 'deleted',
        label: '课程被删除',
        start: () => deleteCourse( settle(answer(revised(), CONFIRM)) ),
        stop: isIdle,
      },
    ],
  },
]

const STAGES = COURSE_FLOW_STAGE_GROUPS.flatMap((group) => group.stages)

export const DEFAULT_COURSE_FLOW_STAGE_ID = 'review'

export function findCourseFlowStage(id: string): CourseFlowStage {
  return STAGES.find((stage) => stage.id === id) ?? STAGES[0]
}

export function settledCourseFlowStage(stage: CourseFlowStage): SimState {
  return advanceUntil(stage.start(null), stage.stop)
}
