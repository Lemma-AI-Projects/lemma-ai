/**
 * L2 Human-in-the-Loop Proposal Inbox for Seria (`seria_proposals`).
 *
 * Renders nothing when `proposals` is empty. Every high-impact Seria mutation
 * (skipping a mastered chunk, touching a `pinned_by_user` chunk, exceeding
 * near-horizon churn cap, or proposing a review insert while idle) lands here
 * for explicit learner acceptance or rejection with an optional note.
 */

import { useState } from 'react'
import { Check, Inbox, Loader2, X } from 'lucide-react'

import type { SeriaProposal } from './types'

const PATCH_OP_LABELS: Record<string, string> = {
  transition_status: '状态变更 / 跳过',
  reorder_chunks: '调整顺序',
  update_chunk_meta: '更新单元信息',
  append_chunks: '新增单元',
  insert_after: '插入单元',
  create_track: '新建轨道',
  push_detour: '插入补救单元',
}

function summarizePatches(patches: Record<string, unknown>[]): string {
  if (patches.length === 0) return '无具体变更'
  const ops = Array.from(
    new Set(
      patches.map((p) => {
        const op = typeof p.op === 'string' ? p.op : 'patch'
        return PATCH_OP_LABELS[op] ?? op
      })
    )
  )
  return `${ops.join(' · ')}（共 ${patches.length} 项操作）`
}

export interface SeriaProposalInboxProps {
  proposals: readonly SeriaProposal[]
  isBusy?: boolean
  onResolve: (
    proposalId: string,
    decision: 'accept' | 'reject',
    note?: string
  ) => void
}

export function SeriaProposalInbox({
  proposals,
  isBusy = false,
  onResolve,
}: SeriaProposalInboxProps) {
  const [rejectingId, setRejectingId] = useState<string | null>(null)
  const [note, setNote] = useState('')

  const pending = proposals.filter((p) => p.status === 'pending')
  if (pending.length === 0) return null

  return (
    <section
      data-seria-proposal-inbox
      className="rounded-xl border border-amber-200 bg-amber-50/50 p-3.5 dark:border-amber-900/70 dark:bg-amber-950/20"
    >
      <div className="mb-2.5 flex items-center gap-1.5 text-xs font-medium text-amber-900 dark:text-amber-200">
        <Inbox className="size-3.5 text-amber-600" />
        <span>待确认的序列建议（L2 · {pending.length}）</span>
      </div>

      <ul className="space-y-2.5">
        {pending.map((proposal) => {
          const isRejecting = rejectingId === proposal.id
          return (
            <li
              key={proposal.id}
              data-seria-proposal={proposal.id}
              className="rounded-lg border border-amber-200/80 bg-white p-3 text-xs dark:border-amber-900/60 dark:bg-zinc-950"
            >
              <p className="font-medium text-zinc-900 dark:text-zinc-100">
                {proposal.summary}
              </p>
              <p className="mt-1 text-[11px] leading-4 text-zinc-600 dark:text-zinc-400">
                依据：{proposal.reason}
              </p>
              <p className="mt-1 text-[10px] text-zinc-400">
                变更：{summarizePatches(proposal.patches)}
                {proposal.evidence_refs.length > 0 &&
                  ` · 证据：${proposal.evidence_refs.slice(0, 3).join(', ')}`}
              </p>

              {isRejecting ? (
                <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
                  <input
                    type="text"
                    value={note}
                    onChange={(e) => setNote(e.target.value)}
                    placeholder="为什么拒绝？（可选，供后续避坑）"
                    className="min-w-[12rem] flex-1 rounded border border-zinc-200 bg-white px-2 py-1 text-[11px] outline-none focus:border-amber-400 dark:border-zinc-700 dark:bg-zinc-900"
                  />
                  <button
                    type="button"
                    disabled={isBusy}
                    onClick={() => {
                      onResolve(proposal.id, 'reject', note.trim() || undefined)
                      setRejectingId(null)
                      setNote('')
                    }}
                    className="rounded-full bg-zinc-900 px-2.5 py-1 text-[11px] text-white hover:bg-zinc-700 disabled:opacity-40"
                  >
                    确认拒绝
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setRejectingId(null)
                      setNote('')
                    }}
                    className="rounded-full px-2 py-1 text-[11px] text-zinc-500 hover:bg-zinc-100"
                  >
                    取消
                  </button>
                </div>
              ) : (
                <div className="mt-2.5 flex items-center gap-2">
                  <button
                    type="button"
                    disabled={isBusy}
                    onClick={() => onResolve(proposal.id, 'accept')}
                    className="inline-flex items-center gap-1 rounded-full bg-zinc-900 px-3 py-1 text-[11px] font-medium text-white transition-colors hover:bg-zinc-700 disabled:opacity-40 dark:bg-zinc-100 dark:text-zinc-900"
                  >
                    {isBusy ? (
                      <Loader2 className="size-3 animate-spin" />
                    ) : (
                      <Check className="size-3" />
                    )}
                    采纳变更
                  </button>
                  <button
                    type="button"
                    disabled={isBusy}
                    onClick={() => setRejectingId(proposal.id)}
                    className="inline-flex items-center gap-1 rounded-full border border-zinc-200 bg-white px-2.5 py-1 text-[11px] text-zinc-600 transition-colors hover:bg-zinc-100 disabled:opacity-40 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-300"
                  >
                    <X className="size-3" />
                    拒绝
                  </button>
                </div>
              )}
            </li>
          )
        })}
      </ul>
    </section>
  )
}
