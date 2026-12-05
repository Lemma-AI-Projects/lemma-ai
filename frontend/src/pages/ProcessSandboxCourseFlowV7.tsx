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
import { Ellipsis, RotateCcw } from 'lucide-react'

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
import type { ConversationCourseBuildV6 } from '@/features/conversation/process/ConversationCourseBuildV6'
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
import { cn } from '@/lib/utils'
import {
  advance,
  buildView,
  courseContent,
  hasOutput,
  isIdle,
  messagesBeforeTurn,
  openQuestionnaire,
  questionnaireStatus,
  sendAnswer,
  sendText,
  stopTurn,
  turnProgress,
  type QuestionnaireStatus,
  type SimMessage,
  type SimState,
  type SimTool,
  type TurnFailure,
} from '@/mock/processSandbox/courseFlowSimV7'
import {
  COURSE_FLOW_STAGE_GROUPS,
  DEFAULT_COURSE_FLOW_STAGE_ID,
  findCourseFlowStage,
  settledCourseFlowStage,
} from '@/mock/processSandbox/courseFlowStagesV7'

// 每隔多久往前走一帧（毫秒）。
const TICK_MS = 50

type FailureChoice = 'none' | TurnFailure
const FAILURE_OPTIONS: { value: FailureChoice; label: string }[] = [
  { value: 'none', label: '正常' },
  { value: 'before-output', label: '首字前出错' },
  { value: 'after-output', label: '首字后出错' },
]

const TURN_ERROR_TEXTS: Record<string, string> = {
  ai_timeout: '响应超时，请重试',
  // 确认时日程被占用：什么都没变，问卷还开着，再交一次就行。
  resource_busy: '日程正被占用，请再确认一次',
}

// 课程卡片各个版本的写法不同，接收的东西是一样的。
export type CourseBuildCardV7 = ComponentType<ComponentProps<typeof ConversationCourseBuildV6>>

// 一次演示：从哪个状态开始，演到什么时候停。stop 为 null 是不演，停在开始的样子。
interface Session {
  key: number
  initial: SimState
  stop: ((state: SimState) => boolean) | null
}

function UserMessage({ message }: { message: SimMessage }) {
  // 交卷的那条用户消息显示成回执：逐题列出题干和回答。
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

// 助手的一条消息：顶上是这一轮的状态和思考，然后是正文，最后是卡片。
// 正在进行的一轮和已经写下的消息是同一个排法，所以刷新前后看到的一样。
// 后台收尾时写下的那一条没有思考，顶上什么都没有。
function AssistantMessage({
  card,
  content,
  phase,
  reasoningText,
}: {
  card: ReactNode
  content: string
  phase: ConversationThinkingPhase
  reasoningText: string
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
            className="assistant-reply text-foreground [[data-course-flow-version=v9]_[data-conversation-thinking]+&]:mt-0.5"
          >
            {content}
          </AssistantMarkdown>
        )}
        {card}
      </div>
    </section>
  )
}

