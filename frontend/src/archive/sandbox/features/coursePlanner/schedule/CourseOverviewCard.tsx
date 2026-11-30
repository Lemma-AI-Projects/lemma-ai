import { useMemo, useState, type ReactNode } from 'react'

import { AnimatedHeight } from '@/components/AnimatedHeight'
import type { CourseSchedule } from '@/archive/sandbox/features/home'
import { cn } from '@/lib/utils'
import { CourseOutlineTree } from '../outline/CourseOutlineTree'
import { KnowledgeMapCanvas } from '../outline/KnowledgeMapCanvas'
import { fitKnowledgeMapHeight } from '../outline/knowledgeMapViewport'
import { layoutKnowledgeMap } from '../outline/layoutKnowledgeMap'
import { OutlineCard, OutlineTitle } from '../outline/OutlineCardParts'
import { buildOutlineIndex } from '../outline/outlineIndex'
import type { CourseOutline, LessonMarkerStyle } from '../outline/types'
import { ViewSwitch, type CardView } from './CourseScheduleViewCard'
import { ScheduleCalendarView } from './ScheduleCalendarView'
import type { CourseSchedulePreview, ScheduleExistingLoad } from './types'

const MAP_MAX_HEIGHT = 480

/**
 * 三个视图不一样高，切换时卡片的高度怎么办。在沙盒里并排对比；选定一种后其余的连同这个类型删掉。
 * - animate：卡片的高度平滑地过渡到新视图的高度；
 * - fixed：正文固定一个高度，放不下的视图在里面上下滚，卡片的高度不变；
 * - tallest：卡片始终和最高的那个视图一样高，矮的视图下面留白；
 * - jump：原来的做法，留着对照（切到课表时高度会先缩下去再跳上来）。
 */
export type CourseOverviewHeightMode = 'animate' | 'fixed' | 'tallest' | 'jump'

/** 正文固定高度时的高度：放得下五周的月历，加上一天两节课的详情。 */
const FIXED_BODY_HEIGHT = 448

const SHOWN_PANE_CLASS_NAME = 'animate-in fade-in-0 duration-300'

// 不显示的视图怎么藏。
// 原来用 display: none：课表再显示时每一行都会从 0 高度重新长一遍，卡片的高度过渡在那一刻
// 量到的目标高度几乎是 0，于是先缩下去、过渡结束后再跳到真实的高度。
// 其余三种做法都让不显示的视图保持排版（只是看不见、点不到），再显示时就是它本来的高度。
const HIDDEN_PANE_CLASS_NAMES: Record<CourseOverviewHeightMode, string> = {
  // 不占高度：卡片的高度只跟着显示的那个视图走。
  animate: 'invisible absolute inset-x-0 top-0 h-0 overflow-hidden',
  fixed: 'invisible',
  tallest: 'invisible',
  jump: 'hidden',
}

/**
 * 建课的最后一张卡片：一门课的全貌，三个视图（知识地图、课表、日程）。
 *
 * 用户确认了知识地图和课表之后，系统直接排好日程，然后出现这张卡片。排日程是最后一步，
 * 排好就是定了：卡片里没有「编辑」和「确认」，只有右下角的视图切换（和第一轮方案 1 的是同一个）。
 *
 * - 没有进行中的样子：日期由后端一次算完，这张卡片拿到的就是完整的结果。
 * - 月历和第一轮方案 1 的是同一张：学习日是浅灰片，一个小环是一节课，点一天看这天学什么。
 * - 默认停在日程上：它是刚排出来的那一份。
 * - 三个视图都保持挂载：展开了哪些单元、地图拖到哪儿、点了哪一天，切走再切回来都还在。
 */
export function CourseOverviewCard({
  title,
  outline,
  today,
  plan,
  schedule,
  existingLoad,
  lessonMarker,
  heightMode = 'animate',
}: {
  title: string
  outline: CourseOutline
  today: Date
  /** 排期计划：每周哪几天学、一共排多久。 */
  plan: CourseSchedule
  /** 排好的日程：每节课排在哪天。 */
  schedule: CourseSchedulePreview
  existingLoad: ScheduleExistingLoad
  lessonMarker?: LessonMarkerStyle
  heightMode?: CourseOverviewHeightMode
}) {
  const index = useMemo(() => buildOutlineIndex(outline), [outline])
  const layout = useMemo(
    () => layoutKnowledgeMap(outline.knowledgePoints, outline.prerequisites),
    [outline]
  )
  const [view, setView] = useState<CardView>('schedule')

  const mapHeight =
    heightMode === 'fixed' ? FIXED_BODY_HEIGHT : fitKnowledgeMapHeight(layout, MAP_MAX_HEIGHT)

  const pane = (paneView: CardView, content: ReactNode) => {
    const shown = view === paneView
    return (
      <div
        key={paneView}
        aria-hidden={!shown}
        inert={!shown}
        className={cn(
          // 固定高度：每个视图都铺满正文，放不下的在自己里面滚，各滚各的。
          heightMode === 'fixed' && 'scrollbar-hidden absolute inset-0 overflow-y-auto',
          // 取最高：三个视图叠在同一格里，这一格和最高的那个一样高。
          heightMode === 'tallest' && 'min-w-0 [grid-area:1/1]',
          shown ? SHOWN_PANE_CLASS_NAME : HIDDEN_PANE_CLASS_NAMES[heightMode]
        )}
      >
        {content}
      </div>
    )
  }

  const panes = [
    pane('map', <KnowledgeMapCanvas layout={layout} height={mapHeight} />),
    pane(
      'syllabus',
      <CourseOutlineTree chapters={outline.chapters} index={index} lessonMarker={lessonMarker} />
    ),
    pane(
      'schedule',
      <ScheduleCalendarView
        plan={plan}
        today={today}
        preview={schedule}
        lessons={schedule.lessons}
        activeLesson={undefined}
        existingLoad={existingLoad}
        index={index}
        lessonMarker={lessonMarker}
      />
    ),
  ]

  return (
    <OutlineCard>
      <OutlineTitle phase="ready" title={title} />

      {heightMode === 'fixed' ? (
        <div className="relative mt-3" style={{ height: FIXED_BODY_HEIGHT }}>
          {panes}
        </div>
      ) : heightMode === 'tallest' ? (
        <div className="mt-3 grid">{panes}</div>
      ) : (
        <AnimatedHeight animateKey={view} className="relative mt-3">
          {panes}
        </AnimatedHeight>
      )}

      {/* 和其它卡片底部按钮栏同样的位置和间距，这里只有视图切换，靠右。 */}
      <div className="-mx-1 -mb-1 mt-auto flex items-center justify-end pt-4">
        <ViewSwitch value={view} disabled={false} onValueChange={setView} />
      </div>
    </OutlineCard>
  )
}
