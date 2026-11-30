import { format } from 'date-fns'
import { ArrowRight } from 'lucide-react'

import { cn } from '@/lib/utils'
import { DayRing } from './calendar/DayRing'
import type { ScheduleTask } from './getScheduleTasks'
import {
  DAY_STATE_CENTERED_CLASS_NAME,
  DAY_STATE_HEADLINE_CLASS_NAME,
  DAY_STATE_NOTE_CLASS_NAME,
} from './scheduleDayStateStyles'

// 左栏里这一天没有任务时长什么样。
//
// 第二版（都只用产品里已经有的东西：进度环、浅灰的圆角片、任务卡片）。
// 字是一大一小两行（见 scheduleDayStateStyles）：上面「Nothing planned」，下面一句带着星期几的话，
// 例如「A free Friday.」；所以哪一种都不会只剩孤零零的一行字。
// - halo：一圈空的进度环，下面两行字。标题前面的小圆环、月历里每天的环都是它，这里是它空着的样子；
// - ghost：任务卡片该在的地方，三张空白的卡片越往下越淡，下面两行字；
// - upnext：两行字，第二行说下一个有任务的是哪一天；下面一块月历里的那种日期片，带着那天的环，点它就过去。
//   往后再没有任务时没有日期片，第二行换回「A free Friday.」；
// - row：最上面一块浅灰的圆角片，左边一个空环、右边两行字，像一张空着的任务卡片。
//
// 第一版（留着对照）：
// - next：一句话，下面一枚胶囊写着下一个有任务的日子；
// - line：一句话，放在整栏的正中间；
// - ring：一圈小点围成的空环，下面一句话；
// - card：一张虚线的空卡片；
// - plain：现状。靠上的一行浅灰小字。
export type ScheduleDayEmptyLook =
  | 'halo'
  | 'ghost'
  | 'upnext'
  | 'row'
  | 'next'
  | 'line'
  | 'ring'
  | 'card'
  | 'plain'

const MESSAGE = 'Nothing planned'
// 日期片里的字：和任务卡片的标题是同一种。
const TITLE_CLASS_NAME = 'text-sm leading-5 font-medium text-zinc-950'
// 第一版用的字。
const FIRST_MESSAGE_CLASS_NAME = 'text-[15px] leading-5 font-medium text-zinc-950'
// 放在整栏中间、略微靠上：正中间看上去会偏低。
const CENTERED_CLASS_NAME = 'flex flex-1 flex-col items-center justify-center pb-16'

// 三张空卡片从上往下淡出去。
const GHOST_CARDS = [0, 1, 2]
const GHOST_FADE = 'linear-gradient(to bottom, #000 0%, transparent 94%)'

