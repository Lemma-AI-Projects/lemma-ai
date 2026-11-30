import { useMemo, useState } from 'react'
import { isSameDay, startOfDay } from 'date-fns'

import { SandboxVariantSwitch } from '@/components/SandboxVariantSwitch'
import { type CalendarLayout } from '@/archive/schedule/features/schedule/calendar/CalendarFrame'
import { type CalendarYearAccess } from '@/archive/schedule/features/schedule/calendar/CalendarLevelFrame'
import { type CalendarHeadingLook } from '@/archive/schedule/features/schedule/calendar/CalendarMonthHeading'
import { type CalendarNavigation } from '@/archive/schedule/features/schedule/calendar/CalendarNavFrame'
import {
  type CalendarYearFieldLook,
  type CalendarYearLook,
  type CalendarYearQuietLook,
} from '@/archive/schedule/features/schedule/calendar/CalendarYearPickFrame'
import { type CalendarReach } from '@/archive/schedule/features/schedule/calendar/CalendarZoomFrame'
import { type CalendarCourseEntry } from '@/archive/schedule/features/schedule/calendar/courseEntry/calendarCourseEntry'
import {
  ScheduleCalendar,
  type ScheduleCalendarVariant,
} from '@/archive/schedule/features/schedule/calendar/ScheduleCalendar'
import { groupCalendarTasksByDay } from '@/archive/schedule/features/schedule/calendarDesign/calendarTasks'
import {
  DesignScheduleCalendar,
  type DesignCalendarVariant,
} from '@/archive/schedule/features/schedule/calendarDesign/DesignScheduleCalendar'
import { type RingMonthMark } from '@/archive/schedule/features/schedule/calendarDesign/RingMonthCalendar'
import {
  dayKey,
  findNextTasks,
  getScheduleTasks,
  groupTasksByDay,
} from '@/archive/schedule/features/schedule/getScheduleTasks'
import { type ScheduleDayDoneLook } from '@/archive/schedule/features/schedule/ScheduleDayDone'
import { type ScheduleDayEmptyLook } from '@/archive/schedule/features/schedule/ScheduleDayEmpty'
import { ScheduleDayPanel } from '@/archive/schedule/features/schedule/ScheduleDayPanel'
import { cn } from '@/lib/utils'
import { getScheduleCalendarSample } from '@/archive/schedule/mock/scheduleCalendar'

// 两批候选方案共用一个选中项：
// - first：features/schedule/calendar 里的，用日程页现有的任务数据；
// - design：features/schedule/calendarDesign 里的（来自 schedule-design 分支），用自己的示例数据，
//   每个任务属于一门课、分成几步，没有描述、标签和评论数。
// 左栏的任务卡片不管右边切到哪一套，都用 first 的数据：design 的数据填不满卡片。
// 所以切到 design 的四套时，左栏和日历里的任务对不上，这是有意的。
type CalendarOption =
  | `first:${ScheduleCalendarVariant}`
  | `design:${DesignCalendarVariant}`

// 第五轮的两种外框。之后几轮的外框是定死的，不在这里选。
type RoundFiveLayout = Extract<CalendarLayout, 'rail' | 'header'>

// 这一轮的新方案（第十五轮）：和第十四轮只差年份的写法。
// 这一轮里左栏也改了两处：标题后面不放「Today」，没有任务时的样子可以选。
const CURRENT_ROUND_OPTIONS: { value: CalendarOption; label: string }[] = [
  { value: 'first:quiet-ring-month', label: '日环月历 15' },
  { value: 'first:quiet-task-tile', label: '任务月历 14' },
  { value: 'first:quiet-planner-tile', label: '清单 13' },
  { value: 'first:quiet-focus-week', label: '聚焦周 13' },
]

// 这一轮里，年份的两种写法。
const YEAR_QUIET_OPTIONS: { value: CalendarYearQuietLook; label: string }[] = [
  { value: 'year-slim', label: '细胶囊' },
  { value: 'year-plain', label: '文字行' },
]

// 这一轮里，左栏没有任务时的几种样子（第二版）。
const EMPTY_STATE_OPTIONS: { value: ScheduleDayEmptyLook; label: string }[] = [
  { value: 'upnext', label: '下一天' },
  { value: 'halo', label: '空环' },
  { value: 'ghost', label: '卡片轮廓' },
  { value: 'row', label: '一行' },
]

