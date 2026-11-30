// [档案] 精简过的副本：只留问卷调试页的示例对话用得到的部分。
// 原件是 features/conversation/types.ts，那里还有思考过程、工具卡片、附件等，这里都去掉了。

export type ConversationTurnRole = 'user' | 'assistant'

export interface ConversationTextBlock {
  id: string
  type: 'text'
  content: string
}

export interface ConversationMarkdownBlock {
  id: string
  type: 'markdown'
  content: string
}

export interface ConversationToolQuestion {
  id: string
  title: string
  options: string[]
}

export type ConversationTurnBlock = ConversationTextBlock | ConversationMarkdownBlock

export interface ConversationTurn {
  id: string
  role: ConversationTurnRole
  createdAt: string
  blocks: ConversationTurnBlock[]
}
