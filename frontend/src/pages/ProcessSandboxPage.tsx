import { useEffect, useMemo, useState } from 'react'
import { Ellipsis, RotateCcw } from 'lucide-react'

import { SandboxVariantSwitch } from '@/components/SandboxVariantSwitch'
import { Button } from '@/components/ui/button'
import { ConversationLayout } from '@/features/conversation/ConversationLayout'
import { ConversationMessageList } from '@/features/conversation/ConversationMessageList'
import { createConversationTurns } from '@/features/conversation/createConversationTurns'
import { AssistantMarkdown } from '@/features/conversation/markdown'
import { ConversationCourseBuildV3 } from '@/features/conversation/process/ConversationCourseBuildV3'
import { ConversationCourseBuildV4 } from '@/features/conversation/process/ConversationCourseBuildV4'
import { ConversationCourseBuildV5 } from '@/features/conversation/process/ConversationCourseBuildV5'
import { ConversationCourseBuildV6 } from '@/features/conversation/process/ConversationCourseBuildV6'
import { ConversationCourseBuildV10 } from '@/features/conversation/process/ConversationCourseBuildV10'
import { ConversationCourseBuildV11 } from '@/features/conversation/process/ConversationCourseBuildV11'
import { ConversationProcessV1 } from '@/features/conversation/process/ConversationProcessV1'
import { ConversationProcessV2 } from '@/features/conversation/process/ConversationProcessV2'
import {
  getProcessSandboxFrame,
  PROCESS_SANDBOX_OUTCOME_OPTIONS,
  PROCESS_SANDBOX_SCENARIO_OPTIONS,
  type ProcessSandboxOutcome,
  type ProcessSandboxScenarioId,
} from '@/mock/processSandbox/playback'
import { PROCESS_SANDBOX_SCENARIOS_V1 } from '@/mock/processSandbox/scenariosV1'
import { PROCESS_SANDBOX_SCENARIOS_V2 } from '@/mock/processSandbox/scenariosV2'
import { ProcessSandboxCourseFlow, type CourseBuildCard } from '@/pages/ProcessSandboxCourseFlow'
import { ProcessSandboxCourseFlowV6 } from '@/pages/ProcessSandboxCourseFlowV6'
import { ProcessSandboxCourseFlowV7 } from '@/pages/ProcessSandboxCourseFlowV7'
import { ProcessSandboxCourseFlowV10 } from '@/pages/ProcessSandboxCourseFlowV10'
import { ProcessSandboxCourseFlowV11 } from '@/pages/ProcessSandboxCourseFlowV11'

// 每次改动新开一个版本，旧版本原样留着，在顶栏切换着对比。做法：
// 把最新的那个版本的文件复制一份改，文案有变化时示例文案也另存一份，然后在这里登记。
//
// V1：照 shadcn 的 Chain of Thought 第一个例子搬过来的初版。
// V2：每一行只留状态图标和一句话，去掉标题后面的补充和汇总里的步数；文案不用中点分隔。
// V3：一段完整的建课对话，状态照后端的真实情况来（见 ProcessSandboxCourseFlow）。
// V4：课程卡片上做完的行不再都是对勾，各步换成各自的图标。
// V5：课程卡片的汇总行换图标：生成好是学士帽，确认之后是带勾的徽章。
// V6：照后端 12 月 3 日晚上那一版重做的建课对话（见 ProcessSandboxCourseFlowV6）：生成好之后
//     后台往对话里写介绍和问卷，确认、重试、修改都在问卷里做，课程卡片上没有按钮。
// V7：后端之后又修了两处，模拟器跟着改（见 ProcessSandboxCourseFlowV7）：修改开始之后 AI 出错，
//     这一轮照样写下；介绍写在了一轮回答中间时，这一轮末尾补发问卷。组件和 V6 是同一套。
// V8：沿用 V7 的场景，调整思维链的字体、字号和行高。
// V9：沿用 V8 的字体设置，将思维链与用户气泡、回复正文的间距统一为 18px。
// V10：沿用 V9 的字体与间距，交接、修改、再试一次各自挂过程卡片，每张只显示自己那一次运行，
//      修改完成后可展开查看 changes 和 unmet（见 ProcessSandboxCourseFlowV10）。
// V11：收尾轮（ready / revised）在 AI 正文下方显示课程结果卡片（课表 + 日程两个视图），
//      覆盖等待确认、被搁下、被取代、恢复、已确认五种状态与三种单行收起样式（见 ProcessSandboxCourseFlowV11）。
//
// V1、V2 演的是一轮回答（下面的 TurnSandbox）；V3 起演的是整段对话，页面的排法不一样，
// 各个版本换的是对话里的组件。V3 到 V10 照的是当时的设计，V11 是现在的。
const TURN_VERSIONS = {
  v1: { Process: ConversationProcessV1, scenarios: PROCESS_SANDBOX_SCENARIOS_V1 },
  v2: { Process: ConversationProcessV2, scenarios: PROCESS_SANDBOX_SCENARIOS_V2 },
}
type TurnVersionId = keyof typeof TURN_VERSIONS
const COURSE_FLOW_VERSIONS: Record<'v3' | 'v4' | 'v5', { CourseBuild: CourseBuildCard }> = {
  v3: { CourseBuild: ConversationCourseBuildV3 },
  v4: { CourseBuild: ConversationCourseBuildV4 },
  v5: { CourseBuild: ConversationCourseBuildV5 },
}
type VersionId =
  | TurnVersionId
  | keyof typeof COURSE_FLOW_VERSIONS
  | 'v6'
  | 'v7'
  | 'v8'
  | 'v9'
  | 'v10'
  | 'v11'
