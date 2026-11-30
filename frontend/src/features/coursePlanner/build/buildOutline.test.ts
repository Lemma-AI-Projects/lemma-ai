import { describe, expect, it } from 'vitest'

import { countLessons, outlineCardState, revealTimeline, toCourseOutline } from './buildOutline'
import type { KnowledgeMapData, SyllabusData } from './courseBuildApi'

// 小林那门课的形状：两章、三个单元，课号跨章连续，一节课带几个知识点。
const MAP: KnowledgeMapData = {
  points: [
    { id: 'p1', name: '位移' },
    { id: 'p2', name: '速度' },
    { id: 'p3', name: '加速度' },
  ],
  edges: [
    { before: 'p1', after: 'p2' },
    { before: 'p2', after: 'p3' },
  ],
}

const SYLLABUS: SyllabusData = {
  name: '高一物理·运动的描述',
  chapters: [
    {
      id: 'c1',
      name: '运动的描述',
      units: [
        {
          id: 'u1',
          name: '位置与位移',
          lessons: [
            { id: 'l1', number: 1, title: '从位置到位移', goal: '分清路程和位移', weight: 1, points: [{ id: 'p1', name: '位移' }] },
          ],
        },
        {
          id: 'u2',
          name: '快慢',
          lessons: [
            { id: 'l2', number: 2, title: '速度', goal: '会算平均速度', weight: 1, points: [{ id: 'p2', name: '速度' }] },
          ],
        },
      ],
    },
    {
      id: 'c2',
      name: '变速运动',
      units: [
        {
          id: 'u3',
          name: '加速度',
          lessons: [
            { id: 'l3', number: 3, title: '速度怎么变', goal: '理解加速度', weight: 1, points: [{ id: 'p3', name: '加速度' }] },
          ],
        },
      ],
    },
  ],
}

describe('toCourseOutline', () => {
  it('turns the map and the syllabus into the cards’ shape', () => {
    const outline = toCourseOutline(SYLLABUS, MAP)
    expect(outline.knowledgePoints).toEqual([
      { id: 'p1', name: '位移' },
      { id: 'p2', name: '速度' },
      { id: 'p3', name: '加速度' },
    ])
    expect(outline.prerequisites).toEqual([
      { from: 'p1', to: 'p2' },
      { from: 'p2', to: 'p3' },
    ])
    expect(outline.chapters[1]).toEqual({
      id: 'c2',
      title: '变速运动',
      units: [
        {
          id: 'u3',
          title: '加速度',
          lessons: [{ id: 'l3', number: 3, title: '速度怎么变', knowledgePointIds: ['p3'] }],
        },
      ],
    })
    expect(countLessons(outline)).toBe(3)
  })

  it('leaves out what has not been read yet', () => {
    const mapOnly = toCourseOutline(undefined, MAP)
    expect(mapOnly.chapters).toEqual([])
    expect(mapOnly.knowledgePoints).toHaveLength(3)
    expect(toCourseOutline(undefined, undefined)).toEqual({
      knowledgePoints: [],
      prerequisites: [],
      chapters: [],
    })
  })
})

describe('revealTimeline', () => {
  it.each([
    [5, 140],
    [16, 140],
    [40, 75],
  ])('%i points: %d ms each, never more than 3 s', (points, step) => {
    const { pointStepMs } = revealTimeline(points, 0)
    expect(pointStepMs).toBeCloseTo(step)
    expect(pointStepMs * points).toBeLessThanOrEqual(3000)
  })

  it.each([
    [7, 560],
    [20, 6000 / 21],
    [40, 6000 / 41],
  ])('%i lessons: %d ms each, never more than 6 s', (lessons, step) => {
    const { lessonStepMs } = revealTimeline(16, lessons)
    expect(lessonStepMs).toBeCloseTo(step)
    expect(lessonStepMs * (lessons + 1)).toBeLessThanOrEqual(6000 + 1e-9)
  })
})

describe('outlineCardState', () => {
  const ALL = Number.POSITIVE_INFINITY

  it('has only the title while the map is not there', () => {
    expect(outlineCardState({ pointTotal: 0, lessonTotal: 0, revealedPoints: 0, revealedLessons: 0 })).toEqual({
      phase: 'mapping',
      progress: { knowledgePointCount: 0, lessonCount: 0 },
      showBody: false,
    })
  })

  it('reveals the points first, then waits on the map for the syllabus', () => {
    expect(outlineCardState({ pointTotal: 16, lessonTotal: 0, revealedPoints: 5, revealedLessons: 0 })).toEqual({
      phase: 'mapping',
      progress: { knowledgePointCount: 5, lessonCount: 0 },
      showBody: true,
    })
    expect(outlineCardState({ pointTotal: 16, lessonTotal: 0, revealedPoints: 16, revealedLessons: 0 })).toEqual({
      phase: 'scheduling',
      progress: { knowledgePointCount: 16, lessonCount: 0 },
      showBody: true,
    })
  })

  it('finishes the points before the lessons when the syllabus comes early', () => {
    expect(outlineCardState({ pointTotal: 16, lessonTotal: 7, revealedPoints: 9, revealedLessons: 0 }).phase).toBe(
      'mapping'
    )
  })

  it('reveals the lessons, then is ready one beat after the last one', () => {
    expect(outlineCardState({ pointTotal: 16, lessonTotal: 7, revealedPoints: ALL, revealedLessons: 3 })).toEqual({
      phase: 'scheduling',
      progress: { knowledgePointCount: 16, lessonCount: 3 },
      showBody: true,
    })
    expect(outlineCardState({ pointTotal: 16, lessonTotal: 7, revealedPoints: ALL, revealedLessons: 7 }).phase).toBe(
      'scheduling'
    )
    expect(outlineCardState({ pointTotal: 16, lessonTotal: 7, revealedPoints: ALL, revealedLessons: 8 }).phase).toBe(
      'ready'
    )
  })

  it('shows everything at once when nothing is revealed (a refresh, coming back)', () => {
    expect(outlineCardState({ pointTotal: 16, lessonTotal: 7, revealedPoints: ALL, revealedLessons: ALL })).toEqual({
      phase: 'ready',
      progress: { knowledgePointCount: 16, lessonCount: 7 },
      showBody: true,
    })
    expect(outlineCardState({ pointTotal: 16, lessonTotal: 0, revealedPoints: ALL, revealedLessons: ALL }).phase).toBe(
      'scheduling'
    )
  })
})
