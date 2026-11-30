import { format } from 'date-fns'

// 年月标题：月份是标题，年份退后一档。和 ScheduleCalendarHeader 里的写法一样。
export function CalendarMonthTitle({ month }: { month: Date }) {
  return (
    <h2 className="shrink-0 text-[20px] leading-none tracking-tight whitespace-nowrap">
      <span className="font-semibold">{format(month, 'MMMM')}</span>{' '}
      <span className="text-zinc-400 tabular-nums">{format(month, 'yyyy')}</span>
    </h2>
  )
}
