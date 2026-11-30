import { describe, expect, it } from 'vitest'

import type { CourseSchedule } from '@/archive/sandbox/features/home'
import { courseOutlineSample } from '@/archive/sandbox/mock/courseOutlineSample'
import { getCourseScheduleSampleLoad } from '@/archive/sandbox/mock/courseScheduleSample'
import { previewCourseSchedule, SCHEDULE_COMFORT_LOAD } from './previewCourseSchedule'
import { scheduleDayKey, weekdayOf } from './scheduleDates'
import type { ScheduleExistingLoad } from './types'

// 2026 年 11 月 30 日是周一。
const TODAY = new Date(2026, 10, 30)
const NO_LOAD: ScheduleExistingLoad = new Map()
const LESSON_COUNT = 15

const PLANS: CourseSchedule[] = [
  { weekdays: [0, 1, 2, 3, 4], period: '1m', endDate: '' },
  { weekdays: [0, 1, 2, 3, 4], period: '2w', endDate: '' },
  { weekdays: [0, 2, 4], period: 'none', endDate: '' },
  { weekdays: [5, 6], period: 'date', endDate: '2027-02-28' },
  { weekdays: [2], period: '2w', endDate: '' },
]

describe('previewCourseSchedule', () => {
  it.each(PLANS)('守住四条硬条件：%o', (plan) => {
    for (const load of [NO_LOAD, getCourseScheduleSampleLoad(TODAY)]) {
      const { lessons, endDate } = previewCourseSchedule(courseOutlineSample, plan, TODAY, load)

      // 每节课正好排一次，顺序和课表一样。
      expect(lessons.map((item) => item.lesson.number)).toEqual(
        Array.from({ length: LESSON_COUNT }, (_, index) => index + 1)
      )
      lessons.forEach((item, index) => {
        // 不打乱先后。
        if (index > 0) {
          expect(item.date.getTime()).toBeGreaterThanOrEqual(lessons[index - 1].date.getTime())
        }
        // 只排在学习日，不早于今天。
        expect(plan.weekdays).toContain(weekdayOf(item.date))
        expect(item.date.getTime()).toBeGreaterThanOrEqual(TODAY.getTime())
        // 有结束日时不晚于它。
        if (endDate) {
          expect(item.date.getTime()).toBeLessThanOrEqual(endDate.getTime())
        }
      })
    }
  })

  it('日子够用时避开已经有课的日子', () => {
    const load = getCourseScheduleSampleLoad(TODAY)
    const { lessons, crowdedDayKeys } = previewCourseSchedule(
      courseOutlineSample,
      { weekdays: [0, 1, 2, 3, 4], period: '1m', endDate: '' },
      TODAY,
      load
    )
    expect(lessons.some((item) => load.has(scheduleDayKey(item.date)))).toBe(false)
    expect(crowdedDayKeys).toEqual([])
  })

  it('周期不限时，最忙的一天不超过舒适量', () => {
    const { lessons } = previewCourseSchedule(
      courseOutlineSample,
      { weekdays: [0, 1, 2, 3, 4], period: 'none', endDate: '' },
      TODAY,
      NO_LOAD
    )
    const totals = new Map<string, number>()
    for (const item of lessons) {
      const key = scheduleDayKey(item.date)
      totals.set(key, (totals.get(key) ?? 0) + item.lesson.knowledgePointIds.length)
    }
    expect(Math.max(...totals.values())).toBeLessThanOrEqual(SCHEDULE_COMFORT_LOAD)
  })

  it('日子太紧时标出偏满的日子', () => {
    const { crowdedDayKeys } = previewCourseSchedule(
      courseOutlineSample,
      { weekdays: [2], period: '2w', endDate: '' },
      TODAY,
      NO_LOAD
    )
    expect(crowdedDayKeys.length).toBeGreaterThan(0)
  })
})
