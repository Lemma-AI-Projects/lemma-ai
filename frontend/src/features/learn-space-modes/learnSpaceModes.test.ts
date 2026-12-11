import { describe, expect, it } from 'vitest'

import { parseMode } from './learnSpaceModes'

describe('评审页 URL 参数', () => {
  it('三个合法值各自成立', () => {
    expect(parseMode('grid')).toBe('grid')
    expect(parseMode('canvas')).toBe('canvas')
    expect(parseMode('wandering')).toBe('wandering')
  })

  it('缺失、空串、拼错的值都回落到网格，不让链接空屏', () => {
    expect(parseMode(null)).toBe('grid')
    expect(parseMode('')).toBe('grid')
    expect(parseMode('Grid')).toBe('grid')
    expect(parseMode('wander')).toBe('grid')
  })
})
