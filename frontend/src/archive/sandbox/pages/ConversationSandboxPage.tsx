import {
  type ReactNode,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import { startOfDay } from 'date-fns'
import { CircleCheckBig } from 'lucide-react'

import { BacklogStatusIcon } from '@/components/BacklogStatusIcon'
import { SandboxVariantSwitch } from '@/components/SandboxVariantSwitch'
import { Button } from '@/components/ui/button'
import { Spinner } from '@/components/ui/spinner'
import { ConversationReasoning } from '@/archive/sandbox/features/conversation/ConversationReasoning'
import {
  ConversationToolShell,
  type QuestionnaireAnswers,
} from '@/archive/sandbox/features/conversation/ConversationToolShell'
import { StreamdownStyleCanvas } from '@/archive/sandbox/features/conversation/markdown/StreamdownStyleCanvas'
import type {
  ConversationToolModule,
  ConversationToolQuestion,
  ConversationToolStage,
} from '@/archive/sandbox/features/conversation/types'
import { CourseOutlineDesignCanvas } from '@/archive/sandbox/features/coursePlanner/outline/CourseOutlineDesignCanvas'
import { CourseOverviewDesignCanvas } from '@/archive/sandbox/features/coursePlanner/schedule/CourseOverviewDesignCanvas'
import { CourseScheduleDesignCanvas } from '@/archive/sandbox/features/coursePlanner/schedule/CourseScheduleDesignCanvas'
import { CourseScheduleFlowDesignCanvas } from '@/archive/sandbox/features/coursePlanner/schedule/CourseScheduleFlowDesignCanvas'
import { CourseSchedulePrepDesignCanvas } from '@/archive/sandbox/features/coursePlanner/schedule/CourseSchedulePrepDesignCanvas'
import {
  courseOutlineSample,
  courseOutlineSampleTitle,
} from '@/archive/sandbox/mock/courseOutlineSample'
import { getCourseScheduleSampleLoad } from '@/archive/sandbox/mock/courseScheduleSample'

// [sandbox] 课程工具卡片与 Markdown 样式的静态预览：不连后端，
// 用样例数据调样式与交互。题目页面另有独立沙盒路由。

const SAMPLE_QUESTIONS: ConversationToolQuestion[] = [
  {
    id: 'current-level',
    title: '你目前的微积分基础是？',
    options: ['零基础', '学过一点', '比较熟悉'],
  },
  {
    id: 'learning-goal',
    title: '你的主要学习目标是？',
    options: ['应付考试', '打牢基础', '工程应用'],
  },
  {
    id: 'time-budget',
    title: '每周可投入的学习时间？',
    options: ['1-3 小时', '3-6 小时', '6 小时以上'],
  },
]

const BUILDING_MODULES: ConversationToolModule[] = [
  {
    id: 'm1',
    title: '第一章：极限——微积分的基石',
    status: 'in-progress',
    lessons: [
      {
        id: 'l1',
        title: '第一单元：什么是极限？',
        pointCount: 2,
        status: 'completed',
      },
      {
        id: 'l2',
        title: '第二单元：极限的运算法则与连续性',
        pointCount: 3,
        status: 'in-progress',
      },
    ],
  },
  {
    id: 'm2',
    title: '第二章：导数——变化率的量化',
    status: 'not-started',
    lessons: [
      {
        id: 'l3',
        title: '第一单元：导数的定义与几何意义',
        pointCount: 2,
        status: 'not-started',
      },
    ],
  },
]

const READY_MODULES: ConversationToolModule[] = [
  {
    id: 'm1',
    title: '第一章：极限——微积分的基石',
    status: 'completed',
    lessons: [
      { id: 'l1', title: '第一单元：什么是极限？', pointCount: 2, status: 'completed' },
      {
        id: 'l2',
        title: '第二单元：极限的运算法则与连续性',
        pointCount: 3,
        status: 'completed',
      },
      {
        id: 'l3',
        title: '第三单元：无穷小比较与重要极限',
        pointCount: 2,
        status: 'completed',
      },
    ],
  },
  {
    id: 'm2',
    title: '第二章：导数——变化率的量化',
    status: 'completed',
    lessons: [
      {
        id: 'l4',
        title: '第一单元：导数的定义与几何意义',
        pointCount: 2,
        status: 'completed',
      },
      {
        id: 'l5',
        title: '第二单元：基本求导法则与链式法则',
        pointCount: 3,
        status: 'completed',
      },
      {
        id: 'l6',
        title: '第三单元：导数的应用——极值与单调性',
        pointCount: 2,
        status: 'completed',
      },
    ],
  },
  {
    id: 'm3',
    title: '第三章：积分——累积与面积',
    status: 'completed',
    lessons: [
      {
        id: 'l7',
        title: '第一单元：不定积分与原函数',
        pointCount: 2,
        status: 'completed',
      },
      {
        id: 'l8',
        title: '第二单元：定积分与牛顿-莱布尼茨公式',
        pointCount: 3,
        status: 'completed',
      },
    ],
  },
]

const FAILED_MODULES: ConversationToolModule[] = [
  {
    id: 'm1',
    title: '第一章：极限——微积分的基石',
    status: 'failed',
    lessons: [
      { id: 'l1', title: '第一单元：什么是极限？', pointCount: 1, status: 'failed' },
    ],
  },
]

interface SearchVideoResult {
  id: string
  platform: 'bilibili' | 'youtube'
  title: string
  availableAtStep: number
}

interface CourseComposerThought {
  id: string
  text: string
  availableAtStep: number
  completeAtStep: number
}

interface SearchSourcePreview {
  id: string
  title: string
  results?: SearchVideoResult[]
  thoughts?: CourseComposerThought[]
}

const SEARCHING_SOURCES: SearchSourcePreview[] = [
  {
    id: 'youtube',
    title: '正在搜索Youtube内容',
    results: [
      {
        id: 'youtube-1',
        platform: 'youtube',
        title: 'Limits visual guide',
        availableAtStep: 1,
      },
      {
        id: 'youtube-2',
        platform: 'youtube',
        title: 'Derivatives for beginners',
        availableAtStep: 2,
      },
      {
        id: 'youtube-3',
        platform: 'youtube',
        title: 'Integrals as accumulation',
        availableAtStep: 4,
      },
    ],
  },
  {
    id: 'bilibili',
    title: '正在搜索Bilibili内容',
    results: [
      {
        id: 'bilibili-1',
        platform: 'bilibili',
        title: '极限入门',
        availableAtStep: 3,
      },
      {
        id: 'bilibili-2',
        platform: 'bilibili',
        title: '导数直观解释',
        availableAtStep: 5,
      },
      {
        id: 'bilibili-3',
        platform: 'bilibili',
        title: '积分面积理解',
        availableAtStep: 6,
      },
    ],
  },
  {
    id: 'compose',
    title: '正在思考并编排课程',
    thoughts: [
      {
        id: 'compose-1',
        text: '先保留直观入门视频作为概念引导，避免一开始进入公式推导。',
        availableAtStep: 7,
        completeAtStep: 8,
      },
      {
        id: 'compose-2',
        text: 'Youtube 的 Limits visual guide 放在极限单元开头，Bilibili 的极限入门作为中文补充。',
        availableAtStep: 9,
        completeAtStep: 10,
      },
      {
        id: 'compose-3',
        text: '导数部分采用“导数直观解释”承接直觉，再补充 Derivatives for beginners 的例题节奏。',
        availableAtStep: 11,
        completeAtStep: 12,
      },
      {
        id: 'compose-4',
        text: '大纲按“极限感知 → 导数定义 → 积分累积”推进，每章只绑定一个主视频，避免材料过载。',
        availableAtStep: 13,
        completeAtStep: 14,
      },
    ],
  },
]

const SEARCH_ANIMATION_STEPS = 14
const sandboxActionButtonClassName =
  'h-[33px] rounded-full px-[12.5px] text-[14px] font-normal'
const sandboxSecondaryActionButtonClassName = `${sandboxActionButtonClassName} border-zinc-300 bg-transparent text-zinc-800 hover:bg-zinc-100 hover:text-zinc-950`
const sandboxPrimaryActionButtonClassName = `${sandboxActionButtonClassName} bg-zinc-950 text-white hover:bg-zinc-800`
const MATERIALIZATION_PREVIEW_LOAD_MS = 1800

interface StagePreview {
  key: string
  label: string
  stage: ConversationToolStage
  modules?: ConversationToolModule[]
  questions?: ConversationToolQuestion[]
  failed?: boolean
}

type SandboxView =
  | 'course-tool'
  | 'course-outline'
  | 'course-schedule'
  | 'streamdown-style'

const STAGE_PREVIEWS: StagePreview[] = [
  {
    key: 'questionnaire',
    label: 'questionnaire · 问卷',
    stage: 'questionnaire',
    questions: SAMPLE_QUESTIONS,
  },
  {
    key: 'questionnaire-loading',
    label: 'questionnaire · 加载骨架（空问卷）',
    stage: 'questionnaire',
    questions: [],
  },
  {
    key: 'searching',
    label: 'searching · 搜索中',
    stage: 'searching',
  },
  {
    key: 'materializing',
    label: 'materializing · 物料化',
    stage: 'materializing',
    modules: BUILDING_MODULES,
  },
  {
    key: 'ready',
    label: 'ready · 已就绪',
    stage: 'ready',
    modules: READY_MODULES,
  },
  {
    key: 'failed',
    label: 'ready + failed · 生成未完成',
    stage: 'ready',
    modules: FAILED_MODULES,
    failed: true,
  },
]

function SearchPlatformIcon({ platform }: { platform: SearchVideoResult['platform'] }) {
  if (platform === 'bilibili') {
    return (
      <img
        src="/icons/bilibili.svg"
        alt="bilibili"
        className="size-[18px] shrink-0"
      />
    )
  }

  return (
    <img
      src="/icons/youtube.svg"
      alt="youtube"
      className="size-[18px] shrink-0"
    />
  )
}

function SearchResultCapsule({ result }: { result: SearchVideoResult }) {
  return (
    <div
      title={result.title}
      className="flex h-[22px] w-fit max-w-full items-center gap-1 rounded-full bg-zinc-100 py-0 pl-0.5 pr-2 text-[12px] font-medium text-zinc-700"
    >
      <SearchPlatformIcon platform={result.platform} />
      <span className="min-w-0 flex-1 truncate">{result.title}</span>
    </div>
  )
}

function getStreamingThoughtText(
  thought: CourseComposerThought,
  animationStep: number
) {
  const characters = Array.from(thought.text)
  const stepSpan = Math.max(1, thought.completeAtStep - thought.availableAtStep + 1)
  const progress = Math.min(
    1,
    Math.max(0, (animationStep - thought.availableAtStep + 1) / stepSpan)
  )
  const visibleCharacterCount = Math.max(1, Math.ceil(characters.length * progress))

  return characters.slice(0, visibleCharacterCount).join('')
}

function ComposerThoughtLine({
  animationStep,
  thought,
}: {
  animationStep: number
  thought: CourseComposerThought
}) {
  const text = getStreamingThoughtText(thought, animationStep)

  return (
    <p className="flex items-start gap-2 text-[13px] leading-5 text-zinc-600">
      <span
        aria-hidden
        className="mt-[9px] size-1 shrink-0 rounded-full bg-zinc-300"
      />
      <span className="min-w-0 flex-1">
        {text}
      </span>
    </p>
  )
}

function SmoothHeight({
  children,
  contentClassName = 'flex min-h-7 flex-row flex-wrap content-center items-center gap-x-1.5 gap-y-2 pb-1.5 pt-1',
}: {
  children: ReactNode
  contentClassName?: string
}) {
  const containerRef = useRef<HTMLDivElement>(null)
  const contentRef = useRef<HTMLDivElement>(null)

  useLayoutEffect(() => {
    const container = containerRef.current
    const content = contentRef.current

    if (!container || !content) {
      return undefined
    }

    const updateHeight = () => {
      container.style.height = `${content.getBoundingClientRect().height}px`
    }

    updateHeight()

    const resizeObserver = new ResizeObserver(updateHeight)
    resizeObserver.observe(content)

    return () => {
      resizeObserver.disconnect()
    }
  }, [])

  return (
    <div
      ref={containerRef}
      className="h-0 overflow-hidden transition-[height] duration-500 ease-[cubic-bezier(0.22,1,0.36,1)] motion-reduce:transition-none"
    >
      <div
        ref={contentRef}
        className={contentClassName}
      >
        {children}
      </div>
    </div>
  )
}

function SearchSourceBlock({
  source,
  animationStep,
}: {
  source: SearchSourcePreview
  animationStep: number
}) {
  const visibleResults =
    source.results?.filter((result) => result.availableAtStep <= animationStep) ??
    []
  const visibleThoughts =
    source.thoughts?.filter((thought) => thought.availableAtStep <= animationStep) ??
    []
  const isVisible = visibleResults.length > 0 || visibleThoughts.length > 0
  const renderPayload = () => {
    if (source.results) {
      return visibleResults.map((result) => (
        <SearchResultCapsule key={result.id} result={result} />
      ))
    }

    if (source.thoughts) {
      return visibleThoughts.map((thought) => (
        <ComposerThoughtLine
          key={thought.id}
          animationStep={animationStep}
          thought={thought}
        />
      ))
    }

    return null
  }
  const payloadClassName = source.thoughts
    ? 'flex min-h-7 flex-col gap-1.5 pb-2 pt-1'
    : undefined

  return (
    <section
      aria-hidden={!isVisible}
      className="grid overflow-hidden transition-[grid-template-rows,opacity,transform] duration-500 ease-[cubic-bezier(0.22,1,0.36,1)] motion-reduce:transition-none"
      style={{
        gridTemplateRows: isVisible ? '1fr' : '0fr',
        opacity: isVisible ? 1 : 0,
        transform: `translateY(${isVisible ? 0 : -6}px)`,
      }}
    >
      <div className="min-h-0 overflow-hidden">
        <div className="flex min-h-8 items-start gap-2 pb-0.5 pt-2 text-[16.5px] font-medium text-zinc-800">
          <span className="mt-0.5 flex size-4 shrink-0 items-center justify-center">
            <Spinner
              aria-label={source.title}
              className="size-[17px] text-zinc-900"
            />
          </span>
          <span className="min-w-0 flex-1 whitespace-normal break-words leading-5">
            {source.title}
          </span>
        </div>

        <div className="relative flex flex-col gap-0.5 pl-8">
          <div
            aria-hidden
            className="absolute bottom-1 left-2 top-1 w-px -translate-x-1/2 bg-zinc-200 transition-opacity duration-500"
          />
          <SmoothHeight contentClassName={payloadClassName}>
            {renderPayload()}
          </SmoothHeight>
        </div>
      </div>
    </section>
  )
}

function SearchPreviewShell() {
  const [searchAnimationStep, setSearchAnimationStep] = useState(0)

  useEffect(() => {
    const timers = Array.from({ length: SEARCH_ANIMATION_STEPS }, (_, index) =>
      window.setTimeout(() => {
        setSearchAnimationStep(index + 1)
      }, 320 + index * 520)
    )

    return () => {
      timers.forEach((timer) => window.clearTimeout(timer))
    }
  }, [])

  return (
    <div
      data-slot="conversation-tool-shell"
      translate="no"
      className="flex w-full max-w-[36rem] flex-col overflow-hidden rounded-2xl border border-zinc-200/80 bg-transparent px-5 py-5"
    >
      <div data-stage="searching" className="flex flex-col">
        <h3 className="text-[19.5px] font-semibold leading-7 tracking-tight text-zinc-900">
          微积分速成：核心概念与应用基础
        </h3>

        <div className="mt-4 flex flex-col">
          {SEARCHING_SOURCES.map((source) => (
            <SearchSourceBlock
              key={source.id}
              source={source}
              animationStep={searchAnimationStep}
            />
          ))}
        </div>
      </div>
    </div>
  )
}

function MaterializationSandboxShell({
  title,
  modules,
}: {
  title: string
  modules: ConversationToolModule[]
}) {
  const [loaded, setLoaded] = useState(false)

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setLoaded(true)
    }, MATERIALIZATION_PREVIEW_LOAD_MS)

    return () => window.clearTimeout(timer)
  }, [])

  return (
    <div
      data-slot="conversation-tool-shell"
      translate="no"
      className="flex w-full max-w-[36rem] flex-col overflow-hidden rounded-2xl border border-zinc-200/80 bg-transparent px-5 py-5"
    >
      <div data-stage="materializing" className="flex flex-col">
        <h3 className="flex items-center gap-2 text-[19.5px] font-semibold leading-7 tracking-tight text-zinc-900">
          <span className="flex size-5 translate-y-[1px] shrink-0 items-center justify-center">
            {loaded ? (
              <CircleCheckBig className="size-5 text-zinc-950" />
            ) : (
              <Spinner className="size-[17px] text-zinc-900" />
            )}
          </span>
          <span>{title}</span>
        </h3>

        <div className="mt-4 flex flex-col gap-2">
          {modules.map((module) => (
            <section key={module.id}>
              <div className="flex min-h-9 items-start gap-2 py-2 text-[16.5px] font-medium text-zinc-800">
                <span className="mt-0.5 flex size-4 shrink-0 items-center justify-center">
                  {loaded ? (
                    <CircleCheckBig className="size-4 text-zinc-950" />
                  ) : (
                    <Spinner className="size-[15px] text-zinc-900" />
                  )}
                </span>
                <span className="min-w-0 flex-1 whitespace-normal break-words leading-5">
                  {module.title}
                </span>
              </div>

              <div className="relative mt-1 flex flex-col gap-0.5 pl-8">
                <div
                  aria-hidden
                  className="absolute bottom-1 left-2 top-1 w-px -translate-x-1/2 bg-zinc-200"
                />
                {module.lessons.map((lesson) => (
                  <div
                    key={lesson.id}
                    className="flex min-h-9 items-start gap-2 py-2 text-[15.5px] text-zinc-600"
                  >
                    <span className="mt-0.5 flex size-4 shrink-0 items-center justify-center">
                      {loaded ? (
                        <CircleCheckBig className="size-4 text-zinc-950" />
                      ) : (
                        <Spinner className="size-[15px] text-zinc-900" />
                      )}
                    </span>
                    <span className="min-w-0 flex-1 whitespace-normal break-words leading-5">
                      {lesson.title}
                    </span>
                  </div>
                ))}
              </div>
            </section>
          ))}
        </div>

        <div className="-mx-1 -mb-1 mt-auto flex items-center justify-between gap-4 pt-4">
          <Button
            type="button"
            variant="outline"
            disabled
            className={sandboxSecondaryActionButtonClassName}
          >
            编辑
          </Button>
          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant="outline"
              className={sandboxSecondaryActionButtonClassName}
            >
              取消
            </Button>
            <Button
              type="button"
              disabled
              className={sandboxPrimaryActionButtonClassName}
            >
              开始
            </Button>
          </div>
        </div>
      </div>
    </div>
  )
}

