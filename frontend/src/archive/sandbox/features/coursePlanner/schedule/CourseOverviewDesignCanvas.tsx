import { useMemo, useState } from 'react'

import { SandboxVariantSwitch } from '@/components/SandboxVariantSwitch'
import type { CourseSchedule } from '@/archive/sandbox/features/home'
import type { CourseOutline } from '../outline/types'
import { CourseOverviewCard, type CourseOverviewHeightMode } from './CourseOverviewCard'
import { previewCourseSchedule } from './previewCourseSchedule'
import { SchedulePlanButton } from './ScheduleCardParts'
import type { ScheduleExistingLoad } from './types'

// [sandbox] 定下来的方案：建课的最后一张卡片。
//
// 用户确认了知识地图和课表之后，系统直接排好日程，然后出现这张卡片；没有进行中的阶段，也没有再确认一次。
// 第一行的两个开关只是换样例数据，用来看不同的计划排出来是什么样，不是卡片的一部分。
// 下面的开关是这张卡片还没定的地方：切换视图时高度怎么办。

type LoadOption = 'other-course' | 'empty'

const LOAD_OPTIONS: { value: LoadOption; label: string }[] = [
  { value: 'other-course', label: '还在学另一门课' },
  { value: 'empty', label: '空的' },
]

const HEIGHT_MODE_OPTIONS: { value: CourseOverviewHeightMode; label: string }[] = [
  { value: 'animate', label: '高度过渡' },
  { value: 'fixed', label: '固定高度' },
  { value: 'tallest', label: '取最高' },
  { value: 'jump', label: '现状' },
]

const NO_LOAD: ScheduleExistingLoad = new Map()

// 从首页输入框带过来的排期计划；这里先给一个常见的：每个工作日，1 个月。
const DEFAULT_PLAN: CourseSchedule = {
  weekdays: [0, 1, 2, 3, 4],
  period: '1m',
  endDate: '',
}

export function CourseOverviewDesignCanvas({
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
  const [heightMode, setHeightMode] = useState<CourseOverviewHeightMode>('animate')
  const load = loadOption === 'other-course' ? existingLoad : NO_LOAD
  const schedule = useMemo(
    () => previewCourseSchedule(outline, plan, today, load),
    [outline, plan, today, load]
  )

  return (
    <div className="flex flex-col gap-10">
      <div className="sticky top-0 z-10 -mx-2 -mt-4 flex flex-wrap items-center gap-x-4 gap-y-2 bg-zinc-50/95 px-2 py-3 backdrop-blur-sm">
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
          label="日程里已有的"
          options={LOAD_OPTIONS}
          value={loadOption}
          onValueChange={setLoadOption}
        />
        <div className="basis-full" />
        <SandboxVariantSwitch
          label="切换时的高度"
          options={HEIGHT_MODE_OPTIONS}
          value={heightMode}
          onValueChange={setHeightMode}
        />
      </div>

      <section className="flex flex-col gap-3">
        <div className="flex flex-col gap-1">
          <span className="flex min-h-7 items-center text-xs font-medium tracking-wide text-zinc-400">
            最终卡片 · 一门课的全貌
          </span>
          <p className="max-w-[36rem] text-[13px] leading-5 text-zinc-500">
            确认了知识地图和课表之后，日程直接排好，出现的就是这张卡片。右下角只有三个视图的切换，没有「编辑」和「确认」。
          </p>
        </div>
        <CourseOverviewCard
          title={title}
          outline={outline}
          today={today}
          plan={plan}
          schedule={schedule}
          existingLoad={load}
          heightMode={heightMode}
        />
      </section>
    </div>
  )
}
