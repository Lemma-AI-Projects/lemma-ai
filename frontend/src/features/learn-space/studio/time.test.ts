import { describe, expect, it } from 'vitest'

import {
  formatStudioClock,
  formatStudioRelativeTime,
  formatStudioTimestamp,
} from './time'

describe('studio time formatting', () => {
  it('formats local timestamps and invalid input honestly as empty string', () => {
    const date = new Date(2026, 0, 2, 3, 4, 5)
    expect(formatStudioTimestamp(date.toISOString())).toBe('01-02 03:04')
    expect(formatStudioTimestamp('not-a-date')).toBe('')
    expect(formatStudioTimestamp('')).toBe('')
  })

  it('formats clock time as HH:mm', () => {
    expect(formatStudioClock(new Date(2026, 0, 2, 3, 4, 5))).toBe('03:04')
  })

  it('formats relative times from a fixed now', () => {
    const now = new Date(2026, 0, 10, 12, 0, 0)
    expect(
      formatStudioRelativeTime(new Date(now.getTime() - 20_000).toISOString(), now)
    ).toBe('刚刚')
    expect(
      formatStudioRelativeTime(new Date(now.getTime() - 5 * 60_000).toISOString(), now)
    ).toBe('5 分钟前')
    expect(
      formatStudioRelativeTime(
        new Date(now.getTime() - 3 * 3600_000).toISOString(),
        now
      )
    ).toBe('3 小时前')
    expect(
      formatStudioRelativeTime(
        new Date(now.getTime() - 2 * 86400_000).toISOString(),
        now
      )
    ).toBe('2 天前')
    expect(formatStudioRelativeTime('', now)).toBe('')
  })
})
