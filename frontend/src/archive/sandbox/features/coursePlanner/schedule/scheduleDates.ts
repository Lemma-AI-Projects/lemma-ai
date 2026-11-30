import {
  addDays,
  format,
  getDay,
  isSameDay,
  isSameMonth,
  startOfWeek,
} from 'date-fns'

import { WEEKDAY_OPTIONS, type Weekday } from '@/archive/sandbox/features/home'
import type {
  CourseSchedulePreview,
  ScheduleExistingLoad,
  ScheduledLesson,
} from './types'

// 「排日程」卡片里和日期有关的小工具：怎么写一个日子，怎么把课按天、按周归拢。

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

/** 周三；今天写成「今天」。 */
export function formatWeekday(date: Date, today: Date): string {
  return isSameDay(date, today) ? '今天' : WEEKDAY_OPTIONS[weekdayOf(date)].label
}

/** 12月2日 周三 */
export function formatDay(date: Date, today: Date): string {
  return `${formatMonthDay(date)} ${formatWeekday(date, today)}`
}

/** 一段日子：同一天只写一次，同一个月不重复写月份。 */
export function formatDayRange(first: Date, last: Date): string {
  if (isSameDay(first, last)) {
    return formatMonthDay(first)
  }
  return `${formatMonthDay(first)} – ${
    isSameMonth(first, last) ? format(last, 'd日') : formatMonthDay(last)
  }`
}

/** 一周从周一开始。 */
export function startOfScheduleWeek(date: Date): Date {
  return startOfWeek(date, { weekStartsOn: 1 })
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

/** 排了课的一周。 */
export interface ScheduleWeek {
  key: string
  /** 第几周，从这门课开始的那一周数起。 */
  number: number
  monday: Date
  days: ScheduleDay[]
}

/** 把排了课的日子按周归拢；一节课都没有的周不出现。 */
export function groupDaysByWeek(days: readonly ScheduleDay[], start: Date): ScheduleWeek[] {
  const firstMonday = startOfScheduleWeek(start)
  const weeks: ScheduleWeek[] = []
  for (const day of days) {
    const monday = startOfScheduleWeek(day.date)
    const key = scheduleDayKey(monday)
    const last = weeks[weeks.length - 1]
    if (last && last.key === key) {
      last.days.push(day)
    } else {
      weeks.push({
        key,
        number:
          Math.round((monday.getTime() - firstMonday.getTime()) / (7 * 24 * 3600 * 1000)) + 1,
        monday,
        days: [day],
      })
    }
  }
  return weeks
}

/** 从 `start` 那一周的周一到 `end` 那一周的周日，一周一行。 */
export function listCalendarWeeks(start: Date, end: Date): Date[][] {
  const weeks: Date[][] = []
  for (let monday = startOfScheduleWeek(start); monday <= end; monday = addDays(monday, 7)) {
    weeks.push(Array.from({ length: 7 }, (_, index) => addDays(monday, index)))
  }
  return weeks
}

/** 这门课排到哪天为止（最后一节课那天）；一节课都没有时是 null。 */
export function getFinishDate(preview: CourseSchedulePreview): Date | null {
  return preview.lessons[preview.lessons.length - 1]?.date ?? null
}

/**
 * 给排出来的结果配一句说明，最多一句：
 * - 有几天排得偏满时，说有几天、怎么能松一些；
 * - 否则，这段时间的学习日里还有别的课时，说是哪几天、哪门课，以及排的时候避开了没有。
 * 没什么可说的时候是 null。
 */
export function describeSchedule(
  preview: CourseSchedulePreview,
  existingLoad: ScheduleExistingLoad,
  studyWeekdays: readonly Weekday[]
): string | null {
  const finish = getFinishDate(preview)
  if (!finish) {
    return null
  }
  if (preview.crowdedDayKeys.length > 0) {
    return `这样排有 ${preview.crowdedDayKeys.length} 天偏满，多选几天或者放宽周期会松一些。`
  }

  const start = preview.lessons[0].date
  const lessonDayKeys = new Set(preview.lessons.map((item) => scheduleDayKey(item.date)))
  const busyWeekdays = new Set<Weekday>()
  const courseTitles = new Set<string>()
  let overlapped = false
  for (let day = start; day <= finish; day = addDays(day, 1)) {
    const items = existingLoad.get(scheduleDayKey(day))
    // 不是学习日的日子本来就不会排课，谈不上避开。
    if (!items || items.length === 0 || !studyWeekdays.includes(weekdayOf(day))) {
      continue
    }
    busyWeekdays.add(weekdayOf(day))
    for (const item of items) {
      courseTitles.add(item.courseTitle)
    }
    if (lessonDayKeys.has(scheduleDayKey(day))) {
      overlapped = true
    }
  }
  if (busyWeekdays.size === 0) {
    return null
  }

  const weekdays = WEEKDAY_OPTIONS.filter((option) => busyWeekdays.has(option.value))
    .map((option) => option.label)
    .join('、')
  const courses = [...courseTitles].map((title) => `《${title}》`).join('、')
  return `${weekdays}还有${courses}，排的时候${overlapped ? '尽量避开了' : '避开了'}。`
}
