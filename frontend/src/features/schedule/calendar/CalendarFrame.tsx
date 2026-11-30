import { useMemo, type ReactNode } from 'react'

import { cn } from '@/lib/utils'
import { type ScheduleTask } from '../getScheduleTasks'
import { CalendarFilterBar } from './CalendarFilterBar'
import { CalendarLevelFrame, type CalendarYearAccess } from './CalendarLevelFrame'
import { type CalendarFilters } from './calendarFilters'
import { CalendarMonthHeading, type CalendarHeadingLook } from './CalendarMonthHeading'
import { CalendarMonthScroller } from './CalendarMonthScroller'
import { CalendarMonthSidebar } from './CalendarMonthSidebar'
import { CalendarMonthTimeline } from './CalendarMonthTimeline'
import { CalendarMonthTitle } from './CalendarMonthTitle'
import { CalendarNavFrame, type CalendarNavigation } from './CalendarNavFrame'
import { CalendarSplitFrame } from './CalendarSplitFrame'
import {
  CalendarYearPickFrame,
  type CalendarYearFieldLook,
  type CalendarYearQuietLook,
  type CalendarYearLook,
} from './CalendarYearPickFrame'
import { CalendarYearStepFrame } from './CalendarYearStepFrame'
import { CalendarZoomFrame, type CalendarReach } from './CalendarZoomFrame'
import { ScheduleCalendarHeader } from './ScheduleCalendarHeader'
import {
  getTaskMonthSpan,
  summarizeMonths,
  type CourseSummary,
} from './scheduleCalendarShared'

// 月历外面的一圈长什么样：
// - year-slim、year-plain（第十五轮）：和第十四轮只差年份的写法，见 CalendarYearPickFrame；
// - year-field、year-chip（第十四轮）：在第十三轮上改年份的大小，年份菜单不画进度，
//   筛选胶囊选了之后不变样；两个值是年份的两种写法，见 CalendarYearPickFrame；
// - year-capsule、year-title（第十三轮）：和 year-step 一样，只是年份是一个下拉菜单、
//   只列有任务的年份；两个值是年份的两种写法，见 CalendarYearPickFrame；
// - year-step（第十二轮）：年份在侧栏的正上方、左右各一个箭头换年，月份标题在格子的正上方，
//   见 CalendarYearStepFrame；
// - levels、year-menu（第十一轮）：和第十轮是同一种标题，换了「怎么去月份栏以外的月份」，
//   两种做法见 CalendarLevelFrame；
// - overview、stepper、overview-stepper（第十轮）：在 timeline 的外框上改标题和「怎么去月份栏以外的月份」，
//   三种做法见 CalendarZoomFrame；
// - split（第九轮）：左边一栏通栏的侧栏（年份、十二个月、回到今天），右边是月份标题、筛选胶囊和格子，
//   见 CalendarSplitFrame；
// - plan、pager、year（第八轮）：怎么去别的月份、年月标题长什么样一起定的三套做法，见 CalendarNavFrame；
// - scroll（第七轮）：和 timeline 是同一种骨架，侧栏换成一条可以一直上下滚的月份，年月标题换了字体样式；
// - timeline（第六轮）：上面一条顶栏放年月和筛选胶囊，下面左边一栏月份（只列有安排的那几个月）、右边是格子；
// - rail（第五轮）：左边一栏月份（年份、十二个月、翻月和回到今天），右边是筛选胶囊加格子；
// - header（第五轮）：没有侧栏，上面一条顶栏放年月、筛选胶囊、翻月，下面整块都是格子。
export type CalendarLayout =
  | CalendarYearQuietLook
  | CalendarYearFieldLook
  | CalendarYearLook
  | 'year-step'
  | CalendarYearAccess
  | CalendarReach
  | 'split'
  | CalendarNavigation
  | 'scroll'
  | 'timeline'
  | 'rail'
  | 'header'

