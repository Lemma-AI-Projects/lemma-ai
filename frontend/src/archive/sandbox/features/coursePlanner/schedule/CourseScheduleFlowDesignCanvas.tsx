import { useEffect, useMemo, useState, type ReactNode } from 'react'

import { SandboxVariantSwitch } from '@/components/SandboxVariantSwitch'
import { Button } from '@/components/ui/button'
import type { CourseSchedule } from '@/archive/sandbox/features/home'
import type { CourseOutline, OutlinePhase } from '../outline/types'
import { CourseScheduleDatedSyllabusCard } from './CourseScheduleDatedSyllabusCard'
import { CourseScheduleReflowAgendaCard } from './CourseScheduleReflowAgendaCard'
import { CourseScheduleTransitionCard } from './CourseScheduleTransitionCard'
import { previewCourseSchedule } from './previewCourseSchedule'
import { SchedulePlanButton } from './ScheduleCardParts'
import type { ScheduleExistingLoad } from './types'

// [sandbox] 「排日程」第二轮的方案对比。和第一轮的区别：没有「排日子中」这个阶段。
//
// 后端的试排一次返回全部日期，所以这里只有课程生成本身的两个阶段：
// 「编排课表」（课一节一节编排出来，这一步是真的要花时间的）和「已就绪」（课表和日期都到了）。
// 几套方案吃同一份样例课表、同一份排期计划、同一个阶段；在任何一套里改了计划，几套一起变。
// 选定方案后，其余几套连同本文件一起移除。

type Stage = 'scheduling' | 'ready'

const STAGE_OPTIONS: { value: Stage; label: string }[] = [
  { value: 'scheduling', label: '编排课表' },
  { value: 'ready', label: '已就绪' },
]

type LoadOption = 'other-course' | 'empty'

const LOAD_OPTIONS: { value: LoadOption; label: string }[] = [
  { value: 'other-course', label: '还在学另一门课' },
  { value: 'empty', label: '空的' },
]

type TransitionOption = 'fly' | 'cut'

const TRANSITION_OPTIONS: { value: TransitionOption; label: string }[] = [
  { value: 'fly', label: '转场' },
  { value: 'cut', label: '直接切换' },
]

type SteppingOption = 'step' | 'click'

const STEPPING_OPTIONS: { value: SteppingOption; label: string }[] = [
  { value: 'step', label: '划过和方向键' },
  { value: 'click', label: '只能点' },
]

const NO_LOAD: ScheduleExistingLoad = new Map()

// 从首页输入框带过来的排期计划；这里先给一个常见的：每个工作日，1 个月。
const DEFAULT_PLAN: CourseSchedule = {
  weekdays: [0, 1, 2, 3, 4],
  period: '1m',
  endDate: '',
}

// 重播时：开始前停多久、一节课编排多久、最后一节编排完到就绪之间隔多久。
const REPLAY_START_MS = 400
const REPLAY_LESSON_MS = 420
const REPLAY_READY_MS = 700

