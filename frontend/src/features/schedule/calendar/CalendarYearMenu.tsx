import { useMemo, type ReactElement } from 'react'
import { Check } from 'lucide-react'

import { InputMenu, InputMenuItem } from '@/components/InputMenu'
import { CalendarCourseRing } from './CalendarCourseRing'
import { type TaskTally } from './scheduleCalendarShared'

// 菜单里，今年前后至少各列几年。
const YEARS_AROUND = 3

// 换年份的菜单。点一下年份（`children`）弹出来，选哪一年就去哪一年，月份不变
// （十一月换到明年，就是明年十一月）。
//
// - 每一年前面的小圆环是那一年做完了多少，没有安排的年份不画。
// - 列的是今年前后各三年；有安排的年份、正在看的年份在这之外时，延长到它们。
export function CalendarYearMenu({
  children,
  month,
  onMonthSelect,
  summaries,
  today,
}: {
  // 用来打开菜单的那个按钮。
  children: ReactElement
  month: Date
  onMonthSelect: (month: Date) => void
  // 每个月有几件事、做完了几件，键是 yyyy-MM。
  summaries: ReadonlyMap<string, TaskTally>
  today: Date
}) {
  const year = month.getFullYear()

  // 每一年有几件事、做完了几件。
  const yearTallies = useMemo(() => {
    const tallies = new Map<number, TaskTally>()
    for (const [key, tally] of summaries) {
      const tallyYear = Number(key.slice(0, 4))
      const sum = tallies.get(tallyYear) ?? { total: 0, done: 0 }
      tallies.set(tallyYear, {
        total: sum.total + tally.total,
        done: sum.done + tally.done,
      })
    }
    return tallies
  }, [summaries])

  const years = useMemo(() => {
    const currentYear = today.getFullYear()
    const candidates = [
      currentYear - YEARS_AROUND,
      currentYear + YEARS_AROUND,
      year,
      ...yearTallies.keys(),
    ]
    const first = Math.min(...candidates)
    const last = Math.max(...candidates)
    return Array.from({ length: last - first + 1 }, (_, index) => first + index)
  }, [today, year, yearTallies])

  return (
    <InputMenu
      side="bottom"
      sideOffset={4}
      contentClassName="min-w-[7.5rem]"
      trigger={children}
    >
      {years.map((item) => (
        <InputMenuItem
          key={item}
          onSelect={() => onMonthSelect(new Date(item, month.getMonth(), 1))}
        >
          <CalendarCourseRing tally={yearTallies.get(item) ?? { total: 0, done: 0 }} />
          <span className="min-w-0 flex-1 tabular-nums">{item}</span>
          {item === year && <Check className="size-4 shrink-0" />}
        </InputMenuItem>
      ))}
    </InputMenu>
  )
}
