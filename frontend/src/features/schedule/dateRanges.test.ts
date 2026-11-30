import { describe, expect, it } from 'vitest'

import { splitDateRange } from './dateRanges'

describe('splitDateRange', () => {
  it('keeps a range of up to 366 days whole', () => {
    expect(splitDateRange('2026-12-01', '2026-12-01')).toEqual([
      { start: '2026-12-01', end: '2026-12-01' },
    ])
    // 2027-12-01 是 2026-12-01 之后的第 365 天：含两头 366 天。
    expect(splitDateRange('2026-12-01', '2027-12-01')).toEqual([
      { start: '2026-12-01', end: '2027-12-01' },
    ])
  })

  it('cuts a longer range into adjoining pieces', () => {
    expect(splitDateRange('2026-12-01', '2027-12-02')).toEqual([
      { start: '2026-12-01', end: '2027-12-01' },
      { start: '2027-12-02', end: '2027-12-02' },
    ])
    expect(splitDateRange('2026-01-01', '2026-01-10', 4)).toEqual([
      { start: '2026-01-01', end: '2026-01-04' },
      { start: '2026-01-05', end: '2026-01-08' },
      { start: '2026-01-09', end: '2026-01-10' },
    ])
  })

  it('gives nothing when the end is before the start', () => {
    expect(splitDateRange('2026-12-02', '2026-12-01')).toEqual([])
  })
})
