import { useMemo, useState } from 'react'

import { AnimatedHeight } from '@/components/AnimatedHeight'
import { cn } from '@/lib/utils'
import { CourseOutlineTree } from '../outline/CourseOutlineTree'
import { KnowledgeMapCanvas } from '../outline/KnowledgeMapCanvas'
import { fitKnowledgeMapHeight } from '../outline/knowledgeMapViewport'
import { layoutKnowledgeMap } from '../outline/layoutKnowledgeMap'
import { OutlineCard, OutlineFooter, OutlineTitle } from '../outline/OutlineCardParts'
import { buildOutlineIndex } from '../outline/outlineIndex'
import { ViewSwitch, type CardView } from './CourseScheduleViewCard'
import { ScheduleStepCalendar } from './ScheduleStepCalendar'
import type { CourseScheduleFlowCardProps } from './types'
import { FLIGHT_PANE_HIDDEN_CLASS_NAME, useLessonFlight } from './useLessonFlight'

const MAP_MAX_HEIGHT = 480

/**
 * 方案 5（由方案 1 来）：三个视图的卡片，课在课表和日历之间走动。
 *
 * - 没有「排日子中」。生成时和「知识地图与课表」的卡片一样：先地图、后课表，课表一节一节编排出来。
 *   编排完，日期一起到，卡片当场就绪，正文落在日程上。
 * - 转场（`viewTransition`）：课表和日程之间切换时，每节课的小环按课表顺序飞到它在另一个视图里的位置。
 *   第一次是就绪的那一下，之后每次切换都一样。它不挡任何东西，标题和按钮不等它。
 * - 逐天看（`dayStepping`）：在日历上划过、或者用方向键，一天一天地看每天学什么。
 */
export function CourseScheduleTransitionCard({
  title,
  outline,
  phase,
  progress,
  today,
  plan,
  preview,
  existingLoad,
  lessonMarker,
  dayStepping = true,
  viewTransition = true,
  onEdit,
  onCancel,
  onConfirm,
}: CourseScheduleFlowCardProps & {
  dayStepping?: boolean
  viewTransition?: boolean
}) {
  const index = useMemo(() => buildOutlineIndex(outline), [outline])
  const layout = useMemo(
    () => layoutKnowledgeMap(outline.knowledgePoints, outline.prerequisites),
    [outline]
  )
  const lessonIds = useMemo(
    () =>
      outline.chapters.flatMap((chapter) =>
        chapter.units.flatMap((unit) => unit.lessons.map((lesson) => lesson.id))
      ),
    [outline]
  )
  const [selectedView, setSelectedView] = useState<CardView>('schedule')

  // 课表和日期都到了才算就绪；日期晚到一步的话，卡片还是「正在编排课表」的样子。
  const ready = phase === 'ready' && preview !== null
  const shownPhase = ready ? 'ready' : phase === 'ready' ? 'scheduling' : phase
  // 生成中正文跟着步骤走；就绪时落在日程上（最后产出、最需要过目的那一份），之后由用户决定。
  const view: CardView = phase === 'mapping' ? 'map' : ready ? selectedView : 'syllabus'
  const mapHeight = fitKnowledgeMapHeight(layout, MAP_MAX_HEIGHT)

  const flightRef = useLessonFlight({ view, enabled: viewTransition, lessonIds })

  return (
    <OutlineCard>
      <OutlineTitle phase={shownPhase} title={title} />

      {/* 三个视图都保持挂载，切换只是显隐：展开了哪些单元、地图拖到哪儿、点了哪一天都不丢。
          课表和日程不显示时也保持排版：转场要量小环在两个视图里的位置。 */}
      <div ref={flightRef} className="relative mt-3">
        <AnimatedHeight animateKey={view}>
          {/* 编排课表期间正文不低于地图的高度，卡片不会先塌下去再长回来。 */}
          <div style={{ minHeight: shownPhase === 'scheduling' ? mapHeight : undefined }}>
            <KnowledgeMapCanvas
              layout={layout}
              height={mapHeight}
              revealedCount={
                phase === 'mapping' ? progress.knowledgePointCount : undefined
              }
              interactive={ready}
              className={cn(
                'animate-in fade-in-0 duration-300',
                view !== 'map' && 'hidden'
              )}
            />

            {phase === 'mapping' ? null : (
              <div
                data-flight-pane="syllabus"
                aria-hidden={view !== 'syllabus'}
                className={
                  view === 'syllabus'
                    ? 'animate-in fade-in-0 duration-300'
                    : FLIGHT_PANE_HIDDEN_CLASS_NAME
                }
              >
                <CourseOutlineTree
                  chapters={outline.chapters}
                  index={index}
                  revealedLessonCount={
                    phase === 'scheduling' ? progress.lessonCount : undefined
                  }
                  generating={phase === 'scheduling'}
                  lessonMarker={lessonMarker}
                />
              </div>
            )}

            {preview ? (
              <div
                data-flight-pane="schedule"
                aria-hidden={view !== 'schedule'}
                className={
                  view === 'schedule'
                    ? 'animate-in fade-in-0 duration-300'
                    : FLIGHT_PANE_HIDDEN_CLASS_NAME
                }
              >
                <ScheduleStepCalendar
                  plan={plan}
                  today={today}
                  preview={preview}
                  existingLoad={existingLoad}
                  index={index}
                  lessonMarker={lessonMarker}
                  stepping={dayStepping}
                />
              </div>
            ) : null}
          </div>
        </AnimatedHeight>
      </div>

      <OutlineFooter
        phase={shownPhase}
        start={<ViewSwitch value={view} disabled={!ready} onValueChange={setSelectedView} />}
        onEdit={onEdit}
        onCancel={onCancel}
        onConfirm={onConfirm}
      />
    </OutlineCard>
  )
}
