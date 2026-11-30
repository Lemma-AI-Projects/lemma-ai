import { type ReactElement } from 'react'
import { Check } from 'lucide-react'

import { InputMenu, InputMenuItem } from '@/components/InputMenu'

// 换年份的菜单。点一下年份（`children`）弹出来，选哪一年就去哪一年，月份不变
// （十一月换到明年，就是明年十一月）。
//
// - 一行只有年份和选中的对勾；菜单和年份按钮一样宽。
// - 用鼠标选完之后，焦点不交还给年份按钮：按钮上不留焦点框。
export function CalendarYearMenu({
  children,
  month,
  onMonthSelect,
  years,
}: {
  // 用来打开菜单的那个按钮。
  children: ReactElement
  month: Date
  onMonthSelect: (month: Date) => void
  // 列哪几年，从早到晚。
  years: readonly number[]
}) {
  const year = month.getFullYear()

  return (
    <InputMenu
      side="bottom"
      sideOffset={4}
      contentClassName="min-w-(--radix-dropdown-menu-trigger-width)"
      releaseFocusAfterPointer
      trigger={children}
    >
      {years.map((item) => (
        <InputMenuItem
          key={item}
          onSelect={() => onMonthSelect(new Date(item, month.getMonth(), 1))}
        >
          <span className="min-w-0 flex-1 tabular-nums">{item}</span>
          {item === year && <Check className="size-4 shrink-0" />}
        </InputMenuItem>
      ))}
    </InputMenu>
  )
}