function ReadySandboxShell({
  title,
  modules,
}: {
  title: string
  modules: ConversationToolModule[]
}) {
  return (
    <div
      data-slot="conversation-tool-shell"
      translate="no"
      className="flex w-full max-w-[36rem] flex-col overflow-hidden rounded-2xl border border-zinc-200/80 bg-transparent px-5 py-5"
    >
      <div data-stage="ready" className="flex flex-col">
        <h3 className="text-[19.5px] font-semibold leading-7 tracking-tight text-zinc-900">
          <span>您的课程已就绪：{title}</span>
        </h3>

        <div className="mt-4 flex flex-col gap-2">
          {modules.map((module) => (
            <section key={module.id}>
              <div className="flex min-h-9 items-start gap-2 py-2 text-[16.5px] font-medium text-zinc-800">
                <span className="mt-0.5 flex size-4 shrink-0 items-center justify-center">
                  <BacklogStatusIcon />
                </span>
                <span className="min-w-0 flex-1 whitespace-normal break-words leading-5">
                  {module.title}
                </span>
              </div>

              <div className="relative mt-1 flex flex-col gap-0.5 pl-8">
                <div
                  aria-hidden
                  className="absolute bottom-1 left-2 top-1 w-px -translate-x-1/2 bg-zinc-200"
                />
                {module.lessons.map((lesson) => (
                  <div
                    key={lesson.id}
                    className="flex min-h-9 items-start gap-2 py-2 text-[15.5px] text-zinc-600"
                  >
                    <span className="mt-0.5 flex size-4 shrink-0 items-center justify-center">
                      <BacklogStatusIcon />
                    </span>
                    <span className="min-w-0 flex-1 whitespace-normal break-words leading-5">
                      {lesson.title}
                    </span>
                  </div>
                ))}
              </div>
            </section>
          ))}
        </div>

        <div className="-mx-1 -mb-1 mt-auto flex justify-end pt-4">
          <Button type="button" className={sandboxPrimaryActionButtonClassName}>
            进入课程
          </Button>
        </div>
      </div>
    </div>
  )
}

