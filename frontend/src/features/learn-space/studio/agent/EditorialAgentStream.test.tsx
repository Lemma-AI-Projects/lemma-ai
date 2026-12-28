import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import type { AgentContextDigest } from '@/features/agent/types'

import type { AgentMessage } from '../types'
import { EditorialAgentStream } from './EditorialAgentStream'

const noop = () => undefined

function digest(): AgentContextDigest {
  return {
    space: { id: 'spc_1', name: '真实空间' },
    sources: [
      { id: 's1', title: '真实资料', kind: 'imported', chars: 120, excerpted: true },
    ],
    conversations: [],
    memories: [],
    memoriesTotal: 0,
    memoriesWritten: [],
    historyMessages: 0,
    promptChars: 100,
    excerptChars: 120,
    action: 'answer',
  }
}

function render(
  messages: AgentMessage[],
  overrides: Partial<Parameters<typeof EditorialAgentStream>[0]> = {}
): string {
  return renderToStaticMarkup(
    <EditorialAgentStream
      messages={messages}
      starterPrompts={[]}
      loading={false}
      error={null}
      userName="真实用户"
      onSendPrompt={noop}
      onResetThread={noop}
      onCrystallizeToWandering={noop}
      onCrystallizeToCanvas={noop}
      onJumpToSource={noop}
      {...overrides}
    />
  )
}

describe('EditorialAgentStream (Studio M1)', () => {
  it('renders the honest recent-thread absence and hides empty starter list', () => {
    const markup = render([])
    expect(markup).toContain('我们接下来从哪里开始？')
    expect(markup).not.toContain('最近：')
    // 没有 starterPrompts 时不应留下空白列表容器
    expect(markup).not.toContain('divide-y')
  })

  it('shows backend error in the empty state instead of a fake welcome', () => {
    const markup = render([], { error: '无法连接服务器，请重试' })
    expect(markup).toContain('无法连接服务器，请重试')
  })

  it('renders user attribution from the real signed-in user name', () => {
    const markup = render([
      {
        id: 'u1',
        role: 'user',
        text: '你好',
        timestamp: '01-02 03:04',
      },
    ])
    expect(markup).toContain('真实用户')
    expect(markup).not.toContain('Ceaser')
  })

  it('renders assistant tool label and real ConversationAgentContext', () => {
    const context = digest()
    const markup = render([
      {
        id: 'a1',
        role: 'companion',
        text: '来自后端的回答',
        timestamp: '01-02 03:04',
        tool: { type: 'quiz', targetId: 'q1', label: '测验' },
        agentContext: context,
      },
    ])
    expect(markup).toContain('来自后端的回答')
    expect(markup).toContain('工具调用 · 测验')
    expect(markup).toContain('data-slot="agent-context"')
    expect(markup).toContain('Action: answer')
  })
})
