import { useState, type ReactNode } from 'react'
import { format, parseISO } from 'date-fns'
import {
  BadgeCheck,
  CalendarDays,
  Circle,
  CircleAlert,
  CircleCheck,
  CircleDot,
  CircleSlash,
  GraduationCap,
  ListTree,
  LoaderCircle,
  PencilLine,
  Waypoints,
} from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import {
  Trace,
  TraceCollapsible,
  TraceCollapsibleContent,
  TraceCollapsibleTrigger,
  TraceDescription,
  TraceIcon,
  TraceLine,
  TraceTitle,
} from '@/components/ui/trace'
import type {
  CourseBuildChapter,
  CourseBuildError,
  CourseBuildScheduledLesson,
  CourseBuildState,
} from './courseBuildTypes'

// 一行现在的样子。waiting 是轮到用户了：不转，也不像没开始的那样变淡。
type LineState = 'pending' | 'running' | 'waiting' | 'done' | 'error'

// 失败了但没有逐条原因时，按原因代码说一句。生成和修改都会用到，所以不说是哪一种。
const FAILURE_TEXTS: Record<string, string> = {
  stalled: '后台任务中断了。',
  not_started: '后台任务没有开始。',
  enqueue_failed: '后台任务没有排上队。',
  ai_timeout: 'AI 响应超时。',
  ai_rate_limited: '请求太频繁。',
}

const WEEKDAY_NAMES = ['周日', '周一', '周二', '周三', '周四', '周五', '周六']

function formatDay(isoDate: string): string {
  const date = parseISO(isoDate)
  return `${format(date, 'M月d日')} ${WEEKDAY_NAMES[date.getDay()]}`
}

// 做完之前，图标说的是这一行现在怎么样；做完之后，图标说的是这一行做出来的是什么
// （doneIcon），每一步各不相同。
function StateIcon({ doneIcon, state }: { doneIcon: ReactNode; state: LineState }) {
  if (state === 'running') return <LoaderCircle className="animate-spin" />
  if (state === 'error') return <CircleAlert />
  if (state === 'pending') return <Circle />
  if (state === 'waiting') return <CircleDot />
  return doneIcon
}

function StateLine({
  doneIcon,
  state,
  title,
}: {
  doneIcon: ReactNode
  state: LineState
  title: string
}) {
  return (
    <TraceLine
      // Trace 的行只区分进行中、失败、未开始；做完的和等用户的都不带状态。
      status={state === 'done' || state === 'waiting' ? undefined : state}
      className={state === 'waiting' ? 'text-foreground' : undefined}
    >
      <TraceIcon>
        <StateIcon state={state} doneIcon={doneIcon} />
      </TraceIcon>
      <TraceTitle>{title}</TraceTitle>
    </TraceLine>
  )
}

// 一步：一行字；有内容可看时能展开。用户点过之后以用户的为准。
function Step({
  children,
  defaultOpen = false,
  doneIcon,
  state,
  title,
}: {
  children?: ReactNode
  defaultOpen?: boolean
  doneIcon: ReactNode
  state: LineState
  title: string
}) {
  const [open, setOpen] = useState<boolean>()
  const line = <StateLine state={state} title={title} doneIcon={doneIcon} />

  if (!children) {
    return line
  }

  return (
    <TraceCollapsible open={open ?? defaultOpen} onOpenChange={setOpen}>
      <TraceCollapsibleTrigger>{line}</TraceCollapsibleTrigger>
      <TraceCollapsibleContent>{children}</TraceCollapsibleContent>
    </TraceCollapsible>
  )
}

function FailureReason({ error }: { error: CourseBuildError }) {
  const lines =
    error.problems.length > 0
      ? error.problems
      : [FAILURE_TEXTS[error.code] ?? '这一步没有成功。']

  return (
    <div className="flex flex-col gap-1 text-sm text-destructive">
      {lines.map((line) => (
        <p key={line}>{line}</p>
      ))}
    </div>
  )
}

