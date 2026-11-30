import { useRef, useState, type KeyboardEvent } from 'react'
import { Check, Layers } from 'lucide-react'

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
  courseVolumePointsText,
} from '@/archive/composer/features/home/composer/courseVolumeGuide'
import { useCourseVolumePreview } from '@/archive/composer/features/home/composer/useCourseVolumePreview'
import { cn } from '@/lib/utils'

// 课程体量入口（举例）：左边三档，右边一块浅灰面板，说这一档有多少知识点、够学多大的东西，
// 再举两门这么大的课。和加号的分栏面板是同一种做法。
//
// - 鼠标（或键盘）停在哪一档上，右边就讲哪一档；停着的那一行和右边的面板同色，看上去是连着的一块。
// - 选定的那一档后面有个对勾。点一下就选中并收起。
// - 右边的面板大小是定死的，换着看三档时菜单不会忽大忽小。
export function CourseVolumeExamplesMenu({
  onValueChange,
  value,
}: {
  onValueChange: (value: CourseVolume) => void
  value: CourseVolume
}) {
  const railRef = useRef<HTMLDivElement>(null)
  const [open, setOpen] = useState(false)
  const { endPreview, preview, shown } = useCourseVolumePreview(value)
  const { examples, scope } = COURSE_VOLUME_GUIDE[shown]

  // 上下键在三档之间移动。
  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const step = event.key === 'ArrowDown' ? 1 : event.key === 'ArrowUp' ? -1 : 0
    if (step === 0 || !railRef.current) {
      return
    }
    const options = [...railRef.current.querySelectorAll('button')]
    const next = options[options.indexOf(document.activeElement as HTMLButtonElement) + step]
    if (next) {
      event.preventDefault()
      next.focus()
    }
  }

  return (
    <Popover
      open={open}
      onOpenChange={(next) => {
        if (!next) {
          endPreview()
        }
        setOpen(next)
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
        className="flex w-[348px] gap-1 rounded-lg p-1 shadow-none"
        onOpenAutoFocus={(event) => {
          // 打开时焦点落在选定的那一档上，右边讲的才是它。
          event.preventDefault()
          railRef.current?.querySelector<HTMLElement>('[aria-checked="true"]')?.focus()
        }}
      >
        {/* 不加标题：胶囊上已经写了「体量」。 */}
        <div
          ref={railRef}
          role="radiogroup"
          aria-label="课程体量"
          onKeyDown={handleKeyDown}
          className="flex w-[92px] shrink-0 flex-col"
        >
          {COURSE_VOLUME_OPTIONS.map((option) => {
            const selected = option.value === value

            return (
              <button
                key={option.value}
                type="button"
                role="radio"
                aria-checked={selected}
                // 用 Tab 键进来时落在选定的那一档上。
                tabIndex={selected ? 0 : -1}
                onPointerEnter={() => preview(option.value)}
                onFocus={() => preview(option.value)}
                onClick={() => {
                  onValueChange(option.value)
                  endPreview()
                  setOpen(false)
                }}
                className={cn(
                  'flex w-full cursor-default items-center gap-2.5 rounded-sm px-2 py-1.5 text-[14px] text-zinc-950 outline-hidden transition-colors select-none',
                  shown === option.value && 'bg-zinc-200/60'
                )}
              >
                <span className="min-w-0 flex-1 truncate text-left">{option.label}</span>
                {selected && <Check className="size-4 shrink-0" />}
              </button>
            )
          })}
        </div>

        <div className="min-w-0 flex-1 rounded-sm bg-zinc-200/60 px-3 py-2">
          <p className="text-[14px] leading-5 font-medium text-zinc-950 tabular-nums">
            {courseVolumePointsText(shown)}
          </p>
          {/* 一句话分两行写，在「比如」后面换行：课名不会从中间断开。 */}
          <p className="pt-1 text-[13.5px] leading-5 whitespace-nowrap text-zinc-700">
            够{scope}，比如
            <br />
            {examples.join('、')}。
          </p>
        </div>
      </PopoverContent>
    </Popover>
  )
}
