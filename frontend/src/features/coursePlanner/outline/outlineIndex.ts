import type { CourseOutline, OutlineKnowledgePoint } from './types'

/** 课表和日程里按 id 找知识点用的索引，按 outline 建一次即可。 */
export interface OutlineIndex {
  pointById: ReadonlyMap<string, OutlineKnowledgePoint>
}

export function buildOutlineIndex(outline: CourseOutline): OutlineIndex {
  return {
    pointById: new Map(outline.knowledgePoints.map((point) => [point.id, point])),
  }
}
