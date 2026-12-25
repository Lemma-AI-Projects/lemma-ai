/**
 * Grid Mode 3-Orientation Seria Panel (P3).
 *
 * Follows `Grid Mode 设计方案.md` principles:
 * 1. Never turns Grid into a passive stats dashboard — every module carries
 *    context and a direct learning action.
 * 2. Learner retains agency — offline replan / Agent proposals surface via
 *    `SeriaProposalInbox` without modal interruption; track creation is
 *    user-initiated and respects the V11 3-active-track guardrail.
 * 3. Goal, Exploration, and Reflection are three distinct organizational and
 *    action modes, not merely colored tabs.
 */

import { useState } from 'react'
import {
  ChevronDown,
  ChevronRight,
  Compass,
  Flag,
  History,
  Loader2,
  Play,
  Plus,
  Sparkles,
} from 'lucide-react'

import { cn } from '@/lib/utils'
import { SeriaProposalInbox } from './SeriaProposalInbox'
import { CHUNK_KIND_LABELS, CHUNK_STATUS_LABELS, MAX_ACTIVE_TRACKS } from './seriaOps'
import type {
  SeriaCreateTrackInput,
  SeriaGridOrientation,
  SeriaGridProjection,
  SeriaProposal,
} from './types'

export interface SeriaGridOrientationPanelProps {
  projection: SeriaGridProjection | undefined
  pendingProposals?: SeriaProposal[]
  initialOrientation?: SeriaGridOrientation
  isLoading?: boolean
  isBusy?: boolean
  errorText?: string | null
  onOpenFocus?: (chunkId?: string) => void
  onExpandMilestone?: (milestoneId?: string) => void
  onCreateTrack?: (input: SeriaCreateTrackInput) => void
  onResolveProposal?: (
    proposalId: string,
    decision: 'accept' | 'reject',
    note?: string
  ) => void
}

const ORIENTATION_META: Record<
  SeriaGridOrientation,
  { label: string; subtitle: string; icon: typeof Flag }
> = {
  goal: {
    label: 'Goal · 目标推进',
    subtitle: '围绕主目标的近端行动与里程碑骨架',
    icon: Flag,
  },
  exploration: {
    label: 'Exploration · 自由探索',
    subtitle: '支线探索轨道与好奇心延伸入口',
    icon: Compass,
  },
  reflection: {
    label: 'Reflection · 复习与复盘',
    subtitle: '巩固薄弱项、回看已解决补救并审批变更提案',
    icon: History,
  },
}

