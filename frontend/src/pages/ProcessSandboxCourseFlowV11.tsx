import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ComponentProps,
  type ComponentType,
  type ReactNode,
} from 'react'
import { Ellipsis, RefreshCw, RotateCcw } from 'lucide-react'

import { SandboxVariantSwitch } from '@/components/SandboxVariantSwitch'
import { Button } from '@/components/ui/button'
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { ConversationLayout } from '@/features/conversation/ConversationLayout'
import { ConversationTurn } from '@/features/conversation/ConversationTurn'
import { AssistantMarkdown } from '@/features/conversation/markdown'
import type { ConversationCourseBuildV11 } from '@/features/conversation/process/ConversationCourseBuildV11'
import { ConversationQuestionnaireClosedV3 } from '@/features/conversation/process/ConversationQuestionnaireClosedV3'
import {
  ConversationThinkingV3,
  type ConversationThinkingPhase,
} from '@/features/conversation/process/ConversationThinkingV3'
import { ConversationTurnErrorV3 } from '@/features/conversation/process/ConversationTurnErrorV3'
import { ConversationQuestionnaireCollapsed } from '@/features/conversation/questionnaire/ConversationQuestionnaireCollapsed'
import { ConversationQuestionnaireDock } from '@/features/conversation/questionnaire/ConversationQuestionnaireDock'
import { ConversationQuestionnaireReceipt } from '@/features/conversation/questionnaire/ConversationQuestionnaireReceipt'
import { useQuestionnaire } from '@/features/conversation/questionnaire/useQuestionnaire'
import { useStickToBottom } from '@/features/conversation/useStickToBottom'
import {
  CourseResultCard,
  type CourseResultCollapsedVariant,
} from '@/features/coursePlanner'
import { cn } from '@/lib/utils'
import {
  advance,
  buildOutputsForRun,
  buildView,
  cardRun,
  closingVersionRunId,
  hasOutput,
  isIdle,
  messagesBeforeTurn,
  openQuestionnaire,
  questionnaireStatus,
  reloadSim,
  sendAnswer,
  sendText,
  stopTurn,
  turnProgress,
  versionCardView,
  type QuestionnaireStatus,
  type SimMessage,
  type SimState,
  type SimTool,
  type TurnFailure,
} from '@/mock/processSandbox/courseFlowSimV11'
import {
  COURSE_FLOW_STAGE_GROUPS,
  DEFAULT_COURSE_FLOW_STAGE_ID,
  findCourseFlowStage,
  settledCourseFlowStage,
} from '@/mock/processSandbox/courseFlowStagesV11'

const TICK_MS = 50

type FailureChoice = 'none' | TurnFailure
const FAILURE_OPTIONS: { value: FailureChoice; label: string }[] = [
  { value: 'none', label: '正常' },
  { value: 'before-output', label: '首字前出错' },
  { value: 'after-output', label: '首字后出错' },
]

const COLLAPSED_VARIANT_OPTIONS: { value: CourseResultCollapsedVariant; label: string }[] = [
  { value: 'card', label: '描边条' },
  { value: 'tinted', label: '浅灰条' },
  { value: 'inline', label: '无框行' },
]

const TURN_ERROR_TEXTS: Record<string, string> = {
  ai_timeout: '响应超时，请重试',
  resource_busy: '日程正被占用，请再确认一次',
}

export type CourseBuildCardV11 = ComponentType<ComponentProps<typeof ConversationCourseBuildV11>>

interface Session {
  key: number
  initial: SimState
  stop: ((state: SimState) => boolean) | null
}

function UserMessage({ message }: { message: SimMessage }) {
  if (message.tool?.type === 'questionnaire_answer') {
    return (
      <ConversationQuestionnaireReceipt
        draft={message.tool.answers}
        questions={message.tool.questions}
      />
    )
  }

  return (
    <ConversationTurn
      turn={{
        id: message.id,
        role: 'user',
        createdAt: '',
        attachments: [],
        blocks: [{ id: `${message.id}-text`, type: 'text', content: message.content }],
      }}
    />
  )
}

function AssistantMessage({
  card,
  content,
  phase,
  reasoningText,
  resultCard,
}: {
  card: ReactNode
  content: string
  phase: ConversationThinkingPhase
  reasoningText: string
  resultCard?: ReactNode
}) {
  return (
    <section data-slot="conversation-turn" data-turn-role="assistant" className="w-full">
      <div
        data-slot="conversation-turn-content"
        data-role="assistant"
        className="flex w-full min-w-0 flex-col gap-4"
      >
        <ConversationThinkingV3 phase={phase} text={reasoningText} />
        {content.length > 0 && (
          <AssistantMarkdown
            isStreaming={phase !== 'done'}
            className="assistant-reply text-foreground [[data-course-flow-version=v11]_[data-conversation-thinking]+&]:mt-0.5"
          >
            {content}
          </AssistantMarkdown>
        )}
        {resultCard}
        {card}
      </div>
    </section>
  )
}

