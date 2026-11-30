// 备课：课程确认之后，系统给每节课准备上课内容，一节一节来。
//
// 后端现在还没有这一步（骨架方案只把「备课的教案」列为以后要加的东西），这里的形态只服务沙盒。
// 接入时以后端的契约为准。

/** 一节课的备课状态：还没轮到、正在备、备好了。 */
export type LessonPrepState = 'pending' | 'preparing' | 'ready'

/**
 * 备课按课表顺序来：前 `preparedCount` 节已经备好，下一节正在备，再后面的还没轮到。
 * 排期不会打乱课表的先后，所以按课表顺序备课，在日历上就是按日期一天一天备过去。
 */
export function getLessonPrepState(order: number, preparedCount: number): LessonPrepState {
  if (order < preparedCount) {
    return 'ready'
  }
  return order === preparedCount ? 'preparing' : 'pending'
}
