import { useEffect, useMemo, useState } from 'react'

import { SandboxVariantSwitch } from '@/components/SandboxVariantSwitch'
import { Button } from '@/components/ui/button'
import type { CourseSchedule } from '@/archive/sandbox/features/home'
import type { CourseOutline } from '../outline/types'
import { CourseSchedulePrepCard } from './CourseSchedulePrepCard'
import { previewCourseSchedule } from './previewCourseSchedule'
import { SchedulePlanButton } from './ScheduleCardParts'
import type { PendingLessonMarks } from './SchedulePrepCalendar'
import type { ScheduleExistingLoad } from './types'

// [sandbox] 「排日程」第三轮：排日程是课表确认之后的一个单独的过程。
//
// 日期由后端一次算完，所以月历一出现就是完整的。「一天一天推进」的画面换了意思：
// 排完之后系统按日期先后给每节课备课，小环在转是这天的课正在备，停下是备好了。
// 后端现在还没有备课这一步，这里的进度是样例。选定之后，其余几轮的方案连同它们的文件一起移除。

type Stage = 'preparing' | 'ready'

const STAGE_OPTIONS: { value: Stage; label: string }[] = [
  { value: 'preparing', label: '备课中' },
  { value: 'ready', label: '已备好' },
]

type LoadOption = 'other-course' | 'empty'

const LOAD_OPTIONS: { value: LoadOption; label: string }[] = [
  { value: 'other-course', label: '还在学另一门课' },
  { value: 'empty', label: '空的' },
]

const PENDING_MARK_OPTIONS: { value: PendingLessonMarks; label: string }[] = [
  { value: 'faint', label: '浅色小环' },
  { value: 'hidden', label: '先不画' },
]

const NO_LOAD: ScheduleExistingLoad = new Map()

// 从首页输入框带过来的排期计划；这里先给一个常见的：每个工作日，1 个月。
const DEFAULT_PLAN: CourseSchedule = {
  weekdays: [0, 1, 2, 3, 4],
  period: '1m',
  endDate: '',
}

// 重播时一节课备多久。真实的备课要久得多，这里压短了，只为看清一节一节推进的样子。
const REPLAY_LESSON_MS = 900

/** 定格在某个阶段，或重播一次「一节一节备课，直到全部备好」的过程。 */
function useLessonPrepPreview(lessonTotal: number) {
  const [preset, setPreset] = useState<Stage>('preparing')
  /** 重播时已经备好几节；null 表示当前是定格预览。 */
  const [replayCount, setReplayCount] = useState<number | null>(null)
  /** 每重播一次加一：卡片跟着重建，用户点住的那天也清掉。 */
  const [replayKey, setReplayKey] = useState(0)

  useEffect(() => {
    if (replayCount === null || replayCount >= lessonTotal) {
      return undefined
    }
    const timer = window.setTimeout(() => setReplayCount(replayCount + 1), REPLAY_LESSON_MS)
    return () => window.clearTimeout(timer)
  }, [lessonTotal, replayCount])

  const preparedLessonCount =
    replayCount !== null
      ? Math.min(replayCount, lessonTotal)
      : preset === 'ready'
        ? lessonTotal
        : // 定格在备课中时，停在大约四成的进度上。
          Math.floor(lessonTotal * 0.4)

  return {
    stage: (preparedLessonCount >= lessonTotal ? 'ready' : 'preparing') as Stage,
    preparedLessonCount,
    replayKey,
    show: (next: Stage) => {
      setReplayCount(null)
      setPreset(next)
    },
    replay: () => {
      setReplayCount(0)
      setReplayKey((key) => key + 1)
    },
  }
}

export function CourseSchedulePrepDesignCanvas({
  outline,
  today,
  existingLoad,
}: {
  outline: CourseOutline
  today: Date
  /** 样例里日程上已有的别的课。 */
  existingLoad: ScheduleExistingLoad
}) {
  const [plan, setPlan] = useState<CourseSchedule>(DEFAULT_PLAN)
  const [loadOption, setLoadOption] = useState<LoadOption>('other-course')
  const [pendingMarks, setPendingMarks] = useState<PendingLessonMarks>('faint')
  const load = loadOption === 'other-course' ? existingLoad : NO_LOAD
  const preview = useMemo(
    () => previewCourseSchedule(outline, plan, today, load),
    [outline, plan, today, load]
  )
  const { stage, preparedLessonCount, replayKey, show, replay } = useLessonPrepPreview(
    preview.lessons.length
  )

  return (
    <div className="flex flex-col gap-10">
      {/* 吸顶，滚到卡片下面时也能切换 / 重播。 */}
      <div className="sticky top-0 z-10 -mx-2 -mt-4 flex flex-wrap items-center gap-x-4 gap-y-2 bg-zinc-50/95 px-2 py-3 backdrop-blur-sm">
        <SandboxVariantSwitch
          label="预览阶段"
          options={STAGE_OPTIONS}
          value={stage}
          onValueChange={show}
        />
        <Button
          type="button"
          variant="ghost"
          onClick={replay}
          className="h-7 rounded-full px-2.5 text-xs font-medium text-zinc-500 hover:bg-zinc-200/70 hover:text-zinc-900"
        >
          重播备课过程
        </Button>
        <SandboxVariantSwitch
          label="还没备的课"
          options={PENDING_MARK_OPTIONS}
          value={pendingMarks}
          onValueChange={setPendingMarks}
        />
        <SandboxVariantSwitch
          label="日程里已有的"
          options={LOAD_OPTIONS}
          value={loadOption}
          onValueChange={setLoadOption}
        />
        {/* 卡片里没有改计划的入口；放一个在这里，可以换成一天两节课、只在周末学这些情况来看。 */}
        <div className="flex items-center gap-2">
          <span className="text-xs text-zinc-500">排期计划</span>
          <SchedulePlanButton
            plan={plan}
            today={today}
            onPlanChange={setPlan}
            className="h-6 bg-white text-xs"
          />
        </div>
      </div>

      <section className="flex flex-col gap-3">
        <div className="flex flex-col gap-1">
          <span className="flex min-h-7 items-center text-xs font-medium tracking-wide text-zinc-400">
            方案 8 · 单独一张卡片，小环一天一天亮起来的是备课
          </span>
          <p className="max-w-[36rem] text-[13px] leading-5 text-zinc-500">
            课表确认之后才出现。日期一次到齐，月历一出现就是完整的；之后系统按日期先后备课：小环在转是这天的课正在备，变深是备好了。两个按钮不等备课，从一开始就能点。
          </p>
        </div>
        <CourseSchedulePrepCard
          key={replayKey}
          outline={outline}
          today={today}
          plan={plan}
          preview={preview}
          existingLoad={load}
          preparedLessonCount={preparedLessonCount}
          pendingMarks={pendingMarks}
        />
      </section>
    </div>
  )
}
