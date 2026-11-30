import { useLayoutEffect, useMemo, useRef, type KeyboardEvent } from 'react'
import {
  addMonths,
  addYears,
  differenceInCalendarMonths,
  format,
  startOfYear,
} from 'date-fns'

import { CircularProgress } from '@/components/CircularProgress'
import { cn } from '@/lib/utils'
import {
  getCenteredTopRow,
  getVisibleMonthRows,
  MONTH_ROW_GAP,
  MONTH_ROW_PITCH,
} from './calendarMonthRows'
import {
  monthKey,
  tallyPercent,
  useElementSize,
  type TaskTally,
} from './scheduleCalendarShared'

// 今天所在的那一年，前后各列多少年。
const RANGE_YEARS = 10

// 月历左边的月份栏：一条可以一直上下滚的月份，一个月一行，从上到下就是从过去到将来；
// 最下面是回到今天。
//
// - 想看哪个月，在这一栏里滚过去、点一下。近的月份就在眼前，远的月份滚几下就到，
//   不用一个月一个月地点，也没有「年」这一层：十二月下面接着就是一月，一月那一行带着年份。
// - 滚这一栏只是在找月份，右边的月历不跟着变；点了哪个月才看哪个月。键盘上下键一次翻一个月。
// - 每个月后面的小圆环是那个月做完了多少。没有安排的月份没有圆环、字也浅一档，
//   所以这份学习计划排在哪几个月一眼看得出来；筛了课程之后只算那门课。
// - 一栏正好放整数行，停下时对齐到整行，上下不会露出半行。
export function CalendarMonthScroller({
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
  const [areaRef, areaSize] = useElementSize<HTMLDivElement>()
  const scrollerRef = useRef<HTMLDivElement>(null)
  // 一打开先把正在看的那个月放到中间，只做一次。
  const positionedRef = useRef(false)
  // 用键盘翻了月：换完之后焦点要跟到新选中的那一行上。
  const focusSelectedRef = useRef(false)

  // 列哪些月：今天所在的那一年前后各十年，都是整年。
  const rows = useMemo(() => {
    const first = startOfYear(addYears(today, -RANGE_YEARS))
    return Array.from({ length: (RANGE_YEARS * 2 + 1) * 12 }, (_, index) => {
      const date = addMonths(first, index)
      return {
        date,
        key: monthKey(date),
        // 一月带着年份：这一栏里靠它认现在滚到了哪一年。
        label: format(date, date.getMonth() === 0 ? 'MMM yyyy' : 'MMM'),
        name: format(date, 'MMMM yyyy'),
      }
    })
  }, [today])

  // 某个月在第几行；不在这一栏里是 -1。
  const rowIndexOf = (date: Date): number => {
    const index = differenceInCalendarMonths(date, rows[0].date)
    return index >= 0 && index < rows.length ? index : -1
  }
  const rowCount = rows.length
  const selectedIndex = rowIndexOf(month)
  const todayIndex = rowIndexOf(today)
  // 这一栏放得下几整行。还没量到有多高时先不排。
  const visibleRows = areaSize ? getVisibleMonthRows(areaSize.height) : 0

  // 正在看的月份变了（点了邻月的日子、回到今天、清单滚到了别的月）而且不在这一栏里露着时，
  // 把它滚到中间；本来就露着的话不动，免得点一下整栏跟着跳。
  useLayoutEffect(() => {
    const scroller = scrollerRef.current
    if (!scroller || visibleRows === 0 || selectedIndex < 0) {
      return
    }
    const centeredTop =
      getCenteredTopRow(selectedIndex, visibleRows, rowCount) * MONTH_ROW_PITCH
    if (!positionedRef.current) {
      positionedRef.current = true
      scroller.scrollTop = centeredTop
    } else {
      const firstVisible = Math.round(scroller.scrollTop / MONTH_ROW_PITCH)
      if (selectedIndex < firstVisible || selectedIndex > firstVisible + visibleRows - 1) {
        scroller.scrollTo({ top: centeredTop, behavior: 'smooth' })
      }
    }
    if (focusSelectedRef.current) {
      focusSelectedRef.current = false
      scroller
        .querySelector<HTMLElement>('[aria-selected="true"]')
        ?.focus({ preventScroll: true })
    }
  }, [selectedIndex, visibleRows, rowCount])

  // 上下键一次翻一个月。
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
      <div ref={areaRef} className="min-h-0 flex-1">
        <div
          ref={scrollerRef}
          role="tablist"
          aria-orientation="vertical"
          aria-label="Month"
          className="scrollbar-hidden flex snap-y snap-mandatory flex-col gap-0.5 overflow-y-auto overscroll-contain"
          style={{ height: Math.max(visibleRows * MONTH_ROW_PITCH - MONTH_ROW_GAP, 0) }}
        >
          {rows.map((row, index) => {
            const selected = index === selectedIndex
            const summary = summaries.get(row.key)

            return (
              <button
                key={row.key}
                type="button"
                role="tab"
                aria-selected={selected}
                aria-label={row.name}
                // 用 Tab 键进这一栏时，落在正在看的那个月上。
                tabIndex={selected ? 0 : -1}
                onClick={() => onMonthSelect(row.date)}
                onKeyDown={(event) => handleKeyDown(event, index)}
                className={cn(
                  'flex h-8 shrink-0 snap-start items-center gap-1.5 rounded-sm px-2.5 text-[14px] outline-none transition-colors focus-visible:ring-2 focus-visible:ring-zinc-300 focus-visible:ring-inset',
                  selected
                    ? 'bg-zinc-200/60 font-medium text-zinc-950'
                    : cn(
                        'hover:bg-zinc-100 hover:text-zinc-950',
                        // 今天所在的那个月，没选中时字也深一档；没有安排的月份退后一档。
                        index === todayIndex
                          ? 'font-medium text-zinc-950'
                          : summary
                            ? 'text-zinc-700'
                            : 'text-zinc-400'
                      )
                )}
              >
                <span className="min-w-0 flex-1 truncate text-left tabular-nums">
                  {row.label}
                </span>
                {summary && (
                  <CircularProgress
                    value={tallyPercent(summary)}
                    size={14}
                    strokeWidth={2.5}
                    trackColor="#d4d4d8"
                  />
                )}
              </button>
            )
          })}
        </div>
      </div>

      <div className="flex shrink-0 pt-2">
        <button
          type="button"
          onClick={() => {
            onToday()
            // 本来就在看这个月、只是这一栏被滚走了的时候，也要滚回来。
            if (todayIndex >= 0) {
              scrollerRef.current?.scrollTo({
                top: getCenteredTopRow(todayIndex, visibleRows, rowCount) * MONTH_ROW_PITCH,
                behavior: 'smooth',
              })
            }
          }}
          className="inline-flex h-7 w-full items-center justify-center rounded-full text-[13px] leading-none text-zinc-800 ring-1 ring-zinc-300 outline-none transition-colors ring-inset hover:bg-zinc-100 hover:text-zinc-950 focus-visible:ring-2 focus-visible:ring-zinc-400"
        >
          Today
        </button>
      </div>
    </div>
  )
}
