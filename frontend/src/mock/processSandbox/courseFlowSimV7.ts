import type {
  CourseBuildChapter,
  CourseBuildError,
  CourseBuildScheduledLesson,
  CourseBuildState,
  CourseBuildStep,
} from '@/features/conversation/process/courseBuildTypes'
import {
  CHAPTERS,
  closingText,
  confirmByWordsTurn,
  COURSE_NAME,
  decidedTurn,
  decideInQuestionnaireTurn,
  decisionQuestions,
  DRAW_PROBLEMS,
  eventNotice,
  executedText,
  firstTurn,
  handoverTurn,
  intentOf,
  KNOWLEDGE_POINTS,
  MAX_REVISIONS,
  outlineTurn,
  plainTurn,
  progressTurn,
  questionTurn,
  readDecision,
  reviseStartedTurn,
  REVISED_CHAPTERS,
  REVISED_KNOWLEDGE_POINTS,
  REVISION_STARTED_TEXT,
  revisionsUsedUpTurn,
  scheduledLessons,
  typedTurn,
} from './courseFlowSampleV7'

// [sandbox] 建课流程演示（V7）的「假后端」：不发请求，照后端现在的规则把一段课程对话演出来。
// V3 到 V5 用的是 courseFlowSim.ts（后端 12 月 3 日上午的规则），V6 用的是 courseFlowSimV6.ts
// （当天晚上的规则）；这里是那之后又修了两处的那一版。
//
// 和 V6 不同的两处：
// - 修改一旦开始，这一轮一定写下。AI 之后出错或者一个字没说，说的是程序准备的那一句，
//   以结束收场。V6 里这样的一轮什么都不写，问卷还显示开着，课程却已经在修改。
// - 后台有东西在跑时开始的一轮，结束之前重新读一次建课状态。后台正好在这一轮中途停下来
//   （介绍和问卷写在了这一轮中间，那份问卷于是关闭）的话，程序在这一轮末尾把问卷补发出去。
//   V6 里这时没有问卷可交，要用户再说一句话才有。
//
// 和 V6 一样的：
// - 后台一次运行（生成或修改）结束时，自己往对话里写两条消息：一条给模型看的系统通知
//   （role 是 system，页面不显示），一条 AI 的话，带着一份内容固定的问卷。它们和「运行结束」
//   是同一刻写下的。这两条不是一个字一个字出来的。
// - 内容写好之后、这两条消息写下之前，建课状态是 review 配 running。
// - 没有确认和重试的接口。用户在问卷里点「确认，就按这一版」「再试一次」「不改了，用上一版」，
//   交卷的请求一到，程序在这一轮开始之前就照做；这样的一轮一定会写下，AI 出错也以结束收场。
// - 确认时日程被占用：交卷的请求被拒绝，什么都没写，问卷还开着，可以再交。
// - 修改：用户在过目问卷的「其他」里写，或者直接打字。AI 认为是修改意见才开始，开始时没有事件。
//   最多改 5 次，没有改动的那一次不算。
// - 后台任务死掉：页面一直看到在进行。租约到期后，查建课状态的那一次请求认领补收尾，
//   补完才显示失败，重试问卷已经在对话里。
// - 问卷只有在它是最后一条消息时才开着；后面有了别的消息，没交的就关闭。
// - 一轮回答是思考、正文、卡片这几种事件，工具调用本身没有事件；有过输出的一轮结束时才写下，
//   首字前失败什么都不写；页面隔一会儿查一次建课状态，变化要到下一次查询才看得到。
//
// 没演的一种：后台写那两条消息的事务正在提交、这一轮恰好在那一瞬间读状态，读到的仍是
// 在进行，问卷还是会一出现就关闭。后端说这个窗口很窄，这次没有堵。
//
// 全是纯函数。时间以毫秒计，都是压短了的：真实的后台生成要一两分钟，这里只要几秒。

// ---------- 对话 ----------

