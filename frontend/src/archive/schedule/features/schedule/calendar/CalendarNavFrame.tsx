import { useMemo, type ReactNode } from 'react'
import { format, isSameMonth } from 'date-fns'
import { ChevronDown, ChevronLeft, ChevronRight, CircleCheckBig } from 'lucide-react'

import { CircularProgress } from '@/components/CircularProgress'
import { Button } from '@/components/ui/button'
import { type ScheduleTask } from '../getScheduleTasks'
import { CalendarFilterBar } from './CalendarFilterBar'
import { type CalendarFilters } from './calendarFilters'
import { CalendarMonthPicker } from './CalendarMonthPicker'
import { CalendarPlanRail } from './CalendarPlanRail'
import { CalendarYearRail } from './CalendarYearRail'
import { CalendarIconButton } from './ScheduleCalendarParts'
import {
  getTaskMonthSpan,
  monthKey,
  tallyPercent,
  type CourseSummary,
  type TaskTally,
} from './scheduleCalendarShared'

// 第八轮：怎么去别的月份、年月标题长什么样，一起定的三套做法。
// - plan：计划栏。左边一栏只列学习计划所在的那几个月；标题是一枚小标题，点开是月份面板；
// - pager：翻页。没有侧栏；标题前面一对翻月的箭头，标题本身点开是月份面板；
// - year：年月分开。左边一栏是年份加这一年的十二个月；标题只有月份的名字。
export type CalendarNavigation = 'plan' | 'pager' | 'year'

// 回到今天。只在正在看的不是这个月时出现，和左栏日期标题后面的那一枚是同一种写法。
function BackToTodayButton({ onClick }: { onClick: () => void }) {
  return (
    <Button
      variant="ghost"
      size="xs"
      className="ml-1 h-6 rounded-full px-2 text-xs font-normal text-zinc-500"
      onClick={onClick}
    >
      Today
    </Button>
  )
}

