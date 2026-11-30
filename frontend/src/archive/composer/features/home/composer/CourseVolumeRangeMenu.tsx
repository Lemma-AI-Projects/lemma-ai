import { Check, Layers } from 'lucide-react'

import { InputMenu, InputMenuItem } from '@/components/InputMenu'
import { ComposerChinButton } from '@/archive/composer/features/home/composer/ComposerChinButton'
import {
  COURSE_VOLUME_OPTIONS,
  courseVolumeSummary,
  type CourseVolume,
} from '@/archive/composer/features/home/composer/courseVolume'
import {
  COURSE_VOLUME_GUIDE,
  MAX_COURSE_POINTS,
  courseVolumeSentence,
} from '@/archive/composer/features/home/composer/courseVolumeGuide'
import { useCourseVolumePreview } from '@/archive/composer/features/home/composer/useCourseVolumePreview'
import { cn } from '@/lib/utils'

// 课程体量入口（区间）：还是三行的单选列表，每一行多一条横条和一组数。
//
// - 三条横条画在同一条 0 到 40 个知识点的轴上，一档接着一档往右排：
//   哪一档从哪到哪、有多宽，一眼比得出来。右边是这一档的知识点个数。
// - 点一下就选中并收起，和原来的列表菜单一样。
// - 下面一句话说的是鼠标（或键盘）停着的那一档；没停在哪一档上时，说的是选定的那一档。
export function CourseVolumeRangeMenu({
  onValueChange,
  value,
}: {
  onValueChange: (value: CourseVolume) => void
  value: CourseVolume
}) {
  const { endPreview, preview, shown } = useCourseVolumePreview(value)

  return (
    <InputMenu
      align="start"
      side="bottom"
      sideOffset={7}
      contentClassName="w-[282px] min-w-0 rounded-lg"
      onOpenChange={(open) => {
        if (!open) {
          endPreview()
        }
      }}
      trigger={
        <ComposerChinButton icon={Layers}>
          {courseVolumeSummary(value)}
        </ComposerChinButton>
      }
    >
      {/* 不加标题：胶囊上已经写了「体量」。 */}
      {COURSE_VOLUME_OPTIONS.map((option) => {
        const { max, min } = COURSE_VOLUME_GUIDE[option.value].points
        const selected = option.value === value

        return (
          <InputMenuItem
            key={option.value}
            role="menuitemradio"
            aria-checked={selected}
            // 鼠标移到一项上、或者用方向键移到一项上，这一项都会得到焦点。
            onFocus={() => preview(option.value)}
            onBlur={endPreview}
            onSelect={() => onValueChange(option.value)}
          >
            <span className="shrink-0">{option.label}</span>
            <span
              aria-hidden
              className="relative h-1.5 min-w-0 flex-1 rounded-full bg-black/[0.05]"
            >
              <span
                className={cn(
                  'absolute inset-y-0 rounded-full transition-colors',
                  selected ? 'bg-zinc-800' : 'bg-zinc-400'
                )}
                // 第 min 个到第 max 个知识点在轴上占的那一段。
                style={{
                  left: `${((min - 1) / MAX_COURSE_POINTS) * 100}%`,
                  right: `${(1 - max / MAX_COURSE_POINTS) * 100}%`,
                }}
              />
            </span>
            <span className="w-10 shrink-0 text-right text-[13px] text-zinc-600 tabular-nums">
              {min}–{max}
            </span>
            {/* 对勾的位置三行都留着，横条才对得齐。 */}
            <Check className={cn('size-4 shrink-0', !selected && 'invisible')} />
          </InputMenuItem>
        )
      })}
      <p className="px-2 pt-2 pb-1 text-[13.5px] leading-5 text-zinc-700">
        {courseVolumeSentence(shown)}
      </p>
    </InputMenu>
  )
}