// 课表：章，展开是单元和每个单元里的课。单元一开始就是展开的，点开一章就能看到全部的课。
function SyllabusDetail({ chapters }: { chapters: CourseBuildChapter[] }) {
  return (
    <Trace>
      {chapters.map((chapter) => (
        <TraceCollapsible key={chapter.name}>
          <TraceCollapsibleTrigger>
            <TraceLine>
              <TraceTitle>{chapter.name}</TraceTitle>
            </TraceLine>
          </TraceCollapsibleTrigger>
          <TraceCollapsibleContent>
            <Trace>
              {chapter.units.map((unit) => (
                <TraceCollapsible key={unit.name} defaultOpen>
                  <TraceCollapsibleTrigger>
                    <TraceLine>
                      <TraceTitle>{unit.name}</TraceTitle>
                    </TraceLine>
                  </TraceCollapsibleTrigger>
                  <TraceCollapsibleContent>
                    <Trace>
                      {unit.lessons.map((lesson) => (
                        <TraceLine key={lesson.number}>
                          <TraceTitle>
                            第 {lesson.number} 课 {lesson.title}
                          </TraceTitle>
                        </TraceLine>
                      ))}
                    </Trace>
                  </TraceCollapsibleContent>
                </TraceCollapsible>
              ))}
            </Trace>
          </TraceCollapsibleContent>
        </TraceCollapsible>
      ))}
    </Trace>
  )
}

function ScheduleDetail({ lessons }: { lessons: CourseBuildScheduledLesson[] }) {
  return (
    <Trace>
      {lessons.map((lesson) => (
        <TraceLine key={lesson.number}>
          <TraceTitle>
            第 {lesson.number} 课 {lesson.title}
          </TraceTitle>
          <TraceDescription>{formatDay(lesson.date)}</TraceDescription>
        </TraceLine>
      ))}
    </Trace>
  )
}

