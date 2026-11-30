import { ChevronDown } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import {
  CourseSchedulePlanPanel,
  courseScheduleSummary,
  type CourseSchedule,
} from '@/archive/sandbox/features/home'
import { cn } from '@/lib/utils'
import {
  OutlineHeading,
  outlinePrimaryButtonClassName,
  outlineSecondaryButtonClassName,
} from '../outline/OutlineCardParts'
import { describeSchedule, formatMonthDay, getFinishDate } from './scheduleDates'
import type {
  CourseSchedulePreview,
  ScheduleExistingLoad,
  SchedulePhase,
} from './types'

// 几套「排日程」方案共用的卡片零件。

/** 读屏读到标题前的转圈时说的话。 */
const PLANNING_LABEL = '正在排日程'

/** 日程和课表在同一张卡片里时的标题：排日子时是「正在排日程：课程名」，排完和原来一样。 */
export function ScheduleCourseTitle({
  phase,
  title,
}: {
  phase: SchedulePhase
  title: string
}) {
  return (
    <OutlineHeading busyLabel={phase === 'planning' ? PLANNING_LABEL : undefined}>
      {phase === 'planning' ? `${PLANNING_LABEL}：` : '您的课程已就绪：'}
      {title}
    </OutlineHeading>
  )
}

/** 日程单独一张卡片时的标题：课程名在上一张卡片里已经有了，这里不重复。 */
export function ScheduleStepTitle({ phase }: { phase: SchedulePhase }) {
  return (
    <OutlineHeading busyLabel={phase === 'planning' ? PLANNING_LABEL : undefined}>
      {phase === 'planning' ? PLANNING_LABEL : '日程已排好'}
    </OutlineHeading>
  )
}

/**
 * 日程单独一张卡片时的底部按钮：左边「先不排」，右边「排进日程」。
 * 「先不排」随时能点，排日子时点它就是不排了；「排进日程」要等日子排完。
 */
export function ScheduleStepFooter({
  onConfirm,
  onSkip,
  phase,
}: {
  onConfirm?: () => void
  onSkip?: () => void
  phase: SchedulePhase
}) {
  return (
    <div className="-mx-1 -mb-1 mt-auto flex items-center justify-between gap-4 pt-4">
      <Button
        type="button"
        variant="outline"
        className={outlineSecondaryButtonClassName}
        onClick={onSkip}
      >
        先不排
      </Button>
      <Button
        type="button"
        disabled={phase === 'planning'}
        className={outlinePrimaryButtonClassName}
        onClick={onConfirm}
      >
        排进日程
      </Button>
    </div>
  )
}

/**
 * 排期计划的两项设置（学习日、周期），和首页输入框里的是同一块面板。
 * 至少要留一个学习日：这一步是在排日程，不是在决定排不排，所以最后一个学习日点不掉。
 */
export function SchedulePlanFields({
  className,
  layout,
  onPlanChange,
  plan,
}: {
  className?: string
  layout?: 'stacked' | 'columns'
  onPlanChange: (plan: CourseSchedule) => void
  plan: CourseSchedule
}) {
  return (
    <CourseSchedulePlanPanel
      layout={layout}
      className={className}
      value={plan}
      onValueChange={(next) => {
        if (next.weekdays.length > 0) {
          onPlanChange(next)
        }
      }}
    />
  )
}

/**
 * 一枚描边胶囊，写着现在的排期计划（和首页输入框下巴上的是同一句话，例如「1 个月内每个工作日」），
 * 点开可以改学习日和周期，改完日期马上重排。
 */
export function SchedulePlanButton({
  className,
  disabled = false,
  onPlanChange,
  plan,
  today,
}: {
  className?: string
  disabled?: boolean
  onPlanChange: (plan: CourseSchedule) => void
  plan: CourseSchedule
  today: Date
}) {
  const summary = courseScheduleSummary(plan, today)

  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          disabled={disabled}
          aria-label={`排期计划：${summary}`}
          className={cn(
            'inline-flex h-7 shrink-0 items-center gap-1 rounded-full pr-2 pl-2.5 text-[14px] leading-5 text-zinc-800 ring-1 ring-zinc-200 outline-none transition-colors ring-inset hover:bg-black/[0.04] hover:text-zinc-950 focus-visible:ring-2 focus-visible:ring-zinc-300 disabled:pointer-events-none disabled:text-zinc-500 data-[state=open]:bg-black/[0.06] data-[state=open]:text-zinc-950',
            className
          )}
        >
          {summary}
          <ChevronDown aria-hidden className="size-3.5 shrink-0 text-zinc-400" />
        </button>
      </PopoverTrigger>
      <PopoverContent
        align="start"
        side="bottom"
        sideOffset={6}
        aria-label="排期计划"
        className="w-[248px] rounded-lg p-1 shadow-none"
      >
        <SchedulePlanFields plan={plan} onPlanChange={onPlanChange} />
      </PopoverContent>
    </Popover>
  )
}

/**
 * 日程视图顶上的一行：左边是排期计划（可以改），右边是这门课哪天学完。
 * 排日子时计划不能改，右边先空着。
 */
export function SchedulePlanBar({
  className,
  onPlanChange,
  phase,
  plan,
  preview,
  today,
}: {
  className?: string
  onPlanChange: (plan: CourseSchedule) => void
  phase: SchedulePhase
  plan: CourseSchedule
  preview: CourseSchedulePreview
  today: Date
}) {
  const finish = getFinishDate(preview)

  return (
    <div className={cn('flex min-h-8 items-center justify-between gap-3', className)}>
      <SchedulePlanButton
        plan={plan}
        today={today}
        disabled={phase === 'planning'}
        onPlanChange={onPlanChange}
      />
      {phase === 'ready' && finish ? (
        <p className="shrink-0 animate-in text-[14px] leading-5 text-zinc-700 tabular-nums duration-300 fade-in-0">
          {formatMonthDay(finish)}学完
        </p>
      ) : null}
    </div>
  )
}

/** 排出来的结果需要交代一句时（有几天偏满、避开了别的课）的那句话；没什么可说时不占位置。 */
export function ScheduleNote({
  className,
  existingLoad,
  plan,
  preview,
}: {
  className?: string
  existingLoad: ScheduleExistingLoad
  plan: CourseSchedule
  preview: CourseSchedulePreview
}) {
  const note = describeSchedule(preview, existingLoad, plan.weekdays)
  if (!note) {
    return null
  }
  return <p className={cn('text-[14px] leading-5 text-zinc-600', className)}>{note}</p>
}
