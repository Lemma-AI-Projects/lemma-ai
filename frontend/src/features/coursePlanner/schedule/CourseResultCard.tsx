import { useMemo, useState, type ReactNode } from 'react'
import {
  BookOpen,
  CalendarDays,
  CircleSlash,
  ListTree,
  LoaderCircle,
  type LucideIcon,
} from 'lucide-react'

import { AnimatedHeight } from '@/components/AnimatedHeight'
import { Trace, TraceIcon, TraceLine, TraceTitle } from '@/components/ui/trace'
import type { CourseSchedule } from '@/features/home'
import { cn } from '@/lib/utils'
import { CourseOutlineTree } from '../outline/CourseOutlineTree'
import { buildOutlineIndex } from '../outline/outlineIndex'
import type { CourseOutline } from '../outline/types'
import { ScheduleCalendarView } from './ScheduleCalendarView'
import type { CourseScheduleResult, ScheduleExistingLoad } from './types'

type ResultView = 'syllabus' | 'schedule'

const VIEW_OPTIONS: { value: ResultView; label: string; icon: LucideIcon }[] = [
  { value: 'syllabus', label: '课表', icon: ListTree },
  { value: 'schedule', label: '日程', icon: CalendarDays },
]

export type CourseResultCollapsedVariant = 'card' | 'tinted' | 'inline'

export type CourseResultCardState =
  | { kind: 'waiting' }
  | { kind: 'confirmed' }
  | { kind: 'shelved'; reason: 'revising' | 'revise_failed' }
  | { kind: 'superseded' }
  | { kind: 'deleted' }

