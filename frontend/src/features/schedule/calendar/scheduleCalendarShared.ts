import { useState } from 'react'
import { addDays, format, startOfMonth, startOfWeek } from 'date-fns'

import type { ScheduleCourse, ScheduleTask } from '../getScheduleTasks'

// 月历各个部分共用的约定和小工具。

// 日程页交给月历的东西。
export interface ScheduleCalendarProps {
  today: Date
  tasksByDay: ReadonlyMap<string, readonly ScheduleTask[]>
  selectedDate: Date
  onSelectDate: (date: Date) => void
}

// 进度的三种颜色：做完的部分、还没做的部分、过了日子还没做完的部分。
export const CALENDAR_DONE_COLOR = '#10b981'
export const CALENDAR_TRACK_COLOR = '#e4e4e7'
export const CALENDAR_OVERDUE_COLOR = '#fca5a5'

// 一个月的格子：固定六周，每周从周一开始，前后用邻月的日子补齐，翻月时行数不变。
export function getMonthWeeks(month: Date): Date[][] {
  const firstMonday = startOfWeek(startOfMonth(month), { weekStartsOn: 1 })
  return Array.from({ length: 6 }, (_, week) =>
    Array.from({ length: 7 }, (_, day) => addDays(firstMonday, week * 7 + day))
  )
}

// 一个任务在日历里的三种状态。日历只看「做完没有」，不看要花多久。
type ScheduleTaskStatus = 'done' | 'active' | 'todo'

export function getTaskStatus(task: ScheduleTask): ScheduleTaskStatus {
  if (task.progressRatio >= 1) {
    return 'done'
  }
  return task.progressRatio > 0 ? 'active' : 'todo'
}

// 读屏读到某一天时说的话：完整的日期，后面跟这天有几件事。
export function describeDay(day: Date, taskCount: number): string {
  const date = format(day, 'EEEE, MMMM d, yyyy')
  if (taskCount === 0) {
    return date
  }
  return `${date}, ${taskCount} ${taskCount === 1 ? 'task' : 'tasks'}`
}

// 日历当前显示的那一段（一个月）的起点。
// 平时由日历自己翻；选中的日期变了（点了邻月的日子、左栏点了下一个有任务的日子）而且不在
// 这一段里时，跟着跳过去。`unitStart` 要传模块级的函数，例如 startOfMonth。
export function useFollowSelectedDate(
  selectedDate: Date,
  unitStart: (date: Date) => Date
) {
  const [anchor, setAnchor] = useState(() => unitStart(selectedDate))
  const [followed, setFollowed] = useState(selectedDate)

  if (followed.getTime() !== selectedDate.getTime()) {
    setFollowed(selectedDate)
    const next = unitStart(selectedDate)
    if (next.getTime() !== anchor.getTime()) {
      setAnchor(next)
    }
  }

  return [anchor, setAnchor] as const
}

// 所有任务里出现过的课程，按第一次出现的先后。
function listCourses(
  tasksByDay: ReadonlyMap<string, readonly ScheduleTask[]>
): ScheduleCourse[] {
  const courses = new Map<string, ScheduleCourse>()
  for (const tasks of tasksByDay.values()) {
    for (const task of tasks) {
      if (!courses.has(task.course.id)) {
        courses.set(task.course.id, task.course)
      }
    }
  }
  return [...courses.values()]
}

// 几件事里做完了几件。
export interface TaskTally {
  total: number
  done: number
}

// 一个月的键，例如 2026-11。
export function monthKey(date: Date): string {
  return format(date, 'yyyy-MM')
}

// 每个月有几件事、做完了几件。传了 `course` 就只算这门课的。
export function summarizeMonths(
  tasksByDay: ReadonlyMap<string, readonly ScheduleTask[]>,
  course: string | null = null
): Map<string, TaskTally> {
  const summaries = new Map<string, TaskTally>()
  for (const tasks of tasksByDay.values()) {
    for (const task of tasks) {
      if (course !== null && task.course.id !== course) {
        continue
      }
      const key = monthKey(task.date)
      const summary = summaries.get(key) ?? { total: 0, done: 0 }
      summary.total += 1
      if (getTaskStatus(task) === 'done') {
        summary.done += 1
      }
      summaries.set(key, summary)
    }
  }
  return summaries
}

// 一门课在某个月里有几件事、做完了几件。
export interface CourseSummary extends TaskTally {
  course: ScheduleCourse
}

// 每门课在 `month` 这个月里的进度。课程的先后不随月份变，这个月没有安排的课也列出来。
export function summarizeCourses(
  tasksByDay: ReadonlyMap<string, readonly ScheduleTask[]>,
  month: Date
): CourseSummary[] {
  const key = monthKey(month)
  const summaries = new Map<string, CourseSummary>(
    listCourses(tasksByDay).map((course) => [course.id, { course, total: 0, done: 0 }])
  )
  for (const tasks of tasksByDay.values()) {
    for (const task of tasks) {
      const summary = summaries.get(task.course.id)
      if (!summary || monthKey(task.date) !== key) {
        continue
      }
      summary.total += 1
      if (getTaskStatus(task) === 'done') {
        summary.done += 1
      }
    }
  }
  return [...summaries.values()]
}

// 几门课加起来的进度（「全部课程」那一项用）。
export function sumTallies(tallies: readonly TaskTally[]): TaskTally {
  return tallies.reduce<TaskTally>(
    (sum, tally) => ({ total: sum.total + tally.total, done: sum.done + tally.done }),
    { total: 0, done: 0 }
  )
}

// 做完了百分之几；一件事都没有时是 0。
export function tallyPercent({ done, total }: TaskTally): number {
  return total > 0 ? (done / total) * 100 : 0
}
