import { format } from 'date-fns'
import { CircleCheckBig, Ellipsis } from 'lucide-react'

import { CircularProgress } from '@/components/CircularProgress'
import { Button } from '@/components/ui/button'
import { dayKey, type ScheduleTask } from './getScheduleTasks'
import { ScheduleDayDone } from './ScheduleDayDone'
import { ScheduleDayEmpty } from './ScheduleDayEmpty'
import { TaskCard } from './TaskCard'

/**
 * 左栏：所选日期的任务列表。日历只画节奏，任务名都在这里读。
 * 回到今天的入口在月历的月份栏最下面，这里的标题后面不再放。
 */
export function ScheduleDayPanel({
  date,
  isToday,
  nextTasks,
  tasks,
  onSelectDate,
}: {
  date: Date
  isToday: boolean
  // 这一天之后最近的一个有任务的日子里的任务；没有是 null。这一天没有任务时用。
  nextTasks: readonly ScheduleTask[] | null
  tasks: readonly ScheduleTask[]
  onSelectDate: (date: Date) => void
}) {
  const done = tasks.reduce((sum, task) => sum + task.progress.completed, 0)
  const total = tasks.reduce((sum, task) => sum + task.progress.total, 0)
  const percent = total > 0 ? Math.round((done / total) * 100) : 0
  const allDone = total > 0 && done === total
  const cards = tasks.map((task) => (
    <TaskCard
      key={task.id}
      title={task.title}
      description={task.description}
      tags={task.tags}
      dueDate={task.dueDateLabel}
      commentCount={task.commentCount}
      progress={task.progress}
      overdue={task.overdue}
    />
  ))

  return (
    <div className="flex w-82 shrink-0 flex-col rounded-md border border-zinc-200/80 bg-zinc-50 p-3">
      <div className="flex items-center justify-between">
        <div className="flex min-w-0 items-center gap-1.5">
          {allDone ? (
            <CircleCheckBig className="size-4 text-green-500" />
          ) : (
            <CircularProgress value={percent} size={14} strokeWidth={2} />
          )}
          <span className="truncate text-sm font-medium">
            {isToday ? 'Today' : format(date, 'EEE, MMM d')}
          </span>
        </div>
        <div className="flex items-center">
          <Button variant="ghost" size="icon-xs" aria-label="More options">
            <Ellipsis className="size-4" />
          </Button>
        </div>
      </div>
      <div className="scrollbar-hidden mt-2 flex flex-1 flex-col gap-3 overflow-y-auto">
        {tasks.length === 0 ? (
          <ScheduleDayEmpty date={date} nextTasks={nextTasks} onSelectDate={onSelectDate} />
        ) : allDone ? (
          // 换一天就重建：收起来的卡片不会带着「摊开了」的状态到另一天。
          <ScheduleDayDone key={dayKey(date)} tasks={tasks} cards={cards} />
        ) : (
          cards
        )}
      </div>
    </div>
  )
}
