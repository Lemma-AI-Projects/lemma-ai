import { type CSSProperties } from 'react'

import { CourseVolumeChoicePopover } from '@/features/home/composer/CourseVolumeChoicePopover'
import {
  COURSE_VOLUME_OPTIONS,
  type CourseVolume,
} from '@/features/home/composer/courseVolume'
import { COURSE_VOLUME_GUIDE } from '@/features/home/composer/courseVolumeGuide'
import { cn } from '@/lib/utils'

// 尺子从最小的那一档的下限量起。
const RULER_START = COURSE_VOLUME_GUIDE[COURSE_VOLUME_OPTIONS[0].value].points.min

// 每一档在尺子上占的那一段：从上一档的上限量到自己的上限。
// 5–10、11–20、21–40 量出来是 5、10、20，一档比一档宽一倍。
const RULER_SPANS = COURSE_VOLUME_OPTIONS.map((option, index) => {
  const end = COURSE_VOLUME_GUIDE[option.value].points.max
  const start =
    index === 0
      ? RULER_START
      : COURSE_VOLUME_GUIDE[COURSE_VOLUME_OPTIONS[index - 1].value].points.max
  return { volume: option.value, end, length: end - start }
})

// 三档和下面的刻度用同一种排法，刻度才正好落在两档交界的地方。
const RULER_ROW_CLASS_NAME = 'flex gap-0.5 px-[3px]'

function spanStyle(volume: CourseVolume): CSSProperties {
  const span = RULER_SPANS.find((item) => item.volume === volume)
  return { flex: `${span?.length ?? 1} 1 0%` }
}

// 课程体量入口（刻度）：三档排成一把尺子，哪一档装得多，哪一段就长。
//
// - 每一段的长度按知识点个数来：深度那一段是中度的两倍、轻度的四倍。
// - 尺子下面标着两档交界处的个数，单位只在末尾写一次。
// - 除了三档的名字和刻度，没有别的字。
// - 尺子和右上角的模式切换是同一种做法：浅灰轨道上一块白片。
export function CourseVolumeRulerMenu({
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
      contentClassName="w-[296px]"
      groupClassName={cn(RULER_ROW_CLASS_NAME, 'h-8 rounded-full bg-zinc-200/60 py-[3px]')}
      itemClassName="rounded-full leading-none"
      itemStyle={spanStyle}
      footer={
        <div
          className={cn(
            RULER_ROW_CLASS_NAME,
            'pt-1.5 pb-1 text-[12px] leading-4 text-zinc-500 tabular-nums'
          )}
        >
          {RULER_SPANS.map((span, index) => {
            const last = index === RULER_SPANS.length - 1

            return (
              <span key={span.volume} className="relative h-4" style={spanStyle(span.volume)}>
                {index === 0 && <span className="absolute left-1.5">{RULER_START}</span>}
                {/* 中间的刻度骑在两档的交界上；最后一个靠右，后面带单位。 */}
                <span
                  className={cn(
                    'absolute whitespace-nowrap',
                    last ? 'right-1.5' : '-right-px translate-x-1/2'
                  )}
                >
                  {last ? `${span.end} 个知识点` : span.end}
                </span>
              </span>
            )
          })}
        </div>
      }
    >
      {(option) => option.label}
    </CourseVolumeChoicePopover>
  )
}
