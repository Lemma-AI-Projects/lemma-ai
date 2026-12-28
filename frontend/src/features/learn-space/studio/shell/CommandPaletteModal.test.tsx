import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import {
  CommandPaletteModal,
  stripMarkdownForSearch,
  type CommandPaletteItem,
} from './CommandPaletteModal'

const noop = () => undefined

describe('stripMarkdownForSearch', () => {
  it('cleans markdown fences, headings, wiki links and emphasis', () => {
    expect(
      stripMarkdownForSearch('# 标题\n\n```ts\nconst a = 1\n```\n[[双链|别名]] **重点**')
    ).toBe('标题 双链 重点')
  })
})

describe('CommandPaletteModal (Studio M1)', () => {
  it('renders only real supplied items plus view navigation commands', () => {
    const items: CommandPaletteItem[] = [
      {
        id: 'chat:1',
        category: 'chat',
        title: '真实会话标题',
        snippet: '真实消息摘要',
        searchText: '真实会话标题 真实消息摘要',
        dateLabel: '2 分钟前',
        action: noop,
      },
    ]
    const markup = renderToStaticMarkup(
      <CommandPaletteModal
        open
        onClose={noop}
        items={items}
        onSwitchView={noop}
      />
    )
    expect(markup).toContain('真实会话标题')
    expect(markup).toContain('Wandering Mode 漫游桌面')
    expect(markup).toContain('Grid View 空间概览')
    expect(markup).toContain('Notes 双向笔记工作室')
    expect(markup).toContain('Canvas View 认知轨迹')
    expect(markup).toContain('Global Agent 对话')
    // 原型演示数据不得出现在真实命令面板里
    expect(markup).not.toContain('百年孤独')
    expect(markup).not.toContain('西语')
    expect(markup).not.toContain('Ream')
  })

  it('renders nothing when closed', () => {
    const markup = renderToStaticMarkup(
      <CommandPaletteModal open={false} onClose={noop} items={[]} onSwitchView={noop} />
    )
    expect(markup).toBe('')
  })
})