const VERSION_OPTIONS: { value: VersionId; label: string }[] = [
  { value: 'v1', label: 'V1' },
  { value: 'v2', label: 'V2' },
  { value: 'v3', label: 'V3' },
  { value: 'v4', label: 'V4' },
  { value: 'v5', label: 'V5' },
  { value: 'v6', label: 'V6' },
  { value: 'v7', label: 'V7' },
  { value: 'v8', label: 'V8' },
  { value: 'v9', label: 'V9' },
  { value: 'v10', label: 'V10' },
  { value: 'v11', label: 'V11' },
]
// 打开页面时显示最新的版本。
const LATEST_VERSION: VersionId = 'v11'

// 重播时每隔多久往前走一帧（毫秒）。
const PLAYBACK_TICK_MS = 50
// 示例提问的时间，只用来给这一条消息排序。
const QUESTION_DATE = '2026-12-01T09:00:00'

// [sandbox] 运行流程调试页：以对话页为底，看对话里运行流程的样子。全是示例数据，不发请求。
export function ProcessSandboxPage() {
  const [versionId, setVersionId] = useState<VersionId>(LATEST_VERSION)
  const versionSwitch = (
    <SandboxVariantSwitch
      label="版本"
      options={VERSION_OPTIONS}
      value={versionId}
      onValueChange={setVersionId}
    />
  )

  if (versionId === 'v11') {
    return (
      <ProcessSandboxCourseFlowV11
        CourseBuild={ConversationCourseBuildV11}
        versionSwitch={versionSwitch}
      />
    )
  }

  if (versionId === 'v10') {
    return (
      <ProcessSandboxCourseFlowV10
        CourseBuild={ConversationCourseBuildV10}
        versionSwitch={versionSwitch}
      />
    )
  }

  if (versionId === 'v7' || versionId === 'v8' || versionId === 'v9') {
    return (
      <ProcessSandboxCourseFlowV7
        CourseBuild={ConversationCourseBuildV6}
        version={versionId}
        versionSwitch={versionSwitch}
      />
    )
  }

  if (versionId === 'v6') {
    return (
      <ProcessSandboxCourseFlowV6
        CourseBuild={ConversationCourseBuildV6}
        versionSwitch={versionSwitch}
      />
    )
  }

  if (versionId === 'v3' || versionId === 'v4' || versionId === 'v5') {
    return (
      <ProcessSandboxCourseFlow
        CourseBuild={COURSE_FLOW_VERSIONS[versionId].CourseBuild}
        versionSwitch={versionSwitch}
      />
    )
  }

  return <TurnSandbox versionId={versionId} onVersionChange={setVersionId} />
}

