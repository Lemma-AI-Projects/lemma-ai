import { describe, expect, it } from 'vitest'

import type { AgentContextDigest } from '@/features/agent/types'
import type { ConversationMessage } from '@/features/conversation/conversationApi'
import type { LiveChatMessage } from '@/features/conversation/useConversationChat'
import type { DocPage } from '@/features/docs/types'

import {
  mapContextRef,
  mapConversationMessage,
  mapConversationTool,
  mapHistoryMessages,
  mapLiveMessages,
  mapRecentConversation,
  mapSpaceFile,
  mapStreamingMessage,
  resolveContextSourceView,
} from './agentAdapter'

const BASE_TIME = new Date(2026, 0, 2, 3, 4, 5)

function iso(date: Date): string {
  return date.toISOString()
}

function digest(overrides: Partial<AgentContextDigest> = {}): AgentContextDigest {
  return {
    space: { id: 'spc_1', name: '真实空间' },
    sources: [],
    conversations: [],
    memories: [],
    memoriesTotal: 0,
    memoriesWritten: [],
    historyMessages: 0,
    promptChars: 0,
    excerptChars: 0,
    action: 'answer',
    ...overrides,
  }
}

function makePage(overrides: Partial<DocPage> = {}): DocPage {
  return {
    id: 'page_1',
    projectId: 'spc_1',
    projectName: '真实空间',
    parentPageId: null,
    title: '资料标题',
    kind: 'imported',
    source: 'upload',
    importRef: null,
    originalName: null,
    mime: null,
    updatedAt: iso(BASE_TIME),
    ...overrides,
  }
}

describe('mapConversationTool', () => {
  it('maps every ConversationToolRef variant to a display label and target id', () => {
    expect(mapConversationTool({ type: 'course_planning', courseId: 'c1' })).toEqual({
      type: 'course_planning',
      targetId: 'c1',
      label: '课程编排',
    })
    expect(mapConversationTool({ type: 'free_course', courseId: 'c2' })).toEqual({
      type: 'free_course',
      targetId: 'c2',
      label: '自由课程',
    })
    expect(mapConversationTool({ type: 'desmos_graph', graphId: 'g1' })).toEqual({
      type: 'desmos_graph',
      targetId: 'g1',
      label: 'Desmos 函数图',
    })
    expect(mapConversationTool({ type: 'desmos_3d_graph', graphId: 'g2' })).toEqual({
      type: 'desmos_3d_graph',
      targetId: 'g2',
      label: 'Desmos 3D 图',
    })
    expect(mapConversationTool({ type: 'quiz', questionSetId: 'q1' })).toEqual({
      type: 'quiz',
      targetId: 'q1',
      label: '测验',
    })
  })
})

describe('message mapping', () => {
  it('maps roles, text, timestamp, tool and agentContext without altering content', () => {
    const context = digest({ action: 'record_evidence' })
    const message: ConversationMessage = {
      id: 'msg_1',
      role: 'assistant',
      content: '来自后端的回答',
      createdAt: iso(BASE_TIME),
      tool: { type: 'quiz', questionSetId: 'q9' },
      agentContext: context,
    }

    const mapped = mapConversationMessage(message, 'history-msg_1')
    expect(mapped.id).toBe('history-msg_1')
    expect(mapped.role).toBe('companion')
    expect(mapped.text).toBe('来自后端的回答')
    expect(mapped.timestamp).toBe('01-02 03:04')
    expect(mapped.tool).toEqual({ type: 'quiz', targetId: 'q9', label: '测验' })
    expect(mapped.agentContext).toBe(context)
  })

  it('maps user history and live messages to user role', () => {
    const history: ConversationMessage[] = [
      {
        id: 'm1',
        role: 'user',
        content: '问题',
        createdAt: iso(BASE_TIME),
      },
      {
        id: 'm2',
        role: 'assistant',
        content: '回答',
        createdAt: iso(BASE_TIME),
      },
    ]
    const mappedHistory = mapHistoryMessages(history)
    expect(mappedHistory.map((m) => m.role)).toEqual(['user', 'companion'])
    expect(mappedHistory.map((m) => m.id)).toEqual(['history-m1', 'history-m2'])

    const live: LiveChatMessage[] = [
      { role: 'user', content: '实时问题', createdAt: iso(BASE_TIME) },
      {
        role: 'assistant',
        content: '实时回答',
        createdAt: iso(BASE_TIME),
        reasoningText: 'reasoning is not part of Studio AgentMessage',
      },
    ]
    const mappedLive = mapLiveMessages(live)
    expect(mappedLive.map((m) => m.role)).toEqual(['user', 'companion'])
    expect(mappedLive[0].id).toBe('live-0-user')
    expect(mappedLive[1].id).toBe('live-1-assistant')
    expect(mappedLive[1].text).toBe('实时回答')
  })

  it('does not attach tool/agentContext keys when absent', () => {
    const mapped = mapConversationMessage(
      { role: 'user', content: 'hi', createdAt: iso(BASE_TIME) },
      'x'
    )
    expect('tool' in mapped).toBe(false)
    expect('agentContext' in mapped).toBe(false)
  })
})

