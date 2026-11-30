import { useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { Layers } from 'lucide-react'
import { ToggleGroup as ToggleGroupPrimitive } from 'radix-ui'

import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from '@/components/ui/popover'
import { ComposerChinButton } from '@/archive/composer/features/home/composer/ComposerChinButton'
import {
  COMPOSER_PANEL_IDLE_HOVER_CLASS_NAME,
  COMPOSER_PANEL_SELECTED_CLASS_NAME,
} from '@/archive/composer/features/home/composer/composerMenuStyles'
import {
  COURSE_VOLUME_OPTIONS,
  courseVolumeSummary,
  type CourseVolume,
} from '@/archive/composer/features/home/composer/courseVolume'
import { cn } from '@/lib/utils'

type CourseVolumeOption = (typeof COURSE_VOLUME_OPTIONS)[number]

// 体量菜单的外壳：点开体量胶囊，弹出浅灰面板上的三档，选中的是白片；点一档就选中并收起。
// 三档怎么排、每一档里放什么，由用它的菜单决定。
export function CourseVolumeChoicePopover({
  children,
  contentClassName,
  footer,
  groupClassName,
  itemClassName,
  itemStyle,
  onPreview,
  onPreviewEnd,
  onValueChange,
  value,
}: {
  // 每一档里放什么。
  children: (option: CourseVolumeOption) => ReactNode
  // 弹层的宽度；三档和 footer 要横着排时，排法也写在这里。
  contentClassName: string
  // 三档后面还要放的东西，默认排在三档下面。
  footer?: ReactNode
  // 三档外面那块面板怎么排。
  groupClassName: string
  // 每一档的大小和排版；选中和没选中的配色这里统一给。
  itemClassName: string
  itemStyle?: (volume: CourseVolume) => CSSProperties
  // 鼠标或键盘停在了一档上、又移开了。footer 要跟着停着的那一档换内容时才用得上。
  onPreview?: (volume: CourseVolume) => void
  onPreviewEnd?: () => void
  onValueChange: (value: CourseVolume) => void
  value: CourseVolume
}) {
  const groupRef = useRef<HTMLDivElement>(null)
  const [open, setOpen] = useState(false)

  return (
    <Popover
      open={open}
      onOpenChange={(next) => {
        if (!next) {
          onPreviewEnd?.()
        }
        setOpen(next)
      }}
    >
      <PopoverTrigger asChild>
        <ComposerChinButton icon={Layers}>
          {courseVolumeSummary(value)}
        </ComposerChinButton>
      </PopoverTrigger>
      <PopoverContent
        align="start"
        side="bottom"
        sideOffset={7}
        aria-label="课程体量"
        className={cn('rounded-lg p-1 shadow-none', contentClassName)}
        onOpenAutoFocus={(event) => {
          // 打开时焦点落在选定的那一档上，方向键从它开始移动。
          event.preventDefault()
          groupRef.current?.querySelector<HTMLElement>('[data-state="on"]')?.focus()
        }}
      >
        {/* 不加标题：胶囊上已经写了「体量」。 */}
        <ToggleGroupPrimitive.Root
          ref={groupRef}
          type="single"
          value={value}
          onValueChange={(next) => {
            // 点已选中的那一档时 next 是空的：不改选择，只收起。
            const option = COURSE_VOLUME_OPTIONS.find((item) => item.value === next)
            if (option) {
              onValueChange(option.value)
            }
            // 选定之后讲的就是选定的那一档，不管鼠标和焦点还停在哪。
            onPreviewEnd?.()
            setOpen(false)
          }}
          aria-label="课程体量"
          className={groupClassName}
        >
          {COURSE_VOLUME_OPTIONS.map((option) => (
            <ToggleGroupPrimitive.Item
              key={option.value}
              value={option.value}
              style={itemStyle?.(option.value)}
              onPointerEnter={() => onPreview?.(option.value)}
              onPointerLeave={onPreviewEnd}
              onFocus={() => onPreview?.(option.value)}
              onBlur={onPreviewEnd}
              className={cn(
                'min-w-0 text-[13px] outline-none transition-colors focus-visible:ring-2 focus-visible:ring-zinc-300',
                itemClassName,
                option.value === value
                  ? cn('font-medium text-zinc-950', COMPOSER_PANEL_SELECTED_CLASS_NAME)
                  : cn(
                      'text-zinc-500 hover:text-zinc-900',
                      COMPOSER_PANEL_IDLE_HOVER_CLASS_NAME
                    )
              )}
            >
              {children(option)}
            </ToggleGroupPrimitive.Item>
          ))}
        </ToggleGroupPrimitive.Root>
        {footer}
      </PopoverContent>
    </Popover>
  )
}
