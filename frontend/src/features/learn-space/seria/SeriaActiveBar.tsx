/**
 * Compact active-Chunk strip pinned directly below `FocusTopBar` in Wandering Mode.
 *
 * Only renders when the Space has an `active` Seria Chunk — zero chrome when
 * nothing is active. Lets the learner record a durable checkpoint & pause or
 * mark the Chunk completed and advance directly to the next Ready Frontier step.
 */

import { useState } from 'react'
import { Bookmark, Check, Loader2, Pin } from 'lucide-react'

import type { SeriaChunk } from './types'

export interface SeriaActiveBarProps {
  chunk: SeriaChunk
  isBusy?: boolean
  onSaveCheckpoint: (summary: string, pause: boolean) => void
  onComplete: () => void
}

export function SeriaActiveBar({
  chunk,
  isBusy = false,
  onSaveCheckpoint,
  onComplete,
}: SeriaActiveBarProps) {
  const [editingNote, setEditingNote] = useState(false)
  const [summary, setSummary] = useState(chunk.checkpoint?.summary ?? '')

  const handleConfirmCheckpoint = () => {
    onSaveCheckpoint(summary.trim() || `停在「${chunk.title}」`, true)
    setEditingNote(false)
  }

  return (
    <div
      data-seria-active-bar
      className="flex shrink-0 flex-wrap items-center gap-2 border-b border-violet-100 bg-violet-50/50 px-3 py-1.5 text-xs dark:border-violet-950 dark:bg-violet-950/20"
    >
      <span className="rounded bg-violet-100 px-1.5 py-0.5 text-[10px] font-medium text-violet-700 dark:bg-violet-900 dark:text-violet-200">
        Seria
      </span>
      <span className="max-w-xs truncate font-medium text-zinc-800 dark:text-zinc-100">
        {chunk.title}
      </span>
      {chunk.pinned_by_user && (
        <Pin className="size-3 shrink-0 text-amber-500" aria-label="已固定" />
      )}
      {chunk.objective && (
        <span className="hidden max-w-md truncate text-[11px] text-zinc-500 md:inline">
          · {chunk.objective}
        </span>
      )}

      <div className="ml-auto flex items-center gap-1.5">
        {editingNote ? (
          <div className="flex items-center gap-1">
            <input
              type="text"
              autoFocus
              value={summary}
              onChange={(e) => setSummary(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') handleConfirmCheckpoint()
                if (e.key === 'Escape') setEditingNote(false)
              }}
              placeholder="记一句断点备注（可选）"
              className="w-44 rounded border border-violet-300 bg-white px-2 py-0.5 text-[11px] outline-none dark:border-violet-700 dark:bg-zinc-900"
            />
            <button
              type="button"
              disabled={isBusy}
              onClick={handleConfirmCheckpoint}
              className="rounded-full bg-zinc-900 px-2.5 py-0.5 text-[11px] text-white hover:bg-zinc-700 disabled:opacity-40"
            >
              存断点并暂停
            </button>
          </div>
        ) : (
          <button
            type="button"
            disabled={isBusy}
            onClick={() => setEditingNote(true)}
            className="inline-flex items-center gap-1 rounded-full border border-zinc-200 bg-white px-2.5 py-0.5 text-[11px] text-zinc-600 transition-colors hover:bg-zinc-100 disabled:opacity-40 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-300"
          >
            <Bookmark className="size-3" />
            存断点暂停
          </button>
        )}

        <button
          type="button"
          disabled={isBusy}
          onClick={onComplete}
          className="inline-flex items-center gap-1 rounded-full bg-emerald-600 px-2.5 py-0.5 text-[11px] font-medium text-white transition-colors hover:bg-emerald-700 disabled:opacity-40"
        >
          {isBusy ? (
            <Loader2 className="size-3 animate-spin" />
          ) : (
            <Check className="size-3" />
          )}
          完成此步
        </button>
      </div>
    </div>
  )
}
