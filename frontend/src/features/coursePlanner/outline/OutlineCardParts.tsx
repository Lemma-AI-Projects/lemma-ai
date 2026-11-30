import type { ReactNode } from 'react'
import { CircleCheck } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Spinner } from '@/components/ui/spinner'
import { cn } from '@/lib/utils'
import type { OutlineKnowledgePoint, OutlinePhase } from './types'

// 建课的两张卡片（知识地图与课表、一门课的全貌）共用的零件。

const actionButtonClassName =
  'h-[33px] rounded-full px-[12.5px] text-[14px] font-normal'
export const outlineSecondaryButtonClassName = `${actionButtonClassName} border-zinc-300 bg-transparent text-zinc-800 hover:bg-zinc-100 hover:text-zinc-950`
const outlinePrimaryButtonClassName = `${actionButtonClassName} bg-zinc-950 text-white hover:bg-zinc-800`

/** 卡片的壳：对话里一张 36rem 宽的描边卡片。 */
export function OutlineCard({ children }: { children: ReactNode }) {
  return (
    <div
      data-slot="conversation-tool-shell"
      translate="no"
      className="flex w-full max-w-[36rem] flex-col overflow-hidden rounded-2xl border border-zinc-200/80 bg-transparent px-5 py-5"
    >
      {children}
    </div>
  )
}

const GENERATING_TITLE: Record<Exclude<OutlinePhase, 'ready'>, string> = {
  mapping: '正在梳理知识地图',
  scheduling: '正在编排课表',
}

/**
 * 卡片标题。生成中：转圈 + 当前步骤 + 课程名（读屏读到转圈时说的是当前步骤）；
 * 就绪后是「您的课程已就绪：课程名」。课程名要到课表排好才有，没有时只写当前步骤。
 */
export function OutlineTitle({
  phase,
  title,
}: {
  phase: OutlinePhase
  title: string | null
}) {
  return (
    <h3 className="flex items-start gap-2 text-[19.5px] font-semibold leading-7 tracking-tight text-zinc-900">
      {phase !== 'ready' ? (
        <span className="flex h-7 w-5 shrink-0 translate-y-[1px] items-center justify-center">
          <Spinner
            aria-label={GENERATING_TITLE[phase]}
            className="size-[17px] text-zinc-900"
          />
        </span>
      ) : null}
      <span className="min-w-0">
        {phase === 'ready' ? '您的课程已就绪' : GENERATING_TITLE[phase]}
        {title ? `：${title}` : null}
      </span>
    </h3>
  )
}

/**
 * 底部操作栏：左侧「编辑」，右侧「取消 / 确认」。生成中编辑与确认禁用，只留取消。
 * 不传 `onEdit` 就没有「编辑」（这一版后端不能修改）。
 * `start` 是放视图切换按钮的插槽，排在「编辑」左边。
 * `confirming`：点了「确认」，还在等结果。
 */
export function OutlineFooter({
  phase,
  start,
  confirming = false,
  onEdit,
  onCancel,
  onConfirm,
}: {
  phase: OutlinePhase
  start?: ReactNode
  confirming?: boolean
  onEdit?: () => void
  onCancel?: () => void
  onConfirm?: () => void
}) {
  const generating = phase !== 'ready'

  return (
    <div className="-mx-1 -mb-1 mt-auto flex items-center justify-between gap-4 pt-4">
      <div className="flex items-center gap-2">
        {start}
        {onEdit ? (
          <Button
            type="button"
            variant="outline"
            disabled={generating}
            className={outlineSecondaryButtonClassName}
            onClick={onEdit}
          >
            编辑
          </Button>
        ) : null}
      </div>
      <div className="flex items-center gap-2">
        {generating ? (
          <Button
            type="button"
            variant="outline"
            className={outlineSecondaryButtonClassName}
            onClick={onCancel}
          >
            取消
          </Button>
        ) : null}
        <Button
          type="button"
          disabled={generating || confirming}
          className={outlinePrimaryButtonClassName}
          onClick={onConfirm}
        >
          {confirming ? '确认中…' : '确认'}
        </Button>
      </div>
    </div>
  )
}

// 高度过渡用两头缓的曲线：前快后慢的曲线会让一行在第一帧就长出大半，看起来像跳。
const HEIGHT_TRANSITION =
  'transition-[grid-template-rows,opacity] duration-300 ease-[cubic-bezier(0.4,0,0.2,1)] motion-reduce:transition-none'

/** 用 grid 行高做的折叠：不需要量高度，收起时内容不可聚焦。 */
export function Collapse({ open, children }: { open: boolean; children: ReactNode }) {
  return (
    <div
      inert={!open}
      className={cn('grid', HEIGHT_TRANSITION)}
      style={{ gridTemplateRows: open ? '1fr' : '0fr', opacity: open ? 1 : 0 }}
    >
      <div className="min-h-0 overflow-hidden">{children}</div>
    </div>
  )
}

/**
 * 挂载时从 0 高度长出来（@starting-style），用于生成中逐行浮现的章、单元和课。
 * 与 Collapse 同一套 grid 行高做法，两者同时发生（上一个单元收起、下一个单元长出）
 * 也不会互相打架。
 */
export function Reveal({ children }: { children: ReactNode }) {
  return (
    <div
      className={cn(
        'grid grid-rows-[1fr] opacity-100 starting:grid-rows-[0fr] starting:opacity-0',
        HEIGHT_TRANSITION
      )}
    >
      <div className="min-h-0 overflow-hidden">{children}</div>
    </div>
  )
}

/** 「已在其他课学过」的轻标记：一个浅灰的小对勾，课表与知识地图共用。 */
export function LearnedMark() {
  return (
    <CircleCheck aria-hidden strokeWidth={2} className="size-3 shrink-0 text-zinc-400" />
  )
}

/** 知识点胶囊，沿用搜索结果胶囊的尺寸。 */
export function KnowledgePointChip({ point }: { point: OutlineKnowledgePoint }) {
  return (
    <span
      title={point.learnedIn ? `已在《${point.learnedIn}》学过` : undefined}
      className={cn(
        'inline-flex h-[22px] max-w-full items-center gap-1 rounded-full bg-zinc-100 px-2 text-[12px] font-medium',
        point.learnedIn ? 'pl-1.5 text-zinc-500' : 'text-zinc-700'
      )}
    >
      {point.learnedIn ? <LearnedMark /> : null}
      <span className="truncate">{point.name}</span>
    </span>
  )
}
