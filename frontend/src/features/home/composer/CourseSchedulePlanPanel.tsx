import { useId } from 'react'

import {
  COMPOSER_PANEL_CLASS_NAME,
  COMPOSER_PANEL_LABEL_CLASS_NAME,
} from '@/features/home/composer/composerMenuStyles'
import { CourseSchedulePeriodField } from '@/features/home/composer/CourseSchedulePeriodField'
import { type CourseSchedule } from '@/features/home/composer/courseSchedule'
import { WeekdayPicker } from '@/features/home/composer/WeekdayPicker'
import { cn } from '@/lib/utils'

// 排期计划的两项设置（学习日、周期），上下两组，放在一块浅灰面板里。
export function CourseSchedulePlanPanel({
  onValueChange,
  value,
}: {
  onValueChange: (value: CourseSchedule) => void
  value: CourseSchedule
}) {
  const weekdaysLabelId = useId()

  return (
    <div
      className={cn(COMPOSER_PANEL_CLASS_NAME, 'space-y-3 px-2 pt-2 pb-2.5')}
    >
      <div>
        <p id={weekdaysLabelId} className={COMPOSER_PANEL_LABEL_CLASS_NAME}>
          学习日
        </p>
        <WeekdayPicker
          aria-labelledby={weekdaysLabelId}
          value={value.weekdays}
          onValueChange={(weekdays) => onValueChange({ ...value, weekdays })}
        />
      </div>
      <CourseSchedulePeriodField value={value} onValueChange={onValueChange} />
    </div>
  )
}