export function SeriaGridOrientationPanel({
  projection,
  pendingProposals = [],
  initialOrientation = 'goal',
  isLoading = false,
  isBusy = false,
  errorText,
  onOpenFocus,
  onExpandMilestone,
  onCreateTrack,
  onResolveProposal,
}: SeriaGridOrientationPanelProps) {
  const [orientation, setOrientation] = useState<SeriaGridOrientation>(initialOrientation)
  const [collapsed, setCollapsed] = useState(false)
  const [newTrackTitle, setNewTrackTitle] = useState('')

  if (isLoading) {
    return (
      <section
        data-seria-grid-panel
        className="mb-6 rounded-2xl border border-zinc-200 bg-zinc-50/50 px-4 py-3 text-xs text-zinc-400 dark:border-zinc-800 dark:bg-zinc-900/30"
      >
        <span className="inline-flex items-center gap-2">
          <Loader2 className="size-3.5 animate-spin" />
          正在加载学习序列视角…
        </span>
      </section>
    )
  }

  if (!projection) return null

  const activeTracks = projection.tracks.filter((t) => t.status === 'active')
  const trackCapReached = activeTracks.length >= MAX_ACTIVE_TRACKS
  const goalData = projection.orientations.goal
  const explorationData = projection.orientations.exploration
  const reflectionData = projection.orientations.reflection
  const needsExpansion = projection.horizonStatus.find((h) => h.needs_expansion)

  const handleSubmitTrack = (
    event: React.FormEvent,
    kind: 'exploration' | 'review'
  ) => {
    event.preventDefault()
    const title = newTrackTitle.trim()
    if (!title || isBusy || trackCapReached || !onCreateTrack) return
    onCreateTrack({ kind, title })
    setNewTrackTitle('')
  }

  return (
    <section
      data-seria-grid-panel
      data-seria-orientation={orientation}
      className="mb-6 rounded-2xl border border-zinc-200 bg-white/90 p-4 shadow-[0_1px_2px_rgb(24_24_27/0.03)] dark:border-zinc-800 dark:bg-zinc-950/70"
    >
      {/* Header row with orientation switcher */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setCollapsed((v) => !v)}
            aria-expanded={!collapsed}
            className="inline-flex items-center gap-1 text-xs font-medium text-zinc-700 hover:text-zinc-950 dark:text-zinc-200"
          >
            {collapsed ? (
              <ChevronRight className="size-3.5 text-zinc-400" />
            ) : (
              <ChevronDown className="size-3.5 text-zinc-400" />
            )}
            Seria 学习编排
          </button>
          <span className="rounded-full bg-zinc-100 px-2 py-0.5 text-[10px] text-zinc-500 dark:bg-zinc-800 dark:text-zinc-400">
            {activeTracks.length}/{MAX_ACTIVE_TRACKS} 活跃轨道 · rev {projection.revision}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-1" role="tablist" aria-label="Grid 导向切换">
          {(['goal', 'exploration', 'reflection'] as SeriaGridOrientation[]).map((key) => {
            const meta = ORIENTATION_META[key]
            const Icon = meta.icon
            const active = orientation === key
            const badge =
              key === 'reflection' && pendingProposals.length > 0
                ? pendingProposals.length
                : null
            return (
              <button
                key={key}
                type="button"
                role="tab"
                aria-selected={active}
                data-seria-orientation-tab={key}
                onClick={() => {
                  setOrientation(key)
                  setCollapsed(false)
                }}
                className={cn(
                  'inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-[11px] font-medium transition-colors',
                  active
                    ? 'bg-zinc-900 text-white dark:bg-zinc-100 dark:text-zinc-900'
                    : 'bg-zinc-100 text-zinc-600 hover:bg-zinc-200 dark:bg-zinc-900 dark:text-zinc-300 dark:hover:bg-zinc-800'
                )}
              >
                <Icon className="size-3" />
                {meta.label}
                {badge !== null && (
                  <span className="rounded-full bg-amber-400 px-1.5 text-[10px] font-semibold text-zinc-950">
                    {badge}
                  </span>
                )}
              </button>
            )
          })}
        </div>
      </div>

      {!collapsed && (
        <div className="mt-3 space-y-3">
          <p className="text-[11px] text-zinc-500">{ORIENTATION_META[orientation].subtitle}</p>

          {errorText && (
            <p
              role="alert"
              className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-1.5 text-xs text-amber-800"
            >
              {errorText}
            </p>
          )}

          {/* Non-intrusive L2 proposals inbox (surfaces offline replan & Agent proposals) */}
          {pendingProposals.length > 0 && onResolveProposal && (
            <SeriaProposalInbox
              proposals={pendingProposals}
              isBusy={isBusy}
              onResolve={onResolveProposal}
            />
          )}

          {/* 1. GOAL ORIENTATION */}
          {orientation === 'goal' && (
            <div className="space-y-3" data-seria-grid-goal>
              {goalData.recommendedNext.length > 0 ? (
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
                  {goalData.recommendedNext.map((item) => (
                    <button
                      key={item.chunk_id}
                      type="button"
                      disabled={isBusy}
                      onClick={() => onOpenFocus?.(item.chunk_id)}
                      className="flex flex-col items-start rounded-xl border border-zinc-200 bg-zinc-50/50 p-3 text-left transition-colors hover:border-violet-300 hover:bg-violet-50/30 dark:border-zinc-800 dark:bg-zinc-900/40"
                    >
                      <div className="flex w-full items-center justify-between gap-2">
                        <span className="rounded bg-white px-1.5 py-0.5 text-[10px] text-zinc-600 shadow-xs dark:bg-zinc-800 dark:text-zinc-300">
                          {CHUNK_KIND_LABELS[item.chunk_kind] ?? item.chunk_kind}
                        </span>
                        <span className="inline-flex items-center gap-1 text-[11px] font-medium text-violet-600">
                          <Play className="size-3" />
                          {item.status === 'paused' ? '续学' : '进入聚焦'}
                        </span>
                      </div>
                      <p className="mt-1.5 line-clamp-1 text-xs font-medium text-zinc-900 dark:text-zinc-100">
                        {item.title}
                      </p>
                      {item.objective && (
                        <p className="mt-0.5 line-clamp-2 text-[11px] text-zinc-500">
                          {item.objective}
                        </p>
                      )}
                    </button>
                  ))}
                </div>
              ) : (
                <div className="flex items-center justify-between rounded-xl border border-dashed border-zinc-200 px-3 py-2.5 text-xs text-zinc-500 dark:border-zinc-800">
                  <span>主目标轨道暂无待开始近端单元，可前往聚焦页设定目标或展开里程碑。</span>
                  {onOpenFocus && (
                    <button
                      type="button"
                      onClick={() => onOpenFocus()}
                      className="shrink-0 rounded-full bg-zinc-900 px-3 py-1 text-[11px] font-medium text-white hover:bg-zinc-700"
                    >
                      打开聚焦页
                    </button>
                  )}
                </div>
              )}

              {/* Rolling Horizon milestones strip */}
              {(goalData.milestones.length > 0 || needsExpansion) && (
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-zinc-100 bg-zinc-50/70 px-3 py-2 dark:border-zinc-800/80 dark:bg-zinc-900/30">
                  <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-zinc-600 dark:text-zinc-300">
                    <span className="font-medium text-zinc-500">阶段里程碑：</span>
                    {goalData.milestones.map((m) => (
                      <span
                        key={m.id}
                        className={cn(
                          'rounded-full border px-2 py-0.5 text-[10.5px]',
                          m.horizonTier === 'near'
                            ? 'border-violet-200 bg-violet-50 text-violet-700 dark:border-violet-800 dark:bg-violet-950/60 dark:text-violet-300'
                            : 'border-zinc-200 bg-white text-zinc-500 dark:border-zinc-700 dark:bg-zinc-900'
                        )}
                      >
                        {m.title} ({m.horizonTier === 'near' ? '近端' : '远期'})
                      </span>
                    ))}
                  </div>
                  {needsExpansion && onExpandMilestone && (
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() =>
                        onExpandMilestone(needsExpansion.unexpanded_milestone_ids[0])
                      }
                      className="inline-flex items-center gap-1 rounded-full border border-violet-200 bg-violet-50 px-2.5 py-0.5 text-[11px] font-medium text-violet-700 hover:bg-violet-100 disabled:opacity-50"
                    >
                      <Sparkles className="size-3" />
                      展开下一阶段
                    </button>
                  )}
                </div>
              )}
            </div>
          )}

          {/* 2. EXPLORATION ORIENTATION */}
          {orientation === 'exploration' && (
            <div className="space-y-3" data-seria-grid-exploration>
              {explorationData.items.length > 0 ? (
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {explorationData.items.map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      disabled={isBusy}
                      onClick={() => onOpenFocus?.(item.id)}
                      className="flex flex-col items-start rounded-xl border border-zinc-200 bg-white p-3 text-left transition-colors hover:border-sky-300 hover:bg-sky-50/30 dark:border-zinc-800 dark:bg-zinc-900/40"
                    >
                      <div className="flex w-full items-center justify-between gap-2">
                        <span className="rounded bg-sky-50 px-1.5 py-0.5 text-[10px] text-sky-700 dark:bg-sky-950 dark:text-sky-300">
                          {CHUNK_STATUS_LABELS[item.status] ?? item.status}
                        </span>
                        <span className="text-[11px] text-sky-600">进入探索</span>
                      </div>
                      <p className="mt-1.5 line-clamp-1 text-xs font-medium text-zinc-900 dark:text-zinc-100">
                        {item.title}
                      </p>
                      {item.objective && (
                        <p className="mt-0.5 line-clamp-2 text-[11px] text-zinc-500">
                          {item.objective}
                        </p>
                      )}
                    </button>
                  ))}
                </div>
              ) : (
                <p className="rounded-xl border border-dashed border-zinc-200 px-3 py-2.5 text-xs text-zinc-500 dark:border-zinc-800">
                  还没有独立的探索轨道或分支。想到延伸问题时，可以随时新建一条探索轨而不打乱主目标。
                </p>
              )}

              {onCreateTrack && (
                <form
                  onSubmit={(e) => handleSubmitTrack(e, 'exploration')}
                  className="flex flex-wrap items-center gap-2"
                >
                  <input
                    type="text"
                    value={newTrackTitle}
                    disabled={isBusy || trackCapReached}
                    onChange={(e) => setNewTrackTitle(e.target.value)}
                    placeholder={
                      trackCapReached
                        ? `已达 ${MAX_ACTIVE_TRACKS} 条活跃轨道上限，归档旧轨道后再新建`
                        : '新建探索轨道主题（如：黎曼和的几何直觉）'
                    }
                    className="min-w-[220px] flex-1 rounded-lg border border-zinc-200 bg-white px-3 py-1.5 text-xs text-zinc-900 outline-none focus:border-sky-400 disabled:bg-zinc-50 disabled:text-zinc-400 dark:border-zinc-700 dark:bg-zinc-950 dark:text-zinc-100"
                  />
                  <button
                    type="submit"
                    disabled={isBusy || trackCapReached || !newTrackTitle.trim()}
                    data-seria-create-track="exploration"
                    className="inline-flex items-center gap-1 rounded-full bg-zinc-900 px-3 py-1.5 text-[11px] font-medium text-white hover:bg-zinc-700 disabled:opacity-40 dark:bg-zinc-100 dark:text-zinc-900"
                  >
                    <Plus className="size-3" />
                    新建探索轨
                  </button>
                </form>
              )}
            </div>
          )}

          {/* 3. REFLECTION ORIENTATION */}
          {orientation === 'reflection' && (
            <div className="space-y-3" data-seria-grid-reflection>
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-zinc-600 dark:text-zinc-300">
                <span>
                  已完成 {reflectionData.completedCount} 个单元 · 已完成补救绕路{' '}
                  {reflectionData.resolvedDetours.length} 次
                </span>
                {onCreateTrack && (
                  <button
                    type="button"
                    disabled={isBusy || trackCapReached}
                    data-seria-create-track="review"
                    onClick={() =>
                      onCreateTrack({ kind: 'review', title: '薄弱项巩固复习轨' })
                    }
                    className="inline-flex items-center gap-1 rounded-full border border-zinc-200 bg-white px-2.5 py-1 text-[11px] text-zinc-700 hover:bg-zinc-100 disabled:opacity-40 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-200"
                  >
                    <Plus className="size-3" />
                    {trackCapReached ? '已达 3 轨上限' : '开启复习轨'}
                  </button>
                )}
              </div>

              {reflectionData.resolvedDetours.length > 0 && (
                <div className="space-y-1.5">
                  <p className="text-[11px] font-medium text-zinc-500">已攻克的补救节点</p>
                  <div className="flex flex-wrap gap-1.5">
                    {reflectionData.resolvedDetours.map((d) => (
                      <button
                        key={d.id}
                        type="button"
                        onClick={() => onOpenFocus?.(d.id)}
                        className="rounded-lg border border-emerald-200 bg-emerald-50/70 px-2.5 py-1 text-[11px] text-emerald-800 hover:bg-emerald-100 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300"
                      >
                        {d.title}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {reflectionData.items.length > 0 ? (
                <ul className="space-y-1.5">
                  {reflectionData.items.slice(0, 6).map((item) => (
                    <li
                      key={item.id}
                      className="flex items-center justify-between gap-2 rounded-lg border border-zinc-100 bg-zinc-50/60 px-3 py-1.5 text-xs dark:border-zinc-800 dark:bg-zinc-900/40"
                    >
                      <span className="truncate text-zinc-800 dark:text-zinc-200">
                        {item.title}
                      </span>
                      <div className="flex shrink-0 items-center gap-2">
                        <span className="text-[10.5px] text-zinc-400">
                          {CHUNK_STATUS_LABELS[item.status] ?? item.status}
                        </span>
                        {onOpenFocus && (
                          <button
                            type="button"
                            onClick={() => onOpenFocus(item.id)}
                            className="text-[11px] text-violet-600 hover:underline"
                          >
                            回看
                          </button>
                        )}
                      </div>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="rounded-xl border border-dashed border-zinc-200 px-3 py-2.5 text-xs text-zinc-500 dark:border-zinc-800">
                  完成首个学习单元或触发复习轨道后，这里会沉淀可回看的巩固与复盘入口。
                </p>
              )}
            </div>
          )}
        </div>
      )}
    </section>
  )
}
