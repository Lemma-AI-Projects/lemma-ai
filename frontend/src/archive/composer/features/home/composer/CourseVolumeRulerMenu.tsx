import { CourseVolumeChoicePopover } from '@/archive/composer/features/home/composer/CourseVolumeChoicePopover'
import { type CourseVolume } from '@/archive/composer/features/home/composer/courseVolume'
import {
  RULER_CHIP_CLASS_NAME,
  RULER_ROW_CLASS_NAME,
  RULER_SPANS,
  RULER_START,
  RULER_TRACK_CLASS_NAME,
  rulerSpanStyle,
} from '@/archive/composer/features/home/composer/courseVolumeRuler'
import { cn } from '@/lib/utils'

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
      groupClassName={RULER_TRACK_CLASS_NAME}
      itemClassName={RULER_CHIP_CLASS_NAME}
      itemStyle={rulerSpanStyle}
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
              <span
                key={span.volume}
                className="relative h-4"
                style={rulerSpanStyle(span.volume)}
              >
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
