import { useLayoutEffect, useMemo, useRef, type KeyboardEvent } from 'react'
import { addMonths, format, isSameMonth, startOfMonth } from 'date-fns'

import { CircularProgress } from '@/components/CircularProgress'
import { cn } from '@/lib/utils'
import {
  monthKey,
  tallyPercent,
  useElementSize,
  type TaskTally,
} from './scheduleCalendarShared'

// 一行的高度、行与行之间的缝（和 h-8、gap-0.5 对应）。
const ROW_HEIGHT = 32
const ROW_GAP = 2
const ROW_PITCH = ROW_HEIGHT + ROW_GAP

// 把第 `index` 行放到中间时，这一栏最上面露出来的是第几行。
function getCenteredTopRow(index: number, visibleRows: number, rowCount: number): number {
  return Math.min(
    Math.max(index - Math.floor((visibleRows - 1) / 2), 0),
    Math.max(rowCount - visibleRows, 0)
  )
}

// 月历左边的月份栏：这份学习计划排到了哪几个月，一个月一行，从上到下就是从过去到将来；
// 最下面是回到今天。
//
// - 只列有安排的月份（从第一件事那个月到最后一件事那个月），不是一年十二个月，
//   所以没有用不上的空行，也没有「年」这一层：十二月下面接着就是一月，只有一月那一行带着年份。
// - 两头各多留一个月。想再往外看，点它就过去了，然后那一头又多出一个月；
//   翻月全在这一栏里，所以顶栏不用放箭头。键盘上下键也是一次翻一个月。
// - 每个月后面的小圆环是那个月做完了多少。筛了课程之后只算那门课，
//   没有这门课的月份圆环消失、字变浅：这门课排在哪几个月、各做到哪了，一眼看得出来。
// - 月份多到一栏放不下时可以上下滚，停下时对齐到整行，上下不会露出半行。
export function CalendarMonthTimeline({
  month,
  onMonthSelect,
  onToday,
  span,
  summaries,
  today,
}: {
  month: Date
  onMonthSelect: (month: Date) => void
  onToday: () => void
  // 有安排的月份从哪个月到哪个月；一件事都没有时是 null。
  span: { first: Date; last: Date } | null
  summaries: ReadonlyMap<string, TaskTally>
  today: Date
}) {
  const [areaRef, areaSize] = useElementSize<HTMLDivElement>()
  const scrollerRef = useRef<HTMLDivElement>(null)
  // 一打开先把正在看的那个月放到中间，只做一次。
  const positionedRef = useRef(false)
  // 用键盘翻了月：换完之后焦点要跟到新选中的那一行上。
  const focusSelectedRef = useRef(false)

  // 列哪些月：有安排的那一段；今天和正在看的月份不在这一段里时，延长到它们。两头各多留一个月。
  const months = useMemo(() => {
    const anchors = [startOfMonth(today), startOfMonth(month)]
    if (span) {
      anchors.push(span.first, span.last)
    }
    const times = anchors.map((anchor) => anchor.getTime())
    const first = addMonths(new Date(Math.min(...times)), -1)
    const last = addMonths(new Date(Math.max(...times)), 1)
    const list: Date[] = []
    for (let item = first; item <= last; item = addMonths(item, 1)) {
      list.push(item)
    }
    return list
  }, [month, span, today])

  const rowCount = months.length
  const selectedIndex = months.findIndex((item) => isSameMonth(item, month))
  const todayIndex = months.findIndex((item) => isSameMonth(item, today))
  // 这一栏放得下几整行。还没量到有多高时先不排。
  const visibleRows = areaSize
    ? Math.max(Math.floor((areaSize.height + ROW_GAP) / ROW_PITCH), 1)
    : 0

  // 正在看的月份变了（点了邻月的日子、回到今天、清单滚到了别的月）而且不在这一栏里露着时，
  // 把它滚到中间；本来就露着的话不动，免得点一下整栏跟着跳。
  useLayoutEffect(() => {
    const scroller = scrollerRef.current
    if (!scroller || visibleRows === 0 || selectedIndex < 0) {
      return
    }
    const centeredTop = getCenteredTopRow(selectedIndex, visibleRows, rowCount) * ROW_PITCH
    if (!positionedRef.current) {
      positionedRef.current = true
      scroller.scrollTop = centeredTop
    } else {
      const firstVisible = Math.round(scroller.scrollTop / ROW_PITCH)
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

  // 上下键一次翻一个月。两头各多留了一个月，所以前后总有下一个。
  const handleKeyDown = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    const step = event.key === 'ArrowDown' ? 1 : event.key === 'ArrowUp' ? -1 : 0
    const next = months[index + step]
    if (step === 0 || !next) {
      return
    }
    event.preventDefault()
    focusSelectedRef.current = true
    onMonthSelect(next)
  }

  return (
    <div className="flex w-[108px] shrink-0 flex-col">
      <div ref={areaRef} className="min-h-0 flex-1">
        <div
          ref={scrollerRef}
          role="tablist"
          aria-orientation="vertical"
          aria-label="Month"
          className="scrollbar-hidden flex snap-y snap-mandatory flex-col gap-0.5 overflow-y-auto"
          style={{ height: Math.max(visibleRows * ROW_PITCH - ROW_GAP, 0) }}
        >
          {months.map((item, index) => {
            const selected = index === selectedIndex
            const summary = summaries.get(monthKey(item))

            return (
              <button
                key={monthKey(item)}
                type="button"
                role="tab"
                aria-selected={selected}
                aria-label={format(item, 'MMMM yyyy')}
                // 用 Tab 键进这一栏时，落在正在看的那个月上。
                tabIndex={selected ? 0 : -1}
                onClick={() => onMonthSelect(item)}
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
                <span className="min-w-0 flex-1 truncate text-left">
                  {format(item, 'MMM')}
                  {/* 一月带着年份：这一栏里只靠它认现在是哪一年。 */}
                  {item.getMonth() === 0 && (
                    <span className="ml-1 font-normal text-zinc-400 tabular-nums">
                      {format(item, 'yyyy')}
                    </span>
                  )}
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
                top: getCenteredTopRow(todayIndex, visibleRows, rowCount) * ROW_PITCH,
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
