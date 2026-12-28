import React from 'react';
import { AnimatePresence, motion } from 'motion/react';
import { Clock, SquarePen, X } from 'lucide-react';
import {
  type AgentContextRef,
  type AgentCrystallizeSuggestion,
  type AgentMessage,
  type AgentPersonaMode,
  type ContextSourceView,
  type LearnSpaceView,
  type StudioRecentConversation,
} from '../types';
import { formatStudioRelativeTime } from '../time';
import { EditorialAgentStream } from './EditorialAgentStream';
import { GlobalAgentComposer } from './GlobalAgentComposer';

interface GlobalAgentDrawerProps {
  open: boolean;
  activeView: LearnSpaceView;
  messages: AgentMessage[];
  starterPrompts: string[];
  recentConversation?: StudioRecentConversation | null;
  inputText: string;
  onChangeInput: (val: string) => void;
  onSend: (overridePrompt?: string) => void;
  onStop?: () => void;
  onRetryLast?: () => void;
  loading: boolean;
  error: string | null;
  activeContextLabel?: string;
  userName?: string;
  personaMode: AgentPersonaMode;
  onChangePersonaMode: (mode: AgentPersonaMode) => void;
  autoContext: AgentContextRef | null;
  autoContextIncluded: boolean;
  onToggleAutoContext: () => void;
  pinnedContexts: AgentContextRef[];
  onTogglePinContext: (ctx: AgentContextRef) => void;
  availableContexts: AgentContextRef[];
  quotedExcerpt: string | null;
  onClearQuotedExcerpt: () => void;
  onSelectRecentConversation?: (conversationId: string) => void;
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
  onClose: () => void;
}

const VIEW_BADGE_TEXT: Record<LearnSpaceView, string> = {
  wandering: 'Wandering 桌面',
  grid: 'Grid 概览与文件',
  canvas: 'Canvas 认知画布',
  notes: 'Notes 笔记工作室',
  agent: 'Global Agent 主页',
};

