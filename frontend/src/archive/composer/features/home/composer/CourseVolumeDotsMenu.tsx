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
  COURSE_VOLUME_OPTIONS,
  courseVolumeSummary,
  type CourseVolume,
} from '@/archive/composer/features/home/composer/courseVolume'
import {
  COURSE_VOLUME_GUIDE,
  MAX_COURSE_POINTS,
  courseVolumePointsText,
} from '@/archive/composer/features/home/composer/courseVolumeGuide'
import { useCourseVolumePreview } from '@/archive/composer/features/home/composer/useCourseVolumePreview'
import { cn } from '@/lib/utils'

// 四十个点，一个点是一个知识点，一行十个。
// - 实心的：这一档至少有这么多；
// - 空心的：最多可以到这里；
// - 缩成小点的：这一档到不了。
// 换一档时，点从头到尾依次变过去。
function PointGauge({ volume }: { volume: CourseVolume }) {
  const { max, min } = COURSE_VOLUME_GUIDE[volume].points

  return (
    <div
      aria-hidden
      className="grid justify-between gap-y-[13px]"
      style={{ gridTemplateColumns: 'repeat(10, 8px)' }}
    >
      {Array.from({ length: MAX_COURSE_POINTS }, (_, index) => (
        <span
          key={index}
          className={cn(
            'size-2 rounded-full transition-[background-color,box-shadow,scale] duration-300 motion-reduce:transition-none',
            index < min
              ? 'bg-zinc-800'
              : index < max
                ? 'shadow-[inset_0_0_0_1.5px_#a1a1aa]'
                : 'scale-[0.45] bg-zinc-300'
          )}
          style={{ transitionDelay: `${index * 8}ms` }}
        />
      ))}
    </div>
  )
}

// 课程体量入口（点阵）：上面一条三档的轨道，下面四十个点，亮着的就是这一档装得下的知识点。
//
// - 三档画在同一片点阵上，所以看得出比例：轻度只占一行，深度要铺满。
// - 轨道和右上角的模式切换是同一种做法：浅灰轨道上一块会滑动的白片。
// - 鼠标（或键盘）停在哪一档上，点阵和下面那句话就先变成那一档的；移开了回到选定的那一档。
export function CourseVolumeDotsMenu({
  onValueChange,
  value,
}: {
  onValueChange: (value: CourseVolume) => void
  value: CourseVolume
}) {
  const groupRef = useRef<HTMLDivElement>(null)
  const { endPreview, preview, shown } = useCourseVolumePreview(value)
  const selectedIndex = COURSE_VOLUME_OPTIONS.findIndex((item) => item.value === value)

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
        className="w-[224px] rounded-lg p-1 shadow-none"
        onOpenAutoFocus={(event) => {
          // 打开时焦点落在选定的那一档上，点阵画的才是它。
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
              // 选定之后点阵画的就是它，不管鼠标和焦点还停在哪。
              endPreview()
            }
          }}
          aria-label="课程体量"
          className="relative grid h-8 grid-cols-3 rounded-full bg-zinc-200/60 p-[3px]"
        >
          <span
            aria-hidden
            className="pointer-events-none absolute inset-y-[3px] left-[3px] w-[calc((100%-6px)/3)] rounded-full bg-white transition-transform duration-[360ms] ease-[cubic-bezier(0.22,1,0.36,1)] motion-reduce:transition-none"
            style={{ transform: `translateX(${selectedIndex * 100}%)` }}
          />
          {COURSE_VOLUME_OPTIONS.map((option) => (
            <ToggleGroupPrimitive.Item
              key={option.value}
              value={option.value}
              onPointerEnter={() => preview(option.value)}
              onPointerLeave={endPreview}
              onFocus={() => preview(option.value)}
              onBlur={endPreview}
              className={cn(
                'relative z-10 h-[26px] min-w-0 rounded-full text-[13px] leading-none outline-none transition-colors focus-visible:ring-2 focus-visible:ring-zinc-300',
                option.value === value
                  ? 'font-medium text-zinc-950'
                  : 'text-zinc-500 hover:text-zinc-900'
              )}
            >
              {option.label}
            </ToggleGroupPrimitive.Item>
          ))}
        </ToggleGroupPrimitive.Root>

        <div className="px-2 pt-3.5 pb-2">
          <PointGauge volume={shown} />
          <p className="pt-3 text-[13.5px] leading-5 text-zinc-700 tabular-nums">
            {courseVolumePointsText(shown)}
          </p>
        </div>
      </PopoverContent>
    </Popover>
  )
}
