import { useMemo, useState } from 'react'
import { isSameDay, startOfDay } from 'date-fns'

import { ScheduleRingMonthCalendar } from '@/features/schedule/calendar/ScheduleRingMonthCalendar'
import {
  dayKey,
  findNextTasks,
  getScheduleTasks,
  groupTasksByDay,
} from '@/features/schedule/getScheduleTasks'
import { ScheduleDayPanel } from '@/features/schedule/ScheduleDayPanel'

export function SchedulePage() {
  const [today] = useState(() => startOfDay(new Date()))
  const [selectedDate, setSelectedDate] = useState(today)
  const tasksByDay = useMemo(() => groupTasksByDay(getScheduleTasks(today)), [today])
  // 所选日期之后最近的一个有任务的日子：所选日期没有任务时，左栏用它指路。
  const nextTasks = useMemo(
    () => findNextTasks(tasksByDay, selectedDate),
    [tasksByDay, selectedDate]
  )

  return (
    <div className="flex h-full gap-2">
      <ScheduleDayPanel
        date={selectedDate}
        isToday={isSameDay(selectedDate, today)}
        tasks={tasksByDay.get(dayKey(selectedDate)) ?? []}
        nextTasks={nextTasks}
        onSelectDate={setSelectedDate}
      />
      <div className="flex min-w-0 flex-1 flex-col overflow-hidden rounded-md border border-zinc-200/80 bg-zinc-50">
        <ScheduleRingMonthCalendar
          today={today}
          tasksByDay={tasksByDay}
          selectedDate={selectedDate}
          onSelectDate={setSelectedDate}
        />
      </div>
    </div>
  )
}
