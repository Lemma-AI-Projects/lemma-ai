import { useMemo, useState, type KeyboardEvent } from 'react'
import { addDays, isSameDay } from 'date-fns'

import { AnimatedHeight } from '@/components/AnimatedHeight'
import { WEEKDAY_OPTIONS, type CourseSchedule } from '@/archive/sandbox/features/home'
import { cn } from '@/lib/utils'
import { LessonMarker } from '../outline/CourseOutlineTree'
import type { OutlineIndex } from '../outline/outlineIndex'
import type { LessonMarkerStyle } from '../outline/types'
import { DayDetail, DayLabel } from './ScheduleCalendarView'
import {
  formatDay,
  getFinishDate,
  groupLessonsByDay,
  listCalendarWeeks,
  scheduleDayKey,
  weekdayOf,
} from './scheduleDates'
import type { CourseSchedulePreview, ScheduleExistingLoad } from './types'
import { useFlip } from './useFlip'

// 日程的月历视图（第二轮）：样子和第一轮的月历一样，区别在两处。
//
// - 没有「排日子中」：拿到的是完整的结果，一上来就是满的。
// - 可以一天一天地看（`stepping`）：鼠标划过哪天，下面就先换成那天学什么，移开回到点住的那天；
//   点一下把这天点住；左右方向键跳到上一个、下一个学习日，上下方向键跳到上一周、下一周的同一天。
//   「一天一天往后走」由用户推动，不自动播放。
// - 排期计划改了、日程换了一份时，每节课的小环从原来那天滑到新的那天，行数的变化也有过渡。
//
// 每个小环都标着课的编号：data-flight-id 给课表和日程之间的转场用，data-flip-id 给换日程时的滑动用。

/** 一块片里最多画几个图标；再多就改成写「N 节」。 */
const MAX_TILE_MARKERS = 4

// 下面那块「这天学什么」的高度，和 DayDetail 的样式一一对应：
// 日期那一行 36，上下内边距共 8；一节课 48（标题 20、间隔 6、知识点 22），课与课之间 12。
const DETAIL_BASE_HEIGHT = 44
const DETAIL_LESSON_HEIGHT = 48
const DETAIL_LESSON_GAP = 12

