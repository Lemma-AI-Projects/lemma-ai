import { useMemo, type ReactNode } from 'react'
import { format, isSameMonth } from 'date-fns'
import { ChevronDown } from 'lucide-react'

import { type ScheduleTask } from '../getScheduleTasks'
import { CalendarFilterBar } from './CalendarFilterBar'
import { type CalendarFilters } from './calendarFilters'
import { CalendarRail, type CalendarRailRow } from './CalendarRail'
import { CalendarYearMenu } from './CalendarYearMenu'
import { monthKey, summarizeMonths, type CourseSummary } from './scheduleCalendarShared'

const MONTH_INDEXES = Array.from({ length: 12 }, (_, index) => index)

// 月份标题：一个词，一种颜色。
const TITLE_CLASS_NAME =
  'shrink-0 text-[24px] leading-none font-medium tracking-[-0.022em] whitespace-nowrap text-zinc-950'

// 年份：和月份栏一样宽，年份靠左、箭头在月份后面那一列小圆环的正上方。
// 没有描边，垫着一层很浅的底色，和下面的月份是同一种行（一样高、一样的内边距和圆角），
// 字比月份大一号、粗一档：它是这一栏的标题。悬停、菜单开着时底色深一档；
// 它比选中的月份那一行浅，不会抢。
const YEAR_BUTTON_CLASS_NAME =
  'flex h-8 w-full shrink-0 items-center rounded-sm bg-zinc-100 pr-[9px] pl-2.5 text-[16px] leading-none font-semibold text-zinc-950 tabular-nums outline-none transition-colors hover:bg-zinc-200/70 focus-visible:ring-2 focus-visible:ring-zinc-300 focus-visible:ring-inset data-[state=open]:bg-zinc-200/70'

// 月历的外框。`children` 是星期那一行加格子。
//
// 上下各分左右两栏，左边一栏和月份栏一样宽，右边一栏和格子一样宽：
// - 左上是年份，点它弹出一列年份，只列有任务的那几年（正在看的那一年没有任务时，它也列着，
//   不然菜单里没有选中的一项）。选哪一年就去哪一年，月份不变。
// - 右上是月份的名字，在格子的正上方；最右边是两枚筛选胶囊：哪门课、做完没有。
// - 左下是月份栏：这一年的十二个月，最下面一枚「Today」。每个月后面的小圆环是这个月做完了多少，
//   跟着课程胶囊只算选中的那门课。
export function CalendarFrame({
  children,
  courses,
  filters,
  month,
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
  // 直接跳到某个月。
  onMonthSelect: (month: Date) => void
  // 往前（-1）或往后（1）翻一个月。
  onMonthStep: (delta: number) => void
  onToday: () => void
  // 没筛过的全部任务：哪几年有任务看的是它，不跟着筛选变。
  tasksByDay: ReadonlyMap<string, readonly ScheduleTask[]>
  today: Date
}) {
  const year = month.getFullYear()

  // 每个月有几件事、做完了几件（筛了课程就只算那门课）。
  const monthSummaries = useMemo(
    () => summarizeMonths(tasksByDay, filters.course),
    [tasksByDay, filters.course]
  )

  // 有任务的年份，从早到晚。
  const taskYears = useMemo(() => {
    const years = new Set<number>()
    for (const [day, tasks] of tasksByDay) {
      if (tasks.length > 0) {
        // 键是 yyyy-MM-dd。
        years.add(Number(day.slice(0, 4)))
      }
    }
    return [...years].sort((a, b) => a - b)
  }, [tasksByDay])
  const years = useMemo(
    () => (taskYears.includes(year) ? taskYears : [...taskYears, year].sort((a, b) => a - b)),
    [taskYears, year]
  )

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

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex h-[60px] shrink-0 items-center gap-3 pr-3 pl-2.5">
        <div className="flex w-[108px] shrink-0 items-center">
          <CalendarYearMenu years={years} month={month} onMonthSelect={onMonthSelect}>
            <button
              type="button"
              aria-label={`Year: ${year}`}
              className={YEAR_BUTTON_CLASS_NAME}
            >
              <span className="min-w-0 flex-1 text-left">{year}</span>
              <ChevronDown className="size-4 shrink-0 text-zinc-400" />
            </button>
          </CalendarYearMenu>
        </div>
        <div className="flex min-w-0 flex-1 items-center justify-between gap-4">
          <h2 aria-label={format(month, 'MMMM yyyy')} className={TITLE_CLASS_NAME}>
            {format(month, 'MMMM')}
          </h2>
          <CalendarFilterBar courses={courses} filters={filters} />
        </div>
      </div>

      <div className="flex min-h-0 flex-1 gap-3 pr-3 pb-3 pl-2.5">
        <CalendarRail
          rows={rows}
          // 月份栏只有一年：十二月再往下就是下一年的一月。
          onEdgeStep={onMonthStep}
          onToday={onToday}
        />
        <div className="flex min-w-0 flex-1 flex-col">{children}</div>
      </div>
    </div>
  )
}
