import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import { GlobalAgentPage } from './GlobalAgentPage'

const noop = () => undefined

function renderEmpty(): string {
  return renderToStaticMarkup(
    <GlobalAgentPage
      messages={[]}
      inputText=""
      onChangeInput={noop}
      onSend={noop}
      loading={false}
      error={null}
      personaMode="rym-default"
      onChangePersonaMode={noop}
      autoContext={null}
      autoContextIncluded={false}
      onToggleAutoContext={noop}
      pinnedContexts={[]}
      onTogglePinContext={noop}
      availableContexts={[]}
      quotedExcerpt={null}
      onClearQuotedExcerpt={noop}
      recentConversations={[]}
      onSelectRecentConversation={noop}
      onResetThread={noop}
      onCrystallizeToWandering={noop}
      onCrystallizeToCanvas={noop}
      onJumpToSource={noop}
      spaceFiles={[]}
      onBrowseGrid={noop}
      onBrowseCanvas={noop}
    />
  )
}

describe('GlobalAgentPage (Studio M1 empty space)', () => {
  it('shows a neutral hero and honest empty shelf with no prototype mock content', () => {
    const markup = renderEmpty()
    expect(markup).toContain('与 Lemma 一起探索你的想法')
    // 中性起手提示，而不是原型里的学科演示内容
    expect(markup).toContain('总结空间资料重点')
    expect(markup).not.toContain('百年孤独')
    expect(markup).not.toContain('西语')
    expect(markup).not.toContain('Ream')
    expect(markup).not.toContain('特征向量')
    // 最近对话为空时诚实空态
    expect(markup).toContain('这个空间里还没有对话记录')
    // logo 统一走 studioAssets，不残留原型 /assets/aistudio 路径
    expect(markup).toContain('/assets/learn-space/lemma_logo_848be642.png')
    expect(markup).not.toContain('/assets/aistudio/')
  })

  it('renders real recent conversations and space files passed by the adapter', () => {
    const markup = renderToStaticMarkup(
      <GlobalAgentPage
        messages={[]}
        inputText=""
        onChangeInput={noop}
        onSend={noop}
        loading={false}
        error={null}
        personaMode="rym-default"
        onChangePersonaMode={noop}
        autoContext={null}
        autoContextIncluded={false}
        onToggleAutoContext={noop}
        pinnedContexts={[]}
        onTogglePinContext={noop}
        availableContexts={[]}
        quotedExcerpt={null}
        onClearQuotedExcerpt={noop}
        recentConversations={[
          {
            id: 'conv_real',
            title: '真实会话标题',
            lastMessage: '最后一条真实消息',
            updatedAt: new Date().toISOString(),
          },
        ]}
        onSelectRecentConversation={noop}
        onResetThread={noop}
        onCrystallizeToWandering={noop}
        onCrystallizeToCanvas={noop}
        onJumpToSource={noop}
        spaceFiles={[]}
        onBrowseGrid={noop}
        onBrowseCanvas={noop}
      />
    )
    expect(markup).toContain('真实会话标题')
    expect(markup).toContain('最后一条真实消息')
    expect(markup).not.toContain('这个空间里还没有对话记录')
  })
})
