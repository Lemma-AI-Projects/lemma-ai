import { useMemo, useState } from 'react'
import { ListTree, Waypoints } from 'lucide-react'

import { AnimatedHeight } from '@/components/AnimatedHeight'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { CourseOutlineTree } from '../outline/CourseOutlineTree'
import { KnowledgeMapCanvas } from '../outline/KnowledgeMapCanvas'
import { fitKnowledgeMapHeight } from '../outline/knowledgeMapViewport'
import { layoutKnowledgeMap } from '../outline/layoutKnowledgeMap'
import {
  OutlineCard,
  OutlineFooter,
  OutlineTitle,
  outlineSecondaryButtonClassName,
} from '../outline/OutlineCardParts'
import { buildOutlineIndex } from '../outline/outlineIndex'
import type { OutlineLesson, OutlineUnit } from '../outline/types'
import { SchedulePlanButton } from './ScheduleCardParts'
import { formatDay, formatDayRange, formatMonthDay, getFinishDate } from './scheduleDates'
import type { CourseScheduleFlowCardProps } from './types'

const MAP_MAX_HEIGHT = 480

type CardView = 'map' | 'syllabus'

// 课表里的日期：比标题小一号、浅一档，数字等宽，上下对得齐。
// 一出现（或者换成新的）时从下面淡入一小段。
const DATE_CLASS_NAME =
  'shrink-0 animate-in text-[13.5px] leading-5 whitespace-nowrap text-zinc-500 tabular-nums duration-300 fade-in-0 slide-in-from-bottom-1'

/**
 * 方案 6（由方案 2 来）：日期写进课表，一起出现。
 *
 * - 没有「排日子中」。生成时和「知识地图与课表」的卡片一样，课表一节一节编排出来；
 *   编排完的那一刻日期一起到，所有的日期同时出现，卡片当场就绪。
 * - 每节课标题后面写它排在哪天；单元收起时写这个单元从哪天学到哪天。
 * - 课表上方一行：左边是排期计划（可以改），右边是哪天学完。
 *   改了计划，只有变了的日期原地换成新的，没变的不动。
 */
export function CourseScheduleDatedSyllabusCard({
  title,
  outline,
  phase,
  progress,
  today,
  plan,
  onPlanChange,
  preview,
  lessonMarker,
  onEdit,
  onCancel,
  onConfirm,
}: CourseScheduleFlowCardProps) {
  const index = useMemo(() => buildOutlineIndex(outline), [outline])
  const layout = useMemo(
    () => layoutKnowledgeMap(outline.knowledgePoints, outline.prerequisites),
    [outline]
  )
  const [selectedView, setSelectedView] = useState<CardView>('syllabus')

  // 课表和日期都到了才算就绪；日期晚到一步的话，卡片还是「正在编排课表」的样子。
  const ready = phase === 'ready' && preview !== null
  const shownPhase = ready ? 'ready' : phase === 'ready' ? 'scheduling' : phase
  // 生成中视图跟着步骤走，就绪后才由用户决定。
  const view: CardView = phase === 'mapping' ? 'map' : ready ? selectedView : 'syllabus'
  const mapHeight = fitKnowledgeMapHeight(layout, MAP_MAX_HEIGHT)

  const dateByLessonId = useMemo(
    () => new Map(preview?.lessons.map((item) => [item.lesson.id, item.date])),
    [preview]
  )
  const finish = preview ? getFinishDate(preview) : null

  // 用写出来的文字当 key：日期变了，这一枚就换成新的（重新淡入）；没变的原样留着。
  const renderLessonDate = (lesson: OutlineLesson) => {
    const date = dateByLessonId.get(lesson.id)
    if (!date) {
      return null
    }
    const text = formatDay(date, today)
    // 右边让出单元那一行箭头的位置（16px 加 8px 间距），课的日期和单元的日期右边对齐。
    return (
      <span key={text} className={cn(DATE_CLASS_NAME, 'mr-6')}>
        {text}
      </span>
    )
  }

  const renderUnitDates = (unit: OutlineUnit, { expanded }: { expanded: boolean }) => {
    const first = dateByLessonId.get(unit.lessons[0]?.id)
    const last = dateByLessonId.get(unit.lessons[unit.lessons.length - 1]?.id)
    if (!first || !last) {
      return null
    }
    const text = formatDayRange(first, last)
    // 单元展开后，日期让给课自己的。
    return (
      <span
        key={text}
        className={cn(
          DATE_CLASS_NAME,
          'transition-opacity duration-200',
          expanded && 'opacity-0'
        )}
      >
        {text}
      </span>
    )
  }

  return (
    <OutlineCard>
      <OutlineTitle phase={shownPhase} title={title} />

      <AnimatedHeight animateKey={view} className="mt-3">
        {/* 编排课表期间正文不低于地图的高度，卡片不会先塌下去再长回来。 */}
        <div style={{ minHeight: shownPhase === 'scheduling' ? mapHeight : undefined }}>
          <KnowledgeMapCanvas
            layout={layout}
            height={mapHeight}
            revealedCount={phase === 'mapping' ? progress.knowledgePointCount : undefined}
            interactive={ready}
            className={cn('animate-in fade-in-0 duration-300', view !== 'map' && 'hidden')}
          />

          {phase === 'mapping' ? null : (
            <div
              className={cn(
                'animate-in fade-in-0 duration-300',
                view !== 'syllabus' && 'hidden'
              )}
            >
              {/* 计划从首页输入框带过来，生成时就写在这里；日期到了之后才能改。 */}
              <div className="flex min-h-8 items-center justify-between gap-3">
                <SchedulePlanButton
                  plan={plan}
                  today={today}
                  disabled={!ready}
                  onPlanChange={onPlanChange}
                />
                {finish ? (
                  <p
                    key={formatMonthDay(finish)}
                    className="shrink-0 animate-in text-[14px] leading-5 text-zinc-700 tabular-nums duration-300 fade-in-0"
                  >
                    {formatMonthDay(finish)}学完
                  </p>
                ) : null}
              </div>
              <CourseOutlineTree
                chapters={outline.chapters}
                index={index}
                revealedLessonCount={
                  phase === 'scheduling' ? progress.lessonCount : undefined
                }
                generating={phase === 'scheduling'}
                lessonMarker={lessonMarker}
                lessonAside={renderLessonDate}
                unitAside={renderUnitDates}
                className="mt-2"
              />
            </div>
          )}
        </div>
      </AnimatedHeight>

      <OutlineFooter
        phase={shownPhase}
        start={
          <Button
            type="button"
            variant="outline"
            disabled={!ready}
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
        onEdit={onEdit}
        onCancel={onCancel}
        onConfirm={onConfirm}
      />
    </OutlineCard>
  )
}