function CourseFlowConversation({
  collapsedVariant,
  CourseBuild,
  failure,
  initial,
  onFailureUsed,
  reloadSignal,
  stop,
}: {
  collapsedVariant: CourseResultCollapsedVariant
  CourseBuild: CourseBuildCardV11
  failure: TurnFailure | null
  initial: SimState
  onFailureUsed: () => void
  reloadSignal: number
  stop: ((state: SimState) => boolean) | null
}) {
  const [sim, setSim] = useState(initial)
  const [playing, setPlaying] = useState(stop !== null)
  const [draft, setDraft] = useState('')
  const [minimizedId, setMinimizedId] = useState<string | null>(null)
  const [mountKey, setMountKey] = useState(0)
  const simRef = useRef(initial)
  const stopRef = useRef(stop)
  const lastReloadSignalRef = useRef(reloadSignal)
  const scrollRef = useRef<HTMLDivElement>(null)
  const pin = useStickToBottom(scrollRef)

  const apply = useCallback((next: SimState) => {
    const settled = next.restoredText === null ? next : { ...next, restoredText: null }
    if (next.restoredText !== null) {
      setDraft(next.restoredText)
    }
    simRef.current = settled
    setSim(settled)
  }, [])

  // 顶栏点「刷新」：丢掉未落库状态并整棵卸载重挂，核对刷新前后所有卡片一致。
  useEffect(() => {
    if (lastReloadSignalRef.current === reloadSignal) return
    lastReloadSignalRef.current = reloadSignal
    const reloaded = reloadSim(simRef.current)
    simRef.current = reloaded
    stopRef.current = null
    setSim(reloaded)
    setPlaying(Boolean(reloaded.course?.run))
    setMountKey((current) => current + 1)
  }, [reloadSignal])

  useEffect(() => {
    if (!playing) return undefined
    let last = performance.now()
    const timer = window.setInterval(() => {
      const now = performance.now()
      const next = advance(simRef.current, now - last)
      last = now
      apply(next)
      if (stopRef.current ? stopRef.current(next) : isIdle(next)) {
        setPlaying(false)
      }
    }, TICK_MS)
    return () => window.clearInterval(timer)
  }, [apply, playing])

  const open = sim.turn ? null : openQuestionnaire(sim)
  const dockQuestions = useMemo(
    () =>
      open
        ? open.questions.map((question) => ({
            ...question,
            id: `${open.questionnaireId}:${question.id}`,
          }))
        : [],
    [open]
  )
  const questionnaire = useQuestionnaire(dockQuestions)
  const minimized = open !== null && minimizedId === open.questionnaireId

  const run = (next: SimState) => {
    stopRef.current = null
    pin()
    apply(next)
    setPlaying(true)
  }

  const takeFailure = () => {
    if (failure !== null) onFailureUsed()
    return failure
  }

  const send = (text: string) => {
    questionnaire.goTo(0)
    run(sendText(simRef.current, text, takeFailure()))
  }

  const submit = () => {
    if (!open) return
    const answered = questionnaire.draftWithPending()
    const answers = Object.fromEntries(
      open.questions.map((question) => [
        question.id,
        answered[`${open.questionnaireId}:${question.id}`] ?? [],
      ])
    )
    questionnaire.goTo(0)
    run(sendAnswer(simRef.current, answers, takeFailure()))
  }

  const course = sim.course
  const build = course ? buildView(course) : null

  const renderProcessCard = (tool: SimTool | null, status: QuestionnaireStatus | null) => {
    if (tool?.type === 'questionnaire' && status === 'closed') {
      return <ConversationQuestionnaireClosedV3 questions={tool.questions} />
    }
    if (tool?.type === 'course_build' && course) {
      const cardRunState = cardRun(sim, tool.runId)
      const isLatest = build !== null && build.runId === tool.runId
      // 运行中、失败、或本次修改没有改动（下面不会出新的结果卡片）时展开；
      // 已经产出结果卡片（succeeded）或已放弃时收成一行，点开可看步骤和 changes/unmet。
      const defaultOpen =
        cardRunState !== null &&
        (cardRunState.result === 'running' ||
          (isLatest &&
            (cardRunState.result === 'failed' || cardRunState.result === 'unchanged')))
      const outputs =
        cardRunState && cardRunState.kind !== 'revise' && cardRunState.revision === null
          ? buildOutputsForRun(course, tool.runId)
          : undefined
      return (
        <CourseBuild
          run={cardRunState}
          activeStep={cardRunState?.result === 'running' ? build?.step : undefined}
          defaultOpen={defaultOpen}
          knowledgePoints={outputs?.knowledgePoints}
          chapters={outputs?.chapters}
        />
      )
    }
    return null
  }

  const renderResultCard = (versionRunId: string | null) => {
    if (!versionRunId) return null
    const view = versionCardView(sim, versionRunId)
    return (
      <CourseResultCard
        title={view.title}
        state={view.state}
        outline={view.outline}
        plan={view.plan}
        schedule={view.schedule}
        existingLoad={view.existingLoad}
        today={view.today}
        collapsedVariant={collapsedVariant}
      />
    )
  }

  type Item = { id: string; node: ReactNode }
  const written = sim.messages.map((message, index): Item | null =>
    message.role === 'system'
      ? null
      : {
          id: message.id,
          node:
            message.role === 'user' ? (
              <UserMessage message={message} />
            ) : (
              <AssistantMessage
                phase="done"
                content={message.content}
                reasoningText={message.reasoningText ?? ''}
                resultCard={renderResultCard(closingVersionRunId(sim, index))}
                card={renderProcessCard(
                  message.tool,
                  message.tool?.type === 'questionnaire' ? questionnaireStatus(sim, index) : null
                )}
              />
            ),
        }
  )
  const split = messagesBeforeTurn(sim)
  const live = sim.turn ? turnProgress(sim.turn) : null
  const items = [
    ...written.slice(0, split),
    sim.turn && { id: sim.turn.user.id, node: <UserMessage message={sim.turn.user} /> },
    ...written.slice(split),
    sim.turn &&
      live && {
        id: sim.turn.assistantId,
        node: (
          <AssistantMessage
            phase={hasOutput(live) ? 'answering' : 'thinking'}
            content={live.content}
            reasoningText={live.reasoningText}
            card={renderProcessCard(live.tool, null)}
          />
        ),
      },
  ].filter((item): item is Item => Boolean(item))
  const retryText = sim.error?.retryText ?? null

  const dock =
    open && !minimized ? (
      <ConversationQuestionnaireDock
        questions={dockQuestions}
        index={questionnaire.index}
        draft={questionnaire.draft}
        customText={questionnaire.pendingText}
        onAnswer={questionnaire.answer}
        onCustomAnswer={questionnaire.write}
        onCustomTextChange={questionnaire.setPendingText}
        onIndexChange={questionnaire.goTo}
        onMinimize={() => setMinimizedId(open.questionnaireId)}
        onSubmit={submit}
      />
    ) : null

  return (
    <ConversationLayout
      scrollRef={scrollRef}
      inputDock={dock}
      inputHidden={dock !== null}
      input={{
        value: draft,
        onValueChange: setDraft,
        isStreaming: sim.turn !== null,
        onSend: send,
        onStop: () => apply(stopTurn(simRef.current)),
      }}
      moreMenu={
        <Button
          type="button"
          variant="outline"
          aria-label="More actions"
          className="size-[34px] rounded-full bg-transparent p-0 hover:bg-muted"
        >
          <Ellipsis className="size-4" />
        </Button>
      }
    >
      {items.length > 0 ? (
        <div key={mountKey} className="flex flex-col py-6">
          <ol className="flex flex-col gap-8">
            {items.map((item) => (
              <li
                key={item.id}
                className={cn(
                  'list-none',
                  '[[data-course-flow-version=v11]_li:has(>[data-turn-role=user])+&:has([data-conversation-thinking])]:-mt-3.5',
                  '[[data-course-flow-version=v11]_li:has([data-course-build-trace])+&:has(.assistant-reply:first-child)]:-mt-3.5'
                )}
              >
                {item.node}
              </li>
            ))}
          </ol>

          {open && minimized ? (
            <ConversationQuestionnaireCollapsed
              className="pt-4"
              draft={questionnaire.draft}
              index={questionnaire.index}
              questions={dockQuestions}
              onRestore={() => setMinimizedId(null)}
            />
          ) : null}

          {sim.error ? (
            <div className="pt-4">
              <ConversationTurnErrorV3
                message={TURN_ERROR_TEXTS[sim.error.code] ?? '出错了，请重试'}
                onRetry={retryText !== null ? () => send(retryText) : undefined}
              />
            </div>
          ) : null}
        </div>
      ) : (
        <div className="flex flex-1 items-center justify-center py-10">
          <p className="text-sm text-zinc-400">No messages yet.</p>
        </div>
      )}
    </ConversationLayout>
  )
}