/** 左栏：所选日期没有任务时显示的内容。 */
export function ScheduleDayEmpty({
  date,
  look,
  nextTasks,
  onSelectDate,
}: {
  date: Date
  look: ScheduleDayEmptyLook
  // 这一天之后最近的一个有任务的日子里的任务；没有是 null。只有 upnext 和 next 用。
  nextTasks?: readonly ScheduleTask[] | null
  onSelectDate?: (date: Date) => void
}) {
  const nextDate = nextTasks?.[0]?.date ?? null
  // 第二行：不分过去将来都说得通的一句。
  const note = `A free ${format(date, 'EEEE')}.`

  if (look === 'halo') {
    return (
      <div className={DAY_STATE_CENTERED_CLASS_NAME}>
        <svg aria-hidden viewBox="0 0 56 56" className="mb-4 size-14 shrink-0">
          <circle cx="28" cy="28" r="26.25" fill="none" stroke="#e4e4e7" strokeWidth="3.5" />
        </svg>
        <p className={DAY_STATE_HEADLINE_CLASS_NAME}>{MESSAGE}</p>
        <p className={DAY_STATE_NOTE_CLASS_NAME}>{note}</p>
      </div>
    )
  }

  if (look === 'ghost') {
    return (
      <div className="flex flex-1 flex-col">
        <div
          aria-hidden
          className="flex flex-col gap-3"
          style={{ maskImage: GHOST_FADE, WebkitMaskImage: GHOST_FADE }}
        >
          {GHOST_CARDS.map((index) => (
            // 圆角、边框和任务卡片（TaskCard）一样；里面是空的，不画占位的线（那样像还在加载）。
            <div key={index} className="h-[68px] rounded-lg border border-border bg-background" />
          ))}
        </div>
        {/* 最下面那张卡片已经淡得差不多看不见了，这两行字往上收一点，挨着看得见的那两张。 */}
        <p className={cn(DAY_STATE_HEADLINE_CLASS_NAME, '-mt-5 text-center')}>{MESSAGE}</p>
        <p className={cn(DAY_STATE_NOTE_CLASS_NAME, 'text-center')}>{note}</p>
      </div>
    )
  }

  if (look === 'upnext') {
    return (
      <div className={DAY_STATE_CENTERED_CLASS_NAME}>
        <p className={DAY_STATE_HEADLINE_CLASS_NAME}>{MESSAGE}</p>
        <p className={DAY_STATE_NOTE_CLASS_NAME}>
          {nextDate ? `Next up on ${format(nextDate, 'EEEE, MMM d')}.` : note}
        </p>
        {nextTasks && nextDate && onSelectDate && (
          // 月历里的那种日期片：浅灰圆角片，悬停深一档；左边是那天的环套着几号。
          <button
            type="button"
            aria-label={`Go to ${format(nextDate, 'EEEE, MMMM d')}`}
            onClick={() => onSelectDate(nextDate)}
            className="mt-4 flex w-[228px] items-center gap-3 rounded-[12px] bg-zinc-200/40 py-2.5 pr-3.5 pl-2.5 text-left outline-none transition-colors hover:bg-zinc-200/70 focus-visible:ring-2 focus-visible:ring-zinc-300 focus-visible:ring-inset"
          >
            <span className="relative flex size-10 shrink-0 items-center justify-center">
              <DayRing
                tasks={nextTasks}
                size={40}
                strokeWidth={3}
                trackColor="#d4d4d8"
                className="absolute inset-0 size-full"
              />
              <span className="text-sm leading-none font-medium text-zinc-950 tabular-nums">
                {format(nextDate, 'd')}
              </span>
            </span>
            <span className="flex min-w-0 flex-1 flex-col gap-0.5">
              <span className={TITLE_CLASS_NAME}>{format(nextDate, 'EEE, MMM d')}</span>
              <span className="text-[13px] leading-4 text-zinc-600">
                {nextTasks.length === 1 ? '1 task' : `${nextTasks.length} tasks`}
              </span>
            </span>
            <ArrowRight className="size-4 shrink-0 text-zinc-400" />
          </button>
        )}
      </div>
    )
  }

  if (look === 'row') {
    return (
      <div className="flex shrink-0 items-center gap-3 rounded-[12px] bg-zinc-200/40 py-2.5 pr-3.5 pl-2.5">
        <span
          aria-hidden
          className="size-10 shrink-0 rounded-full border-[3px] border-zinc-300/80"
        />
        <span className="flex min-w-0 flex-1 flex-col gap-0.5">
          <span className={TITLE_CLASS_NAME}>{MESSAGE}</span>
          <span className="text-[13px] leading-4 text-zinc-600">{note}</span>
        </span>
      </div>
    )
  }

  if (look === 'line') {
    return (
      <div className={CENTERED_CLASS_NAME}>
        <p className={FIRST_MESSAGE_CLASS_NAME}>{MESSAGE}</p>
      </div>
    )
  }

  if (look === 'ring') {
    return (
      <div className={cn(CENTERED_CLASS_NAME, 'gap-3.5')}>
        <svg aria-hidden viewBox="0 0 56 56" className="size-14 shrink-0">
          {/* 二十四个小点：每一段的长度几乎是零，靠圆头画成一个点。 */}
          <circle
            cx="28"
            cy="28"
            r="26"
            fill="none"
            stroke="#d4d4d8"
            strokeWidth="3"
            strokeLinecap="round"
            pathLength={48}
            strokeDasharray="0.001 2"
          />
        </svg>
        <p className={FIRST_MESSAGE_CLASS_NAME}>{MESSAGE}</p>
      </div>
    )
  }

  if (look === 'card') {
    return (
      <div className="flex h-[104px] shrink-0 items-center justify-center rounded-lg border border-dashed border-zinc-300 text-sm text-zinc-600">
        {MESSAGE}
      </div>
    )
  }

  if (look === 'next') {
    return (
      <div className={cn(CENTERED_CLASS_NAME, 'gap-3')}>
        <p className={FIRST_MESSAGE_CLASS_NAME}>{MESSAGE}</p>
        {nextDate && onSelectDate && (
          <button
            type="button"
            onClick={() => onSelectDate(nextDate)}
            className="inline-flex h-7 items-center gap-1 rounded-full pr-2 pl-2.5 text-[13.5px] leading-5 text-zinc-700 ring-1 ring-zinc-200 outline-none transition-colors ring-inset hover:bg-black/[0.04] hover:text-zinc-950 focus-visible:ring-2 focus-visible:ring-zinc-400"
          >
            Next up on {format(nextDate, 'EEE, MMM d')}
            <ArrowRight className="size-3.5 shrink-0 text-zinc-400" />
          </button>
        )}
      </div>
    )
  }

  return <p className="py-10 text-center text-sm text-zinc-400">No tasks scheduled</p>
}
