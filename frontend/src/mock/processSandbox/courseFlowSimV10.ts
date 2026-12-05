import type {
  CourseBuildChapter,
  CourseBuildError,
  CourseBuildRun,
  CourseBuildRunKind,
  CourseBuildRunResult,
  CourseBuildScheduledLesson,
  CourseBuildStep,
  CourseBuildView,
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
  REVISED_CHAPTERS,
  REVISED_KNOWLEDGE_POINTS,
  reviseStartedTurn,
  REVISION_STARTED_TEXT,
  revisionChanges,
  revisionsUsedUpTurn,
  scheduledLessons,
  typedTurn,
  UNCHANGED_UNMET,
  unmetOfWords,
} from './courseFlowSampleV10'

// [sandbox] 建课流程演示（V10）的「假后端」：照后端现在的规则（含 runs.py 和三处课程卡片）
// 把一段课程对话演出来，全是纯函数，不发请求。
//
// 和 V7 的模拟器相比，跟着后端改了这几处：
// - 三种轮次都带课程卡片（course_build，含 courseId、runId、kind）：交接（build）、
//   revise_course 成功（revise）、问卷里选了「再试一次」（retry，在模型说话之前先发出）。
// - 建课状态（buildView）带 runId、kind、runs；每张课程卡片通过 runId 对应自己那一次运行
//   （cardRun，对应 GET messages 附在卡片上的 run；课程已删除时是 null）。
// - 一次运行的结果（running / succeeded / unchanged / failed / abandoned）照后端 runs.py 推导：
//   最新一次运行实时看建课状态，开始下一次运行时把上一次落定；选「不改了，用上一版」时把最后那次
//   失败的修改标成 abandoned。
// - 带课程卡片的轮次一旦卡片发出（交接除外：交接看有没有输出；修改成功和再试一次总是写下），
//   模型出错也以 done 收场，事件先后是 tool、delta（保底的一句）、done，不会再带问卷。

// ---------- 对话 ----------

export interface SimQuestion {
  id: string
  title: string
  options: string[]
  multiple: boolean
}

export type DecisionKind = 'review' | 'retry' | 'revise_failed'

export type CourseEvent = 'ready' | 'revised' | 'unchanged' | 'failed' | 'revise_failed'

export type SimTool =
  | { type: 'questionnaire'; questionnaireId: string; questions: SimQuestion[] }
  | {
      type: 'questionnaire_answer'
      questionnaireId: string
      questions: SimQuestion[]
      answers: Record<string, string[]>
    }
  | { type: 'course_build'; courseId: string; runId: string; kind: CourseBuildRunKind }
  | { type: 'course_event'; courseId: string; event: CourseEvent }

export interface SimMessage {
  id: string
  role: 'system' | 'user' | 'assistant'
  content: string
  reasoningText: string | null
  tool: SimTool | null
  at: number
}

export type TurnSegment =
  | { kind: 'wait'; ms: number }
  | { kind: 'reasoning'; ms: number; text: string }
  | { kind: 'delta'; ms: number; text: string }
  | { kind: 'tool'; tool: SimTool; decision?: DecisionKind }
  | { kind: 'act'; action: 'start-revision' | 'recheck' }

export type TurnFailure = 'before-output' | 'after-output'

interface SimTurn {
  user: SimMessage
  assistantId: string
  segments: TurnSegment[]
  elapsed: number
  failure: TurnFailure | null
  typed: string | null
  words: string | null
  acted: number
  executedText: string | null
  leadingCard: SimTool | null
  rejection: string | null
}

export interface TurnProgress {
  reasoningText: string
  content: string
  tool: SimTool | null
  decision: DecisionKind | null
  acts: number
  ended: 'done' | 'error' | null
}

// ---------- 课程与每次运行 ----------

export type BuildOutcome = 'ok' | 'draw-failed' | 'arrange-failed' | 'dead'
export type ReviseOutcome = 'revised' | 'unchanged' | 'failed'

interface SimRevisionRecord {
  words: string
  outcome: 'revised' | 'unchanged' | 'dropped' | null
  runId: string | null
  changes: string[]
  unmet: string[]
}

interface SimRunRecord {
  runId: string
  kind: CourseBuildRunKind
  revision: number | null
  result: Exclude<CourseBuildRunResult, 'running'> | null
  failedStep: CourseBuildStep | null
  error: CourseBuildError | null
}

