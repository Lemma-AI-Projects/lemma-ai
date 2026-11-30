import { useEffect, useMemo, useState, type ReactNode } from 'react'

import { SandboxVariantSwitch } from '@/components/SandboxVariantSwitch'
import { Button } from '@/components/ui/button'
import type { CourseSchedule } from '@/archive/sandbox/features/home'
import type { CourseOutline } from '../outline/types'
import { CourseScheduleAgendaCard } from './CourseScheduleAgendaCard'
import { CourseScheduleInlineCard } from './CourseScheduleInlineCard'
import { CourseScheduleSentenceCard } from './CourseScheduleSentenceCard'
import { CourseScheduleViewCard } from './CourseScheduleViewCard'
import { previewCourseSchedule } from './previewCourseSchedule'
import type { ScheduleExistingLoad, SchedulePhase } from './types'

// [sandbox] 建课时「排日程」这一步的几套方案对比：不连后端，几套方案吃同一份样例课表、
// 同一份排期计划、同一个阶段状态，方便上下对照。在任何一套里改了计划，几套一起变。
// 选定方案后，其余几套连同本文件一起移除。

const PHASE_OPTIONS: { value: SchedulePhase; label: string }[] = [
  { value: 'planning', label: '排日子中' },
  { value: 'ready', label: '已就绪' },
]

type LoadOption = 'other-course' | 'empty'

const LOAD_OPTIONS: { value: LoadOption; label: string }[] = [
  { value: 'other-course', label: '还在学另一门课' },
  { value: 'empty', label: '空的' },
]

const NO_LOAD: ScheduleExistingLoad = new Map()

// 从首页输入框带过来的排期计划；这里先给一个常见的：每个工作日，1 个月。
const DEFAULT_PLAN: CourseSchedule = {
  weekdays: [0, 1, 2, 3, 4],
  period: '1m',
  endDate: '',
}

// 重播时一节课排多久，以及排完到就绪之间停多久。
const REPLAY_LESSON_MS = 130
const REPLAY_SETTLE_MS = 600

/** 定格在某个阶段，或重播一次「一节一节排日子，然后就绪」的过程。 */
function useSchedulePlanningPreview(lessonTotal: number) {
  const [preset, setPreset] = useState<SchedulePhase>('ready')
  /** 重播排到第几节；比总数多 1 表示播完了；null 表示当前是定格预览。 */
  const [replayCount, setReplayCount] = useState<number | null>(null)

  useEffect(() => {
    if (replayCount === null || replayCount > lessonTotal) {
      return undefined
    }
    const timer = window.setTimeout(
      () => setReplayCount(replayCount + 1),
      replayCount === lessonTotal ? REPLAY_SETTLE_MS : REPLAY_LESSON_MS
    )
    return () => window.clearTimeout(timer)
  }, [lessonTotal, replayCount])

  if (replayCount === null) {
    return {
      phase: preset,
      // 定格在排日子中时，停在大约一半的进度上。
      datedLessonCount: Math.ceil(lessonTotal * 0.55),
      show: setPreset,
      replay: () => setReplayCount(1),
    }
  }
  return {
    phase: (replayCount > lessonTotal ? 'ready' : 'planning') as SchedulePhase,
    datedLessonCount: Math.min(replayCount, lessonTotal),
    show: (next: SchedulePhase) => {
      setReplayCount(null)
      setPreset(next)
    },
    replay: () => setReplayCount(1),
  }
}

function SchemeSection({
  label,
  summary,
  children,
}: {
  label: string
  summary: string
  children: ReactNode
}) {
  return (
    <section className="flex flex-col gap-3">
      <div className="flex flex-col gap-1">
        <span className="flex min-h-7 items-center text-xs font-medium tracking-wide text-zinc-400">
          {label}
        </span>
        <p className="max-w-[36rem] text-[13px] leading-5 text-zinc-500">{summary}</p>
      </div>
      {children}
    </section>
  )
}

export function CourseScheduleDesignCanvas({
  title,
  outline,
  today,
  existingLoad,
}: {
  title: string
  outline: CourseOutline
  today: Date
  /** 样例里日程上已有的别的课。 */
  existingLoad: ScheduleExistingLoad
}) {
  const [plan, setPlan] = useState<CourseSchedule>(DEFAULT_PLAN)
  const [loadOption, setLoadOption] = useState<LoadOption>('other-course')
  const load = loadOption === 'other-course' ? existingLoad : NO_LOAD
  const preview = useMemo(
    () => previewCourseSchedule(outline, plan, today, load),
    [outline, plan, today, load]
  )
  const { phase, datedLessonCount, show, replay } = useSchedulePlanningPreview(
    preview.lessons.length
  )

  const cardProps = {
    title,
    outline,
    today,
    plan,
    onPlanChange: setPlan,
    preview,
    existingLoad: load,
    phase,
    datedLessonCount,
  }

  return (
    <div className="flex flex-col gap-10">
      {/* 几套方案共用阶段状态和样例数据，吸顶以便滚到任意一套时都能切换 / 重播。 */}
      <div className="sticky top-0 z-10 -mx-2 -mt-4 flex flex-wrap items-center gap-x-4 gap-y-2 bg-zinc-50/95 px-2 py-3 backdrop-blur-sm">
        <SandboxVariantSwitch
          label="预览阶段"
          options={PHASE_OPTIONS}
          value={phase}
          onValueChange={show}
        />
        <Button
          type="button"
          variant="ghost"
          onClick={replay}
          className="h-7 rounded-full px-2.5 text-xs font-medium text-zinc-500 hover:bg-zinc-200/70 hover:text-zinc-900"
        >
          重播排日子的过程
        </Button>
        <SandboxVariantSwitch
          label="日程里已有的"
          options={LOAD_OPTIONS}
          value={loadOption}
          onValueChange={setLoadOption}
        />
      </div>

      <SchemeSection
        label="方案 1 · 同一张卡片，多一个视图"
        summary="还是方案 A 的那张卡片，左下角从两个视图变成三个。日程视图是一张月历，一个小环是一节课，点一天看这天学什么。整张卡片只确认一次。"
      >
        <CourseScheduleViewCard {...cardProps} />
      </SchemeSection>

      <SchemeSection
        label="方案 2 · 同一张卡片，日期写进课表"
        summary="不加视图，卡片和方案 A 一样。每节课后面写它排在哪天，收起的单元写从哪天学到哪天。整张卡片只确认一次。"
      >
        <CourseScheduleInlineCard {...cardProps} />
      </SchemeSection>

      <SchemeSection
        label="方案 3 · 单独一张卡片，一句话"
        summary="课表确认之后另起一张卡片。正文只有一句话：按什么计划排、哪天开始、哪天学完；想看每节课的日期再点开。"
      >
        <CourseScheduleSentenceCard {...cardProps} />
      </SchemeSection>

      <SchemeSection
        label="方案 4 · 单独一张卡片，按周列出"
        summary="同样是课表确认之后另起一张卡片。学习日和周期直接摆在卡片里，下面按周列出每天学什么，和课表是同一种树。"
      >
        <CourseScheduleAgendaCard {...cardProps} />
      </SchemeSection>
    </div>
  )
}
