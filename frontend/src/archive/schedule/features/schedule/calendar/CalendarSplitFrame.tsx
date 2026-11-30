import { type ReactNode } from 'react'
import { format } from 'date-fns'

import { CalendarFilterBar } from './CalendarFilterBar'
import { type CalendarFilters } from './calendarFilters'
import { CalendarYearSidebar } from './CalendarYearSidebar'
import { type CourseSummary, type TaskTally } from './scheduleCalendarShared'

// 第九轮的外框：左边一栏侧栏从上到下占满，右边是月份标题、筛选胶囊和格子。
// `children` 是星期那一行加格子。
//
// 每样东西只出现一次：
// - 哪一年、去哪个月、回到今天：都在侧栏里（CalendarYearSidebar）。
//   没有点标题弹出来的月份面板，也没有翻月的箭头，选月份只有侧栏这一处。
// - 这个月做完了多少：只在侧栏那个月后面的小圆环上，标题旁边不再放。
// - 标题只说「现在看的是哪个月」，一个词，不能点。
//
// 年份和月份标题在同一行上：左边侧栏顶上是年份，右边格子顶上是月份。
// 先年后月、从左到右，不再是月份在上、年份在下。
// 侧栏是通栏的，所以标题和筛选胶囊都只压在格子上面，标题和格子的左边对齐。
export function CalendarSplitFrame({
  children,
  courses,
  filters,
  month,
  monthSummaries,
  onMonthSelect,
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
  onToday: () => void
  today: Date
}) {
  return (
    // 侧栏往左多出去一点：年份、月份的字离面板左边 20px，和别的面板一样。
    <div className="flex min-h-0 flex-1 gap-3 pr-3 pb-3 pl-2.5">
      <CalendarYearSidebar
        month={month}
        today={today}
        summaries={monthSummaries}
        onMonthSelect={onMonthSelect}
        onToday={onToday}
      />
      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex h-[60px] shrink-0 items-center justify-between gap-4">
          <h2
            aria-label={format(month, 'MMMM yyyy')}
            className="shrink-0 text-[22px] leading-none font-semibold tracking-[-0.02em] whitespace-nowrap text-zinc-950"
          >
            {format(month, 'MMMM')}
          </h2>
          <CalendarFilterBar courses={courses} filters={filters} />
        </div>
        {children}
      </div>
    </div>
  )
}