// [sandbox] 运行流程调试页（V11）：在收尾轮 AI 正文下面显示课程结果卡片（课表 + 日程），
// 支持收起成一行的三种候选样式切换，以及模拟浏览器刷新核对状态一致性。
export function ProcessSandboxCourseFlowV11({
  CourseBuild,
  versionSwitch,
}: {
  CourseBuild: CourseBuildCardV11
  versionSwitch: ReactNode
}) {
  const [stageId, setStageId] = useState(DEFAULT_COURSE_FLOW_STAGE_ID)
  const [failure, setFailure] = useState<FailureChoice>('none')
  const [collapsedVariant, setCollapsedVariant] =
    useState<CourseResultCollapsedVariant>('card')
  const [reloadSignal, setReloadSignal] = useState(0)
  const [session, setSession] = useState<Session>(() => ({
    key: 0,
    initial: settledCourseFlowStage(findCourseFlowStage(DEFAULT_COURSE_FLOW_STAGE_ID)),
    stop: null,
  }))

  const show = (id: string) => {
    setStageId(id)
    setSession((current) => ({
      key: current.key + 1,
      initial: settledCourseFlowStage(findCourseFlowStage(id)),
      stop: null,
    }))
  }

  const replay = () => {
    const stage = findCourseFlowStage(stageId)
    const initial = stage.start(failure === 'none' ? null : failure)
    setSession((current) => ({ key: current.key + 1, initial, stop: stage.stop }))
    if (initial.turn) {
      setFailure('none')
    }
  }

  return (
    <div className="flex h-full flex-col gap-2">
      <div className="flex shrink-0 flex-wrap items-center gap-x-4 gap-y-2 rounded-md border border-zinc-200/80 bg-zinc-50 px-3 py-2">
        {versionSwitch}
        <div className="flex items-center gap-2">
          <span className="text-xs text-zinc-500">环节</span>
          <Select value={stageId} onValueChange={show}>
            <SelectTrigger size="sm" className="h-7 bg-white text-xs" aria-label="环节">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {COURSE_FLOW_STAGE_GROUPS.map((group) => (
                <SelectGroup key={group.label}>
                  <SelectLabel>{group.label}</SelectLabel>
                  {group.stages.map((stage) => (
                    <SelectItem
                      key={stage.id}
                      value={stage.id}
                      onPointerUp={stage.id === stageId ? () => show(stage.id) : undefined}
                    >
                      {stage.label}
                    </SelectItem>
                  ))}
                </SelectGroup>
              ))}
            </SelectContent>
          </Select>
        </div>
        <SandboxVariantSwitch
          label="收起样式"
          options={COLLAPSED_VARIANT_OPTIONS}
          value={collapsedVariant}
          onValueChange={setCollapsedVariant}
        />
        <SandboxVariantSwitch
          label="下一轮"
          options={FAILURE_OPTIONS}
          value={failure}
          onValueChange={setFailure}
        />
        <div className="ml-auto flex items-center gap-1.5">
          <Button
            type="button"
            variant="outline"
            size="xs"
            className="rounded-full bg-transparent"
            onClick={() => setReloadSignal((current) => current + 1)}
          >
            <RefreshCw className="size-3" />
            刷新
          </Button>
          <Button
            type="button"
            variant="outline"
            size="xs"
            className="rounded-full bg-transparent"
            onClick={replay}
          >
            <RotateCcw className="size-3" />
            重播
          </Button>
        </div>
      </div>

      <div
        data-course-flow-version="v11"
        className={cn(
          'min-h-0 flex-1',
          '[&_:is([data-slot=trace-line],[data-slot=trace-collapsible-content-inner])]:font-assistant',
          '[&_:is([data-slot=trace-line],[data-slot=trace-collapsible-content-inner])]:text-[15px]/[24px]',
          '[&_[data-course-build-trace]>[data-slot=trace-collapsible]>[data-slot=trace-collapsible-content]>[data-slot=trace-collapsible-content-inner]]:mb-0'
        )}
      >
        <CourseFlowConversation
          key={session.key}
          CourseBuild={CourseBuild}
          collapsedVariant={collapsedVariant}
          initial={session.initial}
          stop={session.stop}
          failure={failure === 'none' ? null : failure}
          onFailureUsed={() => setFailure('none')}
          reloadSignal={reloadSignal}
        />
      </div>
    </div>
  )
}
