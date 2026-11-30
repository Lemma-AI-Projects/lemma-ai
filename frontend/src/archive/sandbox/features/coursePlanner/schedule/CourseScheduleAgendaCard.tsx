import { useMemo, useState } from 'react'
import { ChevronDown } from 'lucide-react'

import { BacklogStatusIcon } from '@/components/BacklogStatusIcon'
import { cn } from '@/lib/utils'
import { LessonMarker } from '../outline/CourseOutlineTree'
import { Collapse, OutlineCard, Reveal } from '../outline/OutlineCardParts'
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
} from './scheduleDates'
import { revealSchedule } from './scheduleReveal'
import type { CourseScheduleCardProps } from './types'

/**
 * 方案 4：日程单独一张卡片，按周列出每天学什么。
 *
 * - 课表确认之后另起一张卡片，自己有一颗「排进日程」。
 * - 学习日和周期直接摆在卡片里（和首页输入框里的是同一块面板），不用点开，改了下面马上重排。
 * - 下面和课表是同一种树：一周是一行，可以收展；展开后左边一栏日期、右边一栏这天的课。
 *   默认只展开第一周。
 * - 排日子时一天一天地长出来，正在排的那一周展开、其余收起。
 */
export function CourseScheduleAgendaCard({
  today,
  plan,
  onPlanChange,
  preview,
  phase,
  datedLessonCount,
  lessonMarker = 'ring',
  onConfirm,
  onSkip,
}: CourseScheduleCardProps) {
  // 记的是「第几行」而不是哪一周：改了计划、周变了之后，展开的还是原来那几行。
  const [openRows, setOpenRows] = useState<ReadonlySet<number>>(() => new Set([0]))
  const { lessons, activeLesson } = revealSchedule(preview, phase, datedLessonCount)
  const weeks = useMemo(
    () => groupDaysByWeek(groupLessonsByDay(lessons), today),
    [lessons, today]
  )
  const planning = phase === 'planning'

  const toggleRow = (row: number) => {
    setOpenRows((current) => {
      const next = new Set(current)
      if (next.has(row)) next.delete(row)
      else next.add(row)
      return next
    })
  }

  return (
    <OutlineCard>
      <ScheduleStepTitle phase={phase} />

      {/* 排日子时计划不能改。 */}
      <div inert={planning} className={cn('mt-3 transition-opacity', planning && 'opacity-60')}>
        <SchedulePlanFields layout="columns" plan={plan} onPlanChange={onPlanChange} />
      </div>

      <div className="mt-2 flex flex-col">
        {weeks.map((week, row) => {
          // 排日子时展开哪一周由进度决定：最后一周就是正在排的那一周。
          const open = planning ? row === weeks.length - 1 : openRows.has(row)
          const firstDay = week.days[0].date
          const lastDay = week.days[week.days.length - 1].date

          return (
            <Reveal key={week.key}>
              <section className={row > 0 ? 'pt-1' : undefined}>
                <button
                  type="button"
                  disabled={planning}
                  aria-expanded={open}
                  onClick={() => toggleRow(row)}
                  className="group/week flex min-h-9 w-full items-start gap-2 rounded-md py-2 text-left text-[16.5px] font-medium text-zinc-800 outline-none focus-visible:ring-2 focus-visible:ring-zinc-300"
                >
                  <span className="mt-0.5 flex size-4 shrink-0 items-center justify-center">
                    <BacklogStatusIcon />
                  </span>
                  <span className="min-w-0 flex-1 leading-5">第 {week.number} 周</span>
                  <span className="shrink-0 text-[13.5px] leading-5 font-normal whitespace-nowrap text-zinc-500 tabular-nums">
                    {formatDayRange(firstDay, lastDay)}
                  </span>
                  <ChevronDown
                    aria-hidden
                    className={cn(
                      'mt-0.5 size-4 shrink-0 text-zinc-300 transition-[transform,opacity,color] duration-200 group-hover/week:text-zinc-500',
                      !open && '-rotate-90',
                      planning && 'opacity-0'
                    )}
                  />
                </button>

                <Collapse open={open}>
                  <div className="relative pb-2 pl-8 pt-1">
                    <div
                      aria-hidden
                      className="absolute bottom-2 left-2 top-1 w-px -translate-x-1/2 bg-zinc-200"
                    />
                    {/* 间距放在每一天的上边距里：新长出来的一天从 0 高度长起，间距跟着一起长。 */}
                    {week.days.map((day, dayIndex) => (
                      <Reveal key={day.key}>
                        <div
                          className={cn(
                            'grid grid-cols-[6.5rem_minmax(0,1fr)] gap-x-3',
                            dayIndex > 0 && 'pt-2.5'
                          )}
                        >
                          <p className="text-[14.5px] leading-5 whitespace-nowrap text-zinc-500 tabular-nums">
                            {formatDay(day.date, today)}
                          </p>
                          <div className="flex min-w-0 flex-col gap-1.5">
                            {day.lessons.map(({ lesson }) => (
                              <div key={lesson.id} className="flex gap-2">
                                <LessonMarker
                                  style={lessonMarker}
                                  generating={lesson.id === activeLesson?.lesson.id}
                                />
                                <p className="min-w-0 text-[14.5px] leading-5 text-zinc-700">
                                  {lesson.title}
                                </p>
                              </div>
                            ))}
                          </div>
                        </div>
                      </Reveal>
                    ))}
                  </div>
                </Collapse>
              </section>
            </Reveal>
          )
        })}
      </div>

      <ScheduleStepFooter phase={phase} onSkip={onSkip} onConfirm={onConfirm} />
    </OutlineCard>
  )
}
