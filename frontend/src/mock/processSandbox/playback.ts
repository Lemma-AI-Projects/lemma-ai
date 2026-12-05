import type {
  ConversationProcess,
  ConversationProcessDetail,
  ConversationProcessStep,
} from '@/features/conversation/process/types'

// [sandbox] 运行流程调试页的重播：把一份示例场景按时间演出来。只服务样式预览，各个版本共用。
// 场景里的文案在同目录的 scenariosV*.ts 里，文案有变化的版本各存一份。

export type ProcessSandboxScenarioId = 'answer' | 'course'

// 这一轮最后落在哪：还在进行、做完了、中途有一步失败。
export type ProcessSandboxOutcome = 'running' | 'done' | 'error'

export interface ProcessSandboxStep {
  id: string
  // 一句话说明这一步，说法跟着状态走。
  running: string
  done: string
  // 事先列出来、还没轮到时的说法；只有步骤事先已知的场景要写。
  pending?: string
  // 做完之后标题后面的补充。
  description?: string
  // 做完之后展开能看到的内容。
  detail?: ConversationProcessDetail
  defaultOpen?: boolean
  // 进行中就把内容一点点写出来（思考）。别的步骤做完才有内容。
  streams?: boolean
}

export interface ProcessSandboxScenario {
  question: string
  // 汇总那一行在三种状态下的说法。
  summary: Record<ProcessSandboxOutcome, string>
  // 步骤是不是事先就知道（建课是）。是的话，还没轮到的步骤先按「未开始」列出来。
  planned: boolean
  steps: ProcessSandboxStep[]
  // 状态选「进行中」时停在第几步（从 0 数）。
  runningAt: number
  // 状态选「出错」时第几步失败、那一步怎么说、展开看到的原因，以及之后助手的回复。
  failure: { at: number; title: string; reason: string; reply: string }
  // 全部做完之后助手的回复（markdown）。
  answer: string
}

export type ProcessSandboxScenarios = Record<ProcessSandboxScenarioId, ProcessSandboxScenario>

export const PROCESS_SANDBOX_SCENARIO_OPTIONS: {
  value: ProcessSandboxScenarioId
  label: string
}[] = [
  { value: 'answer', label: '问答' },
  { value: 'course', label: '建课' },
]

export const PROCESS_SANDBOX_OUTCOME_OPTIONS: {
  value: ProcessSandboxOutcome
  label: string
}[] = [
  { value: 'running', label: '进行中' },
  { value: 'done', label: '已完成' },
  { value: 'error', label: '出错' },
]

// 重播时一步演多久（毫秒）。
const STEP_MS = 1400
// 边做边写的内容、以及正文，每隔多久多出一个字（毫秒）。
const DETAIL_CHAR_MS = 22
const REPLY_CHAR_MS = 14

function stepDuration(step: ProcessSandboxStep): number {
  return step.streams && step.detail?.type === 'text'
    ? step.detail.text.length * DETAIL_CHAR_MS
    : STEP_MS
}

// 正在进行的一步。边做边写的步骤带上已经写出来的那部分内容，别的只有一行字。
function runningStep(step: ProcessSandboxStep, stepElapsed: number): ConversationProcessStep {
  const base: ConversationProcessStep = { id: step.id, title: step.running, status: 'running' }
  if (!step.streams || step.detail?.type !== 'text') {
    return base
  }
  const text = step.detail.text.slice(0, Math.floor(stepElapsed / DETAIL_CHAR_MS))
  return text.length > 0 ? { ...base, detail: { type: 'text', text } } : base
}

export interface ProcessSandboxFrame {
  process: ConversationProcess
  // 正文已经写出来的部分；还没开始回复时是空串。
  reply: string
  // 正文还在往外写。
  isReplying: boolean
  // 这一帧之后不会再有变化：重播到这里就可以停了。
  settled: boolean
}

// 这一轮演到第 elapsed 毫秒时的样子。传 Infinity 得到所选状态最后的样子。
export function getProcessSandboxFrame(
  scenario: ProcessSandboxScenario,
  outcome: ProcessSandboxOutcome,
  elapsed: number
): ProcessSandboxFrame {
  // 这一轮走到哪一步为止：做完是最后一步，另外两种是停下或失败的那一步。
  const lastIndex =
    outcome === 'done'
      ? scenario.steps.length - 1
      : outcome === 'error'
        ? scenario.failure.at
        : scenario.runningAt

  const steps: ConversationProcessStep[] = []
  // 走到 lastIndex 这一步演完的时刻。
  let endsAt = 0

  scenario.steps.forEach((step, index) => {
    const startsAt = endsAt
    if (index <= lastIndex) {
      endsAt += stepDuration(step)
    }

    if (index > lastIndex || elapsed < startsAt) {
      // 还没轮到：事先已知的步骤先列出来，别的到时候才出现。
      if (scenario.planned) {
        steps.push({ id: step.id, title: step.pending ?? step.running, status: 'pending' })
      }
    } else if (elapsed < endsAt || (index === lastIndex && outcome === 'running')) {
      steps.push(runningStep(step, elapsed - startsAt))
    } else if (index === lastIndex && outcome === 'error') {
      steps.push({
        id: step.id,
        title: scenario.failure.title,
        status: 'error',
        detail: { type: 'text', text: scenario.failure.reason },
        defaultOpen: true,
      })
    } else {
      steps.push({
        id: step.id,
        title: step.done,
        status: 'done',
        description: step.description,
        detail: step.detail,
        defaultOpen: step.defaultOpen,
      })
    }
  })

  if (outcome === 'running') {
    return {
      process: { title: scenario.summary.running, status: 'running', steps },
      reply: '',
      isReplying: false,
      settled: elapsed >= endsAt,
    }
  }

  // 步骤都有了结果之后，助手开始回复。
  const stepsFinished = elapsed >= endsAt
  const fullReply = outcome === 'done' ? scenario.answer : scenario.failure.reply
  const reply = stepsFinished
    ? fullReply.slice(0, Math.floor((elapsed - endsAt) / REPLY_CHAR_MS))
    : ''

  return {
    process: {
      title: stepsFinished ? scenario.summary[outcome] : scenario.summary.running,
      status: stepsFinished ? outcome : 'running',
      steps,
    },
    reply,
    isReplying: stepsFinished && reply.length < fullReply.length,
    settled: stepsFinished && reply.length === fullReply.length,
  }
}
