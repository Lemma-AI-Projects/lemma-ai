import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { format } from 'date-fns'
import { ChevronLeft, ChevronRight, LayoutGrid } from 'lucide-react'

import { cn } from '@/lib/utils'
import { type ScheduleTask } from '../getScheduleTasks'
import { CalendarFilterBar } from './CalendarFilterBar'
import { type CalendarFilters } from './calendarFilters'
import { CalendarPlanSidebar } from './CalendarPlanSidebar'
import { CalendarYearOverview } from './CalendarYearOverview'
import { CalendarIconButton } from './ScheduleCalendarParts'
import {
  getTaskMonthSpan,
  type CourseSummary,
  type TaskTally,
} from './scheduleCalendarShared'

// 第十轮：怎么去月份栏以外的月份。
// - overview：全年总览。标题旁边的年份是一枚胶囊，点它把月历拉远成这一年的十二个月；
// - stepper：翻页。月份栏最下面的「回到今天」两边各带一个翻月的箭头；
// - overview-stepper：两样都有。翻页管隔壁的月份，全年总览管远的月份。
export type CalendarReach = 'overview' | 'stepper' | 'overview-stepper'

// 标题：一个词，一种颜色。字比以前大、比以前细。
const TITLE_CLASS_NAME =
  'shrink-0 text-[24px] leading-none font-medium tracking-[-0.022em] whitespace-nowrap text-zinc-950'