// 第八轮的外框。`children` 是星期那一行加格子。
//
// 三套做法都遵守同几条：
// - 没有可以一直滚的月份列表，也没有越点越长的列表：露在外面的月份是定下来的几个。
// - 去远的月份是「选」，不是一下一下地翻：plan 和 pager 点标题，弹出一整年的十二个月（CalendarMonthPicker）；
//   year 在侧栏最上面选年份，再点月份。
// - 年月标题不是一行摆着看的字：plan 和 pager 里它就是打开月份面板的按钮，year 里年份是一个菜单。
//   整行只有一种颜色，没有浅灰的副标题。
// - 「回到今天」只在离开了这个月的时候出现在标题后面，和左栏一样；平时不占地方。
// - 课程和「做完没有」还是右上角的两枚筛选胶囊。
//
// 各自的不同：
// - plan：标题是「小圆环 + 年月」的小标题，和左栏的「小圆环 + Today」是一对，两块面板的顶栏对得上。
//   小圆环是这个月做完了多少。侧栏见 CalendarPlanRail。
// - pager：没有侧栏，格子占满整个宽度。翻月的箭头排在标题前面，位置不随月份名字的长短变。
// - year：标题只有月份的名字，一个词；年份在侧栏最上面，是侧栏的标题，也是换年的菜单。见 CalendarYearRail。
export function CalendarNavFrame({
  children,
  courses,
  filters,
  month,
  monthSummaries,
  navigation,
  onMonthSelect,
  onMonthStep,
  onToday,
  tasksByDay,
  today,
}: {
  children: ReactNode
  courses: CourseSummary[]
  filters: CalendarFilters
  month: Date
  // 每个月有几件事、做完了几件（筛了课程就只算那门课）。
  monthSummaries: ReadonlyMap<string, TaskTally>
  navigation: CalendarNavigation
  // 直接跳到某个月。
  onMonthSelect: (month: Date) => void
  // 往前（-1）或往后（1）翻一个月。
  onMonthStep: (delta: number) => void
  onToday: () => void
  // 没筛过的全部任务：计划排在哪几个月看的是它，不跟着筛选变。
  tasksByDay: ReadonlyMap<string, readonly ScheduleTask[]>
  today: Date
}) {
  const monthSpan = useMemo(() => getTaskMonthSpan(tasksByDay), [tasksByDay])
  const away = !isSameMonth(month, today)
  const filterBar = <CalendarFilterBar courses={courses} filters={filters} />

  if (navigation === 'pager') {
    return (
      <div className="flex min-h-0 flex-1 flex-col">
        <div className="flex h-[60px] shrink-0 items-center gap-0.5 px-3">
          <CalendarIconButton aria-label="Previous month" onClick={() => onMonthStep(-1)}>
            <ChevronLeft />
          </CalendarIconButton>
          <CalendarIconButton aria-label="Next month" onClick={() => onMonthStep(1)}>
            <ChevronRight />
          </CalendarIconButton>
          <CalendarMonthPicker
            month={month}
            today={today}
            summaries={monthSummaries}
            onMonthSelect={onMonthSelect}
          >
            <button
              type="button"
              aria-label={`Choose month: ${format(month, 'MMMM yyyy')}`}
              className="ml-1 inline-flex h-9 shrink-0 items-center gap-1 rounded-lg pr-1.5 pl-2 text-[20px] leading-none font-semibold tracking-[-0.02em] whitespace-nowrap text-zinc-950 tabular-nums outline-none transition-colors hover:bg-black/[0.04] focus-visible:ring-2 focus-visible:ring-zinc-300 data-[state=open]:bg-black/[0.04]"
            >
              {format(month, 'MMMM yyyy')}
              <ChevronDown className="size-4 shrink-0 text-zinc-400" />
            </button>
          </CalendarMonthPicker>
          {away && <BackToTodayButton onClick={onToday} />}
          <div className="min-w-4 flex-1" />
          {filterBar}
        </div>
        <div className="flex min-h-0 flex-1 flex-col px-3 pb-3">{children}</div>
      </div>
    )
  }

  if (navigation === 'year') {
    return (
      <div className="flex min-h-0 flex-1 flex-col">
        <div className="flex h-[60px] shrink-0 items-center justify-between gap-4 pr-3 pl-5">
          <div className="flex min-w-0 items-center">
            <h2
              aria-label={format(month, 'MMMM yyyy')}
              className="shrink-0 text-[22px] leading-none font-semibold tracking-[-0.02em] whitespace-nowrap text-zinc-950"
            >
              {format(month, 'MMMM')}
            </h2>
            {away && (
              <span className="ml-1.5 flex">
                <BackToTodayButton onClick={onToday} />
              </span>
            )}
          </div>
          {filterBar}
        </div>
        {/* 侧栏往左多出去一点：年份、月份的字和上面的标题左对齐在同一条竖线上。 */}
        <div className="flex min-h-0 flex-1 gap-3 pr-3 pb-3 pl-2.5">
          <CalendarYearRail
            month={month}
            today={today}
            summaries={monthSummaries}
            onMonthSelect={onMonthSelect}
          />
          <div className="flex min-w-0 flex-1 flex-col">{children}</div>
        </div>
      </div>
    )
  }

  const summary = monthSummaries.get(monthKey(month))
  const allDone = summary !== undefined && summary.done === summary.total

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {/* 和左栏的顶栏一样高、一样靠上，两边的标题在同一条横线上。 */}
      <div className="flex h-12 shrink-0 items-center justify-between gap-4 px-3">
        <div className="flex min-w-0 items-center">
          <CalendarMonthPicker
            month={month}
            today={today}
            summaries={monthSummaries}
            onMonthSelect={onMonthSelect}
          >
            <button
              type="button"
              aria-label={`Choose month: ${format(month, 'MMMM yyyy')}`}
              className="inline-flex h-7 shrink-0 items-center gap-1.5 rounded-full pr-1.5 pl-2 text-sm font-medium whitespace-nowrap text-zinc-950 tabular-nums outline-none transition-colors hover:bg-black/[0.05] focus-visible:ring-2 focus-visible:ring-zinc-300 data-[state=open]:bg-black/[0.05]"
            >
              {/* 这个月做完了多少；都做完了是一个对勾。和左栏标题前面的那一个是同一种。 */}
              {allDone ? (
                <CircleCheckBig className="size-4 shrink-0 text-green-500" />
              ) : (
                <CircularProgress
                  value={summary ? tallyPercent(summary) : 0}
                  size={14}
                  strokeWidth={2}
                />
              )}
              {format(month, 'MMMM yyyy')}
              <ChevronDown className="size-4 shrink-0 text-zinc-400" />
            </button>
          </CalendarMonthPicker>
          {away && <BackToTodayButton onClick={onToday} />}
        </div>
        {filterBar}
      </div>
      {/* 侧栏往左多出去一点：月份的字和上面标题里的小圆环左对齐在同一条竖线上。 */}
      <div className="flex min-h-0 flex-1 gap-3 pr-3 pb-3 pl-2.5">
        <CalendarPlanRail
          month={month}
          today={today}
          span={monthSpan}
          summaries={monthSummaries}
          onMonthSelect={onMonthSelect}
        />
        <div className="flex min-w-0 flex-1 flex-col">{children}</div>
      </div>
    </div>
  )
}
