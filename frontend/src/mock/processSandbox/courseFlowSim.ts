import type {
  CourseBuildChapter,
  CourseBuildScheduledLesson,
  CourseBuildState,
} from '@/features/conversation/process/courseBuildTypes'
import {
  CHAPTERS,
  COURSE_NAME,
  DRAW_PROBLEMS,
  firstTurn,
  handoverTurn,
  KNOWLEDGE_POINTS,
  outlineTurn,
  plainTurn,
  progressTurn,
  SCHEDULED_LESSONS,
  typedTurn,
} from './courseFlowSample'

// [sandbox] 建课流程演示（V3）的「假后端」：不发请求，照后端的真实规则把一段课程对话演出来。
// 界面只看这里给出的状态，所以演示里出现的每一种样子，后端都真的有。
//
// 照着后端做的几件事：
// - 一轮回答是一串事件：思考、正文、卡片，最后结束或出错。工具调用本身没有事件，
//   脚本里用「等待」表示那几段；一轮开始前查库的那几秒也是等待。
// - 有过输出（正文或卡片）的一轮，结束时才把用户和助手两条消息一起写下来；
//   首字前失败或停止，什么都不写，这一轮当作没发生过。
// - 问卷只有在它是最后一条消息时才开着。后面写入了别的消息：有回答就是已答，否则是已关闭。
// - 课程卡片一出现，课程就建好了，后台从画知识地图开始生成；页面每 2 秒查一次，
//   状态的变化要到下一次查询才看得到。
// - 步骤不存，从课程里有什么推出来：没有知识地图是画知识地图，没有课表是排课，
//   没确认是等用户确认，否则是已确认。
//
// 全是纯函数：给一个状态，返回下一个状态。时间以毫秒计，是真实的量级。

// ---------- 对话 ----------

export interface SimQuestion {
  id: string
  title: string
  options: string[]
  multiple: boolean
}

// 消息上带的卡片。问卷的状态不存在卡片里，由 questionnaireStatus 推出来。
export type SimTool =
  | { type: 'questionnaire'; questionnaireId: string; questions: SimQuestion[] }
  | {
      type: 'questionnaire_answer'
      questionnaireId: string
      questions: SimQuestion[]
      answers: Record<string, string[]>
    }
  | { type: 'course_build'; courseId: string }

export interface SimMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  reasoningText: string | null
  tool: SimTool | null
}

// 一轮回答里的一段。wait 是后端在干活但不发事件的时候。
export type TurnSegment =
  | { kind: 'wait'; ms: number }
  | { kind: 'reasoning'; ms: number; text: string }
  | { kind: 'delta'; ms: number; text: string }
  | { kind: 'tool'; tool: SimTool }

// 这一轮在哪出错：还没有任何输出时，或者正文出到一半时。
export type TurnFailure = 'before-output' | 'after-output'

interface SimTurn {
  // 用户这一条，先显示出来；这一轮有了输出、结束时才算写下。
  user: SimMessage
  assistantId: string
  segments: TurnSegment[]
  elapsed: number
  failure: TurnFailure | null
  // 用户打的字；交问卷的一轮是 null。
  typed: string | null
}

// 一轮回答进行到这一刻，页面已经收到的东西。
export interface TurnProgress {
  reasoningText: string
  content: string
  tool: SimTool | null
  ended: 'done' | 'error' | null
}

// ---------- 课程 ----------

// 这一次后台生成会怎么收场。stalled 是任务死了：一直显示在生成，租约到期才显示中断。
export type BuildOutcome = 'ok' | 'draw-failed' | 'arrange-failed' | 'stalled'

export interface SimCourse {
  id: string
  hasPlan: boolean
  hasMap: boolean
  hasSyllabus: boolean
  confirmed: boolean
  deleted: boolean
  // 正在进行的一次生成；等用户、已确认、失败时是 null。
  run: { outcome: BuildOutcome; fromArrange: boolean; elapsed: number } | null
  failure: { code: string; problems: string[] } | null
  // 已经发出、还没回来的确认。busy 是日程被别的操作占着。
  confirm: { outcome: 'ok' | 'busy'; elapsed: number } | null
  confirmError: string | null
}

export interface SimSettings {
  // 首页选的排期：有没有排期计划。
  hasPlan: boolean
  // 交接后第一次生成会怎么收场；重试的那一次总是顺利的。
  buildOutcome: BuildOutcome
}

