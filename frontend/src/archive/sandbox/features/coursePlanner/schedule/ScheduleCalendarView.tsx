import { useMemo, useState } from 'react'
import { isSameDay } from 'date-fns'

import { AnimatedHeight } from '@/components/AnimatedHeight'
import { BacklogStatusIcon } from '@/components/BacklogStatusIcon'
import { WEEKDAY_OPTIONS, type CourseSchedule } from '@/archive/sandbox/features/home'
import { cn } from '@/lib/utils'
import { LessonMarker } from '../outline/CourseOutlineTree'
import { KnowledgePointChip } from '../outline/OutlineCardParts'
import type { OutlineIndex } from '../outline/outlineIndex'
import type { LessonMarkerStyle } from '../outline/types'
import {
  formatDay,
  formatMonthDay,
  getFinishDate,
  groupLessonsByDay,
  listCalendarWeeks,
  scheduleDayKey,
  weekdayOf,
} from './scheduleDates'
import type {
  CourseSchedulePreview,
  ScheduleExistingItem,
  ScheduleExistingLoad,
  ScheduledLesson,
} from './types'

// 日程的月历视图：从今天那一周到最后一周，一周一行，中间不分月、不翻页。
//
// - 学习日是一块浅灰的片，片里一个小图标是一节课（和课表里课标题前的是同一个图标）；
//   不是学习日的日子没有片，只有淡淡的日期，所以每周哪几天学一眼看得出来。
// - 今天是日期后面的一个小圆点；悬停和选中都只是底色深一档。
// - 点一天，月历下面列出这天学什么；这天日程里已经有别的课，也在这里说。
// - 排日子时课一节一节地落到月历上，下面跟着显示正在排的那一天。

/** 一块片里最多画几个图标；再多就改成写「N 节」。 */
const MAX_TILE_MARKERS = 4

/** 一天的日期：每月一号带上月份，其余只写几号；今天在后面跟一个小圆点。 */
export function DayLabel({
  className,
  day,
  isToday,
}: {
  className?: string
  day: Date
  isToday: boolean
}) {
  return (
    <span
      className={cn(
        'flex items-center gap-1.5 text-[13px] leading-4 tabular-nums transition-colors',
        className
      )}
    >
      {day.getDate() === 1 ? formatMonthDay(day) : day.getDate()}
      {isToday ? <span aria-hidden className="size-1 rounded-full bg-zinc-950" /> : null}
    </span>
  )
}

function describeExisting(items: readonly ScheduleExistingItem[]): string {
  return items.map((item) => `《${item.courseTitle}》的「${item.title}」`).join('、')
}

/** 选中那天的内容：日期、这天的课（带知识点）、这天已有的别的课。 */
export function DayDetail({
  activeLessonId,
  date,
  existing,
  index,
  lessonMarker,
  lessons,
  today,
}: {
  activeLessonId: string | undefined
  date: Date
  existing: readonly ScheduleExistingItem[]
  index: OutlineIndex
  lessonMarker: LessonMarkerStyle
  lessons: readonly ScheduledLesson[]
  today: Date
}) {
  return (
    <div>
      <p className="flex min-h-9 items-start gap-2 py-2 text-[15.5px] text-zinc-600">
        <span className="mt-0.5 flex size-4 shrink-0 items-center justify-center">
          <BacklogStatusIcon />
        </span>
        <span className="leading-5 tabular-nums">{formatDay(date, today)}</span>
      </p>
      <div className="relative pb-1 pl-8 pt-1">
        <div
          aria-hidden
          className="absolute bottom-1 left-2 top-1 w-px -translate-x-1/2 bg-zinc-200"
        />
        {lessons.map(({ lesson }, lessonIndex) => (
          <div key={lesson.id} className={cn('flex gap-2', lessonIndex > 0 && 'pt-3')}>
            <LessonMarker style={lessonMarker} generating={lesson.id === activeLessonId} />
            <div className="min-w-0 flex-1">
              <p className="text-[14.5px] leading-5 text-zinc-700">{lesson.title}</p>
              <ul className="mt-1.5 flex flex-wrap gap-1.5">
                {lesson.knowledgePointIds.map((pointId) => {
                  const point = index.pointById.get(pointId)
                  return point ? (
                    <li key={pointId} className="flex min-w-0">
                      <KnowledgePointChip point={point} />
                    </li>
                  ) : null
                })}
              </ul>
            </div>
          </div>
        ))}
        {lessons.length === 0 ? (
          <p className="text-[14.5px] leading-5 text-zinc-500">
            {existing.length > 0
              ? `这天已经有${describeExisting(existing)}，这门课没排在这天。`
              : '这天没有排课。'}
          </p>
        ) : existing.length > 0 ? (
          <p className="pt-3 text-[14px] leading-5 text-zinc-500">
            这天还有{describeExisting(existing)}。
          </p>
        ) : null}
      </div>
    </div>
  )
}

