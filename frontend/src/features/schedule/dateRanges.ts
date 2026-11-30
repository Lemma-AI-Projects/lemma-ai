import { addDays, differenceInCalendarDays, format, parseISO } from 'date-fns'

/** 日程的两个按日期查的接口，一次最多查这么多天（含两头）。 */
export const MAX_RANGE_DAYS = 366

/**
 * 把 [start, end]（yyyy-MM-dd，含两头）切成首尾相接的几段，每段不超过 maxDays 天。
 * end 早于 start 时没有段。
 */
export function splitDateRange(
  start: string,
  end: string,
  maxDays: number = MAX_RANGE_DAYS
): { start: string; end: string }[] {
  const last = parseISO(end)
  const ranges: { start: string; end: string }[] = []
  for (let from = parseISO(start); differenceInCalendarDays(last, from) >= 0; ) {
    const to = addDays(from, maxDays - 1)
    const segmentEnd = differenceInCalendarDays(last, to) < 0 ? last : to
    ranges.push({ start: format(from, 'yyyy-MM-dd'), end: format(segmentEnd, 'yyyy-MM-dd') })
    from = addDays(segmentEnd, 1)
  }
  return ranges
}