export interface SimState {
  settings: SimSettings
  // 已经写下的消息，从早到晚。
  messages: SimMessage[]
  turn: SimTurn | null
  // 上一轮出错留下的提示。retryText 是可以一键重发的话；没有就只能重新输入或重新交卷。
  error: { code: string; retryText: string | null } | null
  // 首字前失败或停止时，要还给输入框的话。页面取走之后清掉。
  restoredText: string | null
  course: SimCourse | null
  serial: number
}

// 页面多久查一次建课状态。
export const POLL_MS = 2000
// 画知识地图、排课各要多久。
export const DRAW_MS = 80_000
export const ARRANGE_MS = 30_000
// 任务死掉之后，多久才显示中断。
export const LEASE_MS = 660_000
const CONFIRM_MS = 800
// 日程被占用时，确认等多久才放弃。
const LOCK_WAIT_MS = 5000

const QUESTIONNAIRE_FALLBACK = '请先回答下面几个问题。'
const COURSE_FALLBACK = '课程开始生成了，进度看下面的课程卡片。'

export function createSim(settings: Partial<SimSettings> = {}): SimState {
  return {
    settings: { hasPlan: true, buildOutcome: 'ok', ...settings },
    messages: [],
    turn: null,
    error: null,
    restoredText: null,
    course: null,
    serial: 0,
  }
}

// ---------- 读状态 ----------

export function turnProgress(turn: SimTurn): TurnProgress {
  const progress: TurnProgress = { reasoningText: '', content: '', tool: null, ended: null }
  let cursor = 0

  for (const segment of turn.segments) {
    const isOutput = segment.kind === 'delta' || segment.kind === 'tool'
    if (isOutput && turn.failure === 'before-output') {
      if (turn.elapsed >= cursor) progress.ended = 'error'
      return progress
    }
    if (turn.elapsed < cursor) {
      return progress
    }
    if (segment.kind === 'tool') {
      progress.tool = segment.tool
      continue
    }
    // 首字后出错：正文出到一半断掉。
    const cutShort = segment.kind === 'delta' && turn.failure === 'after-output'
    const ms = cutShort ? segment.ms / 2 : segment.ms
    const fraction = Math.min(1, (turn.elapsed - cursor) / ms)
    if (segment.kind !== 'wait') {
      const shown = Math.floor(segment.text.length * (cutShort ? fraction / 2 : fraction))
      const text = segment.text.slice(0, shown)
      if (segment.kind === 'reasoning') progress.reasoningText += text
      else progress.content += text
    }
    if (cutShort && fraction >= 1) {
      progress.ended = 'error'
      return progress
    }
    cursor += ms
  }

  if (turn.elapsed >= cursor) progress.ended = 'done'
  return progress
}

export function hasOutput(progress: TurnProgress): boolean {
  return progress.content.length > 0 || progress.tool !== null
}

export type QuestionnaireStatus = 'open' | 'answered' | 'closed'

// 第 index 条消息上那份问卷的状态。正在进行的一轮里用户发的那一条也算在它后面：
// 这一轮首字前失败的话，那一条就没了，问卷又是开着的。
export function questionnaireStatus(state: SimState, index: number): QuestionnaireStatus {
  const card = state.messages[index]?.tool
  if (card?.type !== 'questionnaire') {
    return 'closed'
  }
  const all = state.turn ? [...state.messages, state.turn.user] : state.messages
  const answered = all.some(
    (message) =>
      message.tool?.type === 'questionnaire_answer' &&
      message.tool.questionnaireId === card.questionnaireId
  )
  if (answered) return 'answered'
  return index < all.length - 1 ? 'closed' : 'open'
}

// 现在还开着的问卷：只有最后一条消息可能是。
export function openQuestionnaire(
  state: SimState
): Extract<SimTool, { type: 'questionnaire' }> | null {
  const index = state.messages.length - 1
  const card = state.messages[index]?.tool
  return card?.type === 'questionnaire' && questionnaireStatus(state, index) === 'open'
    ? card
    : null
}

// 建课状态；null 是课程被删除了。
export function buildView(course: SimCourse): CourseBuildState | null {
  if (course.deleted) return null
  if (!course.hasMap || !course.hasSyllabus) {
    const step = course.hasMap ? 'arrange_syllabus' : 'draw_map'
    return course.run
      ? { step, status: 'running', error: null }
      : { step, status: 'failed', error: course.failure ?? { code: 'not_started', problems: [] } }
  }
  return course.confirmed
    ? { step: 'done', status: 'done', error: null }
    : { step: 'review', status: 'waiting_user', error: null }
}

