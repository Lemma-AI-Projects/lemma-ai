import { afterEach, describe, expect, it, vi } from 'vitest'

import { getStudioPortalContainer } from './portal'

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('getStudioPortalContainer', () => {
  it('returns null without a DOM (SSR / ai2html static render)', () => {
    vi.stubGlobal('document', undefined)
    expect(getStudioPortalContainer()).toBeNull()
  })

  it('prefers the Studio root so overlays inherit scoped variables and dark theme', () => {
    const studioRoot = { kind: 'studio-root' }
    const body = { kind: 'body' }
    vi.stubGlobal('document', {
      body,
      querySelector: (selector: string) =>
        selector === '.learn-space-studio' ? studioRoot : null,
    })
    expect(getStudioPortalContainer()).toBe(studioRoot)
  })

  it('falls back to document.body when the Studio root is absent', () => {
    const body = { kind: 'body' }
    vi.stubGlobal('document', {
      body,
      querySelector: () => null,
    })
    expect(getStudioPortalContainer()).toBe(body)
  })
})