function CourseFlowConversation({
  CourseBuild,
  failure,
  initial,
  onFailureUsed,
  stop,
}: {
  CourseBuild: CourseBuildCardV7
  // 下一轮回答要不要出错。
  failure: TurnFailure | null
  initial: SimState
  onFailureUsed: () => void
  stop: ((state: SimState) => boolean) | null
}) {
  const [sim, setSim] = useState(initial)
  const [playing, setPlaying] = useState(stop !== null)
  const [draft, setDraft] = useState('')
  // 用户收起的是哪一份问卷。按问卷记：来了新的一份，它是展开的。
  const [minimizedId, setMinimizedId] = useState<string | null>(null)
  const simRef = useRef(initial)
  const stopRef = useRef(stop)
  const scrollRef = useRef<HTMLDivElement>(null)
  const pin = useStickToBottom(scrollRef)

  const apply = useCallback((next: SimState) => {
    // 首字前失败或停止：这一轮当作没发生过，话还给输入框。
    const settled = next.restoredText === null ? next : { ...next, restoredText: null }
    if (next.restoredText !== null) {
      setDraft(next.restoredText)
    }
    simRef.current = settled
    setSim(settled)
  }, [])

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

  // 一轮回答进行中，问卷面板先收起来；这一轮首字前失败或被拒绝的话，它会原样回来。
  const open = sim.turn ? null : openQuestionnaire(sim)
  // 每份问卷的题目编号都从 q1 开始。作答的草稿是按题目编号记的，
  // 这里把问卷的编号拼在前面，上一份问卷的草稿就不会串到下一份里。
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

  // 用户做了一件事之后，一直演到没有事情在进行为止。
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
    // 有问卷开着的话，它随这句话关闭；下一份问卷从第一题开始。
    questionnaire.goTo(0)
    run(sendText(simRef.current, text, takeFailure()))
  }

  // 交卷。确认、再试、提修改意见也都是交卷：课程自己发的问卷和别的问卷是同一个面板。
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
  const renderCard = (tool: SimTool | null, status: QuestionnaireStatus | null) => {
    if (tool?.type === 'questionnaire' && status === 'closed') {
      return <ConversationQuestionnaireClosedV3 questions={tool.questions} />
    }
    if (tool?.type === 'course_build' && course) {
      return (
        <CourseBuild
          build={buildView(course)}
          {...courseContent(course)}
          hasPlan={course.hasPlan}
        />
      )
    }
    return null
  }

  // 已经写下的消息和正在进行的这一轮放在同一个列表里、用同一个 key：
  // 这一轮结束、写下的那一刻，助手这一条原地接上，展开过的行不会复位。
  type Item = { id: string; node: ReactNode }
  const written = sim.messages.map((message, index): Item | null =>
    // 后台写给模型看的系统通知，页面不显示。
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
                card={renderCard(
                  message.tool,
                  message.tool?.type === 'questionnaire' ? questionnaireStatus(sim, index) : null
                )}
              />
            ),
        }
  )
  // 这一轮进行中后台写下的介绍，排在用户这一条和 AI 的回答之间：刷新之后也是这个顺序。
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
            // 问卷到了这一轮就结束了，写下之后才从输入框上方升起来。
            card={renderCard(live.tool, null)}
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
      // 这里没有真实的会话，「更多」只保留按钮的样子。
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
        <div className="flex flex-col py-6">
          <ol className="flex flex-col gap-8">
            {items.map((item) => (
              <li
                key={item.id}
                className={cn(
                  'list-none',
                  '[[data-course-flow-version=v9]_li:has(>[data-turn-role=user])+&:has([data-conversation-thinking])]:-mt-3.5',
                  '[[data-course-flow-version=v9]_li:has([data-course-build-trace])+&:has(.assistant-reply:first-child)]:-mt-3.5'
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

// [sandbox] 运行流程调试页里演整段建课对话的那一半（V7 起）。
//
// 从首页发第一句话，到问卷、交接、后台生成、过目、修改、确认，再到确认之后。没有接后端：
// 页面上的状态都来自一个照后端现在的规则做的模拟器（mock/processSandbox/courseFlowSimV7.ts）。
// V6 的那一页（ProcessSandboxCourseFlowV6）照的是后端修那两处之前的规则，原样留着。
//
// 页面的排法和 V6 一样，不同的只在模拟器演出来的两种情况：
// - 修改开始之后 AI 出错：这一轮照样写下，不出错误条。
// - 介绍和问卷写在了一轮回答中间：那份问卷显示成已关闭，这一轮末尾又升起一份新的。
//   页面按每份问卷自己的状态来画，不假定后台写的那一条是最后一条。
//
// - 环节：选一个就停在那个样子；「重播」把走到那儿的最后一段演一遍。
// - 停下之后页面是活的：可以答问卷、在「其他」里写修改意见、收起问卷去打字，对话会接着往下走。
// - 下一轮：让接下来的一轮回答出错。用过一次就回到「正常」。
export function ProcessSandboxCourseFlowV7({
  CourseBuild,
  version,
  versionSwitch,
}: {
  // 这个版本的课程卡片。
  CourseBuild: CourseBuildCardV7
  version: 'v7' | 'v8' | 'v9'
  versionSwitch: ReactNode
}) {
  const [stageId, setStageId] = useState(DEFAULT_COURSE_FLOW_STAGE_ID)
  const [failure, setFailure] = useState<FailureChoice>('none')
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
    // 这一段是一轮回答的话，出错的设置已经用在它上面了。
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
                      // 下拉框只在换了一项时才通知。在页面上操作过之后，
                      // 再点一次当前这一项，也回到它停下来的样子。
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
          label="下一轮"
          options={FAILURE_OPTIONS}
          value={failure}
          onValueChange={setFailure}
        />
        <Button
          type="button"
          variant="outline"
          size="xs"
          className="ml-auto rounded-full bg-transparent"
          onClick={replay}
        >
          <RotateCcw className="size-3" />
          重播
        </Button>
      </div>

      <div
        data-course-flow-version={version}
        className={cn(
          'min-h-0 flex-1',
          version !== 'v7' && [
            '[&_:is([data-slot=trace-line],[data-slot=trace-collapsible-content-inner])]:font-assistant',
            '[&_:is([data-slot=trace-line],[data-slot=trace-collapsible-content-inner])]:text-[15px]/[24px]',
          ],
          version === 'v9' &&
            '[&_[data-course-build-trace]>[data-slot=trace-collapsible]>[data-slot=trace-collapsible-content]>[data-slot=trace-collapsible-content-inner]]:mb-0'
        )}
      >
        <CourseFlowConversation
          key={session.key}
          CourseBuild={CourseBuild}
          initial={session.initial}
          stop={session.stop}
          failure={failure === 'none' ? null : failure}
          onFailureUsed={() => setFailure('none')}
        />
      </div>
    </div>
  )
}
