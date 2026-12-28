/**
 * Studio 内的时间展示工具。
 *
 * 所有时间戳都来自真实后端（`createdAt` / `updatedAt`），解析失败时回退为
 * 空串而不是显示假时间。
 */

function parseDate(value: string): Date | null {
  if (!value) return null
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? null : date
}

/** 对话消息行内使用：`MM-DD HH:mm`（本地时区）。 */
export function formatStudioTimestamp(value: string): string {
  const date = parseDate(value)
  if (!date) return ''
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  const hour = String(date.getHours()).padStart(2, '0')
  const minute = String(date.getMinutes()).padStart(2, '0')
  return `${month}-${day} ${hour}:${minute}`
}

/** 仅 `HH:mm`（本地时区），用于流式中的临时消息时间戳。 */
export function formatStudioClock(date: Date = new Date()): string {
  const hour = String(date.getHours()).padStart(2, '0')
  const minute = String(date.getMinutes()).padStart(2, '0')
  return `${hour}:${minute}`
}

/** 卡片 / 列表使用的中文相对时间（“刚刚” / “3 分钟前” / “2 天前”）。 */
export function formatStudioRelativeTime(
  value: string,
  now: Date = new Date()
): string {
  const date = parseDate(value)
  if (!date) return ''
  const diffMs = now.getTime() - date.getTime()
  if (diffMs < 60_000) return '刚刚'
  const diffMinutes = Math.floor(diffMs / 60_000)
  if (diffMinutes < 60) return `${diffMinutes} 分钟前`
  const diffHours = Math.floor(diffMinutes / 60)
  if (diffHours < 24) return `${diffHours} 小时前`
  const diffDays = Math.floor(diffHours / 24)
  if (diffDays < 30) return `${diffDays} 天前`
  return formatStudioTimestamp(value)
}
