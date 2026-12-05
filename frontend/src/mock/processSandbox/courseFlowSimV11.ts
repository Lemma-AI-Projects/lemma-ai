import type {
  CourseBuildChapter,
  CourseBuildError,
  CourseBuildRun,
  CourseBuildRunKind,
  CourseBuildRunResult,
  CourseBuildStep,
  CourseBuildView,
} from '@/features/conversation/process/courseBuildTypes'
import type {
  CourseOutline,
  CourseResultCardState,
  CourseScheduleResult,
  ScheduleExistingLoad,
} from '@/features/coursePlanner'
import type { CourseSchedule } from '@/features/home'
import {
  CHAPTERS,
  closingText,
  computeScheduleForOutline,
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
  lessonCountOf,
  MAX_REVISIONS,
  OUTLINE_V1,
  OUTLINE_V2,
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
  SAMPLE_EXISTING_LOAD,
  SAMPLE_PLAN,
  SAMPLE_TODAY,
  typedTurn,
  UNCHANGED_UNMET,
  unmetOfWords,
} from './courseFlowSampleV11'

// [sandbox] 建课流程演示（V11）的「假后端」：
// - ready、revised 的系统通知（course_event）带上产出这一版的 runId；
// - 每一版结果卡片的状态（waiting / shelved / superseded / confirmed / deleted）由当前建课记录推导，
//   旧版一旦被取代（superseded）不再持有旧提纲或旧日程；
// - 确认之前 GET /courses/{id}/schedule 即返回按当前情况算出的预览日期（mode: 'preview'），
//   确认之后变为真正排进日程的结果（mode: 'placed'）。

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
  | {
      type: 'course_event'
      courseId: string
      event: CourseEvent
      // ready、revised 带产出这一版的运行编号；其余事件是 null。
      runId: string | null
    }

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
  | { kind: 'act'; action: 'start-revision' | 'keep-previous' | 'recheck' }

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

export function cardRun(state: SimState, runId: string): CourseBuildRun | null {
  const view = state.course ? buildView(state.course) : null
  return view?.runs.find((item) => item.runId === runId) ?? null
}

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
  return {
    knowledgePoints: !course.hasMap
      ? []
      : course.revised
        ? REVISED_KNOWLEDGE_POINTS
        : KNOWLEDGE_POINTS,
    chapters: !course.hasSyllabus ? [] : course.revised ? REVISED_CHAPTERS : CHAPTERS,
  }
}

// ---------- 课程结果卡片（收尾轮 ready / revised 产出的一版） ----------

export type ScheduleMode = 'preview' | 'placed'

export interface SimCourseScheduleView {
  plan: CourseSchedule | null
  // preview：确认前后端按当前情况算出的预览日期；placed：确认后真正排进日程的日期。
  mode: ScheduleMode | null
  schedule: CourseScheduleResult | null
}

// 对应 GET /courses/{id}/schedule。
export function courseScheduleView(course: SimCourse): SimCourseScheduleView {
  if (!course.hasPlan) {
    return { plan: null, mode: null, schedule: null }
  }
  if (!course.hasSyllabus) {
    return { plan: SAMPLE_PLAN, mode: null, schedule: null }
  }
  const outline = course.revised ? OUTLINE_V2 : OUTLINE_V1
  return {
    plan: SAMPLE_PLAN,
    mode: course.confirmed ? 'placed' : 'preview',
    schedule: computeScheduleForOutline(outline),
  }
}

// 如果第 messageIndex 条助手消息是一次 ready / revised 收尾轮，返回它产出的那版运行编号。
// 没有改动（unchanged）和失败（failed / revise_failed）不出结果卡片，返回 null。
export function closingVersionRunId(state: SimState, messageIndex: number): string | null {
  const message = state.messages[messageIndex]
  const previous = messageIndex > 0 ? state.messages[messageIndex - 1] : null
  if (
    message?.role !== 'assistant' ||
    previous?.role !== 'system' ||
    previous.tool?.type !== 'course_event'
  ) {
    return null
  }
  const { event, runId } = previous.tool
  return (event === 'ready' || event === 'revised') && runId ? runId : null
}

