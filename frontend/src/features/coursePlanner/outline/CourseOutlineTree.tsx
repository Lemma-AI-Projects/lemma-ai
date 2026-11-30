import { useState } from 'react'
import { ChevronDown } from 'lucide-react'

import { BacklogStatusIcon } from '@/components/BacklogStatusIcon'
import { cn } from '@/lib/utils'
import { Collapse, KnowledgePointChip, Reveal } from './OutlineCardParts'
import type { OutlineIndex } from './outlineIndex'
import type { OutlineChapter, OutlineLesson, OutlineUnit } from './types'

// 课表视图：章 → 单元 → 课 → 知识点。
//
// 36rem 宽的卡片放不下四层全展开，所以默认只露出 章 → 单元 两层（与现有
// 「已就绪」卡片等高等密度），课和知识点收在单元里按需展开；整章也可以收起。
//
// 生成中按课表顺序一节一节地浮现：单元在它的第一节课开始编排时出现，正在编排的
// 那个单元展开、其余收起，所以卡片高度始终有限。正在编排的那节课，课标题前的
// 图标是动态的；编排完就静下来。

// 虚线节奏与 BacklogStatusIcon 相同（1.4 + 1.74 ≈ π），半径取整数时一圈刚好整数段。
const RING_DASH = '1.4 1.74'

/**
 * 课标题前的小图标，一个图标就是一节课：和章 / 单元同一种虚线圆环，小一号。
 * 正在编排的那节课缓慢旋转、颜色深一档，编排完就静下来。日程的月历里也用它表示一节课。
 */
export function LessonMarker({ generating = false }: { generating?: boolean }) {
  return (
    <span aria-hidden className="flex h-5 w-4 shrink-0 items-center justify-center">
      <svg
        width="12"
        height="12"
        viewBox="0 0 12 12"
        fill="none"
        className={cn(
          'transition-colors duration-300',
          generating
            ? 'animate-spin text-zinc-600 [animation-duration:2.4s] motion-reduce:animate-none'
            : 'text-zinc-400'
        )}
      >
        <circle
          cx="6"
          cy="6"
          r="5"
          stroke="currentColor"
          strokeWidth="1.5"
          strokeDasharray={RING_DASH}
          strokeDashoffset="0.65"
        />
      </svg>
    </span>
  )
}

function LessonBlock({
  lesson,
  index,
  generating,
}: {
  lesson: OutlineLesson
  index: OutlineIndex
  /** 这节课正在编排。 */
  generating: boolean
}) {
  return (
    <div
      data-lesson-id={lesson.id}
      aria-busy={generating || undefined}
      className="flex gap-2"
    >
      <LessonMarker generating={generating} />
      <div className="min-w-0 flex-1">
        <div className="flex items-start justify-between gap-3">
          <p className="min-w-0 text-[14.5px] leading-5 text-zinc-700">
            <span className="sr-only">第 {lesson.number} 课 </span>
            {lesson.title}
          </p>
        </div>
        <ul className="mt-1.5 flex flex-wrap gap-1.5">
          {lesson.knowledgePointIds.map((pointId) => {
            const point = index.pointById.get(pointId)
            if (!point) return null
            return (
              <li key={pointId} className="flex min-w-0">
                <KnowledgePointChip point={point} />
              </li>
            )
          })}
        </ul>
      </div>
    </div>
  )
}

function UnitRow({
  unit,
  lessons,
  index,
  expanded,
  locked,
  generatingLessonId,
  onToggle,
}: {
  unit: OutlineUnit
  /** 已经浮现的课；就绪后就是全部。 */
  lessons: OutlineLesson[]
  index: OutlineIndex
  expanded: boolean
  /** 课表正在生成，不能收展。 */
  locked: boolean
  /** 正在编排的那节课。 */
  generatingLessonId: string | undefined
  onToggle: () => void
}) {
  return (
    <Reveal>
      <button
        type="button"
        disabled={locked}
        aria-expanded={expanded}
        onClick={onToggle}
        className="group/unit flex min-h-9 w-full items-start gap-2 rounded-md py-2 text-left text-[15.5px] text-zinc-600 outline-none focus-visible:ring-2 focus-visible:ring-zinc-300"
      >
        <span className="mt-0.5 flex size-4 shrink-0 items-center justify-center">
          <BacklogStatusIcon />
        </span>
        <span className="min-w-0 flex-1 whitespace-normal break-words leading-5">
          {unit.title}
        </span>
        <ChevronDown
          aria-hidden
          className={cn(
            'mt-0.5 size-4 shrink-0 text-zinc-300 transition-[transform,opacity,color] duration-200 group-hover/unit:text-zinc-500',
            !expanded && '-rotate-90',
            locked && 'opacity-0'
          )}
        />
      </button>

      <Collapse open={expanded}>
        <div className="relative pb-2.5 pl-8 pt-1">
          <div
            aria-hidden
            className="absolute bottom-2.5 left-2 top-1 w-px -translate-x-1/2 bg-zinc-200"
          />
          {/* 间距放在每节课的上边距里而不是 gap：新浮现的课从 0 高度长出来时，
              间距跟着一起长，不会先蹦出一道空隙。 */}
          {lessons.map((lesson, lessonIndex) => (
            <Reveal key={lesson.id}>
              <div className={lessonIndex > 0 ? 'pt-3' : undefined}>
                <LessonBlock
                  lesson={lesson}
                  index={index}
                  generating={lesson.id === generatingLessonId}
                />
              </div>
            </Reveal>
          ))}
        </div>
      </Collapse>
    </Reveal>
  )
}

