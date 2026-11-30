import { useLayoutEffect, useRef, type KeyboardEvent } from 'react'
import { addMonths, format, isSameMonth } from 'date-fns'
import { ChevronDown } from 'lucide-react'

import { CalendarMonthOption } from './CalendarMonthOption'
import { CalendarYearMenu } from './CalendarYearMenu'
import { monthKey, type TaskTally } from './scheduleCalendarShared'

const MONTH_INDEXES = Array.from({ length: 12 }, (_, index) => index)

// 月历左边的侧栏，从上到下占满整个高度：年份；这一年的十二个月；回到今天。
// 「去哪个月」只有这一处，别的地方不再有选月份的东西。
//
// - 年份在最上面，和右边的月份标题在同一行上、一样大、一样粗：左边是哪一年，右边是哪个月，
//   两个词合起来就是年月。
//   它是一个菜单（CalendarYearMenu），不是一对箭头：平时就是这一栏的标题，要换年的时候点开选。
// - 十二个月把中间的高度平分，不多不少、不滚、不变长，这一栏从上到下都是满的。
//   每个月后面的小圆环是那个月做完了多少，没有安排的月份字浅一档。进度只在这里出现一次。
// - 最下面是回到今天：和月份是同一种行，右边是一块写着今天几号的小日期片，
//   和右边月历里的日期片是同一种东西，点它就是去那一块。
// - 上下键一次翻一个月，十二月再往下就是下一年的一月。
export function CalendarYearSidebar({
  month,
  onMonthSelect,
  onToday,
  summaries,
  today,
}: {
  month: Date
  onMonthSelect: (month: Date) => void
  onToday: () => void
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
      {/* 和右边的顶栏一样高：年份和月份标题在同一行上。 */}
      <div className="flex h-[60px] shrink-0 items-center">
        <CalendarYearMenu
          month={month}
          today={today}
          summaries={summaries}
          onMonthSelect={onMonthSelect}
        >
          <button
            type="button"
            aria-label={`Year: ${year}`}
            // 字号、字重和右边的月份标题一样（见 CalendarSplitFrame）。
            className="inline-flex h-9 items-center gap-1 rounded-lg pr-1 pl-2.5 text-[22px] leading-none font-semibold tracking-[-0.02em] text-zinc-950 tabular-nums outline-none transition-colors hover:bg-black/[0.04] focus-visible:ring-2 focus-visible:ring-zinc-300 data-[state=open]:bg-black/[0.04]"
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
        // 十二行平分高度；窗口很矮、一行不到 32px 时才会滚。
        className="scrollbar-hidden flex min-h-0 flex-1 flex-col gap-0.5 overflow-y-auto"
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
              // 一行有半块日期片那么高，圆角也跟着日期片走。
              className="h-auto min-h-8 flex-1 rounded-[10px]"
              onClick={() => onMonthSelect(date)}
              onKeyDown={handleKeyDown}
            />
          )
        })}
      </div>

      <button
        type="button"
        onClick={onToday}
        // 和上面的月份隔开一点：它不是第十三个月。
        className="group mt-3 flex h-8 shrink-0 items-center gap-1.5 rounded-[10px] px-2.5 text-[14px] text-zinc-700 outline-none transition-colors hover:bg-zinc-100 hover:text-zinc-950 focus-visible:ring-2 focus-visible:ring-zinc-300 focus-visible:ring-inset"
      >
        <span className="min-w-0 flex-1 text-left">Today</span>
        {/* 今天几号，画成一块小日期片。 */}
        <span
          aria-hidden
          className="inline-flex size-5 shrink-0 items-center justify-center rounded-[6px] bg-zinc-200/70 text-[11.5px] leading-none font-semibold text-zinc-800 tabular-nums transition-colors group-hover:bg-zinc-300/70 group-hover:text-zinc-950"
        >
          {format(today, 'd')}
        </span>
      </button>
    </div>
  )
}
