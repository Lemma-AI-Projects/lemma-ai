import { type ComponentProps } from 'react'

import { CircularProgress } from '@/components/CircularProgress'
import { cn } from '@/lib/utils'
import { tallyPercent, type TaskTally } from './scheduleCalendarShared'

// 一个月的按钮：左边是月份的名字，右边一个小圆环（这个月做完了多少，没有安排就不画）。
// 月份栏里的一行、月份面板里的一格，用的都是它，所以两处看上去是同一种东西。
//
// - 正在看的那个月垫一层浅灰；
// - 今天所在的那个月，字深一档、加粗一档；
// - 没有安排的月份，字浅一档。
export function CalendarMonthOption({
  className,
  isToday,
  label,
  selected,
  summary,
  ...props
}: Omit<ComponentProps<'button'>, 'children'> & {
  isToday: boolean
  label: string
  selected: boolean
  // 这个月有几件事、做完了几件；没有安排是 undefined。
  summary: TaskTally | undefined
}) {
  return (
    <button
      type="button"
      {...props}
      className={cn(
        'flex h-8 shrink-0 items-center gap-1.5 rounded-sm px-2.5 text-[14px] outline-none transition-colors focus-visible:ring-2 focus-visible:ring-zinc-300 focus-visible:ring-inset',
        selected
          ? 'bg-zinc-200/60 font-medium text-zinc-950'
          : cn(
              'hover:bg-zinc-100 hover:text-zinc-950',
              isToday
                ? 'font-medium text-zinc-950'
                : summary
                  ? 'text-zinc-700'
                  : 'text-zinc-400'
            ),
        className
      )}
    >
      <span className="min-w-0 flex-1 truncate text-left tabular-nums">{label}</span>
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
}
