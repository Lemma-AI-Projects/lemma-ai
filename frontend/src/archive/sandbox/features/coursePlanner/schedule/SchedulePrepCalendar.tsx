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
import { getLessonPrepState, type LessonPrepState } from './lessonPrep'
import { DayLabel } from './ScheduleCalendarView'
import {
  formatDay,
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
import { useFlip } from './useFlip'

// 日程的月历视图（第三轮）：样子和第一轮「排日子中」的月历一样，一天一天推进的是备课，不是排日期。
//
// - 日期是一次到齐的：每节课排在哪天，月历一出现就全在上面。
// - 小环说的是这节课备好了没有：还没轮到的是浅色的；正在备的在转，它那天的片变深；备好的是正常的深色。
//   备课按课表顺序来，在月历上就是按日期一天一天往后走，备过的日子留下深色的小环。
// - 下面那一块跟着正在备的那天走。用户点了某一天之后就停在那天，不再跟着走。
// - 什么都不挡：任何时候都能点任何一天。

/** 还没轮到备的课在月历上怎么画：一圈浅色的小环，或者先不画（备到了才出现）。 */
export type PendingLessonMarks = 'faint' | 'hidden'

/** 一块片里最多画几个图标；再多就改成写「N 节」。 */
const MAX_TILE_MARKERS = 4

// 下面那块「这天学什么」的高度，和 PrepDayDetail 的样式一一对应：
// 日期那一行 36，上下内边距共 8；一节课 48（标题 20、间隔 6、知识点 22），课与课之间 12。
const DETAIL_BASE_HEIGHT = 44
const DETAIL_LESSON_HEIGHT = 48
const DETAIL_LESSON_GAP = 12

/** 读屏读到一节课时，跟在课名后面说的话。 */
const PREP_STATE_TEXT: Record<LessonPrepState, string> = {
  pending: '，还没备',
  preparing: '，正在备课',
  ready: '，已备好',
}

function describeExisting(items: readonly ScheduleExistingItem[]): string {
  return items.map((item) => `《${item.courseTitle}》的「${item.title}」`).join('、')
}

/** 选中那天的内容：日期、这天的课（带知识点和备课状态）、这天已有的别的课。 */
function PrepDayDetail({
  date,
  existing,
  getState,
  index,
  lessonMarker,
  lessons,
  today,
}: {
  date: Date
  existing: readonly ScheduleExistingItem[]
  getState: (lessonId: string) => LessonPrepState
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
        {lessons.map(({ lesson }, lessonIndex) => {
          const state = getState(lesson.id)

          return (
            <div
              key={lesson.id}
              aria-busy={state === 'preparing' || undefined}
              className={cn('flex gap-2', lessonIndex > 0 && 'pt-3')}
            >
              <span
                className={cn('flex shrink-0', state === 'pending' && '[&_svg]:text-zinc-300')}
              >
                <LessonMarker style={lessonMarker} generating={state === 'preparing'} />
              </span>
              {/* 还没轮到备的课整行退后一档。 */}
              <div
                className={cn(
                  'min-w-0 flex-1 transition-opacity duration-300',
                  state === 'pending' && 'opacity-50'
                )}
              >
                <p className="text-[14.5px] leading-5 text-zinc-700">
                  {lesson.title}
                  <span className="sr-only">{PREP_STATE_TEXT[state]}</span>
                </p>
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
          )
        })}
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

export function SchedulePrepCalendar({
  className,
  existingLoad,
  index,
  lessonMarker = 'ring',
  pendingMarks,
  plan,
  preparedLessonCount,
  preview,
  today,
}: {
  className?: string
  existingLoad: ScheduleExistingLoad
  index: OutlineIndex
  lessonMarker?: LessonMarkerStyle
  pendingMarks: PendingLessonMarks
  plan: CourseSchedule
  /** 已经备好的课数（按课表顺序）；下一节正在备。等于总数就是全部备好了。 */
  preparedLessonCount: number
  preview: CourseSchedulePreview
  today: Date
}) {
  // 每节课排在哪天连起来。它变了（改了计划），就是日程换了一份：小环滑到新的日子，备课进度不受影响。
  const layoutKey = preview.lessons.map((item) => scheduleDayKey(item.date)).join(',')
  const { containerRef: gridRef, remeasure } = useFlip<HTMLDivElement>(layoutKey)
  // 用户点住的那天；没点过是 null。
  const [pinnedKey, setPinnedKey] = useState<string | null>(null)

  // 月历铺到周期的最后一天；周期不限时铺到最后一节课那天。
  const lastDay = preview.endDate ?? getFinishDate(preview) ?? today
  const weeks = useMemo(() => listCalendarWeeks(today, lastDay), [today, lastDay])
  const lessonsByDay = useMemo(
    () => new Map(groupLessonsByDay(preview.lessons).map((day) => [day.key, day.lessons])),
    [preview]
  )
  const orderByLessonId = useMemo(
    () => new Map(preview.lessons.map((item, order) => [item.lesson.id, order])),
    [preview]
  )
  const getState = (lessonId: string) =>
    getLessonPrepState(orderByLessonId.get(lessonId) ?? 0, preparedLessonCount)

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

  // 选中哪天：用户点过就停在那天（那天改了计划之后不再是学习日的话不算）；
  // 没点过就跟着正在备的那节课走；全部备好之后停在第一节课那天。
  const preparingLesson: ScheduledLesson | undefined = preview.lessons[preparedLessonCount]
  const firstLesson = preview.lessons[0]
  const selectedKey =
    pinnedKey !== null && studyDayByKey.has(pinnedKey)
      ? pinnedKey
      : preparingLesson
        ? scheduleDayKey(preparingLesson.date)
        : firstLesson
          ? scheduleDayKey(firstLesson.date)
          : null
  const selectedDate = selectedKey ? studyDayByKey.get(selectedKey) : undefined

  // 下面那一块跟着备课一天一天换的时候不要忽高忽低：按这份日程里课最多的一天留够高度。
  const mostLessons = Math.max(1, ...[...lessonsByDay.values()].map((items) => items.length))
  const detailMinHeight =
    DETAIL_BASE_HEIGHT + mostLessons * DETAIL_LESSON_HEIGHT + (mostLessons - 1) * DETAIL_LESSON_GAP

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
        <div ref={gridRef} className="flex flex-col gap-1" onTransitionEnd={remeasure}>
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
                // 画在片上的课：还没轮到备的可以先不画。
                const marked =
                  pendingMarks === 'hidden'
                    ? dayLessons.filter(({ lesson }) => getState(lesson.id) !== 'pending')
                    : dayLessons
                const states = dayLessons.map(({ lesson }) => getState(lesson.id))
                const selected = key === selectedKey

                return (
                  <button
                    key={key}
                    type="button"
                    aria-pressed={selected}
                    aria-label={
                      dayLessons.length === 0
                        ? formatDay(day, today)
                        : `${formatDay(day, today)}，${dayLessons.length} 节课${
                            states.includes('preparing')
                              ? PREP_STATE_TEXT.preparing
                              : states.every((state) => state === 'ready')
                                ? PREP_STATE_TEXT.ready
                                : ''
                          }`
                    }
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
                        isToday || marked.length > 0 ? 'text-zinc-950' : 'text-zinc-400'
                      }
                    />
                    {marked.length > MAX_TILE_MARKERS ? (
                      <span className="text-[12.5px] leading-5 text-zinc-600 tabular-nums">
                        {marked.length} 节
                      </span>
                    ) : (
                      // 图标自带 2px 的左右留白：往左收 2px 和日期对齐，相邻的两个再各叠 2px。
                      <span aria-hidden className="-ml-0.5 flex h-5">
                        {marked.map(({ lesson }) => (
                          <span
                            key={lesson.id}
                            data-flip-id={lesson.id}
                            className={cn(
                              '-mr-0.5',
                              // 片有底色，备好的和正在备的比课表里的深一档才看得清；还没轮到的是浅色。
                              getState(lesson.id) === 'pending'
                                ? '[&_svg]:text-zinc-300'
                                : '[&_svg]:text-zinc-600',
                              // 备到了才画的话，出现时长出来。
                              pendingMarks === 'hidden' &&
                                'animate-in duration-300 fade-in-0 zoom-in-75'
                            )}
                          >
                            <LessonMarker
                              style={lessonMarker}
                              generating={getState(lesson.id) === 'preparing'}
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
      </AnimatedHeight>

      {selectedDate && selectedKey ? (
        <div className="mt-2" style={{ minHeight: detailMinHeight }}>
          <AnimatedHeight animateKey={selectedKey}>
            <PrepDayDetail
              date={selectedDate}
              today={today}
              lessons={lessonsByDay.get(selectedKey) ?? []}
              existing={existingLoad.get(selectedKey) ?? []}
              index={index}
              lessonMarker={lessonMarker}
              getState={getState}
            />
          </AnimatedHeight>
        </div>
      ) : null}
    </div>
  )
}
