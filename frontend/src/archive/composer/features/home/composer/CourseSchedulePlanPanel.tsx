import { useId } from 'react'

import {
  COMPOSER_PANEL_CLASS_NAME,
  COMPOSER_PANEL_LABEL_CLASS_NAME,
} from '@/archive/composer/features/home/composer/composerMenuStyles'
import { CourseSchedulePeriodField } from '@/archive/composer/features/home/composer/CourseSchedulePeriodField'
import { type CourseSchedule } from '@/archive/composer/features/home/composer/courseSchedule'
import { WeekdayPicker } from '@/archive/composer/features/home/composer/WeekdayPicker'
import { cn } from '@/lib/utils'

// 排期计划的两项设置（学习日、周期），放在一块浅灰面板里。
// 首页输入框的排期菜单和建课时「排日程」的卡片用的是同一块，所以两处长得一样。
// - stacked：上下两组，窄的地方（菜单、弹层）用；
// - columns：左右两组，宽的地方（卡片正文）用。
export function CourseSchedulePlanPanel({
  className,
  layout = 'stacked',
  onValueChange,
  value,
}: {
  className?: string
  layout?: 'stacked' | 'columns'
  onValueChange: (value: CourseSchedule) => void
  value: CourseSchedule
}) {
  const weekdaysLabelId = useId()

  return (
    <div
      className={cn(
        COMPOSER_PANEL_CLASS_NAME,
        'px-2 pt-2 pb-2.5',
        layout === 'stacked' ? 'space-y-3' : 'grid grid-cols-2 items-start gap-x-5',
        className
      )}
    >
      <div>
        <p id={weekdaysLabelId} className={COMPOSER_PANEL_LABEL_CLASS_NAME}>
          学习日
        </p>
        <WeekdayPicker
          appearance="chips"
          aria-labelledby={weekdaysLabelId}
          value={value.weekdays}
          onValueChange={(weekdays) => onValueChange({ ...value, weekdays })}
        />
      </div>
      <CourseSchedulePeriodField
        appearance="chips"
        value={value}
        onValueChange={onValueChange}
      />
    </div>
  )
}
