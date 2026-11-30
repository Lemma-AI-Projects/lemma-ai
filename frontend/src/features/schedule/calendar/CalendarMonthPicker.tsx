import { useRef, useState, type KeyboardEvent, type ReactElement } from 'react'
import { format, isSameMonth } from 'date-fns'
import { ChevronLeft, ChevronRight } from 'lucide-react'

import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { CalendarMonthOption } from './CalendarMonthOption'
import { CalendarIconButton } from './ScheduleCalendarParts'
import { monthKey, type TaskTally } from './scheduleCalendarShared'

const MONTH_INDEXES = Array.from({ length: 12 }, (_, index) => index)
// 面板里一行放几个月。
const COLUMNS = 3

// 月份面板：点一下年月标题（`children`）弹出来，一次摆出一整年的十二个月，点哪个月就去哪个月。
//
// - 去多远的月份都是两三下：翻到那一年，点那个月。翻年的箭头只在面板里，平时不占地方。
// - 每个月后面的小圆环是那个月做完了多少，没有安排的月份字浅一档：
//   这一年里学习计划排在哪几个月，打开就看得见。筛了课程之后只算那门课。
// - 一打开停在正在看的那一年；方向键在十二个月之间移动。
export function CalendarMonthPicker({
  children,
  month,
  onMonthSelect,
  summaries,
  today,
}: {
  // 用来打开面板的那个按钮。
  children: ReactElement
  month: Date
  onMonthSelect: (month: Date) => void
  summaries: ReadonlyMap<string, TaskTally>
  today: Date
}) {
  const [open, setOpen] = useState(false)
  // 面板里正在看哪一年。
  const [year, setYear] = useState(() => month.getFullYear())
  const gridRef = useRef<HTMLDivElement>(null)

  // 方向键在十二个月之间移动焦点，到了边上就停住。
  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const step =
      event.key === 'ArrowRight'
        ? 1
        : event.key === 'ArrowLeft'
          ? -1
          : event.key === 'ArrowDown'
            ? COLUMNS
            : event.key === 'ArrowUp'
              ? -COLUMNS
              : 0
    if (step === 0 || !gridRef.current) {
      return
    }
    const options = [...gridRef.current.querySelectorAll('button')]
    const next = options[options.indexOf(document.activeElement as HTMLButtonElement) + step]
    if (next) {
      event.preventDefault()
      next.focus()
    }
  }

  return (
    <Popover
      open={open}
      onOpenChange={(next) => {
        // 每次打开都回到正在看的那一年。
        if (next) {
          setYear(month.getFullYear())
        }
        setOpen(next)
      }}
    >
      <PopoverTrigger asChild>{children}</PopoverTrigger>
      <PopoverContent
        align="start"
        sideOffset={6}
        collisionPadding={8}
        className="w-auto rounded-lg p-2 shadow-none"
        onOpenAutoFocus={(event) => {
          // 焦点落在正在看的那个月上；它不在这一年里时落在第一个月上。
          event.preventDefault()
          const grid = gridRef.current
          const target =
            grid?.querySelector<HTMLElement>('[aria-pressed="true"]') ??
            grid?.querySelector<HTMLElement>('button')
          target?.focus()
        }}
      >
        <div className="flex h-8 items-center justify-between pr-0.5 pl-2.5">
          <span className="text-[14px] font-semibold tabular-nums">{year}</span>
          <div className="flex items-center">
            <CalendarIconButton
              aria-label="Previous year"
              className="size-6 [&_svg]:size-4"
              onClick={() => setYear((current) => current - 1)}
            >
              <ChevronLeft />
            </CalendarIconButton>
            <CalendarIconButton
              aria-label="Next year"
              className="size-6 [&_svg]:size-4"
              onClick={() => setYear((current) => current + 1)}
            >
              <ChevronRight />
            </CalendarIconButton>
          </div>
        </div>

        <div
          ref={gridRef}
          role="group"
          aria-label={`Months of ${year}`}
          onKeyDown={handleKeyDown}
          className="mt-1 grid grid-cols-3 gap-0.5"
        >
          {MONTH_INDEXES.map((index) => {
            const date = new Date(year, index, 1)
            const selected = isSameMonth(date, month)

            return (
              <CalendarMonthOption
                key={index}
                aria-label={format(date, 'MMMM yyyy')}
                aria-pressed={selected}
                label={format(date, 'MMM')}
                selected={selected}
                isToday={isSameMonth(date, today)}
                summary={summaries.get(monthKey(date))}
                className="w-[78px]"
                onClick={() => {
                  onMonthSelect(date)
                  setOpen(false)
                }}
              />
            )
          })}
        </div>
      </PopoverContent>
    </Popover>
  )
}
