import { useEffect, useMemo, useRef, type KeyboardEvent } from 'react'
import { format, isSameMonth } from 'date-fns'

import { cn } from '@/lib/utils'
import { type ScheduleTask } from '../getScheduleTasks'
import { useFilteredTasksByDay, type CalendarFilters } from './calendarFilters'
import {
  CALENDAR_TILE_GAP,
  calendarTileClassName,
  calendarTileTrackColor,
} from './calendarTileStyles'
import {
  CALENDAR_DONE_COLOR,
  CALENDAR_OVERDUE_COLOR,
  getTaskStatus,
} from './scheduleCalendarShared'

const MONTH_INDEXES = Array.from({ length: 12 }, (_, index) => index)
// 一行排几个月，一共几行。
const COLUMNS = 4
const ROWS = 3
// 月份片的高最多是宽的多少倍：窗口又窄又高时不再往下撑。
const TILE_MAX_ASPECT = 1.3

// 画圆环用的坐标尺寸；实际多大跟着片走。
const RING_VIEW_SIZE = 64
const RING_STROKE_WIDTH = 3.2

// 一个月里有几件事、做完了几件、过了日子还没做完的有几件。
interface MonthTally {
  total: number
  done: number
  overdue: number
}

// 一个月的进度环：从正上方起顺时针，先是做完的（绿），接着是过了日子还没做完的（浅红），剩下的是浅灰。
// 和日期片里那一圈环是同一套颜色。
function MonthRing({ tally, trackColor }: { tally: MonthTally; trackColor: string }) {
  const center = RING_VIEW_SIZE / 2
  const radius = (RING_VIEW_SIZE - RING_STROKE_WIDTH) / 2
  const circumference = 2 * Math.PI * radius
  const doneLength = (tally.done / tally.total) * circumference
  const lateLength = ((tally.done + tally.overdue) / tally.total) * circumference

  return (
    <svg
      aria-hidden
      viewBox={`0 0 ${RING_VIEW_SIZE} ${RING_VIEW_SIZE}`}
      className="absolute inset-0 size-full"
    >
      <g
        fill="none"
        strokeWidth={RING_STROKE_WIDTH}
        strokeLinecap="round"
        transform={`rotate(-90 ${center} ${center})`}
      >
        <circle cx={center} cy={center} r={radius} stroke={trackColor} />
        {tally.overdue > 0 && (
          <circle
            cx={center}
            cy={center}
            r={radius}
            stroke={CALENDAR_OVERDUE_COLOR}
            strokeDasharray={`${lateLength} ${circumference - lateLength}`}
          />
        )}
        {tally.done > 0 && (
          <circle
            cx={center}
            cy={center}
            r={radius}
            stroke={CALENDAR_DONE_COLOR}
            strokeDasharray={`${doneLength} ${circumference - doneLength}`}
          />
        )}
      </g>
    </svg>
  )
}