// 第十轮的外框，在「日环月历 6」的外框上改两处。`children` 是星期那一行加格子。
//
// 没动的：上面一条顶栏（左边标题、右边两枚筛选胶囊），左边一栏月份，最下面是回到今天。
//
// 改的第一处，标题：
// - 标题只有月份的名字，一个词、一种颜色，不再是「粗的月份 + 灰的年份」。
// - 有全年总览时，年份是标题后面的一枚胶囊，和右边的筛选胶囊是同一种东西：顶栏里是字的就是标题，
//   是胶囊的都能点。
// - 只有翻页时，年份平时不写，看的不是今年才跟在月份后面，同一种字。
//
// 改的第二处，怎么去月份栏以外的月份：
// - 月份栏两头不再有「点了才会往外长」的月份，它只列计划所在的那几个月（见 CalendarPlanSidebar）。
// - 全年总览：点年份胶囊，月份栏和格子让开，整块换成这一年的十二个月（见 CalendarYearOverview），
//   点哪个月就回到那个月。这时标题是年份，后面一对箭头换年：一年一年翻只出现在看全年的时候。
//   去多远的月份都是点两三下，不用一个月一个月地翻。
// - 翻页：「回到今天」两边的箭头，一次翻一个月。
export function CalendarZoomFrame({
  children,
  courses,
  filters,
  month,
  monthSummaries,
  onMonthSelect,
  onMonthStep,
  onToday,
  reach,
  tasksByDay,
  today,
}: {
  children: ReactNode
  courses: CourseSummary[]
  filters: CalendarFilters
  month: Date
  // 每个月有几件事、做完了几件（筛了课程就只算那门课）。
  monthSummaries: ReadonlyMap<string, TaskTally>
  // 直接跳到某个月。
  onMonthSelect: (month: Date) => void
  // 往前（-1）或往后（1）翻一个月。
  onMonthStep: (delta: number) => void
  onToday: () => void
  reach: CalendarReach
  // 没筛过的全部任务：计划排在哪几个月看的是它，不跟着筛选变。
  tasksByDay: ReadonlyMap<string, readonly ScheduleTask[]>
  today: Date
}) {
  const hasOverview = reach !== 'stepper'
  const monthSpan = useMemo(() => getTaskMonthSpan(tasksByDay), [tasksByDay])

  // 全年总览正在看哪一年；null 是没拉远，看的是月历。
  const [overviewYear, setOverviewYear] = useState<number | null>(null)
  const zoomedOut = overviewYear !== null
  // 全年总览是不是用键盘打开的。
  const [openedByKeyboard, setOpenedByKeyboard] = useState(false)
  // 拉远过一次之后，回到月历时才带动画；一打开不带。
  const [hasZoomed, setHasZoomed] = useState(false)

  const yearButtonRef = useRef<HTMLButtonElement>(null)
  // 用键盘从全年总览回来之后，把焦点还给年份胶囊。
  const restoreFocusRef = useRef(false)
  useEffect(() => {
    if (!zoomedOut && restoreFocusRef.current) {
      restoreFocusRef.current = false
      yearButtonRef.current?.focus({ preventScroll: true })
    }
  }, [zoomedOut])

  const closeOverview = (viaKeyboard: boolean) => {
    restoreFocusRef.current = viaKeyboard
    setOverviewYear(null)
  }

  // 按 Esc 从全年总览回到月历，焦点在哪都算。菜单开着时这一下是关菜单的（菜单已经把它拦下了），不算。
  useEffect(() => {
    if (!zoomedOut) {
      return undefined
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !event.defaultPrevented) {
        restoreFocusRef.current = true
        setOverviewYear(null)
      }
    }
    document.addEventListener('keydown', handleKeyDown)
    return () => document.removeEventListener('keydown', handleKeyDown)
  }, [zoomedOut])

  const year = month.getFullYear()

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex h-[60px] shrink-0 items-center justify-between gap-4 pr-3 pl-5">
        {overviewYear !== null ? (
          <div className="flex min-w-0 items-center gap-1.5">
            <h2 className={cn(TITLE_CLASS_NAME, 'tabular-nums')}>{overviewYear}</h2>
            <div className="flex items-center">
              <CalendarIconButton
                aria-label="Previous year"
                onClick={() => setOverviewYear(overviewYear - 1)}
              >
                <ChevronLeft />
              </CalendarIconButton>
              <CalendarIconButton
                aria-label="Next year"
                onClick={() => setOverviewYear(overviewYear + 1)}
              >
                <ChevronRight />
              </CalendarIconButton>
            </div>
          </div>
        ) : (
          <div className="flex min-w-0 items-center gap-2.5">
            <h2 aria-label={format(month, 'MMMM yyyy')} className={TITLE_CLASS_NAME}>
              {hasOverview || year === today.getFullYear()
                ? format(month, 'MMMM')
                : format(month, 'MMMM yyyy')}
            </h2>
            {hasOverview && (
              <button
                ref={yearButtonRef}
                type="button"
                aria-label={`Year overview: ${year}`}
                onClick={(event) => {
                  setOverviewYear(year)
                  setHasZoomed(true)
                  // 用键盘（回车、空格）触发的点击，detail 是 0。
                  setOpenedByKeyboard(event.detail === 0)
                }}
                // 往下挪 1px：标题里多是小写字母，重心比行高的正中间低一点。
                className="inline-flex h-7 shrink-0 translate-y-px items-center gap-[5px] rounded-full pr-2.5 pl-2 text-[13.5px] leading-5 text-zinc-700 tabular-nums ring-1 ring-zinc-200 outline-none transition-colors ring-inset hover:bg-black/[0.04] hover:text-zinc-950 focus-visible:ring-2 focus-visible:ring-zinc-400"
              >
                <LayoutGrid className="size-3.5 shrink-0 text-zinc-400" />
                {year}
              </button>
            )}
          </div>
        )}
        <CalendarFilterBar courses={courses} filters={filters} />
      </div>

      <div className="relative flex min-h-0 flex-1">
        {/* 月历这一层在拉远的时候只是藏起来、不拆掉：量过的尺寸、滚到的位置回来时都还在。
            侧栏往左多出去一点：月份的字和上面的标题左对齐在同一条竖线上。 */}
        <div
          inert={zoomedOut}
          className={cn(
            'flex min-h-0 min-w-0 flex-1 gap-3 pr-3 pb-3 pl-2.5',
            zoomedOut
              ? 'invisible'
              : hasZoomed &&
                  'animate-in duration-200 ease-out fade-in-0 zoom-in-[0.98] motion-reduce:animate-none'
          )}
        >
          <CalendarPlanSidebar
            month={month}
            today={today}
            span={monthSpan}
            summaries={monthSummaries}
            stepper={reach !== 'overview'}
            onMonthSelect={onMonthSelect}
            onMonthStep={onMonthStep}
            onToday={onToday}
          />
          <div className="flex min-w-0 flex-1 flex-col">{children}</div>
        </div>
        {overviewYear !== null && (
          <CalendarYearOverview
            year={overviewYear}
            autoFocus={openedByKeyboard}
            month={month}
            today={today}
            tasksByDay={tasksByDay}
            filters={filters}
            onMonthSelect={(next, viaKeyboard) => {
              onMonthSelect(next)
              closeOverview(viaKeyboard)
            }}
            className="absolute inset-0 animate-in pr-3 pb-3 pl-2.5 duration-200 ease-out fade-in-0 zoom-in-[1.02] motion-reduce:animate-none"
          />
        )}
      </div>
    </div>
  )
}