interface SimActiveRun {
  runId: string
  failAt: 'draw_map' | 'arrange_syllabus' | 'revise' | null
  dead: boolean
  unchanged: boolean
  elapsed: number
  closing: { event: CourseEvent; failure: CourseBuildError | null } | null
}

export interface SimCourse {
  id: string
  hasPlan: boolean
  hasMap: boolean
  hasSyllabus: boolean
  confirmed: boolean
  deleted: boolean
  revised: boolean
  revisions: SimRevisionRecord[]
  runs: SimRunRecord[]
  reviseRuns: number
  run: SimActiveRun | null
  failure: CourseBuildError | null
}

export interface SimSettings {
  hasPlan: boolean
  buildOutcome: BuildOutcome
  reviseOutcome: ReviseOutcome
  confirmBusy: boolean
}

export interface SimState {
  settings: SimSettings
  clock: number
  messages: SimMessage[]
  turn: SimTurn | null
  error: { code: string; retryText: string | null } | null
  restoredText: string | null
  course: SimCourse | null
  decisionKinds: Record<string, DecisionKind>
  serial: number
}

export const POLL_MS = 400
export const DRAW_MS = 1600
export const ARRANGE_MS = 1600
export const REVISE_MS = 2000
export const CLOSING_MS = 1200
export const LEASE_MS = 4000
const BUSY_WAIT_MS = 900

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

export function messagesBeforeTurn(state: SimState): number {
  const turn = state.turn
  if (!turn) return state.messages.length
  const index = state.messages.findIndex((message) => message.at > turn.user.at)
  return index === -1 ? state.messages.length : index
}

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

export function openQuestionnaire(
  state: SimState
): Extract<SimTool, { type: 'questionnaire' }> | null {
  const index = state.messages.length - 1
  const card = state.messages[index]?.tool
  return card?.type === 'questionnaire' && questionnaireStatus(state, index) === 'open'
    ? card
    : null
}

function pendingRevision(course: SimCourse): SimRevisionRecord | null {
  const last = course.revisions.at(-1)
  return last && last.outcome === null ? last : null
}

export function revisionsDone(course: SimCourse): number {
  return course.revisions.filter((revision) => revision.outcome === 'revised').length
}

function stepOf(course: SimCourse): CourseBuildStep {
  if (!course.hasMap) return 'draw_map'
  if (!course.hasSyllabus) return 'arrange_syllabus'
  if (pendingRevision(course)) return 'revise'
  return course.confirmed ? 'done' : 'review'
}

function standing(course: SimCourse): {
  step: CourseBuildStep
  status: CourseBuildView['status']
  error: CourseBuildError | null
} {
  const step = stepOf(course)
  if (step === 'done') return { step, status: 'done', error: null }
  if (course.run) return { step, status: 'running', error: null }
  if (step === 'review') return { step, status: 'waiting_user', error: null }
  return {
    step,
    status: 'failed',
    error: course.failure ?? { code: 'not_started', problems: [] },
  }
}

function requestOf(
  record: SimRunRecord,
  revisions: SimRevisionRecord[]
): SimRevisionRecord | null {
  if (record.revision === null || record.revision < 0 || record.revision >= revisions.length) {
    return null
  }
  return revisions[record.revision]
}

// 照后端 runs.as_it_stands：最新一次运行实时对齐建课状态。
function asItStands(
  record: SimRunRecord,
  current: {
    step: CourseBuildStep
    status: CourseBuildView['status']
    error: CourseBuildError | null
    revisions: SimRevisionRecord[]
  }
): SimRunRecord {
  if (record.result !== null || current.status === 'running') {
    return record
  }
  if (current.status === 'failed') {
    return {
      ...record,
      result: 'failed',
      failedStep: current.step,
      error: current.error,
    }
  }
  const request = requestOf(record, current.revisions)
  const unchanged =
    request !== null && request.runId === record.runId && request.outcome === 'unchanged'
  return { ...record, result: unchanged ? 'unchanged' : 'succeeded' }
}

function settledRuns(course: SimCourse): SimRunRecord[] {
  if (course.runs.length === 0) return []
  const current = standing(course)
  const last = asItStands(course.runs.at(-1)!, { ...current, revisions: course.revisions })
  return [...course.runs.slice(0, -1), last]
}

