import { useLayoutEffect, useMemo, useRef, type KeyboardEvent } from 'react'
import { addMonths, format, isSameMonth, startOfMonth } from 'date-fns'
import { ChevronLeft, ChevronRight } from 'lucide-react'

import { CalendarMonthOption } from './CalendarMonthOption'
import { monthKey, type TaskTally } from './scheduleCalendarShared'

// 月历左边的月份栏（第十轮）：上面是学习计划排到的那几个月，最下面是回到今天。
// 在「日环月历 6」那一栏的基础上改了一处：两头不再各多留一个「点了才会往外长」的月份。
//
// - 列的就是计划所在的月份（从第一件事那个月到最后一件事那个月；今天不在这一段里时延长到今天），
//   一个月一行，后面的小圆环是那个月做完了多少。这一栏是定下来的，不会越点越长。
// - 去这一栏以外的月份不靠它：靠标题旁边的年份（全年总览），或者最下面的翻月箭头，
//   看外面的 CalendarZoomFrame 选的是哪种做法。
//   正在看的月份不在这一栏里时，这一栏里没有选中的行：现在看的是计划以外的月份。
// - 一月带着年份；计划不是从今年开始的，第一行也带。
// - 上下键在各行之间移动。
export function CalendarPlanSidebar({
  month,
  onMonthSelect,
  onMonthStep,
  onToday,
  span,
  stepper,
  summaries,
  today,
}: {
  month: Date
  onMonthSelect: (month: Date) => void
  // 往前（-1）或往后（1）翻一个月。
  onMonthStep: (delta: number) => void
  onToday: () => void
  // 有安排的月份从哪个月到哪个月；一件事都没有时是 null。
  span: { first: Date; last: Date } | null
  // 最下面的「回到今天」两边要不要带翻月的箭头。
  stepper: boolean
  summaries: ReadonlyMap<string, TaskTally>
  today: Date
}) {
  const listRef = useRef<HTMLDivElement>(null)
  // 用键盘换了月：换完之后焦点要跟到新选中的那一行上。
  const focusSelectedRef = useRef(false)

  const rows = useMemo(() => {
    const current = startOfMonth(today)
    const first = span && span.first < current ? span.first : current
    const last = span && span.last > current ? span.last : current
    const list: { date: Date; label: string }[] = []
    for (let date = first; date <= last; date = addMonths(date, 1)) {
      const withYear =
        date.getMonth() === 0 ||
        (date === first && date.getFullYear() !== today.getFullYear())
      list.push({ date, label: format(date, withYear ? 'MMM yyyy' : 'MMM') })
    }
    return list
  }, [span, today])

  const selectedIndex = rows.findIndex((row) => isSameMonth(row.date, month))

  // 选中的那一行不在这一栏里露着时（计划很长、这一栏放不下），滚到看得见它。
  const selectedKey = monthKey(month)
  useLayoutEffect(() => {
    const list = listRef.current
    const selected = list?.querySelector<HTMLElement>('[aria-selected="true"]')
    if (!list || !selected) {
      return
    }
    const top = selected.offsetTop
    const bottom = top + selected.offsetHeight
    if (top < list.scrollTop) {
      list.scrollTop = top
    } else if (bottom > list.scrollTop + list.clientHeight) {
      list.scrollTop = bottom - list.clientHeight
    }
    if (focusSelectedRef.current) {
      focusSelectedRef.current = false
      selected.focus({ preventScroll: true })
    }
  }, [selectedKey])

  const handleKeyDown = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    const step = event.key === 'ArrowDown' ? 1 : event.key === 'ArrowUp' ? -1 : 0
    const next = rows[index + step]
    if (step === 0 || !next) {
      return
    }
    event.preventDefault()
    focusSelectedRef.current = true
    onMonthSelect(next.date)
  }

  return (
    <div className="flex w-[108px] shrink-0 flex-col">
      <div
        ref={listRef}
        role="tablist"
        aria-orientation="vertical"
        aria-label="Month"
        className="scrollbar-hidden relative flex min-h-0 flex-1 flex-col gap-0.5 overflow-y-auto"
      >
        {rows.map((row, index) => {
          const selected = index === selectedIndex

          return (
            <CalendarMonthOption
              key={monthKey(row.date)}
              role="tab"
              aria-selected={selected}
              aria-label={format(row.date, 'MMMM yyyy')}
              // 用 Tab 键进这一栏时，落在正在看的那个月上；看的是这一栏以外的月份时落在第一行。
              tabIndex={selected || (selectedIndex < 0 && index === 0) ? 0 : -1}
              label={row.label}
              selected={selected}
              isToday={isSameMonth(row.date, today)}
              summary={summaries.get(monthKey(row.date))}
              onClick={() => onMonthSelect(row.date)}
              onKeyDown={(event) => handleKeyDown(event, index)}
            />
          )
        })}
      </div>

      <div className="flex shrink-0 pt-2">
        {stepper ? (
          // 一枚胶囊分三段：上个月、回到今天、下个月。每一段悬停时各自垫一块圆角的底色。
          // 外面留 1px 给描边：垫的底色不会把描边盖住。
          <div
            role="group"
            aria-label="Month"
            className="flex h-7 w-full rounded-full p-px ring-1 ring-zinc-300 ring-inset"
          >
            <button
              type="button"
              aria-label="Previous month"
              onClick={() => onMonthStep(-1)}
              className="inline-flex w-[27px] shrink-0 items-center justify-center rounded-full text-zinc-500 outline-none transition-colors hover:bg-black/[0.05] hover:text-zinc-950 focus-visible:ring-2 focus-visible:ring-zinc-400 focus-visible:ring-inset"
            >
              <ChevronLeft className="size-4" />
            </button>
            <button
              type="button"
              onClick={onToday}
              className="min-w-0 flex-1 rounded-full text-[13px] leading-none text-zinc-800 outline-none transition-colors hover:bg-black/[0.05] hover:text-zinc-950 focus-visible:ring-2 focus-visible:ring-zinc-400 focus-visible:ring-inset"
            >
              Today
            </button>
            <button
              type="button"
              aria-label="Next month"
              onClick={() => onMonthStep(1)}
              className="inline-flex w-[27px] shrink-0 items-center justify-center rounded-full text-zinc-500 outline-none transition-colors hover:bg-black/[0.05] hover:text-zinc-950 focus-visible:ring-2 focus-visible:ring-zinc-400 focus-visible:ring-inset"
            >
              <ChevronRight className="size-4" />
            </button>
          </div>
        ) : (
          // 和「日环月历 6」里的那一枚一样，只是悬停时的底色深了一点，看得出来。
          <button
            type="button"
            onClick={onToday}
            className="inline-flex h-7 w-full items-center justify-center rounded-full text-[13px] leading-none text-zinc-800 ring-1 ring-zinc-300 outline-none transition-colors ring-inset hover:bg-black/[0.05] hover:text-zinc-950 focus-visible:ring-2 focus-visible:ring-zinc-400"
          >
            Today
          </button>
        )}
      </div>
    </div>
  )
}
