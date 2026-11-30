import { useMemo, useState } from 'react'
import { parseISO } from 'date-fns'

import { useCoursesQuery } from '@/features/course'
import { usePlacedTasksQuery } from '@/features/schedule'
import { CourseOutlineCard } from '../outline/CourseOutlineCard'
import { CourseOverviewCard } from '../schedule/CourseOverviewCard'
import { BuildFailureRow } from './BuildFailureRow'
import { BuildStatusRow } from './BuildStatusRow'
import { countLessons, outlineCardState, toCourseOutline } from './buildOutline'
import { shanghaiToday, toBuildCalendar, toExistingLoad } from './buildSchedule'
import { BUILD_PAGE_TEXT, BUILD_STATUS_TEXT, describeConfirmError } from './buildTexts'
import {
  useConfirmBuildMutation,
  useCourseScheduleQuery,
  useKnowledgeMapQuery,
  useSyllabusQuery,
  type BuildStep,
  type CourseBuild,
} from './courseBuildApi'
import { useOutlineReveal } from './useOutlineReveal'

// 知识地图交叉核对完才写进去，课表排完才写进去：之前读到的都是空的，不去读。
const MAP_STEPS: readonly BuildStep[] = ['arrange_syllabus', 'review', 'done']
const SYLLABUS_STEPS: readonly BuildStep[] = ['review', 'done']
const BEFORE_MAP: readonly BuildStep[] = ['draw_map', 'cross_check_map']

/**
 * 消息流最后的卡片：画地图到过目是「知识地图与课表」，确认之后是一门课的全貌。
 *
 * 点了「确认」之后，旧卡片一直停在「确认中…」，等全貌卡片要的东西（地图、课表、
 * 这门课的日程、别的课排在哪几天）都读到了才换过去，中间不空一下。
 */
export function BuildCards({
  build,
  onCancel,
}: {
  build: CourseBuild
  /** 生成中的「取消」：放弃这门课。 */
  onCancel: () => void
}) {
  const { courseId, step } = build
  // 挂载时走到哪一步：浮现只给这一页亲眼看着生成的那部分，刷新、回来时不重演。
  const [mountStep] = useState(step)
  const [today] = useState(() => shanghaiToday(new Date()))
  const done = step === 'done'

  const mapQuery = useKnowledgeMapQuery(courseId, MAP_STEPS.includes(step))
  const syllabusQuery = useSyllabusQuery(courseId, SYLLABUS_STEPS.includes(step))
  const scheduleQuery = useCourseScheduleQuery(courseId, done)
  const confirm = useConfirmBuildMutation(courseId)

  const outline = useMemo(
    () =>
      toCourseOutline(
        SYLLABUS_STEPS.includes(step) ? syllabusQuery.data : undefined,
        MAP_STEPS.includes(step) ? mapQuery.data : undefined
      ),
    [mapQuery.data, step, syllabusQuery.data]
  )
  const calendar = useMemo(
    () => (scheduleQuery.data ? toBuildCalendar(scheduleQuery.data, outline) : null),
    [outline, scheduleQuery.data]
  )
  const tasks = usePlacedTasksQuery({
    start: today,
    end: calendar?.lastDay ?? today,
    enabled: calendar !== null,
  })
  const coursesQuery = useCoursesQuery()
  const existingLoad = useMemo(() => {
    const names = new Map(
      (coursesQuery.data ?? []).flatMap((course) =>
        course.name ? [[course.id, course.name] as const] : []
      )
    )
    return toExistingLoad(tasks.data ?? [], courseId, names)
  }, [courseId, coursesQuery.data, tasks.data])

  const reveal = useOutlineReveal({
    pointTotal: outline.knowledgePoints.length,
    lessonTotal: countLessons(outline),
    revealPoints: BEFORE_MAP.includes(mountStep),
    revealLessons: BEFORE_MAP.includes(mountStep) || mountStep === 'arrange_syllabus',
  })
  const card = outlineCardState({
    pointTotal: outline.knowledgePoints.length,
    lessonTotal: countLessons(outline),
    revealedPoints: reveal.revealedPoints,
    revealedLessons: reveal.revealedLessons,
  })

  const queries = [mapQuery, syllabusQuery, ...(done ? [scheduleQuery] : [])]
  const failed = queries.filter((query) => query.isError)
  if (failed.length > 0) {
    return (
      <BuildFailureRow
        text={BUILD_PAGE_TEXT.loadFailed}
        action={{
          label: BUILD_PAGE_TEXT.retry,
          retry: true,
          onClick: () => failed.forEach((query) => void query.refetch()),
        }}
      />
    )
  }

  const overviewReady =
    done &&
    mapQuery.isSuccess &&
    syllabusQuery.isSuccess &&
    scheduleQuery.isSuccess &&
    (calendar === null || tasks.data !== undefined || tasks.isError)
  if (overviewReady) {
    return (
      <CourseOverviewCard
        title={syllabusQuery.data?.name ?? build.name ?? ''}
        outline={outline}
        calendar={
          calendar
            ? {
                today: parseISO(today),
                plan: calendar.plan,
                schedule: calendar.schedule,
                existingLoad,
              }
            : undefined
        }
      />
    )
  }

  // 刷新、回来时那一半已经生成好了，只是还没读到：先等它，不要先露出一张「生成中」的卡片。
  const waitingForMap = !BEFORE_MAP.includes(mountStep) && MAP_STEPS.includes(step) && mapQuery.isPending
  const waitingForSyllabus =
    !BEFORE_MAP.includes(mountStep) &&
    mountStep !== 'arrange_syllabus' &&
    SYLLABUS_STEPS.includes(step) &&
    syllabusQuery.isPending
  // 一进来就已经确认完了：没有「确认中」可停，等全貌卡片。
  if (waitingForMap || waitingForSyllabus || (done && mountStep === 'done')) {
    return <BuildStatusRow text={BUILD_STATUS_TEXT.loading} />
  }

  return (
    <div className="flex flex-col gap-4">
      <CourseOutlineCard
        title={syllabusQuery.data?.name ?? null}
        outline={outline}
        phase={card.phase}
        progress={card.progress}
        confirming={confirm.isPending || done}
        onCancel={onCancel}
        onConfirm={() => confirm.mutate()}
      />
      {confirm.isError && !done ? (
        <BuildFailureRow text={describeConfirmError(confirm.error)} />
      ) : null}
    </div>
  )
}
