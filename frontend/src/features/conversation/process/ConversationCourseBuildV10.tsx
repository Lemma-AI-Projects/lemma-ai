import { useState, type ReactNode } from 'react'
import {
  BookOpenCheck,
  Circle,
  CircleAlert,
  CircleMinus,
  CircleSlash,
  GraduationCap,
  ListTree,
  LoaderCircle,
  MessageSquareText,
  PencilLine,
  PencilOff,
  Waypoints,
} from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import {
  Trace,
  TraceCollapsible,
  TraceCollapsibleContent,
  TraceCollapsibleTrigger,
  TraceIcon,
  TraceLine,
  TraceTitle,
} from '@/components/ui/trace'
import type {
  CourseBuildChapter,
  CourseBuildError,
  CourseBuildRun,
  CourseBuildStep,
} from './courseBuildTypes'

type LineState = 'pending' | 'running' | 'done' | 'error'

// 失败了但没有逐条原因时，按原因代码说一句。
const FAILURE_TEXTS: Record<string, string> = {
  stalled: '后台任务中断了。',
  not_started: '后台任务没有开始。',
  enqueue_failed: '后台任务没有排上队。',
  internal_error: '后台任务出错了。',
  ai_timeout: 'AI 响应超时。',
  ai_provider_error: 'AI 服务暂时不可用。',
  ai_rate_limited: '请求太频繁。',
}

function StateIcon({ doneIcon, state }: { doneIcon?: ReactNode; state: LineState }) {
  if (state === 'running') return <LoaderCircle className="animate-spin" />
  if (state === 'error') return <CircleAlert />
  if (state === 'pending') return <Circle />
  return doneIcon ?? null
}

function StateLine({
  doneIcon,
  state,
  title,
}: {
  doneIcon?: ReactNode
  state: LineState
  title: string
}) {
  return (
    <TraceLine status={state === 'done' ? undefined : state}>
      <TraceIcon>
        <StateIcon state={state} doneIcon={doneIcon} />
      </TraceIcon>
      <TraceTitle>{title}</TraceTitle>
    </TraceLine>
  )
}

function Step({
  children,
  defaultOpen = false,
  doneIcon,
  state,
  title,
}: {
  children?: ReactNode
  defaultOpen?: boolean
  doneIcon?: ReactNode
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
    <div className="flex flex-col gap-1 text-destructive">
      {lines.map((line) => (
        <p key={line}>{line}</p>
      ))}
    </div>
  )
}

