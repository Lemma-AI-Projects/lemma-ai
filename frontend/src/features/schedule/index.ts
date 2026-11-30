// 日程 feature 的公共入口。其他 feature 只能从这里引用（rules 第三章）。
// 目前只开放按日期查任务：建课的最后一张卡片要知道别的课排在哪几天。
export { usePlacedTasksQuery, type PlacedTask } from './scheduleApi'
