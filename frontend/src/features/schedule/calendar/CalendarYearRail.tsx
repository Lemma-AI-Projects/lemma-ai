import { useLayoutEffect, useRef, type KeyboardEvent } from 'react'
import { addMonths, format, isSameMonth } from 'date-fns'
import { ChevronDown } from 'lucide-react'

import { CalendarMonthOption } from './CalendarMonthOption'
import { CalendarYearMenu } from './CalendarYearMenu'
import { monthKey, type TaskTally } from './scheduleCalendarShared'

const MONTH_INDEXES = Array.from({ length: 12 }, (_, index) => index)

// 月历左边的月份栏：最上面是年份，下面是这一年的十二个月，不多不少。
//
// - 月份直接点。十二行是定下来的，不滚、不变长；没有安排的月份字浅一档。
// - 年份是一个菜单（CalendarYearMenu），不是一对箭头：平时它就是这一栏的标题，要换年的时候点开选。
// - 上下键一次翻一个月，十二月再往下就是下一年的一月。
export function CalendarYearRail({
  month,
  onMonthSelect,
  summaries,
  today,
}: {
  month: Date
  onMonthSelect: (month: Date) => void
  summaries: ReadonlyMap<string, TaskTally>
  today: Date
}) {
  const listRef = useRef<HTMLDivElement>(null)
  // 用键盘翻了月：换完之后焦点要跟到新选中的那一行上。
  const focusSelectedRef = useRef(false)
  const year = month.getFullYear()

  const selectedKey = monthKey(month)
  useLayoutEffect(() => {
    if (focusSelectedRef.current) {
      focusSelectedRef.current = false
      listRef.current
        ?.querySelector<HTMLElement>('[aria-selected="true"]')
        ?.focus({ preventScroll: true })
    }
  }, [selectedKey])

  // 上下键一次翻一个月，可以翻过年。
  const handleKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    const step = event.key === 'ArrowDown' ? 1 : event.key === 'ArrowUp' ? -1 : 0
    if (step === 0) {
      return
    }
    event.preventDefault()
    focusSelectedRef.current = true
    onMonthSelect(addMonths(month, step))
  }

  return (
    <div className="flex w-[108px] shrink-0 flex-col">
      {/* 和右边星期那一行一样高，一月那一行正好对着格子的第一行。 */}
      <div className="flex h-8 shrink-0 items-center">
        <CalendarYearMenu
          month={month}
          today={today}
          summaries={summaries}
          onMonthSelect={onMonthSelect}
        >
          <button
            type="button"
            aria-label={`Year: ${year}`}
            className="inline-flex h-7 items-center gap-1 rounded-sm pr-1.5 pl-2.5 text-[15px] leading-none font-semibold tabular-nums outline-none transition-colors hover:bg-zinc-100 focus-visible:ring-2 focus-visible:ring-zinc-300 data-[state=open]:bg-zinc-100"
          >
            {year}
            <ChevronDown className="size-4 shrink-0 text-zinc-400" />
          </button>
        </CalendarYearMenu>
      </div>

      <div
        ref={listRef}
        role="tablist"
        aria-orientation="vertical"
        aria-label="Month"
        // 窗口很矮、十二个月放不下时才会滚。
        className="scrollbar-hidden flex min-h-0 flex-col gap-0.5 overflow-y-auto"
      >
        {MONTH_INDEXES.map((index) => {
          const date = new Date(year, index, 1)
          const selected = isSameMonth(date, month)

          return (
            <CalendarMonthOption
              key={index}
              role="tab"
              aria-selected={selected}
              aria-label={format(date, 'MMMM yyyy')}
              // 用 Tab 键进这一栏时，落在正在看的那个月上。
              tabIndex={selected ? 0 : -1}
              label={format(date, 'MMM')}
              selected={selected}
              isToday={isSameMonth(date, today)}
              summary={summaries.get(monthKey(date))}
              onClick={() => onMonthSelect(date)}
              onKeyDown={handleKeyDown}
            />
          )
        })}
      </div>
    </div>
  )
}
