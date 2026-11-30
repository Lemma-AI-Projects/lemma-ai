import { BUILD_STATUS_TEXT, describeBuildFailure } from './buildTexts'
import type { BuildRound, BuildStep, CourseBuild } from './courseBuildApi'

/**
 * 建课页消息流里的一条。整条消息流都由建课状态拼出来，前端不另存：
 * 刷新、换一个标签页、过几天回来，看到的都一样。
 */
export type BuildStreamItem =
  | { kind: 'request'; text: string }
  | { kind: 'status'; key: string; text: string }
  | { kind: 'failure'; key: string; step: BuildStep; text: string; problems: string[] }
  | { kind: 'receipt'; round: BuildRound }
  /** 知识地图与课表的卡片，或建完之后那张一门课的全貌。 */
  | { kind: 'cards' }

const CARD_STEPS: readonly BuildStep[] = [
  'draw_map',
  'cross_check_map',
  'arrange_syllabus',
  'review',
  'done',
]

/** 建课走到这些步骤时，消息流的最后是卡片。 */
export function isCardStep(step: BuildStep): boolean {
  return CARD_STEPS.includes(step)
}

function failure(build: CourseBuild): BuildStreamItem {
  return {
    kind: 'failure',
    key: `failure-${build.step}`,
    step: build.step,
    text: describeBuildFailure(build.step, build.error),
    problems: build.error?.problems ?? [],
  }
}

/**
 * 按固定的先后排出消息流：用户说的话；读原话的进度；第一轮的回执；写第二轮的进度；
 * 第二轮的回执；卡片。问卷本身不在消息流里，它贴在底部。
 * connectionLost：轮询的请求失败了（断网、后端出错），还在重试。
 */
export function buildStreamItems(
  build: CourseBuild,
  { connectionLost = false }: { connectionLost?: boolean } = {}
): BuildStreamItem[] {
  const items: BuildStreamItem[] = [{ kind: 'request', text: build.originalRequest }]
  const running = build.status === 'running'

  const progressOf = (step: 'intake' | 'followup') => {
    if (build.step !== step) return
    if (build.status === 'failed') {
      items.push(failure(build))
    } else if (running) {
      items.push({
        kind: 'status',
        key: `status-${step}`,
        text: connectionLost ? BUILD_STATUS_TEXT.connectionLost : BUILD_STATUS_TEXT[step],
      })
    }
  }
  const receiptOf = (round: number) => {
    const submitted = build.submittedRounds.find((item) => item.round === round)
    if (submitted) items.push({ kind: 'receipt', round: submitted })
  }

  progressOf('intake')
  receiptOf(1)
  progressOf('followup')
  receiptOf(2)

  if (isCardStep(build.step)) {
    if (build.status === 'failed') {
      items.push(failure(build))
    } else {
      items.push({ kind: 'cards' })
      if (running && connectionLost) {
        items.push({ kind: 'status', key: 'status-connection', text: BUILD_STATUS_TEXT.connectionLost })
      }
    }
  }
  return items
}
