import type { OutlineChapter, OutlineLesson, OutlineUnit } from '../outline/types'

// 建课最后一步「排日程」的前端视图模型。
//
// 前端还没有接建课接口。接入真实数据时以交接单为准重新映射，不要把这里的形态当成契约。

/** 别的课已经排在某一天的一件事。 */
export interface ScheduleExistingItem {
  courseTitle: string
  title: string
}

/** 日程里已有的事，按日期（yyyy-MM-dd）查。 */
export type ScheduleExistingLoad = ReadonlyMap<string, readonly ScheduleExistingItem[]>

/** 一节课和它排在哪天。 */
export interface ScheduledLesson {
  lesson: OutlineLesson
  unit: OutlineUnit
  chapter: OutlineChapter
  date: Date
}

/** 排好的日程。 */
export interface CourseScheduleResult {
  /** 每节课排在哪天，按课表顺序。 */
  lessons: ScheduledLesson[]
  /** 周期的最后一天；周期不限时是 null。 */
  endDate: Date | null
}
