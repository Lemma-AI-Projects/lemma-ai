import { Fragment, useMemo, useState } from 'react'
import { isSameDay } from 'date-fns'
import { ChevronDown } from 'lucide-react'

import { BacklogStatusIcon } from '@/components/BacklogStatusIcon'
import { cn } from '@/lib/utils'
import { Collapse, OutlineCard } from '../outline/OutlineCardParts'
import {
  ScheduleNote,
  SchedulePlanButton,
  ScheduleStepFooter,
  ScheduleStepTitle,
} from './ScheduleCardParts'
import { formatDay, groupLessonsByDay } from './scheduleDates'
import { revealSchedule } from './scheduleReveal'
import type { CourseScheduleCardProps } from './types'

/**
 * 方案 3：日程单独一张卡片，只说一句话。
 *
 * - 课表确认之后另起一张卡片，自己有一颗「排进日程」。
 * - 正文就是一句话：按什么计划排、哪天开始、哪天学完。句子里的计划是一枚胶囊，点开就能改，
 *   改完后半句马上跟着变。
 * - 想看每节课排在哪天，点开下面那一行；默认收着，卡片很矮。
 */
export function CourseScheduleSentenceCard({
  today,
  plan,
  onPlanChange,
  preview,
  existingLoad,
  phase,
  datedLessonCount,
  onConfirm,
  onSkip,
}: CourseScheduleCardProps) {
  const [datesOpen, setDatesOpen] = useState(false)
  const { lessons } = revealSchedule(preview, phase, datedLessonCount)
  const days = useMemo(() => groupLessonsByDay(lessons), [lessons])
  const first = days[0]?.date
  const last = days[days.length - 1]?.date
  const planning = phase === 'planning'

  return (
    <OutlineCard>
      <ScheduleStepTitle phase={phase} />

      {/* 一句话分成三段，每一段自己不折行：放不下时在两段之间换行，不会把「学完」的「完」单独甩到下一行。
          胶囊比一行字高，行高给够，折行时上下两行不会贴在一起。 */}
      <p className="mt-2.5 text-[16.5px] leading-9 text-zinc-800 tabular-nums *:whitespace-nowrap">
        <span>
          按
          <SchedulePlanButton
            plan={plan}
            today={today}
            disabled={planning}
            onPlanChange={onPlanChange}
            className="mx-1.5 align-[1px] text-[15px]"
          />
          排{first && last ? '，' : '…'}
        </span>
        {first && last ? (
          <>
            <span>{isSameDay(first, today) ? '今天' : formatDay(first, today)}开始，</span>
            <span>
              {planning
                ? `已经排到 ${formatDay(last, today)}…`
                : `${formatDay(last, today)}学完。`}
            </span>
          </>
        ) : null}
      </p>
      {planning ? null : (
        <ScheduleNote plan={plan} preview={preview} existingLoad={existingLoad} />
      )}

      <button
        type="button"
        disabled={planning}
        aria-expanded={datesOpen}
        onClick={() => setDatesOpen((open) => !open)}
        className="group/dates mt-2 flex min-h-9 w-full items-start gap-2 rounded-md py-2 text-left text-[15.5px] text-zinc-600 outline-none focus-visible:ring-2 focus-visible:ring-zinc-300"
      >
        <span className="mt-0.5 flex size-4 shrink-0 items-center justify-center">
          <BacklogStatusIcon />
        </span>
        <span className="min-w-0 flex-1 leading-5">每节课的日期</span>
        <ChevronDown
          aria-hidden
          className={cn(
            'mt-0.5 size-4 shrink-0 text-zinc-300 transition-[transform,opacity,color] duration-200 group-hover/dates:text-zinc-500',
            !datesOpen && '-rotate-90',
            planning && 'opacity-0'
          )}
        />
      </button>
      <Collapse open={datesOpen && !planning}>
        <div className="relative pb-1 pl-8 pt-1">
          <div
            aria-hidden
            className="absolute bottom-1 left-2 top-1 w-px -translate-x-1/2 bg-zinc-200"
          />
          {/* 左边一栏日期、右边一栏课：同一天的几节课只写一次日期。 */}
          <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-5 gap-y-2 text-[14.5px] leading-5">
            {days.map((day) => (
              <Fragment key={day.key}>
                <dt className="whitespace-nowrap text-zinc-500 tabular-nums">
                  {formatDay(day.date, today)}
                </dt>
                <dd className="flex min-w-0 flex-col gap-1 text-zinc-700">
                  {day.lessons.map(({ lesson }) => (
                    <span key={lesson.id}>{lesson.title}</span>
                  ))}
                </dd>
              </Fragment>
            ))}
          </dl>
        </div>
      </Collapse>

      <ScheduleStepFooter phase={phase} onSkip={onSkip} onConfirm={onConfirm} />
    </OutlineCard>
  )
}
