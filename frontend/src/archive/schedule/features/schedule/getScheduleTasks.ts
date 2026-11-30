import { addDays, format, isBefore, startOfDay } from 'date-fns'

import { scheduleTasks, type ScheduleTaskTag } from '@/archive/schedule/mock/scheduleTasks'

// 任务所属的课程。
export interface ScheduleCourse {
  id: string
  title: string
}

export interface ScheduleTask {
  id: string
  title: string
  description: string
  course: ScheduleCourse
  tags: readonly ScheduleTaskTag[]
  date: Date
  dueDateLabel: string
  minutes: number
  commentCount: number
  progress: { completed: number; total: number }
  /** 0..1 */
  progressRatio: number
  /** 日期已过且没做完 */
  overdue: boolean
}

export function dayKey(date: Date): string {
  return format(date, 'yyyy-MM-dd')
}

export function getScheduleTasks(today: Date): ScheduleTask[] {
  const base = startOfDay(today)
  return scheduleTasks.map((task) => {
    const date = addDays(base, task.dayOffset)
    const { completed, total } = task.progress
    const progressRatio = total > 0 ? Math.min(completed / total, 1) : 0
    return {
      id: task.id,
      title: task.title,
      description: task.description,
      course: task.course,
      tags: task.tags,
      date,
      dueDateLabel: format(date, 'MMM d'),
      minutes: task.minutes,
      commentCount: task.commentCount,
      progress: task.progress,
      progressRatio,
      overdue: isBefore(date, base) && progressRatio < 1,
    }
  })
}

// `after` 这一天之后最近的一个有任务的日子里的任务；没有是 null。
export function findNextTasks(
  tasksByDay: ReadonlyMap<string, readonly ScheduleTask[]>,
  after: Date
): readonly ScheduleTask[] | null {
  let next: readonly ScheduleTask[] | null = null
  for (const tasks of tasksByDay.values()) {
    const date = tasks[0]?.date
    if (date && date > after && (next === null || date < next[0].date)) {
      next = tasks
    }
  }
  return next
}

export function groupTasksByDay(tasks: readonly ScheduleTask[]): Map<string, ScheduleTask[]> {
  const groups = new Map<string, ScheduleTask[]>()
  for (const task of tasks) {
    const key = dayKey(task.date)
    const group = groups.get(key)
    if (group) group.push(task)
    else groups.set(key, [task])
  }
  return groups
}
