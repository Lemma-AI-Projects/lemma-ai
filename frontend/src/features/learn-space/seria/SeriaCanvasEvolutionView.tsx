/**
 * Canvas / Trajectory Seria Evolution View (P3).
 *
 * Read-only, pure-props visualization of `GET /seria/projections?mode=canvas`:
 * renders immutable completed/skipped/archived history and the active frontier
 * grouped by track (`primary_goal` / `exploration` / `review`), with explicit
 * prerequisite links and Detour bypass / rebound annotations.
 */

import { ArrowRight, CheckCircle2, CornerDownRight, GitBranch, Loader2 } from 'lucide-react'

import { cn } from '@/lib/utils'
import { CHUNK_STATUS_LABELS, TRACK_KIND_LABELS } from './seriaOps'
import type { SeriaCanvasProjection, SeriaTrackKind } from './types'

export interface SeriaCanvasEvolutionViewProps {
  projection: SeriaCanvasProjection | undefined
  isPending?: boolean
  isError?: boolean
  onInspectChunk?: (chunkId: string) => void
}

const TRACK_ACCENT: Record<SeriaTrackKind, string> = {
  primary_goal: 'border-violet-200 bg-violet-50/40 text-violet-800 dark:border-violet-900 dark:bg-violet-950/30 dark:text-violet-200',
  exploration: 'border-sky-200 bg-sky-50/40 text-sky-800 dark:border-sky-900 dark:bg-sky-950/30 dark:text-sky-200',
  review: 'border-amber-200 bg-amber-50/40 text-amber-800 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200',
}