export function ScheduleStepCalendar({
  className,
  existingLoad,
  index,
  lessonMarker = 'ring',
  plan,
  preview,
  stepping,
  today,
}: {
  className?: string
  existingLoad: ScheduleExistingLoad
  index: OutlineIndex
  lessonMarker?: LessonMarkerStyle
  plan: CourseSchedule
  preview: CourseSchedulePreview
  /** 能不能划过、用方向键一天一天地看；关掉就只能点。 */
  stepping: boolean
  today: Date
}) {
  // 每节课排在哪天连起来。它变了，就是日程换了一份。
  const layoutKey = preview.lessons.map((item) => scheduleDayKey(item.date)).join(',')
  const { containerRef: gridRef, remeasure } = useFlip<HTMLDivElement>(layoutKey)
  // 点住的那天，和鼠标正停着的那天。
  const [pinnedKey, setPinnedKey] = useState<string | null>(null)
  const [hoveredKey, setHoveredKey] = useState<string | null>(null)

  // 月历铺到周期的最后一天；周期不限时铺到最后一节课那天。
  const lastDay = preview.endDate ?? getFinishDate(preview) ?? today
  const weeks = useMemo(() => listCalendarWeeks(today, lastDay), [today, lastDay])
  const lessonsByDay = useMemo(
    () => new Map(groupLessonsByDay(preview.lessons).map((day) => [day.key, day.lessons])),
    [preview]
  )
  // 所有的学习日，按先后；方向键在它们之间走。
  const studyDayByKey = useMemo(
    () =>
      new Map(
        weeks
          .flat()
          .filter(
            (day) => day >= today && day <= lastDay && plan.weekdays.includes(weekdayOf(day))
          )
          .map((day) => [scheduleDayKey(day), day])
      ),
    [weeks, today, lastDay, plan.weekdays]
  )
  const studyKeys = useMemo(() => [...studyDayByKey.keys()], [studyDayByKey])

  // 没点过（或者点过的那天改了计划之后不再是学习日）时，停在第一节课那天。
  const firstLesson = preview.lessons[0]
  const defaultKey = firstLesson ? scheduleDayKey(firstLesson.date) : (studyKeys[0] ?? null)
  const pinned = pinnedKey !== null && studyDayByKey.has(pinnedKey) ? pinnedKey : defaultKey
  const hovered =
    stepping && hoveredKey !== null && studyDayByKey.has(hoveredKey) ? hoveredKey : null
  const selectedKey = hovered ?? pinned
  const selectedDate = selectedKey ? studyDayByKey.get(selectedKey) : undefined

  const handleKeyDown = (event: KeyboardEvent<HTMLButtonElement>, key: string) => {
    let target: string | undefined
    if (event.key === 'ArrowRight' || event.key === 'ArrowLeft') {
      target = studyKeys[studyKeys.indexOf(key) + (event.key === 'ArrowRight' ? 1 : -1)]
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      const day = studyDayByKey.get(key)
      const other = day
        ? scheduleDayKey(addDays(day, event.key === 'ArrowDown' ? 7 : -7))
        : undefined
      target = other !== undefined && studyDayByKey.has(other) ? other : undefined
    }
    if (target === undefined) {
      return
    }
    event.preventDefault()
    setHoveredKey(null)
    setPinnedKey(target)
    gridRef.current?.querySelector<HTMLElement>(`[data-day-key="${target}"]`)?.focus()
  }

  // 划过不同的日子时下面那一块不要忽高忽低：按这份日程里课最多的一天留够高度。
  const mostLessons = Math.max(1, ...[...lessonsByDay.values()].map((items) => items.length))
  const detailMinHeight = stepping
    ? DETAIL_BASE_HEIGHT +
      mostLessons * DETAIL_LESSON_HEIGHT +
      (mostLessons - 1) * DETAIL_LESSON_GAP
    : undefined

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

      {/* 周数变了（改了周期）时，高度跟着过渡。 */}
      <AnimatedHeight animateKey={weeks.length} className="mt-0.5">
        <div
          ref={gridRef}
          className="flex flex-col gap-1"
          onPointerLeave={() => setHoveredKey(null)}
          onTransitionEnd={remeasure}
        >
          {weeks.map((week) => (
            <div key={scheduleDayKey(week[0])} className="grid grid-cols-7 gap-1">
              {week.map((day) => {
                const key = scheduleDayKey(day)
                const isToday = isSameDay(day, today)

                if (!studyDayByKey.has(key)) {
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
                    data-day-key={key}
                    aria-pressed={key === pinned}
                    aria-label={
                      dayLessons.length > 0
                        ? `${formatDay(day, today)}，${dayLessons.length} 节课`
                        : formatDay(day, today)
                    }
                    // 能用方向键时，整张月历只占一个 Tab 停靠点（点住的那天）。
                    tabIndex={stepping ? (key === pinned ? 0 : -1) : undefined}
                    onPointerEnter={stepping ? () => setHoveredKey(key) : undefined}
                    onKeyDown={stepping ? (event) => handleKeyDown(event, key) : undefined}
                    onClick={() => setPinnedKey(key)}
                    className={cn(
                      'flex h-12 min-w-0 flex-col items-start justify-between rounded-[10px] px-2 pt-[5px] pb-1 text-left outline-none transition-colors focus-visible:ring-2 focus-visible:ring-zinc-300 focus-visible:ring-inset',
                      selected ? 'bg-zinc-300/60' : 'bg-zinc-200/40 hover:bg-zinc-200/70'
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
                            data-flight-id={lesson.id}
                            data-flip-id={lesson.id}
                            className="-mr-0.5"
                          >
                            <LessonMarker style={lessonMarker} generating={false} />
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
      </AnimatedHeight>

      {selectedDate && selectedKey ? (
        <div className="mt-2" style={{ minHeight: detailMinHeight }}>
          <AnimatedHeight animateKey={selectedKey}>
            <DayDetail
              date={selectedDate}
              today={today}
              lessons={lessonsByDay.get(selectedKey) ?? []}
              existing={existingLoad.get(selectedKey) ?? []}
              index={index}
              lessonMarker={lessonMarker}
              activeLessonId={undefined}
            />
          </AnimatedHeight>
        </div>
      ) : null}
    </div>
  )
}
