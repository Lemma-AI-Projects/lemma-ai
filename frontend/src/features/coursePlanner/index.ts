// 建课卡片 feature 的公共入口。其他 feature 与页面从这里引用（rules 第三章）。
export {
  CourseResultCard,
  type CourseResultCardState,
  type CourseResultCollapsedVariant,
} from './schedule/CourseResultCard'
export type {
  CourseOutline,
  OutlineChapter,
  OutlineKnowledgePoint,
  OutlineLesson,
  OutlinePrerequisite,
  OutlineUnit,
} from './outline/types'
export type {
  CourseScheduleResult,
  ScheduleExistingItem,
  ScheduleExistingLoad,
  ScheduledLesson,
} from './schedule/types'
