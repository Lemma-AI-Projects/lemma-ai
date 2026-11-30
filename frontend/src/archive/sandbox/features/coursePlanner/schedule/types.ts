import type { CourseSchedule } from '@/archive/sandbox/features/home'
import type {
  CourseOutline,
  LessonMarkerStyle,
  OutlineChapter,
  OutlineLesson,
  OutlinePhase,
  OutlineProgress,
  OutlineUnit,
} from '../outline/types'

// 建课时「排日程」这一步的前端视图模型，目前只服务沙盒里的方案对比。
//
// 后端的试排接口还没接。接入真实数据时以交接单为准重新映射，不要把这里的形态当成契约。

/** 别的课已经排在某一天的一件事。 */
export interface ScheduleExistingItem {
  courseTitle: string
  title: string
  /** 份量：这件事有几个知识点。 */
  weight: number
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

/** 试排的结果。确认之前只是预览，不写进日程。 */
export interface CourseSchedulePreview {
  /** 每节课排在哪天，按课表顺序。 */
  lessons: ScheduledLesson[]
  /** 周期的最后一天；周期不限时是 null。 */
  endDate: Date | null
  /** 加上这门课之后，一天的份量超过舒适量的日子（yyyy-MM-dd）。 */
  crowdedDayKeys: string[]
}

/** 先排日子，排完待确认。 */
export type SchedulePhase = 'planning' | 'ready'

/** 所有方案卡片共用的入参：同一份数据、同一个阶段，只是呈现方式不同。 */
export interface CourseScheduleCardProps {
  title: string
  outline: CourseOutline
  today: Date
  /** 排期计划：每周哪几天学、一共排多久。 */
  plan: CourseSchedule
  onPlanChange: (plan: CourseSchedule) => void
  preview: CourseSchedulePreview
  existingLoad: ScheduleExistingLoad
  phase: SchedulePhase
  /** 排日子时已经有日子的课数（按课表顺序），最后一节是正在排的；就绪后忽略。 */
  datedLessonCount: number
  lessonMarker?: LessonMarkerStyle
  onCancel?: () => void
  onConfirm?: () => void
  /** 日程单独一张卡片时：这门课先不排进日程。 */
  onSkip?: () => void
}

/**
 * 第二轮方案卡片共用的入参。和第一轮的区别：没有「排日子中」这个阶段。
 *
 * 后端的试排是一次请求、一次返回全部日期，没有「排到一半」。所以卡片只认课程生成本身的阶段
 * （和「知识地图与课表」的卡片同一套），日期跟着编排好的课表一起到，到了就全部显示。
 */
export interface CourseScheduleFlowCardProps {
  title: string
  outline: CourseOutline
  /** 课程生成到哪一步了。 */
  phase: OutlinePhase
  progress: OutlineProgress
  today: Date
  /** 排期计划：每周哪几天学、一共排多久。 */
  plan: CourseSchedule
  onPlanChange: (plan: CourseSchedule) => void
  /** 试排的结果，一次给全；还没到的时候是 null，这时卡片还不算就绪。 */
  preview: CourseSchedulePreview | null
  existingLoad: ScheduleExistingLoad
  lessonMarker?: LessonMarkerStyle
  onEdit?: () => void
  onCancel?: () => void
  onConfirm?: () => void
  /** 日程单独一张卡片时：这门课先不排进日程。 */
  onSkip?: () => void
}
