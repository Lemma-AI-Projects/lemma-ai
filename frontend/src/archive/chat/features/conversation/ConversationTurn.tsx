// [档案] 精简过的副本：只留 Chat 调试页的示例对话用得到的部分。
// 原件是 features/conversation/ConversationTurn.tsx，那里还有附件、消息信息和操作按钮三行，
// 示例对话里它们都是空的，这里去掉了。
import { cn } from '@/lib/utils'
import { ConversationTurnContent } from './ConversationTurnContent'
import type { ConversationTurn as ConversationTurnData } from './types'

export function ConversationTurn({
  turn,
}: {
  turn: ConversationTurnData
}) {
  const align = turn.role === 'user' ? 'end' : 'start'

  return (
    <section
      data-slot="conversation-turn"
      data-turn-id={turn.id}
      data-turn-role={turn.role}
      data-created-at={turn.createdAt}
      className="w-full"
    >
      <div
        data-slot="conversation-turn-shell"
        className={cn('flex w-full flex-col gap-3', align === 'end' && 'items-end')}
      >
        <ConversationTurnContent turn={turn} />
      </div>
    </section>
  )
}
