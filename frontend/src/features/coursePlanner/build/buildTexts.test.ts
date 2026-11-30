import { AxiosError, AxiosHeaders, type AxiosResponse } from 'axios'
import { describe, expect, it } from 'vitest'

import { describeConfirmError, describeStartError, isStaleRoundError } from './buildTexts'

function httpError(status: number, detail: unknown): AxiosError {
  const response = {
    status,
    data: { detail },
    statusText: '',
    headers: {},
    config: { headers: new AxiosHeaders() },
  } as AxiosResponse
  return new AxiosError('request failed', undefined, response.config, undefined, response)
}

describe('describeStartError', () => {
  it('sends the user home to fix a past end date', () => {
    expect(describeStartError(httpError(422, 'deadline_not_after_today'))).toEqual({
      text: '截止日期要晚于今天，请回首页重新设置排期。',
      action: 'home',
    })
  })

  it('offers a retry when the schedule is busy, the server failed or the network is down', () => {
    expect(describeStartError(httpError(409, 'resource_busy'))).toEqual({
      text: '日程正忙，这次没有提交成功。',
      action: 'retry',
    })
    expect(describeStartError(httpError(500, 'Internal Server Error'))).toEqual({
      text: '没有提交成功。',
      action: 'retry',
    })
    expect(describeStartError(new AxiosError('Network Error'))).toEqual({
      text: '没有提交成功。',
      action: 'retry',
    })
  })

  it('does not offer a retry for a request of the wrong shape', () => {
    expect(describeStartError(httpError(422, [{ type: 'string_too_long' }]))).toEqual({
      text: '没有提交成功。',
      action: 'home',
    })
  })
})

describe('describeConfirmError', () => {
  it('tells a busy schedule apart from other failures', () => {
    expect(describeConfirmError(httpError(409, 'resource_busy'))).toBe(
      '日程正忙，这次没有确认成功，请再点一次「确认」。'
    )
    expect(describeConfirmError(httpError(500, 'x'))).toBe('没有确认成功，请再试一次。')
  })
})

describe('isStaleRoundError', () => {
  it('is true only when another page already moved the build on', () => {
    expect(isStaleRoundError(httpError(409, 'round_already_submitted'))).toBe(true)
    expect(isStaleRoundError(httpError(409, 'step_mismatch'))).toBe(true)
    expect(isStaleRoundError(httpError(422, 'questionnaire_incomplete'))).toBe(false)
    expect(isStaleRoundError(new AxiosError('Network Error'))).toBe(false)
  })
})
