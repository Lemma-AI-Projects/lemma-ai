import { readErrorCode, readErrorStatus } from '@/lib/apiErrors'
import type { BuildError, BuildStep } from './courseBuildApi'

// 建课页上新加的文字，都在这里。

export const BUILD_STATUS_TEXT = {
  submitting: '正在提交…',
  intake: '正在读你的话…',
  followup: '正在准备第二轮问题…',
  connectionLost: '连接不上，正在重试…',
  retrying: '正在重试…',
  loading: '加载中…',
} as const

export const BUILD_PAGE_TEXT = {
  notFound: '课程不存在或已删除',
  loadFailed: '加载失败',
  retry: '重试',
  backHome: '回首页',
  deleteCourse: '删除课程',
} as const

export const QUESTIONNAIRE_SUBMIT_FAILED_TEXT = '没有交上去，请再点一次「提交」。'

const STEP_LABEL: Partial<Record<BuildStep, string>> = {
  intake: '读你的话',
  followup: '准备第二轮问题',
  draw_map: '梳理知识地图',
  cross_check_map: '梳理知识地图',
  arrange_syllabus: '编排课表',
}

const FAILURE_REASON: Record<string, string> = {
  ai_timeout: 'AI 超时了。',
  ai_rate_limited: 'AI 现在太忙了。',
  ai_output_rejected: 'AI 交出的内容没有通过检查。',
  stalled: '它中途停住了。',
  enqueue_failed: '它没有跑起来。',
  not_started: '它没有跑起来。',
}

/** 某个 AI 步骤失败了：「{步骤}没有完成：{原因}」。 */
export function describeBuildFailure(step: BuildStep, error: BuildError | null): string {
  const label = STEP_LABEL[step] ?? '这一步'
  const reason = (error && FAILURE_REASON[error.code]) ?? '出了点问题。'
  return `${label}没有完成：${reason}`
}

/** 首页发来的话没交上去：说明，和该给的按钮（重试，还是回首页重新设置）。 */
export function describeStartError(error: unknown): { text: string; action: 'retry' | 'home' } {
  const code = readErrorCode(error)
  if (code === 'deadline_not_after_today') {
    return { text: '截止日期要晚于今天，请回首页重新设置排期。', action: 'home' }
  }
  if (code === 'resource_busy') {
    return { text: '日程正忙，这次没有提交成功。', action: 'retry' }
  }
  // 别的 422 是请求体的形状不对，重发一次也一样。
  return { text: '没有提交成功。', action: readErrorStatus(error) === 422 ? 'home' : 'retry' }
}

/** 确认没有成功。什么都没变，再点一次「确认」。 */
export function describeConfirmError(error: unknown): string {
  return readErrorCode(error) === 'resource_busy'
    ? '日程正忙，这次没有确认成功，请再点一次「确认」。'
    : '没有确认成功，请再试一次。'
}

/** 问卷交卷时这两种错误不用报给用户：别的标签页已经交了，重新读一次就跟上了。 */
export function isStaleRoundError(error: unknown): boolean {
  const code = readErrorCode(error)
  return code === 'round_already_submitted' || code === 'step_mismatch'
}