// 课程卡片这一刻读得到的内容：每样东西写入之后才有。
export function courseContent(course: SimCourse): {
  name: string | null
  knowledgePoints: string[]
  chapters: CourseBuildChapter[]
  scheduledLessons: CourseBuildScheduledLesson[]
} {
  return {
    name: course.hasSyllabus ? COURSE_NAME : null,
    knowledgePoints: course.hasMap ? KNOWLEDGE_POINTS : [],
    chapters: course.hasSyllabus ? CHAPTERS : [],
    scheduledLessons: course.confirmed && course.hasPlan ? SCHEDULED_LESSONS : [],
  }
}

// 没有正在进行的事了：没有一轮回答在跑，后台不在生成，也没有确认在路上。
export function isIdle(state: SimState): boolean {
  return state.turn === null && !state.course?.run && !state.course?.confirm
}

// ---------- 用户的动作 ----------

// 这一轮 AI 会做什么，看对话现在到了哪。
function scriptFor(state: SimState, kind: 'typed' | 'answer', serial: number): TurnSegment[] {
  const { course } = state
  if (course) {
    const build = buildView(course)
    if (build === null) return plainTurn()
    return build.step === 'done' ? outlineTurn() : progressTurn(build)
  }
  if (kind === 'answer') {
    return handoverTurn(`course-${serial}`)
  }
  const asked = state.messages.some((message) => message.tool?.type === 'questionnaire')
  return asked ? typedTurn(`questionnaire-${serial}`) : firstTurn(`questionnaire-${serial}`)
}

function startTurn(
  state: SimState,
  kind: 'typed' | 'answer',
  user: Pick<SimMessage, 'content' | 'tool'>,
  failure: TurnFailure | null
): SimState {
  const serial = state.serial + 1
  return {
    ...state,
    serial,
    error: null,
    restoredText: null,
    turn: {
      user: { id: `message-${serial}-user`, role: 'user', reasoningText: null, ...user },
      assistantId: `message-${serial}-assistant`,
      segments: scriptFor(state, kind, serial),
      elapsed: 0,
      failure,
      typed: kind === 'typed' ? user.content : null,
    },
  }
}

// 用户打了一句话。有问卷开着的话，它会随这句话关闭。
export function sendText(
  state: SimState,
  text: string,
  failure: TurnFailure | null = null
): SimState {
  if (state.turn) return state
  return startTurn(state, 'typed', { content: text, tool: null }, failure)
}

// 用户交了开着的那份问卷。answers 按题目编号，没答的题是空数组。
export function sendAnswer(
  state: SimState,
  answers: Record<string, string[]>,
  failure: TurnFailure | null = null
): SimState {
  const card = openQuestionnaire(state)
  if (state.turn || !card) return state
  // 回答写成一段文字当作这条消息的正文，题目和回答另放在卡片里。
  const lines = card.questions.flatMap((question, index) => [
    `${index + 1}. ${question.title}`,
    `回答：${(answers[question.id] ?? []).join('；') || '（未作答）'}`,
  ])
  return startTurn(
    state,
    'answer',
    {
      content: ['【问卷回答】', ...lines].join('\n'),
      tool: {
        type: 'questionnaire_answer',
        questionnaireId: card.questionnaireId,
        questions: card.questions,
        answers,
      },
    },
    failure
  )
}

// 这一轮到此为止。有过输出就把两条消息写下；没有就当这一轮没发生过，话还给输入框。
function finishTurn(state: SimState, progress: TurnProgress, errorCode: string | null): SimState {
  const turn = state.turn
  if (!turn) return state

  if (!hasOutput(progress)) {
    return {
      ...state,
      turn: null,
      error: errorCode ? { code: errorCode, retryText: null } : null,
      restoredText: turn.typed,
    }
  }

  // 只有卡片、没有正文时，后端补一句固定的话。
  const fallback =
    progress.tool?.type === 'course_build' ? COURSE_FALLBACK : QUESTIONNAIRE_FALLBACK
  return {
    ...state,
    turn: null,
    messages: [
      ...state.messages,
      turn.user,
      {
        id: turn.assistantId,
        role: 'assistant',
        content: progress.content || fallback,
        reasoningText: progress.reasoningText || null,
        tool: progress.tool,
      },
    ],
    error: errorCode ? { code: errorCode, retryText: turn.typed } : null,
  }
}

// 用户点了停止。
export function stopTurn(state: SimState): SimState {
  return state.turn ? finishTurn(state, turnProgress(state.turn), null) : state
}

