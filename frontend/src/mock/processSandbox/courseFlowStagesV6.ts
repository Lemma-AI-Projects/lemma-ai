import {
  CONFIRM,
  CONFIRM_WORDS,
  FIRST_WORDS,
  HOLD_REVIEW,
  KEEP_PREVIOUS,
  MAX_REVISIONS,
  PROGRESS_WORDS,
  QUESTION_WORDS,
  RETRY,
  REVISION_WORDS,
  sampleAnswers,
  TYPED_WORDS,
  UNCHANGED_WORDS,
} from './courseFlowSampleV6'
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
} from './courseFlowSimV6'

// [sandbox] 建课流程演示（V6）的环节：顶栏选一个，页面就停在那个样子；「重播」把走到那儿的
// 最后一段演一遍。每个环节都是用模拟器从头走出来的，所以前面的对话总是对得上。

export interface CourseFlowStage {
  id: string
  label: string
  // 走到这个环节的最后一段从哪开始。这一段是一轮回答时，failure 让这一轮出错。
  start: (failure: TurnFailure | null) => SimState
  // 演到什么时候停。
  stop: (state: SimState) => boolean
}

type Settings = Partial<SimSettings>

const turnEnded = (state: SimState) => state.turn === null
const build = (state: SimState) => (state.course ? buildView(state.course) : null)

// 第一轮结束：问卷开着。
const asked = (settings?: Settings) => settle(sendText(createSim(settings), FIRST_WORDS))

// 交上开着的那份问卷。picked 是在课程自己发的问卷里点的选项，或在「其他」里写的话；
// 不给就用样例里的回答。
function answer(state: SimState, picked?: string, failure: TurnFailure | null = null): SimState {
  const card = openQuestionnaire(state)
  if (!card) return state
  const answers = picked ? { [card.questions[0].id]: [picked] } : sampleAnswers(card.questions)
  return sendAnswer(state, answers, failure)
}

// 交接的一轮结束：课程卡片出来了，后台在画知识地图。
const handedOver = (settings?: Settings) => advanceUntil(answer(asked(settings)), turnEnded)

// 知识地图画好了，开始排课。
const arranging = (settings?: Settings) =>
  advanceUntil(handedOver(settings), (state) => build(state)?.step === 'arrange_syllabus')

// 内容写好了，介绍和问卷还没写完。
const closing = (settings?: Settings) =>
  advanceUntil(handedOver(settings), (state) => {
    const view = build(state)
    return view?.step === 'review' && view.status === 'running'
  })

// 后台停下来了：等过目，或者失败；介绍和问卷已经在对话里。
const landed = (settings?: Settings) => settle(handedOver(settings))

// 过目时提了修改意见，这一轮结束：后台在修改。
const revising = (settings?: Settings) =>
  advanceUntil(answer(landed(settings), REVISION_WORDS), turnEnded)

const confirmed = (settings?: Settings) => settle(answer(landed(settings), CONFIRM))

// 已经改了 5 次。
function usedUp(state: SimState): SimState {
  if (!state.course) return state
  const revisions = Array.from({ length: MAX_REVISIONS }, (_, index) => ({
    words: `第 ${index + 1} 次修改`,
    outcome: 'revised' as const,
  }))
  return { ...state, course: { ...state.course, revisions, revised: true } }
}

export const COURSE_FLOW_STAGE_GROUPS: { label: string; stages: CourseFlowStage[] }[] = [
  {
    label: '问需求',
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
    ],
  },
  {
    label: '交接和生成',
    stages: [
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
          build(state)?.step === 'arrange_syllabus' && (state.course?.run?.elapsed ?? 0) >= 800,
      },
      {
        id: 'progress',
        label: '生成期间问进度',
        start: (failure) => sendText(handedOver(), PROGRESS_WORDS, failure),
        stop: turnEnded,
      },
      {
        id: 'closing',
        label: '内容好了，介绍还没写完',
        start: () => arranging(),
        stop: (state) =>
          build(state)?.step === 'review' && (state.course?.run?.elapsed ?? 0) >= CLOSING_MS / 3,
      },
      {
        // 介绍和问卷写下时正好有一轮回答在进行：这一轮写下之后排在问卷后面，问卷就关闭了。
        id: 'closing-typed',
        label: '介绍写下时正在回答',
        start: (failure) => sendText(closing(), PROGRESS_WORDS, failure),
        stop: isIdle,
      },
    ],
  },
  {
    label: '过目',
    stages: [
      { id: 'review', label: '生成好了，过目问卷', start: () => closing(), stop: isIdle },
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
    label: '修改',
    stages: [
      {
        id: 'revise',
        label: '在「其他」里写修改意见',
        start: (failure) => answer(landed(), REVISION_WORDS, failure),
        stop: turnEnded,
      },
      {
        id: 'revise-typed',
        label: '打字提修改意见',
        start: (failure) => sendText(landed(), REVISION_WORDS, failure),
        stop: turnEnded,
      },
      { id: 'revised', label: '改好了', start: () => revising(), stop: isIdle },
      {
        id: 'unchanged',
        label: '没有改动',
        start: () =>
          advanceUntil(
            answer(landed({ reviseOutcome: 'unchanged' }), UNCHANGED_WORDS),
            turnEnded
          ),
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
        label: '不改了，用上一版',
        start: (failure) =>
          answer(settle(revising({ reviseOutcome: 'failed' })), KEEP_PREVIOUS, failure),
        stop: turnEnded,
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
    label: '失败',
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
        id: 'retry',
        label: '再试一次',
        start: (failure) => answer(landed({ buildOutcome: 'draw-failed' }), RETRY, failure),
        stop: turnEnded,
      },
      {
        id: 'dead',
        label: '后台任务中断',
        // 任务死了以后页面一直看到在进行，这里从最后一两秒演起。
        start: () =>
          advanceUntil(
            handedOver({ buildOutcome: 'dead' }),
            (state) => (state.course?.run?.elapsed ?? LEASE_MS) >= LEASE_MS - 1500
          ),
        stop: isIdle,
      },
    ],
  },
  {
    label: '确认',
    stages: [
      {
        id: 'confirm',
        label: '在问卷里确认',
        start: (failure) => answer(landed(), CONFIRM, failure),
        stop: turnEnded,
      },
      {
        id: 'confirm-busy',
        label: '确认时日程被占用',
        start: () => answer(landed({ confirmBusy: true }), CONFIRM),
        stop: turnEnded,
      },
      {
        id: 'confirm-no-plan',
        label: '确认，不排期',
        start: (failure) => answer(landed({ hasPlan: false }), CONFIRM, failure),
        stop: turnEnded,
      },
    ],
  },
  {
    label: '之后',
    stages: [
      {
        id: 'outline',
        label: '问课程内容',
        start: (failure) => sendText(confirmed(), QUESTION_WORDS, failure),
        stop: turnEnded,
      },
      { id: 'deleted', label: '课程被删除', start: () => deleteCourse(confirmed()), stop: isIdle },
    ],
  },
]

const STAGES = COURSE_FLOW_STAGE_GROUPS.flatMap((group) => group.stages)

export const DEFAULT_COURSE_FLOW_STAGE_ID = 'review'

export function findCourseFlowStage(id: string): CourseFlowStage {
  return STAGES.find((stage) => stage.id === id) ?? STAGES[0]
}

// 这个环节停下来时的样子。
export function settledCourseFlowStage(stage: CourseFlowStage): SimState {
  return advanceUntil(stage.start(null), stage.stop)
}
