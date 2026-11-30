// 首页 feature 的公共入口。其他 feature 只能从这里引用（rules 第三章）。
// 开放课程设置的形态：建课时把首页输入框里定下的体量和排期交给后端，
// 建课卡片里的日程用的也是这份排期计划。
export {
  WEEKDAY_OPTIONS,
  isCourseScheduleEndDateValid,
  isCourseScheduled,
  type CourseSchedule,
  type Weekday,
} from './composer/courseSchedule'
export { type CourseVolume } from './composer/courseVolume'
