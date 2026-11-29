import type {
  CourseSchedulePreview,
  SchedulePhase,
  ScheduledLesson,
} from './types'

/** 排日子排到哪了。 */
export interface RevealedSchedule {
  /** 已经落到日历上的课（含正在排的那节）；排完就是全部。 */
  lessons: readonly ScheduledLesson[]
  /** 正在排的那节课；排完之后没有。 */
  activeLesson: ScheduledLesson | undefined
}

/** 排日子时按课表顺序一节一节地排：前 `datedLessonCount` 节已经落下，最后一节是正在排的。 */
export function revealSchedule(
  preview: CourseSchedulePreview,
  phase: SchedulePhase,
  datedLessonCount: number
): RevealedSchedule {
  if (phase === 'ready') {
    return { lessons: preview.lessons, activeLesson: undefined }
  }
  const lessons = preview.lessons.slice(0, datedLessonCount)
  return { lessons, activeLesson: lessons[lessons.length - 1] }
}
