import { AxiosError, AxiosHeaders, type AxiosResponse } from 'axios'
import { describe, expect, it } from 'vitest'

import { readErrorCode, readErrorStatus, retryBusyOrServerError } from './apiErrors'

function httpError(status: number, data: unknown): AxiosError {
  const response = {
    status,
    data,
    statusText: '',
    headers: {},
    config: { headers: new AxiosHeaders() },
  } as AxiosResponse
  return new AxiosError('request failed', undefined, response.config, undefined, response)
}

describe('readErrorCode', () => {
  it('reads a business code from a string detail', () => {
    expect(readErrorCode(httpError(409, { detail: 'resource_busy' }))).toBe('resource_busy')
    expect(readErrorCode(httpError(422, { detail: 'deadline_not_after_today' }))).toBe(
      'deadline_not_after_today'
    )
  })

  it('does not treat a validation list as a code', () => {
    const detail = [{ type: 'string_too_long', loc: ['body', 'text'], msg: 'too long' }]
    expect(readErrorCode(httpError(422, { detail }))).toBeNull()
  })

  it('is null for anything that is not an HTTP error', () => {
    expect(readErrorCode(new Error('boom'))).toBeNull()
    expect(readErrorCode(new AxiosError('Network Error'))).toBeNull()
    expect(readErrorStatus(new AxiosError('Network Error'))).toBeNull()
  })
})

describe('retryBusyOrServerError', () => {
  const busy = httpError(409, { detail: 'resource_busy' })

  it('retries a busy lock three times', () => {
    expect([0, 1, 2, 3].map((count) => retryBusyOrServerError(count, busy))).toEqual([
      true,
      true,
      true,
      false,
    ])
  })

  it('never retries other client errors, retries a server error once', () => {
    expect(retryBusyOrServerError(0, httpError(404, { detail: 'course_not_found' }))).toBe(false)
    expect(retryBusyOrServerError(0, httpError(500, {}))).toBe(true)
    expect(retryBusyOrServerError(1, httpError(500, {}))).toBe(false)
    expect(retryBusyOrServerError(0, new AxiosError('Network Error'))).toBe(true)
  })
})
