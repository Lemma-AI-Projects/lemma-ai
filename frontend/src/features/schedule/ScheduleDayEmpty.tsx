import { format } from 'date-fns'
import { ArrowRight } from 'lucide-react'

import { DayRing } from './calendar/DayRing'
import type { ScheduleTask } from './getScheduleTasks'
import {
  DAY_STATE_CENTERED_CLASS_NAME,
  DAY_STATE_HEADLINE_CLASS_NAME,
  DAY_STATE_NOTE_CLASS_NAME,
} from './scheduleDayStateStyles'

/**
 * 左栏：所选日期没有任务时显示的内容。
 *
 * 一大一小两行字（见 scheduleDayStateStyles）：上面「Nothing planned」，下面说下一个有任务的是哪一天。
 * 再下面一块月历里的那种日期片，带着那天的环，点它就过去。
 * 往后再没有任务时没有日期片，第二行换成一句带着星期几的话，例如「A free Friday.」。
 */
export function ScheduleDayEmpty({
  date,
  nextTasks,
  onSelectDate,
}: {
  date: Date
  // 这一天之后最近的一个有任务的日子里的任务；没有是 null。
  nextTasks: readonly ScheduleTask[] | null
  onSelectDate: (date: Date) => void
}) {
  const nextDate = nextTasks?.[0]?.date ?? null

  return (
    <div className={DAY_STATE_CENTERED_CLASS_NAME}>
      <p className={DAY_STATE_HEADLINE_CLASS_NAME}>Nothing planned</p>
      <p className={DAY_STATE_NOTE_CLASS_NAME}>
        {nextDate
          ? `Next up on ${format(nextDate, 'EEEE, MMM d')}.`
          : // 不分过去将来都说得通的一句。
            `A free ${format(date, 'EEEE')}.`}
      </p>
      {nextTasks && nextDate && (
        // 月历里的那种日期片：浅灰圆角片，悬停深一档；左边是那天的环套着几号。
        <button
          type="button"
          aria-label={`Go to ${format(nextDate, 'EEEE, MMMM d')}`}
          onClick={() => onSelectDate(nextDate)}
          className="mt-4 flex w-[228px] items-center gap-3 rounded-[12px] bg-zinc-200/40 py-2.5 pr-3.5 pl-2.5 text-left outline-none transition-colors hover:bg-zinc-200/70 focus-visible:ring-2 focus-visible:ring-zinc-300 focus-visible:ring-inset"
        >
          <span className="relative flex size-10 shrink-0 items-center justify-center">
            <DayRing
              tasks={nextTasks}
              size={40}
              strokeWidth={3}
              trackColor="#d4d4d8"
              className="absolute inset-0 size-full"
            />
            <span className="text-sm leading-none font-medium text-zinc-950 tabular-nums">
              {format(nextDate, 'd')}
            </span>
          </span>
          <span className="flex min-w-0 flex-1 flex-col gap-0.5">
            {/* 和任务卡片的标题是同一种字。 */}
            <span className="text-sm leading-5 font-medium text-zinc-950">
              {format(nextDate, 'EEE, MMM d')}
            </span>
            <span className="text-[13px] leading-4 text-zinc-600">
              {nextTasks.length === 1 ? '1 task' : `${nextTasks.length} tasks`}
            </span>
          </span>
          <ArrowRight className="size-4 shrink-0 text-zinc-400" />
        </button>
      )}
    </div>
  )
}