describe('mapStreamingMessage', () => {
  it('returns null until there is output to show', () => {
    expect(mapStreamingMessage('', null, null, BASE_TIME)).toBeNull()
  })

  it('builds an in-progress companion message with clock timestamp and optional fields', () => {
    const context = digest()
    const mapped = mapStreamingMessage(
      '正在输出',
      { type: 'desmos_graph', graphId: 'g1' },
      context,
      BASE_TIME
    )
    expect(mapped).not.toBeNull()
    expect(mapped?.id).toBe('live-streaming')
    expect(mapped?.role).toBe('companion')
    expect(mapped?.text).toBe('正在输出')
    expect(mapped?.timestamp).toBe('03:04')
    expect(mapped?.tool?.label).toBe('Desmos 函数图')
    expect(mapped?.agentContext).toBe(context)
  })
})

describe('doc page mapping', () => {
  it('prefers originalName and resolves extension from name or mime', () => {
    const pdf = mapSpaceFile(
      makePage({
        title: 'PDF 标题',
        originalName: 'Paper.PDF',
        mime: 'application/pdf',
      })
    )
    expect(pdf).toEqual({
      id: 'page_1',
      name: 'Paper.PDF',
      extension: 'pdf',
      summary: '',
      folderLabel: '导入资料',
    })

    const md = mapSpaceFile(
      makePage({
        title: '笔记标题',
        kind: 'note',
        originalName: null,
        mime: null,
      })
    )
    expect(md.name).toBe('笔记标题')
    expect(md.extension).toBe('')
    expect(md.folderLabel).toBe('笔记')
    expect(md.summary).toBe('')

    const byMime = mapSpaceFile(
      makePage({ originalName: 'no-extension', mime: 'application/pdf' })
    )
    expect(byMime.extension).toBe('pdf')
  })

  it('maps context source views honestly', () => {
    expect(resolveContextSourceView(makePage({ kind: 'note' }))).toBe('notes')
    expect(resolveContextSourceView(makePage({ kind: 'canvas' }))).toBe('canvas')
    expect(
      resolveContextSourceView(
        makePage({ kind: 'imported', originalName: 'a.pdf' })
      )
    ).toBe('pdf')
    expect(
      resolveContextSourceView(
        makePage({ kind: 'imported', originalName: 'a.md', mime: 'text/markdown' })
      )
    ).toBe('grid')
  })

  it('builds AgentContextRef for non-folder pages and skips folders', () => {
    const ref = mapContextRef(
      makePage({ id: 'page_pdf', title: '文献', originalName: 'doc.pdf', kind: 'imported' })
    )
    expect(ref).toEqual({
      id: 'page:page_pdf',
      targetId: 'page_pdf',
      sourceView: 'pdf',
      title: 'doc.pdf',
      subtitle: '导入资料 · 01-02 03:04',
    })
    expect(mapContextRef(makePage({ kind: 'folder' }))).toBeNull()
  })
})

describe('mapRecentConversation', () => {
  it('keeps real metadata and falls back only for an empty title', () => {
    expect(
      mapRecentConversation({
        id: 'conv_1',
        title: '   ',
        lastMessage: null,
        updatedAt: iso(BASE_TIME),
      })
    ).toEqual({
      id: 'conv_1',
      title: '未命名对话',
      lastMessage: null,
      updatedAt: iso(BASE_TIME),
    })

    expect(
      mapRecentConversation({
        id: 'conv_2',
        title: '真实会话',
        lastMessage: '最后一条用户消息',
        updatedAt: iso(BASE_TIME),
      })
    ).toEqual({
      id: 'conv_2',
      title: '真实会话',
      lastMessage: '最后一条用户消息',
      updatedAt: iso(BASE_TIME),
    })
  })
})
