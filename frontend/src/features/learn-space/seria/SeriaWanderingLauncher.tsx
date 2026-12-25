/**
 * Seria Wandering Mode launcher & sequence controller (P1).
 *
 * Renders inside Focus/Wandering Mode when no document is currently open (and
 * can be embedded anywhere in Learn Space):
 * - Initialization controls (blank Meta Chunk vs goal-driven onboarding init)
 * - Resume hero card when a Chunk is `active` or `paused` with a Checkpoint
 * - Top-3 Ready Frontier launch cards
 * - Full single-track sequence queue with HTML5 drag-and-drop + keyboard
 *   reordering, user Pin locking, skip/complete actions, and Rolling Horizon
 *   milestone expansion.
 */

import { useState } from 'react'
import {
  ArrowDown,
  ArrowUp,
  CheckCircle2,
  GripVertical,
  Loader2,
  Pin,
  PinOff,
  Play,
  RotateCcw,
  Sparkles,
} from 'lucide-react'

import { cn } from '@/lib/utils'
import { SeriaProposalInbox } from './SeriaProposalInbox'
import {
  CHUNK_KIND_LABELS,
  CHUNK_STATUS_LABELS,
  TRACK_KIND_LABELS,
  computeStepReorderIds,
  computeTrackReorderIds,
  findResumableChunk,
  isMetaOnlySnapshot,
  isTerminalStatus,
} from './seriaOps'
import type { SeriaChunk, SeriaInitInput, SeriaSnapshot } from './types'

export interface SeriaWanderingLauncherProps {
  snapshot: SeriaSnapshot | undefined
  isLoading?: boolean
  isBusy?: boolean
  errorText?: string | null
  onInit: (input: SeriaInitInput) => void
  onActivateChunk: (chunk: SeriaChunk) => void
  onCompleteChunk: (chunk: SeriaChunk) => void
  onTogglePin: (chunk: SeriaChunk) => void
  onReorderTrack: (trackId: string, orderedIds: string[]) => void
  onExpandMilestone: (milestoneId?: string) => void
  onResolveProposal?: (
    proposalId: string,
    decision: 'accept' | 'reject',
    note?: string
  ) => void
}