// 课程卡片上的「重试」：只有失败时才真的重新生成，从失败的那一步接着做。
export function retryBuild(state: SimState): SimState {
  const { course } = state
  if (!course || buildView(course)?.status !== 'failed') return state
  return {
    ...state,
    course: {
      ...course,
      run: { outcome: 'ok', fromArrange: course.hasMap, elapsed: 0 },
      failure: null,
    },
  }
}

// 课程卡片上的「确认」：确认和排进日程是一件事，要么都成，要么什么都没变。
export function confirmCourse(state: SimState, outcome: 'ok' | 'busy' = 'ok'): SimState {
  const { course } = state
  if (!course || course.confirm || buildView(course)?.step !== 'review') return state
  return { ...state, course: { ...course, confirm: { outcome, elapsed: 0 }, confirmError: null } }
}

// 课程在别处被删除了。
export function deleteCourse(state: SimState): SimState {
  const { course } = state
  if (!course) return state
  return { ...state, course: { ...course, deleted: true, run: null, confirm: null } }
}

// ---------- 时间往前走 ----------

function advanceTurn(state: SimState, ms: number): SimState {
  if (!state.turn) return state
  const turn = { ...state.turn, elapsed: state.turn.elapsed + ms }
  const progress = turnProgress(turn)
  let next: SimState = { ...state, turn }

  // 课程卡片一出现，课程就已经建好，后台从这一刻开始生成。
  if (progress.tool?.type === 'course_build' && !next.course) {
    next = {
      ...next,
      course: {
        id: progress.tool.courseId,
        hasPlan: next.settings.hasPlan,
        hasMap: false,
        hasSyllabus: false,
        confirmed: false,
        deleted: false,
        run: { outcome: next.settings.buildOutcome, fromArrange: false, elapsed: 0 },
        failure: null,
        confirm: null,
        confirmError: null,
      },
    }
  }

  if (progress.ended === null) return next
  return finishTurn(next, progress, progress.ended === 'error' ? 'ai_timeout' : null)
}

function advanceRun(course: SimCourse, ms: number): SimCourse {
  if (!course.run) return course
  const run = { ...course.run, elapsed: course.run.elapsed + ms }
  // 页面查到的是上一次查询时的样子。
  const seen = Math.floor(run.elapsed / POLL_MS) * POLL_MS

  if (run.outcome === 'stalled') {
    return seen >= LEASE_MS
      ? { ...course, run: null, failure: { code: 'stalled', problems: [] } }
      : { ...course, run }
  }

  let next: SimCourse = { ...course, run }
  if (!run.fromArrange && !next.hasMap && seen >= DRAW_MS) {
    if (run.outcome === 'draw-failed') {
      return { ...next, run: null, failure: { code: 'ai_output_rejected', problems: DRAW_PROBLEMS } }
    }
    next = { ...next, hasMap: true }
  }
  if (seen >= (run.fromArrange ? 0 : DRAW_MS) + ARRANGE_MS) {
    if (run.outcome === 'arrange-failed') {
      return { ...next, run: null, failure: { code: 'ai_timeout', problems: [] } }
    }
    next = { ...next, hasSyllabus: true, run: null }
  }
  return next
}

function advanceConfirm(course: SimCourse, ms: number): SimCourse {
  if (!course.confirm) return course
  const confirm = { ...course.confirm, elapsed: course.confirm.elapsed + ms }
  if (confirm.outcome === 'busy') {
    return confirm.elapsed >= LOCK_WAIT_MS
      ? { ...course, confirm: null, confirmError: 'resource_busy' }
      : { ...course, confirm }
  }
  return confirm.elapsed >= CONFIRM_MS
    ? { ...course, confirm: null, confirmed: true }
    : { ...course, confirm }
}

// 过了 ms 毫秒之后的样子。
export function advance(state: SimState, ms: number): SimState {
  const next = advanceTurn(state, ms)
  return next.course
    ? { ...next, course: advanceConfirm(advanceRun(next.course, ms), ms) }
    : next
}

// 一直往前走，到 stop 说可以了为止；没有事情在进行了也停。
export function advanceUntil(state: SimState, stop: (state: SimState) => boolean): SimState {
  let next = state
  while (!stop(next) && !isIdle(next)) {
    next = advance(next, 250)
  }
  return next
}

// 走到没有事情在进行为止。
export function settle(state: SimState): SimState {
  return advanceUntil(state, isIdle)
}