// 这一轮里，左栏这一天的任务都做完了时的几种样子。
const DONE_STATE_OPTIONS: { value: ScheduleDayDoneLook; label: string }[] = [
  { value: 'ring', label: '满环' },
  { value: 'digest', label: '清单' },
  { value: 'banner', label: '横幅' },
  { value: 'seal', label: '落款' },
  { value: 'plain', label: '现状' },
]

// 第一版的空状态，原样留着对照。
const FIRST_EMPTY_STATE_OPTIONS: { value: ScheduleDayEmptyLook; label: string }[] = [
  { value: 'next', label: '下一件' },
  { value: 'line', label: '一句话' },
  { value: 'ring', label: '点环' },
  { value: 'card', label: '虚线卡片' },
  { value: 'plain', label: '现状' },
]

// 上一轮的四套（第十四轮），原样留着对照。
const PREVIOUS_ROUND_OPTIONS: { value: CalendarOption; label: string }[] = [
  { value: 'first:field-ring-month', label: '日环月历 14' },
  { value: 'first:field-task-tile', label: '任务月历 13' },
  { value: 'first:field-planner-tile', label: '清单 12' },
  { value: 'first:field-focus-week', label: '聚焦周 12' },
]

// 上一轮里，年份的两种写法。
const YEAR_FIELD_OPTIONS: { value: CalendarYearFieldLook; label: string }[] = [
  { value: 'year-field', label: '通栏胶囊' },
  { value: 'year-chip', label: '灰底小块' },
]

// 第十三轮的四套，原样留着对照，收在「更早的方案」里。
const ROUND_THIRTEEN_OPTIONS: { value: CalendarOption; label: string }[] = [
  { value: 'first:pick-ring-month', label: '日环月历 13' },
  { value: 'first:pick-task-tile', label: '任务月历 12' },
  { value: 'first:pick-planner-tile', label: '清单 11' },
  { value: 'first:pick-focus-week', label: '聚焦周 11' },
]

// 第十三轮里，年份的两种写法。
const YEAR_LOOK_OPTIONS: { value: CalendarYearLook; label: string }[] = [
  { value: 'year-capsule', label: '胶囊' },
  { value: 'year-title', label: '和月份一样大' },
]

// 第十二轮的四套，原样留着对照，收在「更早的方案」里。
const ROUND_TWELVE_OPTIONS: { value: CalendarOption; label: string }[] = [
  { value: 'first:step-ring-month', label: '日环月历 12' },
  { value: 'first:step-task-tile', label: '任务月历 11' },
  { value: 'first:step-planner-tile', label: '清单 10' },
  { value: 'first:step-focus-week', label: '聚焦周 10' },
]

// 第十一轮的四套，原样留着对照，收在「更早的方案」里。
const ROUND_ELEVEN_OPTIONS: { value: CalendarOption; label: string }[] = [
  { value: 'first:level-ring-month', label: '日环月历 11' },
  { value: 'first:level-task-tile', label: '任务月历 10' },
  { value: 'first:level-planner-tile', label: '清单 9' },
  { value: 'first:level-focus-week', label: '聚焦周 9' },
]

// 第十一轮里，怎么去月份栏以外的月份。
const YEAR_ACCESS_OPTIONS: { value: CalendarYearAccess; label: string }[] = [
  { value: 'levels', label: '年月两级' },
  { value: 'year-menu', label: '年份菜单' },
]

// 第十轮的四套，原样留着对照，收在「更早的方案」里。
const ROUND_TEN_OPTIONS: { value: CalendarOption; label: string }[] = [
  { value: 'first:zoom-ring-month', label: '日环月历 10' },
  { value: 'first:zoom-task-tile', label: '任务月历 9' },
  { value: 'first:zoom-planner-tile', label: '清单 8' },
  { value: 'first:zoom-focus-week', label: '聚焦周 8' },
]

// 第十轮里，怎么去月份栏以外的月份。
const REACH_OPTIONS: { value: CalendarReach; label: string }[] = [
  { value: 'overview-stepper', label: '总览加翻页' },
  { value: 'overview', label: '只有总览' },
  { value: 'stepper', label: '只有翻页' },
]

