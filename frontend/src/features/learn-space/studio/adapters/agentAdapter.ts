import { useCallback, useMemo } from 'react'

import type { AgentContextDigest } from '@/features/agent/types'
import {
  useConversationMessagesQuery,
  type ConversationMessage,
} from '@/features/conversation/conversationApi'
import type { ConversationToolRef } from '@/features/conversation/types'
import {
  useConversationChat,
  type LiveChatMessage,
} from '@/features/conversation/useConversationChat'
import { useProjectPagesQuery } from '@/features/docs/docApi'
import type { DocPage, PageKind } from '@/features/docs/types'
import {
  useProjectConversationsQuery,
  type ProjectConversationItem,
} from '@/features/project/projectApi'

import { formatStudioClock, formatStudioTimestamp } from '../time'
import type {
  AgentContextRef,
  AgentMessage,
  AgentMessageTool,
  ContextSourceView,
  StudioRecentConversation,
  StudioSpaceFile,
} from '../types'

/**
 * Studio Global Agent 适配层。
 *
 * 把真实的 `useConversationChat`（SSE）与 TanStack Query 的会话历史 / 空间会话 /
 * 空间资料查询，投影成 Studio 组件消费的 `AgentMessage` / 资料 / 上下文条目。
 * 纯映射函数单独导出，便于单测且不依赖 React 运行时。
 */

interface SourceMessageLike {
  role: 'user' | 'assistant'
  content: string
  createdAt: string
  tool?: ConversationToolRef
  agentContext?: AgentContextDigest
}

const TOOL_LABELS: Record<ConversationToolRef['type'], string> = {
  course_planning: '课程编排',
  free_course: '自由课程',
  desmos_graph: 'Desmos 函数图',
  desmos_3d_graph: 'Desmos 3D 图',
  quiz: '测验',
}

const PAGE_KIND_LABELS: Record<PageKind, string> = {
  note: '笔记',
  canvas: '画布',
  imported: '导入资料',
  folder: '文件夹',
}

/** `ConversationToolRef` → Studio 展示投影（保留 type 与 targetId 以便后续跳转）。 */
export function mapConversationTool(tool: ConversationToolRef): AgentMessageTool {
  const label = TOOL_LABELS[tool.type]
  switch (tool.type) {
    case 'course_planning':
    case 'free_course':
      return { type: tool.type, targetId: tool.courseId, label }
    case 'desmos_graph':
    case 'desmos_3d_graph':
      return { type: tool.type, targetId: tool.graphId, label }
    case 'quiz':
      return { type: tool.type, targetId: tool.questionSetId, label }
  }
}

/** 单条后端消息（历史 / 实时通用）→ `AgentMessage`。 */
export function mapConversationMessage(
  message: SourceMessageLike,
  id: string
): AgentMessage {
  return {
    id,
    role: message.role === 'user' ? 'user' : 'companion',
    text: message.content,
    timestamp: formatStudioTimestamp(message.createdAt),
    ...(message.tool ? { tool: mapConversationTool(message.tool) } : {}),
    ...(message.agentContext ? { agentContext: message.agentContext } : {}),
  }
}

/** 历史快照消息 → `AgentMessage[]`。 */
export function mapHistoryMessages(messages: ConversationMessage[]): AgentMessage[] {
  return messages.map((message) => mapConversationMessage(message, `history-${message.id}`))
}

/** 本轮流式内存消息 → `AgentMessage[]`。 */
export function mapLiveMessages(messages: LiveChatMessage[]): AgentMessage[] {
  return messages.map((message, index) =>
    mapConversationMessage(message, `live-${index}-${message.role}`)
  )
}

/** 流式生成中的临时助手消息；尚无任何输出（文本 / 工具 / 上下文）时返回 null。 */
export function mapStreamingMessage(
  streamingText: string,
  streamingTool: ConversationToolRef | null,
  streamingAgentContext: AgentContextDigest | null,
  now: Date = new Date()
): AgentMessage | null {
  if (!streamingText && !streamingTool && !streamingAgentContext) return null
  return {
    id: 'live-streaming',
    role: 'companion',
    text: streamingText,
    timestamp: formatStudioClock(now),
    ...(streamingTool ? { tool: mapConversationTool(streamingTool) } : {}),
    ...(streamingAgentContext ? { agentContext: streamingAgentContext } : {}),
  }
}

function extractExtension(name: string): string {
  const idx = name.lastIndexOf('.')
  if (idx <= 0 || idx === name.length - 1) return ''
  return name.slice(idx + 1).toLowerCase()
}

const MIME_EXTENSIONS: Record<string, string> = {
  'application/pdf': 'pdf',
  'text/markdown': 'md',
  'text/plain': 'txt',
  'application/json': 'json',
  'text/html': 'html',
}

function resolveExtension(page: DocPage): string {
  const name = page.originalName?.trim() || page.title.trim()
  const byName = extractExtension(name)
  if (byName) return byName
  const mime = (page.mime ?? '').toLowerCase()
  if (mime && MIME_EXTENSIONS[mime]) return MIME_EXTENSIONS[mime]
  if (mime.startsWith('image/')) return mime.slice('image/'.length) || 'img'
  return ''
}

/**
 * `DocPage` → `StudioSpaceFile`。
 * `DocPage` 只有元数据，没有正文摘要：`summary` 保持空串，由 UI 诚实显示「暂无摘要」。
 */
