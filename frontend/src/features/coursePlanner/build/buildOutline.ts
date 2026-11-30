import type { CourseOutline, OutlinePhase, OutlineProgress } from '../outline/types'
import type { KnowledgeMapData, SyllabusData } from './courseBuildApi'

/** 课表和知识地图换成两张卡片用的样子。还没读到的那一半是空的。 */
export function toCourseOutline(
  syllabus: SyllabusData | undefined,
  knowledgeMap: KnowledgeMapData | undefined
): CourseOutline {
  return {
    knowledgePoints: (knowledgeMap?.points ?? []).map((point) => ({
      id: point.id,
      name: point.name,
    })),
    prerequisites: (knowledgeMap?.edges ?? []).map((edge) => ({
      from: edge.before,
      to: edge.after,
    })),
    chapters: (syllabus?.chapters ?? []).map((chapter) => ({
      id: chapter.id,
      title: chapter.name,
      units: chapter.units.map((unit) => ({
        id: unit.id,
        title: unit.name,
        lessons: unit.lessons.map((lesson) => ({
          id: lesson.id,
          number: lesson.number,
          title: lesson.title,
          knowledgePointIds: lesson.points.map((point) => point.id),
        })),
      })),
    })),
  }
}

export function countLessons(outline: CourseOutline): number {
  return outline.chapters.reduce(
    (sum, chapter) => sum + chapter.units.reduce((count, unit) => count + unit.lessons.length, 0),
    0
  )
}

const POINT_STEP_MS = 140
const LESSON_STEP_MS = 560
const POINTS_MAX_MS = 3000
const LESSONS_MAX_MS = 6000

/**
 * 浮现的节奏：知识点 140ms 一个、课 560ms 一节（设计稿的节奏）；东西多时加快，
 * 知识点最多放 3 秒、课最多放 6 秒。课多算一拍：最后一节放出来之后，它的图标
 * 还要转一拍才停。
 */
export function revealTimeline(
  pointTotal: number,
  lessonTotal: number
): { pointStepMs: number; lessonStepMs: number } {
  return {
    pointStepMs: pointTotal > 0 ? Math.min(POINT_STEP_MS, POINTS_MAX_MS / pointTotal) : POINT_STEP_MS,
    lessonStepMs:
      lessonTotal > 0 ? Math.min(LESSON_STEP_MS, LESSONS_MAX_MS / (lessonTotal + 1)) : LESSON_STEP_MS,
  }
}

export interface OutlineCardState {
  phase: OutlinePhase
  progress: OutlineProgress
  /** 卡片画不画正文：地图读到之前只有标题和转圈。 */
  showBody: boolean
}

/**
 * 「知识地图与课表」卡片此刻的样子。
 * revealedPoints / revealedLessons 是已经放出来的数量（不浮现时是 Infinity）；
 * 课的计数比课数多一拍才算放完。
 */
export function outlineCardState({
  pointTotal,
  lessonTotal,
  revealedPoints,
  revealedLessons,
}: {
  pointTotal: number
  lessonTotal: number
  revealedPoints: number
  revealedLessons: number
}): OutlineCardState {
  if (pointTotal === 0) {
    return { phase: 'mapping', progress: { knowledgePointCount: 0, lessonCount: 0 }, showBody: false }
  }
  if (revealedPoints < pointTotal) {
    return {
      phase: 'mapping',
      progress: { knowledgePointCount: revealedPoints, lessonCount: 0 },
      showBody: true,
    }
  }
  if (lessonTotal === 0 || revealedLessons <= lessonTotal) {
    return {
      phase: 'scheduling',
      progress: { knowledgePointCount: pointTotal, lessonCount: Math.min(revealedLessons, lessonTotal) },
      showBody: true,
    }
  }
  return {
    phase: 'ready',
    progress: { knowledgePointCount: pointTotal, lessonCount: lessonTotal },
    showBody: true,
  }
}