// 对话里的课程卡片（V6）：交接之后，这门课后台做到了哪一步、等不等用户、成没成。
//
// 一行汇总，展开是各个步骤：画知识地图、排课、确认；正在按意见修改（或修改失败）时
// 中间多一步「按意见修改」。做完的步骤能再展开看内容（知识点、章节和课、每节课排在哪天），
// 失败的步骤展开是原因。汇总在确认之前一直展开着，确认之后收起；用户点过之后以用户的为准。
//
// 和 V5 相比，照后端现在的做法改了三处：
// - 没有「重试」「确认」两个按钮了。确认、再试、提修改意见都在对话里的问卷上做，卡片只显示。
// - 认得「按意见修改」这一步。修改中和修改失败时，知识地图和课表还是上一版，照常能展开看。
// - 认得「内容写好了，对话里的介绍和问卷还没写完」这一段：这时不说「等待确认」，问卷还没出来。
//   生成之后和修改之后都有这一段，建课状态分不出是哪一种，所以汇总只说「正在准备课程介绍」。
export function ConversationCourseBuildV6({
  build,
  chapters,
  hasPlan,
  knowledgePoints,
  name,
  scheduledLessons,
}: {
  // 这门课的建课状态；null 是这门课已经查不到了（被删除）。
  build: CourseBuildState | null
  // 课表里的章、单元和课；排课写入之前是空的。
  chapters: CourseBuildChapter[]
  // 这门课有没有排期计划：有的话，确认的同时会排进日程。
  hasPlan: boolean
  // 知识点的名称；知识地图写入之前是空的。
  knowledgePoints: string[]
  // 课程名；排课写入之前是 null。
  name: string | null
  // 每节课排在哪天；确认之前、或者没有排期计划时是空的。
  scheduledLessons: CourseBuildScheduledLesson[]
}) {
  const [open, setOpen] = useState<boolean>()

  if (build === null) {
    return (
      <Trace data-course-build-trace="">
        <TraceLine status="pending">
          <TraceIcon>
            <CircleSlash />
          </TraceIcon>
          <TraceTitle>课程已删除</TraceTitle>
        </TraceLine>
      </Trace>
    )
  }

  const { step, status, error } = build
  const failed = status === 'failed'
  const hasMap = step !== 'draw_map'
  const hasSyllabus = hasMap && step !== 'arrange_syllabus'
  const revising = step === 'revise'
  // 轮到用户过目了：介绍和问卷已经在对话里。
  const reviewing = step === 'review' && status === 'waiting_user'
  const named = name ? `：${name}` : ''

  const mapState: LineState = hasMap ? 'done' : failed ? 'error' : 'running'
  const syllabusState: LineState = hasSyllabus
    ? 'done'
    : !hasMap
      ? 'pending'
      : failed
        ? 'error'
        : 'running'
  const reviseState: LineState = failed ? 'error' : 'running'
  const confirmState: LineState = step === 'done' ? 'done' : reviewing ? 'waiting' : 'pending'

  const summary: { state: LineState; title: string; doneIcon?: ReactNode } =
    step === 'done'
      ? { state: 'done', title: `课程已确认${named}`, doneIcon: <BadgeCheck /> }
      : reviewing
        ? { state: 'done', title: `课程已生成${named}`, doneIcon: <GraduationCap /> }
        : step === 'review'
          ? { state: 'running', title: '正在准备课程介绍' }
          : revising
            ? failed
              ? { state: 'error', title: '修改没有成功' }
              : { state: 'running', title: '正在修改课程' }
            : failed
              ? { state: 'error', title: '课程生成失败' }
              : { state: 'running', title: '正在生成课程' }

  return (
    <Trace data-course-build-trace="">
      <TraceCollapsible open={open ?? step !== 'done'} onOpenChange={setOpen}>
        <TraceCollapsibleTrigger>
          <StateLine state={summary.state} title={summary.title} doneIcon={summary.doneIcon} />
        </TraceCollapsibleTrigger>
        <TraceCollapsibleContent>
          <Trace>
            <Step
              state={mapState}
              doneIcon={<Waypoints />}
              title={
                mapState === 'done'
                  ? '画好了知识地图'
                  : mapState === 'error'
                    ? '画知识地图失败'
                    : '正在画知识地图'
              }
              defaultOpen={mapState === 'error'}
            >
              {mapState === 'error' && error ? (
                <FailureReason error={error} />
              ) : mapState === 'done' && knowledgePoints.length > 0 ? (
                <div className="flex flex-wrap gap-1.5">
                  {knowledgePoints.map((point) => (
                    <Badge key={point} variant="secondary">
                      {point}
                    </Badge>
                  ))}
                </div>
              ) : undefined}
            </Step>

            <Step
              state={syllabusState}
              doneIcon={<ListTree />}
              title={
                syllabusState === 'done'
                  ? '排好了课'
                  : syllabusState === 'error'
                    ? '排课失败'
                    : syllabusState === 'running'
                      ? '正在排课'
                      : '排课'
              }
              // 课表写好之后、确认之前一直摊开着：这是要用户过目的内容。
              // 修改中也不收起来（这时看到的还是上一版），页面不会来回跳。
              defaultOpen={syllabusState === 'error' || (hasSyllabus && step !== 'done')}
            >
              {syllabusState === 'error' && error ? (
                <FailureReason error={error} />
              ) : syllabusState === 'done' && chapters.length > 0 ? (
                <SyllabusDetail chapters={chapters} />
              ) : undefined}
            </Step>

            {revising ? (
              <Step
                state={reviseState}
                doneIcon={<PencilLine />}
                title={reviseState === 'error' ? '按意见修改失败' : '正在按意见修改'}
                defaultOpen={reviseState === 'error'}
              >
                {reviseState === 'error' && error ? <FailureReason error={error} /> : undefined}
              </Step>
            ) : null}

            <Step
              state={confirmState}
              // 排进了日程是一张日历；没有排期计划的课程只是确认了，还是对勾。
              doneIcon={hasPlan ? <CalendarDays /> : <CircleCheck />}
              title={
                confirmState === 'done'
                  ? hasPlan
                    ? '排进了日程'
                    : '已确认'
                  : confirmState === 'waiting'
                    ? '等待确认'
                    : hasPlan
                      ? '确认并排进日程'
                      : '确认课程'
              }
            >
              {confirmState === 'done' && scheduledLessons.length > 0 ? (
                <ScheduleDetail lessons={scheduledLessons} />
              ) : undefined}
            </Step>
          </Trace>
        </TraceCollapsibleContent>
      </TraceCollapsible>
    </Trace>
  )
}