export function ScheduleCalendarView({
  activeLesson,
  className,
  existingLoad,
  index,
  lessonMarker = 'ring',
  lessons,
  plan,
  preview,
  today,
}: {
  /** 正在排的那节课；排完之后没有。 */
  activeLesson: ScheduledLesson | undefined
  className?: string
  existingLoad: ScheduleExistingLoad
  index: OutlineIndex
  lessonMarker?: LessonMarkerStyle
  /** 已经落到月历上的课；排完就是全部。 */
  lessons: readonly ScheduledLesson[]
  plan: CourseSchedule
  preview: CourseSchedulePreview
  today: Date
}) {
  const [pickedKey, setPickedKey] = useState<string | null>(null)

  // 月历铺到周期的最后一天；周期不限时铺到最后一节课那天。排日子时范围已经定了，行数不跟着变。
  const lastDay = preview.endDate ?? getFinishDate(preview) ?? today
  const weeks = useMemo(() => listCalendarWeeks(today, lastDay), [today, lastDay])
  const lessonsByDay = useMemo(
    () => new Map(groupLessonsByDay(lessons).map((day) => [day.key, day.lessons])),
    [lessons]
  )

  const isStudyDay = (day: Date) =>
    day >= today && day <= lastDay && plan.weekdays.includes(weekdayOf(day))

  // 排日子时跟着正在排的那节课走；排完默认停在第一节课那天，之后由用户点。
  // 点过的那天要是改了计划之后不再是学习日，就回到第一节课那天。
  const firstDate = preview.lessons[0]?.date
  const pickedDate =
    pickedKey === null
      ? undefined
      : weeks.flat().find((day) => scheduleDayKey(day) === pickedKey && isStudyDay(day))
  const selectedDate = activeLesson?.date ?? pickedDate ?? firstDate
  const selectedKey = selectedDate ? scheduleDayKey(selectedDate) : null

  return (
    <div className={className}>
      <div aria-hidden className="grid grid-cols-7 gap-1">
        {WEEKDAY_OPTIONS.map((option) => (
          <span
            key={option.value}
            className={cn(
              'pl-2 text-[12.5px] leading-6 transition-colors',
              // 不学习的那几天，星期也退后。
              plan.weekdays.includes(option.value) ? 'text-zinc-500' : 'text-zinc-300'
            )}
          >
            {option.short}
          </span>
        ))}
      </div>

      <div className="mt-0.5 flex flex-col gap-1">
        {weeks.map((week) => (
          <div key={scheduleDayKey(week[0])} className="grid grid-cols-7 gap-1">
            {week.map((day) => {
              const key = scheduleDayKey(day)
              const isToday = isSameDay(day, today)

              if (!isStudyDay(day)) {
                return (
                  <div key={key} className="h-12 px-2 pt-[5px]">
                    <DayLabel
                      day={day}
                      isToday={isToday}
                      className={isToday ? 'text-zinc-950' : 'text-zinc-300'}
                    />
                  </div>
                )
              }

              const dayLessons = lessonsByDay.get(key) ?? []
              const selected = key === selectedKey

              return (
                <button
                  key={key}
                  type="button"
                  aria-pressed={selected}
                  aria-label={
                    dayLessons.length > 0
                      ? `${formatDay(day, today)}，${dayLessons.length} 节课`
                      : formatDay(day, today)
                  }
                  // 排日子时选中的那天跟着进度走，不能点。
                  disabled={activeLesson !== undefined}
                  onClick={() => setPickedKey(key)}
                  className={cn(
                    'flex h-12 min-w-0 flex-col items-start justify-between rounded-[10px] px-2 pt-[5px] pb-1 text-left outline-none transition-colors focus-visible:ring-2 focus-visible:ring-zinc-300 focus-visible:ring-inset',
                    selected ? 'bg-zinc-300/60' : 'bg-zinc-200/40 enabled:hover:bg-zinc-200/70'
                  )}
                >
                  <DayLabel
                    day={day}
                    isToday={isToday}
                    className={
                      isToday || dayLessons.length > 0 ? 'text-zinc-950' : 'text-zinc-400'
                    }
                  />
                  {dayLessons.length > MAX_TILE_MARKERS ? (
                    <span className="text-[12.5px] leading-5 text-zinc-600 tabular-nums">
                      {dayLessons.length} 节
                    </span>
                  ) : (
                    // 图标自带 2px 的左右留白：往左收 2px 和日期对齐，相邻的两个再各叠 2px。
                    // 片有底色，图标比课表里的深一档才看得清。
                    <span aria-hidden className="-ml-0.5 flex h-5 [&_svg]:text-zinc-600">
                      {dayLessons.map(({ lesson }) => (
                        <span
                          key={lesson.id}
                          className="-mr-0.5 animate-in duration-300 fade-in-0 zoom-in-75"
                        >
                          <LessonMarker
                            style={lessonMarker}
                            generating={lesson.id === activeLesson?.lesson.id}
                          />
                        </span>
                      ))}
                    </span>
                  )}
                </button>
              )
            })}
          </div>
        ))}
      </div>

      {selectedDate && selectedKey ? (
        <AnimatedHeight animateKey={selectedKey} className="mt-2">
          <DayDetail
            date={selectedDate}
            today={today}
            lessons={lessonsByDay.get(selectedKey) ?? []}
            existing={existingLoad.get(selectedKey) ?? []}
            index={index}
            lessonMarker={lessonMarker}
            activeLessonId={activeLesson?.lesson.id}
          />
        </AnimatedHeight>
      ) : null}
    </div>
  )
}
