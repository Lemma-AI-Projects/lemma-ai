import {
  isCourseScheduleEndDateValid,
  isCourseScheduled,
  type CourseSchedule,
  type CourseVolume,
} from '@/features/home'
import type { StartCourseBody } from './courseBuildApi'

/** 首页发送时带到建课页的东西：说的话、课程设置，和这一次发送的编号。 */
export interface CourseBuildStartInput {
  text: string
  volume: CourseVolume
  schedule: CourseSchedule
  /** 同一次发送重发（刷新、点重试）用同一个编号，后端回同一门课。 */
  requestId: string
}

const VOLUMES: readonly string[] = ['light', 'medium', 'deep']
const PERIODS: readonly string[] = ['none', '2w', '1m', 'date']

/** 从页面跳转带的 state 里读出建课的输入；不是这个形状（直接打开网址）时是 null。 */
export function parseCourseBuildStart(state: unknown): CourseBuildStartInput | null {
  if (state === null || typeof state !== 'object') return null
  const { text, volume, schedule, requestId } = state as Record<string, unknown>
  if (typeof text !== 'string' || text.trim() === '') return null
  if (typeof requestId !== 'string' || requestId === '') return null
  if (typeof volume !== 'string' || !VOLUMES.includes(volume)) return null
  if (schedule === null || typeof schedule !== 'object') return null
  const { weekdays, period, endDate } = schedule as Record<string, unknown>
  if (
    !Array.isArray(weekdays) ||
    !weekdays.every((day) => Number.isInteger(day) && day >= 0 && day <= 6) ||
    typeof period !== 'string' ||
    !PERIODS.includes(period) ||
    typeof endDate !== 'string'
  ) {
    return null
  }
  return { text, volume, schedule, requestId } as CourseBuildStartInput
}

/**
 * POST /courses 的请求体。没选学习日就是不排期，不带 schedule。
 * 「到某天」没填日期或日期不晚于今天时，按「不限」发：和输入框下巴上显示的一致。
 */
export function toStartCourseRequest(
  input: CourseBuildStartInput,
  today: Date = new Date()
): StartCourseBody {
  const body: StartCourseBody = {
    text: input.text,
    volume: input.volume,
    requestId: input.requestId,
  }
  if (!isCourseScheduled(input.schedule)) {
    return body
  }
  const { weekdays, period, endDate } = input.schedule
  if (period === 'date' && !isCourseScheduleEndDateValid(endDate, today)) {
    return { ...body, schedule: { weekdays: [...weekdays], period: 'none', endDate: '' } }
  }
  return {
    ...body,
    schedule: { weekdays: [...weekdays], period, endDate: period === 'date' ? endDate : '' },
  }
}
