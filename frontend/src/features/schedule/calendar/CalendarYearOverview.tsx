import { useEffect, useMemo, useRef, type KeyboardEvent } from 'react'
import { format, isSameDay, isSameMonth } from 'date-fns'

import { cn } from '@/lib/utils'
import { dayKey, type ScheduleTask } from '../getScheduleTasks'
import {
  NO_TASKS,
  useFilteredTasksByDay,
  type CalendarFilters,
} from './calendarFilters'
import { calendarTileClassName, calendarTileTrackColor } from './calendarTileStyles'
import {
  CALENDAR_DONE_COLOR,
  CALENDAR_OVERDUE_COLOR,
  getMonthWeeks,
  getTaskStatus,
} from './scheduleCalendarShared'

const MONTH_INDEXES = Array.from({ length: 12 }, (_, index) => index)
// 小月历里一个点多大：跟着片的宽度走，最小 5px、最大 11px。
const DOT_SIZE_CLASS_NAME = 'size-[clamp(5px,4.4cqw,11px)] shrink-0'
// 一行排几个月。
const COLUMNS = 4

// 有安排、还没做完、也还没过日子的那一天。
const SCHEDULED_COLOR = '#8f8f97'
// 今天。
const TODAY_COLOR = '#09090b'

// 有安排的一天在全年总览里是什么颜色：都做完了是绿色；过了日子还有没做完的是浅红；
// 还没到日子的是灰色。和月历里圆环的三种颜色是同一套。
function getTaskDayColor(tasks: readonly ScheduleTask[]): string {
  if (tasks.every((task) => getTaskStatus(task) === 'done')) {
    return CALENDAR_DONE_COLOR
  }
  return tasks.some((task) => task.overdue) ? CALENDAR_OVERDUE_COLOR : SCHEDULED_COLOR
}

// 全年总览：把月历「拉远」之后看到的东西。一年十二个月，每个月一块片，和月历里的日期片是同一种。
//
// - 片里是这个月的一张小月历，一天一个点：哪几天有安排、做完了没有，全年一眼看得到。
//   有安排的日子是一个带颜色的大点，没有安排的日子是一个浅灰的小点，只用来看出这个月的形状。
//   这是月份栏里没有的东西，所以它不是又一个「选月份」的地方，而是月历的另一个远近。
// - 点哪个月就回到那个月。正在看的那个月底色深一档（点它就是原路回去），今天是一个黑点。
// - 筛了课程或者「做完没有」之后，只画留下来的任务。
// - 方向键在十二个月之间移动；按 Esc 回去（由外面的 CalendarZoomFrame 处理）。
export function CalendarYearOverview({
  autoFocus,
  className,
  filters,
  month,
  onMonthSelect,
  tasksByDay,
  today,
  year,
}: {
  // 是用键盘打开的：一打开就把焦点放到正在看的那个月上，接着按方向键、回车就能选。
  // 用鼠标打开的不放，免得那个月平白多出一圈焦点框。
  autoFocus: boolean
  className?: string
  filters: CalendarFilters
  // 拉远之前正在看的那个月。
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

  const months = useMemo(
    () =>
      MONTH_INDEXES.map((index) => {
        const first = new Date(year, index, 1)
        return { first, weeks: getMonthWeeks(first) }
      }),
    [year]
  )

  // 用 Tab 键进来时落在哪个月上：正在看的那个月；它不在这一年里就是今天那个月；再不在就是一月。
  const focusIndex =
    month.getFullYear() === year
      ? month.getMonth()
      : today.getFullYear() === year
        ? today.getMonth()
        : 0

  // 只在打开的那一下看 `autoFocus`。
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
    <div
      ref={gridRef}
      role="group"
      aria-label={`${year}`}
      onKeyDown={handleKeyDown}
      className={cn('grid grid-cols-4 grid-rows-3 gap-1', className)}
    >
      {months.map(({ first, weeks }, index) => {
        const viewed = isSameMonth(first, month)
        const emptyColor = calendarTileTrackColor(viewed)
        let taskCount = 0
        for (const week of weeks) {
          for (const day of week) {
            if (isSameMonth(day, first)) {
              taskCount += shownTasksByDay.get(dayKey(day))?.length ?? 0
            }
          }
        }

        return (
          <button
            key={index}
            type="button"
            data-month={index}
            tabIndex={index === focusIndex ? 0 : -1}
            aria-label={
              taskCount > 0
                ? `${format(first, 'MMMM yyyy')}, ${taskCount} ${taskCount === 1 ? 'task' : 'tasks'}`
                : format(first, 'MMMM yyyy')
            }
            aria-current={viewed ? 'true' : undefined}
            // 用键盘（回车、空格）触发的点击，detail 是 0。
            onClick={(event) => onMonthSelect(first, event.detail === 0)}
            className={cn(
              // 片的左右内边距 10px：月份的名字和上面的标题左对齐在同一条竖线上。
              '@container flex min-h-0 min-w-0 flex-col p-2.5 text-left',
              calendarTileClassName({ inMonth: true, selected: viewed })
            )}
          >
            <span
              className={cn(
                'flex h-5 shrink-0 items-center text-[14px] leading-none',
                // 没有安排的月份，名字浅一档，和月份栏一样。
                taskCount > 0 || isSameMonth(first, today)
                  ? 'font-medium text-zinc-950'
                  : 'text-zinc-400'
              )}
            >
              {format(first, 'MMMM')}
            </span>
            {/* 小月历：固定六行，横向和纵向的间隔差不多一样大；片不够高时纵向压紧一点。 */}
            <span
              aria-hidden
              className="mt-2 grid min-h-0 w-full shrink grid-rows-6"
              style={{ height: '86cqw' }}
            >
              {weeks.map((week) => (
                <span key={dayKey(week[0])} className="flex items-center justify-between">
                  {week.map((day) => {
                    // 邻月的日子不画，只占着位置。
                    if (!isSameMonth(day, first)) {
                      return <span key={dayKey(day)} className={DOT_SIZE_CLASS_NAME} />
                    }
                    const tasks = shownTasksByDay.get(dayKey(day)) ?? NO_TASKS
                    const isToday = isSameDay(day, today)
                    return (
                      <span
                        key={dayKey(day)}
                        className={cn(
                          DOT_SIZE_CLASS_NAME,
                          'rounded-full',
                          // 没有安排的日子是小点。
                          tasks.length === 0 && !isToday && 'scale-[0.6]'
                        )}
                        style={{
                          // 今天是一个黑点，和月历里数字下面的那个小黑点是同一个意思。
                          backgroundColor: isToday
                            ? TODAY_COLOR
                            : tasks.length > 0
                              ? getTaskDayColor(tasks)
                              : emptyColor,
                        }}
                      />
                    )
                  })}
                </span>
              ))}
            </span>
          </button>
        )
      })}
    </div>
  )
}
