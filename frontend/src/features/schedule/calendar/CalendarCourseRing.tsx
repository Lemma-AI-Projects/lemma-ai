import { CircularProgress } from '@/components/CircularProgress'
import { tallyPercent, type TaskTally } from './scheduleCalendarShared'

const RING_SIZE = 14

// 课程名旁边的小圆环：这门课这个月做完了多少。这个月没有安排时不画，但位置留着。
export function CalendarCourseRing({ tally }: { tally: TaskTally }) {
  if (tally.total === 0) {
    return (
      <span
        aria-hidden
        className="shrink-0"
        style={{ width: RING_SIZE, height: RING_SIZE }}
      />
    )
  }

  return (
    <CircularProgress
      value={tallyPercent(tally)}
      size={RING_SIZE}
      strokeWidth={2.5}
      trackColor="#d4d4d8"
    />
  )
}
