// [档案] 精简过的副本：只留 Chat 调试页的示例对话用得到的部分。
// 原件是 features/conversation/ConversationTurnContent.tsx，那里还渲染思考过程和工具卡片
// （Desmos、测验），这里只留用户的文字气泡和助手的 Markdown。
import { cn } from '@/lib/utils'
import { AssistantMarkdown } from './markdown'
import type { ConversationTurn as ConversationTurnData, ConversationTurnBlock } from './types'

function renderBlock(block: ConversationTurnBlock) {
  if (block.type === 'text') {
    return (
      <div
        key={block.id}
        data-slot="conversation-text-block"
        className="whitespace-pre-wrap rounded-[18px] bg-zinc-100 px-4 py-2.5 font-sans text-base font-normal leading-7 text-foreground [overflow-wrap:anywhere]"
      >
        {block.content}
      </div>
    )
  }

  return (
    <AssistantMarkdown key={block.id} className="text-foreground">
      {block.content}
    </AssistantMarkdown>
  )
}

export function ConversationTurnContent({
  turn,
}: {
  turn: ConversationTurnData
}) {
  return (
    <div
      data-slot="conversation-turn-content"
      data-role={turn.role}
      className={cn(
        'flex min-w-0 flex-col gap-4',
        turn.role === 'assistant'
          ? "w-full [&>[data-slot='conversation-reasoning']+*]:-mt-1.5"
          : 'max-w-[70%]'
      )}
    >
      {turn.blocks.map(renderBlock)}
    </div>
  )
}
