// 建课 feature 的公共入口。其他 feature 和页面只能从这里引用（rules 第三章）。
// 开放建课页和首页交过来的输入：首页发送后跳到建课页，由建课页交给后端。
export { CourseBuildView } from './build/CourseBuildView'
export {
  parseCourseBuildStart,
  type CourseBuildStartInput,
} from './build/courseBuildRequest'