// 「排日程」定下来的方案，和之前三轮探索（原样留着对照）：
// - final：定下来的。确认了知识地图和课表之后日程直接排好，最后一张卡片是一门课的三个视图，没有按钮；
// - prep：第三轮。排日程是单独的过程；日期一次到齐，一天一天推进的是备课（备课以后再做）；
// - flow：第二轮。没有「排日子中」这个阶段，日期跟着编排好的课表一起到；
// - phased：第一轮。先排日子、排完待确认。
type ScheduleRound = 'final' | 'prep' | 'flow' | 'phased'

const SCHEDULE_ROUND_OPTIONS: { value: ScheduleRound; label: string }[] = [
  { value: 'final', label: '最终' },
  { value: 'prep', label: '第三轮' },
  { value: 'flow', label: '第二轮' },
  { value: 'phased', label: '第一轮' },
]

// 「排日程」的方案对比：用知识地图与课表的那份样例课表，日期都从今天算起。
function CourseScheduleSandbox() {
  const [today] = useState(() => startOfDay(new Date()))
  const [round, setRound] = useState<ScheduleRound>('final')
  const existingLoad = useMemo(() => getCourseScheduleSampleLoad(today), [today])
  const canvasProps = {
    title: courseOutlineSampleTitle,
    outline: courseOutlineSample,
    today,
    existingLoad,
  }

  return (
    <>
      {/* 上下各收 16px：和页面顶上的标签、下面吸顶的那一行都靠近一些。 */}
      <div className="-my-4">
        <SandboxVariantSwitch
          label="方案"
          options={SCHEDULE_ROUND_OPTIONS}
          value={round}
          onValueChange={setRound}
        />
      </div>
      {round === 'final' ? (
        <CourseOverviewDesignCanvas {...canvasProps} />
      ) : round === 'prep' ? (
        <CourseSchedulePrepDesignCanvas
          outline={courseOutlineSample}
          today={today}
          existingLoad={existingLoad}
        />
      ) : round === 'flow' ? (
        <CourseScheduleFlowDesignCanvas {...canvasProps} />
      ) : (
        <CourseScheduleDesignCanvas {...canvasProps} />
      )}
    </>
  )
}