// 一年的十二个月（第十一轮「年月两级」里，往上一级看到的格子）。
// 和月历是同一种东西、大一级：月历里一天一块片、片里一圈环套着几号；这里一个月一块片、片里一圈环套着月份。
//
// - 环是这个月做完了多少；没有安排的月份没有环、字浅一档。
// - 今天所在的那个月，名字下面一个小圆点。进来之前在看的那个月底色深一档，点它就是原路回去。
// - 点哪个月就进哪个月。
// - 筛了课程或者「做完没有」之后，环只算留下来的任务。
// - 方向键在十二个月之间移动。
export function CalendarYearGrid({
  autoFocus,
  className,
  filters,
  month,
  onMonthSelect,
  tasksByDay,
  today,
  year,
}: {
  // 是用键盘进来的：一进来就把焦点放到正在看的那个月上，接着按方向键、回车就能选。
  autoFocus: boolean
  className?: string
  filters: CalendarFilters
  // 进来之前正在看的那个月。
  month: Date
  // `viaKeyboard`：是用键盘选的。
  onMonthSelect: (month: Date, viaKeyboard: boolean) => void
  // 没筛过的全部任务。
  tasksByDay: ReadonlyMap<string, readonly ScheduleTask[]>
  today: Date
  year: number
}) {
  const gridRef = useRef<HTMLDivElement>(null)
  const shownTasksByDay = useFilteredTasksByDay(tasksByDay, filters)

  const tallies = useMemo(() => {
    const list: MonthTally[] = MONTH_INDEXES.map(() => ({ total: 0, done: 0, overdue: 0 }))
    for (const tasks of shownTasksByDay.values()) {
      for (const task of tasks) {
        if (task.date.getFullYear() !== year) {
          continue
        }
        const tally = list[task.date.getMonth()]
        tally.total += 1
        if (getTaskStatus(task) === 'done') {
          tally.done += 1
        } else if (task.overdue) {
          tally.overdue += 1
        }
      }
    }
    return list
  }, [shownTasksByDay, year])

  // 用 Tab 键进来时落在哪个月上：正在看的那个月；它不在这一年里就是今天那个月；再不在就是一月。
  const focusIndex =
    month.getFullYear() === year
      ? month.getMonth()
      : today.getFullYear() === year
        ? today.getMonth()
        : 0

  // 只在进来的那一下看 `autoFocus`。
  const autoFocusRef = useRef(autoFocus)
  useEffect(() => {
    if (autoFocusRef.current) {
      gridRef.current
        ?.querySelector<HTMLElement>('[tabindex="0"]')
        ?.focus({ preventScroll: true })
    }
  }, [])

  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const step =
      event.key === 'ArrowLeft'
        ? -1
        : event.key === 'ArrowRight'
          ? 1
          : event.key === 'ArrowUp'
            ? -COLUMNS
            : event.key === 'ArrowDown'
              ? COLUMNS
              : 0
    if (step === 0 || !(event.target instanceof HTMLElement)) {
      return
    }
    const current = Number(event.target.dataset.month)
    const next = gridRef.current?.querySelector<HTMLElement>(
      `[data-month="${current + step}"]`
    )
    if (next) {
      event.preventDefault()
      next.focus()
    }
  }

  return (
    // 外面这一层按宽度算格子区最高多高。
    <div className={cn('@container flex min-h-0 flex-col', className)}>
      <div
        ref={gridRef}
        role="group"
        aria-label={`${year}`}
        onKeyDown={handleKeyDown}
        className="@container-[size] grid min-h-0 flex-1 grid-cols-4 grid-rows-3 gap-1"
        style={{
          maxHeight: `calc((100cqw - ${(COLUMNS - 1) * CALENDAR_TILE_GAP}px) / ${COLUMNS} * ${
            TILE_MAX_ASPECT * ROWS
          } + ${(ROWS - 1) * CALENDAR_TILE_GAP}px)`,
        }}
      >
        {MONTH_INDEXES.map((index) => {
          const first = new Date(year, index, 1)
          const tally = tallies[index]
          const viewed = isSameMonth(first, month)
          const isToday = isSameMonth(first, today)

          return (
            <button
              key={index}
              type="button"
              data-month={index}
              tabIndex={index === focusIndex ? 0 : -1}
              aria-label={
                tally.total > 0
                  ? `${format(first, 'MMMM yyyy')}, ${tally.total} ${tally.total === 1 ? 'task' : 'tasks'}`
                  : format(first, 'MMMM yyyy')
              }
              aria-current={viewed ? 'true' : undefined}
              // 用键盘（回车、空格）触发的点击，detail 是 0。
              onClick={(event) => onMonthSelect(first, event.detail === 0)}
              className={cn(
                'flex min-h-0 min-w-0 items-center justify-center',
                calendarTileClassName({ inMonth: true, selected: viewed })
              )}
            >
              <span
                className="relative flex aspect-square items-center justify-center"
                // 圆环占一行高度的四成左右，片很窄时跟着宽度缩。
                style={{ height: 'clamp(56px, min(13cqh, 11.5cqw), 88px)' }}
              >
                {tally.total > 0 && (
                  <MonthRing tally={tally} trackColor={calendarTileTrackColor(viewed)} />
                )}
                <span
                  className={cn(
                    'text-[16px] leading-none transition-colors',
                    isToday
                      ? 'font-semibold text-zinc-950'
                      : tally.total > 0
                        ? 'font-medium text-zinc-950'
                        : 'text-zinc-400'
                  )}
                >
                  {format(first, 'MMM')}
                </span>
                {/* 今天所在的月：名字下面一个小圆点。 */}
                {isToday && (
                  <span
                    aria-hidden
                    className="absolute bottom-[22%] left-1/2 size-1 -translate-x-1/2 rounded-full bg-zinc-950"
                  />
                )}
              </span>
            </button>
          )
        })}
      </div>
    </div>
  )
}
