import { useState, type ComponentProps, type ReactElement } from 'react'
import { format } from 'date-fns'
import { Tooltip as TooltipPrimitive } from 'radix-ui'

import { CircularProgress } from '@/components/CircularProgress'
import { cn } from '@/lib/utils'
import { dayKey, type ScheduleTask } from '../getScheduleTasks'
import {
  CALENDAR_DONE_COLOR,
  CALENDAR_OVERDUE_COLOR,
  getTaskStatus,
} from './scheduleCalendarShared'

// 星期那一行（Mon … Sun）。
export function CalendarWeekdayRow({
  className,
  days,
}: {
  className?: string
  // 任意一周的七天，只用来取星期的名字。
  days: Date[]
}) {
  return (
    <div role="row" className={cn('grid shrink-0 grid-cols-7', className)}>
      {days.map((day) => (
        <div
          key={day.getDay()}
          role="columnheader"
          className="flex items-center justify-center text-xs leading-4 text-zinc-500"
        >
          {format(day, 'EEE')}
        </div>
      ))}
    </div>
  )
}

// 格子里的日期数字：只写几号。今天怎么标由调用的地方决定（数字下面一个小圆点）。
export function CalendarDayNumber({
  className,
  day,
  isToday,
}: {
  className?: string
  day: Date
  isToday: boolean
}) {
  return (
    <time
      dateTime={dayKey(day)}
      aria-current={isToday ? 'date' : undefined}
      className={cn(
        'inline-flex h-[22px] min-w-[22px] shrink-0 items-center justify-center rounded-full text-[13px] leading-none font-medium whitespace-nowrap tabular-nums',
        className
      )}
    >
      {format(day, 'd')}
    </time>
  )
}

const TASK_GLYPH_SIZE = 14

// 一个任务的小状态图标：做完是绿色实心对勾，没做完是一圈进度环；
// 过了日子还没做完的，环的底色是浅红。
function TaskStatusGlyph({ task }: { task: ScheduleTask }) {
  if (getTaskStatus(task) === 'done') {
    return (
      <svg
        aria-hidden
        width={TASK_GLYPH_SIZE}
        height={TASK_GLYPH_SIZE}
        viewBox="0 0 12 12"
        className="shrink-0"
      >
        <circle cx="6" cy="6" r="6" fill={CALENDAR_DONE_COLOR} />
        <path
          d="M3.5 6.2 5.2 7.9 8.5 4.4"
          fill="none"
          stroke="#fff"
          strokeWidth="1.5"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    )
  }

  return (
    <CircularProgress
      value={task.progressRatio * 100}
      size={TASK_GLYPH_SIZE}
      strokeWidth={TASK_GLYPH_SIZE * 0.19}
      trackColor={task.overdue ? CALENDAR_OVERDUE_COLOR : '#d4d4d8'}
    />
  )
}

// 鼠标在某一天上停一下，浮出这一天的任务名。格子里只画圆环、不写任务名：
// 不用点进去、不改变选中的日期，就能看一眼这天有什么。没有任务的日子不浮。
// 不管浮不浮，包在外面的结构都一样：格子不会因为「有没有任务」变了而被重新创建，
// 它身上的过渡动画（换底色）才接得上。
// 用它的日历外面要包一层 CalendarDayPeekProvider。
export function CalendarDayPeek({
  children,
  tasks,
}: {
  children: ReactElement
  tasks: readonly ScheduleTask[]
}) {
  const [open, setOpen] = useState(false)
  const inactive = tasks.length === 0

  return (
    <TooltipPrimitive.Root open={open && !inactive} onOpenChange={setOpen}>
      <TooltipPrimitive.Trigger
        asChild
        // 不该浮的时候，连「准备浮出来」这一步也拦掉：这一天不会在背后被记成「已经浮出来了」，
        // 之后它有了任务（比如换了筛选），不会不等鼠标停一下就直接冒出来。
        onPointerMove={inactive ? (event) => event.preventDefault() : undefined}
      >
        {children}
      </TooltipPrimitive.Trigger>
      <TooltipPrimitive.Portal>
        <TooltipPrimitive.Content
          side="top"
          sideOffset={6}
          collisionPadding={8}
          className="z-50 w-fit max-w-60 min-w-40 origin-(--radix-tooltip-content-transform-origin) animate-in rounded-lg border bg-popover p-1 text-popover-foreground fade-in-0 zoom-in-95 data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=closed]:zoom-out-95"
        >
          <ul>
            {tasks.map((task) => (
              <li
                key={task.id}
                className="flex items-center gap-2.5 px-2 py-1.5 text-[14px] leading-5 text-zinc-950"
              >
                <TaskStatusGlyph task={task} />
                <span className="min-w-0 flex-1 truncate">{task.title}</span>
              </li>
            ))}
          </ul>
        </TooltipPrimitive.Content>
      </TooltipPrimitive.Portal>
    </TooltipPrimitive.Root>
  )
}

// 停一小会儿才浮出来；已经浮出一个之后，移到旁边的日子马上换。
export function CalendarDayPeekProvider(
  props: ComponentProps<typeof TooltipPrimitive.Provider>
) {
  return <TooltipPrimitive.Provider delayDuration={350} skipDelayDuration={200} {...props} />
}