export const GlobalAgentDrawer: React.FC<GlobalAgentDrawerProps> = ({
  open,
  activeView,
  messages,
  starterPrompts,
  recentConversation,
  inputText,
  onChangeInput,
  onSend,
  onStop,
  onRetryLast,
  loading,
  error,
  activeContextLabel,
  userName,
  personaMode,
  onChangePersonaMode,
  autoContext,
  autoContextIncluded,
  onToggleAutoContext,
  pinnedContexts,
  onTogglePinContext,
  availableContexts,
  quotedExcerpt,
  onClearQuotedExcerpt,
  onSelectRecentConversation,
  onResetThread,
  onCrystallizeToWandering,
  onCrystallizeToCanvas,
  onJumpToSource,
  onClose,
}) => {
  const recentTitle = recentConversation?.title?.trim() || undefined;
  const canLoadRecent = Boolean(
    recentConversation?.id && onSelectRecentConversation
  );

  return (
    <AnimatePresence>
      {open && (
        <motion.aside
          key="global-agent-drawer"
          aria-label="Global Agent 右侧玻璃抽屉"
          initial={{ x: '100%', opacity: 0.8 }}
          animate={{ x: 0, opacity: 1 }}
          exit={{ x: '100%', opacity: 0.8 }}
          transition={{ type: 'spring', stiffness: 360, damping: 34 }}
          className="absolute top-0 right-0 bottom-0 z-40 w-[min(440px,calc(100vw-24px))] bg-[#FCFAF7]/90 dark:bg-[#0B0B0E]/92 backdrop-blur-2xl border-l border-stone-900/10 dark:border-white/[0.1] shadow-[-18px_0_48px_-18px_rgba(28,25,23,0.18)] dark:shadow-[-22px_0_64px_-16px_rgba(0,0,0,0.85)] flex flex-col overflow-hidden"
        >
          {/* Drawer Header */}
          <div className="h-12 px-5 border-b border-stone-900/8 dark:border-white/[0.08] flex items-center justify-between gap-3 shrink-0 bg-white/45 dark:bg-[#0B0B0E]/70">
            <div className="flex items-baseline gap-2 min-w-0">
              <span className="font-display text-[15px] font-semibold text-stone-900 dark:text-[#F3F2EE] whitespace-nowrap shrink-0">
                Global Agent
              </span>
              <span className="text-[11px] text-stone-500 dark:text-zinc-400 truncate">
                · {VIEW_BADGE_TEXT[activeView]}
              </span>
            </div>

            <div className="flex items-center gap-1 shrink-0">
              {canLoadRecent && recentConversation && onSelectRecentConversation && (
                <button
                  type="button"
                  onClick={() => onSelectRecentConversation(recentConversation.id)}
                  className="p-1.5 rounded-lg text-stone-500 dark:text-zinc-400 hover:text-stone-900 dark:hover:text-[#F3F2EE] hover:bg-stone-900/6 dark:hover:bg-white/[0.06] transition-colors cursor-pointer"
                  title="打开最近对话"
                >
                  <Clock className="w-3.5 h-3.5" />
                </button>
              )}
              <button
                type="button"
                onClick={onResetThread}
                className="p-1.5 rounded-lg text-stone-500 dark:text-zinc-400 hover:text-stone-900 dark:hover:text-[#F3F2EE] hover:bg-stone-900/6 dark:hover:bg-white/[0.06] transition-colors cursor-pointer"
                title="开启新话题"
              >
                <SquarePen className="w-3.5 h-3.5" />
              </button>
              <span className="hidden sm:inline font-mono-tabular text-[10px] text-stone-400 dark:text-zinc-500 px-1">
                ⌘J
              </span>
              <button
                type="button"
                onClick={onClose}
                className="p-1.5 rounded-lg text-stone-500 dark:text-zinc-400 hover:text-stone-900 dark:hover:text-[#F3F2EE] hover:bg-stone-900/6 dark:hover:bg-white/[0.06] transition-colors cursor-pointer"
                title="收起 Global Agent"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
          </div>

          {/* Editorial Bubble-Free Stream */}
          <EditorialAgentStream
            messages={messages}
            starterPrompts={starterPrompts}
            recentTitle={canLoadRecent ? recentTitle : undefined}
            recentTimeAgo={
              canLoadRecent && recentConversation
                ? formatStudioRelativeTime(recentConversation.updatedAt)
                : undefined
            }
            loading={loading}
            error={error}
            activeContextLabel={activeContextLabel}
            userName={userName}
            onSendPrompt={(prompt) => onSend(prompt)}
            onRetryLast={onRetryLast}
            onLoadRecent={
              canLoadRecent && recentConversation && onSelectRecentConversation
                ? () => onSelectRecentConversation(recentConversation.id)
                : undefined
            }
            onResetThread={onResetThread}
            onCrystallizeToWandering={onCrystallizeToWandering}
            onCrystallizeToCanvas={onCrystallizeToCanvas}
            onJumpToSource={onJumpToSource}
          />

          {/* Cross-View Context Capsule + Composer */}
          <div className="bg-white/55 dark:bg-[#0B0B0E]/85 border-t border-stone-900/8 dark:border-white/[0.08]">
            <GlobalAgentComposer
              inputText={inputText}
              onChangeInput={onChangeInput}
              onSend={() => onSend()}
              onStop={onStop}
              loading={loading}
              personaMode={personaMode}
              onChangePersonaMode={onChangePersonaMode}
              autoContext={autoContext}
              autoContextIncluded={autoContextIncluded}
              onToggleAutoContext={onToggleAutoContext}
              pinnedContexts={pinnedContexts}
              onTogglePinContext={onTogglePinContext}
              availableContexts={availableContexts}
              quotedExcerpt={quotedExcerpt}
              onClearQuotedExcerpt={onClearQuotedExcerpt}
            />
          </div>
        </motion.aside>
      )}
    </AnimatePresence>
  );
};
