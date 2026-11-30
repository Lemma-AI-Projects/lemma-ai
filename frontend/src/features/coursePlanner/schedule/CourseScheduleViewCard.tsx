import { useMemo, useState } from 'react'
import { CalendarDays, ListTree, Waypoints, type LucideIcon } from 'lucide-react'

import { AnimatedHeight } from '@/components/AnimatedHeight'
import { cn } from '@/lib/utils'
import { CourseOutlineTree } from '../outline/CourseOutlineTree'
import { KnowledgeMapCanvas } from '../outline/KnowledgeMapCanvas'
import { fitKnowledgeMapHeight } from '../outline/knowledgeMapViewport'
import { layoutKnowledgeMap } from '../outline/layoutKnowledgeMap'
import { OutlineCard, OutlineFooter } from '../outline/OutlineCardParts'
import { buildOutlineIndex } from '../outline/outlineIndex'
import { ScheduleCalendarView } from './ScheduleCalendarView'
import { ScheduleCourseTitle } from './ScheduleCardParts'
import { revealSchedule } from './scheduleReveal'
import type { CourseScheduleCardProps } from './types'

const MAP_MAX_HEIGHT = 480

export type CardView = 'map' | 'syllabus' | 'schedule'

const VIEW_OPTIONS: { value: CardView; label: string; icon: LucideIcon }[] = [
  { value: 'map', label: '知识地图', icon: Waypoints },
  { value: 'syllabus', label: '课表', icon: ListTree },
  { value: 'schedule', label: '日程', icon: CalendarDays },
]

/**
 * 三个视图的切换：一条浅灰轨道，选中的那一项是白片（和首页输入框的模式切换同一种做法）。
 * 两个视图时是一颗写着「另一个视图」的按钮；三个视图没法再这么做，所以都摆出来。
 */
export function ViewSwitch({
  disabled,
  onValueChange,
  value,
}: {
  disabled: boolean
  onValueChange: (value: CardView) => void
  value: CardView
}) {
  return (
    <div
      role="radiogroup"
      aria-label="视图"
      aria-disabled={disabled || undefined}
      className={cn(
        'inline-flex h-[33px] items-center rounded-full bg-zinc-200/60 p-[3px] transition-opacity',
        disabled && 'pointer-events-none opacity-50'
      )}
    >
      {VIEW_OPTIONS.map(({ value: option, label, icon: Icon }) => (
        <button
          key={option}
          type="button"
          role="radio"
          aria-checked={value === option}
          disabled={disabled}
          onClick={() => onValueChange(option)}
          className={cn(
            'inline-flex h-[27px] items-center gap-1.5 rounded-full px-2.5 text-[14px] leading-none outline-none transition-colors focus-visible:ring-2 focus-visible:ring-zinc-300',
            value === option ? 'bg-white text-zinc-950' : 'text-zinc-600 hover:text-zinc-950'
          )}
        >
          <Icon aria-hidden className="size-[15px]" />
          {label}
        </button>
      ))}
    </div>
  )
}

/**
 * 方案 1：还是「知识地图与课表」方案 A 的那张卡片，多一个「日程」视图。
 *
 * - 日程是知识地图、课表之后的第三步：排日子时正文停在日程上，排完也停在这里；
 *   三个视图在左下角切换，排日子时不能切。
 * - 日程视图是一张月历，一个小图标是一节课；点一天看这天学什么。
 * - 整张卡片只确认一次：课程和日程一起定。
 */
export function CourseScheduleViewCard({
  title,
  outline,
  today,
  plan,
  preview,
  existingLoad,
  phase,
  datedLessonCount,
  lessonMarker,
  onCancel,
  onConfirm,
}: CourseScheduleCardProps) {
  const index = useMemo(() => buildOutlineIndex(outline), [outline])
  const layout = useMemo(
    () => layoutKnowledgeMap(outline.knowledgePoints, outline.prerequisites),
    [outline]
  )
  const [selectedView, setSelectedView] = useState<CardView>('schedule')
  // 排日子时视图跟着步骤走，排完才由用户决定。
  const view = phase === 'planning' ? 'schedule' : selectedView
  const { lessons, activeLesson } = revealSchedule(preview, phase, datedLessonCount)

  return (
    <OutlineCard>
      <ScheduleCourseTitle phase={phase} title={title} />

      {/* 三个视图都保持挂载，切换只是显隐：展开了哪些单元、地图拖到哪儿、点了哪一天都不丢。 */}
      <AnimatedHeight animateKey={view} className="mt-3">
        <KnowledgeMapCanvas
          layout={layout}
          height={fitKnowledgeMapHeight(layout, MAP_MAX_HEIGHT)}
          className={cn('animate-in fade-in-0 duration-300', view !== 'map' && 'hidden')}
        />
        <CourseOutlineTree
          chapters={outline.chapters}
          index={index}
          lessonMarker={lessonMarker}
          className={cn(
            'animate-in fade-in-0 duration-300',
            view !== 'syllabus' && 'hidden'
          )}
        />
        <div
          className={cn(
            'animate-in fade-in-0 duration-300',
            view !== 'schedule' && 'hidden'
          )}
        >
          <ScheduleCalendarView
            plan={plan}
            today={today}
            preview={preview}
            lessons={lessons}
            activeLesson={activeLesson}
            existingLoad={existingLoad}
            index={index}
            lessonMarker={lessonMarker}
          />
        </div>
      </AnimatedHeight>

      {/* 底部按钮只分「进行中 / 就绪」两种样子，排日子时用进行中的那一种。 */}
      <OutlineFooter
        phase={phase === 'planning' ? 'scheduling' : 'ready'}
        start={
          <ViewSwitch
            value={view}
            disabled={phase === 'planning'}
            onValueChange={setSelectedView}
          />
        }
        onCancel={onCancel}
        onConfirm={onConfirm}
      />
    </OutlineCard>
  )
}