export interface SimQuestion {
  id: string
  title: string
  options: string[]
  multiple: boolean
}

// 课程自己发的三种问卷：过目、生成失败后的重试、修改失败。
export type DecisionKind = 'review' | 'retry' | 'revise_failed'

// 后台一次运行的结局，记在系统通知上。
export type CourseEvent = 'ready' | 'revised' | 'unchanged' | 'failed' | 'revise_failed'

// 消息上带的卡片。问卷的状态不存在卡片里，由 questionnaireStatus 推出来；
// 课程自己发的问卷和通用问卷在这里长得一样，页面分不出来。
export type SimTool =
  | { type: 'questionnaire'; questionnaireId: string; questions: SimQuestion[] }
  | {
      type: 'questionnaire_answer'
      questionnaireId: string
      questions: SimQuestion[]
      answers: Record<string, string[]>
    }
  | { type: 'course_build'; courseId: string }
  | { type: 'course_event'; courseId: string; event: CourseEvent }

export interface SimMessage {
  id: string
  role: 'system' | 'user' | 'assistant'
  content: string
  reasoningText: string | null
  tool: SimTool | null
  // 这条消息的时间，对话按它排。用户的消息是发出的那一刻，AI 的消息是这一轮结束的那一刻，
  // 后台写的两条是写下的那一刻。
  at: number
}

// 一轮回答里的一段。wait 是后端在干活但不发事件的时候；act 是后端做的一件没有事件的事：
// start-revision 是 AI 开始修改，recheck 是程序重新读建课状态、该补发问卷就补发。
// tool 上的 decision 记的是这份问卷是课程自己发的哪一种（页面拿不到）。
export type TurnSegment =
  | { kind: 'wait'; ms: number }
  | { kind: 'reasoning'; ms: number; text: string }
  | { kind: 'delta'; ms: number; text: string }
  | { kind: 'tool'; tool: SimTool; decision?: DecisionKind }
  | { kind: 'act'; action: 'start-revision' | 'recheck' }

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
  // 用户这一轮自己写的那句话（打的字，或问卷的「其他」里写的）：修改只能用它开始。
  words: string | null
  // 已经生效的 act 有几个。
  acted: number
  // 这一轮开始之前程序已经照用户的选择做了：AI 一句话没说时用这一句，而且这一轮一定写下。
  executedText: string | null
  // 交卷的请求被拒绝的原因：这一轮根本没有开始，什么都不写。
  rejection: string | null
}

// 一轮回答进行到这一刻，页面已经收到的东西。
export interface TurnProgress {
  reasoningText: string
  content: string
  tool: SimTool | null
  decision: DecisionKind | null
  acts: number
  ended: 'done' | 'error' | null
}

// ---------- 课程 ----------

export type BuildOutcome = 'ok' | 'draw-failed' | 'arrange-failed' | 'dead'
export type ReviseOutcome = 'revised' | 'unchanged' | 'failed'

interface SimRevision {
  // 用户的原话。
  words: string
  // null 是还没处理完；dropped 是修改失败之后用户选了不改了。
  outcome: 'revised' | 'unchanged' | 'dropped' | null
}

interface SimRun {
  failAt: 'draw_map' | 'arrange_syllabus' | 'revise' | null
  // 任务死了：什么都不再做，一直显示在进行。
  dead: boolean
  // 修改的这一次什么都没改。
  unchanged: boolean
  // 现在这一段已经过了多久。
  elapsed: number
  // 不是 null：这一步有了结局，正在写收尾的那两条消息。
  closing: { event: CourseEvent; failure: CourseBuildError | null } | null
}

export interface SimCourse {
  id: string
  hasPlan: boolean
  hasMap: boolean
  hasSyllabus: boolean
  confirmed: boolean
  deleted: boolean
  // 内容是不是改过的那一版。
  revised: boolean
  revisions: SimRevision[]
  // 修改这一步跑过几次（重试也算）。
  reviseRuns: number
  run: SimRun | null
  failure: CourseBuildError | null
}

