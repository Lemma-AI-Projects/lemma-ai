import { useState, type ReactNode } from 'react'
import { Check, ChevronDown } from 'lucide-react'

import { cn } from '@/lib/utils'
import { DayRing } from './calendar/DayRing'
import type { ScheduleTask } from './getScheduleTasks'
import { DAY_STATE_CENTERED_CLASS_NAME } from './scheduleDayStateStyles'

// 左栏里这一天的任务都做完了时长什么样。
// 哪一种都不用「图标 + 标题 + 副标题」叠成一摞的写法（那是到处都有的模板，显得单调）：
// - ring：整栏只剩一圈大的满环（和月历里这一天的环是同一个，一个任务一段），字写在环里面：
//   一个大数字是做完了几件，下面一行小字「tasks done」。环下面一枚「View tasks」；
//   任务卡片收起来了，点一下再摊开；
// - digest：一块浅灰的圆角片，第一行左边「All done」、右边几件，下面每个任务一行（对勾加标题）；
//   卡片收在里面，点一下展开；
// - banner：卡片照常，最上面多一条浅绿的窄条；
// - seal：卡片照常，最后一张卡片下面落一个款：一排小绿点（一个任务一个）和一句话；
// - plain：现状，只有任务卡片。
export type ScheduleDayDoneLook = 'ring' | 'digest' | 'banner' | 'seal' | 'plain'

const HEADLINE = 'All done'

/** 左栏：所选日期的任务都做完了时显示的内容。`cards` 是照常排好的任务卡片。 */
export function ScheduleDayDone({
  cards,
  look,
  tasks,
}: {
  cards: ReactNode
  look: ScheduleDayDoneLook
  tasks: readonly ScheduleTask[]
}) {
  // ring、digest 把卡片收起来了；这里记着有没有摊开。
  const [open, setOpen] = useState(false)
  const count = `${tasks.length} ${tasks.length === 1 ? 'task' : 'tasks'}`

  if (look === 'ring' && !open) {
    return (
      <div className={DAY_STATE_CENTERED_CLASS_NAME}>
        {/* 环够大，线就可以细；字的大小差得远（40 对 13），不靠粗细分主次。 */}
        <span
          role="img"
          aria-label={`${HEADLINE}, ${count}`}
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

  if (look === 'digest') {
    return (
      <>
        <div className="shrink-0 rounded-[12px] bg-zinc-200/40 p-3">
          <button
            type="button"
            aria-expanded={open}
            onClick={() => setOpen((current) => !current)}
            className="flex w-full items-center gap-2 rounded-sm text-left text-sm leading-5 outline-none focus-visible:ring-2 focus-visible:ring-zinc-300"
          >
            {/* 和任务卡片的标题行是同一种写法：左边标题，右边一个数。 */}
            <span className="min-w-0 flex-1 font-medium text-zinc-950">{HEADLINE}</span>
            <span className="shrink-0 text-zinc-600 tabular-nums">{count}</span>
            <ChevronDown
              aria-hidden
              className={cn(
                'size-4 shrink-0 text-zinc-400 transition-transform',
                open && 'rotate-180'
              )}
            />
          </button>
          {!open && (
            <ul className="mt-2.5 flex flex-col gap-1.5">
              {tasks.map((task) => (
                <li
                  key={task.id}
                  className="flex items-center gap-2 text-sm leading-5 text-zinc-700"
                >
                  <Check aria-hidden className="size-3.5 shrink-0 text-emerald-500" strokeWidth={3} />
                  <span className="min-w-0 flex-1 truncate">{task.title}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
        {open && cards}
      </>
    )
  }

  if (look === 'banner') {
    return (
      <>
        <div className="flex h-10 shrink-0 items-center gap-2 rounded-[12px] bg-emerald-50 px-3 text-sm leading-5">
          <Check aria-hidden className="size-4 shrink-0 text-emerald-600" strokeWidth={2.5} />
          <span className="min-w-0 flex-1 font-medium text-emerald-950">{HEADLINE}</span>
          <span className="shrink-0 text-emerald-800 tabular-nums">{count}</span>
        </div>
        {cards}
      </>
    )
  }

  if (look === 'seal') {
    return (
      <>
        {cards}
        <div className="flex shrink-0 items-center justify-center gap-2.5 pt-2 pb-8 text-sm leading-5 text-zinc-700">
          {/* 一个任务一个小绿点。 */}
          <span aria-hidden className="flex gap-1">
            {tasks.map((task) => (
              <span key={task.id} className="size-1.5 rounded-full bg-emerald-500" />
            ))}
          </span>
          {tasks.length === 1 ? '1 task done' : `All ${tasks.length} tasks done`}
        </div>
      </>
    )
  }

  return <>{cards}</>
}