export function SeriaCanvasEvolutionView({
  projection,
  isPending = false,
  isError = false,
  onInspectChunk,
}: SeriaCanvasEvolutionViewProps) {
  if (isPending) {
    return (
      <div className="flex items-center gap-2 py-12 text-xs text-zinc-400">
        <Loader2 className="size-4 animate-spin" />
        正在读取 Seria 序列演进链…
      </div>
    )
  }

  if (isError) {
    return (
      <p className="py-12 text-xs text-zinc-500">
        暂时读不到该空间的 Seria 演进投影，请稍后刷新重试。
      </p>
    )
  }

  if (!projection || projection.nodes.length === 0) {
    return (
      <div
        data-seria-canvas-empty
        className="mt-6 rounded-xl border border-dashed border-zinc-200 px-5 py-8 text-center text-xs text-zinc-500 dark:border-zinc-800"
      >
        当前还没有已开始或已完成的 Seria 演进节点。完成第一个学习单元后，这里会沉淀不可变的认知演进链。
      </div>
    )
  }

  const nodeTitleById = new Map(projection.nodes.map((n) => [n.id, n.title]))
  const prereqsByAfter = new Map<string, string[]>()
  for (const edge of projection.edges) {
    const list = prereqsByAfter.get(edge.afterId) ?? []
    list.push(edge.beforeId)
    prereqsByAfter.set(edge.afterId, list)
  }

  // Group nodes by track while preserving track ordering from projection.tracks.
  const tracks =
    projection.tracks.length > 0
      ? projection.tracks
      : [
          {
            id: 'default',
            kind: 'primary_goal' as SeriaTrackKind,
            title: '主学习轨道',
            status: 'active' as const,
            priority: 'normal' as const,
            completedCount: 0,
            totalLeafCount: projection.nodes.length,
            remainingNearCount: 0,
            unexpandedMilestoneCount: 0,
            needsExpansion: false,
          },
        ]

  return (
    <div className="mt-6 space-y-6" data-seria-canvas-evolution>
      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-zinc-500">
        <span>
          共 {projection.nodes.length} 个演进节点 · {projection.edges.length} 条依赖边 ·{' '}
          {projection.detourLinks.length} 次补救绕路
        </span>
        <span className="font-mono text-zinc-400">rev {projection.revision}</span>
      </div>

      {tracks.map((track) => {
        const trackNodes = projection.nodes.filter((n) => n.trackId === track.id)
        if (trackNodes.length === 0) return null
        return (
          <section
            key={track.id}
            data-seria-canvas-track={track.id}
            className="rounded-2xl border border-zinc-200 bg-white p-4 dark:border-zinc-800 dark:bg-zinc-950"
          >
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span
                  className={cn(
                    'rounded-full border px-2.5 py-0.5 text-[10.5px] font-medium',
                    TRACK_ACCENT[track.kind]
                  )}
                >
                  {TRACK_KIND_LABELS[track.kind] ?? track.kind}
                </span>
                <h2 className="text-sm font-medium text-zinc-900 dark:text-zinc-100">
                  {track.title}
                </h2>
              </div>
              <span className="text-[11px] text-zinc-400">
                已完成 {track.completedCount}/{track.totalLeafCount}
              </span>
            </div>

            <ol className="space-y-2.5">
              {trackNodes.map((node) => {
                const prereqs = prereqsByAfter.get(node.id) ?? []
                const isCompleted = node.status === 'completed' || node.status === 'archived'
                const isActive = node.status === 'active' || node.status === 'detoured'
                return (
                  <li
                    key={node.id}
                    data-seria-canvas-node={node.id}
                    className={cn(
                      'rounded-xl border px-3.5 py-2.5 transition-colors',
                      node.isDetour && 'ml-6 border-dashed border-amber-300 bg-amber-50/40 dark:border-amber-800 dark:bg-amber-950/20',
                      !node.isDetour && isActive && 'border-violet-300 bg-violet-50/30 dark:border-violet-800 dark:bg-violet-950/20',
                      !node.isDetour && !isActive && 'border-zinc-200 bg-zinc-50/40 dark:border-zinc-800 dark:bg-zinc-900/30'
                    )}
                  >
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0 space-y-1">
                        <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                          {node.isDetour ? (
                            <CornerDownRight className="size-3.5 text-amber-600" />
                          ) : isCompleted ? (
                            <CheckCircle2 className="size-3.5 text-emerald-500" />
                          ) : (
                            <GitBranch className="size-3.5 text-violet-500" />
                          )}
                          <span className="font-medium text-zinc-900 dark:text-zinc-100">
                            {node.title}
                          </span>
                          <span className="rounded bg-zinc-100 px-1.5 py-0.5 text-[10px] text-zinc-500 dark:bg-zinc-800 dark:text-zinc-400">
                            {CHUNK_STATUS_LABELS[node.status] ?? node.status}
                          </span>
                          <span className="font-mono text-[10px] text-zinc-400">
                            rev {node.updatedRevision}
                          </span>
                        </div>

                        {node.objective && (
                          <p className="text-[11.5px] text-zinc-600 dark:text-zinc-400">
                            {node.objective}
                          </p>
                        )}

                        {node.detourOf && (
                          <p className="text-[10.5px] text-amber-700 dark:text-amber-300">
                            补救支线 · 完成后回弹至「{nodeTitleById.get(node.detourOf) ?? node.detourOf}」
                          </p>
                        )}

                        {prereqs.length > 0 && (
                          <p className="flex flex-wrap items-center gap-1 text-[10.5px] text-zinc-400">
                            <span>先修依赖：</span>
                            {prereqs.map((pid) => (
                              <span
                                key={pid}
                                className="rounded bg-zinc-100 px-1.5 py-0.5 text-zinc-500 dark:bg-zinc-800 dark:text-zinc-400"
                              >
                                {nodeTitleById.get(pid) ?? pid}
                              </span>
                            ))}
                          </p>
                        )}
                      </div>

                      {onInspectChunk && (
                        <button
                          type="button"
                          onClick={() => onInspectChunk(node.id)}
                          className="inline-flex shrink-0 items-center gap-1 rounded-full border border-zinc-200 bg-white px-2.5 py-1 text-[11px] text-zinc-600 hover:bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-300"
                        >
                          查看
                          <ArrowRight className="size-3" />
                        </button>
                      )}
                    </div>
                  </li>
                )
              })}
            </ol>
          </section>
        )
      })}
    </div>
  )
}
