import { useRef } from 'react'
import { Layers } from 'lucide-react'
import { ToggleGroup as ToggleGroupPrimitive } from 'radix-ui'

import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from '@/components/ui/popover'
import { ComposerChinButton } from '@/archive/composer/features/home/composer/ComposerChinButton'
import {
  COMPOSER_PANEL_CLASS_NAME,
  COMPOSER_PANEL_IDLE_HOVER_CLASS_NAME,
  COMPOSER_PANEL_SELECTED_CLASS_NAME,
} from '@/archive/composer/features/home/composer/composerMenuStyles'
import {
  COURSE_VOLUME_OPTIONS,
  courseVolumeSummary,
  type CourseVolume,
} from '@/archive/composer/features/home/composer/courseVolume'
import { courseVolumeSentence } from '@/archive/composer/features/home/composer/courseVolumeGuide'
import { CourseVolumeMiniMap } from '@/archive/composer/features/home/composer/CourseVolumeMiniMap'
import { useCourseVolumePreview } from '@/archive/composer/features/home/composer/useCourseVolumePreview'
import { cn } from '@/lib/utils'

// 课程体量入口（地图）：三档并排，每一档画着它大概会长出多大的一张知识地图。
//
// - 三张图用同一把尺画，一个点是一个知识点：不用读字，看图的大小就知道哪一档装得多。
// - 一块浅灰面板上三块片，选中的是白片，和排期菜单是同一套配色。
// - 下面一句话说的是鼠标（或键盘）停着的那一档；没停在哪一档上时，说的是选定的那一档。
export function CourseVolumeMapMenu({
  onValueChange,
  value,
}: {
  onValueChange: (value: CourseVolume) => void
  value: CourseVolume
}) {
  const groupRef = useRef<HTMLDivElement>(null)
  const { endPreview, preview, shown } = useCourseVolumePreview(value)

  return (
    <Popover
      onOpenChange={(open) => {
        if (!open) {
          endPreview()
        }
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
        className="w-[282px] rounded-lg p-1 shadow-none"
        onOpenAutoFocus={(event) => {
          // 打开时焦点落在选定的那一档上，下面那句话说的才是它。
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
            // 再点一次已选中的那一档不取消选中。
            const option = COURSE_VOLUME_OPTIONS.find((item) => item.value === next)
            if (option) {
              onValueChange(option.value)
              // 选定之后下面那句话说的就是它，不管鼠标和焦点还停在哪。
              endPreview()
            }
          }}
          aria-label="课程体量"
          className={cn(COMPOSER_PANEL_CLASS_NAME, 'grid grid-cols-3 gap-1 p-1')}
        >
          {COURSE_VOLUME_OPTIONS.map((option) => (
            <ToggleGroupPrimitive.Item
              key={option.value}
              value={option.value}
              onPointerEnter={() => preview(option.value)}
              onPointerLeave={endPreview}
              onFocus={() => preview(option.value)}
              onBlur={endPreview}
              className={cn(
                'flex min-w-0 flex-col items-center rounded-[5px] pt-1 pb-2 text-[13px] leading-5 outline-none transition-colors focus-visible:ring-2 focus-visible:ring-zinc-300',
                // 图的颜色跟着字走：选中的是深色，没选中的退后一档。
                option.value === value
                  ? cn('font-medium text-zinc-950', COMPOSER_PANEL_SELECTED_CLASS_NAME)
                  : cn(
                      'text-zinc-500 hover:text-zinc-900',
                      COMPOSER_PANEL_IDLE_HOVER_CLASS_NAME
                    )
              )}
            >
              <CourseVolumeMiniMap volume={option.value} />
              {option.label}
            </ToggleGroupPrimitive.Item>
          ))}
        </ToggleGroupPrimitive.Root>
        <p className="px-2 pt-2 pb-1.5 text-[13.5px] leading-5 text-zinc-700">
          {courseVolumeSentence(shown)}
        </p>
      </PopoverContent>
    </Popover>
  )
}