function RevisionDetail({ changes, unmet }: { changes: string[]; unmet: string[] }) {
  return (
    <div className="flex flex-col gap-2">
      {changes.length > 0 ? (
        <div className="flex flex-col gap-1">
          {changes.map((line) => (
            <p key={line}>{line}</p>
          ))}
        </div>
      ) : null}
      {unmet.length > 0 ? (
        <div
          className={
            changes.length > 0 ? 'flex flex-col gap-1 border-t pt-1.5' : 'flex flex-col gap-1'
          }
        >
          {unmet.map((line) => (
            <p key={line}>{line}</p>
          ))}
        </div>
      ) : null}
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

function ClosingStep({ error, state }: { error: CourseBuildError | null; state: LineState }) {
  return (
    <Step
      state={state}
      doneIcon={<MessageSquareText />}
      title={
        state === 'done'
          ? '准备好了课程介绍'
          : state === 'running'
            ? '正在准备课程介绍'
            : state === 'error'
              ? '准备课程介绍失败'
              : '准备课程介绍'
      }
      defaultOpen={state === 'error'}
    >
      {state === 'error' && error ? <FailureReason error={error} /> : undefined}
    </Step>
  )
}

function summaryOf(
  run: CourseBuildRun,
  isRevision: boolean
): { state: LineState; title: string; doneIcon?: ReactNode } {
  if (run.result === 'running') {
    if (run.kind === 'retry') return { state: 'running', title: '正在重试' }
    return { state: 'running', title: isRevision ? '正在修改课程' : '正在生成课程' }
  }
  if (run.result === 'succeeded') {
    return isRevision
      ? { state: 'done', title: '课程已修改', doneIcon: <BookOpenCheck /> }
      : { state: 'done', title: '课程已生成', doneIcon: <GraduationCap /> }
  }
  if (run.result === 'unchanged') {
    return { state: 'done', title: '课程没有改动', doneIcon: <CircleMinus /> }
  }
  if (run.result === 'abandoned') {
    return { state: 'done', title: '已放弃修改', doneIcon: <CircleSlash /> }
  }
  if (run.kind === 'retry') {
    return { state: 'error', title: '重试没有成功' }
  }
  return { state: 'error', title: isRevision ? '修改没有成功' : '课程生成失败' }
}

// 对话里的课程过程卡片（V10）：交接、修改、再试一次各自挂一张，每张只显示自己那一次运行。
//
// - result 是 running 时这张卡片是活的，照建课状态的 step 显示进行到哪一步；
//   其余的卡片停在自己的 result 上，后面的运行和确认不会再改它。
// - 生成和重做生成的重试是三步：画知识地图、排课、准备课程介绍；
//   修改和重做修改的重试是两步：按意见修改、准备课程介绍。
export function ConversationCourseBuildV10({
  activeStep,
  chapters = [],
  defaultOpen = true,
  knowledgePoints = [],
  run,
}: {
  // run.result === 'running' 时建课状态所在的步骤；其余卡片不看它。
  activeStep?: CourseBuildStep
  chapters?: CourseBuildChapter[]
  defaultOpen?: boolean
  knowledgePoints?: string[]
  // 这张卡片对应的运行记录；课程已删除时是 null。
  run: CourseBuildRun | null
}) {
  const [open, setOpen] = useState<boolean>()

  if (run === null) {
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

  const isRevision = run.kind === 'revise' || run.revision !== null
  const summary = summaryOf(run, isRevision)

  if (isRevision) {
    const stopped = run.result === 'failed' || run.result === 'abandoned'
    const atClosing =
      run.result === 'running' && (activeStep === 'review' || activeStep === 'done')
    const reviseState: LineState = stopped
      ? run.failedStep === 'review'
        ? 'done'
        : 'error'
      : run.result === 'running' && !atClosing
        ? 'running'
        : 'done'
    const closingState: LineState = stopped
      ? run.failedStep === 'review'
        ? 'error'
        : 'pending'
      : run.result === 'running'
        ? atClosing
          ? 'running'
          : 'pending'
        : 'done'

    const changes = run.revision?.changes ?? []
    const unmet = run.revision?.unmet ?? []
    const isUnchanged =
      run.result === 'unchanged' || (atClosing && changes.length === 0 && unmet.length > 0)
    const hasDetail = changes.length > 0 || unmet.length > 0

    return (
      <Trace data-course-build-trace="">
        <TraceCollapsible open={open ?? defaultOpen} onOpenChange={setOpen}>
          <TraceCollapsibleTrigger>
            <StateLine state={summary.state} title={summary.title} doneIcon={summary.doneIcon} />
          </TraceCollapsibleTrigger>
          <TraceCollapsibleContent>
            <Trace>
              <Step
                state={reviseState}
                doneIcon={isUnchanged ? <PencilOff /> : <PencilLine />}
                title={
                  reviseState === 'running'
                    ? '正在按意见修改'
                    : reviseState === 'error'
                      ? '按意见修改失败'
                      : isUnchanged
                        ? '没有改动'
                        : '按意见改好了'
                }
                defaultOpen
              >
                {reviseState === 'error' && run.error ? (
                  <FailureReason error={run.error} />
                ) : reviseState === 'done' && hasDetail ? (
                  <RevisionDetail changes={changes} unmet={unmet} />
                ) : undefined}
              </Step>

              <ClosingStep state={closingState} error={run.error} />
            </Trace>
          </TraceCollapsibleContent>
        </TraceCollapsible>
      </Trace>
    )
  }

  const stopped = run.result === 'failed' || run.result === 'abandoned'
  const stoppedAt = run.failedStep ?? 'draw_map'
  const step = activeStep ?? 'draw_map'
  const mapDone = step !== 'draw_map'
  const syllabusDone = mapDone && step !== 'arrange_syllabus'

  const mapState: LineState = stopped
    ? stoppedAt === 'draw_map'
      ? 'error'
      : 'done'
    : run.result === 'running'
      ? mapDone
        ? 'done'
        : 'running'
      : 'done'
  const syllabusState: LineState = stopped
    ? stoppedAt === 'draw_map'
      ? 'pending'
      : stoppedAt === 'arrange_syllabus'
        ? 'error'
        : 'done'
    : run.result === 'running'
      ? syllabusDone
        ? 'done'
        : mapDone
          ? 'running'
          : 'pending'
      : 'done'
  const closingState: LineState = stopped
    ? stoppedAt === 'review'
      ? 'error'
      : 'pending'
    : run.result === 'running'
      ? step === 'done'
        ? 'done'
        : syllabusDone
          ? 'running'
          : 'pending'
      : 'done'

  return (
    <Trace data-course-build-trace="">
      <TraceCollapsible open={open ?? defaultOpen} onOpenChange={setOpen}>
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
              {mapState === 'error' && run.error ? (
                <FailureReason error={run.error} />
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
              defaultOpen
            >
              {syllabusState === 'error' && run.error ? (
                <FailureReason error={run.error} />
              ) : syllabusState === 'done' && chapters.length > 0 ? (
                <SyllabusDetail chapters={chapters} />
              ) : undefined}
            </Step>

            <ClosingStep state={closingState} error={run.error} />
          </Trace>
        </TraceCollapsibleContent>
      </TraceCollapsible>
    </Trace>
  )
}
