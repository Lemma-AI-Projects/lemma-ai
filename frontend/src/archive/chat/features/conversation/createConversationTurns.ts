// [档案] 精简过的副本：只留 Chat 调试页的示例对话用得到的部分。
// 原件是 features/conversation/createConversationTurns.ts，那里还处理思考过程、工具卡片和附件。
import type { ConversationTurn, ConversationTurnBlock, ConversationTurnRole } from './types'

export interface ConversationSourceMessage {
  role: ConversationTurnRole
  message: string
  date: string
}

function createTurnBlocks(
  conversationId: string,
  message: ConversationSourceMessage,
  messageIndex: number
): ConversationTurnBlock[] {
  const id = `${conversationId}-${messageIndex}-block-0`
  // 用户的话是一个文字气泡，助手的话按 Markdown 渲染。
  return [
    message.role === 'assistant'
      ? { id, type: 'markdown', content: message.message }
      : { id, type: 'text', content: message.message },
  ]
}

export function createConversationTurns(
  conversationId: string,
  messages: ConversationSourceMessage[]
): ConversationTurn[] {
  return [...messages]
    .sort((left, right) => left.date.localeCompare(right.date))
    .map((message, messageIndex) => ({
      id: `${conversationId}-${messageIndex}-${message.role}`,
      role: message.role,
      createdAt: message.date,
      blocks: createTurnBlocks(conversationId, message, messageIndex),
    }))
}