export interface SimSettings {
  // 首页选的排期：有没有排期计划。
  hasPlan: boolean
  // 交接后第一次生成会怎么收场；之后重试的那一次总是顺利的。
  buildOutcome: BuildOutcome
  // 第一次修改会怎么收场；之后的每一次都改成。
  reviseOutcome: ReviseOutcome
  // 第一次确认时日程正被占用。
  confirmBusy: boolean
}

export interface SimState {
  settings: SimSettings
  // 从对话开始到现在过了多久。
  clock: number
  // 已经写下的消息，从早到晚。
  messages: SimMessage[]
  turn: SimTurn | null
  // 上一轮出错或被拒绝留下的提示。retryText 是可以一键重发的话。
  error: { code: string; retryText: string | null } | null
  // 首字前失败或停止时，要还给输入框的话。页面取走之后清掉。
  restoredText: string | null
  course: SimCourse | null
  // 哪几份问卷是课程自己发的、是哪一种。后端记在不对外的工具记录里，页面拿不到。
  decisionKinds: Record<string, DecisionKind>
  serial: number
}

// 页面多久查一次建课状态。
export const POLL_MS = 500
// 画知识地图、排课、按意见修改各要多久，写收尾的两条消息要多久。
export const DRAW_MS = 3000
export const ARRANGE_MS = 2500
export const REVISE_MS = 3000
export const CLOSING_MS = 1500
// 任务死掉之后，多久才有查询去认领补收尾。
export const LEASE_MS = 5000
// 确认时日程被占用，交卷的请求等多久才被拒绝。
const BUSY_WAIT_MS = 1200

const QUESTIONNAIRE_FALLBACK = '请先回答下面几个问题。'
const COURSE_FALLBACK = '课程开始生成了，进度看下面的课程卡片。'

export function createSim(settings: Partial<SimSettings> = {}): SimState {
  return {
    settings: {
      hasPlan: true,
      buildOutcome: 'ok',
      reviseOutcome: 'revised',
      confirmBusy: false,
      ...settings,
    },
    clock: 0,
    messages: [],
    turn: null,
    error: null,
    restoredText: null,
    course: null,
    decisionKinds: {},
    serial: 0,
  }
}

// ---------- 读状态 ----------