// 月历的外框。`children` 是星期那一行加格子。
//
// 几种布局里，课程和「做完没有」都是两枚筛选胶囊，不占侧栏。
// 侧栏里每个月后面的小圆环，跟着课程胶囊只算选中的那门课。
//
// - scroll 和 timeline：顶栏和侧栏都有，各管一件事。
//   · 顶栏说的是「在看什么」：左边是年月，右边是两枚胶囊。
//   · 侧栏说的是「哪个月」：一栏月份加回到今天，翻月全在这里，所以顶栏里没有箭头。
//   · 顶栏占掉一些高度、窄侧栏占掉一些宽度，两边抵消，常见的窗口里日期片差不多是正方形。
//   两者的区别在侧栏列哪些月：timeline 只列有安排的那几个月，再往外要一个月一个月地点；
//   scroll 把前后各十年的月份连成一条，想去哪个月滚过去点一下（见 CalendarMonthScroller）。
//   scroll 的年月标题长什么样由 `heading` 决定（见 CalendarMonthHeading）。
// - rail：胶囊在格子上方、和左边的年份同一行。侧栏只放月份，比放课程窄，格子不会被挤窄多少。
// - header：胶囊靠右、挨着翻月。年月的宽度每个月都不一样，胶囊不跟在它后面，翻月时才不会左右跳。
export function CalendarFrame({
  children,
  courses,
  filters,
  heading,
  layout,
  month,
  onMonthSelect,
  onMonthStep,
  onToday,
  tasksByDay,
  today,
}: {
  children: ReactNode
  courses: CourseSummary[]
  filters: CalendarFilters
  // 年月标题的字体样式，只对 scroll 布局起作用。
  heading?: CalendarHeadingLook
  layout: CalendarLayout
  month: Date
  // 直接跳到某个月。
  onMonthSelect: (month: Date) => void
  // 往前（-1）或往后（1）翻一个月。
  onMonthStep: (delta: number) => void
  onToday: () => void
  // 没筛过的全部任务，算每个月的进度用。
  tasksByDay: ReadonlyMap<string, readonly ScheduleTask[]>
  today: Date
}) {
  const monthSummaries = useMemo(
    () => summarizeMonths(tasksByDay, filters.course),
    [tasksByDay, filters.course]
  )

  // timeline 的侧栏列哪几个月看的是全部任务，不跟着筛选变：筛了课程，月份还是那几个，只是圆环少了。
  const monthSpan = useMemo(() => getTaskMonthSpan(tasksByDay), [tasksByDay])

  if (
    layout === 'year-slim' ||
    layout === 'year-plain' ||
    layout === 'year-field' ||
    layout === 'year-chip' ||
    layout === 'year-capsule' ||
    layout === 'year-title'
  ) {
    return (
      <CalendarYearPickFrame
        look={layout}
        month={month}
        today={today}
        tasksByDay={tasksByDay}
        monthSummaries={monthSummaries}
        courses={courses}
        filters={filters}
        onMonthSelect={onMonthSelect}
        onMonthStep={onMonthStep}
        onToday={onToday}
      >
        {children}
      </CalendarYearPickFrame>
    )
  }

  if (layout === 'year-step') {
    return (
      <CalendarYearStepFrame
        month={month}
        today={today}
        monthSummaries={monthSummaries}
        courses={courses}
        filters={filters}
        onMonthSelect={onMonthSelect}
        onMonthStep={onMonthStep}
        onToday={onToday}
      >
        {children}
      </CalendarYearStepFrame>
    )
  }

  if (layout === 'levels' || layout === 'year-menu') {
    return (
      <CalendarLevelFrame
        access={layout}
        month={month}
        today={today}
        tasksByDay={tasksByDay}
        monthSummaries={monthSummaries}
        courses={courses}
        filters={filters}
        onMonthSelect={onMonthSelect}
        onMonthStep={onMonthStep}
        onToday={onToday}
      >
        {children}
      </CalendarLevelFrame>
    )
  }

  if (layout === 'overview' || layout === 'stepper' || layout === 'overview-stepper') {
    return (
      <CalendarZoomFrame
        reach={layout}
        month={month}
        today={today}
        tasksByDay={tasksByDay}
        monthSummaries={monthSummaries}
        courses={courses}
        filters={filters}
        onMonthSelect={onMonthSelect}
        onMonthStep={onMonthStep}
        onToday={onToday}
      >
        {children}
      </CalendarZoomFrame>
    )
  }

  if (layout === 'split') {
    return (
      <CalendarSplitFrame
        month={month}
        today={today}
        monthSummaries={monthSummaries}
        courses={courses}
        filters={filters}
        onMonthSelect={onMonthSelect}
        onToday={onToday}
      >
        {children}
      </CalendarSplitFrame>
    )
  }

  if (layout === 'plan' || layout === 'pager' || layout === 'year') {
    return (
      <CalendarNavFrame
        navigation={layout}
        month={month}
        today={today}
        tasksByDay={tasksByDay}
        monthSummaries={monthSummaries}
        courses={courses}
        filters={filters}
        onMonthSelect={onMonthSelect}
        onMonthStep={onMonthStep}
        onToday={onToday}
      >
        {children}
      </CalendarNavFrame>
    )
  }

  if (layout === 'scroll' || layout === 'timeline') {
    return (
      <div className="flex min-h-0 flex-1 flex-col">
        <div className="flex h-[60px] shrink-0 items-center justify-between gap-4 pr-3 pl-5">
          {layout === 'scroll' ? (
            <CalendarMonthHeading month={month} look={heading} />
          ) : (
            <CalendarMonthTitle month={month} />
          )}
          <CalendarFilterBar courses={courses} filters={filters} />
        </div>
        {/* 侧栏往左多出去一点：月份的字和上面的年月左对齐在同一条竖线上。 */}
        <div className="flex min-h-0 flex-1 gap-3 pr-3 pb-3 pl-2.5">
          {layout === 'scroll' ? (
            <CalendarMonthScroller
              month={month}
              today={today}
              summaries={monthSummaries}
              onMonthSelect={onMonthSelect}
              onToday={onToday}
            />
          ) : (
            <CalendarMonthTimeline
              month={month}
              today={today}
              span={monthSpan}
              summaries={monthSummaries}
              onMonthSelect={onMonthSelect}
              onToday={onToday}
            />
          )}
          <div className="flex min-w-0 flex-1 flex-col">{children}</div>
        </div>
      </div>
    )
  }

  const rail = layout === 'rail'

  // 两种布局写成同一个结构，格子（`children`）在里面的位置不变：
  // 切换布局时格子不会被重新创建，量过的尺寸、滚到的位置都还在。
  return (
    <div className={cn('flex min-h-0 flex-1', rail ? 'gap-3 p-1.5' : 'flex-col')}>
      {rail ? (
        <CalendarMonthSidebar
          month={month}
          today={today}
          summaries={monthSummaries}
          onMonthSelect={onMonthSelect}
          onMonthStep={onMonthStep}
          onToday={onToday}
        />
      ) : (
        <ScheduleCalendarHeader month={month} onMonthStep={onMonthStep} onToday={onToday}>
          <CalendarFilterBar courses={courses} filters={filters} />
        </ScheduleCalendarHeader>
      )}
      <div
        className={cn(
          'flex flex-1 flex-col',
          rail ? 'min-w-0 pr-1.5 pb-1.5' : 'min-h-0 px-3 pb-3'
        )}
      >
        {/* 侧栏布局里，胶囊在格子上方，和左边的年份在同一行。 */}
        {rail && (
          <div className="flex h-8 shrink-0 items-center">
            <CalendarFilterBar courses={courses} filters={filters} />
          </div>
        )}
        {children}
      </div>
    </div>
  )
}
