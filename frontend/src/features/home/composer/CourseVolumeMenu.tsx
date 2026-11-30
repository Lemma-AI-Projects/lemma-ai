import { useRef, useState, type CSSProperties } from 'react'
import { Layers } from 'lucide-react'
import { ToggleGroup as ToggleGroupPrimitive } from 'radix-ui'

import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from '@/components/ui/popover'
import { ComposerChinButton } from '@/features/home/composer/ComposerChinButton'
import {
  COMPOSER_PANEL_IDLE_HOVER_CLASS_NAME,
  COMPOSER_PANEL_SELECTED_CLASS_NAME,
} from '@/features/home/composer/composerMenuStyles'
import {
  COURSE_VOLUME_OPTIONS,
  COURSE_VOLUME_POINTS,
  courseVolumeSummary,
  type CourseVolume,
} from '@/features/home/composer/courseVolume'
import { cn } from '@/lib/utils'

// 尺子的量法：三档排成一把尺子，哪一档装得多，哪一段就长。

// 尺子从最小的那一档的下限量起。
const RULER_START = COURSE_VOLUME_POINTS[COURSE_VOLUME_OPTIONS[0].value].min

// 每一档在尺子上占的那一段：从上一档的上限（start）量到自己的上限（end）。
// 5–10、11–20、21–40 量出来是 5、10、20，一档比一档宽一倍。
const RULER_SPANS = COURSE_VOLUME_OPTIONS.map((option, index) => {
  const end = COURSE_VOLUME_POINTS[option.value].max
  const start =
    index === 0
      ? RULER_START
      : COURSE_VOLUME_POINTS[COURSE_VOLUME_OPTIONS[index - 1].value].max
  return { volume: option.value, start, end, length: end - start }
})

// 三档和下面的刻线用同一种排法，刻线才正好落在两档交界的地方。
const RULER_ROW_CLASS_NAME = 'flex gap-0.5 px-[3px]'

// 一档在尺子上占多宽：按它那一段的长度分。
function rulerSpanStyle(volume: CourseVolume): CSSProperties {
  const span = RULER_SPANS.find((item) => item.volume === volume)
  return { flex: `${span?.length ?? 1} 1 0%` }
}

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

// 课程体量入口：选这门课要多大。点开体量胶囊，弹出一把尺子；点一档就选中并收起。
//
// - 尺子是浅灰轨道上一块白片，和右上角的模式切换是同一种做法。三档按知识点个数分长短：
//   深度那一段是中度的两倍、轻度的四倍。
// - 尺子下面是真的刻线，一条刻线是一个知识点。
// - 数是刻线上的读数：只标在两档交界的长刻线下面，单位在末尾写一次。除此之外没有别的说明文字。
// - 选定那一档范围里的刻线和它两端的数是深色，其余的退后一档，和上面档位名字的深浅是同一套。
// - 弹层宽 300px：这样一个知识点正好是 8px，每条刻线都落在整像素上。
export function CourseVolumeMenu({
  onValueChange,
  value,
}: {
  onValueChange: (value: CourseVolume) => void
  value: CourseVolume
}) {
  const groupRef = useRef<HTMLDivElement>(null)
  const [open, setOpen] = useState(false)
  const selectedIndex = RULER_SPANS.findIndex((span) => span.volume === value)
  // 第 index 档的上限，是不是选定那一档的两端之一。
  const boundInked = (index: number) =>
    index === selectedIndex || index + 1 === selectedIndex

  return (
    <Popover open={open} onOpenChange={setOpen}>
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
        className="w-[300px] rounded-lg p-1 shadow-none"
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
            setOpen(false)
          }}
          aria-label="课程体量"
          className={cn(RULER_ROW_CLASS_NAME, 'h-8 rounded-full bg-zinc-200/60 py-[3px]')}
        >
          {COURSE_VOLUME_OPTIONS.map((option) => (
            <ToggleGroupPrimitive.Item
              key={option.value}
              value={option.value}
              style={rulerSpanStyle(option.value)}
              className={cn(
                'min-w-0 rounded-full text-[13px] leading-none outline-none transition-colors focus-visible:ring-2 focus-visible:ring-zinc-300',
                option.value === value
                  ? cn('font-medium text-zinc-950', COMPOSER_PANEL_SELECTED_CLASS_NAME)
                  : cn(
                      'text-zinc-500 hover:text-zinc-900',
                      COMPOSER_PANEL_IDLE_HOVER_CLASS_NAME
                    )
              )}
            >
              {option.label}
            </ToggleGroupPrimitive.Item>
          ))}
        </ToggleGroupPrimitive.Root>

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
      </PopoverContent>
    </Popover>
  )
}