export function SeriaWanderingLauncher({
  snapshot,
  isLoading = false,
  isBusy = false,
  errorText,
  onInit,
  onActivateChunk,
  onCompleteChunk,
  onTogglePin,
  onReorderTrack,
  onExpandMilestone,
  onResolveProposal,
}: SeriaWanderingLauncherProps) {
  const [goalInput, setGoalInput] = useState('')
  const [startingPoint, setStartingPoint] = useState('')
  const [selectedTrackId, setSelectedTrackId] = useState<string>('all')
  const [draggedId, setDraggedId] = useState<string | null>(null)
  const [dragOverId, setDragOverId] = useState<string | null>(null)

  if (isLoading) {
    return (
      <div className="flex items-center justify-center gap-2 py-8 text-xs text-zinc-400">
        <Loader2 className="size-4 animate-spin" />
        正在加载学习序列…
      </div>
    )
  }

  const isUninit = !snapshot || (snapshot.revision === 0 && snapshot.chunks.length === 0)
  const isMetaOnly = isMetaOnlySnapshot(snapshot)
  const resumable = findResumableChunk(snapshot)
  const chunkById = new Map((snapshot?.chunks ?? []).map((c) => [c.id, c]))
  const needsExpansion = (snapshot?.horizonStatus ?? []).find((h) => h.needs_expansion)

  const handleGoalInit = (event: React.FormEvent) => {
    event.preventDefault()
    const goal = goalInput.trim()
    if (!goal || isBusy) return
    onInit({
      mode: 'onboarding',
      goalSummary: goal,
      startingPoint: startingPoint.trim() || null,
    })
  }

  const activeTracks = (snapshot?.tracks ?? []).filter((t) => t.status === 'active')
  const trackById = new Map((snapshot?.tracks ?? []).map((t) => [t.id, t]))
  const showTrackFilter = activeTracks.length >= 2

  const leafChunks = (snapshot?.chunks ?? [])
    .filter((c) => !c.is_composite)
    .filter((c) => selectedTrackId === 'all' || c.track_id === selectedTrackId)
    .sort((a, b) =>
      a.order_key !== b.order_key ? a.order_key - b.order_key : a.id.localeCompare(b.id)
    )

  return (
    <div className="mx-auto w-full max-w-xl space-y-5 text-left" data-seria-launcher>
      {errorText && (
        <p
          role="alert"
          className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-200"
        >
          {errorText}
        </p>
      )}

      {/* 0. L2 Pending Proposal Inbox (human-in-the-loop governance) */}
      {snapshot && onResolveProposal && snapshot.pendingProposals.length > 0 && (
        <SeriaProposalInbox
          proposals={snapshot.pendingProposals}
          isBusy={isBusy}
          onResolve={onResolveProposal}
        />
      )}

      {/* 1. Resume hero when a Chunk is active or paused with checkpoint */}
      {resumable && !isMetaOnly && (
        <section
          data-seria-resume-card
          className="rounded-xl border border-violet-200 bg-violet-50/60 p-4 dark:border-violet-900 dark:bg-violet-950/30"
        >
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <p className="text-[11px] font-medium text-violet-700 dark:text-violet-300">
                {resumable.status === 'paused' ? '上次停在这里 · 可直接续接' : '正在进行的单元'}
              </p>
              <h3 className="mt-1 truncate text-sm font-medium text-zinc-900 dark:text-zinc-100">
                {resumable.title}
              </h3>
              {resumable.checkpoint?.summary && (
                <p className="mt-1 text-xs text-zinc-600 dark:text-zinc-300">
                  断点记录：{resumable.checkpoint.summary}
                </p>
              )}
            </div>
            <button
              type="button"
              disabled={isBusy}
              onClick={() => onActivateChunk(resumable)}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-full bg-zinc-900 px-3.5 py-1.5 text-xs font-medium text-white transition-colors hover:bg-zinc-700 disabled:opacity-50 dark:bg-zinc-100 dark:text-zinc-900"
            >
              <RotateCcw className="size-3.5" />
              继续学习
            </button>
          </div>
        </section>
      )}

      {/* 2. Initialization / Meta-empty upgrade card */}
      {(isUninit || isMetaOnly) && (
        <section
          data-seria-init-panel
          className="rounded-xl border border-zinc-200 bg-zinc-50/70 p-4 dark:border-zinc-800 dark:bg-zinc-900/40"
        >
          <div className="flex items-center gap-2 text-xs font-medium text-zinc-700 dark:text-zinc-200">
            <Sparkles className="size-3.5 text-violet-500" />
            {isMetaOnly
              ? '当前为空白探索起点 · 设定目标即可生成 Seria 序列'
              : '初始化本空间的学习序列（Seria）'}
          </div>
          <form onSubmit={handleGoalInit} className="mt-3 space-y-2.5">
            <input
              type="text"
              value={goalInput}
              onChange={(e) => setGoalInput(e.target.value)}
              placeholder="你想在这个空间达成什么目标？（如：一个月内微积分不定积分考到 95+）"
              className="w-full rounded-lg border border-zinc-200 bg-white px-3 py-2 text-xs text-zinc-900 outline-none focus:border-violet-400 dark:border-zinc-700 dark:bg-zinc-950 dark:text-zinc-100"
            />
            <input
              type="text"
              value={startingPoint}
              onChange={(e) => setStartingPoint(e.target.value)}
              placeholder="已有基础 / 起点（可选，如：学过求导但换元法不熟）"
              className="w-full rounded-lg border border-zinc-200 bg-white px-3 py-2 text-xs text-zinc-900 outline-none focus:border-violet-400 dark:border-zinc-700 dark:bg-zinc-950 dark:text-zinc-100"
            />
            <div className="flex flex-wrap items-center gap-2 pt-1">
              <button
                type="submit"
                disabled={isBusy || !goalInput.trim()}
                className="inline-flex items-center gap-1.5 rounded-full bg-zinc-900 px-3.5 py-1.5 text-xs font-medium text-white transition-colors hover:bg-zinc-700 disabled:opacity-40 dark:bg-zinc-100 dark:text-zinc-900"
              >
                {isBusy && <Loader2 className="size-3.5 animate-spin" />}
                生成学习序列
              </button>
              {isUninit && (
                <button
                  type="button"
                  disabled={isBusy}
                  onClick={() => onInit({ mode: 'blank' })}
                  className="rounded-full border border-zinc-200 bg-white px-3 py-1.5 text-xs text-zinc-600 transition-colors hover:bg-zinc-100 disabled:opacity-40 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-300"
                >
                  先自由探索（空白起手）
                </button>
              )}
            </div>
          </form>
        </section>
      )}

      {/* 3. Ready Frontier launch cards */}
      {snapshot && snapshot.readyFrontier.length > 0 && (
        <section>
          <div className="mb-2 flex items-center justify-between">
            <h3 className="text-[11px] font-medium tracking-wide text-zinc-400">
              推荐入口 · Ready Frontier
            </h3>
            <span className="text-[11px] text-zinc-400">rev {snapshot.revision}</span>
          </div>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {snapshot.readyFrontier.map((item) => {
              const full = chunkById.get(item.chunk_id)
              if (!full) return null
              return (
                <button
                  key={item.chunk_id}
                  type="button"
                  disabled={isBusy}
                  data-seria-frontier-card={item.chunk_id}
                  onClick={() => onActivateChunk(full)}
                  className="group flex flex-col items-start rounded-xl border border-zinc-200 bg-white p-3 text-left transition-colors hover:border-violet-300 hover:bg-violet-50/30 disabled:opacity-50 dark:border-zinc-800 dark:bg-zinc-950 dark:hover:border-violet-800"
                >
                  <div className="flex w-full items-center justify-between gap-2">
                    <div className="flex items-center gap-1">
                      <span className="rounded bg-zinc-100 px-1.5 py-0.5 text-[10px] text-zinc-600 dark:bg-zinc-800 dark:text-zinc-300">
                        {CHUNK_KIND_LABELS[item.chunk_kind] ?? item.chunk_kind}
                      </span>
                      {showTrackFilter && (
                        <span className="rounded bg-violet-50 px-1.5 py-0.5 text-[10px] text-violet-700 dark:bg-violet-950 dark:text-violet-300">
                          {TRACK_KIND_LABELS[item.track_kind] ?? item.track_kind}
                        </span>
                      )}
                    </div>
                    <span className="inline-flex items-center gap-1 text-[11px] text-violet-600 opacity-80 group-hover:opacity-100">
                      <Play className="size-3" />
                      {item.status === 'paused' ? '续学' : '进入'}
                    </span>
                  </div>
                  <p className="mt-2 line-clamp-1 text-xs font-medium text-zinc-900 dark:text-zinc-100">
                    {item.title}
                  </p>
                  {item.objective && (
                    <p className="mt-0.5 line-clamp-2 text-[11px] text-zinc-500">
                      {item.objective}
                    </p>
                  )}
                </button>
              )
            })}
          </div>
        </section>
      )}

      {/* 4. Full sequence queue with drag-and-drop reorder, Pin lock, and Horizon expand */}
      {leafChunks.length > 0 && !isMetaOnly && (
        <section>
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-[11px] font-medium tracking-wide text-zinc-400">
              学习序列 · 可拖拽调序与固定
            </h3>
            {needsExpansion && (
              <button
                type="button"
                disabled={isBusy}
                onClick={() =>
                  onExpandMilestone(needsExpansion.unexpanded_milestone_ids[0])
                }
                className="inline-flex items-center gap-1 rounded-full border border-violet-200 bg-violet-50 px-2.5 py-0.5 text-[11px] font-medium text-violet-700 hover:bg-violet-100 disabled:opacity-50 dark:border-violet-800 dark:bg-violet-950 dark:text-violet-300"
              >
                <Sparkles className="size-3" />
                展开下一阶段
              </button>
            )}
          </div>

          {showTrackFilter && (
            <div
              className="mb-2 flex flex-wrap items-center gap-1.5"
              data-seria-track-filter
            >
              <button
                type="button"
                onClick={() => setSelectedTrackId('all')}
                className={cn(
                  'rounded-full px-2.5 py-0.5 text-[11px] transition-colors',
                  selectedTrackId === 'all'
                    ? 'bg-zinc-900 text-white dark:bg-zinc-100 dark:text-zinc-900'
                    : 'bg-zinc-100 text-zinc-600 hover:bg-zinc-200 dark:bg-zinc-800 dark:text-zinc-300'
                )}
              >
                全部轨道 ({activeTracks.length})
              </button>
              {activeTracks.map((track) => (
                <button
                  key={track.id}
                  type="button"
                  onClick={() => setSelectedTrackId(track.id)}
                  className={cn(
                    'rounded-full px-2.5 py-0.5 text-[11px] transition-colors',
                    selectedTrackId === track.id
                      ? 'bg-zinc-900 text-white dark:bg-zinc-100 dark:text-zinc-900'
                      : 'bg-zinc-100 text-zinc-600 hover:bg-zinc-200 dark:bg-zinc-800 dark:text-zinc-300'
                  )}
                >
                  {TRACK_KIND_LABELS[track.kind] ?? track.kind} · {track.title}
                </button>
              ))}
            </div>
          )}

          <ul className="space-y-1.5" data-seria-queue>
            {leafChunks.map((chunk) => {
              const terminal = isTerminalStatus(chunk.status)
              const canMoveUp =
                !terminal &&
                computeStepReorderIds(snapshot!.chunks, chunk.track_id, chunk.id, -1) !== null
              const canMoveDown =
                !terminal &&
                computeStepReorderIds(snapshot!.chunks, chunk.track_id, chunk.id, 1) !== null

              return (
                <li
                  key={chunk.id}
                  draggable={!terminal && !isBusy}
                  data-seria-chunk={chunk.id}
                  onDragStart={() => setDraggedId(chunk.id)}
                  onDragEnd={() => {
                    setDraggedId(null)
                    setDragOverId(null)
                  }}
                  onDragOver={(e) => {
                    if (terminal || !draggedId || draggedId === chunk.id) return
                    e.preventDefault()
                    setDragOverId(chunk.id)
                  }}
                  onDrop={(e) => {
                    e.preventDefault()
                    setDragOverId(null)
                    if (!draggedId || !snapshot) return
                    const ordered = computeTrackReorderIds(
                      snapshot.chunks,
                      chunk.track_id,
                      draggedId,
                      chunk.id
                    )
                    setDraggedId(null)
                    if (ordered) onReorderTrack(chunk.track_id, ordered)
                  }}
                  className={cn(
                    'flex items-center gap-2 rounded-lg border px-2.5 py-2 text-xs transition-colors',
                    terminal
                      ? 'border-zinc-100 bg-zinc-50/60 text-zinc-400 dark:border-zinc-900 dark:bg-zinc-900/30'
                      : 'border-zinc-200 bg-white text-zinc-800 dark:border-zinc-800 dark:bg-zinc-950 dark:text-zinc-200',
                    dragOverId === chunk.id && 'border-violet-400 ring-1 ring-violet-300'
                  )}
                >
                  <span
                    className={cn(
                      'shrink-0',
                      terminal
                        ? 'text-zinc-300'
                        : 'cursor-grab text-zinc-400 hover:text-zinc-600'
                    )}
                    title={terminal ? '历史终态不可调序' : '拖拽调整顺序'}
                  >
                    {terminal ? (
                      <CheckCircle2 className="size-3.5 text-emerald-500" />
                    ) : (
                      <GripVertical className="size-3.5" />
                    )}
                  </span>

                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1.5">
                      <span
                        className={cn(
                          'truncate font-medium',
                          terminal && 'line-through decoration-zinc-300'
                        )}
                      >
                        {chunk.title}
                      </span>
                      {showTrackFilter && trackById.get(chunk.track_id) && (
                        <span className="shrink-0 rounded bg-sky-50 px-1.5 py-0.5 text-[10px] text-sky-700 dark:bg-sky-950 dark:text-sky-300">
                          {TRACK_KIND_LABELS[trackById.get(chunk.track_id)!.kind] ??
                            trackById.get(chunk.track_id)!.kind}
                        </span>
                      )}
                      <span className="shrink-0 rounded bg-zinc-100 px-1.5 py-0.5 text-[10px] text-zinc-500 dark:bg-zinc-800 dark:text-zinc-400">
                        {CHUNK_STATUS_LABELS[chunk.status]}
                      </span>
                      {chunk.pinned_by_user && (
                        <span
                          className="shrink-0 rounded bg-amber-50 px-1.5 py-0.5 text-[10px] text-amber-700 dark:bg-amber-950 dark:text-amber-300"
                          title="用户已固定：Agent 不得未经确认移走或跳过"
                        >
                          已固定
                        </span>
                      )}
                    </div>
                  </div>

                  {!terminal && (
                    <div className="flex shrink-0 items-center gap-1">
                      <button
                        type="button"
                        disabled={isBusy || !canMoveUp}
                        aria-label={`上移 ${chunk.title}`}
                        onClick={() => {
                          const ordered = computeStepReorderIds(
                            snapshot!.chunks,
                            chunk.track_id,
                            chunk.id,
                            -1
                          )
                          if (ordered) onReorderTrack(chunk.track_id, ordered)
                        }}
                        className="rounded p-1 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700 disabled:opacity-30 dark:hover:bg-zinc-800"
                      >
                        <ArrowUp className="size-3" />
                      </button>
                      <button
                        type="button"
                        disabled={isBusy || !canMoveDown}
                        aria-label={`下移 ${chunk.title}`}
                        onClick={() => {
                          const ordered = computeStepReorderIds(
                            snapshot!.chunks,
                            chunk.track_id,
                            chunk.id,
                            1
                          )
                          if (ordered) onReorderTrack(chunk.track_id, ordered)
                        }}
                        className="rounded p-1 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-700 disabled:opacity-30 dark:hover:bg-zinc-800"
                      >
                        <ArrowDown className="size-3" />
                      </button>
                      <button
                        type="button"
                        disabled={isBusy}
                        aria-label={chunk.pinned_by_user ? `取消固定 ${chunk.title}` : `固定 ${chunk.title}`}
                        onClick={() => onTogglePin(chunk)}
                        className={cn(
                          'rounded p-1 transition-colors hover:bg-zinc-100 dark:hover:bg-zinc-800',
                          chunk.pinned_by_user
                            ? 'text-amber-600'
                            : 'text-zinc-400 hover:text-zinc-700'
                        )}
                      >
                        {chunk.pinned_by_user ? (
                          <PinOff className="size-3.5" />
                        ) : (
                          <Pin className="size-3.5" />
                        )}
                      </button>
                      {chunk.status === 'active' && (
                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() => onCompleteChunk(chunk)}
                          className="rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700 hover:bg-emerald-100 disabled:opacity-40"
                        >
                          完成
                        </button>
                      )}
                    </div>
                  )}
                </li>
              )
            })}
          </ul>
        </section>
      )}
    </div>
  )
}