function ViewSwitch({
  onValueChange,
  value,
}: {
  onValueChange: (value: ResultView) => void
  value: ResultView
}) {
  return (
    <div
      role="radiogroup"
      aria-label="视图"
      className="relative inline-grid h-[33px] grid-cols-2 items-center rounded-full bg-zinc-200/60 p-[3px]"
    >
      <span
        aria-hidden
        className={cn(
          'pointer-events-none absolute inset-y-[3px] left-[3px] w-[calc(50%-3px)] rounded-full bg-white shadow-2xs transition-transform duration-[360ms] ease-[cubic-bezier(0.22,1,0.36,1)] motion-reduce:transition-none',
          value === 'schedule' && 'translate-x-full'
        )}
      />
      {VIEW_OPTIONS.map(({ value: option, label, icon: Icon }) => (
        <button
          key={option}
          type="button"
          role="radio"
          aria-checked={value === option}
          onClick={() => onValueChange(option)}
          className={cn(
            'relative z-10 inline-flex h-[27px] items-center justify-center gap-1.5 rounded-full px-2.5 text-[14px] leading-none outline-none transition-colors duration-200 focus-visible:ring-2 focus-visible:ring-zinc-300',
            value === option ? 'text-zinc-950' : 'text-zinc-600 hover:text-zinc-950'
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
// 不显示的视图保持排版，只是看不见、点不到、不占高度：切走再切回来时展开的单元和选中的日期都还在，
// 也不会因为重新挂载触发 @starting-style 让高度过渡跳一下。
const HIDDEN_PANE_CLASS_NAME = 'invisible absolute inset-x-0 top-0 h-0 overflow-hidden'

const SHELL_TRANSITION =
  'transition-[padding,border-color,border-radius,background-color] duration-300 ease-[cubic-bezier(0.4,0,0.2,1)] motion-reduce:transition-none'

const BODY_COLLAPSE_TRANSITION =
  'transition-[grid-template-rows,opacity,margin] duration-300 ease-[cubic-bezier(0.4,0,0.2,1)] motion-reduce:transition-none'

function statusLabelOf(state: CourseResultCardState): string {
  if (state.kind === 'superseded') return '已有新版'
  if (state.kind === 'shelved') {
    return state.reason === 'revising' ? '正在修改' : '修改未成功'
  }
  return ''
}

/**
 * 对话里的课程结果卡片（收尾轮 ready / revised 时挂在 AI 正文下面）：
 *
 * - 只有「课表」和「日程」两个视图，默认停在日程上；不排期的课只显示课表，不显示切换栏。
 * - 卡片上不放确认、编辑、重试按钮，用户的决定都在问卷里做。
 * - 五种状态：
 *   1. waiting（等待确认）：完整卡片，日程是按当前情况算出来的预览。
 *   2. shelved（被搁下，正在改或修改失败）：高度过渡收成一行，课程名变灰，后面跟状态；
 *      内部两个视图保持挂载，恢复时原样展开。
 *   3. superseded（被取代）：保持一行不可展开，旧版本无内容也不受影响。
 *   4. 恢复：shelved 回到 waiting 时，用同一套高度过渡平滑展开。
 *   5. confirmed（已确认）：定稿的完整卡片，日程是排进日程后的结果。
 *   课程已删除时照现有做法显示「课程已删除」。
 */
export function CourseResultCard({
  collapsedVariant = 'card',
  existingLoad,
  outline,
  plan,
  schedule,
  state,
  title,
  today,
}: {
  /** 收成一行时的样式候选。 */
  collapsedVariant?: CourseResultCollapsedVariant
  existingLoad?: ScheduleExistingLoad
  /** 被取代（superseded）或已删除时后端不保留旧版内容，传 null。 */
  outline: CourseOutline | null
  /** 不排期的课传 null（或 weekdays 为空）。 */
  plan: CourseSchedule | null
  /** 不排期或被取代时传 null。 */
  schedule: CourseScheduleResult | null
  state: CourseResultCardState
  title: string
  today: Date
}) {
  const [selectedView, setSelectedView] = useState<ResultView>('schedule')

  const index = useMemo(
    () => (outline ? buildOutlineIndex(outline) : { pointById: new Map() }),
    [outline]
  )

  if (state.kind === 'deleted') {
    return (
      <Trace data-course-result-card="" data-result-state="deleted">
        <TraceLine status="pending">
          <TraceIcon>
            <CircleSlash />
          </TraceIcon>
          <TraceTitle>课程已删除</TraceTitle>
        </TraceLine>
      </Trace>
    )
  }

  const hasSchedule = Boolean(plan && plan.weekdays.length > 0 && schedule)
  const view: ResultView = hasSchedule ? selectedView : 'syllabus'
  const collapsed = state.kind === 'shelved' || state.kind === 'superseded'
  const isRevising = state.kind === 'shelved' && state.reason === 'revising'
  const statusLabel = statusLabelOf(state)

  const pane = (paneView: ResultView, content: ReactNode) => {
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

  const collapsedShellClassName =
    collapsedVariant === 'card'
      ? 'rounded-xl border-zinc-200/80 bg-transparent px-4 py-3'
      : collapsedVariant === 'tinted'
        ? 'rounded-xl border-transparent bg-zinc-100/75 px-3.5 py-2.5'
        : 'rounded-none border-transparent bg-transparent px-0 py-0.5'

  const showLeadIcon = collapsed && collapsedVariant !== 'card'

  return (
    <div
      data-slot="conversation-tool-shell"
      data-course-result-card=""
      data-result-state={state.kind}
      data-collapsed-variant={collapsed ? collapsedVariant : undefined}
      translate="no"
      className={cn(
        'flex w-full max-w-[36rem] flex-col overflow-hidden border',
        SHELL_TRANSITION,
        collapsed
          ? collapsedShellClassName
          : 'rounded-2xl border-zinc-200/80 bg-transparent px-5 py-5'
      )}
    >
      <div
        className={cn(
          'flex min-w-0 items-center',
          collapsed && collapsedVariant !== 'inline' ? 'justify-between gap-3' : 'gap-2'
        )}
      >
        <div className="flex min-w-0 items-center">
          <span
            aria-hidden
            className={cn(
              'flex shrink-0 items-center justify-center overflow-hidden text-zinc-400 transition-[width,margin,opacity] duration-300 ease-[cubic-bezier(0.4,0,0.2,1)] motion-reduce:transition-none',
              showLeadIcon ? 'mr-2 w-4 opacity-100' : 'mr-0 w-0 opacity-0'
            )}
          >
            <BookOpen className="size-4" />
          </span>
          <h3
            className={cn(
              'min-w-0 transition-[color,font-size,line-height] duration-300 ease-[cubic-bezier(0.4,0,0.2,1)] motion-reduce:transition-none',
              collapsed
                ? cn(
                    'truncate text-zinc-400',
                    collapsedVariant === 'card'
                      ? 'text-[15px] font-medium leading-6'
                      : collapsedVariant === 'tinted'
                        ? 'text-[14.5px] font-normal leading-6'
                        : 'font-assistant text-[15px]/[24px] font-normal'
                  )
                : 'text-[19.5px] font-semibold leading-7 tracking-tight text-zinc-900'
            )}
          >
            {title}
          </h3>
        </div>

        {collapsed ? (
          <span
            data-slot="course-result-status"
            className={cn(
              'inline-flex shrink-0 items-center gap-1.5 animate-in fade-in-0 duration-200',
              collapsedVariant === 'card' &&
                'rounded-full bg-zinc-100 px-2.5 py-0.5 text-[12.5px] leading-5 text-zinc-500',
              collapsedVariant === 'tinted' && 'text-[13px] leading-5 text-zinc-500',
              collapsedVariant === 'inline' &&
                'rounded-md bg-zinc-100 px-2 py-0.5 text-[12px] leading-4 text-zinc-500'
            )}
          >
            {isRevising ? <LoaderCircle aria-hidden className="size-3 animate-spin" /> : null}
            {statusLabel}
          </span>
        ) : null}
      </div>

      <div
        inert={collapsed || outline === null}
        className={cn(
          'grid',
          BODY_COLLAPSE_TRANSITION,
          !collapsed && outline !== null ? '-mx-1.5 -mb-1.5' : 'mx-0 mb-0'
        )}
        style={{
          gridTemplateRows: !collapsed && outline !== null ? '1fr' : '0fr',
          opacity: !collapsed && outline !== null ? 1 : 0,
        }}
      >
        <div className="min-h-0 overflow-hidden">
          {outline ? (
            <div>
              <div className="px-1.5">
                <AnimatedHeight animateKey={view} className="relative mt-3">
                  {pane(
                    'syllabus',
                    <CourseOutlineTree chapters={outline.chapters} index={index} />
                  )}
                  {hasSchedule && plan && schedule
                    ? pane(
                        'schedule',
                        <ScheduleCalendarView
                          plan={plan}
                          today={today}
                          schedule={schedule}
                          existingLoad={existingLoad ?? new Map()}
                          index={index}
                        />
                      )
                    : null}
                </AnimatedHeight>
              </div>

              {hasSchedule ? (
                <div className="mt-auto flex items-center justify-end px-0.5 pt-4 pb-0.5">
                  <ViewSwitch value={view} onValueChange={setSelectedView} />
                </div>
              ) : (
                <div className="pb-1.5" />
              )}
            </div>
          ) : null}
        </div>
      </div>
    </div>
  )
}
