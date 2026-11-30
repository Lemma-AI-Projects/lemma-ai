import { useState, type ReactNode } from 'react'

import { DayRing } from './calendar/DayRing'
import type { ScheduleTask } from './getScheduleTasks'
import { DAY_STATE_CENTERED_CLASS_NAME } from './scheduleDayStateStyles'

/**
 * 左栏：所选日期的任务都做完了时显示的内容。`cards` 是照常排好的任务卡片。
 *
 * 整栏只剩一圈大的满环（和月历里这一天的环是同一个，一个任务一段），字写在环里面：
 * 一个大数字是做完了几件，下面一行小字「tasks done」。
 * 任务卡片收起来了，环下面一枚「View tasks」，点一下再摊开。
 */
export function ScheduleDayDone({
  cards,
  tasks,
}: {
  cards: ReactNode
  tasks: readonly ScheduleTask[]
}) {
  // 卡片有没有摊开。
  const [open, setOpen] = useState(false)

  if (open) {
    return <>{cards}</>
  }

  return (
    <div className={DAY_STATE_CENTERED_CLASS_NAME}>
      {/* 环够大，线就可以细；字的大小差得远（40 对 13），不靠粗细分主次。 */}
      <span
        role="img"
        aria-label={`All done, ${tasks.length} ${tasks.length === 1 ? 'task' : 'tasks'}`}
        className="relative flex size-[132px] items-center justify-center"
      >
        <DayRing
          tasks={tasks}
          size={132}
          strokeWidth={4}
          className="absolute inset-0 size-full"
        />
        <span aria-hidden className="flex flex-col items-center">
          <span className="text-[40px] leading-none font-medium tracking-[-0.03em] text-zinc-950">
            {tasks.length}
          </span>
          <span className="mt-1.5 text-[13px] leading-4 text-zinc-600">
            {tasks.length === 1 ? 'task done' : 'tasks done'}
          </span>
        </span>
      </span>
      {/* 和月历顶栏里的筛选胶囊是同一种。 */}
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="mt-5 inline-flex h-7 items-center rounded-full px-3 text-[13.5px] leading-5 text-zinc-700 ring-1 ring-zinc-200 outline-none transition-colors ring-inset hover:bg-black/[0.04] hover:text-zinc-950 focus-visible:ring-2 focus-visible:ring-zinc-400"
      >
        View tasks
      </button>
    </div>
  )
}
