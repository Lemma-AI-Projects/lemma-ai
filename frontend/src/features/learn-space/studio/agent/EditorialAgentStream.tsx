import React, { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  AlertCircle,
  ArrowRight,
  ArrowUpRight,
  Check,
  Compass,
  Loader2,
  Quote,
  RotateCcw,
  Sparkles,
  Waypoints,
} from 'lucide-react';
import { ConversationAgentContext } from '@/features/conversation/ConversationAgentContext';
import {
  ANNOTATION_PALETTE,
  VIEW_SOURCE_LABELS,
  type AgentCitation,
  type AgentCrystallizeSuggestion,
  type AgentMessage,
  type ContextSourceView,
} from '../types';
import { getStudioPortalContainer } from '../portal';

interface EditorialAgentStreamProps {
  messages: AgentMessage[];
  starterPrompts: string[];
  /** 真实最近会话；没有历史会话时不显示「最近」行。 */
  recentTitle?: string;
  recentTimeAgo?: string;
  loading: boolean;
  error: string | null;
  activeContextLabel?: string;
  /** 当前登录用户的展示名；默认「你」，不再写死原型里的名字。 */
  userName?: string;
  onSendPrompt: (prompt: string) => void;
  onRetryLast?: () => void;
  onLoadRecent?: () => void;
  onResetThread: () => void;
  onCrystallizeToWandering: (
    messageId: string,
    suggestion: AgentCrystallizeSuggestion
  ) => void;
  onCrystallizeToCanvas: (
    messageId: string,
    suggestion: AgentCrystallizeSuggestion
  ) => void;
  onJumpToSource: (
    sourceView: ContextSourceView,
    refId: string,
    snippet?: string
  ) => void;
}

interface HoveredCitationState {
  msgId: string;
  cit: AgentCitation;
  rect: DOMRect;
}

