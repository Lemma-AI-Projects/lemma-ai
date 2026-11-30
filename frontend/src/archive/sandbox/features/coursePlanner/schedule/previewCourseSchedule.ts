import { addDays, parseISO } from 'date-fns'

import { isCourseScheduleEndDateValid, type CourseSchedule } from '@/archive/sandbox/features/home'
import type { CourseOutline } from '../outline/types'
import { scheduleDayKey, weekdayOf } from './scheduleDates'
import type {
  CourseSchedulePreview,
  ScheduleExistingLoad,
  ScheduledLesson,
} from './types'

// [sandbox] 试排的本地替身：后端的试排接口接入之前，沙盒里改学习日、改周期要能马上看到结果。
// 接入后整个文件删掉，换成接口返回的日期。
//
// 照着后端排期算法的说明写的（services/course_scheduling/algorithm.py）：
// 先把整门课的份量像水一样倒进最空的日子，得到每节课的理想日；再把整节的课落到具体的日子上，
// 先比「平」（每天总量的平方和最小），一样平再比「近」（离理想日最近）。
// 没有逐条对过后端的样例，只保证四条硬条件：每节课排一次、不打乱先后、只排在学习日、不晚于结束日。

/** 一天的舒适量：4 个知识点。 */
export const SCHEDULE_COMFORT_LOAD = 4

const TWO_WEEKS_DAYS = 14
const ONE_MONTH_DAYS = 30
/** 周期不限时，最多往后找这么多天。 */
const LOOKAHEAD_DAYS = 400
/** 差得比这还小的两个数算一样大。 */
const EPS = 1e-9

/** 一个能学习的日子，和这天已有的份量。 */
interface Slot {
  day: Date
  existing: number
}

function sum(values: readonly number[]): number {
  return values.reduce((total, value) => total + value, 0)
}

/** 水位：把 `total` 倒进最空的那些日子，刚好倒平时的高度。 */
function waterLevel(existing: readonly number[], total: number): number {
  const sorted = [...existing].sort((a, b) => a - b)
  let below = 0
  for (let count = 1; count <= sorted.length; count += 1) {
    below += sorted[count - 1]
    const level = (total + below) / count
    if (count === sorted.length || level <= sorted[count] + EPS) {
      return level
    }
  }
  return 0
}

/** 理想日：每天的理想量顺着日子累加，轮到这节课时落在第几天。 */
function idealDays(weights: readonly number[], slots: readonly Slot[]): number[] {
  const level = waterLevel(
    slots.map((slot) => slot.existing),
    sum(weights)
  )
  const cumulative: number[] = []
  let poured = 0
  for (const slot of slots) {
    poured += Math.max(0, level - slot.existing)
    cumulative.push(poured)
  }
  let before = 0
  return weights.map((weight) => {
    const index = cumulative.findIndex((amount) => amount > before + EPS)
    before += weight
    return index === -1 ? slots.length - 1 : index
  })
}

interface Cost {
  /** 平：每天总量的平方和。 */
  flat: number
  /** 近：每节课离理想日的天数的平方和。 */
  near: number
}

function isBetter(candidate: Cost, current: Cost): boolean {
  if (candidate.flat < current.flat - EPS) {
    return true
  }
  return Math.abs(candidate.flat - current.flat) <= EPS && candidate.near < current.near - EPS
}

/** 落课：每节课落在第几天，不打乱先后。 */
function place(weights: readonly number[], slots: readonly Slot[]): number[] {
  const lessonCount = weights.length
  const ideal = idealDays(weights, slots)
  const weightBefore = [0]
  for (const weight of weights) {
    weightBefore.push(weightBefore[weightBefore.length - 1] + weight)
  }

  // best[d][n]：前 d 天放下前 n 节课时最好的结果；taken[d][n]：这时第 d 天之前已经放了几节。
  const best: (Cost | null)[][] = [[{ flat: 0, near: 0 }, ...Array<null>(lessonCount).fill(null)]]
  const taken: number[][] = [Array<number>(lessonCount + 1).fill(0)]

  slots.forEach((slot, slotIndex) => {
    // 前 n 节课都放在这一天时，离理想日的天数的平方和。
    const nearBefore = [0]
    for (let lesson = 0; lesson < lessonCount; lesson += 1) {
      nearBefore.push(nearBefore[lesson] + (slotIndex - ideal[lesson]) ** 2)
    }
    const row: (Cost | null)[] = []
    const rowTaken: number[] = []
    for (let placed = 0; placed <= lessonCount; placed += 1) {
      let chosen: Cost | null = null
      let chosenTaken = 0
      for (let before = placed; before >= 0; before -= 1) {
        const previous = best[slotIndex][before]
        if (!previous) {
          continue
        }
        const load = slot.existing + weightBefore[placed] - weightBefore[before]
        const candidate = {
          flat: previous.flat + load * load,
          near: previous.near + nearBefore[placed] - nearBefore[before],
        }
        if (!chosen || isBetter(candidate, chosen)) {
          chosen = candidate
          chosenTaken = before
        }
      }
      row.push(chosen)
      rowTaken.push(chosenTaken)
    }
    best.push(row)
    taken.push(rowTaken)
  })

  const placement = Array<number>(lessonCount).fill(0)
  let remaining = lessonCount
  for (let slotCount = slots.length; slotCount > 0; slotCount -= 1) {
    const before = taken[slotCount][remaining]
    for (let lesson = before; lesson < remaining; lesson += 1) {
      placement[lesson] = slotCount - 1
    }
    remaining = before
  }
  return placement
}

