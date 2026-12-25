/**
 * Non-intrusive L3 Detour banner rendered directly below `SeriaActiveBar`.
 *
 * Shows the learner:
 * 1. Which temporary remedial Detour Chunk is active;
 * 2. Which suspended main-track Chunk will automatically resume upon completion;
 * 3. Expandable evidence/rationale ("查看依据");
 * 4. One-click "撤销并返回主线" (calls `POST /seria/revisions/{rev}/undo`).
 */

import { useState } from 'react'
import { ChevronDown, ChevronRight, CornerUpLeft, GitBranch, Loader2 } from 'lucide-react'

import type { SeriaChunk } from './types'

export interface SeriaDetourBannerProps {
  detourChunk: SeriaChunk
  returnTargetChunk: SeriaChunk | null
  isBusy?: boolean
  onUndoDetour: (revision: number) => void
}

export function SeriaDetourBanner({
  detourChunk,
  returnTargetChunk,
  isBusy = false,
  onUndoDetour,
}: SeriaDetourBannerProps) {
  const [showWhy, setShowWhy] = useState(false)

  return (
    <div
      data-seria-detour-banner
      className="shrink-0 border-b border-amber-200/80 bg-amber-50/70 px-3 py-1.5 text-xs text-amber-950 dark:border-amber-900/60 dark:bg-amber-950/30 dark:text-amber-100"
    >
      <div className="flex flex-wrap items-center gap-2">
        <GitBranch className="size-3.5 shrink-0 text-amber-600 dark:text-amber-400" />
        <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-medium text-amber-800 dark:bg-amber-900/70 dark:text-amber-200">
          L3 临时补救
        </span>
        <span className="min-w-0 truncate">
          已切入「<strong className="font-medium">{detourChunk.title}</strong>」
          {returnTargetChunk && (
            <span className="text-amber-800/80 dark:text-amber-200/80">
              {' '}
              · 完成后自动回到「{returnTargetChunk.title}」
            </span>
          )}
        </span>

        <div className="ml-auto flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => setShowWhy((prev) => !prev)}
            aria-expanded={showWhy}
            className="inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 text-[11px] text-amber-800 hover:bg-amber-100/80 dark:text-amber-200 dark:hover:bg-amber-900/50"
          >
            {showWhy ? <ChevronDown className="size-3" /> : <ChevronRight className="size-3" />}
            查看依据
          </button>

          {detourChunk.created_revision > 0 && (
            <button
              type="button"
              disabled={isBusy}
              onClick={() => onUndoDetour(detourChunk.created_revision)}
              className="inline-flex items-center gap-1 rounded-full border border-amber-300 bg-white px-2.5 py-0.5 text-[11px] font-medium text-amber-900 transition-colors hover:bg-amber-100 disabled:opacity-40 dark:border-amber-800 dark:bg-zinc-900 dark:text-amber-200"
            >
              {isBusy ? (
                <Loader2 className="size-3 animate-spin" />
              ) : (
                <CornerUpLeft className="size-3" />
              )}
              撤销并返回主线
            </button>
          )}
        </div>
      </div>

      {showWhy && (
        <div
          data-seria-detour-evidence
          className="mt-1.5 space-y-0.5 border-t border-amber-200/70 pt-1.5 text-[11px] text-amber-900/85 dark:border-amber-900/50 dark:text-amber-200/85"
        >
          {detourChunk.objective && <p>补救目标：{detourChunk.objective}</p>}
          {detourChunk.completion_spec?.evidence_target && (
            <p>回弹条件：{detourChunk.completion_spec.evidence_target}</p>
          )}
          {detourChunk.kp_refs.length > 0 && (
            <p>关联知识点：{detourChunk.kp_refs.join('、')}</p>
          )}
          <p className="text-[10px] text-amber-700/80 dark:text-amber-300/70">
            修订号 rev {detourChunk.created_revision} · 可随时一键撤销，不会丢失主线断点
          </p>
        </div>
      )}
    </div>
  )
}