// 第九轮的四套，原样留着对照，收在「更早的方案」里。
const ROUND_NINE_OPTIONS: { value: CalendarOption; label: string }[] = [
  { value: 'first:split-ring-month', label: '日环月历 9' },
  { value: 'first:split-task-tile', label: '任务月历 8' },
  { value: 'first:split-planner-tile', label: '清单 7' },
  { value: 'first:split-focus-week', label: '聚焦周 7' },
]

// 第八轮的四套，原样留着对照，收在「更早的方案」里。
const ROUND_EIGHT_OPTIONS: { value: CalendarOption; label: string }[] = [
  { value: 'first:nav-ring-month', label: '日环月历 8' },
  { value: 'first:nav-task-tile', label: '任务月历 7' },
  { value: 'first:nav-planner-tile', label: '清单 6' },
  { value: 'first:nav-focus-week', label: '聚焦周 6' },
]

// 第八轮的三套做法。
const NAVIGATION_OPTIONS: { value: CalendarNavigation; label: string }[] = [
  { value: 'plan', label: '计划栏' },
  { value: 'pager', label: '翻页' },
  { value: 'year', label: '年月分开' },
]

// 第七轮的四套，原样留着对照，收在「更早的方案」里。
const ROUND_SEVEN_OPTIONS: { value: CalendarOption; label: string }[] = [
  { value: 'first:scroll-ring-month', label: '日环月历 7' },
  { value: 'first:scroll-task-tile', label: '任务月历 6' },
  { value: 'first:scroll-planner-tile', label: '清单 5' },
  { value: 'first:scroll-focus-week', label: '聚焦周 5' },
]

// 第七轮的年月标题用哪种字体样式。
const HEADING_OPTIONS: { value: CalendarHeadingLook; label: string }[] = [
  { value: 'weight', label: '粗细' },
  { value: 'plain', label: '一体' },
  { value: 'serif', label: '衬线' },
]

// 第六轮的四套，原样留着对照，收在「更早的方案」里。
const ROUND_SIX_OPTIONS: { value: CalendarOption; label: string }[] = [
  { value: 'first:timeline-ring-month', label: '日环月历 6' },
  { value: 'first:timeline-task-tile', label: '任务月历 5' },
  { value: 'first:timeline-planner-tile', label: '清单 4' },
  { value: 'first:timeline-focus-week', label: '聚焦周 4' },
]

// 第五轮的四套，原样留着对照，收在「更早的方案」里。
const ROUND_FIVE_OPTIONS: { value: CalendarOption; label: string }[] = [
  { value: 'first:ring-month', label: '日环月历 5' },
  { value: 'first:task-tile', label: '任务月历 4' },
  { value: 'first:planner-tile', label: '清单 3' },
  { value: 'first:focus-week', label: '聚焦周 3' },
]

// 第五轮的外框：左边一栏月份，还是上面一条顶栏。
const LAYOUT_OPTIONS: { value: RoundFiveLayout; label: string }[] = [
  { value: 'rail', label: '侧栏' },
  { value: 'header', label: '顶栏' },
]

// 第四轮的四套，原样留着对照，收在「更早的方案」里。
const ROUND_FOUR_OPTIONS: { value: CalendarOption; label: string }[] = [
  { value: 'first:entry-ring-month', label: '日环月历 4' },
  { value: 'first:entry-task-tile', label: '任务月历 3' },
  { value: 'first:entry-planner-tile', label: '清单 2' },
  { value: 'first:entry-focus-week', label: '聚焦周 2' },
]

// 第四轮里，课程放在哪、从哪里进「按课程看」。
const COURSE_ENTRY_OPTIONS: { value: CalendarCourseEntry; label: string }[] = [
  { value: 'sidebar', label: '侧栏' },
  { value: 'menu', label: '下拉' },
  { value: 'task-hover', label: '悬停任务' },
  { value: 'legend', label: '底部图例' },
]

// 「日环月历 4」的格子里没有任务名，没法从任务进。
function getCourseEntryOptions(option: CalendarOption) {
  return option === 'first:entry-ring-month'
    ? COURSE_ENTRY_OPTIONS.filter((item) => item.value !== 'task-hover')
    : COURSE_ENTRY_OPTIONS
}

