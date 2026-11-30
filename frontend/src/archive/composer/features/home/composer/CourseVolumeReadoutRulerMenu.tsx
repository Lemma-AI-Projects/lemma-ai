import { CourseVolumeChoicePopover } from '@/archive/composer/features/home/composer/CourseVolumeChoicePopover'
import {
  COURSE_VOLUME_OPTIONS,
  type CourseVolume,
} from '@/archive/composer/features/home/composer/courseVolume'
import { courseVolumePointsRange } from '@/archive/composer/features/home/composer/courseVolumeGuide'
import {
  RULER_CHIP_CLASS_NAME,
  RULER_TRACK_CLASS_NAME,
  rulerSpanStyle,
} from '@/archive/composer/features/home/composer/courseVolumeRuler'
import { useCourseVolumePreview } from '@/archive/composer/features/home/composer/useCourseVolumePreview'
import { cn } from '@/lib/utils'

// 课程体量入口（读数）：整个菜单只有一行，左边是尺子，右边是量出来的数。
//
// - 尺子和「刻度」那一版一样：三档按知识点个数分长短，选中的是白片。尺子下面什么都没有。
// - 右边的读数和档位名字同一个字号、同一种深色，是这个控件当前的值，不是说明。
// - 鼠标（或键盘）停在哪一档上，读数就先换成那一档的；移开了回到选定的那一档。
// - 三档的读数叠在同一个位置，只显示一个：菜单的宽度不会跟着读数变。
export function CourseVolumeReadoutRulerMenu({
  onValueChange,
  value,
}: {
  onValueChange: (value: CourseVolume) => void
  value: CourseVolume
}) {
  const { endPreview, preview, shown } = useCourseVolumePreview(value)

  return (
    <CourseVolumeChoicePopover
      value={value}
      onValueChange={onValueChange}
      onPreview={preview}
      onPreviewEnd={endPreview}
      contentClassName="flex w-auto items-center"
      groupClassName={cn(RULER_TRACK_CLASS_NAME, 'w-[280px] shrink-0')}
      itemClassName={RULER_CHIP_CLASS_NAME}
      itemStyle={rulerSpanStyle}
      footer={
        <span className="grid pr-2.5 pl-3 text-[13px] leading-5 text-zinc-950 tabular-nums">
          {COURSE_VOLUME_OPTIONS.map((option) => (
            <span
              key={option.value}
              className={cn(
                'col-start-1 row-start-1 whitespace-nowrap',
                option.value !== shown && 'invisible'
              )}
            >
              {courseVolumePointsRange(option.value)}
            </span>
          ))}
        </span>
      }
    >
      {(option) => option.label}
    </CourseVolumeChoicePopover>
  )
}
