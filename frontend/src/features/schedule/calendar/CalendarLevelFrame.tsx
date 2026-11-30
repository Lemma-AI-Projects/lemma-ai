import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { addMonths, format, isSameMonth, startOfMonth } from 'date-fns'
import { ChevronDown, LayoutGrid } from 'lucide-react'

import { cn } from '@/lib/utils'
import { type ScheduleTask } from '../getScheduleTasks'
import { CalendarFilterBar } from './CalendarFilterBar'
import { type CalendarFilters } from './calendarFilters'
import { CalendarRail, type CalendarRailRow } from './CalendarRail'
import { CalendarYearGrid } from './CalendarYearGrid'
import { CalendarYearMenu } from './CalendarYearMenu'
import {
  getTaskMonthSpan,
  monthKey,
  type CourseSummary,
  type TaskTally,
} from './scheduleCalendarShared'

// 第十一轮：怎么去月份栏以外的月份。
// - levels：年月两级。点标题旁边的年份往上一级：侧栏从月份换成年份，格子从日子换成月份；
// - year-menu：年份菜单。年份是一枚下拉胶囊，侧栏列的是那一年的十二个月。
export type CalendarYearAccess = 'levels' | 'year-menu'

// 年份那一级，今年前后至少各列几年。
const YEARS_AROUND = 2

// 标题：一个词，一种颜色。
const TITLE_CLASS_NAME =
  'shrink-0 text-[24px] leading-none font-medium tracking-[-0.022em] whitespace-nowrap text-zinc-950'

// 标题后面的年份胶囊，和右边的筛选胶囊是同一种。
// 往下挪 1px：标题里多是小写字母，重心比行高的正中间低一点。
const YEAR_CAPSULE_CLASS_NAME =
  'inline-flex h-7 shrink-0 translate-y-px items-center rounded-full text-[13.5px] leading-5 text-zinc-700 tabular-nums ring-1 ring-zinc-200 outline-none transition-colors ring-inset hover:bg-black/[0.04] hover:text-zinc-950 focus-visible:ring-2 focus-visible:ring-zinc-400 data-[state=open]:bg-black/[0.04] data-[state=open]:text-zinc-950'