export function turnProgress(turn: SimTurn): TurnProgress {
  const progress: TurnProgress = {
    reasoningText: '',
    content: '',
    tool: null,
    decision: null,
    acts: 0,
    ended: null,
  }
  let cursor = 0

  for (const segment of turn.segments) {
    if (turn.rejection !== null) {
      // 请求被拒绝：等了一会儿，然后什么都没有。
      if (segment.kind === 'wait' && turn.elapsed >= segment.ms) progress.ended = 'error'
      return progress
    }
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
      progress.decision = segment.decision ?? null
      continue
    }
    if (segment.kind === 'act') {
      progress.acts += 1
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

// 已经写下的消息里，排在正在进行的这一轮之前的有几条。后台可能在这一轮中途写下它的两条消息：
// 它们比用户这一条晚，排在它后面、这一轮 AI 的回答前面。
export function messagesBeforeTurn(state: SimState): number {
  const turn = state.turn
  if (!turn) return state.messages.length
  const index = state.messages.findIndex((message) => message.at > turn.user.at)
  return index === -1 ? state.messages.length : index
}

// 第 index 条消息上那份问卷的状态。它后面的消息都算，系统通知也算。正在进行的一轮
// 也算：这一轮写下之后，AI 的回答一定排在它后面。这一轮首字前失败的话什么都没写，
// 问卷又是开着的。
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
  return state.turn || index < state.messages.length - 1 ? 'closed' : 'open'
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

function pendingRevision(course: SimCourse): SimRevision | null {
  const last = course.revisions.at(-1)
  return last && last.outcome === null ? last : null
}

export function revisionsDone(course: SimCourse): number {
  return course.revisions.filter((revision) => revision.outcome === 'revised').length
}

// 步骤不存，从课程里有什么推出来：第一件还没做完的事。
function stepOf(course: SimCourse): CourseBuildStep {
  if (!course.hasMap) return 'draw_map'
  if (!course.hasSyllabus) return 'arrange_syllabus'
  if (pendingRevision(course)) return 'revise'
  return course.confirmed ? 'done' : 'review'
}

// 建课状态；null 是课程被删除了。
export function buildView(course: SimCourse): CourseBuildState | null {
  if (course.deleted) return null
  const step = stepOf(course)
  if (step === 'done') return { step, status: 'done', error: null }
  // 有东西在跑：生成、修改，或者正在写收尾。任务死了也还显示在跑。
  if (course.run) return { step, status: 'running', error: null }
  if (step === 'review') return { step, status: 'waiting_user', error: null }
  return { step, status: 'failed', error: course.failure ?? { code: 'not_started', problems: [] } }
}

// 课程卡片这一刻读得到的内容：每样东西写入之后才有。修改中读到的还是上一版。
export function courseContent(course: SimCourse): {
  name: string | null
  knowledgePoints: string[]
  chapters: CourseBuildChapter[]
  scheduledLessons: CourseBuildScheduledLesson[]
} {
  return {
    name: course.hasSyllabus ? COURSE_NAME : null,
    knowledgePoints: !course.hasMap
      ? []
      : course.revised
        ? REVISED_KNOWLEDGE_POINTS
        : KNOWLEDGE_POINTS,
    chapters: !course.hasSyllabus ? [] : course.revised ? REVISED_CHAPTERS : CHAPTERS,
    scheduledLessons: course.confirmed && course.hasPlan ? scheduledLessons(course.revised) : [],
  }
}

// 没有正在进行的事了：没有一轮回答在跑，后台也没有东西在跑。
export function isIdle(state: SimState): boolean {
  return state.turn === null && !state.course?.run
}

// ---------- 后台的一次运行 ----------

function startBuildRun(course: SimCourse, outcome: BuildOutcome): SimCourse {
  return {
    ...course,
    failure: null,
    run: {
      failAt:
        outcome === 'draw-failed'
          ? 'draw_map'
          : outcome === 'arrange-failed'
            ? 'arrange_syllabus'
            : null,
      dead: outcome === 'dead',
      unchanged: false,
      elapsed: 0,
      closing: null,
    },
  }
}

function startReviseRun(course: SimCourse, settings: SimSettings): SimCourse {
  const outcome: ReviseOutcome = course.reviseRuns === 0 ? settings.reviseOutcome : 'revised'
  return {
    ...course,
    failure: null,
    reviseRuns: course.reviseRuns + 1,
    run: {
      failAt: outcome === 'failed' ? 'revise' : null,
      dead: false,
      unchanged: outcome === 'unchanged',
      elapsed: 0,
      closing: null,
    },
  }
}

function decisionCard(kind: DecisionKind, questionnaireId: string): SimTool {
  return { type: 'questionnaire', questionnaireId, questions: decisionQuestions(kind) }
}

// 收尾：系统通知和 AI 的话一起写下，运行在同一刻结束。
function writeClosing(state: SimState): SimState {
  const course = state.course
  const closing = course?.run?.closing
  if (!course || !closing) return state

  const kind: DecisionKind =
    closing.event === 'failed'
      ? 'retry'
      : closing.event === 'revise_failed'
        ? 'revise_failed'
        : 'review'
  const serial = state.serial + 1
  const questionnaireId = `questionnaire-${serial}`
  const failedStep = stepOf(course) === 'arrange_syllabus' ? 'arrange_syllabus' : 'draw_map'

  return {
    ...state,
    serial,
    course: { ...course, run: null, failure: closing.failure },
    decisionKinds: { ...state.decisionKinds, [questionnaireId]: kind },
    messages: [
      ...state.messages,
      {
        id: `message-${serial}-system`,
        role: 'system',
        content: eventNotice(closing.event),
        reasoningText: null,
        tool: { type: 'course_event', courseId: course.id, event: closing.event },
        at: state.clock,
      },
      {
        id: `message-${serial}-assistant`,
        role: 'assistant',
        content: closingText(closing.event, { failedStep, revised: course.revised }),
        reasoningText: null,
        tool: decisionCard(kind, questionnaireId),
        at: state.clock,
      },
    ],
  }
}

function advanceRun(state: SimState, ms: number): SimState {
  const course = state.course
  if (!course?.run) return state

  const run = { ...course.run, elapsed: course.run.elapsed + ms }
  // 页面查到的是上一次查询时的样子。
  const seen = Math.floor(run.elapsed / POLL_MS) * POLL_MS
  const keep = (patch: Partial<SimCourse> = {}, next: SimRun = run): SimState => ({
    ...state,
    course: { ...course, ...patch, run: next },
  })
  const close = (
    event: CourseEvent,
    failure: CourseBuildError | null,
    patch: Partial<SimCourse> = {}
  ) => keep(patch, { ...run, elapsed: 0, closing: { event, failure } })

  if (run.closing) {
    return seen >= CLOSING_MS ? writeClosing(keep()) : keep()
  }

  const step = stepOf(course)
  if (run.dead) {
    // 租约到期之后，查建课状态的那一次请求认领补收尾；这之前页面一直看到在进行。
    if (seen < LEASE_MS) return keep()
    return close(step === 'revise' ? 'revise_failed' : 'failed', { code: 'stalled', problems: [] })
  }
  if (step === 'draw_map') {
    if (seen < DRAW_MS) return keep()
    if (run.failAt === 'draw_map') {
      return close('failed', { code: 'ai_output_rejected', problems: DRAW_PROBLEMS })
    }
    return keep({ hasMap: true }, { ...run, elapsed: 0 })
  }
  if (step === 'arrange_syllabus') {
    if (seen < ARRANGE_MS) return keep()
    if (run.failAt === 'arrange_syllabus') {
      return close('failed', { code: 'ai_timeout', problems: [] })
    }
    return close('ready', null, { hasSyllabus: true })
  }
  if (step === 'revise') {
    if (seen < REVISE_MS) return keep()
    if (run.failAt === 'revise') {
      // 改到一半失败：旧版本还在，意见也还在。
      return close('revise_failed', { code: 'ai_timeout', problems: [] })
    }
    const outcome = run.unchanged ? 'unchanged' : 'revised'
    return close(outcome, null, {
      // 示例里只有两版内容：改一次换到另一版。
      revised: outcome === 'revised' ? !course.revised : course.revised,
      revisions: [...course.revisions.slice(0, -1), { ...course.revisions.at(-1)!, outcome }],
    })
  }
  return keep()
}

// ---------- 用户的动作 ----------

type ConversationStage = 'asking' | 'building' | 'review' | 'failed' | 'confirmed' | 'deleted'

function stageOf(state: SimState): ConversationStage {
  if (!state.course) return 'asking'
  const build = buildView(state.course)
  if (build === null) return 'deleted'
  if (build.status === 'done') return 'confirmed'
  if (build.status === 'running') return 'building'
  return build.status === 'failed' ? 'failed' : 'review'
}

// 生成或修改失败之后该问的是哪一份问卷。
function failedKind(course: SimCourse): DecisionKind {
  return stepOf(course) === 'revise' ? 'revise_failed' : 'retry'
}

// 过目时用户自己写了一句话（打的字，或问卷的「其他」里写的）：AI 怎么接。
function reviewWordsTurn(course: SimCourse, words: string, questionnaireId: string): TurnSegment[] {
  const intent = intentOf(words)
  if (intent === 'question') return questionTurn(questionnaireId)
  if (intent === 'confirm') return confirmByWordsTurn(questionnaireId)
  return revisionsDone(course) >= MAX_REVISIONS
    ? revisionsUsedUpTurn(questionnaireId)
    : reviseStartedTurn()
}

// 用户自己写了一句话（打的字，或课程自己发的问卷的「其他」里写的），这一轮 AI 会做什么，
// 看对话现在到了哪。两种来处走的是同一条路。
function wordsScript(state: SimState, text: string, serial: number): TurnSegment[] {
  const questionnaireId = `questionnaire-${serial}`
  const { course } = state
  const build = course ? buildView(course) : null
  switch (stageOf(state)) {
    case 'asking':
      return state.messages.some((message) => message.tool?.type === 'questionnaire')
        ? typedTurn(questionnaireId)
        : firstTurn(questionnaireId)
    case 'building':
      return progressTurn(build!)
    case 'review':
      return reviewWordsTurn(course!, text, questionnaireId)
    case 'failed':
      return decideInQuestionnaireTurn(failedKind(course!), questionnaireId)
    case 'confirmed':
      return outlineTurn()
    case 'deleted':
      return plainTurn()
  }
}

// 程序已经替用户做了事（照他在问卷里的选择做了，或者修改已经开始）的那一轮，AI 出错也
// 不以出错收场：首字前出错，说的是程序替它准备的那一句；首字后出错，留下说到一半的话。
// 程序在结束前该做的事（重新读建课状态、补发问卷）照做。segments 是这一轮还没走到的部分。
function unfailing(
  segments: TurnSegment[],
  failure: TurnFailure | null,
  text: string
): TurnSegment[] {
  if (failure === null) return segments
  const cards = segments.filter((segment) => segment.kind === 'tool')
  if (failure === 'before-output') {
    const lead = segments.findIndex((segment) => segment.kind !== 'wait')
    return [
      ...segments.slice(0, lead === -1 ? segments.length : lead),
      ...segments.filter((segment) => segment.kind === 'act'),
      ...cards,
      // 准备好的那一句是整句发出来的。
      { kind: 'delta', ms: 1, text },
    ]
  }
  return [
    ...segments
      .filter((segment) => segment.kind !== 'tool')
      .map((segment) =>
        segment.kind === 'delta'
          ? { ...segment, ms: segment.ms / 2, text: segment.text.slice(0, segment.text.length / 2) }
          : segment
      ),
    ...cards,
  ]
}

function startTurn(
  state: SimState,
  user: Pick<SimMessage, 'content' | 'tool'>,
  turn: Pick<SimTurn, 'segments' | 'failure' | 'typed' | 'words'> &
    Partial<Pick<SimTurn, 'executedText' | 'rejection'>>
): SimState {
  const serial = state.serial + 1
  return {
    ...state,
    serial,
    error: null,
    restoredText: null,
    turn: {
      user: {
        id: `message-${serial}-user`,
        role: 'user',
        reasoningText: null,
        at: state.clock,
        ...user,
      },
      assistantId: `message-${serial}-assistant`,
      elapsed: 0,
      acted: 0,
      executedText: null,
      rejection: null,
      ...turn,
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
  return startTurn(
    state,
    { content: text, tool: null },
    { segments: wordsScript(state, text, state.serial + 1), failure, typed: text, words: text }
  )
}

// 用户交了开着的那份问卷。answers 按题目编号，没答的题是空数组。
// 课程自己发的问卷，固定的选项由程序在这一轮开始之前照做。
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
  const user: Pick<SimMessage, 'content' | 'tool'> = {
    content: ['【问卷回答】', ...lines].join('\n'),
    tool: {
      type: 'questionnaire_answer',
      questionnaireId: card.questionnaireId,
      questions: card.questions,
      answers,
    },
  }
  const serial = state.serial + 1
  const questionnaireId = `questionnaire-${serial}`
  const kind = state.decisionKinds[card.questionnaireId]
  const { course } = state

  // 问需求时的问卷：交了就交接。
  if (!kind || !course) {
    return startTurn(state, user, {
      segments: handoverTurn(`course-${serial}`),
      failure,
      typed: null,
      words: null,
    })
  }

  const picked = (answers[card.questions[0].id] ?? [])[0]?.trim() ?? ''
  const choice = readDecision(kind, picked)

  if (choice === 'own_words') {
    // 自己写的字程序不直接照做，交给 AI 判断，和打字走同一条路。
    return startTurn(state, user, {
      segments: wordsScript(state, picked, serial),
      failure,
      typed: null,
      words: picked,
    })
  }

  const decided = (next: SimCourse, executed: boolean): SimState => {
    const segments = decidedTurn(choice, {
      hasPlan: next.hasPlan,
      kind,
      lessons: scheduledLessons(next.revised).length,
      questionnaireId,
    })
    const text = executedText(choice, kind, next.hasPlan)
    return startTurn(
      { ...state, course: next },
      user,
      executed
        ? {
            segments: unfailing(segments, failure, text),
            failure: null,
            typed: null,
            words: null,
            executedText: text,
          }
        : { segments, failure, typed: null, words: null }
    )
  }

  // 先不确认、先不试了：什么都不做。
  if (choice === 'hold') {
    return decided(course, false)
  }

  if (choice === 'confirm') {
    if (state.settings.confirmBusy) {
      // 日程正被占用：等了一会儿，请求被拒绝，这一轮根本没有开始。
      // 什么都没写，问卷还开着，可以再交。
      return startTurn(
        { ...state, settings: { ...state.settings, confirmBusy: false } },
        user,
        {
          segments: [{ kind: 'wait', ms: BUSY_WAIT_MS }],
          failure: null,
          typed: null,
          words: null,
          rejection: 'resource_busy',
        }
      )
    }
    return decided({ ...course, confirmed: true }, true)
  }
  if (choice === 'retry') {
    // 再试一次：从失败的那一步重新开始；修改的重试用的还是那条意见。
    return decided(
      kind === 'revise_failed' ? startReviseRun(course, state.settings) : startBuildRun(course, 'ok'),
      true
    )
  }
  // 不改了，用上一版：那条意见作废，回到过目。
  return decided(
    {
      ...course,
      failure: null,
      revisions: [
        ...course.revisions.slice(0, -1),
        { ...course.revisions.at(-1)!, outcome: 'dropped' },
      ],
    },
    true
  )
}

// 这一轮到此为止。有过输出、或者程序已经替用户做了事，就把两条消息写下；
// 否则当这一轮没发生过，话还给输入框。
function finishTurn(state: SimState, progress: TurnProgress, errorCode: string | null): SimState {
  const turn = state.turn
  if (!turn) return state

  if (!hasOutput(progress) && turn.executedText === null) {
    return {
      ...state,
      turn: null,
      error: errorCode ? { code: errorCode, retryText: null } : null,
      restoredText: turn.typed,
    }
  }

  const tool = progress.tool
  // 只有卡片、没有正文时，后端补一句固定的话。
  const fallback = tool?.type === 'course_build' ? COURSE_FALLBACK : QUESTIONNAIRE_FALLBACK
  const split = messagesBeforeTurn(state)
  return {
    ...state,
    turn: null,
    messages: [
      ...state.messages.slice(0, split),
      turn.user,
      ...state.messages.slice(split),
      {
        id: turn.assistantId,
        role: 'assistant',
        content: progress.content || turn.executedText || fallback,
        reasoningText: progress.reasoningText || null,
        tool,
        at: state.clock,
      },
    ],
    decisionKinds:
      tool?.type === 'questionnaire' && progress.decision
        ? { ...state.decisionKinds, [tool.questionnaireId]: progress.decision }
        : state.decisionKinds,
    error: errorCode ? { code: errorCode, retryText: turn.typed } : null,
  }
}

// 用户点了停止。
export function stopTurn(state: SimState): SimState {
  return state.turn ? finishTurn(state, turnProgress(state.turn), null) : state
}

// 课程在别处被删除了。
export function deleteCourse(state: SimState): SimState {
  const { course } = state
  if (!course) return state
  return { ...state, course: { ...course, deleted: true, run: null } }
}

// ---------- 时间往前走 ----------

// 课程停在等用户拿主意的地方时，该问的是哪一份问卷；后台还在跑、已确认、已删除时是 null。
function owedDecision(course: SimCourse): DecisionKind | null {
  const build = buildView(course)
  if (build?.status === 'waiting_user') return 'review'
  return build?.status === 'failed' ? failedKind(course) : null
}

function advanceTurn(state: SimState, ms: number): SimState {
  if (!state.turn) return state
  let turn = { ...state.turn, elapsed: state.turn.elapsed + ms }
  let progress = turnProgress(turn)
  let course = state.course
  let serial = state.serial

  // 课程卡片一出现，课程就已经建好，后台从这一刻开始生成。
  if (progress.tool?.type === 'course_build' && !course) {
    course = startBuildRun(
      {
        id: progress.tool.courseId,
        hasPlan: state.settings.hasPlan,
        hasMap: false,
        hasSyllabus: false,
        confirmed: false,
        deleted: false,
        revised: false,
        revisions: [],
        reviseRuns: 0,
        run: null,
        failure: null,
      },
      state.settings.buildOutcome
    )
  }
  // 后端做的那些没有事件的事，按先后一件一件做。做完之后这一轮剩下的部分可能变了。
  while (progress.acts > turn.acted && course) {
    const index = turn.segments.flatMap((segment, at) => (segment.kind === 'act' ? [at] : []))[
      turn.acted
    ]
    const act = turn.segments[index]
    if (act.kind !== 'act') break

    if (act.action === 'start-revision') {
      // 开始修改：记下用户的原话，后台起一次新的运行。从这一刻起这一轮一定写下，
      // AI 之后出错也以结束收场。
      course = startReviseRun(
        { ...course, revisions: [...course.revisions, { words: turn.words ?? '', outcome: null }] },
        state.settings
      )
      turn = {
        ...turn,
        executedText: REVISION_STARTED_TEXT,
        failure: null,
        segments: [
          ...turn.segments.slice(0, index + 1),
          ...unfailing(turn.segments.slice(index + 1), turn.failure, REVISION_STARTED_TEXT),
        ],
      }
    } else {
      // 重新读建课状态：后台在这一轮中途停下来了，就把问卷补发出去。
      const kind = owedDecision(course)
      if (kind) {
        serial += 1
        turn = {
          ...turn,
          segments: [
            ...turn.segments,
            { kind: 'tool', tool: decisionCard(kind, `questionnaire-${serial}`), decision: kind },
          ],
        }
      }
    }
    turn = { ...turn, acted: turn.acted + 1 }
    progress = turnProgress(turn)
  }

  const next: SimState = { ...state, turn, course, serial }
  if (progress.ended === null) return next
  return finishTurn(
    next,
    progress,
    progress.ended === 'error' ? (turn.rejection ?? 'ai_timeout') : null
  )
}

// 过了 ms 毫秒之后的样子。
export function advance(state: SimState, ms: number): SimState {
  return advanceRun(advanceTurn({ ...state, clock: state.clock + ms }, ms), ms)
}

// 一直往前走，到 stop 说可以了为止；没有事情在进行了也停。
export function advanceUntil(state: SimState, stop: (state: SimState) => boolean): SimState {
  let next = state
  while (!stop(next) && !isIdle(next)) {
    next = advance(next, 100)
  }
  return next
}

// 走到没有事情在进行为止。
export function settle(state: SimState): SimState {
  return advanceUntil(state, isIdle)
}