/** 定格在某个阶段，或重播一次「课表一节一节编排出来，然后就绪」的过程。 */
function useGenerationPreview(lessonTotal: number) {
  const [preset, setPreset] = useState<Stage>('ready')
  /** 重播编排到第几节；比总数多 1 表示已经就绪；null 表示当前是定格预览。 */
  const [replayCount, setReplayCount] = useState<number | null>(null)

  useEffect(() => {
    if (replayCount === null || replayCount > lessonTotal) {
      return undefined
    }
    const timer = window.setTimeout(
      () => setReplayCount(replayCount + 1),
      replayCount === 0
        ? REPLAY_START_MS
        : replayCount === lessonTotal
          ? REPLAY_READY_MS
          : REPLAY_LESSON_MS
    )
    return () => window.clearTimeout(timer)
  }, [lessonTotal, replayCount])

  const replaying = replayCount !== null
  const stage: Stage = replaying
    ? replayCount > lessonTotal
      ? 'ready'
      : 'scheduling'
    : preset
  return {
    stage,
    phase: stage as OutlinePhase,
    // 定格在编排课表时，停在大约一半的进度上。
    lessonCount: replaying
      ? Math.min(replayCount, lessonTotal)
      : Math.ceil(lessonTotal * 0.55),
    show: (next: Stage) => {
      setReplayCount(null)
      setPreset(next)
    },
    replay: () => setReplayCount(0),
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

export function CourseScheduleFlowDesignCanvas({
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
  const [transition, setTransition] = useState<TransitionOption>('fly')
  const [stepping, setStepping] = useState<SteppingOption>('step')
  const load = loadOption === 'other-course' ? existingLoad : NO_LOAD
  const preview = useMemo(
    () => previewCourseSchedule(outline, plan, today, load),
    [outline, plan, today, load]
  )
  const { stage, phase, lessonCount, show, replay } = useGenerationPreview(
    preview.lessons.length
  )

  const cardProps = {
    title,
    outline,
    phase,
    progress: { knowledgePointCount: outline.knowledgePoints.length, lessonCount },
    today,
    plan,
    onPlanChange: setPlan,
    // 日期跟着编排好的课表一起到：就绪之前没有。
    preview: stage === 'ready' ? preview : null,
    existingLoad: load,
  }

  return (
    <div className="flex flex-col gap-10">
      {/* 几套方案共用阶段状态和样例数据，吸顶以便滚到任意一套时都能切换 / 重播。 */}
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
          重播生成过程
        </Button>
        <SandboxVariantSwitch
          label="日程里已有的"
          options={LOAD_OPTIONS}
          value={loadOption}
          onValueChange={setLoadOption}
        />
        {/* 方案 5 的卡片里没有改计划的入口；放一个在这里，可以看着它的日历改计划。 */}
        <div className="flex items-center gap-2">
          <span className="text-xs text-zinc-500">排期计划</span>
          <SchedulePlanButton
            plan={plan}
            today={today}
            onPlanChange={setPlan}
            className="h-6 bg-white text-xs"
          />
        </div>
        <SandboxVariantSwitch
          label="方案 5 切视图"
          options={TRANSITION_OPTIONS}
          value={transition}
          onValueChange={setTransition}
        />
        <SandboxVariantSwitch
          label="方案 5 逐天看"
          options={STEPPING_OPTIONS}
          value={stepping}
          onValueChange={setStepping}
        />
      </div>

      <SchemeSection
        label="方案 5 · 三个视图，课在课表和日历之间走动"
        summary="由方案 1 来。课表编排完，日期一起到，卡片当场就绪。切到日程时，每节课的小环从课表里飞到它那天；在日历上划过或者用方向键，可以一天一天地看；改了计划（用上面的「排期计划」），小环滑到新的日子。"
      >
        <CourseScheduleTransitionCard
          {...cardProps}
          viewTransition={transition === 'fly'}
          dayStepping={stepping === 'step'}
        />
      </SchemeSection>

      <SchemeSection
        label="方案 6 · 日期写进课表，一起出现"
        summary="由方案 2 来。课表一节一节编排出来，编排完的那一刻所有日期同时出现。改了计划，只有变了的日期原地换成新的。"
      >
        <CourseScheduleDatedSyllabusCard {...cardProps} />
      </SchemeSection>

      <SchemeSection
        label="方案 7 · 按周列出，改计划时平滑更新"
        summary="由方案 4 来。课表确认之后才出现，一出现就是完整的。改学习日或周期时，列表平滑地换成新的一份：挪了位置的滑过去，新露出来的淡入。课在列表里始终按顺序排着，所以每一行挪得不多。"
      >
        {stage === 'ready' ? (
          <CourseScheduleReflowAgendaCard {...cardProps} />
        ) : (
          <p className="text-[13px] leading-5 text-zinc-400">
            这张卡片在课表确认之后才出现。
          </p>
        )}
      </SchemeSection>
    </div>
  )
}
