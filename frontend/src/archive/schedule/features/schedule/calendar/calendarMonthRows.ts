// 月份栏（一个月一行的那种侧栏）共用的尺寸和算法。

// 一行的高度、行与行之间的缝（和 h-8、gap-0.5 对应）。
export const MONTH_ROW_HEIGHT = 32
export const MONTH_ROW_GAP = 2
// 相邻两行的顶边隔多远。
export const MONTH_ROW_PITCH = MONTH_ROW_HEIGHT + MONTH_ROW_GAP

// 这么高的一栏里放得下几整行（至少一行）。
export function getVisibleMonthRows(height: number): number {
  return Math.max(Math.floor((height + MONTH_ROW_GAP) / MONTH_ROW_PITCH), 1)
}

// 把第 `index` 行放到中间时，这一栏最上面露出来的是第几行。
export function getCenteredTopRow(index: number, visibleRows: number, rowCount: number): number {
  return Math.min(
    Math.max(index - Math.floor((visibleRows - 1) / 2), 0),
    Math.max(rowCount - visibleRows, 0)
  )
}
