import { ToggleGroup as ToggleGroupPrimitive } from 'radix-ui'

import {
  COMPOSER_PANEL_IDLE_HOVER_CLASS_NAME,
  COMPOSER_PANEL_SELECTED_CLASS_NAME,
} from '@/archive/sandbox/features/home/composer/composerMenuStyles'
import {
  WEEKDAY_OPTIONS,
  type Weekday,
} from '@/archive/sandbox/features/home/composer/courseSchedule'
import { cn } from '@/lib/utils'

// 一周七天的多选：点一下某天就选中或取消。
// 放在面板里用：七个等宽的圆片，选中的变成白片，不用实心黑底。
export function WeekdayPicker({
  'aria-label': ariaLabel = '每周学习日',
  'aria-labelledby': ariaLabelledBy,
  onValueChange,
  value,
}: {
  'aria-label'?: string
  'aria-labelledby'?: string
  onValueChange: (value: Weekday[]) => void
  value: Weekday[]
}) {
  return (
    <ToggleGroupPrimitive.Root
      type="multiple"
      value={value.map(String)}
      onValueChange={(next) =>
        onValueChange(
          WEEKDAY_OPTIONS.filter((option) => next.includes(String(option.value))).map(
            (option) => option.value
          )
        )
      }
      aria-label={ariaLabelledBy ? undefined : ariaLabel}
      aria-labelledby={ariaLabelledBy}
      className="flex w-full items-center gap-1"
    >
      {WEEKDAY_OPTIONS.map((option) => {
        const selected = value.includes(option.value)

        return (
          <ToggleGroupPrimitive.Item
            key={option.value}
            value={String(option.value)}
            aria-label={option.label}
            className={cn(
              'inline-flex h-7 min-w-0 flex-1 items-center justify-center rounded-full text-[13px] leading-none outline-none transition-colors focus-visible:z-10 focus-visible:ring-2 focus-visible:ring-zinc-300',
              selected
                ? cn('font-medium text-zinc-950', COMPOSER_PANEL_SELECTED_CLASS_NAME)
                : cn(
                    'text-zinc-500 hover:text-zinc-900',
                    COMPOSER_PANEL_IDLE_HOVER_CLASS_NAME
                  )
            )}
          >
            {option.short}
          </ToggleGroupPrimitive.Item>
        )
      })}
    </ToggleGroupPrimitive.Root>
  )
}
