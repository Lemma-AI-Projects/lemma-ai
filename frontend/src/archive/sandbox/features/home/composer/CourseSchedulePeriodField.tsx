import { useId } from 'react'
import { ToggleGroup as ToggleGroupPrimitive } from 'radix-ui'

import {
  COMPOSER_PANEL_FIELD_CLASS_NAME,
  COMPOSER_PANEL_IDLE_HOVER_CLASS_NAME,
  COMPOSER_PANEL_LABEL_CLASS_NAME,
  COMPOSER_PANEL_SELECTED_CLASS_NAME,
} from '@/archive/sandbox/features/home/composer/composerMenuStyles'
import { CourseScheduleEndDatePicker } from '@/archive/sandbox/features/home/composer/CourseScheduleEndDatePicker'
import {
  COURSE_SCHEDULE_PERIOD_OPTIONS,
  isCourseScheduleEndDatePast,
  type CourseSchedule,
} from '@/archive/sandbox/features/home/composer/courseSchedule'
import { cn } from '@/lib/utils'

// 排期面板里的「周期」一栏：这门课一共排多久；选「到某天」时多出一枚选截止日的胶囊。
// 四个等宽的胶囊，选中的变成白片（与 WeekdayPicker 配套）。
export function CourseSchedulePeriodField({
  onValueChange,
  value,
}: {
  onValueChange: (value: CourseSchedule) => void
  value: CourseSchedule
}) {
  const labelId = useId()
  const dateErrorId = useId()
  const isEndDatePast = isCourseScheduleEndDatePast(value)

  return (
    <div>
      <p id={labelId} className={COMPOSER_PANEL_LABEL_CLASS_NAME}>
        周期
      </p>
      <div>
        <ToggleGroupPrimitive.Root
          type="single"
          value={value.period}
          onValueChange={(next) => {
            const option = COURSE_SCHEDULE_PERIOD_OPTIONS.find(
              (item) => item.value === next
            )
            if (option) {
              onValueChange({ ...value, period: option.value })
            }
          }}
          aria-labelledby={labelId}
          className="flex w-full gap-1"
        >
          {COURSE_SCHEDULE_PERIOD_OPTIONS.map((option) => (
            <ToggleGroupPrimitive.Item
              key={option.value}
              value={option.value}
              className={cn(
                'h-7 min-w-0 flex-1 rounded-full text-xs whitespace-nowrap outline-none transition-colors focus-visible:ring-2 focus-visible:ring-zinc-300',
                value.period === option.value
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

        {value.period === 'date' && (
          <CourseScheduleEndDatePicker
            value={value.endDate}
            onValueChange={(endDate) => onValueChange({ ...value, endDate })}
            invalid={isEndDatePast}
            aria-describedby={isEndDatePast ? dateErrorId : undefined}
            // 截止日胶囊：和上面的选项隔开一点，和选中项同一种白色填充。
            className={cn('mt-2', COMPOSER_PANEL_FIELD_CLASS_NAME)}
          />
        )}
        {isEndDatePast && (
          <p
            id={dateErrorId}
            className="pt-1.5 text-xs leading-4 text-destructive"
          >
            这个日期已经过了，选今天之后的一天。
          </p>
        )}
      </div>
    </div>
  )
}
