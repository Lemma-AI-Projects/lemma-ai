import { useMemo, useState, type ReactNode } from 'react'
import { CalendarDays, ListTree, Waypoints, type LucideIcon } from 'lucide-react'

import { AnimatedHeight } from '@/components/AnimatedHeight'
import type { CourseSchedule } from '@/features/home'
import { cn } from '@/lib/utils'
import { CourseOutlineTree } from '../outline/CourseOutlineTree'
import { KnowledgeMapCanvas } from '../outline/KnowledgeMapCanvas'
import { fitKnowledgeMapHeight } from '../outline/knowledgeMapViewport'
import { layoutKnowledgeMap } from '../outline/layoutKnowledgeMap'
import { OutlineCard, OutlineTitle } from '../outline/OutlineCardParts'
import { buildOutlineIndex } from '../outline/outlineIndex'
import type { CourseOutline } from '../outline/types'
import { ScheduleCalendarView } from './ScheduleCalendarView'
import type { CourseScheduleResult, ScheduleExistingLoad } from './types'

const MAP_MAX_HEIGHT = 480

type CardView = 'map' | 'syllabus' | 'schedule'

const VIEW_OPTIONS: { value: CardView; label: string; icon: LucideIcon }[] = [
  { value: 'map', label: '知识地图', icon: Waypoints },
  { value: 'syllabus', label: '课表', icon: ListTree },
  { value: 'schedule', label: '日程', icon: CalendarDays },
]

/**
 * 三个视图的切换：一条浅灰轨道，选中的那一项是白片（和首页输入框的模式切换同一种做法）。
 * 两个视图时是一颗写着「另一个视图」的按钮；三个视图没法再这么做，所以都摆出来。
 */
function ViewSwitch({
  onValueChange,
  options,
  value,
}: {
  onValueChange: (value: CardView) => void
  options: typeof VIEW_OPTIONS
  value: CardView
}) {
  return (
    <div
      role="radiogroup"
      aria-label="视图"
      className="inline-flex h-[33px] items-center rounded-full bg-zinc-200/60 p-[3px] transition-opacity"
    >
      {options.map(({ value: option, label, icon: Icon }) => (
        <button
          key={option}
          type="button"
          role="radio"
          aria-checked={value === option}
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

const SHOWN_PANE_CLASS_NAME = 'animate-in fade-in-0 duration-300'
// 不显示的视图保持排版，只是看不见、点不到、不占高度：卡片的高度只跟着显示的那个视图走。
// 不用 display: none：课表再显示时每一行都会从 0 高度重新长一遍，卡片的高度过渡在那一刻
// 量到的目标高度几乎是 0，于是先缩下去、过渡结束后再跳到真实的高度。
const HIDDEN_PANE_CLASS_NAME = 'invisible absolute inset-x-0 top-0 h-0 overflow-hidden'

/**
 * 建课的最后一张卡片：一门课的全貌，三个视图（知识地图、课表、日程）。
 *
 * 用户确认了知识地图和课表之后，系统直接排好日程，然后出现这张卡片。排日程是最后一步，
 * 排好就是定了：卡片里没有「编辑」和「确认」，只有右下角的视图切换。
 *
 * - 没有进行中的样子：日期由后端一次算完，这张卡片拿到的就是完整的结果。
 * - 日程是一张月历：学习日是浅灰片，一个小环是一节课，点一天看这天学什么。
 * - 默认停在日程上：它是刚排出来的那一份。
 * - 三个视图不一样高，切换时卡片的高度平滑地过渡到新视图的高度。
 * - 三个视图都保持挂载：展开了哪些单元、地图拖到哪儿、点了哪一天，切走再切回来都还在。
 * - 不排期的课没有日程：不传 `calendar`，卡片上只有知识地图和课表，默认停在课表上。
 */
export function CourseOverviewCard({
  title,
  outline,
  calendar,
}: {
  title: string
  outline: CourseOutline
  calendar?: {
    today: Date
    /** 排期计划：每周哪几天学、一共排多久。 */
    plan: CourseSchedule
    /** 排好的日程：每节课排在哪天。 */
    schedule: CourseScheduleResult
    /** 日程里已有的别的课。 */
    existingLoad: ScheduleExistingLoad
  }
}) {
  const index = useMemo(() => buildOutlineIndex(outline), [outline])
  const layout = useMemo(
    () => layoutKnowledgeMap(outline.knowledgePoints, outline.prerequisites),
    [outline]
  )
  const [view, setView] = useState<CardView>(calendar ? 'schedule' : 'syllabus')
  const viewOptions = calendar
    ? VIEW_OPTIONS
    : VIEW_OPTIONS.filter((option) => option.value !== 'schedule')

  const pane = (paneView: CardView, content: ReactNode) => {
    const shown = view === paneView
    return (
      <div
        key={paneView}
        aria-hidden={!shown}
        inert={!shown}
        className={shown ? SHOWN_PANE_CLASS_NAME : HIDDEN_PANE_CLASS_NAME}
      >
        {content}
      </div>
    )
  }

  return (
    <OutlineCard>
      <OutlineTitle phase="ready" title={title} />

      <AnimatedHeight animateKey={view} className="relative mt-3">
        {pane(
          'map',
          <KnowledgeMapCanvas
            layout={layout}
            height={fitKnowledgeMapHeight(layout, MAP_MAX_HEIGHT)}
          />
        )}
        {pane('syllabus', <CourseOutlineTree chapters={outline.chapters} index={index} />)}
        {calendar
          ? pane(
              'schedule',
              <ScheduleCalendarView
                plan={calendar.plan}
                today={calendar.today}
                schedule={calendar.schedule}
                existingLoad={calendar.existingLoad}
                index={index}
              />
            )
          : null}
      </AnimatedHeight>

      {/* 和「知识地图与课表」卡片底部按钮栏同样的位置和间距，这里只有视图切换，靠右。 */}
      <div className="-mx-1 -mb-1 mt-auto flex items-center justify-end pt-4">
        <ViewSwitch options={viewOptions} value={view} onValueChange={setView} />
      </div>
    </OutlineCard>
  )
}