export function mapSpaceFile(page: DocPage): StudioSpaceFile {
  const name = page.originalName?.trim() || page.title.trim() || '未命名资料'
  return {
    id: page.id,
    name,
    extension: resolveExtension(page),
    summary: '',
    folderLabel: PAGE_KIND_LABELS[page.kind],
  }
}

/** `DocPage` 的来源视角映射：笔记→notes、画布→canvas、导入 PDF→pdf、其余导入→grid。 */
export function resolveContextSourceView(page: DocPage): ContextSourceView {
  if (page.kind === 'note') return 'notes'
  if (page.kind === 'canvas') return 'canvas'
  const name = (page.originalName ?? page.title).toLowerCase()
  const mime = (page.mime ?? '').toLowerCase()
  if (mime.includes('pdf') || name.endsWith('.pdf')) return 'pdf'
  return 'grid'
}

/** 可被 `@` 引用的空间上下文条目；文件夹只是容器，不进入上下文列表。 */
export function mapContextRef(page: DocPage): AgentContextRef | null {
  if (page.kind === 'folder') return null
  const title = page.originalName?.trim() || page.title.trim() || '未命名资料'
  return {
    id: `page:${page.id}`,
    targetId: page.id,
    sourceView: resolveContextSourceView(page),
    title,
    subtitle: `${PAGE_KIND_LABELS[page.kind]} · ${formatStudioTimestamp(page.updatedAt)}`,
  }
}

/** 项目内会话列表项 → Studio 最近会话。 */
export function mapRecentConversation(
  item: ProjectConversationItem
): StudioRecentConversation {
  return {
    id: item.id,
    title: item.title.trim() || '未命名对话',
    lastMessage: item.lastMessage,
    updatedAt: item.updatedAt,
  }
}

export interface UseStudioAgentChatOptions {
  projectId: string | undefined
  conversationId: string | null
  onConversationAdopted: (conversationId: string) => void
  onRestoreDraft: (text: string) => void
}

/**
 * Studio Global Agent 的真实会话编排。
 *
 * - 流式回答走 `useConversationChat`（SSE，支持 record_evidence 与 Seria Detour）。
 * - 打开已有会话时用 `useConversationMessagesQuery` 回填历史，再拼上本轮内存增量；
 *   本轮自建会话（`selfCreatedId`）不启用回填，避免重复。
 */
export function useStudioAgentChat({
  projectId,
  conversationId,
  onConversationAdopted,
  onRestoreDraft,
}: UseStudioAgentChatOptions) {
  const chat = useConversationChat({
    conversationId: conversationId ?? undefined,
    onConversationAdopted,
    onRestoreDraft,
  })

  const isPersistedConversation =
    Boolean(conversationId) && conversationId !== chat.selfCreatedId
  const messagesQuery = useConversationMessagesQuery(conversationId ?? undefined, {
    enabled: isPersistedConversation,
  })
  const conversationsQuery = useProjectConversationsQuery(projectId)
  const pagesQuery = useProjectPagesQuery(projectId)

  const historyMessages = useMemo(
    () =>
      isPersistedConversation
        ? mapHistoryMessages(messagesQuery.data ?? [])
        : [],
    [isPersistedConversation, messagesQuery.data]
  )

  const liveMessages = useMemo(
    () => mapLiveMessages(chat.liveMessages),
    [chat.liveMessages]
  )

  const isBusy = chat.status === 'submitted' || chat.status === 'streaming'

  // 注意：`streamingAgentContext` 是 useConversationChat 的内部流态，定稿时才挂到
  // 最终 assistant 消息上；流式过程中只展示已吐出的文本与工具引用。
  const streamingMessage = useMemo(
    () =>
      isBusy
        ? mapStreamingMessage(chat.streamingText, chat.streamingTool, null)
        : null,
    [isBusy, chat.streamingText, chat.streamingTool]
  )

  const messages = useMemo(
    () =>
      streamingMessage
        ? [...historyMessages, ...liveMessages, streamingMessage]
        : [...historyMessages, ...liveMessages],
    [historyMessages, liveMessages, streamingMessage]
  )

  const recentConversations = useMemo(
    () => (conversationsQuery.data ?? []).map(mapRecentConversation),
    [conversationsQuery.data]
  )

  const spaceFiles = useMemo(
    () =>
      (pagesQuery.data ?? [])
        .filter((page) => page.kind !== 'folder')
        .map(mapSpaceFile),
    [pagesQuery.data]
  )

  const availableContexts = useMemo(
    () =>
      (pagesQuery.data ?? [])
        .map(mapContextRef)
        .filter((ref): ref is AgentContextRef => ref !== null),
    [pagesQuery.data]
  )

  const send = useCallback(
    (text: string) => {
      chat.send(text, { projectId })
    },
    [chat, projectId]
  )

  const retryHistory = useCallback(() => {
    void messagesQuery.refetch()
  }, [messagesQuery])

  const isLoadingHistory = isPersistedConversation && messagesQuery.isLoading
  const historyError =
    isPersistedConversation && messagesQuery.isError
      ? '加载这段对话历史失败，请重试。'
      : null

  return {
    status: chat.status,
    messages,
    loading: isBusy,
    error: chat.errorMessage,
    canRetry: chat.canRetry,
    send,
    retry: chat.retry,
    stop: chat.stop,
    isLoadingHistory,
    historyError,
    retryHistory,
    recentConversations,
    spaceFiles,
    availableContexts,
  }
}
