import { describe, expect, it } from 'vitest'

import { shortenRequest } from './shortenRequest'

describe('shortenRequest', () => {
  it('keeps a request of up to 30 characters whole', () => {
    const text = '想学高一物理的运动学，学到会做课本常规题就行，喜欢多举例子'
    expect(Array.from(text)).toHaveLength(29)
    expect(shortenRequest(text)).toBe(text)
    expect(shortenRequest(`  ${text}  `)).toBe(text)
  })

  it('cuts a longer request after 30 characters and adds an ellipsis', () => {
    const text =
      '开学前想预习高一物理必修一的运动学，学到会做课本常规题就行，初中物理还记得，喜欢多举生活里的例子'
    expect(shortenRequest(text)).toBe(`${Array.from(text).slice(0, 30).join('')}…`)
  })

  it('counts characters, not UTF-16 units', () => {
    expect(shortenRequest('😀'.repeat(31))).toBe(`${'😀'.repeat(30)}…`)
  })
})
