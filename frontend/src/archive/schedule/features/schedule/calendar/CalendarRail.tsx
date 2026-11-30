import { useLayoutEffect, useRef, type KeyboardEvent } from 'react'
import { ChevronLeft, ChevronRight } from 'lucide-react'

import { cn } from '@/lib/utils'
import { CalendarMonthOption } from './CalendarMonthOption'
import { type TaskTally } from './scheduleCalendarShared'

// 月历左边那一栏里的一行。
export interface CalendarRailRow {
  key: string
  label: string
  // 读屏读到这一行时说的话，例如「November 2026」。
  ariaLabel: string
  selected: boolean
  // 今天在不在这一行里（这个月、这一年）。
  isToday: boolean
  // 这一行有几件事、做完了几件；没有安排是 undefined。
  summary: TaskTally | undefined
  // 和别的行隔开一点：在上面隔开，还是在下面隔开。
  detached?: 'above' | 'below'
  onSelect: () => void
}

// 月历左边的那一栏（第十一轮起）：上面是一列可以选的行，最下面是一枚「‹ Today ›」胶囊；
// 没传 `onStep` 时两边没有箭头，就是一枚「Today」。
// 列的是月份还是年份由外面决定（见 CalendarLevelFrame），这里只管长什么样、怎么用键盘。
//
// - 每一行后面的小圆环是这一行做完了多少，没有安排的行字浅一档。
// - 上下键在各行之间移动；到头了再按，交给 `onEdgeStep`（没传就不动）。
// - 最下面的胶囊分三段：往前一步、回到今天、往后一步。一步是多大（一个月、一年）由外面决定。
export function CalendarRail({
  animated,
  label,
  nextLabel,
  onEdgeStep,
  onStep,
  onToday,
  previousLabel,
  rows,
}: {
  // 这一列是刚换上来的（月份换成年份，或者反过来）：淡入一下。
  animated: boolean
  // 这一列是什么，读屏用，例如「Month」。
  label: string
  nextLabel?: string
  onEdgeStep?: (delta: number) => void
  // 往前（-1）或往后（1）一步。不传就没有两边的箭头。
  onStep?: (delta: number) => void
  onToday: () => void
  previousLabel?: string
  rows: CalendarRailRow[]
}) {
  const listRef = useRef<HTMLDivElement>(null)
  // 用键盘换了行：换完之后焦点要跟到新选中的那一行上。
  const focusSelectedRef = useRef(false)

  const selectedIndex = rows.findIndex((row) => row.selected)
  const selectedKey = selectedIndex >= 0 ? rows[selectedIndex].key : null

  // 选中的那一行不在这一栏里露着时（行很多、这一栏放不下），滚到看得见它。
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
    const next = rows[index + step]
    if (!next && !onEdgeStep) {
      return
    }
    event.preventDefault()
    focusSelectedRef.current = true
    if (next) {
      next.onSelect()
    } else {
      onEdgeStep?.(step)
    }
  }

  const stepButtonClassName =
    'inline-flex w-[27px] shrink-0 items-center justify-center rounded-full text-zinc-500 outline-none transition-colors hover:bg-black/[0.05] hover:text-zinc-950 focus-visible:ring-2 focus-visible:ring-zinc-400 focus-visible:ring-inset'

  return (
    <div className="flex w-[108px] shrink-0 flex-col">
      <div
        // 换了一列（月份换成年份）就整个重建：滚到的位置不带过去，淡入也重新来一次。
        key={label}
        ref={listRef}
        role="tablist"
        aria-orientation="vertical"
        aria-label={label}
        className={cn(
          'scrollbar-hidden relative flex min-h-0 flex-1 flex-col gap-0.5 overflow-y-auto',
          animated && 'animate-in duration-200 ease-out fade-in-0 motion-reduce:animate-none'
        )}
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
            className={cn(
              row.detached === 'above' && 'mt-2',
              row.detached === 'below' && 'mb-2'
            )}
            onClick={row.onSelect}
            onKeyDown={(event) => handleKeyDown(event, index)}
          />
        ))}
      </div>

      <div className="flex shrink-0 pt-2">
        {onStep ? (
          // 一枚胶囊分三段，每一段悬停时各自垫一块圆角的底色。
          // 外面留 1px 给描边：垫的底色不会把描边盖住。
          <div
            role="group"
            aria-label={label}
            className="flex h-7 w-full rounded-full p-px ring-1 ring-zinc-300 ring-inset"
          >
            <button
              type="button"
              aria-label={previousLabel}
              onClick={() => onStep(-1)}
              className={stepButtonClassName}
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
              aria-label={nextLabel}
              onClick={() => onStep(1)}
              className={stepButtonClassName}
            >
              <ChevronRight className="size-4" />
            </button>
          </div>
        ) : (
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