export const EditorialAgentStream: React.FC<EditorialAgentStreamProps> = ({
  messages,
  starterPrompts,
  recentTitle,
  recentTimeAgo,
  loading,
  error,
  activeContextLabel,
  userName,
  onSendPrompt,
  onRetryLast,
  onLoadRecent,
  onResetThread,
  onCrystallizeToWandering,
  onCrystallizeToCanvas,
  onJumpToSource,
}) => {
  const endRef = useRef<HTMLDivElement | null>(null);
  const closeHoverTimerRef = useRef<number | null>(null);
  const [expandedCitationKey, setExpandedCitationKey] = useState<string | null>(
    null
  );
  const [activeCitationKey, setActiveCitationKey] = useState<string | null>(
    null
  );
  const [hoveredCitation, setHoveredCitation] =
    useState<HoveredCitationState | null>(null);
  const portalContainer = getStudioPortalContainer();

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages.length, loading, error]);

  useEffect(() => {
    return () => {
      if (closeHoverTimerRef.current) {
        window.clearTimeout(closeHoverTimerRef.current);
      }
    };
  }, []);

  const cancelCloseHover = () => {
    if (closeHoverTimerRef.current) {
      window.clearTimeout(closeHoverTimerRef.current);
      closeHoverTimerRef.current = null;
    }
  };

  const openCitationHover = (
    msgId: string,
    cit: AgentCitation,
    targetEl: HTMLElement
  ) => {
    cancelCloseHover();
    setHoveredCitation({
      msgId,
      cit,
      rect: targetEl.getBoundingClientRect(),
    });
  };

  const scheduleCloseHover = () => {
    cancelCloseHover();
    closeHoverTimerRef.current = window.setTimeout(() => {
      setHoveredCitation(null);
    }, 150);
  };

  const triggerCitationJump = (msgId: string, cit: AgentCitation) => {
    const key = `${msgId}::${cit.index}`;
    setActiveCitationKey(key);
    setExpandedCitationKey(key);
    setHoveredCitation(null);
    onJumpToSource(cit.sourceView, cit.refId, cit.snippet);
  };

  const renderProseWithCitations = (
    msgId: string,
    text: string,
    citations?: AgentCitation[]
  ) => {
    const parts = text.split(/(\[\d+\])/g);
    return (
      <div className="text-[14px] leading-[1.72] text-stone-800 dark:text-zinc-200 whitespace-pre-wrap">
        {parts.map((part, idx) => {
          const match = /^\[(\d+)\]$/.exec(part);
          if (!match) return <React.Fragment key={idx}>{part}</React.Fragment>;
          const citIdx = Number(match[1]);
          const matched = citations?.find((c) => c.index === citIdx);
          if (!matched) return <React.Fragment key={idx}>{part}</React.Fragment>;
          const key = `${msgId}::${citIdx}`;
          const isActive =
            activeCitationKey === key || expandedCitationKey === key;
          const isHovered =
            hoveredCitation?.msgId === msgId &&
            hoveredCitation.cit.index === citIdx;
          return (
            <button
              key={idx}
              type="button"
              onMouseEnter={(e) =>
                openCitationHover(msgId, matched, e.currentTarget)
              }
              onMouseLeave={scheduleCloseHover}
              onFocus={(e) =>
                openCitationHover(msgId, matched, e.currentTarget)
              }
              onBlur={scheduleCloseHover}
              onClick={() => triggerCitationJump(msgId, matched)}
              className={`inline-flex items-center justify-center mx-0.5 px-1.5 py-0 rounded-md font-mono-tabular text-[11px] font-semibold align-baseline transition-all cursor-pointer ${
                isActive
                  ? 'bg-amber-700 dark:bg-[#E28564] text-white dark:text-[#0B0B0E] shadow-[0_0_0_2px_rgba(217,119,6,0.22)] dark:shadow-[0_0_0_2px_rgba(226,133,100,0.28)]'
                  : isHovered
                    ? 'bg-amber-700/25 dark:bg-[#E28564]/28 text-stone-950 dark:text-[#F3F2EE] ring-1 ring-amber-700/35 dark:ring-[#E28564]/50'
                    : 'bg-amber-700/12 dark:bg-[#E28564]/16 text-amber-900 dark:text-[#E89373] hover:bg-amber-700/22 dark:hover:bg-[#E28564]/26'
              }`}
              aria-label={`引文 ${citIdx}：${matched.label}，点击高亮并跳转至原始上下文`}
            >
              [{citIdx}]
            </button>
          );
        })}
      </div>
    );
  };

  if (messages.length === 0) {
    return (
      <div className="flex-1 min-h-0 overflow-y-auto px-5 sm:px-6 pt-8 pb-6 flex flex-col">
        <div className="max-w-lg w-full mx-auto flex flex-col">
          <p className="text-[12px] tracking-[0.01em] text-stone-500 dark:text-white/44">
            Rym · 跨空间智识同伴
          </p>
          <h2 className="mt-2 font-display text-[22px] sm:text-[23px] font-semibold tracking-[-0.02em] text-stone-900 dark:text-[#F4F4F6] text-balance">
            我们接下来从哪里开始？
          </h2>

          {/* Frameless hairline-separated prompt list (Direction A) */}
          {starterPrompts.length > 0 && (
            <div className="mt-6 border-t border-stone-900/[0.08] dark:border-white/[0.08] divide-y divide-stone-900/[0.08] dark:divide-white/[0.08]">
              {starterPrompts.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  onClick={() => onSendPrompt(prompt)}
                  className="group w-full text-left py-3.5 px-1.5 -mx-1.5 rounded-lg hover:bg-stone-900/[0.03] dark:hover:bg-white/[0.035] transition-colors flex items-center justify-between gap-4 cursor-pointer"
                >
                  <span className="text-[14px] leading-[1.5] text-stone-800 dark:text-white/82 group-hover:text-stone-950 dark:group-hover:text-white transition-colors">
                    {prompt}
                  </span>
                  <ArrowRight className="w-3.5 h-3.5 text-stone-400 dark:text-white/30 group-hover:text-stone-900 dark:group-hover:text-white/85 group-hover:translate-x-0.5 transition-all shrink-0" />
                </button>
              ))}
            </div>
          )}

          {loading && (
            <div className="mt-5 flex items-center gap-2.5 text-xs text-stone-600 dark:text-zinc-400">
              <Loader2 className="w-4 h-4 animate-spin text-stone-700 dark:text-[#E28564] shrink-0" />
              <span>Rym 正在结合当前空间上下文梳理思路…</span>
            </div>
          )}

          {error && (
            <div className="mt-4 rounded-2xl p-3.5 bg-red-50/90 dark:bg-red-950/40 border border-red-900/15 dark:border-red-500/25 flex items-center justify-between gap-3 text-xs text-red-900 dark:text-red-200">
              <div className="flex items-center gap-2 min-w-0">
                <AlertCircle className="w-4 h-4 shrink-0" />
                <span className="leading-snug">{error}</span>
              </div>
              {onRetryLast && (
                <button
                  type="button"
                  onClick={onRetryLast}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-red-900/10 dark:bg-red-500/15 hover:bg-red-900/15 dark:hover:bg-red-500/25 font-medium whitespace-nowrap shrink-0 cursor-pointer"
                >
                  <RotateCcw className="w-3 h-3" />
                  重试
                </button>
              )}
            </div>
          )}

          {/* Quiet single-line recent thread link（仅当存在真实历史会话时渲染） */}
          {recentTitle && onLoadRecent && (
            <button
              type="button"
              onClick={onLoadRecent}
              className="mt-6 group w-full text-left py-2 px-1.5 -mx-1.5 rounded-lg hover:bg-stone-900/[0.03] dark:hover:bg-white/[0.035] transition-colors flex items-center justify-between gap-3 cursor-pointer"
            >
              <div className="flex items-center gap-2 min-w-0 text-[12.5px]">
                <span className="text-stone-400 dark:text-white/40 shrink-0">
                  最近：
                </span>
                <span className="text-stone-700 dark:text-white/70 group-hover:text-stone-950 dark:group-hover:text-white truncate transition-colors">
                  {recentTitle}
                </span>
                {recentTimeAgo && (
                  <>
                    <span
                      aria-hidden="true"
                      className="text-stone-300 dark:text-white/20 shrink-0"
                    >
                      ·
                    </span>
                    <span className="text-stone-400 dark:text-white/38 tabular-nums whitespace-nowrap shrink-0">
                      {recentTimeAgo}
                    </span>
                  </>
                )}
              </div>
              <ArrowRight className="w-3.5 h-3.5 text-stone-400 dark:text-white/30 group-hover:text-stone-900 dark:group-hover:text-white/80 group-hover:translate-x-0.5 transition-all shrink-0" />
            </button>
          )}
        </div>
      </div>
    );
  }

  const lastCompanionIdx = (() => {
    for (let i = messages.length - 1; i >= 0; i--) {
      if (messages[i].role === 'companion') return i;
    }
    return -1;
  })();

  return (
    <div
      onScroll={() => {
        if (hoveredCitation) setHoveredCitation(null);
      }}
      className="flex-1 min-h-0 overflow-y-auto px-5 sm:px-6 py-4"
    >
      <div className="max-w-xl mx-auto">
        {/* Quiet top context strip */}
        <div className="flex items-center justify-between gap-3 pb-3 mb-4 border-b border-stone-900/8 dark:border-white/[0.08] text-[11px] text-stone-500 dark:text-zinc-400">
          <span className="truncate">
            编辑部对话流{activeContextLabel ? ` · ${activeContextLabel}` : ''}
          </span>
          <button
            type="button"
            onClick={onResetThread}
            className="hover:text-stone-900 dark:hover:text-[#F3F2EE] font-medium whitespace-nowrap shrink-0 transition-colors cursor-pointer"
          >
            回到起始卡片
          </button>
        </div>

        {/* Bubble-Free Editorial Stream */}
        <div className="divide-y divide-stone-900/8 dark:divide-white/[0.08]">
          {messages.map((msg, msgIdx) => {
            if (msg.role === 'user') {
              return (
                <article key={msg.id} className="py-4 first:pt-1">
                  <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-stone-500 dark:text-zinc-400 mb-1.5">
                    <span className="font-semibold text-stone-800 dark:text-[#F3F2EE]">
                      {userName?.trim() || '你'}
                    </span>
                    <span aria-hidden="true">·</span>
                    <span className="font-mono-tabular">{msg.timestamp}</span>
                    {msg.attachedContexts && msg.attachedContexts.length > 0 && (
                      <>
                        <span aria-hidden="true">·</span>
                        <span className="text-amber-800 dark:text-[#E89373] truncate max-w-[280px]">
                          结合 {msg.attachedContexts.map((c) => c.title).join('、')}
                        </span>
                      </>
                    )}
                  </div>

                  {msg.excerpt && (
                    <div className="mb-2 rounded-xl bg-[#F4F1EA]/80 dark:bg-[#121217] border border-stone-900/8 dark:border-white/[0.08] px-3 py-2 flex items-start gap-2 text-xs text-stone-600 dark:text-zinc-300">
                      <Quote className="w-3.5 h-3.5 text-amber-700 dark:text-[#E28564] shrink-0 mt-0.5" />
                      <span className="italic line-clamp-3 leading-relaxed">
                        “{msg.excerpt}”
                      </span>
                    </div>
                  )}

                  <p className="text-[14px] font-medium text-stone-950 dark:text-[#F3F2EE] leading-relaxed whitespace-pre-wrap">
                    {msg.text}
                  </p>
                </article>
              );
            }

            const suggestion = msg.crystallizeSuggestion;
            const paletteRing = suggestion
              ? ANNOTATION_PALETTE[suggestion.color]?.ring || '#D97706'
              : '#D97706';

            return (
              <article key={msg.id} className="py-5 space-y-3.5">
                {/* Editorial Companion Attribution */}
                <div className="flex items-center justify-between gap-2 text-[11px] text-stone-500 dark:text-zinc-400">
                  <div className="flex items-center gap-1.5 min-w-0">
                    <span className="font-display font-semibold text-[13px] text-stone-900 dark:text-[#F3F2EE]">
                      {msg.personaLabel || 'Rym'}
                    </span>
                    <span aria-hidden="true">·</span>
                    <span className="font-mono-tabular">{msg.timestamp}</span>
                  </div>
                  {msg.isVoiceTurn && (
                    <span className="text-[11px] text-stone-500 dark:text-zinc-400">语音转写同步</span>
                  )}
                </div>

                {/* Bubble-Free Editorial Prose */}
                {renderProseWithCitations(msg.id, msg.text, msg.citations)}

                {msg.tool && (
                  <div className="inline-flex items-center gap-1.5 rounded-lg border border-stone-900/10 dark:border-white/[0.1] bg-white/60 dark:bg-[#141419] px-2.5 py-1 text-[11px] text-stone-600 dark:text-zinc-300">
                    <Sparkles className="w-3 h-3 text-amber-700 dark:text-[#E28564] shrink-0" />
                    <span>工具调用 · {msg.tool.label}</span>
                  </div>
                )}

                {/* Provenance / Citations Strip */}
                {msg.citations && msg.citations.length > 0 && (
                  <div className="pt-2 space-y-1.5">
                    <div className="text-[11px] font-medium text-stone-500 dark:text-zinc-400">
                      参考溯源
                    </div>
                    <div className="space-y-1.5">
                      {msg.citations.map((cit) => {
                        const cKey = `${msg.id}::${cit.index}`;
                        const isExpanded = expandedCitationKey === cKey;
                        const isActiveRow = activeCitationKey === cKey;
                        return (
                          <div
                            key={cKey}
                            className={`rounded-xl border transition-colors ${
                              isActiveRow
                                ? 'bg-[#FBF6EA] dark:bg-[#1A1614] border-amber-700/40 dark:border-[#E28564]/45 shadow-[0_2px_10px_-4px_rgba(180,83,9,0.22)]'
                                : isExpanded
                                  ? 'bg-[#FAF7F0] dark:bg-[#141419] border-amber-800/25 dark:border-[#E28564]/30'
                                  : 'bg-white/55 dark:bg-[#111115] border-stone-900/8 dark:border-white/[0.08] hover:border-stone-900/16 dark:hover:border-white/[0.16]'
                            } px-3 py-2`}
                          >
                            <div className="flex items-center justify-between gap-2">
                              <button
                                type="button"
                                onMouseEnter={(e) => {
                                  if (!isExpanded) {
                                    openCitationHover(msg.id, cit, e.currentTarget);
                                  }
                                }}
                                onMouseLeave={scheduleCloseHover}
                                onClick={() =>
                                  setExpandedCitationKey(isExpanded ? null : cKey)
                                }
                                className="flex items-center gap-2 text-left min-w-0 flex-1 cursor-pointer"
                              >
                                <span className="font-mono-tabular text-[11px] font-semibold text-amber-900 dark:text-[#E89373] shrink-0">
                                  [{cit.index}]
                                </span>
                                <span className="text-xs font-medium text-stone-900 dark:text-[#F3F2EE] truncate">
                                  {cit.label}
                                </span>
                                <span className="text-[11px] text-stone-400 dark:text-zinc-500 shrink-0 hidden sm:inline">
                                  · {VIEW_SOURCE_LABELS[cit.sourceView]}
                                </span>
                              </button>

                              <button
                                type="button"
                                onClick={() => triggerCitationJump(msg.id, cit)}
                                className="inline-flex items-center gap-0.5 text-[11px] font-medium text-amber-900 dark:text-[#E89373] hover:text-stone-950 dark:hover:text-[#F3F2EE] hover:underline whitespace-nowrap shrink-0 cursor-pointer"
                              >
                                高亮跳转
                                <ArrowUpRight className="w-3 h-3" />
                              </button>
                            </div>

                            {isExpanded && cit.snippet && (
                              <p className="mt-1.5 pt-1.5 border-t border-stone-900/8 dark:border-white/[0.08] text-xs text-stone-600 dark:text-zinc-300 leading-relaxed">
                                {cit.snippet}
                              </p>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}

                {/* Inline Crystallization Action Card */}
                {suggestion && (
                  <div className="rounded-2xl border border-stone-900/10 dark:border-white/[0.1] bg-[#FAF8F4]/90 dark:bg-[#121217] dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.04)] p-3.5 space-y-2.5">
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <div className="flex items-center gap-2 text-[11px] text-stone-500 dark:text-zinc-400">
                          <span
                            className="w-2 h-2 rounded-full shrink-0"
                            style={{ backgroundColor: paletteRing }}
                          />
                          <span>{suggestion.domain}</span>
                          {suggestion.actionHint && (
                            <>
                              <span aria-hidden="true">·</span>
                              <span className="truncate">{suggestion.actionHint}</span>
                            </>
                          )}
                        </div>
                        <div className="mt-1 font-display text-[15px] font-semibold text-stone-900 dark:text-[#F3F2EE] leading-snug">
                          {suggestion.title}
                        </div>
                        {suggestion.summary && (
                          <p className="mt-0.5 text-xs text-stone-600 dark:text-zinc-400 leading-relaxed">
                            {suggestion.summary}
                          </p>
                        )}
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-2 pt-1">
                      {msg.savedToWanderingId ? (
                        <button
                          type="button"
                          onClick={() =>
                            onJumpToSource(
                              'wandering',
                              msg.savedToWanderingId!,
                              suggestion.title
                            )
                          }
                          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-emerald-900/10 dark:bg-emerald-950/50 dark:border dark:border-emerald-500/25 text-emerald-950 dark:text-emerald-300 text-xs font-medium hover:bg-emerald-900/15 dark:hover:bg-emerald-950/70 transition-colors whitespace-nowrap shrink-0 cursor-pointer"
                        >
                          <Check className="w-3.5 h-3.5 text-emerald-700 dark:text-emerald-400" />
                          <span>已投入桌面 · 查看</span>
                          <ArrowUpRight className="w-3 h-3" />
                        </button>
                      ) : (
                        <button
                          type="button"
                          onClick={() =>
                            onCrystallizeToWandering(msg.id, suggestion)
                          }
                          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-white dark:bg-[#191920] hover:bg-stone-100 dark:hover:bg-[#22222B] border border-stone-900/12 dark:border-white/[0.12] text-xs font-medium text-stone-800 dark:text-zinc-200 transition-colors whitespace-nowrap shrink-0 cursor-pointer"
                        >
                          <Compass className="w-3.5 h-3.5 text-amber-700 dark:text-[#E28564]" />
                          <span>投放到 Wandering 桌面</span>
                        </button>
                      )}

                      {msg.savedToCanvasNodeId ? (
                        <button
                          type="button"
                          onClick={() =>
                            onJumpToSource(
                              'canvas',
                              msg.savedToCanvasNodeId!,
                              suggestion.title
                            )
                          }
                          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-stone-900 dark:bg-[#F3F2EE] text-white dark:text-[#0B0B0E] text-xs font-medium hover:bg-stone-800 dark:hover:bg-white transition-colors whitespace-nowrap shrink-0 cursor-pointer"
                        >
                          <Check className="w-3.5 h-3.5 text-amber-300 dark:text-[#D97757]" />
                          <span>已收入 Canvas · 前往</span>
                          <ArrowUpRight className="w-3 h-3" />
                        </button>
                      ) : (
                        <button
                          type="button"
                          onClick={() =>
                            onCrystallizeToCanvas(msg.id, suggestion)
                          }
                          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-stone-900 dark:bg-[#F3F2EE] hover:bg-stone-800 dark:hover:bg-white text-white dark:text-[#0B0B0E] text-xs font-medium transition-colors whitespace-nowrap shrink-0 cursor-pointer"
                        >
                          <Waypoints className="w-3.5 h-3.5 text-amber-300 dark:text-[#D97757]" />
                          <span>沉淀为 Canvas 节点</span>
                        </button>
                      )}
                    </div>
                  </div>
                )}

                {/* Follow-Up Prompts on Latest Companion Turn */}
                {msgIdx === lastCompanionIdx &&
                  msg.followUpPrompts &&
                  msg.followUpPrompts.length > 0 &&
                  !loading && (
                    <div className="pt-1 flex flex-wrap gap-2">
                      {msg.followUpPrompts.map((q) => (
                        <button
                          key={q}
                          type="button"
                          onClick={() => onSendPrompt(q)}
                          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-white/75 dark:bg-[#141419] hover:bg-white dark:hover:bg-[#1C1C23] border border-stone-900/10 dark:border-white/[0.1] text-xs text-stone-700 dark:text-zinc-300 hover:text-stone-950 dark:hover:text-[#F3F2EE] transition-colors text-left cursor-pointer"
                        >
                          <Sparkles className="w-3 h-3 text-amber-700 dark:text-[#E28564] shrink-0" />
                          <span>{q}</span>
                        </button>
                      ))}
                    </div>
                  )}

                {/* 真实 Agent Context 透明度：本轮看到了什么（含 Seria 与本轮事件） */}
                {msg.agentContext && (
                  <ConversationAgentContext context={msg.agentContext} />
                )}
              </article>
            );
          })}
        </div>

        {loading && (
          <div className="py-5 border-t border-stone-900/8 dark:border-white/[0.08] flex items-center gap-2.5 text-xs text-stone-600 dark:text-zinc-400">
            <Loader2 className="w-4 h-4 animate-spin text-stone-700 dark:text-[#E28564] shrink-0" />
            <span>
              Rym 正在结合当前空间上下文梳理思路
              {activeContextLabel ? `（${activeContextLabel}）` : ''}…
            </span>
          </div>
        )}

        {error && (
          <div className="my-3 rounded-2xl p-3.5 bg-red-50/90 dark:bg-red-950/40 border border-red-900/15 dark:border-red-500/25 flex items-center justify-between gap-3 text-xs text-red-900 dark:text-red-200">
            <div className="flex items-center gap-2 min-w-0">
              <AlertCircle className="w-4 h-4 shrink-0" />
              <span className="leading-snug">{error}</span>
            </div>
            {onRetryLast && (
              <button
                type="button"
                onClick={onRetryLast}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-red-900/10 dark:bg-red-500/15 hover:bg-red-900/15 dark:hover:bg-red-500/25 font-medium whitespace-nowrap shrink-0 cursor-pointer"
              >
                <RotateCcw className="w-3 h-3" />
                重试
              </button>
            )}
          </div>
        )}

        <div ref={endRef} />
      </div>

      {hoveredCitation &&
        portalContainer &&
        createPortal(
          (() => {
            const { msgId, cit, rect } = hoveredCitation;
            const popoverW = Math.min(324, window.innerWidth - 32);
            const left = Math.min(
              Math.max(16, rect.left - 36),
              window.innerWidth - popoverW - 16
            );
            const openAbove = rect.top > 188;
            return (
              <div
                role="dialog"
                aria-label="引文溯源预览"
                onMouseEnter={cancelCloseHover}
                onMouseLeave={scheduleCloseHover}
                style={{
                  position: 'fixed',
                  left,
                  width: popoverW,
                  ...(openAbove
                    ? { bottom: window.innerHeight - rect.top + 8 }
                    : { top: rect.bottom + 8 }),
                  zIndex: 90,
                }}
                className="rounded-2xl bg-[#FCFAF7]/96 dark:bg-[#131318]/96 backdrop-blur-2xl border border-stone-900/12 dark:border-white/[0.14] shadow-[0_20px_44px_-14px_rgba(28,25,23,0.28)] dark:shadow-[0_24px_60px_-14px_rgba(0,0,0,0.88)] p-3.5 text-stone-900 dark:text-[#F3F2EE] transition-opacity duration-150"
              >
                <div className="flex items-center justify-between gap-2 text-[11px]">
                  <div className="flex items-center gap-1.5 min-w-0">
                    <span className="font-mono-tabular font-semibold text-amber-900 dark:text-[#E89373] shrink-0">
                      [{cit.index}]
                    </span>
                    <span className="font-semibold text-stone-900 dark:text-[#F3F2EE] truncate">
                      {cit.label}
                    </span>
                  </div>
                  <span className="text-stone-500 dark:text-zinc-400 whitespace-nowrap shrink-0">
                    {VIEW_SOURCE_LABELS[cit.sourceView]}
                  </span>
                </div>

                {cit.snippet ? (
                  <div className="mt-2 rounded-xl bg-[#F4EFE4]/85 dark:bg-[#1B1B22] border border-stone-900/8 dark:border-white/[0.08] px-2.5 py-2 flex items-start gap-1.5">
                    <Quote className="w-3 h-3 text-amber-700 dark:text-[#E28564] shrink-0 mt-0.5" />
                    <p className="text-[12px] leading-relaxed text-stone-700 dark:text-zinc-300 line-clamp-4">
                      {cit.snippet}
                    </p>
                  </div>
                ) : (
                  <p className="mt-2 text-[12px] text-stone-600 dark:text-zinc-400 leading-relaxed">
                    来源于 {VIEW_SOURCE_LABELS[cit.sourceView]} · {cit.label}
                  </p>
                )}

                <div className="mt-2.5 flex items-center justify-between gap-2">
                  <span className="text-[10.5px] text-stone-400 dark:text-zinc-500">
                    点击高亮并定位原文
                  </span>
                  <button
                    type="button"
                    onClick={() => triggerCitationJump(msgId, cit)}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-stone-900 dark:bg-[#F3F2EE] hover:bg-stone-800 dark:hover:bg-white text-white dark:text-[#0B0B0E] text-[11px] font-medium transition-colors whitespace-nowrap shrink-0 cursor-pointer"
                  >
                    <span>高亮跳转</span>
                    <ArrowUpRight className="w-3 h-3 text-amber-300 dark:text-[#D97757]" />
                  </button>
                </div>
              </div>
            );
          })(),
          portalContainer
        )}
    </div>
  );
};
