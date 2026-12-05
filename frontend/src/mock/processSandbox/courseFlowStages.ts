import {
  FIRST_WORDS,
  OUTLINE_WORDS,
  PROGRESS_WORDS,
  sampleAnswers,
  TYPED_WORDS,
} from './courseFlowSample'
import {
  advanceUntil,
  ARRANGE_MS,
  buildView,
  confirmCourse,
  createSim,
  deleteCourse,
  DRAW_MS,
  isIdle,
  LEASE_MS,
  openQuestionnaire,
  sendAnswer,
  sendText,
  settle,
  type SimSettings,
  type SimState,
  type TurnFailure,
} from './courseFlowSim'

// [sandbox] 建课流程演示（V3）的环节：顶栏选一个，页面就停在那个样子；「重播」把走到那儿的
// 最后一段演一遍。每个环节都是用模拟器从头走出来的，所以前面的对话总是对得上。

export interface CourseFlowStage {
  id: string
  label: string
  // 走到这个环节的最后一段从哪开始。这一段是一轮回答时，failure 让这一轮出错。
  start: (failure: TurnFailure | null) => SimState
  // 演到什么时候停。
  stop: (state: SimState) => boolean
}

const turnEnded = (state: SimState) => state.turn === null

// 第一轮结束：问卷开着。
const asked = (settings?: Partial<SimSettings>) =>
  settle(sendText(createSim(settings), FIRST_WORDS))

// 交上开着的那份问卷，回答用样例里的。
function answer(state: SimState, failure: TurnFailure | null = null): SimState {
  const card = openQuestionnaire(state)
  return card ? sendAnswer(state, sampleAnswers(card.questions), failure) : state
}

// 交接的一轮结束：课程卡片出来了，后台在画知识地图。
const handedOver = (settings?: Partial<SimSettings>) =>
  advanceUntil(answer(asked(settings)), turnEnded)

// 生成好了，等用户确认。
const reviewing = (settings?: Partial<SimSettings>) => settle(handedOver(settings))

const confirmed = (settings?: Partial<SimSettings>) => settle(confirmCourse(reviewing(settings)))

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
    label: '交接',
    stages: [
      {
        id: 'handover',
        label: '交卷，交接',
        start: (failure) => answer(asked(), failure),
        stop: turnEnded,
      },
    ],
  },
  {
    label: '后台生成',
    stages: [
      {
        id: 'arranging',
        label: '排课',
        start: () => handedOver(),
        stop: (state) =>
          state.course !== null &&
          buildView(state.course)?.step === 'arrange_syllabus' &&
          (state.course.run?.elapsed ?? 0) >= DRAW_MS + ARRANGE_MS / 3,
      },
      { id: 'review', label: '等待确认', start: () => handedOver(), stop: isIdle },
      {
        id: 'progress',
        label: '生成期间问进度',
        start: (failure) => sendText(handedOver(), PROGRESS_WORDS, failure),
        stop: turnEnded,
      },
      {
        id: 'draw-failed',
        label: '画知识地图失败',
        start: () => handedOver({ buildOutcome: 'draw-failed' }),
        stop: isIdle,
      },
      {
        id: 'arrange-failed',
        label: '排课失败',
        start: () => handedOver({ buildOutcome: 'arrange-failed' }),
        stop: isIdle,
      },
      {
        id: 'stalled',
        label: '生成中断',
        // 任务死了以后要等十来分钟才显示中断，这里从最后十几秒演起。
        start: () =>
          advanceUntil(
            handedOver({ buildOutcome: 'stalled' }),
            (state) => (state.course?.run?.elapsed ?? LEASE_MS) >= LEASE_MS - 12_000
          ),
        stop: isIdle,
      },
    ],
  },
  {
    label: '确认',
    stages: [
      {
        id: 'confirm-busy',
        label: '确认时日程被占用',
        start: () => confirmCourse(reviewing(), 'busy'),
        stop: isIdle,
      },
      { id: 'confirmed', label: '已确认', start: () => confirmCourse(reviewing()), stop: isIdle },
      {
        id: 'confirmed-no-plan',
        label: '已确认，不排期',
        start: () => confirmCourse(reviewing({ hasPlan: false })),
        stop: isIdle,
      },
    ],
  },
  {
    label: '之后',
    stages: [
      {
        id: 'outline',
        label: '问课程内容',
        start: (failure) => sendText(confirmed(), OUTLINE_WORDS, failure),
        stop: turnEnded,
      },
      { id: 'deleted', label: '课程被删除', start: () => deleteCourse(confirmed()), stop: isIdle },
    ],
  },
]

const STAGES = COURSE_FLOW_STAGE_GROUPS.flatMap((group) => group.stages)

export const DEFAULT_COURSE_FLOW_STAGE_ID = 'first'

export function findCourseFlowStage(id: string): CourseFlowStage {
  return STAGES.find((stage) => stage.id === id) ?? STAGES[0]
}

// 这个环节停下来时的样子。
export function settledCourseFlowStage(stage: CourseFlowStage): SimState {
  return advanceUntil(stage.start(null), stage.stop)
}
