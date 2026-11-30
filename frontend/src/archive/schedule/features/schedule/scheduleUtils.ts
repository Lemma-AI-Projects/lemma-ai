// [档案] 更早的周视图留下的文件：存档时已经没有任何页面在用，日程档案页里也看不到它。原样保存，只多了这一行说明。
import { addDays, startOfWeek } from 'date-fns'

export const HOUR_HEIGHT = 80
export const TIME_LABEL_WIDTH = 65
export const HOURS_24 = Array.from({ length: 24 }, (_, i) => i)

export function getWeekDays(referenceDate: Date = new Date()) {
  const monday = startOfWeek(referenceDate, { weekStartsOn: 1 })
  return Array.from({ length: 7 }, (_, i) => addDays(monday, i))
}

function parseTime(time: string): number {
  const [h, m] = time.split(':').map(Number)
  return h * 60 + m
}

export function getEventTop(startTime: string): number {
  return parseTime(startTime) * (HOUR_HEIGHT / 60)
}

export function getEventHeight(startTime: string, endTime: string): number {
  return (parseTime(endTime) - parseTime(startTime)) * (HOUR_HEIGHT / 60)
}
