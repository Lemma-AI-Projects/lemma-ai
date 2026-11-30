import { format, max, parseISO } from 'date-fns'

import type { CourseSchedule, Weekday } from '@/features/home'
import type { PlacedTask } from '@/features/schedule'
import type { CourseOutline } from '../outline/types'
import type {
  CourseScheduleResult,
  ScheduleExistingItem,
  ScheduleExistingLoad,
  ScheduledLesson,
} from '../schedule/types'
import type { CourseScheduleData } from './courseBuildApi'

/**
 * 今天是几号（yyyy-MM-dd）。后端没有时区的写入入口，所有人都按 Asia/Shanghai 算
 * 「今天」，页面跟着它算，月历的起点和后端排课的起点才对得上。
 */
export function shanghaiToday(now: Date): string {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(now)
  const part = (type: string) => parts.find((item) => item.type === type)?.value ?? ''
  return `${part('year')}-${part('month')}-${part('day')}`
}

export interface BuildCalendar {
  plan: CourseSchedule
  schedule: CourseScheduleResult
  /** 月历铺到哪天（yyyy-MM-dd）：周期的最后一天和最后一节课里较晚的那天。 */
  lastDay: string
}

/**
 * 这门课的日程换成月历用的样子。不排期、或者有计划但还没有排进日程，都是 null：
 * 卡片上只有知识地图和课表。
 */
export function toBuildCalendar(
  data: CourseScheduleData,
  outline: CourseOutline
): BuildCalendar | null {
  if (data.plan === null || data.lessons.length === 0) {
    return null
  }
  const placeOf = new Map<string, Omit<ScheduledLesson, 'date'>>()
  for (const chapter of outline.chapters) {
    for (const unit of chapter.units) {
      for (const lesson of unit.lessons) {
        placeOf.set(lesson.id, { chapter, unit, lesson })
      }
    }
  }
  const lessons: ScheduledLesson[] = [...data.lessons]
    .sort((left, right) => left.number - right.number)
    .flatMap((item) => {
      const place = placeOf.get(item.lessonId)
      return place ? [{ ...place, date: parseISO(item.plannedDate) }] : []
    })
  if (lessons.length === 0) {
    return null
  }
  // 结束日之前没上完的课会排到结束日之后，月历要铺到最后一节课。
  const finish = max(lessons.map((item) => item.date))
  const endDate = data.periodEnd === null ? null : max([parseISO(data.periodEnd), finish])
  return {
    plan: {
      weekdays: data.plan.weekdays as Weekday[],
      period: data.plan.period,
      endDate: data.plan.endDate,
    },
    schedule: { lessons, endDate },
    lastDay: format(endDate ?? finish, 'yyyy-MM-dd'),
  }
}

/**
 * 别的课的任务标题是一整句「课程名 · 第 N 课 课的标题」，卡片要把课程名和课分开写。
 * 先按课程名去掉开头；对不上就在第一个「 · 」处切；再不行，课程名写「其他课程」。
 */
export function splitTaskTitle(
  title: string,
  courseName: string | undefined
): ScheduleExistingItem {
  const separator = ' · '
  if (courseName && title.startsWith(`${courseName}${separator}`)) {
    return { courseTitle: courseName, title: title.slice(courseName.length + separator.length) }
  }
  const at = title.indexOf(separator)
  if (at > 0) {
    return { courseTitle: title.slice(0, at), title: title.slice(at + separator.length) }
  }
  return { courseTitle: '其他课程', title }
}

/** 日程里已有的别的事，按日子归拢；这门课自己的任务不算。 */
export function toExistingLoad(
  tasks: readonly PlacedTask[],
  courseId: string,
  courseNames: ReadonlyMap<string, string>
): ScheduleExistingLoad {
  const load = new Map<string, ScheduleExistingItem[]>()
  for (const task of tasks) {
    if (task.source.kind === 'course' && task.source.id === courseId) continue
    const item = splitTaskTitle(task.title, courseNames.get(task.source.id))
    const day = load.get(task.plannedDate)
    if (day) day.push(item)
    else load.set(task.plannedDate, [item])
  }
  return load
}