interface ChapterSection {
  chapter: OutlineChapter
  units: { unit: OutlineUnit; lessons: OutlineLesson[] }[]
}

interface RevealedOutline {
  sections: ChapterSection[]
  activeLessonId: string | undefined
  activeUnitId: string | undefined
}

/**
 * 课按课表顺序跨章、跨单元连续计数，据此切出每个单元已经浮现的课，并找出正在
 * 编排的那节课（已浮现的最后一节）和它所在的单元。revealed 省略表示全部浮现。
 */
function revealOutline(
  chapters: OutlineChapter[],
  revealed: number | undefined,
  generating: boolean
): RevealedOutline {
  const visibleCount = revealed ?? Number.POSITIVE_INFINITY
  const activeOrder = generating && revealed !== undefined ? revealed - 1 : -1
  const sections: ChapterSection[] = []
  let activeLessonId: string | undefined
  let activeUnitId: string | undefined
  let cursor = 0

  for (const chapter of chapters) {
    const units: ChapterSection['units'] = []
    for (const unit of chapter.units) {
      const start = cursor
      cursor += unit.lessons.length
      if (activeOrder >= start && activeOrder < cursor) {
        activeLessonId = unit.lessons[activeOrder - start].id
        activeUnitId = unit.id
      }
      const lessons = unit.lessons.slice(0, Math.max(0, visibleCount - start))
      if (lessons.length > 0) units.push({ unit, lessons })
    }
    sections.push({ chapter, units })
  }

  return { sections, activeLessonId, activeUnitId }
}

export function CourseOutlineTree({
  chapters,
  index,
  revealedLessonCount,
  generating = false,
  className,
}: {
  chapters: OutlineChapter[]
  index: OutlineIndex
  /** 生成中已浮现的课数（按课表顺序），最后一节正在编排；省略即全部展示。 */
  revealedLessonCount?: number
  generating?: boolean
  className?: string
}) {
  // 默认展开第一个单元，提示「单元可以点开看课和知识点」。
  const [expandedUnitIds, setExpandedUnitIds] = useState<ReadonlySet<string>>(
    () => {
      const first = chapters[0]?.units[0]
      return new Set(first ? [first.id] : [])
    }
  )
  const [collapsedChapterIds, setCollapsedChapterIds] = useState<
    ReadonlySet<string>
  >(() => new Set())

  const toggle = (
    update: (updater: (current: ReadonlySet<string>) => ReadonlySet<string>) => void,
    id: string
  ) => {
    update((current) => {
      const next = new Set(current)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  const { sections, activeLessonId, activeUnitId } = revealOutline(
    chapters,
    revealedLessonCount,
    generating
  )
  // 生成中展开哪个单元由进度决定（正在编排的那个），用户不能收展。
  const locked = generating

  return (
    <div className={cn('flex flex-col', className)}>
      {sections.map(({ chapter, units }, sectionIndex) => {
        if (units.length === 0) return null
        const collapsed = !locked && collapsedChapterIds.has(chapter.id)

        return (
          <Reveal key={chapter.id}>
            <section className={sectionIndex > 0 ? 'pt-2' : undefined}>
              <button
                type="button"
                disabled={locked}
                aria-expanded={!collapsed}
                onClick={() => toggle(setCollapsedChapterIds, chapter.id)}
                className="group/chapter flex min-h-9 w-full items-start gap-2 rounded-md py-2 text-left text-[16.5px] font-medium text-zinc-800 outline-none focus-visible:ring-2 focus-visible:ring-zinc-300"
              >
                <span className="mt-0.5 flex size-4 shrink-0 items-center justify-center">
                  <BacklogStatusIcon />
                </span>
                <span className="min-w-0 flex-1 whitespace-normal break-words leading-5">
                  {chapter.title}
                </span>
                <ChevronDown
                  aria-hidden
                  className={cn(
                    'mt-0.5 size-4 shrink-0 text-zinc-300 transition-[transform,opacity,color] duration-200 group-hover/chapter:text-zinc-500',
                    collapsed && '-rotate-90',
                    locked && 'opacity-0'
                  )}
                />
              </button>

              <Collapse open={!collapsed}>
                <div className="relative mt-1 flex flex-col gap-0.5 pl-8">
                  <div
                    aria-hidden
                    className="absolute bottom-1 left-2 top-1 w-px -translate-x-1/2 bg-zinc-200"
                  />
                  {units.map(({ unit, lessons }) => (
                    <UnitRow
                      key={unit.id}
                      unit={unit}
                      lessons={lessons}
                      index={index}
                      expanded={
                        locked
                          ? unit.id === activeUnitId
                          : expandedUnitIds.has(unit.id)
                      }
                      locked={locked}
                      generatingLessonId={generating ? activeLessonId : undefined}
                      onToggle={() => toggle(setExpandedUnitIds, unit.id)}
                    />
                  ))}
                </div>
              </Collapse>
            </section>
          </Reveal>
        )
      })}
    </div>
  )
}