// 某一版结果卡片现在处在五种状态（加已删除）里的哪一种。
export function versionStatusOf(
  course: SimCourse | null,
  versionRunId: string
): CourseResultCardState {
  if (!course || course.deleted) return { kind: 'deleted' }
  const view = buildView(course)
  if (!view) return { kind: 'deleted' }
  const index = view.runs.findIndex((item) => item.runId === versionRunId)
  if (index === -1) return { kind: 'deleted' }

  // 后面已经有真正产出新版的运行结束了：这一版被取代，保持一行不可展开。
  const superseded = view.runs.slice(index + 1).some((item) => item.result === 'succeeded')
  if (superseded) return { kind: 'superseded' }

  if (view.step === 'done') return { kind: 'confirmed' }
  if (view.status === 'running') return { kind: 'shelved', reason: 'revising' }
  if (view.status === 'failed' && view.step === 'revise') {
    return { kind: 'shelved', reason: 'revise_failed' }
  }
  return { kind: 'waiting' }
}

export interface VersionCardView {
  title: string
  state: CourseResultCardState
  outline: CourseOutline | null
  plan: CourseSchedule | null
  schedule: CourseScheduleResult | null
  scheduleMode: ScheduleMode | null
  existingLoad: ScheduleExistingLoad
  today: Date
}

// 渲染一张课程结果卡片所需的全部视图数据。被取代或已删除时后端不保留旧版，outline / schedule 都是 null。
export function versionCardView(state: SimState, versionRunId: string): VersionCardView {
  const cardState = versionStatusOf(state.course, versionRunId)
  if (
    !state.course ||
    cardState.kind === 'deleted' ||
    cardState.kind === 'superseded'
  ) {
    return {
      title: COURSE_NAME,
      state: cardState,
      outline: null,
      plan: null,
      schedule: null,
      scheduleMode: null,
      existingLoad: SAMPLE_EXISTING_LOAD,
      today: SAMPLE_TODAY,
    }
  }

  const outline = state.course.revised ? OUTLINE_V2 : OUTLINE_V1
  const scheduleView = courseScheduleView(state.course)
  return {
    title: COURSE_NAME,
    state: cardState,
    outline,
    plan: scheduleView.plan,
    schedule: scheduleView.schedule,
    scheduleMode: scheduleView.mode,
    existingLoad: SAMPLE_EXISTING_LOAD,
    today: SAMPLE_TODAY,
  }
}

// 模拟浏览器刷新：丢掉任何未落库的在途流状态，只保留后端已落库的消息与课程记录。
export function reloadSim(state: SimState): SimState {
  return {
    settings: { ...state.settings },
    clock: state.clock,
    messages: state.messages.map((message) => ({ ...message })),
    turn: null,
    error: null,
    restoredText: null,
    course: state.course
      ? {
          ...state.course,
          revisions: state.course.revisions.map((item) => ({
            ...item,
            changes: [...item.changes],
            unmet: [...item.unmet],
          })),
          runs: state.course.runs.map((item) => ({ ...item })),
          run: state.course.run ? { ...state.course.run } : null,
        }
      : null,
    decisionKinds: { ...state.decisionKinds },
    serial: state.serial,
  }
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
  const versionRunId =
    closing.event === 'ready' || closing.event === 'revised' ? activeRun.runId : null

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
        tool: {
          type: 'course_event',
          courseId: course.id,
          event: closing.event,
          runId: versionRunId,
        },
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
      lessons: lessonCountOf(next.revised),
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

  // 不改了，用上一版：请求到达后端（PREP_MS 后）把失败运行标为 abandoned、修改标为 dropped，
  // 重播这一段时页面能看到旧卡片从单行平滑展开回完整卡片。
  return decided(course, true)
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
    } else if (act.action === 'keep-previous') {
      const settled = settledRuns(course)
      const lastRun = settled.at(-1)
      course = {
        ...course,
        failure: null,
        runs: lastRun ? [...settled.slice(0, -1), { ...lastRun, result: 'abandoned' }] : settled,
        revisions: [
          ...course.revisions.slice(0, -1),
          { ...course.revisions.at(-1)!, outcome: 'dropped', runId: lastRun?.runId ?? null },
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
