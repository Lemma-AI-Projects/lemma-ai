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

// 一条刻线，从上往下画。
// - size：两档交界处的最长，逢五的稍长，其余的最短。
// - inked：落在选定那一档的范围里，画成深色。
function RulerTick({
  inked,
  left,
  size,
}: {
  inked: boolean
  left: string
  size: 'long' | 'mid' | 'short'
}) {
  return (
    <span
      className={cn(
        'absolute top-0 w-px',
        size === 'long' ? 'h-[7px]' : size === 'mid' ? 'h-[5px]' : 'h-[3px]',
        inked ? 'bg-zinc-800' : 'bg-zinc-300'
      )}
      style={{ left }}
    />
  )
}

// 课程体量入口（刻线）：尺子下面是真的刻线，一条刻线是一个知识点。
//
// - 尺子和「刻度」那一版一样：三档按知识点个数分长短，选中的是白片。
// - 数不是写在尺子下面的一行说明，是刻线上的读数：只标在两档交界的长刻线下面，单位在末尾写一次。
// - 选定那一档范围里的刻线和它两端的数是深色，其余的退后一档，和上面档位名字的深浅是同一套。
// - 弹层宽 300px：这样一个知识点正好是 8px，每条刻线都落在整像素上。
export function CourseVolumeTickRulerMenu({
  onValueChange,
  value,
}: {
  onValueChange: (value: CourseVolume) => void
  value: CourseVolume
}) {
  const selectedIndex = RULER_SPANS.findIndex((span) => span.volume === value)
  // 第 index 档的上限，是不是选定那一档的两端之一。
  const boundInked = (index: number) =>
    index === selectedIndex || index + 1 === selectedIndex

  return (
    <CourseVolumeChoicePopover
      value={value}
      onValueChange={onValueChange}
      contentClassName="w-[300px]"
      groupClassName={RULER_TRACK_CLASS_NAME}
      itemClassName={RULER_CHIP_CLASS_NAME}
      itemStyle={rulerSpanStyle}
      footer={
        <div className="pt-1.5 pb-0.5">
          <div aria-hidden className={cn(RULER_ROW_CLASS_NAME, 'h-[7px]')}>
            {RULER_SPANS.map((span, index) => {
              const inked = index === selectedIndex
              const last = index === RULER_SPANS.length - 1

              return (
                <span
                  key={span.volume}
                  className="relative"
                  style={rulerSpanStyle(span.volume)}
                >
                  {index === 0 && <RulerTick size="long" inked={inked} left="0" />}
                  {Array.from({ length: span.length - 1 }, (_, step) => {
                    const point = span.start + step + 1

                    return (
                      <RulerTick
                        key={point}
                        size={point % 5 === 0 ? 'mid' : 'short'}
                        inked={inked}
                        left={`${((point - span.start) / span.length) * 100}%`}
                      />
                    )
                  })}
                  {/* 这一档的上限：中间的画在两档那道缝的正中，最后一条画在尺子末端。 */}
                  <RulerTick
                    size="long"
                    inked={boundInked(index)}
                    left={last ? '100%' : 'calc(100% + 1px)'}
                  />
                </span>
              )
            })}
          </div>

          <div
            className={cn(RULER_ROW_CLASS_NAME, 'pt-0.5 text-[12px] leading-4 tabular-nums')}
          >
            {RULER_SPANS.map((span, index) => {
              const last = index === RULER_SPANS.length - 1

              return (
                <span
                  key={span.volume}
                  className="relative h-4"
                  style={rulerSpanStyle(span.volume)}
                >
                  {index === 0 && (
                    <span
                      className={cn(
                        'absolute left-0',
                        selectedIndex === 0 ? 'text-zinc-950' : 'text-zinc-500'
                      )}
                    >
                      {RULER_START}
                    </span>
                  )}
                  {/* 中间的数对着长刻线居中；两头的数和两头的刻线对齐，末尾带单位。 */}
                  <span
                    className={cn(
                      'absolute whitespace-nowrap',
                      last ? '-right-px' : 'left-[calc(100%_+_1.5px)] -translate-x-1/2',
                      boundInked(index) ? 'text-zinc-950' : 'text-zinc-500'
                    )}
                  >
                    {last ? `${span.end} 个知识点` : span.end}
                  </span>
                </span>
              )
            })}
          </div>
        </div>
      }
    >
      {(option) => option.label}
    </CourseVolumeChoicePopover>
  )
}
