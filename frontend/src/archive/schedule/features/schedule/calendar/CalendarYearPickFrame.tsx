import { useMemo, type ReactNode } from 'react'
import { format, isSameMonth } from 'date-fns'
import { ChevronDown } from 'lucide-react'

import { cn } from '@/lib/utils'
import { type ScheduleTask } from '../getScheduleTasks'
import { CalendarFilterBar } from './CalendarFilterBar'
import { type CalendarFilters } from './calendarFilters'
import { CalendarRail, type CalendarRailRow } from './CalendarRail'
import { CalendarYearMenu } from './CalendarYearMenu'
import { monthKey, type CourseSummary, type TaskTally } from './scheduleCalendarShared'

const MONTH_INDEXES = Array.from({ length: 12 }, (_, index) => index)

// 第十三轮里，侧栏上面那个年份长什么样：
// - year-capsule：一枚胶囊，和右边两枚筛选胶囊是同一种。顶栏里是字的只有月份，是胶囊的都能点开；
// - year-title：和月份标题一样大、一样粗的字，后面一个小箭头。两个词连起来读就是「2026 November」。
// 两种都不让年份以「另一种大小的标题」出现在月份旁边：要么它是个控件，要么它和月份一样大。
export type CalendarYearLook = 'year-capsule' | 'year-title'

// 第十四轮里年份的写法：上面两种一个太小、一个太大，这两种在中间。
// - year-field：一枚和侧栏一样宽的胶囊，年份靠左、箭头靠右。左右两边和下面选中的月份行对齐，
//   箭头在月份后面那一列小圆环的正上方；和最下面的「Today」一上一下，都是通栏的描边胶囊。
// - year-chip：一小块浅灰的圆角片，字的大小在胶囊和月份标题之间。
export type CalendarYearFieldLook = 'year-field' | 'year-chip'

// 第十五轮里年份的写法：上面的通栏胶囊比同一行的筛选胶囊高一截、描边也深，显得大；灰底的那一块太跳。
// 这两种都和侧栏一样宽，年份靠左、箭头在月份后面那一列小圆环的正上方：
// - year-slim：和右边两枚筛选胶囊完全是同一种（一样高、一样的字、一样的描边），只是拉到和侧栏一样宽。
//   顶栏里三枚胶囊一个样；它和最下面的「Today」也一样高，侧栏上下两头各一枚。
// - year-plain：没有描边，垫着一层很浅的底色，和下面的月份是同一种行，字比月份大一号、粗一档。
//   它是这一栏的标题，不再是摆在月份标题旁边的另一个东西。
export type CalendarYearQuietLook = 'year-slim' | 'year-plain'

type AnyYearLook = CalendarYearLook | CalendarYearFieldLook | CalendarYearQuietLook

// 月份标题：一个词，一种颜色。
const TITLE_CLASS_NAME =
  'text-[24px] leading-none font-medium tracking-[-0.022em] whitespace-nowrap text-zinc-950'

const YEAR_BUTTON_CLASS_NAMES: Record<AnyYearLook, string> = {
  // 和 CalendarFilterMenu 里没筛选时的胶囊一样，只是通栏。
  'year-slim':
    'flex h-7 w-full items-center rounded-full pr-[9px] pl-2.5 text-[13.5px] leading-5 text-zinc-700 ring-1 ring-zinc-200 ring-inset hover:bg-black/[0.04] hover:text-zinc-950 focus-visible:ring-2 focus-visible:ring-zinc-400 data-[state=open]:bg-black/[0.04] data-[state=open]:text-zinc-950',
  // 和 CalendarMonthOption 的一行一样高、一样的内边距和圆角；字比月份大一号、粗一档。
  // 平时就垫着一层很浅的底色（原来悬停时才有的那一层），悬停、菜单开着时再深一档：
  // 不垫的话这一栏的顶上显得空。它比选中的月份那一行浅，不会抢。
  'year-plain':
    'flex h-8 w-full items-center rounded-sm bg-zinc-100 pr-[9px] pl-2.5 text-[16px] leading-none font-semibold text-zinc-950 hover:bg-zinc-200/70 focus-visible:ring-2 focus-visible:ring-zinc-300 focus-visible:ring-inset data-[state=open]:bg-zinc-200/70',
  // 左内边距和月份行一样（年份和月份的字左对齐）；描边和最下面的「Today」一样深。
  'year-field':
    'flex h-8 w-full items-center rounded-full pr-[9px] pl-2.5 text-[15px] leading-none text-zinc-900 ring-1 ring-zinc-300 ring-inset hover:bg-black/[0.04] hover:text-zinc-950 focus-visible:ring-2 focus-visible:ring-zinc-400 data-[state=open]:bg-black/[0.04] data-[state=open]:text-zinc-950',
  'year-chip':
    'inline-flex h-[34px] items-center gap-[5px] rounded-[10px] bg-zinc-200/55 pr-[7px] pl-2.5 text-[17px] leading-none font-medium text-zinc-950 hover:bg-zinc-200/80 focus-visible:ring-2 focus-visible:ring-zinc-300 data-[state=open]:bg-zinc-200/80',
  // 和 CalendarFilterMenu 里没筛选时的胶囊一样。
  'year-capsule':
    'inline-flex h-7 items-center gap-1 rounded-full pr-1.5 pl-2.5 text-[13.5px] leading-5 text-zinc-700 ring-1 ring-zinc-200 ring-inset hover:bg-black/[0.04] hover:text-zinc-950 focus-visible:ring-2 focus-visible:ring-zinc-400 data-[state=open]:bg-black/[0.04] data-[state=open]:text-zinc-950',
  'year-title': cn(
    TITLE_CLASS_NAME,
    'inline-flex h-9 items-center gap-1 rounded-lg pr-1 pl-2.5 hover:bg-black/[0.04] focus-visible:ring-2 focus-visible:ring-zinc-300 data-[state=open]:bg-black/[0.04]'
  ),
}

