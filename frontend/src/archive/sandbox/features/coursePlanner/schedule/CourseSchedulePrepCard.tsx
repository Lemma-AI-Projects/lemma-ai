import { useMemo } from 'react'

import type { CourseSchedule } from '@/archive/sandbox/features/home'
import { OutlineCard, OutlineHeading } from '../outline/OutlineCardParts'
import { buildOutlineIndex } from '../outline/outlineIndex'
import type { CourseOutline, LessonMarkerStyle } from '../outline/types'
import { ScheduleStepFooter } from './ScheduleCardParts'
import { SchedulePrepCalendar, type PendingLessonMarks } from './SchedulePrepCalendar'
import type { CourseSchedulePreview, ScheduleExistingLoad } from './types'

/** 备课进行中时的标题，也是读屏读到转圈时说的话。 */
const PREPARING_LABEL = '正在备课'

/**
 * 方案 8：日程单独一张卡片，日期一次到齐，小环一天一天亮起来表示备课进度。
 *
 * 排日程是课表确认之后的一个单独的过程。后端算日期是一次算完的，所以月历一出现就是完整的，
 * 没有「排日子中」。「一天一天推进」的画面留着，换了意思：系统按日期先后给每节课备课，
 * 这件事是真的要花时间、真的一节一节做的。
 *
 * - 月历和方案 1 是同一张：学习日是浅灰片，一个小环是一节课，点一天看这天学什么。
 * - 正在备的那节课小环在转、它那天的片变深，下面跟着显示那一天；备好的小环变成深色留在那里。
 * - 备课在后台进行，什么都不等它：两个按钮从一开始就能点，任何一天也都能点。
 */
export function CourseSchedulePrepCard({
  outline,
  today,
  plan,
  preview,
  existingLoad,
  preparedLessonCount,
  pendingMarks = 'faint',
  lessonMarker,
  onConfirm,
  onSkip,
}: {
  outline: CourseOutline
  today: Date
  /** 排期计划：每周哪几天学、一共排多久。 */
  plan: CourseSchedule
  /** 试排的结果，一次给全。卡片在日期到了之后才出现。 */
  preview: CourseSchedulePreview
  existingLoad: ScheduleExistingLoad
  /** 已经备好的课数（按课表顺序）；下一节正在备。等于总数就是全部备好了。 */
  preparedLessonCount: number
  pendingMarks?: PendingLessonMarks
  lessonMarker?: LessonMarkerStyle
  onConfirm?: () => void
  /** 这门课先不排进日程。 */
  onSkip?: () => void
}) {
  const index = useMemo(() => buildOutlineIndex(outline), [outline])
  const preparing = preparedLessonCount < preview.lessons.length

  return (
    <OutlineCard>
      <OutlineHeading busyLabel={preparing ? PREPARING_LABEL : undefined}>
        {preparing ? PREPARING_LABEL : '课已备好'}
      </OutlineHeading>

      <SchedulePrepCalendar
        className="mt-3"
        plan={plan}
        today={today}
        preview={preview}
        preparedLessonCount={preparedLessonCount}
        pendingMarks={pendingMarks}
        existingLoad={existingLoad}
        index={index}
        lessonMarker={lessonMarker}
      />

      {/* 日期已经到齐，排不排进日程不用等备课。 */}
      <ScheduleStepFooter phase="ready" onSkip={onSkip} onConfirm={onConfirm} />
    </OutlineCard>
  )
}
