import { useLayoutEffect, useRef, type KeyboardEvent } from 'react'

import { CalendarMonthOption } from './CalendarMonthOption'
import { type TaskTally } from './scheduleCalendarShared'

// 月份栏里的一行。
export interface CalendarRailRow {
  key: string
  label: string
  // 读屏读到这一行时说的话，例如「November 2026」。
  ariaLabel: string
  selected: boolean
  // 今天在不在这个月里。
  isToday: boolean
  // 这个月有几件事、做完了几件；没有安排是 undefined。
  summary: TaskTally | undefined
  onSelect: () => void
}

// 月历左边的月份栏：上面是一列可以选的月份，最下面是一枚「Today」胶囊。
// 列哪几个月由外面决定（见 CalendarFrame），这里只管长什么样、怎么用键盘。
//
// - 每一行后面的小圆环是这个月做完了多少，没有安排的月份字浅一档。
// - 上下键在各行之间移动；到头了再按，交给 `onEdgeStep`。
export function CalendarRail({
  onEdgeStep,
  onToday,
  rows,
}: {
  // 在第一行按上（-1）、在最后一行按下（1）。
  onEdgeStep: (delta: number) => void
  onToday: () => void
  rows: CalendarRailRow[]
}) {
  const listRef = useRef<HTMLDivElement>(null)
  // 用键盘换了行：换完之后焦点要跟到新选中的那一行上。
  const focusSelectedRef = useRef(false)

  const selectedIndex = rows.findIndex((row) => row.selected)
  const selectedKey = selectedIndex >= 0 ? rows[selectedIndex].key : null

  // 选中的那一行不在这一栏里露着时（窗口矮、这一栏放不下十二个月），滚到看得见它。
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
    if (step === 0) {
      return
    }
    event.preventDefault()
    focusSelectedRef.current = true
    const next = rows[index + step]
    if (next) {
      next.onSelect()
    } else {
      onEdgeStep(step)
    }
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
        {rows.map((row, index) => (
          <CalendarMonthOption
            key={row.key}
            role="tab"
            aria-selected={row.selected}
            aria-label={row.ariaLabel}
            // 用 Tab 键进这一栏时，落在选中的那一行上。
            tabIndex={row.selected || (selectedIndex < 0 && index === 0) ? 0 : -1}
            label={row.label}
            selected={row.selected}
            isToday={row.isToday}
            summary={row.summary}
            onClick={row.onSelect}
            onKeyDown={(event) => handleKeyDown(event, index)}
          />
        ))}
      </div>

      <div className="flex shrink-0 pt-2">
        <button
          type="button"
          onClick={onToday}
          className="inline-flex h-7 w-full items-center justify-center rounded-full text-[13px] leading-none text-zinc-800 ring-1 ring-zinc-300 outline-none transition-colors ring-inset hover:bg-black/[0.05] hover:text-zinc-950 focus-visible:ring-2 focus-visible:ring-zinc-400"
        >
          Today
        </button>
      </div>
    </div>
  )
}