function runView(record: SimRunRecord, revisions: SimRevisionRecord[]): CourseBuildRun {
  const request = requestOf(record, revisions)
  let revision: CourseBuildRun['revision'] = null
  if (request !== null) {
    const dealt = request.runId === record.runId
    revision = {
      words: request.words,
      changes: dealt && request.outcome === 'revised' ? request.changes : [],
      unmet: dealt ? request.unmet : [],
    }
  }
  const stopped = record.result === 'failed' || record.result === 'abandoned'
  return {
    runId: record.runId,
    kind: record.kind,
    result: record.result ?? 'running',
    failedStep: stopped ? record.failedStep : null,
    error: stopped ? record.error : null,
    revision,
  }
}

// 建课状态（对应 GET /courses/{id}/build）；课程已删除时返回 null。
export function buildView(course: SimCourse): CourseBuildView | null {
  if (course.deleted) return null
  const current = standing(course)
  const runs = settledRuns(course).map((record) => runView(record, course.revisions))
  const last = runs.at(-1) ?? null
  return {
    ...current,
    runId: last?.runId ?? null,
    kind: last?.kind ?? null,
    runs,
  }
}

// 一张课程卡片对应的运行记录（对应 GET messages 附在卡片上的 run）；课程已删除时是 null。
export function cardRun(state: SimState, runId: string): CourseBuildRun | null {
  const view = state.course ? buildView(state.course) : null
  return view?.runs.find((item) => item.runId === runId) ?? null
}

// 课程库当前的内容（对应 GET syllabus / GET knowledge-map / GET schedule）。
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

// 生成（或重做生成的重试）卡片可展开的知识点和课表：一旦后面的修改成功覆盖了课程库，
// 旧的生成卡片不再把新版课表当成自己当年的产物显示。
export function buildOutputsForRun(
  course: SimCourse,
  runId: string
): { knowledgePoints: string[]; chapters: CourseBuildChapter[] } {
  const view = buildView(course)
  if (!view) return { knowledgePoints: [], chapters: [] }
  const index = view.runs.findIndex((item) => item.runId === runId)
  const overwritten =
    index !== -1 &&
    view.runs.slice(index + 1).some((item) => item.revision !== null && item.result === 'succeeded')
  if (overwritten) return { knowledgePoints: [], chapters: [] }
  const content = courseContent(course)
  return { knowledgePoints: content.knowledgePoints, chapters: content.chapters }
}

export function isIdle(state: SimState): boolean {
  return state.turn === null && !state.course?.run
}

// ---------- 后台的一次运行 ----------

