// 首页 feature 的公共入口。其他 feature 只能从这里引用（rules 第三章）。
// 目前只开放排期计划：建课时「排日程」这一步，用的是和首页输入框同一套设置。
export { CourseSchedulePlanPanel } from './composer/CourseSchedulePlanPanel'
export {
  WEEKDAY_OPTIONS,
  courseScheduleSummary,
  isCourseScheduleEndDateValid,
  type CourseSchedule,
  type Weekday,
} from './composer/courseSchedule'
