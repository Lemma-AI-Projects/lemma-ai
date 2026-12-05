import { useState, type ReactNode } from 'react'
import { format, parseISO } from 'date-fns'
import {
  BookOpen,
  BookOpenCheck,
  CalendarDays,
  Circle,
  CircleAlert,
  CircleCheck,
  CircleDot,
  CircleSlash,
  ListTree,
  LoaderCircle,
  RotateCw,
  Waypoints,
} from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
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

// 卡片底下的按钮，和建课卡片（features/coursePlanner）的按钮同一个大小。
const ACTION_BUTTON_CLASS_NAME = 'h-[33px] rounded-full px-[12.5px] text-[14px] font-normal'
const SECONDARY_BUTTON_CLASS_NAME = `${ACTION_BUTTON_CLASS_NAME} gap-1.5 border-zinc-300 bg-transparent text-zinc-800 hover:bg-zinc-100 hover:text-zinc-950`
const PRIMARY_BUTTON_CLASS_NAME = `${ACTION_BUTTON_CLASS_NAME} bg-zinc-950 text-white hover:bg-zinc-800`

// 失败了但没有逐条原因时，按原因代码说一句。
const FAILURE_TEXTS: Record<string, string> = {
  stalled: '生成中断了。',
  not_started: '生成没有开始。',
  enqueue_failed: '生成任务没有排上队。',
  ai_timeout: 'AI 响应超时。',
  ai_rate_limited: '请求太频繁。',
}

// 确认没有成功时说的话。这时什么都没变，再点一次就行。
const CONFIRM_ERROR_TEXTS: Record<string, string> = {
  resource_busy: '日程正被占用，请再确认一次',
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
      : [FAILURE_TEXTS[error.code] ?? '生成没有成功。']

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

// 对话里的课程卡片（V4）：交接之后，这门课后台生成到了哪一步、等不等用户、成没成。
//
// 一行汇总，展开是三步：画知识地图、排课、确认。做完的步骤能再展开看内容
// （知识点、章节和课、每节课排在哪天），失败的步骤展开是原因。
// 汇总在确认之前一直展开着，确认之后收起；用户点过之后以用户的为准。
// 「重试」和「确认」在汇总下面，汇总收起时也看得见。
//
// 和 V3 相比：做完的行不再都是对勾，图标换成这一行做出来的东西。知识地图、课表、日程
// 用的是课程卡片（features/coursePlanner）里已经在用的那三个，同一样东西到哪都是同一个图标；
// 汇总是一本书，确认之后是打了勾的书。进行中、失败、没开始、等用户这几种样子没变。
export function ConversationCourseBuildV4({
  build,
  chapters,
  confirmError,
  confirming,
  hasPlan,
  knowledgePoints,
  name,
  onConfirm,
  onRetry,
  scheduledLessons,
}: {
  // 这门课的建课状态；null 是这门课已经查不到了（被删除）。
  build: CourseBuildState | null
  // 课表里的章、单元和课；排课写入之前是空的。
  chapters: CourseBuildChapter[]
  // 上一次确认没有成功的原因代码；成功或还没点过是 null。
  confirmError: string | null
  // 确认的请求发出去了，还没回来。
  confirming: boolean
  // 这门课有没有排期计划：有的话，确认的同时会排进日程。
  hasPlan: boolean
  // 知识点的名称；知识地图写入之前是空的。
  knowledgePoints: string[]
  // 课程名；排课写入之前是 null。
  name: string | null
  onConfirm: () => void
  onRetry: () => void
  // 每节课排在哪天；确认之前、或者没有排期计划时是空的。
  scheduledLessons: CourseBuildScheduledLesson[]
}) {
  const [open, setOpen] = useState<boolean>()

  if (build === null) {
    return (
      <Trace>
        <TraceLine status="pending">
          <TraceIcon>
            <CircleSlash />
          </TraceIcon>
          <TraceTitle>课程已删除</TraceTitle>
        </TraceLine>
      </Trace>
    )
  }

  const { step, error } = build
  const failed = build.status === 'failed'
  const hasMap = step !== 'draw_map'
  const hasSyllabus = step === 'review' || step === 'done'
  const named = name ? `：${name}` : ''

  const mapState: LineState = hasMap ? 'done' : failed ? 'error' : 'running'
  const syllabusState: LineState = hasSyllabus
    ? 'done'
    : !hasMap
      ? 'pending'
      : failed
        ? 'error'
        : 'running'
  const confirmState: LineState =
    step === 'done' ? 'done' : !hasSyllabus ? 'pending' : confirming ? 'running' : 'waiting'

  const summary: { state: LineState; title: string } =
    step === 'done'
      ? { state: 'done', title: `课程已确认${named}` }
      : step === 'review'
        ? { state: 'done', title: `课程已生成${named}` }
        : failed
          ? { state: 'error', title: '课程生成失败' }
          : { state: 'running', title: '正在生成课程' }

  return (
    <div className="flex w-full min-w-0 flex-col items-start gap-3">
      <Trace>
        <TraceCollapsible open={open ?? step !== 'done'} onOpenChange={setOpen}>
          <TraceCollapsibleTrigger>
            <StateLine
              state={summary.state}
              title={summary.title}
              doneIcon={step === 'done' ? <BookOpenCheck /> : <BookOpen />}
            />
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
                // 等用户确认时课表摊开着：这是要他过目的内容。
                defaultOpen={syllabusState === 'error' || step === 'review'}
              >
                {syllabusState === 'error' && error ? (
                  <FailureReason error={error} />
                ) : syllabusState === 'done' && chapters.length > 0 ? (
                  <SyllabusDetail chapters={chapters} />
                ) : undefined}
              </Step>

              <Step
                state={confirmState}
                // 排进了日程是一张日历；没有排期计划的课程只是确认了，还是对勾。
                doneIcon={hasPlan ? <CalendarDays /> : <CircleCheck />}
                title={
                  confirmState === 'done'
                    ? hasPlan
                      ? '排进了日程'
                      : '已确认'
                    : confirmState === 'running'
                      ? '正在确认'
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

        {step === 'review' && confirmError && !confirming ? (
          <TraceLine status="error">
            <TraceIcon>
              <CircleAlert />
            </TraceIcon>
            <TraceTitle>
              {CONFIRM_ERROR_TEXTS[confirmError] ?? '确认没有成功，请再试一次'}
            </TraceTitle>
          </TraceLine>
        ) : null}
      </Trace>

      {failed ? (
        <Button
          type="button"
          variant="outline"
          className={SECONDARY_BUTTON_CLASS_NAME}
          onClick={onRetry}
        >
          <RotateCw className="size-[15px]" />
          重试
        </Button>
      ) : null}
      {step === 'review' ? (
        <Button
          type="button"
          disabled={confirming}
          className={PRIMARY_BUTTON_CLASS_NAME}
          onClick={onConfirm}
        >
          确认
        </Button>
      ) : null}
    </div>
  )
}
