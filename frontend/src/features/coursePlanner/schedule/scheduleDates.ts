import { addDays, format, getDay, isSameDay, startOfWeek } from 'date-fns'

import { WEEKDAY_OPTIONS, type Weekday } from '@/features/home'
import type { CourseScheduleResult, ScheduledLesson } from './types'

// 日程视图里和日期有关的小工具：怎么写一个日子，怎么把课按天归拢、把日子按周排开。

export function scheduleDayKey(date: Date): string {
  return format(date, 'yyyy-MM-dd')
}

/** 星期几，周一为 0。 */
export function weekdayOf(date: Date): Weekday {
  return ((getDay(date) + 6) % 7) as Weekday
}

/** 12月2日 */
export function formatMonthDay(date: Date): string {
  return format(date, 'M月d日')
}

/** 12月2日 周三；今天写成「12月2日 今天」。 */
export function formatDay(date: Date, today: Date): string {
  const weekday = isSameDay(date, today) ? '今天' : WEEKDAY_OPTIONS[weekdayOf(date)].label
  return `${formatMonthDay(date)} ${weekday}`
}

/** 排了课的一天。 */
export interface ScheduleDay {
  key: string
  date: Date
  lessons: ScheduledLesson[]
}

/** 把课按天归拢，按日期先后。 */
export function groupLessonsByDay(lessons: readonly ScheduledLesson[]): ScheduleDay[] {
  const days: ScheduleDay[] = []
  for (const item of lessons) {
    const key = scheduleDayKey(item.date)
    const last = days[days.length - 1]
    if (last && last.key === key) {
      last.lessons.push(item)
    } else {
      days.push({ key, date: item.date, lessons: [item] })
    }
  }
  return days
}

/** 从 `start` 那一周的周一到 `end` 那一周的周日，一周一行。 */
export function listCalendarWeeks(start: Date, end: Date): Date[][] {
  const weeks: Date[][] = []
  for (
    let monday = startOfWeek(start, { weekStartsOn: 1 });
    monday <= end;
    monday = addDays(monday, 7)
  ) {
    weeks.push(Array.from({ length: 7 }, (_, index) => addDays(monday, index)))
  }
  return weeks
}

/** 这门课排到哪天为止（最后一节课那天）；一节课都没有时是 null。 */
export function getFinishDate(schedule: CourseScheduleResult): Date | null {
  return schedule.lessons[schedule.lessons.length - 1]?.date ?? null
}