// 第十一轮的外框，还是「日环月历 6」那一套：上面一条顶栏（左边标题、右边两枚筛选胶囊），
// 左边一栏，最下面是「‹ Today ›」。`children` 是星期那一行加格子。
// 和第十轮一样，标题只有月份的名字，年份是它后面的一枚胶囊；不一样的是怎么去别的月份。
//
// levels（年月两级）——整块月历有两级，骨架不变，只是每一处都往上走一级：
//                标题        侧栏                格子              ‹ ›
//   看一个月     November    计划里的那几个月    这个月的每一天    翻一个月
//   看一年       2026        年份                这一年的十二个月  翻一年
// - 点年份胶囊往上一级；点哪个月就回到那个月。按 Esc、点「Today」也回去。
// - 侧栏和格子任何时候列的都不是同一种东西，所以没有哪里是重复的。
// - 看的月份不在计划里时，它单独列在侧栏的上面或下面、和计划隔开一点：侧栏里始终有一行是选中的。
//
// year-menu（年份菜单）——不换画面：
// - 年份胶囊和右边两枚筛选胶囊一样，点开是一列年份，选哪一年就去哪一年、月份不变。
// - 侧栏列的是这一年的十二个月。
export function CalendarLevelFrame({
  access,
  children,
  courses,
  filters,
  month,
  monthSummaries,
  onMonthSelect,
  onMonthStep,
  onToday,
  tasksByDay,
  today,
}: {
  access: CalendarYearAccess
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
  // 没筛过的全部任务：计划排在哪几个月看的是它，不跟着筛选变。
  tasksByDay: ReadonlyMap<string, readonly ScheduleTask[]>
  today: Date
}) {
  const monthSpan = useMemo(() => getTaskMonthSpan(tasksByDay), [tasksByDay])
  const year = month.getFullYear()

  // 往上一级之后在看哪一年；null 是没往上，看的是一个月。
  const [levelYear, setLevelYear] = useState<number | null>(null)
  const atYearLevel = levelYear !== null
  // 是不是用键盘往上一级的。
  const [enteredByKeyboard, setEnteredByKeyboard] = useState(false)
  // 换过一次级之后，换上来的东西才带动画；一打开不带。
  const [hasSwitched, setHasSwitched] = useState(false)

  const yearButtonRef = useRef<HTMLButtonElement>(null)
  // 用键盘回到月历之后，把焦点还给年份胶囊。
  const restoreFocusRef = useRef(false)
  useEffect(() => {
    if (!atYearLevel && restoreFocusRef.current) {
      restoreFocusRef.current = false
      yearButtonRef.current?.focus({ preventScroll: true })
    }
  }, [atYearLevel])

  // 按 Esc 回到月历，焦点在哪都算。菜单开着时这一下是关菜单的（菜单已经把它拦下了），不算。
  useEffect(() => {
    if (!atYearLevel) {
      return undefined
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !event.defaultPrevented) {
        restoreFocusRef.current = true
        setLevelYear(null)
      }
    }
    document.addEventListener('keydown', handleKeyDown)
    return () => document.removeEventListener('keydown', handleKeyDown)
  }, [atYearLevel])

  // 每一年有几件事、做完了几件。
  const yearSummaries = useMemo(() => {
    const summaries = new Map<number, TaskTally>()
    for (const [key, tally] of monthSummaries) {
      const tallyYear = Number(key.slice(0, 4))
      const sum = summaries.get(tallyYear) ?? { total: 0, done: 0 }
      summaries.set(tallyYear, {
        total: sum.total + tally.total,
        done: sum.done + tally.done,
      })
    }
    return summaries
  }, [monthSummaries])

  const monthRow = (date: Date, label: string): CalendarRailRow => ({
    key: monthKey(date),
    label,
    ariaLabel: format(date, 'MMMM yyyy'),
    selected: isSameMonth(date, month),
    isToday: isSameMonth(date, today),
    summary: monthSummaries.get(monthKey(date)),
    onSelect: () => onMonthSelect(date),
  })

  let rows: CalendarRailRow[]
  if (levelYear !== null) {
    // 年份：今年前后各两年；计划所在的年份、正在看的年份在这之外时，延长到它们。
    const currentYear = today.getFullYear()
    const candidates = [currentYear - YEARS_AROUND, currentYear + YEARS_AROUND, year, levelYear]
    if (monthSpan) {
      candidates.push(monthSpan.first.getFullYear(), monthSpan.last.getFullYear())
    }
    const firstYear = Math.min(...candidates)
    const lastYear = Math.max(...candidates)
    rows = Array.from({ length: lastYear - firstYear + 1 }, (_, index) => {
      const rowYear = firstYear + index
      return {
        key: `${rowYear}`,
        label: `${rowYear}`,
        ariaLabel: `${rowYear}`,
        selected: rowYear === levelYear,
        isToday: rowYear === currentYear,
        summary: yearSummaries.get(rowYear),
        onSelect: () => setLevelYear(rowYear),
      }
    })
  } else if (access === 'year-menu') {
    // 这一年的十二个月。
    rows = Array.from({ length: 12 }, (_, index) => {
      const date = new Date(year, index, 1)
      return monthRow(date, format(date, 'MMM'))
    })
  } else {
    // 计划所在的月份（从第一件事那个月到最后一件事那个月；今天不在这一段里时延长到今天）。
    const current = startOfMonth(today)
    const first = monthSpan && monthSpan.first < current ? monthSpan.first : current
    const last = monthSpan && monthSpan.last > current ? monthSpan.last : current
    rows = []
    for (let date = first; date <= last; date = addMonths(date, 1)) {
      // 一月带着年份；计划不是从今年开始的，第一行也带。
      const withYear =
        date.getMonth() === 0 ||
        (date === first && date.getFullYear() !== today.getFullYear())
      rows.push(monthRow(date, format(date, withYear ? 'MMM yyyy' : 'MMM')))
    }
    // 看的月份不在计划里：单独列一行，带着年份，和计划隔开一点。
    const viewed = startOfMonth(month)
    if (viewed < first) {
      rows.unshift({ ...monthRow(viewed, format(viewed, 'MMM yyyy')), detached: 'below' })
    } else if (viewed > last) {
      rows.push({ ...monthRow(viewed, format(viewed, 'MMM yyyy')), detached: 'above' })
    }
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex h-[60px] shrink-0 items-center justify-between gap-4 pr-3 pl-5">
        {levelYear !== null ? (
          <h2 className={cn(TITLE_CLASS_NAME, 'tabular-nums')}>{levelYear}</h2>
        ) : (
          <div className="flex min-w-0 items-center gap-2.5">
            <h2 aria-label={format(month, 'MMMM yyyy')} className={TITLE_CLASS_NAME}>
              {format(month, 'MMMM')}
            </h2>
            {access === 'levels' ? (
              <button
                ref={yearButtonRef}
                type="button"
                aria-label={`Show year: ${year}`}
                onClick={(event) => {
                  setLevelYear(year)
                  setHasSwitched(true)
                  // 用键盘（回车、空格）触发的点击，detail 是 0。
                  setEnteredByKeyboard(event.detail === 0)
                }}
                className={cn(YEAR_CAPSULE_CLASS_NAME, 'gap-[5px] pr-2.5 pl-2')}
              >
                <LayoutGrid className="size-3.5 shrink-0 text-zinc-400" />
                {year}
              </button>
            ) : (
              <CalendarYearMenu
                month={month}
                today={today}
                summaries={monthSummaries}
                onMonthSelect={onMonthSelect}
              >
                <button
                  type="button"
                  aria-label={`Year: ${year}`}
                  className={cn(YEAR_CAPSULE_CLASS_NAME, 'gap-1 pr-1.5 pl-2.5')}
                >
                  {year}
                  <ChevronDown className="size-4 shrink-0 text-zinc-400" />
                </button>
              </CalendarYearMenu>
            )}
          </div>
        )}
        <CalendarFilterBar courses={courses} filters={filters} />
      </div>

      {/* 侧栏往左多出去一点：月份的字和上面的标题左对齐在同一条竖线上。 */}
      <div className="flex min-h-0 flex-1 gap-3 pr-3 pb-3 pl-2.5">
        <CalendarRail
          label={atYearLevel ? 'Year' : 'Month'}
          animated={hasSwitched}
          rows={rows}
          previousLabel={atYearLevel ? 'Previous year' : 'Previous month'}
          nextLabel={atYearLevel ? 'Next year' : 'Next month'}
          onStep={(delta) => {
            if (levelYear !== null) {
              setLevelYear(levelYear + delta)
            } else {
              onMonthStep(delta)
            }
          }}
          // 年份菜单里侧栏只有一年：十二月再往下就是下一年的一月。
          onEdgeStep={!atYearLevel && access === 'year-menu' ? onMonthStep : undefined}
          onToday={() => {
            onToday()
            setLevelYear(null)
          }}
        />
        <div className="relative flex min-w-0 flex-1 flex-col">
          {/* 月历在往上一级的时候只是藏起来、不拆掉：量过的尺寸、滚到的位置回来时都还在。 */}
          <div
            inert={atYearLevel}
            className={cn(
              'flex min-h-0 flex-1 flex-col',
              atYearLevel
                ? 'invisible'
                : hasSwitched &&
                    'animate-in duration-200 ease-out fade-in-0 zoom-in-[0.98] motion-reduce:animate-none'
            )}
          >
            {children}
          </div>
          {levelYear !== null && (
            <CalendarYearGrid
              year={levelYear}
              autoFocus={enteredByKeyboard}
              month={month}
              today={today}
              tasksByDay={tasksByDay}
              filters={filters}
              onMonthSelect={(next, viaKeyboard) => {
                onMonthSelect(next)
                restoreFocusRef.current = viaKeyboard
                setLevelYear(null)
              }}
              className="absolute inset-0 animate-in duration-200 ease-out fade-in-0 zoom-in-[1.02] motion-reduce:animate-none"
            />
          )}
        </div>
      </div>
    </div>
  )
}