// 第十三到十五轮的外框，在第十二轮的基础上只改年份：不再是「‹ 2026 ›」，是一个下拉菜单。
// `children` 是星期那一行加格子。
//
// 第十五轮（`look` 是 year-slim 或 year-plain）和第十四轮只差年份的写法（见 CalendarYearQuietLook）。
//
// 第十四轮（`look` 是 year-field 或 year-chip）在第十三轮上再改三处：
// - 年份换了大小（见 CalendarYearFieldLook）；
// - 年份菜单里不画进度的小圆环，一行只有年份；
// - 右边两枚筛选胶囊选了具体的一项之后不换底色，和没筛时一个样子，只是字换了。
//   三个菜单用鼠标选完之后都不在按钮上留焦点框。
//
// - 年份还在侧栏的正上方，月份的名字还在格子的正上方。
// - 点年份弹出一列年份，只列有任务的那几年（正在看的那一年没有任务时，它也列着，不然菜单里没有选中的一项）。
//   选哪一年就去哪一年，月份不变。每一年前面的小圆环是那一年做完了多少。
// - 侧栏是这一年的十二个月，最下面一枚「Today」。
export function CalendarYearPickFrame({
  children,
  courses,
  filters,
  look,
  month,
  monthSummaries,
  onMonthSelect,
  onMonthStep,
  onToday,
  tasksByDay,
  today,
}: {
  children: ReactNode
  courses: CourseSummary[]
  filters: CalendarFilters
  look: AnyYearLook
  month: Date
  // 每个月有几件事、做完了几件（筛了课程就只算那门课）。
  monthSummaries: ReadonlyMap<string, TaskTally>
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
  // 第十四、十五轮。
  const refined = look !== 'year-capsule' && look !== 'year-title'
  // 年份和侧栏一样宽的几种。
  const fullWidth = look === 'year-field' || look === 'year-slim' || look === 'year-plain'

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
      {/* 和下面一样的两栏：左边一栏和侧栏一样宽，右边一栏和格子一样宽。 */}
      <div className="flex h-[60px] shrink-0 items-center gap-3 pr-3 pl-2.5">
        <div className="flex w-[108px] shrink-0 items-center">
          <CalendarYearMenu
            years={years}
            showProgress={!refined}
            releaseFocusAfterPointer={refined}
            // 通栏的几种：菜单和上面的年份一样宽。
            menuClassName={
              fullWidth ? 'min-w-(--radix-dropdown-menu-trigger-width)' : undefined
            }
            month={month}
            today={today}
            summaries={monthSummaries}
            onMonthSelect={onMonthSelect}
          >
            <button
              type="button"
              aria-label={`Year: ${year}`}
              className={cn(
                'shrink-0 tabular-nums outline-none transition-colors',
                YEAR_BUTTON_CLASS_NAMES[look]
              )}
            >
              <span className={fullWidth ? 'min-w-0 flex-1 text-left' : undefined}>
                {year}
              </span>
              <ChevronDown className="size-4 shrink-0 text-zinc-400" />
            </button>
          </CalendarYearMenu>
        </div>
        <div className="flex min-w-0 flex-1 items-center justify-between gap-4">
          <h2
            aria-label={format(month, 'MMMM yyyy')}
            className={cn(TITLE_CLASS_NAME, 'shrink-0')}
          >
            {format(month, 'MMMM')}
          </h2>
          {/* 标题从格子的左边起，留给胶囊的地方比以前少：不够时只截短课程的名字。 */}
          <CalendarFilterBar
            courses={courses}
            filters={filters}
            keepStatusWhole
            plainWhenApplied={refined}
          />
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
