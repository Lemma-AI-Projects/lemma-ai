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
//   传了 `years` 就只列这几年。
// - `showProgress` 传 false 时不画小圆环，一行只有年份和选中的对勾。
export function CalendarYearMenu({
  children,
  menuClassName = 'min-w-[7.5rem]',
  month,
  onMonthSelect,
  releaseFocusAfterPointer = false,
  showProgress = true,
  summaries,
  today,
  years: listedYears,
}: {
  // 用来打开菜单的那个按钮。
  children: ReactElement
  // 菜单浮层的附加样式，主要是多宽。
  menuClassName?: string
  month: Date
  onMonthSelect: (month: Date) => void
  // 用鼠标选完之后，焦点不交还给年份按钮（见 InputMenu）。
  releaseFocusAfterPointer?: boolean
  showProgress?: boolean
  // 每个月有几件事、做完了几件，键是 yyyy-MM。
  summaries: ReadonlyMap<string, TaskTally>
  today: Date
  // 只列这几年（从早到晚）；不传就按上面说的列。
  years?: readonly number[]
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

  const defaultYears = useMemo(() => {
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
  const years = listedYears ?? defaultYears

  return (
    <InputMenu
      side="bottom"
      sideOffset={4}
      contentClassName={menuClassName}
      releaseFocusAfterPointer={releaseFocusAfterPointer}
      trigger={children}
    >
      {years.map((item) => (
        <InputMenuItem
          key={item}
          onSelect={() => onMonthSelect(new Date(item, month.getMonth(), 1))}
        >
          {showProgress && (
            <CalendarCourseRing tally={yearTallies.get(item) ?? { total: 0, done: 0 }} />
          )}
          <span className="min-w-0 flex-1 tabular-nums">{item}</span>
          {item === year && <Check className="size-4 shrink-0" />}
        </InputMenuItem>
      ))}
    </InputMenu>
  )
}
