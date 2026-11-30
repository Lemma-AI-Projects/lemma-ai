import { Ellipsis, Trash2 } from 'lucide-react'

import { ActionMenu, ActionMenuItem } from '@/components/ActionMenu'
import { Button } from '@/components/ui/button'
import { BUILD_PAGE_TEXT } from './buildTexts'

/** 建课页右上角的「…」：这一版只有删除这门课。按钮和对话页的同一个样子。 */
export function BuildMoreMenu({
  disabled,
  onDelete,
}: {
  /** 还没有课程（正在提交）时不能删。 */
  disabled: boolean
  onDelete: () => void
}) {
  return (
    <ActionMenu
      trigger={
        <Button
          variant="outline"
          aria-label="更多操作"
          className="size-[34px] rounded-full bg-transparent p-0 hover:bg-muted"
        >
          <Ellipsis className="size-4" />
        </Button>
      }
    >
      <ActionMenuItem
        label={BUILD_PAGE_TEXT.deleteCourse}
        icon={Trash2}
        destructive
        disabled={disabled}
        onSelect={onDelete}
      />
    </ActionMenu>
  )
}
