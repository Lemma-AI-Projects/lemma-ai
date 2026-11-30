import { CalendarCourseRing } from './CalendarCourseRing'
import { CalendarFilterMenu, type CalendarFilterOption } from './CalendarFilterMenu'
import { type CalendarFilters, type TaskStatusFilter } from './calendarFilters'
import { sumTallies, type CourseSummary } from './scheduleCalendarShared'

const STATUS_OPTIONS: CalendarFilterOption<TaskStatusFilter>[] = [
  { value: 'all', label: 'All tasks' },
  { value: 'todo', label: 'To do' },
  { value: 'done', label: 'Done' },
]

// 顶栏里的两枚筛选胶囊：哪门课、做完没有。
// 课程菜单里每门课前面的小圆环，是这门课这个月做完了多少。
// `keepStatusWhole`：地方不够时只截短课程的名字，「做完没有」那一枚不压窄（它的字本来就短）。
// `plainWhenApplied`：选了具体的一项之后，胶囊的样子和没筛时一样（见 CalendarFilterMenu）。
export function CalendarFilterBar({
  courses,
  filters,
  keepStatusWhole = false,
  plainWhenApplied = false,
}: {
  courses: CourseSummary[]
  filters: CalendarFilters
  keepStatusWhole?: boolean
  plainWhenApplied?: boolean
}) {
  const courseOptions: CalendarFilterOption<string | null>[] = [
    {
      value: null,
      label: 'All courses',
      leading: <CalendarCourseRing tally={sumTallies(courses)} />,
    },
    ...courses.map((summary) => ({
      value: summary.course.id,
      label: summary.course.title,
      leading: <CalendarCourseRing tally={summary} />,
    })),
  ]

  return (
    <div className="flex min-w-0 items-center gap-1.5">
      <CalendarFilterMenu
        label="Course"
        menuClassName="max-w-80"
        plainWhenApplied={plainWhenApplied}
        options={courseOptions}
        value={filters.selectedCourse}
        onPreview={filters.previewCourse}
        onSelect={filters.selectCourse}
      />
      <CalendarFilterMenu
        label="Status"
        menuClassName="min-w-36"
        plainWhenApplied={plainWhenApplied}
        triggerClassName={keepStatusWhole ? 'shrink-0' : undefined}
        options={STATUS_OPTIONS}
        value={filters.selectedStatus}
        onPreview={filters.previewStatus}
        onSelect={filters.selectStatus}
      />
    </div>
  )
}
