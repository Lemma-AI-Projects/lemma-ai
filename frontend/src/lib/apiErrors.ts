import { isAxiosError } from 'axios'

/**
 * 后端业务错误的错误码：HTTP 响应体的 `detail` 是一个字符串时就是它
 * （如 `resource_busy`、`round_already_submitted`）。请求体形状不对时 `detail`
 * 是 FastAPI 的校验明细数组，那不是错误码，返回 null。
 */
export function readErrorCode(error: unknown): string | null {
  if (!isAxiosError(error)) return null
  const detail: unknown = (error.response?.data as { detail?: unknown } | undefined)?.detail
  return typeof detail === 'string' ? detail : null
}

/** HTTP 状态码；请求根本没到后端（断网、跨域失败）时是 null。 */
export function readErrorStatus(error: unknown): number | null {
  return isAxiosError(error) ? (error.response?.status ?? null) : null
}

/**
 * 读取类请求的重试规则：等锁超时（409 resource_busy）再试至多 3 次，
 * 其余 4xx 不重试，网络错误和 5xx 再试一次。
 */
export function retryBusyOrServerError(failureCount: number, error: unknown): boolean {
  if (readErrorCode(error) === 'resource_busy') return failureCount < 3
  const status = readErrorStatus(error)
  if (status !== null && status < 500) return false
  return failureCount < 1
}
