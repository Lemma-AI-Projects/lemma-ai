import { useMemo, useState } from 'react'
import { ListTree, Waypoints } from 'lucide-react'

import { AnimatedHeight } from '@/components/AnimatedHeight'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { CourseOutlineTree, ThinSpinner } from '../outline/CourseOutlineTree'
import { KnowledgeMapCanvas } from '../outline/KnowledgeMapCanvas'
import { fitKnowledgeMapHeight } from '../outline/knowledgeMapViewport'
import { layoutKnowledgeMap } from '../outline/layoutKnowledgeMap'
import {
  OutlineCard,
  OutlineFooter,
  outlineSecondaryButtonClassName,
} from '../outline/OutlineCardParts'
import { buildOutlineIndex } from '../outline/outlineIndex'
import type { OutlineLesson, OutlineUnit } from '../outline/types'
import { ScheduleCourseTitle, SchedulePlanBar } from './ScheduleCardParts'
import { formatDay, formatDayRange } from './scheduleDates'
import { revealSchedule } from './scheduleReveal'
import type { CourseScheduleCardProps } from './types'

const MAP_MAX_HEIGHT = 480

type CardView = 'map' | 'syllabus'

// 课表里的日期：比标题小一号、浅一档，数字等宽，上下对得齐。
const DATE_CLASS_NAME =
  'shrink-0 text-[13.5px] leading-5 whitespace-nowrap text-zinc-500 tabular-nums'

/**
 * 方案 2：不加视图，日期直接写进课表。
 *
 * - 卡片和「知识地图与课表」方案 A 一模一样，还是两个视图、一颗切换按钮。
 * - 每节课标题后面写它排在哪天；单元收起时写这个单元从哪天学到哪天，展开后让给课自己的日期。
 * - 课表上方多一行：左边是排期计划（可以改），右边是哪天学完。
 * - 排日子时课表逐个单元展开，日期一节一节地写上去。
 */
export function CourseScheduleInlineCard({
  title,
  outline,
  today,
  plan,
  onPlanChange,
  preview,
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
  const [selectedView, setSelectedView] = useState<CardView>('syllabus')
  // 排日子时停在课表上，排完才由用户决定。
  const view = phase === 'planning' ? 'syllabus' : selectedView

  const { lessons, activeLesson } = revealSchedule(preview, phase, datedLessonCount)
  // 已经写上日期的课：正在排的那节还没有日期，先转圈。
  const dateByLessonId = useMemo(
    () =>
      new Map(
        lessons
          .filter((item) => item !== activeLesson)
          .map((item) => [item.lesson.id, item.date])
      ),
    [lessons, activeLesson]
  )

  const renderLessonDate = (lesson: OutlineLesson) => {
    // 右边让出单元那一行箭头的位置（16px 加 8px 间距），课的日期和单元的日期右边对齐。
    if (lesson.id === activeLesson?.lesson.id) {
      return (
        <span className="mr-6 flex h-5 w-4 shrink-0 items-center justify-center">
          <ThinSpinner />
        </span>
      )
    }
    const date = dateByLessonId.get(lesson.id)
    return date ? (
      <span className={cn(DATE_CLASS_NAME, 'mr-6 animate-in fade-in-0 duration-300')}>
        {formatDay(date, today)}
      </span>
    ) : null
  }

  const renderUnitDates = (unit: OutlineUnit, { expanded }: { expanded: boolean }) => {
    const dates = unit.lessons.map((lesson) => dateByLessonId.get(lesson.id))
    const first = dates[0]
    const last = dates[dates.length - 1]
    // 这个单元的课还没排完时先不写。
    if (!first || !last || dates.includes(undefined)) {
      return null
    }
    return (
      <span
        className={cn(
          DATE_CLASS_NAME,
          'animate-in fade-in-0 transition-opacity duration-200',
          expanded && 'opacity-0'
        )}
      >
        {formatDayRange(first, last)}
      </span>
    )
  }

  return (
    <OutlineCard>
      <ScheduleCourseTitle phase={phase} title={title} />

      <AnimatedHeight animateKey={view} className="mt-3">
        <KnowledgeMapCanvas
          layout={layout}
          height={fitKnowledgeMapHeight(layout, MAP_MAX_HEIGHT)}
          className={cn('animate-in fade-in-0 duration-300', view !== 'map' && 'hidden')}
        />
        <div
          className={cn(
            'animate-in fade-in-0 duration-300',
            view !== 'syllabus' && 'hidden'
          )}
        >
          <SchedulePlanBar
            plan={plan}
            today={today}
            phase={phase}
            preview={preview}
            onPlanChange={onPlanChange}
          />
          <CourseOutlineTree
            chapters={outline.chapters}
            index={index}
            lessonMarker={lessonMarker}
            busyLessonId={activeLesson?.lesson.id}
            lessonAside={renderLessonDate}
            unitAside={renderUnitDates}
            className="mt-2"
          />
        </div>
      </AnimatedHeight>

      {/* 底部按钮只分「进行中 / 就绪」两种样子，排日子时用进行中的那一种。 */}
      <OutlineFooter
        phase={phase === 'planning' ? 'scheduling' : 'ready'}
        start={
          <Button
            type="button"
            variant="outline"
            disabled={phase !== 'ready'}
            className={cn(outlineSecondaryButtonClassName, 'gap-1.5')}
            onClick={() => setSelectedView(view === 'syllabus' ? 'map' : 'syllabus')}
          >
            {view === 'syllabus' ? (
              <Waypoints className="size-[15px]" />
            ) : (
              <ListTree className="size-[15px]" />
            )}
            {view === 'syllabus' ? '知识地图' : '课表'}
          </Button>
        }
        onCancel={onCancel}
        onConfirm={onConfirm}
      />
    </OutlineCard>
  )
}
