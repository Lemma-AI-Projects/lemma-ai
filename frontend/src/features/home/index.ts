// 首页 feature 的公共入口。其他 feature 只能从这里引用（rules 第三章）。
// 目前只开放排期计划的形态：建课卡片里的日程，用的是首页输入框里定下的那份排期计划。
export {
  WEEKDAY_OPTIONS,
  type CourseSchedule,
  type Weekday,
} from './composer/courseSchedule'
