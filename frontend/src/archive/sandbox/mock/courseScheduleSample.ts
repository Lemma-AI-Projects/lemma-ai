import { addDays, format, startOfWeek } from 'date-fns'

import type { ScheduleExistingItem } from '@/archive/sandbox/features/coursePlanner/schedule/types'

// [sandbox] 「排日程」方案对比用的样例：用户同时在学另一门课《大学物理入门》，
// 从本周起三周，每个周二、周四各有一节（3 个知识点）。
// 日期都相对「今天」生成，所以哪天打开，今天之后都有内容；今天之前的不算。

const OTHER_COURSE_TITLE = '大学物理入门'
const OTHER_COURSE_LESSONS = [
  '质点运动学',
  '牛顿运动定律',
  '功与能',
  '动量守恒',
  '刚体的转动',
  '简谐振动',
]
// 周二、周四（周一为 0）。
const OTHER_COURSE_WEEKDAYS = [1, 3]
const OTHER_COURSE_LESSON_WEIGHT = 3

/** 日程里已有的事，按日期（yyyy-MM-dd）查。 */
export function getCourseScheduleSampleLoad(
  today: Date
): Map<string, ScheduleExistingItem[]> {
  const monday = startOfWeek(today, { weekStartsOn: 1 })
  const load = new Map<string, ScheduleExistingItem[]>()
  OTHER_COURSE_LESSONS.forEach((title, index) => {
    const week = Math.floor(index / OTHER_COURSE_WEEKDAYS.length)
    const weekday = OTHER_COURSE_WEEKDAYS[index % OTHER_COURSE_WEEKDAYS.length]
    const day = addDays(monday, week * 7 + weekday)
    if (day >= today) {
      load.set(format(day, 'yyyy-MM-dd'), [
        { courseTitle: OTHER_COURSE_TITLE, title, weight: OTHER_COURSE_LESSON_WEIGHT },
      ])
    }
  })
  return load
}