export function ConversationSandboxPage() {
  const [answers, setAnswers] = useState<QuestionnaireAnswers>({})
  const [searchReplayKey, setSearchReplayKey] = useState(0)
  const [activeView, setActiveView] = useState<SandboxView>('course-tool')

  const handleAnswerChange = (questionId: string, option: string) => {
    setAnswers((current) => ({
      ...current,
      [questionId]: current[questionId] === option ? null : option,
    }))
  }

  return (
    <div className="h-full overflow-y-auto rounded-md border border-zinc-200/80 bg-zinc-50">
      <div className="mx-auto flex w-full max-w-[44rem] flex-col gap-10 px-6 py-12">
        <header className="flex flex-col gap-4">
          <div className="flex flex-col gap-1">
            <h1 className="text-xl font-semibold tracking-tight text-zinc-900">
              Sandbox
            </h1>
            <p className="text-sm text-zinc-500">
              纯前端样例，用于先打磨视觉与交互，再接入真实数据。
            </p>
          </div>
          <div className="flex w-fit flex-wrap items-center gap-1 rounded-full border border-zinc-200 bg-white p-1">
            <button
              type="button"
              aria-pressed={activeView === 'course-tool'}
              onClick={() => setActiveView('course-tool')}
              className={
                activeView === 'course-tool'
                  ? 'h-8 rounded-full bg-zinc-950 px-3 text-sm font-medium text-white'
                  : 'h-8 rounded-full px-3 text-sm font-medium text-zinc-500 hover:bg-zinc-100 hover:text-zinc-900'
              }
            >
              课程工具卡片
            </button>
            <button
              type="button"
              aria-pressed={activeView === 'course-outline'}
              onClick={() => setActiveView('course-outline')}
              className={
                activeView === 'course-outline'
                  ? 'h-8 rounded-full bg-zinc-950 px-3 text-sm font-medium text-white'
                  : 'h-8 rounded-full px-3 text-sm font-medium text-zinc-500 hover:bg-zinc-100 hover:text-zinc-900'
              }
            >
              知识地图与课表
            </button>
            <button
              type="button"
              aria-pressed={activeView === 'course-schedule'}
              onClick={() => setActiveView('course-schedule')}
              className={
                activeView === 'course-schedule'
                  ? 'h-8 rounded-full bg-zinc-950 px-3 text-sm font-medium text-white'
                  : 'h-8 rounded-full px-3 text-sm font-medium text-zinc-500 hover:bg-zinc-100 hover:text-zinc-900'
              }
            >
              日程排期
            </button>
            <button
              type="button"
              aria-pressed={activeView === 'streamdown-style'}
              onClick={() => setActiveView('streamdown-style')}
              className={
                activeView === 'streamdown-style'
                  ? 'h-8 rounded-full bg-zinc-950 px-3 text-sm font-medium text-white'
                  : 'h-8 rounded-full px-3 text-sm font-medium text-zinc-500 hover:bg-zinc-100 hover:text-zinc-900'
              }
            >
              Streamdown 样式
            </button>
          </div>
        </header>

        {activeView === 'streamdown-style' ? (
          <StreamdownStyleCanvas />
        ) : activeView === 'course-outline' ? (
          <CourseOutlineDesignCanvas
            title={courseOutlineSampleTitle}
            outline={courseOutlineSample}
          />
        ) : activeView === 'course-schedule' ? (
          <CourseScheduleSandbox />
        ) : (
          <>
            <section className="flex flex-col gap-3">
              <div className="flex min-h-7 items-center justify-between gap-3">
                <span className="text-xs font-medium uppercase tracking-wide text-zinc-400">
                  conversation · thinking
                </span>
              </div>
              <div
                data-slot="conversation-thinking-preview"
                className="flex w-full max-w-[36rem] flex-col overflow-hidden rounded-2xl border border-zinc-200/80 bg-transparent px-5 py-5"
              >
                <ConversationReasoning
                  content="I should first identify the learner's current gap, then explain the concept using the smallest useful example before adding edge cases."
                  isStreaming
                />
              </div>
            </section>

            {STAGE_PREVIEWS.map((preview) => (
              <section key={preview.key} className="flex flex-col gap-3">
                <div className="flex min-h-7 items-center justify-between gap-3">
                  <span className="text-xs font-medium uppercase tracking-wide text-zinc-400">
                    {preview.label}
                  </span>
                  {preview.key === 'searching' ? (
                    <Button
                      type="button"
                      variant="ghost"
                      onClick={() => setSearchReplayKey((current) => current + 1)}
                      className="h-7 rounded-full px-2.5 text-xs font-medium text-zinc-500 hover:bg-zinc-200/70 hover:text-zinc-900"
                    >
                      展示动效
                    </Button>
                  ) : null}
                </div>
                {preview.key === 'searching' ? (
                  <SearchPreviewShell key={searchReplayKey} />
                ) : preview.key === 'materializing' ? (
                  <MaterializationSandboxShell
                    title="微积分速成：核心概念与应用基础"
                    modules={preview.modules ?? []}
                  />
                ) : preview.key === 'ready' ? (
                  <ReadySandboxShell
                    title="微积分速成：核心概念与应用基础"
                    modules={preview.modules ?? []}
                  />
                ) : (
                  <ConversationToolShell
                    title="微积分速成：核心概念与应用基础"
                    stage={preview.stage}
                    questions={preview.questions}
                    answers={answers}
                    modules={preview.modules}
                    failed={preview.failed}
                    onAnswerChange={handleAnswerChange}
                    onSubmitAnswers={() => undefined}
                    onCancel={() => undefined}
                    onEnterCourse={() => undefined}
                  />
                )}
              </section>
            ))}
          </>
        )}
      </div>
    </div>
  )
}
