import type { AgentContextDigest } from '@/features/agent/types'

/**
 * Learn Space Studio 视图层共享类型与 UI 常量。
 *
 * 从迁移包 `src/data/globalAgent.ts` / `onboardingItems.ts` 中仅抽取**类型与
 * 展示标签**；原型里的演示数据（RECENT_GLOBAL_THREAD、GLOBAL_STARTERS_BY_VIEW、
 * INITIAL_ONBOARDING_ITEMS 等）一律不带入，真实数据由 adapters 从后端拉取。
 */

export type LearnSpaceView = 'grid' | 'canvas' | 'wandering' | 'notes' | 'agent'

export type VisualScheme = 'blocks' | 'gouache'

export type AgentTone = 'poetic' | 'crisp'

export type ThemeMode = 'light' | 'dark'

export type PdfAnnotationColor = 'amber' | 'rose' | 'mint' | 'cobalt'

export const ANNOTATION_PALETTE: Record<
  PdfAnnotationColor,
  { label: string; bg: string; highlight: string; text: string; muted: string; ring: string }
> = {
  amber: {
    label: '琥珀暖黄',
    bg: '#F7D08A',
    highlight: 'rgba(245, 185, 66, 0.36)',
    text: '#3A2606',
    muted: 'rgba(58, 38, 6, 0.72)',
    ring: '#D97706',
  },
  rose: {
    label: '玫瑰浅粉',
    bg: '#F6C1DA',
    highlight: 'rgba(244, 114, 182, 0.3)',
    text: '#3F1429',
    muted: 'rgba(63, 20, 41, 0.72)',
    ring: '#DB2777',
  },
  mint: {
    label: '薄荷鼠尾草',
    bg: '#BFEAD2',
    highlight: 'rgba(52, 211, 153, 0.3)',
    text: '#113322',
    muted: 'rgba(17, 51, 34, 0.72)',
    ring: '#059669',
  },
  cobalt: {
    label: '钴蓝墨水',
    bg: '#C6D4FF',
    highlight: 'rgba(96, 134, 255, 0.3)',
    text: '#162148',
    muted: 'rgba(22, 33, 72, 0.72)',
    ring: '#2563EB',
  },
}

export type ContextSourceView = 'wandering' | 'grid' | 'canvas' | 'pdf' | 'notes'

export type AgentPersonaMode = 'rym-default' | 'rym-critique' | 'rym-socratic'

export interface AgentContextRef {
  id: string
  targetId: string
  sourceView: ContextSourceView
  title: string
  subtitle: string
  snippet?: string
}

export interface AgentCitation {
  index: number
  refId: string
  label: string
  sourceView: ContextSourceView
  snippet: string
}

export interface AgentCrystallizeSuggestion {
  title: string
  summary: string
  domain: string
  color: PdfAnnotationColor
  actionHint?: string
}

export type StudioAgentToolType =
  | 'course_planning'
  | 'free_course'
  | 'desmos_graph'
  | 'desmos_3d_graph'
  | 'quiz'

/** 后端在 assistant 回合挂出的工具引用（对应 ConversationToolRef 的展示投影）。 */
export interface AgentMessageTool {
  type: StudioAgentToolType
  targetId: string
  label: string
}

export interface AgentMessage {
  id: string
  role: 'user' | 'companion'
  text: string
  timestamp: string
  personaLabel?: string
  excerpt?: string
  attachedContexts?: AgentContextRef[]
  citations?: AgentCitation[]
  crystallizeSuggestion?: AgentCrystallizeSuggestion
  followUpPrompts?: string[]
  savedToWanderingId?: string
  savedToCanvasNodeId?: string
  isVoiceTurn?: boolean
  /** 这一轮 Agent 看到了什么（真实 digest，来自 ai_messages.agent_context_json）。 */
  agentContext?: AgentContextDigest
  /** 这一轮挂载的工具卡片引用（来自真实 SSE tool 事件 / ai_messages.tool_json）。 */
  tool?: AgentMessageTool
}

export const RYM_PERSONAS: {
  id: AgentPersonaMode
  label: string
  hint: string
}[] = [
  { id: 'rym-default', label: 'Rym', hint: '默认智识同伴' },
  { id: 'rym-critique', label: 'Rym · 批判审视', hint: '追问假设与边界' },
  { id: 'rym-socratic', label: 'Rym · 苏格拉底', hint: '引导式反问探索' },
]

export const VIEW_SOURCE_LABELS: Record<ContextSourceView, string> = {
  wandering: 'Wandering 桌面',
  grid: 'Grid 文件库',
  canvas: 'Canvas 节点',
  pdf: 'PDF 文献',
  notes: 'Notes 笔记库',
}

/** 由 `docApi` 的 `DocPage` 适配而来的空间资料条目（无摘要时不编造摘要）。 */
export interface StudioSpaceFile {
  id: string
  name: string
  extension: string
  summary: string
  folderLabel: string
}

/** 由 `projectApi` 的项目会话列表适配而来。 */
export interface StudioRecentConversation {
  id: string
  title: string
  lastMessage: string | null
  updatedAt: string
}
