import { ChevronDown, ChevronRight } from 'lucide-react'
import { Link } from 'react-router-dom'

import { CircularProgress } from '@/components/CircularProgress'
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from '@/components/ui/popover'

export interface ComposerTodayTask {
  id: string
  title: string
  // 完成度 0-100。
  progress: number
}

const RING_TRACK_COLOR = '#e4e4e7'

// 今天整体进度的小圆环。
function TodayRing({ value }: { value: number }) {
  return (
    <CircularProgress
      value={value}
      size={18}
      strokeWidth={3}
      trackColor={RING_TRACK_COLOR}
    />
  )
}

// 输入框左上角的「今日」入口：一枚描边胶囊，小圆环是今天的进度，后面一句完整的话
// （「今天还有 3 件事」）。点开列出今天还没做完的任务。
// 胶囊只有一圈细灰边、没有填充；悬停和打开时垫一层浅灰、边线加深一档。
// 卡片里只有任务，没有标题：胶囊上已经说了「今天」，日期不再重复。
// 每个任务是一行可以点的入口；任务自己的页面还没有，先都跳到日程页。
export function ComposerTodayButton({ tasks }: { tasks: ComposerTodayTask[] }) {
  const pendingTasks = tasks.filter((task) => task.progress < 100)
  const doneCount = tasks.length - pendingTasks.length
  const overallProgress =
    tasks.length === 0 ? 0 : Math.round((doneCount / tasks.length) * 100)
  const allDone = pendingTasks.length === 0

  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          className="inline-flex h-8 items-center gap-[7px] rounded-full pr-2.5 pl-2 text-[14.5px] leading-5 text-zinc-950 ring-1 ring-zinc-200 outline-none transition-colors ring-inset hover:bg-zinc-200/50 hover:ring-zinc-300 focus-visible:ring-2 focus-visible:ring-zinc-300 data-[state=open]:bg-zinc-200/50 data-[state=open]:ring-zinc-300"
        >
          <TodayRing value={overallProgress} />
          <span className="font-medium">
            {allDone ? '今天的事都做完了' : `今天还有 ${pendingTasks.length} 件事`}
          </span>
          <ChevronDown className="size-3.5 shrink-0 text-zinc-400" />
        </button>
      </PopoverTrigger>
      <PopoverContent
        align="start"
        side="top"
        sideOffset={8}
        aria-label="今日任务"
        // 宽度跟着最长的任务名走，不再固定成一张宽卡片；名字太长时到上限截断。
        className="w-fit max-w-52 min-w-40 rounded-lg p-1 shadow-none"
      >
        {allDone ? (
          <p className="px-2 py-1.5 text-[14px] leading-5 text-zinc-500">
            今天的任务都完成了。
          </p>
        ) : (
          <ul>
            {pendingTasks.map((task) => (
              <li key={task.id}>
                <Link
                  to="/schedule"
                  className="group flex items-center gap-2.5 rounded-sm px-2 py-1.5 text-[14px] leading-5 text-zinc-950 outline-hidden transition-colors hover:bg-accent focus-visible:bg-accent"
                >
                  <CircularProgress
                    value={task.progress}
                    size={16}
                    strokeWidth={2.75}
                    trackColor={RING_TRACK_COLOR}
                  />
                  <span className="min-w-0 flex-1 truncate">{task.title}</span>
                  <ChevronRight className="size-3.5 shrink-0 text-zinc-400 transition-colors group-hover:text-zinc-600 group-focus-visible:text-zinc-600" />
                </Link>
              </li>
            ))}
          </ul>
        )}
      </PopoverContent>
    </Popover>
  )
}
