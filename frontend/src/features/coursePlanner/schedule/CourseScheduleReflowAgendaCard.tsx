import { useMemo, useState } from 'react'
import { ChevronDown } from 'lucide-react'

import { AnimatedHeight } from '@/components/AnimatedHeight'
import { BacklogStatusIcon } from '@/components/BacklogStatusIcon'
import { cn } from '@/lib/utils'
import { LessonMarker } from '../outline/CourseOutlineTree'
import { Collapse, OutlineCard } from '../outline/OutlineCardParts'
import {
  SchedulePlanFields,
  ScheduleStepFooter,
  ScheduleStepTitle,
} from './ScheduleCardParts'
import {
  formatDay,
  formatDayRange,
  groupDaysByWeek,
  groupLessonsByDay,
  scheduleDayKey,
} from './scheduleDates'
import type { CourseScheduleFlowCardProps } from './types'
import { useFlip } from './useFlip'

/**
 * 方案 7（由方案 4 来）：日程单独一张卡片，按周列出；改计划时平滑更新。
 *
 * - 课表确认之后才出现，一出现就是完整的：没有「排日子中」，也没有逐条长出来的过程。
 * - 学习日和周期直接摆在卡片里。改了之后日程马上换成新的一份：
 *   挪了位置的滑过去，新露出来的淡入，卡片的高度跟着过渡。
 *   课在列表里始终按顺序排着，所以每一行挪得不多；想看清「课换到了哪天」要看日历（方案 5）。
 * - 下面和课表是同一种树：一周是一行，可以收展；默认只展开第一周。
 */
export function CourseScheduleReflowAgendaCard({
  today,
  plan,
  onPlanChange,
  preview,
  lessonMarker = 'ring',
  onConfirm,
  onSkip,
}: CourseScheduleFlowCardProps) {
  // 记的是「第几行」而不是哪一周：改了计划、周变了之后，展开的还是原来那几行。
  const [openRows, setOpenRows] = useState<ReadonlySet<number>>(() => new Set([0]))
  const weeks = useMemo(
    () => (preview ? groupDaysByWeek(groupLessonsByDay(preview.lessons), today) : []),
    [preview, today]
  )
  // 每节课排在哪天连起来。它变了，就是日程换了一份。
  const layoutKey = preview
    ? preview.lessons.map((item) => scheduleDayKey(item.date)).join(',')
    : ''
  const { containerRef, remeasure } = useFlip<HTMLDivElement>(layoutKey)

  const toggleRow = (row: number) => {
    setOpenRows((current) => {
      const next = new Set(current)
      if (next.has(row)) next.delete(row)
      else next.add(row)
      return next
    })
  }

  // 日期还没到（课表还没确认）时，这张卡片不出现。
  if (!preview) {
    return null
  }

  return (
    <OutlineCard>
      <ScheduleStepTitle phase="ready" />

      <SchedulePlanFields
        layout="columns"
        className="mt-3"
        plan={plan}
        onPlanChange={onPlanChange}
      />

      <AnimatedHeight animateKey={layoutKey} className="mt-2">
        <div ref={containerRef} className="flex flex-col" onTransitionEnd={remeasure}>
          {weeks.map((week, row) => {
            const open = openRows.has(row)
            const range = formatDayRange(
              week.days[0].date,
              week.days[week.days.length - 1].date
            )

            return (
              <section
                key={row}
                data-flip-id={`week:${row}`}
                className={row > 0 ? 'pt-1' : undefined}
              >
                <button
                  type="button"
                  aria-expanded={open}
                  onClick={() => toggleRow(row)}
                  className="group/week flex min-h-9 w-full items-start gap-2 rounded-md py-2 text-left text-[16.5px] font-medium text-zinc-800 outline-none focus-visible:ring-2 focus-visible:ring-zinc-300"
                >
                  <span className="mt-0.5 flex size-4 shrink-0 items-center justify-center">
                    <BacklogStatusIcon />
                  </span>
                  <span className="min-w-0 flex-1 leading-5">第 {week.number} 周</span>
                  {/* 这一周从哪天到哪天；变了就换成新的。 */}
                  <span
                    key={range}
                    className="shrink-0 animate-in text-[13.5px] leading-5 font-normal whitespace-nowrap text-zinc-500 tabular-nums duration-300 fade-in-0"
                  >
                    {range}
                  </span>
                  <ChevronDown
                    aria-hidden
                    className={cn(
                      'mt-0.5 size-4 shrink-0 text-zinc-300 transition-[transform,color] duration-200 group-hover/week:text-zinc-500',
                      !open && '-rotate-90'
                    )}
                  />
                </button>

                <Collapse open={open}>
                  <div className="relative pb-2 pl-8 pt-1">
                    <div
                      aria-hidden
                      className="absolute bottom-2 left-2 top-1 w-px -translate-x-1/2 bg-zinc-200"
                    />
                    {week.days.map((day, dayIndex) => (
                      <div
                        key={day.key}
                        className={cn(
                          'grid grid-cols-[6.5rem_minmax(0,1fr)] gap-x-3',
                          dayIndex > 0 && 'pt-2.5'
                        )}
                      >
                        <p
                          data-flip-id={`day:${day.key}`}
                          className="text-[14.5px] leading-5 whitespace-nowrap text-zinc-500 tabular-nums"
                        >
                          {formatDay(day.date, today)}
                        </p>
                        <div className="flex min-w-0 flex-col gap-1.5">
                          {day.lessons.map(({ lesson }) => (
                            <div
                              key={lesson.id}
                              data-flip-id={`lesson:${lesson.id}`}
                              className="flex gap-2"
                            >
                              <LessonMarker style={lessonMarker} generating={false} />
                              <p className="min-w-0 text-[14.5px] leading-5 text-zinc-700">
                                {lesson.title}
                              </p>
                            </div>
                          ))}
                        </div>
                      </div>
                    ))}
                  </div>
                </Collapse>
              </section>
            )
          })}
        </div>
      </AnimatedHeight>

      <ScheduleStepFooter phase="ready" onSkip={onSkip} onConfirm={onConfirm} />
    </OutlineCard>
  )
}
