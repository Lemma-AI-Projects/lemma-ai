import { useLayoutEffect, useMemo, useRef, type KeyboardEvent } from 'react'
import { addMonths, format, isSameMonth, startOfMonth } from 'date-fns'

import { cn } from '@/lib/utils'
import { CalendarMonthOption } from './CalendarMonthOption'
import { monthKey, type TaskTally } from './scheduleCalendarShared'

// 月历左边的月份栏：只列学习计划所在的那几个月（从第一件事那个月到最后一件事那个月），
// 一个月一行，后面的小圆环是那个月做完了多少。
//
// - 这一栏是定下来的：不会滚出一长串，也不会越点越长。每一行都有安排，都值得点。
// - 去计划以外的月份不靠这一栏，靠顶栏的年月标题（点开是月份面板）。
//   正在看的月份不在计划里时，它单独列在这一栏的上面或下面、和计划隔开一点：
//   这一栏里始终有一行是选中的，看得出现在在哪、离计划是在前还是在后。
// - 筛了课程之后圆环只算那门课，没有这门课的月份圆环消失、字变浅。
export function CalendarPlanRail({
  month,
  onMonthSelect,
  span,
  summaries,
  today,
}: {
  month: Date
  onMonthSelect: (month: Date) => void
  // 有安排的月份从哪个月到哪个月；一件事都没有时是 null。
  span: { first: Date; last: Date } | null
  summaries: ReadonlyMap<string, TaskTally>
  today: Date
}) {
  const listRef = useRef<HTMLDivElement>(null)
  // 用键盘翻了月：换完之后焦点要跟到新选中的那一行上。
  const focusSelectedRef = useRef(false)

  const rows = useMemo(() => {
    const viewed = startOfMonth(month)
    const before = span === null || viewed < span.first
    const after = span !== null && viewed > span.last
    const list: { date: Date; label: string; outside: 'before' | 'after' | null }[] = []
    // 计划以外的那个月总是带着年份。
    const outsideRow = (outside: 'before' | 'after') => ({
      date: viewed,
      label: format(viewed, 'MMM yyyy'),
      outside,
    })

    if (before) {
      list.push(outsideRow('before'))
    }
    if (span) {
      for (let date = span.first; date <= span.last; date = addMonths(date, 1)) {
        // 一月带着年份；计划不是从今年开始的，第一行也带。
        const withYear =
          date.getMonth() === 0 ||
          (date === span.first && date.getFullYear() !== today.getFullYear())
        list.push({ date, label: format(date, withYear ? 'MMM yyyy' : 'MMM'), outside: null })
      }
    }
    if (after) {
      list.push(outsideRow('after'))
    }
    return list
  }, [month, span, today])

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

  // 上下键在这一栏的各行之间移动。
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
    <div
      ref={listRef}
      role="tablist"
      aria-orientation="vertical"
      aria-label="Month"
      className="scrollbar-hidden relative flex w-[108px] shrink-0 flex-col gap-0.5 overflow-y-auto"
    >
      {rows.map((row, index) => {
        const selected = isSameMonth(row.date, month)

        return (
          <CalendarMonthOption
            key={monthKey(row.date)}
            role="tab"
            aria-selected={selected}
            aria-label={format(row.date, 'MMMM yyyy')}
            // 用 Tab 键进这一栏时，落在正在看的那个月上。
            tabIndex={selected ? 0 : -1}
            label={row.label}
            selected={selected}
            isToday={isSameMonth(row.date, today)}
            summary={summaries.get(monthKey(row.date))}
            // 计划以外的那个月和计划隔开一点。只有它一行（一件事都没有）时不用隔。
            className={cn(
              rows.length > 1 && row.outside === 'before' && 'mb-2',
              row.outside === 'after' && 'mt-2'
            )}
            onClick={() => onMonthSelect(row.date)}
            onKeyDown={(event) => handleKeyDown(event, index)}
          />
        )
      })}
    </div>
  )
}
