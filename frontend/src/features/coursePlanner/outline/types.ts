// 建课时「知识地图与课表」这一步的前端视图模型。
//
// 前端还没有接建课接口。接入真实数据时以交接单为准重新映射，不要把这里的形态当成契约。

export interface OutlineKnowledgePoint {
  id: string
  name: string
  /** 与用户其他课程共用 / 已学过时给出那门课的名称，用于轻标记。 */
  learnedIn?: string
}

/** 有向边：学 `to` 之前要用到 `from`。 */
export interface OutlinePrerequisite {
  from: string
  to: string
}

export interface OutlineLesson {
  id: string
  /** 课程序号（第 N 课）。 */
  number: number
  title: string
  knowledgePointIds: string[]
}

export interface OutlineUnit {
  id: string
  title: string
  lessons: OutlineLesson[]
}

export interface OutlineChapter {
  id: string
  title: string
  units: OutlineUnit[]
}

export interface CourseOutline {
  chapters: OutlineChapter[]
  knowledgePoints: OutlineKnowledgePoint[]
  prerequisites: OutlinePrerequisite[]
}

/** 先梳理知识地图，再编排课表，最后就绪待确认。 */
export type OutlinePhase = 'mapping' | 'scheduling' | 'ready'

/** 生成中已经浮现出来的部分；就绪后忽略。 */
export interface OutlineProgress {
  knowledgePointCount: number
  /** 编排课表时已浮现的课数，按课表顺序；最后一节是正在编排的那节。 */
  lessonCount: number
}
