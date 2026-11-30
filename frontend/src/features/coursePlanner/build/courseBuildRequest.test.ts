import { describe, expect, it } from 'vitest'

import {
  parseCourseBuildStart,
  toStartCourseRequest,
  type CourseBuildStartInput,
} from './courseBuildRequest'

const TODAY = new Date(2026, 10, 30)

function input(schedule: CourseBuildStartInput['schedule']): CourseBuildStartInput {
  return { text: '想学高一物理', volume: 'medium', schedule, requestId: 'req-1' }
}

describe('toStartCourseRequest', () => {
  it('sends no schedule when no weekday is picked', () => {
    expect(toStartCourseRequest(input({ weekdays: [], period: '1m', endDate: '' }), TODAY)).toEqual({
      text: '想学高一物理',
      volume: 'medium',
      requestId: 'req-1',
    })
  })

  it.each(['none', '2w', '1m'] as const)('sends period %s with an empty end date', (period) => {
    expect(
      toStartCourseRequest(input({ weekdays: [0, 2, 4], period, endDate: '2027-01-10' }), TODAY)
        .schedule
    ).toEqual({ weekdays: [0, 2, 4], period, endDate: '' })
  })

  it('sends a picked end date later than today', () => {
    expect(
      toStartCourseRequest(input({ weekdays: [5, 6], period: 'date', endDate: '2026-12-08' }), TODAY)
        .schedule
    ).toEqual({ weekdays: [5, 6], period: 'date', endDate: '2026-12-08' })
  })

  it('sends 不限 when the end date is missing or not after today', () => {
    for (const endDate of ['', '2026-11-30', '2026-11-01']) {
      expect(
        toStartCourseRequest(input({ weekdays: [0], period: 'date', endDate }), TODAY).schedule
      ).toEqual({ weekdays: [0], period: 'none', endDate: '' })
    }
  })
})

describe('parseCourseBuildStart', () => {
  const valid = input({ weekdays: [0, 1], period: '2w', endDate: '' })

  it('accepts what the home page sends', () => {
    expect(parseCourseBuildStart(valid)).toEqual(valid)
  })

  it('rejects anything else', () => {
    expect(parseCourseBuildStart(null)).toBeNull()
    expect(parseCourseBuildStart(undefined)).toBeNull()
    expect(parseCourseBuildStart({ ...valid, text: '  ' })).toBeNull()
    expect(parseCourseBuildStart({ ...valid, requestId: undefined })).toBeNull()
    expect(parseCourseBuildStart({ ...valid, volume: 'huge' })).toBeNull()
    expect(parseCourseBuildStart({ ...valid, schedule: { weekdays: [7], period: '2w', endDate: '' } })).toBeNull()
    expect(parseCourseBuildStart({ ...valid, schedule: { weekdays: [], period: '3w', endDate: '' } })).toBeNull()
  })
})