/** 每天的总量：已有的加上这门课排进来的。 */
function dayTotals(
  weights: readonly number[],
  slots: readonly Slot[],
  placement: readonly number[]
): number[] {
  const totals = slots.map((slot) => slot.existing)
  placement.forEach((slotIndex, lesson) => {
    totals[slotIndex] += weights[lesson]
  })
  return totals
}

/** 最忙的一天：排了课的日子里最大的总量。 */
function peakOf(
  weights: readonly number[],
  slots: readonly Slot[],
  placement: readonly number[]
): number {
  const totals = dayTotals(weights, slots, placement)
  return Math.max(...placement.map((slotIndex) => totals[slotIndex]))
}

function listSlots(
  start: Date,
  end: Date,
  weekdays: readonly number[],
  existingLoad: ScheduleExistingLoad
): Slot[] {
  const slots: Slot[] = []
  for (let day = start; day <= end; day = addDays(day, 1)) {
    if (weekdays.includes(weekdayOf(day))) {
      const items = existingLoad.get(scheduleDayKey(day)) ?? []
      slots.push({ day, existing: sum(items.map((item) => item.weight)) })
    }
  }
  return slots
}

/** 周期的最后一天；不限、或者截止日没选好时是 null。 */
function getEndDate(plan: CourseSchedule, today: Date): Date | null {
  if (plan.period === '2w') {
    return addDays(today, TWO_WEEKS_DAYS - 1)
  }
  if (plan.period === '1m') {
    return addDays(today, ONE_MONTH_DAYS - 1)
  }
  if (plan.period === 'date' && isCourseScheduleEndDateValid(plan.endDate, today)) {
    return parseISO(plan.endDate)
  }
  return null
}

/** 试排：从今天起，按排期计划给每节课配一个日子。 */
export function previewCourseSchedule(
  outline: CourseOutline,
  plan: CourseSchedule,
  today: Date,
  existingLoad: ScheduleExistingLoad
): CourseSchedulePreview {
  const refs: Omit<ScheduledLesson, 'date'>[] = outline.chapters.flatMap((chapter) =>
    chapter.units.flatMap((unit) => unit.lessons.map((lesson) => ({ lesson, unit, chapter })))
  )
  // 一节课的份量是它有几个知识点。
  const weights = refs.map((ref) => ref.lesson.knowledgePointIds.length)
  const endDate = getEndDate(plan, today)
  if (refs.length === 0 || plan.weekdays.length === 0) {
    return { lessons: [], endDate, crowdedDayKeys: [] }
  }

  let slots = endDate ? listSlots(today, endDate, plan.weekdays, existingLoad) : []
  let placement: number[]
  if (slots.length > 0) {
    placement = place(weights, slots)
  } else {
    // 没有结束日（或者结束日之前一个学习日都没有）：先找空位刚够放下整门课的最少天数，
    // 再一天一天往后试，最忙的一天不超过舒适量就停。
    const candidates = listSlots(
      today,
      addDays(today, LOOKAHEAD_DAYS),
      plan.weekdays,
      existingLoad
    )
    const total = sum(weights)
    let fewest = 0
    let room = 0
    while (fewest < candidates.length && room < total - EPS) {
      room += Math.max(0, SCHEDULE_COMFORT_LOAD - candidates[fewest].existing)
      fewest += 1
    }
    fewest = Math.max(fewest, 1)

    slots = candidates.slice(0, fewest)
    placement = place(weights, slots)
    let lowestPeak = peakOf(weights, slots, placement)
    const most = Math.min(candidates.length, fewest + weights.length)
    for (let count = fewest + 1; count <= most && lowestPeak > SCHEDULE_COMFORT_LOAD + EPS; count += 1) {
      const trialSlots = candidates.slice(0, count)
      const trial = place(weights, trialSlots)
      const peak = peakOf(weights, trialSlots, trial)
      if (peak < lowestPeak - EPS) {
        slots = trialSlots
        placement = trial
        lowestPeak = peak
      }
    }
  }

  const totals = dayTotals(weights, slots, placement)
  const lessonSlots = new Set(placement)
  return {
    lessons: refs.map((ref, lesson) => ({ ...ref, date: slots[placement[lesson]].day })),
    endDate,
    crowdedDayKeys: slots
      .filter(
        (_, slotIndex) =>
          lessonSlots.has(slotIndex) && totals[slotIndex] > SCHEDULE_COMFORT_LOAD + EPS
      )
      .map((slot) => scheduleDayKey(slot.day)),
  }
}
