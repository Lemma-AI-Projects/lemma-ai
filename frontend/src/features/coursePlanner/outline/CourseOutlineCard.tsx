import { useMemo, useState } from 'react'
import { ListTree, Waypoints } from 'lucide-react'

import { AnimatedHeight } from '@/components/AnimatedHeight'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { CourseOutlineTree } from './CourseOutlineTree'
import { KnowledgeMapCanvas } from './KnowledgeMapCanvas'
import { fitKnowledgeMapHeight } from './knowledgeMapViewport'
import { layoutKnowledgeMap } from './layoutKnowledgeMap'
import {
  OutlineCard,
  OutlineFooter,
  OutlineTitle,
  outlineSecondaryButtonClassName,
} from './OutlineCardParts'
import { buildOutlineIndex } from './outlineIndex'
import type { CourseOutline, OutlinePhase, OutlineProgress } from './types'

const MAP_MAX_HEIGHT = 480

type OutlineView = 'map' | 'schedule'

/**
 * 建课时「知识地图与课表」这一步的卡片：先梳理知识地图，再编排课表，就绪后等用户确认。
 * 同一张卡片内原地切换「知识地图 / 课表」两个视图。
 *
 * - 视图切换按钮在左下角，与「编辑」并排；按钮上写的是切过去的那个视图。
 * - 生成中切换不可用，正文跟着当前步骤走（先地图、后课表）；就绪时正文已经停在
 *   课表上，按钮原地解锁，没有额外的版式变化。
 * - 一个知识点都还没有时只有标题和按钮栏，不画空画布；知识点到了，画布连同高度一起长出来。
 * - 编排课表时一节课都还没有，正文停在已经画好的地图上。
 * - 课程名要到课表排好才有：没有时 `title` 是 null，标题只写当前步骤。
 */
export function CourseOutlineCard({
  title,
  outline,
  phase,
  progress,
  confirming = false,
  onEdit,
  onCancel,
  onConfirm,
}: {
  title: string | null
  outline: CourseOutline
  /** 生成到哪一步了。 */
  phase: OutlinePhase
  /** 生成中已经浮现出来的部分；就绪后忽略。 */
  progress: OutlineProgress
  /** 点了「确认」，还在等结果。 */
  confirming?: boolean
  onEdit?: () => void
  onCancel?: () => void
  onConfirm?: () => void
}) {
  const index = useMemo(() => buildOutlineIndex(outline), [outline])
  const layout = useMemo(
    () => layoutKnowledgeMap(outline.knowledgePoints, outline.prerequisites),
    [outline]
  )
  const [selectedView, setSelectedView] = useState<OutlineView>('schedule')

  const hasMap = outline.knowledgePoints.length > 0
  const hasSyllabus = outline.chapters.length > 0
  // 生成中视图跟着步骤走，就绪后才由用户决定。
  const view: OutlineView =
    phase === 'mapping' || (phase === 'scheduling' && progress.lessonCount === 0)
      ? 'map'
      : phase === 'scheduling'
        ? 'schedule'
        : selectedView
  const mapHeight = fitKnowledgeMapHeight(layout, MAP_MAX_HEIGHT)

  return (
    <OutlineCard>
      <OutlineTitle phase={phase} title={title} />

      {/* 两个视图都保持挂载，切换只是显隐：展开了哪些单元、地图拖到哪儿都不丢。
          编排课表期间正文不低于地图的高度，卡片不会先塌下去再长回来。
          这里只在切换视图、正文出现时补高度过渡；课的浮现、单元的收展由课表自己的行高过渡
          负责，两者叠在一起会在过渡结束时跳一下。 */}
      <AnimatedHeight animateKey={hasMap ? view : 'empty'}>
        {hasMap ? (
          <div
            className="pt-3"
            style={{ minHeight: phase === 'scheduling' ? mapHeight : undefined }}
          >
            <KnowledgeMapCanvas
              layout={layout}
              height={mapHeight}
              revealedCount={
                phase === 'mapping' ? progress.knowledgePointCount : undefined
              }
              interactive={phase === 'ready'}
              className={cn(
                'animate-in fade-in-0 duration-300',
                view !== 'map' && 'hidden'
              )}
            />

            {/* 课表到了再挂载：默认展开的第一个单元是按挂载时的课表算的。 */}
            {phase === 'mapping' || !hasSyllabus ? null : (
              <CourseOutlineTree
                chapters={outline.chapters}
                index={index}
                revealedLessonCount={
                  phase === 'scheduling' ? progress.lessonCount : undefined
                }
                generating={phase === 'scheduling'}
                className={cn(
                  'animate-in fade-in-0 duration-300',
                  view !== 'schedule' && 'hidden'
                )}
              />
            )}
          </div>
        ) : null}
      </AnimatedHeight>

      <OutlineFooter
        phase={phase}
        confirming={confirming}
        start={
          <Button
            type="button"
            variant="outline"
            disabled={phase !== 'ready'}
            className={cn(outlineSecondaryButtonClassName, 'gap-1.5')}
            onClick={() =>
              setSelectedView(view === 'schedule' ? 'map' : 'schedule')
            }
          >
            {view === 'schedule' ? (
              <Waypoints className="size-[15px]" />
            ) : (
              <ListTree className="size-[15px]" />
            )}
            {view === 'schedule' ? '知识地图' : '课表'}
          </Button>
        }
        onEdit={onEdit}
        onCancel={onCancel}
        onConfirm={onConfirm}
      />
    </OutlineCard>
  )
}
