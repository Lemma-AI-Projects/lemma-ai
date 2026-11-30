import { format } from 'date-fns'
import { describe, expect, it } from 'vitest'

import type { PlacedTask } from '@/features/schedule'
import type { CourseOutline } from '../outline/types'
import { shanghaiToday, splitTaskTitle, toBuildCalendar, toExistingLoad } from './buildSchedule'
import type { CourseScheduleData } from './courseBuildApi'

const OUTLINE: CourseOutline = {
  knowledgePoints: [],
  prerequisites: [],
  chapters: [
    {
      id: 'c1',
      title: '运动的描述',
      units: [
        {
          id: 'u1',
          title: '位移',
          lessons: [
            { id: 'l1', number: 1, title: '从位置到位移', knowledgePointIds: [] },
            { id: 'l2', number: 2, title: '速度', knowledgePointIds: [] },
          ],
        },
      ],
    },
  ],
}

const PLAN = { weekdays: [0, 1, 2, 3, 4], period: '1m' as const, endDate: '' }

function schedule(extra: Partial<CourseScheduleData>): CourseScheduleData {
  return {
    plan: PLAN,
    periodStart: '2026-11-30',
    periodEnd: '2026-12-29',
    lessons: [
      { lessonId: 'l2', number: 2, plannedDate: '2026-12-01', status: 'todo' },
      { lessonId: 'l1', number: 1, plannedDate: '2026-11-30', status: 'todo' },
    ],
    ...extra,
  }
}

const day = (date: Date | null) => (date ? format(date, 'yyyy-MM-dd') : null)

describe('toBuildCalendar', () => {
  it('puts each lesson on its day, in lesson order, up to the period end', () => {
    const calendar = toBuildCalendar(schedule({}), OUTLINE)
    expect(calendar?.plan).toEqual(PLAN)
    expect(calendar?.schedule.lessons.map((item) => [item.lesson.id, day(item.date), item.unit.id])).toEqual([
      ['l1', '2026-11-30', 'u1'],
      ['l2', '2026-12-01', 'u1'],
    ])
    expect(day(calendar?.schedule.endDate ?? null)).toBe('2026-12-29')
    expect(calendar?.lastDay).toBe('2026-12-29')
  })

  it('has no calendar without a plan, or with a plan not placed yet', () => {
    expect(toBuildCalendar(schedule({ plan: null, periodStart: null, periodEnd: null, lessons: [] }), OUTLINE)).toBeNull()
    expect(toBuildCalendar(schedule({ periodStart: null, periodEnd: null, lessons: [] }), OUTLINE)).toBeNull()
  })

  it('ends at the last lesson when the period has no end', () => {
    const calendar = toBuildCalendar(schedule({ plan: { ...PLAN, period: 'none' }, periodEnd: null }), OUTLINE)
    expect(calendar?.schedule.endDate).toBeNull()
    expect(calendar?.lastDay).toBe('2026-12-01')
  })

  it('reaches past the period end when lessons were moved after it', () => {
    const calendar = toBuildCalendar(
      schedule({
        periodEnd: '2026-12-05',
        lessons: [
          { lessonId: 'l1', number: 1, plannedDate: '2026-12-04', status: 'todo' },
          { lessonId: 'l2', number: 2, plannedDate: '2026-12-08', status: 'todo' },
        ],
      }),
      OUTLINE
    )
    expect(day(calendar?.schedule.endDate ?? null)).toBe('2026-12-08')
    expect(calendar?.lastDay).toBe('2026-12-08')
  })
})

describe('splitTaskTitle', () => {
  it('cuts off the course name it knows', () => {
    expect(splitTaskTitle('高一物理 · 运动 · 第 2 课 速度', '高一物理 · 运动')).toEqual({
      courseTitle: '高一物理 · 运动',
      title: '第 2 课 速度',
    })
  })

  it('cuts at the first separator when the name is unknown or does not match', () => {
    expect(splitTaskTitle('初中数学 · 第 1 课 方程', undefined)).toEqual({
      courseTitle: '初中数学',
      title: '第 1 课 方程',
    })
    expect(splitTaskTitle('初中数学 · 第 1 课 方程', '改过名的课')).toEqual({
      courseTitle: '初中数学',
      title: '第 1 课 方程',
    })
  })

  it('falls back to 其他课程 without a separator', () => {
    expect(splitTaskTitle('读一章书', undefined)).toEqual({ courseTitle: '其他课程', title: '读一章书' })
  })
})

describe('toExistingLoad', () => {
  function task(id: string, sourceId: string, title: string, plannedDate: string): PlacedTask {
    return {
      id,
      source: { kind: 'course', id: sourceId },
      itemRef: id,
      title,
      weight: 2,
      sequence: 1,
      plannedDate,
      originalPlannedDate: plannedDate,
      progress: 0,
      completedAt: null,
      status: 'todo',
    }
  }

  it('groups the other courses’ tasks by day and leaves this course out', () => {
    const load = toExistingLoad(
      [
        task('t1', 'math', '初中数学 · 第 1 课 方程', '2026-12-01'),
        task('t2', 'this', '高一物理 · 第 1 课 位移', '2026-12-01'),
        task('t3', 'math', '初中数学 · 第 2 课 不等式', '2026-12-01'),
        task('t4', 'math', '初中数学 · 第 3 课 函数', '2026-12-03'),
      ],
      'this',
      new Map([['math', '初中数学']])
    )
    expect([...load.keys()]).toEqual(['2026-12-01', '2026-12-03'])
    expect(load.get('2026-12-01')).toEqual([
      { courseTitle: '初中数学', title: '第 1 课 方程' },
      { courseTitle: '初中数学', title: '第 2 课 不等式' },
    ])
  })
})

describe('shanghaiToday', () => {
  it('turns over at midnight in Shanghai, not in UTC', () => {
    expect(shanghaiToday(new Date('2026-11-30T15:59:59Z'))).toBe('2026-11-30')
    expect(shanghaiToday(new Date('2026-11-30T16:00:00Z'))).toBe('2026-12-01')
  })
})