function startBuildRun(course: SimCourse, runId: string, outcome: BuildOutcome): SimCourse {
  return {
    ...course,
    failure: null,
    run: {
      runId,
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

function isUnchangedWords(words: string): boolean {
  return /5\s*个/.test(words) && !/自由落体/.test(words)
}

function startReviseRun(
  course: SimCourse,
  runId: string,
  words: string,
  settings: SimSettings
): SimCourse {
  const outcome: ReviseOutcome =
    course.reviseRuns === 0
      ? settings.reviseOutcome
      : isUnchangedWords(words)
        ? 'unchanged'
        : 'revised'
  return {
    ...course,
    failure: null,
    reviseRuns: course.reviseRuns + 1,
    run: {
      runId,
      failAt: outcome === 'failed' ? 'revise' : null,
      dead: false,
      unchanged: outcome === 'unchanged' || (outcome === 'revised' && isUnchangedWords(words)),
      elapsed: 0,
      closing: null,
    },
  }
}

function decisionCard(kind: DecisionKind, questionnaireId: string): SimTool {
  return { type: 'questionnaire', questionnaireId, questions: decisionQuestions(kind) }
}

function writeClosing(state: SimState): SimState {
  const course = state.course
  const activeRun = course?.run
  const closing = activeRun?.closing
  if (!course || !activeRun || !closing) return state

  const kind: DecisionKind =
    closing.event === 'failed'
      ? 'retry'
      : closing.event === 'revise_failed'
        ? 'revise_failed'
        : 'review'
  const serial = state.serial + 1
  const questionnaireId = `questionnaire-${serial}`
  const failedStep = stepOf(course) === 'arrange_syllabus' ? 'arrange_syllabus' : 'draw_map'
  const lastRevision = course.revisions.at(-1)
  const unmet = lastRevision?.runId === activeRun.runId ? lastRevision.unmet : []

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
        content: closingText(closing.event, { failedStep, revised: course.revised, unmet }),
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
  const seen = Math.floor(run.elapsed / POLL_MS) * POLL_MS
  const keep = (patch: Partial<SimCourse> = {}, next: SimActiveRun = run): SimState => ({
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
      return close('revise_failed', { code: 'ai_timeout', problems: [] })
    }
    const request = course.revisions.at(-1)!
    if (run.unchanged) {
      const unmet = unmetOfWords(request.words)
      const updated: SimRevisionRecord = {
        ...request,
        outcome: 'unchanged',
        runId: run.runId,
        changes: [],
        unmet: unmet.length > 0 ? unmet : UNCHANGED_UNMET,
      }
      return close('unchanged', null, {
        revisions: [...course.revisions.slice(0, -1), updated],
      })
    }
    const toRevised = !course.revised
    const updated: SimRevisionRecord = {
      ...request,
      outcome: 'revised',
      runId: run.runId,
      changes: revisionChanges(toRevised),
      unmet: unmetOfWords(request.words),
    }
    return close('revised', null, {
      revised: toRevised,
      revisions: [...course.revisions.slice(0, -1), updated],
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

function failedKind(course: SimCourse): DecisionKind {
  return stepOf(course) === 'revise' ? 'revise_failed' : 'retry'
}

function reviewWordsTurn(course: SimCourse, words: string, questionnaireId: string): TurnSegment[] {
  const intent = intentOf(words)
  if (intent === 'question') return questionTurn(questionnaireId)
  if (intent === 'confirm') return confirmByWordsTurn(questionnaireId)
  return revisionsDone(course) >= MAX_REVISIONS
    ? revisionsUsedUpTurn(questionnaireId)
    : reviseStartedTurn()
}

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
// 不以出错收场：卡片原样保留；首字前出错补发程序准备的保底句，首字后出错保留说到一半的话。
function unfailing(
  segments: TurnSegment[],
  failure: TurnFailure | null,
  text: string
): TurnSegment[] {
  if (failure === null) return segments
  if (failure === 'before-output') {
    const lead = segments.findIndex((segment) => segment.kind !== 'wait')
    return [
      ...segments.slice(0, lead === -1 ? segments.length : lead),
      ...segments.filter((segment) => segment.kind === 'tool' || segment.kind === 'act'),
      { kind: 'delta', ms: 1, text },
    ]
  }
  return segments.map((segment) =>
    segment.kind === 'delta'
      ? { ...segment, ms: segment.ms / 2, text: segment.text.slice(0, segment.text.length / 2) }
      : segment
  )
}

function startTurn(
  state: SimState,
  user: Pick<SimMessage, 'content' | 'tool'>,
  turn: Pick<SimTurn, 'segments' | 'failure' | 'typed' | 'words'> &
    Partial<Pick<SimTurn, 'executedText' | 'leadingCard' | 'rejection'>>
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
      leadingCard: null,
      rejection: null,
      ...turn,
    },
  }
}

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

export function sendAnswer(
  state: SimState,
  answers: Record<string, string[]>,
  failure: TurnFailure | null = null
): SimState {
  const card = openQuestionnaire(state)
  if (state.turn || !card) return state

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
  const nextSerial = state.serial + 1
  const questionnaireId = `questionnaire-${nextSerial}`
  const kind = state.decisionKinds[card.questionnaireId]
  const { course } = state

  if (!kind || !course) {
    return startTurn(state, user, {
      segments: handoverTurn(`course-${nextSerial}`, `run-${nextSerial}`),
      failure,
      typed: null,
      words: null,
    })
  }

  const picked = (answers[card.questions[0].id] ?? [])[0]?.trim() ?? ''
  const choice = readDecision(kind, picked)

  if (choice === 'own_words') {
    return startTurn(state, user, {
      segments: wordsScript(state, picked, nextSerial),
      failure,
      typed: null,
      words: picked,
    })
  }

  const decided = (
    next: SimCourse,
    executed: boolean,
    leadingCard: SimTool | null = null
  ): SimState => {
    const segments = decidedTurn(choice, {
      hasPlan: next.hasPlan,
      kind,
      leadingCard: leadingCard ?? undefined,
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
            leadingCard,
          }
        : { segments, failure, typed: null, words: null }
    )
  }

  if (choice === 'hold') {
    return decided(course, false)
  }

  if (choice === 'confirm') {
    if (state.settings.confirmBusy) {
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
    const runId = `run-${nextSerial}`
    const settled = settledRuns(course)
    const retryCard: SimTool = {
      type: 'course_build',
      courseId: course.id,
      runId,
      kind: 'retry',
    }
    if (kind === 'revise_failed') {
      const revisionIndex = course.revisions.length - 1
      const words = course.revisions[revisionIndex]?.words ?? ''
      const withRun: SimCourse = {
        ...course,
        runs: [
          ...settled,
          {
            runId,
            kind: 'retry',
            revision: revisionIndex,
            result: null,
            failedStep: null,
            error: null,
          },
        ],
      }
      return decided(startReviseRun(withRun, runId, words, state.settings), true, retryCard)
    }
    const withRun: SimCourse = {
      ...course,
      runs: [
        ...settled,
        { runId, kind: 'retry', revision: null, result: null, failedStep: null, error: null },
      ],
    }
    return decided(startBuildRun(withRun, runId, 'ok'), true, retryCard)
  }

  // 不改了，用上一版：最后那次失败的运行标为 abandoned，修改请求标为 dropped。
  const settled = settledRuns(course)
  const lastRun = settled.at(-1)
  return decided(
    {
      ...course,
      failure: null,
      runs: lastRun ? [...settled.slice(0, -1), { ...lastRun, result: 'abandoned' }] : settled,
      revisions: [
        ...course.revisions.slice(0, -1),
        { ...course.revisions.at(-1)!, outcome: 'dropped', runId: lastRun?.runId ?? null },
      ],
    },
    true
  )
}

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

  const tool = progress.tool ?? turn.leadingCard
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

export function stopTurn(state: SimState): SimState {
  return state.turn ? finishTurn(state, turnProgress(state.turn), null) : state
}

export function deleteCourse(state: SimState): SimState {
  const { course } = state
  if (!course) return state
  return { ...state, course: { ...course, deleted: true, run: null } }
}

// ---------- 时间往前走 ----------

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

  if (progress.tool?.type === 'course_build' && !course) {
    const { courseId, runId } = progress.tool
    course = startBuildRun(
      {
        id: courseId,
        hasPlan: state.settings.hasPlan,
        hasMap: false,
        hasSyllabus: false,
        confirmed: false,
        deleted: false,
        revised: false,
        revisions: [],
        runs: [{ runId, kind: 'build', revision: null, result: null, failedStep: null, error: null }],
        reviseRuns: 0,
        run: null,
        failure: null,
      },
      runId,
      state.settings.buildOutcome
    )
  }

  while (progress.acts > turn.acted && course) {
    const index = turn.segments.flatMap((segment, at) => (segment.kind === 'act' ? [at] : []))[
      turn.acted
    ]
    const act = turn.segments[index]
    if (act.kind !== 'act') break

    if (act.action === 'start-revision') {
      serial += 1
      const runId = `run-${serial}`
      const words = turn.words ?? ''
      const revisionIndex = course.revisions.length
      const settled = settledRuns(course)
      const card: SimTool = {
        type: 'course_build',
        courseId: course.id,
        runId,
        kind: 'revise',
      }
      course = startReviseRun(
        {
          ...course,
          runs: [
            ...settled,
            {
              runId,
              kind: 'revise',
              revision: revisionIndex,
              result: null,
              failedStep: null,
              error: null,
            },
          ],
          revisions: [
            ...course.revisions,
            { words, outcome: null, runId: null, changes: [], unmet: [] },
          ],
        },
        runId,
        words,
        state.settings
      )
      turn = {
        ...turn,
        executedText: REVISION_STARTED_TEXT,
        leadingCard: card,
        failure: null,
        segments: [
          ...turn.segments.slice(0, index + 1),
          ...unfailing(
            [{ kind: 'tool', tool: card }, ...turn.segments.slice(index + 1)],
            turn.failure,
            REVISION_STARTED_TEXT
          ),
        ],
      }
    } else {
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

export function advance(state: SimState, ms: number): SimState {
  return advanceRun(advanceTurn({ ...state, clock: state.clock + ms }, ms), ms)
}

export function advanceUntil(state: SimState, stop: (state: SimState) => boolean): SimState {
  let next = state
  while (!stop(next) && !isIdle(next)) {
    next = advance(next, 100)
  }
  return next
}

export function settle(state: SimState): SimState {
  return advanceUntil(state, isIdle)
}