// 还没在「课程」里选过时，每套方案先用最适合它的做法：
// 只画圆环的格子窄一点没关系，配侧栏；要写任务名的格子越宽越好，配不占宽度的下拉。
function getDefaultCourseEntry(option: CalendarOption): CalendarCourseEntry {
  return option === 'first:entry-ring-month' ? 'sidebar' : 'menu'
}

// 更早几轮看过的方案，留着对照。方案多了，收进一个下拉框里，不占顶栏的地方。
const EARLIER_OPTION_GROUPS: {
  label: string
  options: { value: CalendarOption; label: string }[]
}[] = [
  { label: '第十三轮', options: ROUND_THIRTEEN_OPTIONS },
  { label: '第十二轮', options: ROUND_TWELVE_OPTIONS },
  { label: '第十一轮', options: ROUND_ELEVEN_OPTIONS },
  { label: '第十轮', options: ROUND_TEN_OPTIONS },
  { label: '第九轮', options: ROUND_NINE_OPTIONS },
  { label: '第八轮', options: ROUND_EIGHT_OPTIONS },
  { label: '第七轮', options: ROUND_SEVEN_OPTIONS },
  { label: '第六轮', options: ROUND_SIX_OPTIONS },
  { label: '第五轮', options: ROUND_FIVE_OPTIONS },
  { label: '第四轮', options: ROUND_FOUR_OPTIONS },
  {
    label: '第三轮',
    options: [
      { value: 'first:ring-tile', label: '日环月历 3' },
      { value: 'first:ring-outline', label: '环 2' },
    ],
  },
  {
    label: '第二轮',
    options: [
      { value: 'first:task-month', label: '任务月历 2' },
      { value: 'first:month-board', label: '月历加周栏' },
      { value: 'first:ring-rail', label: '日环月历 2' },
    ],
  },
  {
    label: '第一轮',
    options: [
      { value: 'first:current', label: '现状' },
      { value: 'first:rings', label: '环' },
      { value: 'first:planner', label: '清单' },
      { value: 'first:tray', label: '托盘' },
      { value: 'first:week', label: '周' },
    ],
  },
  {
    label: 'schedule-design 分支',
    options: [
      { value: 'design:rings', label: '日环月历' },
      { value: 'design:titles', label: '任务月历' },
      { value: 'design:focus-week', label: '聚焦周' },
      { value: 'design:agenda', label: '日程流' },
    ],
  },
]

// 「日环月历」的格子里用什么表示任务。
const RING_MARK_OPTIONS: { value: RingMonthMark; label: string }[] = [
  { value: 'ring', label: '分段圆环' },
  { value: 'dots', label: '圆点' },
]