// V1、V2：看助手给出正文之前那一段运行流程（思考、联网搜索、建课的各个步骤）的样子。
// 「重播」用定时器把这一轮从头演一遍。
function TurnSandbox({
  onVersionChange,
  versionId,
}: {
  onVersionChange: (versionId: VersionId) => void
  versionId: TurnVersionId
}) {
  const [scenarioId, setScenarioId] = useState<ProcessSandboxScenarioId>('answer')
  const [outcome, setOutcome] = useState<ProcessSandboxOutcome>('done')
  // 重播演到了第几毫秒。null 是没有在重播：直接显示所选状态最后的样子，流程摊开着方便看。
  const [elapsed, setElapsed] = useState<number | null>(null)
  const [isPlaying, setIsPlaying] = useState(false)
  // 每次切换或重播加一：流程组件重新挂载，哪些行展开从头算。
  const [runKey, setRunKey] = useState(0)
  const [draft, setDraft] = useState('')
  // 在输入框里发出的话：顶替示例里的提问。
  const [askedQuestion, setAskedQuestion] = useState<string | null>(null)

  const version = TURN_VERSIONS[versionId]
  const scenario = version.scenarios[scenarioId]
  const question = askedQuestion ?? scenario.question
  const frame = useMemo(
    () => getProcessSandboxFrame(scenario, outcome, elapsed ?? Infinity),
    [scenario, outcome, elapsed]
  )
  const questionTurns = useMemo(
    () =>
      createConversationTurns('process-sandbox', [
        { role: 'user', message: question, date: QUESTION_DATE },
      ]),
    [question]
  )

  useEffect(() => {
    if (!isPlaying) return undefined
    const startedAt = performance.now()
    const timer = window.setInterval(() => {
      const next = performance.now() - startedAt
      setElapsed(next)
      if (getProcessSandboxFrame(scenario, outcome, next).settled) {
        setIsPlaying(false)
      }
    }, PLAYBACK_TICK_MS)
    return () => window.clearInterval(timer)
  }, [isPlaying, outcome, runKey, scenario])

  // 换了版本、场景或状态之后：停下重播，显示它最后的样子。
  const showFinal = () => {
    setElapsed(null)
    setIsPlaying(false)
    setRunKey((current) => current + 1)
  }

  // 从头演到所选的状态为止。
  const replay = () => {
    setElapsed(0)
    setIsPlaying(true)
    setRunKey((current) => current + 1)
  }

  return (
    <div className="flex h-full flex-col gap-2">
      <div className="flex shrink-0 flex-wrap items-center gap-x-4 gap-y-2 rounded-md border border-zinc-200/80 bg-zinc-50 px-3 py-2">
        <SandboxVariantSwitch
          label="版本"
          options={VERSION_OPTIONS}
          value={versionId}
          onValueChange={(value) => {
            onVersionChange(value)
            showFinal()
          }}
        />
        <SandboxVariantSwitch
          label="场景"
          options={PROCESS_SANDBOX_SCENARIO_OPTIONS}
          value={scenarioId}
          onValueChange={(value) => {
            setScenarioId(value)
            setAskedQuestion(null)
            showFinal()
          }}
        />
        <SandboxVariantSwitch
          label="状态"
          options={PROCESS_SANDBOX_OUTCOME_OPTIONS}
          value={outcome}
          onValueChange={(value) => {
            setOutcome(value)
            showFinal()
          }}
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

      <div className="min-h-0 flex-1">
        <ConversationLayout
          input={{
            value: draft,
            onValueChange: setDraft,
            isStreaming: isPlaying,
            // 发送 = 把这句话当作提问，再把这一轮从头演一遍。
            onSend: (text) => {
              setAskedQuestion(text)
              replay()
            },
            // 停止 = 停在当前这一帧。
            onStop: () => setIsPlaying(false),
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
          <ConversationMessageList turns={questionTurns} />
          {/* 上面的列表自带 24px 的下边距，这里再补 8px：和对话页里两条消息之间的 32px 一样。 */}
          <section
            data-slot="conversation-turn"
            data-turn-role="assistant"
            className="w-full pt-2 pb-6"
          >
            <div
              data-slot="conversation-turn-content"
              data-role="assistant"
              className="flex w-full min-w-0 flex-col gap-4"
            >
              <version.Process
                key={runKey}
                process={frame.process}
                defaultOpen={elapsed === null}
              />
              {frame.reply.length > 0 && (
                <AssistantMarkdown isStreaming={frame.isReplying} className="text-foreground">
                  {frame.reply}
                </AssistantMarkdown>
              )}
            </div>
          </section>
        </ConversationLayout>
      </div>
    </div>
  )
}
