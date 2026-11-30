import { COMPOSER_PANEL_CLASS_NAME } from '@/archive/composer/features/home/composer/composerMenuStyles'
import { CourseVolumeChoicePopover } from '@/archive/composer/features/home/composer/CourseVolumeChoicePopover'
import { type CourseVolume } from '@/archive/composer/features/home/composer/courseVolume'
import { CourseVolumeMiniMap } from '@/archive/composer/features/home/composer/CourseVolumeMiniMap'
import { cn } from '@/lib/utils'

// 课程体量入口（地图）：三档并排，每一档是一张小小的知识地图，下面是这一档的名字。
//
// - 三张图用同一把尺画，一个点是一个知识点：图越大，这门课装得越多。
// - 只有图和三档的名字，没有数字，也没有说明。
export function CourseVolumeTilesMenu({
  onValueChange,
  value,
}: {
  onValueChange: (value: CourseVolume) => void
  value: CourseVolume
}) {
  return (
    <CourseVolumeChoicePopover
      value={value}
      onValueChange={onValueChange}
      contentClassName="w-[282px]"
      groupClassName={cn(COMPOSER_PANEL_CLASS_NAME, 'grid grid-cols-3 gap-0.5 p-0.5')}
      itemClassName="flex flex-col items-center rounded-[2px] pt-1.5 pb-2 leading-5"
    >
      {(option) => (
        <>
          <CourseVolumeMiniMap volume={option.value} />
          {option.label}
        </>
      )}
    </CourseVolumeChoicePopover>
  )
}
