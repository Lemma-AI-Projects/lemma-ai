// [档案] 替身：只画出对话页右上角「更多」按钮的样子，点了没有菜单。
// 原件是 features/conversation/ConversationMoreMenu.tsx，菜单里是重命名、移动、删除会话，
// 要请求后端，和问卷的设计无关，档案里不带。参数和原件一样，调试页可以原样使用。
import { type ReactElement } from 'react'
import { Ellipsis } from 'lucide-react'

import { Button } from '@/components/ui/button'

export interface MoveTargetProject {
  id: string
  name: string
}

interface ConversationMoreMenuProps {
  conversationId?: string
  projects: MoveTargetProject[]
  onDeleted: () => void
}

export const ConversationMoreMenu: (props: ConversationMoreMenuProps) => ReactElement = () => (
  <Button
    variant="outline"
    aria-label="More actions"
    className="size-[34px] rounded-full bg-transparent p-0 hover:bg-muted"
  >
    <Ellipsis className="size-4" />
  </Button>
)