// [sandbox] 日程调试页：和日程页（SchedulePage）同一套布局，
// 把右侧的日历换成候选方案，用来对比。数据是示例数据，不发任何请求。
// 左栏在「本轮」的方案里改了四处（标题后面不放「Today」、右上角不放加号、空状态可以选、
// 全部完成的样子可以选），
// 别的轮次里原样不动。
export function ScheduleSandboxPage() {
  const [today] = useState(() => startOfDay(new Date()))
  const [selectedDate, setSelectedDate] = useState(today)
  const [option, setOption] = useState<CalendarOption>('first:quiet-ring-month')
  const [yearQuiet, setYearQuiet] = useState<CalendarYearQuietLook>('year-slim')
  const [emptyLook, setEmptyLook] = useState<ScheduleDayEmptyLook>('upnext')
  const [doneLook, setDoneLook] = useState<ScheduleDayDoneLook>('ring')
  const [yearField, setYearField] = useState<CalendarYearFieldLook>('year-field')
  const [yearLook, setYearLook] = useState<CalendarYearLook>('year-capsule')
  const [yearAccess, setYearAccess] = useState<CalendarYearAccess>('levels')
  const [reach, setReach] = useState<CalendarReach>('overview-stepper')
  const [ringMark, setRingMark] = useState<RingMonthMark>('ring')
  const [navigation, setNavigation] = useState<CalendarNavigation>('plan')
  const [heading, setHeading] = useState<CalendarHeadingLook>('weight')
  const [layout, setLayout] = useState<RoundFiveLayout>('rail')
  // 在「课程」里选过之后，换方案也沿用这个选择；没选过是 null。
  const [chosenCourseEntry, setCourseEntry] = useState<CalendarCourseEntry | null>(null)

  const firstTasksByDay = useMemo(
    () => groupTasksByDay(getScheduleTasks(today)),
    [today]
  )
  const design = useMemo(() => {
    const sample = getScheduleCalendarSample(today)
    return {
      courses: sample.courses,
      tasksByDay: groupCalendarTasksByDay(sample.tasks),
    }
  }, [today])

  const [set, variant] = option.split(':') as ['first' | 'design', string]
  const isCurrentRound = CURRENT_ROUND_OPTIONS.some((item) => item.value === option)
  const isPreviousRound = PREVIOUS_ROUND_OPTIONS.some((item) => item.value === option)
  const isRoundThirteen = ROUND_THIRTEEN_OPTIONS.some((item) => item.value === option)
  const isRoundEleven = ROUND_ELEVEN_OPTIONS.some((item) => item.value === option)
  const isRoundTen = ROUND_TEN_OPTIONS.some((item) => item.value === option)
  const isRoundEight = ROUND_EIGHT_OPTIONS.some((item) => item.value === option)
  const isRoundSeven = ROUND_SEVEN_OPTIONS.some((item) => item.value === option)
  const isRoundFive = ROUND_FIVE_OPTIONS.some((item) => item.value === option)
  const isRoundFour = ROUND_FOUR_OPTIONS.some((item) => item.value === option)
  const isEarlierOption = !isCurrentRound && !isPreviousRound
  const courseEntryOptions = getCourseEntryOptions(option)
  // 没选过、或者这套方案不支持选的那种做法时，用这套方案默认的。
  const courseEntry =
    chosenCourseEntry !== null &&
    courseEntryOptions.some((item) => item.value === chosenCourseEntry)
      ? chosenCourseEntry
      : getDefaultCourseEntry(option)
  const panelTasks = firstTasksByDay.get(dayKey(selectedDate)) ?? []
  const nextTasks = useMemo(
    () => findNextTasks(firstTasksByDay, selectedDate),
    [firstTasksByDay, selectedDate]
  )

  return (
    <div className="flex h-full flex-col gap-2">
      <div className="flex shrink-0 flex-wrap items-center gap-x-4 gap-y-2 rounded-md border border-zinc-200/80 bg-zinc-50 px-3 py-2">
        <span className="text-xs font-medium text-zinc-400">日程调试</span>
        <SandboxVariantSwitch
          label="本轮"
          options={CURRENT_ROUND_OPTIONS}
          value={option}
          onValueChange={setOption}
        />
        {isCurrentRound && (
          <SandboxVariantSwitch
            label="年份"
            options={YEAR_QUIET_OPTIONS}
            value={yearQuiet}
            onValueChange={setYearQuiet}
          />
        )}
        {isCurrentRound && (
          <SandboxVariantSwitch
            label="空状态"
            options={EMPTY_STATE_OPTIONS}
            value={emptyLook}
            onValueChange={setEmptyLook}
          />
        )}
        {isCurrentRound && (
          <SandboxVariantSwitch
            label="全部完成"
            options={DONE_STATE_OPTIONS}
            value={doneLook}
            onValueChange={setDoneLook}
          />
        )}
        {isCurrentRound && (
          <SandboxVariantSwitch
            label="上一版"
            options={FIRST_EMPTY_STATE_OPTIONS}
            value={emptyLook}
            onValueChange={setEmptyLook}
          />
        )}
        <SandboxVariantSwitch
          label="上一轮"
          options={PREVIOUS_ROUND_OPTIONS}
          value={option}
          onValueChange={setOption}
        />
        {isPreviousRound && (
          <SandboxVariantSwitch
            label="年份"
            options={YEAR_FIELD_OPTIONS}
            value={yearField}
            onValueChange={setYearField}
          />
        )}
        <label className="flex items-center gap-2 text-xs text-zinc-500">
          更早的方案
          <select
            // 现在看的是这一轮或上一轮的方案时，下拉框停在提示那一项上。
            value={isEarlierOption ? option : ''}
            onChange={(event) => setOption(event.target.value as CalendarOption)}
            className={cn(
              'h-6 rounded-full bg-zinc-200/60 px-2 text-xs outline-none focus-visible:ring-2 focus-visible:ring-zinc-300',
              isEarlierOption ? 'text-zinc-900' : 'text-zinc-500'
            )}
          >
            <option value="" disabled>
              选一个对照
            </option>
            {EARLIER_OPTION_GROUPS.map((group) => (
              <optgroup key={group.label} label={group.label}>
                {group.options.map((item) => (
                  <option key={item.value} value={item.value}>
                    {item.label}
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
        </label>
        {isRoundThirteen && (
          <SandboxVariantSwitch
            label="年份"
            options={YEAR_LOOK_OPTIONS}
            value={yearLook}
            onValueChange={setYearLook}
          />
        )}
        {isRoundEleven && (
          <SandboxVariantSwitch
            label="做法"
            options={YEAR_ACCESS_OPTIONS}
            value={yearAccess}
            onValueChange={setYearAccess}
          />
        )}
        {isRoundTen && (
          <SandboxVariantSwitch
            label="做法"
            options={REACH_OPTIONS}
            value={reach}
            onValueChange={setReach}
          />
        )}
        {isRoundEight && (
          <SandboxVariantSwitch
            label="做法"
            options={NAVIGATION_OPTIONS}
            value={navigation}
            onValueChange={setNavigation}
          />
        )}
        {isRoundSeven && (
          <SandboxVariantSwitch
            label="标题"
            options={HEADING_OPTIONS}
            value={heading}
            onValueChange={setHeading}
          />
        )}
        {isRoundFive && (
          <SandboxVariantSwitch
            label="布局"
            options={LAYOUT_OPTIONS}
            value={layout}
            onValueChange={setLayout}
          />
        )}
        {isRoundFour && (
          <SandboxVariantSwitch
            label="课程"
            options={courseEntryOptions}
            value={courseEntry}
            onValueChange={setCourseEntry}
          />
        )}
        {option === 'design:rings' && (
          <SandboxVariantSwitch
            label="格子里的标记"
            options={RING_MARK_OPTIONS}
            value={ringMark}
            onValueChange={setRingMark}
          />
        )}
      </div>

      <div className="flex min-h-0 flex-1 gap-2">
        <ScheduleDayPanel
          date={selectedDate}
          isToday={isSameDay(selectedDate, today)}
          tasks={panelTasks}
          // 本轮：标题后面不放「Today」（回到今天在月历的侧栏最下面），空状态由「空状态」决定。
          // 别的轮次里左栏和以前一样。
          onBackToToday={isCurrentRound ? undefined : () => setSelectedDate(today)}
          emptyState={isCurrentRound ? emptyLook : 'plain'}
          doneState={isCurrentRound ? doneLook : 'plain'}
          hideAddTask={isCurrentRound}
          nextTasks={nextTasks}
          onSelectDate={setSelectedDate}
        />
        <div className="flex min-w-0 flex-1 flex-col overflow-hidden rounded-md border border-zinc-200/80 bg-zinc-50">
          {/* 换方案时整个重建：每个方案各自记着正在看哪个月（或哪一周），都从今天开始。
              第十一轮、第十轮、第八轮换「做法」也整个重建：外框的结构不一样，格子要重新量尺寸。 */}
          {set === 'first' ? (
            <ScheduleCalendar
              key={
                isRoundEleven
                  ? `${option}:${yearAccess}`
                  : isRoundTen
                    ? `${option}:${reach}`
                    : isRoundEight
                      ? `${option}:${navigation}`
                      : option
              }
              variant={variant as ScheduleCalendarVariant}
              yearQuiet={yearQuiet}
              yearField={yearField}
              yearLook={yearLook}
              yearAccess={yearAccess}
              reach={reach}
              navigation={navigation}
              heading={heading}
              layout={layout}
              courseEntry={courseEntry}
              today={today}
              tasksByDay={firstTasksByDay}
              selectedDate={selectedDate}
              onSelectDate={setSelectedDate}
            />
          ) : (
            <DesignScheduleCalendar
              key={option}
              variant={variant as DesignCalendarVariant}
              ringMark={ringMark}
              today={today}
              courses={design.courses}
              tasksByDay={design.tasksByDay}
              selectedDate={selectedDate}
              onSelectDate={setSelectedDate}
            />
          )}
        </div>
      </div>
    </div>
  )
}
