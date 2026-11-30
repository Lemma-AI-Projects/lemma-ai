import { Check, Layers } from 'lucide-react'

import { InputMenu, InputMenuItem } from '@/components/InputMenu'
import { ComposerChinButton } from '@/archive/composer/features/home/composer/ComposerChinButton'
import {
  COURSE_VOLUME_OPTIONS,
  courseVolumeSummary,
  type CourseVolume,
} from '@/archive/composer/features/home/composer/courseVolume'
import { courseVolumePointsRange } from '@/archive/composer/features/home/composer/courseVolumeGuide'
import { cn } from '@/lib/utils'

// 课程体量入口（列表）：和原来的列表菜单一样是三行单选，每一行后面多写这一档有多少个知识点。
// 点一下就选中并收起。
export function CourseVolumeSpecMenu({
  onValueChange,
  value,
}: {
  onValueChange: (value: CourseVolume) => void
  value: CourseVolume
}) {
  return (
    <InputMenu
      align="start"
      side="bottom"
      sideOffset={7}
      contentClassName="w-56 min-w-0 rounded-lg"
      trigger={
        <ComposerChinButton icon={Layers}>
          {courseVolumeSummary(value)}
        </ComposerChinButton>
      }
    >
      {/* 不加标题：胶囊上已经写了「体量」，菜单里只放三档。 */}
      {COURSE_VOLUME_OPTIONS.map((option) => {
        const selected = option.value === value

        return (
          <InputMenuItem
            key={option.value}
            role="menuitemradio"
            aria-checked={selected}
            onSelect={() => onValueChange(option.value)}
          >
            <span className="flex-1">{option.label}</span>
            <span className="shrink-0 text-zinc-500 tabular-nums">
              {courseVolumePointsRange(option.value)}
            </span>
            {/* 对勾的位置三行都留着，数量那一列才对得齐。 */}
            <Check className={cn('size-4 shrink-0', !selected && 'invisible')} />
          </InputMenuItem>
        )
      })}
    </InputMenu>
  )
}
