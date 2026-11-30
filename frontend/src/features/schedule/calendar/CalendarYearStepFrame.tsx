import { type ReactNode } from 'react'
import { format, isSameMonth } from 'date-fns'
import { ChevronLeft, ChevronRight } from 'lucide-react'

import { CalendarFilterBar } from './CalendarFilterBar'
import { type CalendarFilters } from './calendarFilters'
import { CalendarRail, type CalendarRailRow } from './CalendarRail'
import { monthKey, type CourseSummary, type TaskTally } from './scheduleCalendarShared'

const MONTH_INDEXES = Array.from({ length: 12 }, (_, index) => index)

// 换年的箭头。
const YEAR_STEP_BUTTON_CLASS_NAME =
  'inline-flex size-7 shrink-0 items-center justify-center rounded-full text-zinc-500 outline-none transition-colors hover:bg-black/[0.05] hover:text-zinc-950 focus-visible:ring-2 focus-visible:ring-zinc-300 [&_svg]:size-4'

// 第十二轮的外框，在第十一轮「年份菜单」的基础上改：年份不再是月份后面的一枚胶囊。
// `children` 是星期那一行加格子。
//
// 顶上一行分成和下面一样的两栏：
// - 左边、侧栏的正上方是年份，左右各一个箭头，一次换一年，月份不变（十一月换到明年，就是明年十一月）。
//   它管的就是它下面那一栏：这一年的十二个月。
// - 右边、格子的正上方是月份的名字，一个词；再往右是两枚筛选胶囊。
// 从左到右读过去是「哪一年、哪个月」，每样东西都在它管的那一块的正上方。
//
// 侧栏是这一年的十二个月，最下面一枚「Today」。翻月的箭头不要了：
// 十二个月都列着，直接点；侧栏里只留一对箭头，就是换年的那一对。
// 键盘上下键一次翻一个月，十二月再往下就是下一年的一月。
export function CalendarYearStepFrame({
  children,
  courses,
  filters,
  month,
  monthSummaries,
  onMonthSelect,
  onMonthStep,
  onToday,
  today,
}: {
  children: ReactNode
  courses: CourseSummary[]
  filters: CalendarFilters
  month: Date
  // 每个月有几件事、做完了几件（筛了课程就只算那门课）。
  monthSummaries: ReadonlyMap<string, TaskTally>
  // 直接跳到某个月。
  onMonthSelect: (month: Date) => void
  // 往前（-1）或往后（1）翻一个月。
  onMonthStep: (delta: number) => void
  onToday: () => void
  today: Date
}) {
  const year = month.getFullYear()

  const rows: CalendarRailRow[] = MONTH_INDEXES.map((index) => {
    const date = new Date(year, index, 1)
    return {
      key: monthKey(date),
      label: format(date, 'MMM'),
      ariaLabel: format(date, 'MMMM yyyy'),
      selected: isSameMonth(date, month),
      isToday: isSameMonth(date, today),
      summary: monthSummaries.get(monthKey(date)),
      onSelect: () => onMonthSelect(date),
    }
  })

  const stepYear = (delta: number) =>
    onMonthSelect(new Date(year + delta, month.getMonth(), 1))

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {/* 和下面一样的两栏：左边一栏和侧栏一样宽，右边一栏和格子一样宽。 */}
      <div className="flex h-[60px] shrink-0 items-center gap-3 pr-3 pl-2.5">
        <div role="group" aria-label="Year" className="flex w-[108px] shrink-0 items-center">
          <button
            type="button"
            aria-label="Previous year"
            onClick={() => stepYear(-1)}
            className={YEAR_STEP_BUTTON_CLASS_NAME}
          >
            <ChevronLeft />
          </button>
          <span
            aria-live="polite"
            // 和右边的月份标题同一种字重、同一种颜色，小一号：它是这一栏的标题，月份才是整块的标题。
            className="min-w-0 flex-1 text-center text-[16px] leading-none font-medium text-zinc-950 tabular-nums"
          >
            {year}
          </span>
          <button
            type="button"
            aria-label="Next year"
            onClick={() => stepYear(1)}
            className={YEAR_STEP_BUTTON_CLASS_NAME}
          >
            <ChevronRight />
          </button>
        </div>
        <div className="flex min-w-0 flex-1 items-center justify-between gap-4">
          <h2
            aria-label={format(month, 'MMMM yyyy')}
            className="shrink-0 text-[24px] leading-none font-medium tracking-[-0.022em] whitespace-nowrap text-zinc-950"
          >
            {format(month, 'MMMM')}
          </h2>
          {/* 标题从格子的左边起，留给胶囊的地方比以前少：不够时只截短课程的名字。 */}
          <CalendarFilterBar courses={courses} filters={filters} keepStatusWhole />
        </div>
      </div>

      <div className="flex min-h-0 flex-1 gap-3 pr-3 pb-3 pl-2.5">
        <CalendarRail
          label="Month"
          animated={false}
          rows={rows}
          // 侧栏只有一年：十二月再往下就是下一年的一月。
          onEdgeStep={onMonthStep}
          onToday={onToday}
        />
        <div className="flex min-w-0 flex-1 flex-col">{children}</div>
      </div>
    </div>
  )
}
