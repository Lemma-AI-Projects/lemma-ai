// 课程 feature 的公共入口。其他 feature 只能从这里引用（rules 第三章）。
// 开放课程列表、删除课程和删除确认框：侧边栏和建课页都要用。
export { DeleteCourseDialog } from './DeleteCourseDialog'
export {
  coursesListQueryKey,
  useCoursesQuery,
  useDeleteCourseMutation,
  type CourseSummary,
} from './courseApi'
