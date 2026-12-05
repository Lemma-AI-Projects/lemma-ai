import type {
  CourseBuildChapter,
  CourseBuildState,
} from '@/features/conversation/process/courseBuildTypes'
import type {
  CourseOutline,
  CourseScheduleResult,
  OutlineChapter,
  OutlineKnowledgePoint,
  ScheduleExistingItem,
  ScheduleExistingLoad,
  ScheduledLesson,
} from '@/features/coursePlanner'
import type { CourseSchedule } from '@/features/home'
import type { CourseEvent, DecisionKind, SimQuestion, SimTool, TurnSegment } from './courseFlowSimV11'

// [sandbox] 建课流程演示（V11）里的示例内容：在 V10 基础上补齐课程结果卡片所需的完整提纲
// （章节、单元、课与知识点的对应）、按排期算出的预览/已排日程，以及日程本里已有的其他课程任务。

const PREP_MS = 400
const CALL_MS = 350

const RECHECK: TurnSegment[] = [
  { kind: 'wait', ms: 400 },
  { kind: 'act', action: 'recheck' },
]

export const FIRST_WORDS = '开学前想预习高一物理必修一，基础还行'
export const TYPED_WORDS = '我喜欢老师多举生活里的例子'
export const PROGRESS_WORDS = '现在到哪一步了？'
export const QUESTION_WORDS = '第三课讲什么？'
export const CONFIRM_WORDS = '可以，确认吧'
export const REVISION_WORDS = '自由落体那一节先不要，开学不讲'
export const UNCHANGED_WORDS = '知识点太多了，砍到 5 个就行'
export const PARTIAL_REVISION_WORDS = '自由落体那一节先不要，另外把知识点砍到 5 个'

export const MAX_REVISIONS = 5

// ---------- 问需求时的问卷 ----------

interface SampleQuestion {
  title: string
  options: string[]
  answer: string
}

const DEPTH: SampleQuestion = {
  title: '学到什么程度算够？',
  options: ['能听懂概念', '会做课本上的常规题', '想做难题'],
  answer: '会做课本上的常规题',
}
const START: SampleQuestion = {
  title: '你说「基础还行」。更接近哪一种？',
  options: [
    '初中物理现在还能做题',
    '学过，但速度、力这些要翻书才想得起来',
    '基本没印象，想从头来',
  ],
  answer: '学过，但速度、力这些要翻书才想得起来',
}
const STYLE: SampleQuestion = {
  title: '你喜欢老师怎么讲？',
  options: ['多举生活里的例子', '先给结论，再解释为什么', '一步一步推导'],
  answer: '多举生活里的例子',
}

function asQuestions(samples: SampleQuestion[]): SimQuestion[] {
  return samples.map((sample, index) => ({
    id: `q${index + 1}`,
    title: sample.title,
    options: sample.options,
    multiple: false,
  }))
}

export function sampleAnswers(questions: SimQuestion[]): Record<string, string[]> {
  const answerOf = new Map([DEPTH, START, STYLE].map((sample) => [sample.title, sample.answer]))
  return Object.fromEntries(
    questions.map((question) => [
      question.id,
      [answerOf.get(question.title) ?? question.options[0]],
    ])
  )
}

// ---------- 课程自己发的问卷 ----------

export const CONFIRM = '确认，就按这一版'
export const HOLD_REVIEW = '先不确认，我再看看'
export const RETRY = '再试一次'
export const HOLD_RETRY = '先不试了'
export const KEEP_PREVIOUS = '不改了，用上一版'

export type DecisionChoice = 'confirm' | 'hold' | 'retry' | 'keep_previous' | 'own_words'

const DECISIONS: Record<DecisionKind, { title: string; options: [string, DecisionChoice][] }> = {
  review: {
    title: '这版课程可以吗？要改的话，在「其他」里写想怎么改。',
    options: [
      [CONFIRM, 'confirm'],
      [HOLD_REVIEW, 'hold'],
    ],
  },
  retry: {
    title: '课程这次没有生成成功。要再试一次吗？',
    options: [
      [RETRY, 'retry'],
      [HOLD_RETRY, 'hold'],
    ],
  },
  revise_failed: {
    title: '这次修改没有成功，课程还是上一版。要再试一次吗？',
    options: [
      [RETRY, 'retry'],
      [KEEP_PREVIOUS, 'keep_previous'],
    ],
  },
}

export function decisionQuestions(kind: DecisionKind): SimQuestion[] {
  const { title, options } = DECISIONS[kind]
  return [{ id: 'q1', title, options: options.map(([option]) => option), multiple: false }]
}

export function readDecision(kind: DecisionKind, picked: string): DecisionChoice {
  const match = DECISIONS[kind].options.find(([option]) => option === picked)
  return match ? match[1] : 'own_words'
}

export function executedText(
  choice: DecisionChoice,
  kind: DecisionKind,
  hasPlan: boolean
): string {
  if (choice === 'confirm') {
    return hasPlan ? '已经确认，课程排进日程了。' : '已经确认，课程定下来了。这门课不排期。'
  }
  if (choice === 'retry') {
    return kind === 'revise_failed' ? '已经重新开始修改。' : '已经重新开始生成。'
  }
  return '好的，这次不改了，课程还是上一版。'
}

export const REVISION_STARTED_TEXT = '已经开始按你的意见修改了，大概一分钟，改好我告诉你。'

export function intentOf(words: string): 'question' | 'confirm' | 'revision' {
  if (/[?？]$|什么|怎么|吗/.test(words.trim())) return 'question'
  if (/确认|可以|没问题|就这样/.test(words)) return 'confirm'
  return 'revision'
}

// ---------- 每一轮回答的脚本 ----------

function decisionCard(kind: DecisionKind, questionnaireId: string): TurnSegment {
  return {
    kind: 'tool',
    tool: { type: 'questionnaire', questionnaireId, questions: decisionQuestions(kind) },
    decision: kind,
  }
}

export function firstTurn(questionnaireId: string): TurnSegment[] {
  return [
    { kind: 'wait', ms: PREP_MS },
    {
      kind: 'reasoning',
      ms: 600,
      text:
        '用户想在开学前预习高一物理必修一。主题、范围、目的都说清了：高中物理、必修第一册、预习新课。' +
        '「开学前」是期限，记进补充。「基础还行」说得含糊，起点先不填。',
    },
    { kind: 'wait', ms: CALL_MS },
    {
      kind: 'reasoning',
      ms: 400,
      text: '\n\n还空着深度、起点、讲解风格三项，放进同一份问卷一次问完。',
    },
    {
      kind: 'delta',
      ms: 550,
      text: '开学前预习必修一，目标很清楚。还有三件事要问清，课程才排得准。',
    },
    { kind: 'wait', ms: 550 },
    {
      kind: 'tool',
      tool: {
        type: 'questionnaire',
        questionnaireId,
        questions: asQuestions([DEPTH, START, STYLE]),
      },
    },
  ]
}

export function typedTurn(questionnaireId: string): TurnSegment[] {
  return [
    { kind: 'wait', ms: PREP_MS },
    {
      kind: 'reasoning',
      ms: 550,
      text: '用户没有交问卷，直接说了喜欢的讲法。那份问卷已经关闭。先把讲解风格填进槽位表。',
    },
    { kind: 'wait', ms: CALL_MS },
    {
      kind: 'reasoning',
      ms: 350,
      text: '\n\n还空着深度和起点，重新发一份问卷，只问这两项。',
    },
    { kind: 'delta', ms: 450, text: '记下了。还有两件事，再问一下。' },
    { kind: 'wait', ms: 500 },
    {
      kind: 'tool',
      tool: { type: 'questionnaire', questionnaireId, questions: asQuestions([DEPTH, START]) },
    },
  ]
}

export function handoverTurn(courseId: string, runId: string): TurnSegment[] {
  return [
    { kind: 'wait', ms: PREP_MS },
    {
      kind: 'reasoning',
      ms: 550,
      text: '问卷交了。按题号把回答填进槽位表，六项就齐了，可以交接。',
    },
    { kind: 'wait', ms: 550 },
    { kind: 'tool', tool: { type: 'course_build', courseId, runId, kind: 'build' } },
    { kind: 'wait', ms: 300 },
    {
      kind: 'reasoning',
      ms: 400,
      text: '\n\n交接成功，课程开始生成了。告诉用户好了以后我来介绍。',
    },
    {
      kind: 'delta',
      ms: 650,
      text: '需求齐了，课程开始生成了，要一两分钟。生成好以后我来向你介绍。',
    },
  ]
}

export function progressTurn(build: CourseBuildState): TurnSegment[] {
  const text =
    build.step === 'review'
      ? '课程内容已经生成好了，马上向你介绍。'
      : build.step === 'revise'
        ? '正在按你的意见修改课程，改好我告诉你。'
        : `课程正在生成，现在在「${build.step === 'draw_map' ? '画知识地图' : '排课'}」这一步，好了我告诉你。`

  return [
    { kind: 'wait', ms: PREP_MS },
    { kind: 'reasoning', ms: 400, text: '用户问进度，照现在的进度如实回答。' },
    { kind: 'delta', ms: 550, text },
    ...RECHECK,
  ]
}

export function questionTurn(questionnaireId: string): TurnSegment[] {
  return [
    { kind: 'wait', ms: PREP_MS },
    { kind: 'reasoning', ms: 450, text: '用户问课程里的内容，不是修改意见。先读出课表再回答。' },
    { kind: 'wait', ms: CALL_MS },
    {
      kind: 'delta',
      ms: 700,
      text: '第三课是「质点、参考系和位移」。学完要会判断一个物体能不能看成质点，分清位移和路程。',
    },
    { kind: 'wait', ms: 250 },
    decisionCard('review', questionnaireId),
  ]
}

export function confirmByWordsTurn(questionnaireId: string): TurnSegment[] {
  return [
    { kind: 'wait', ms: PREP_MS },
    { kind: 'reasoning', ms: 400, text: '用户打字说确认。确认要他在问卷里亲手点，我不能替他做。' },
    {
      kind: 'delta',
      ms: 650,
      text: '打字说确认不算数，要在问卷里点「确认，就按这一版」。我把问卷再发一次。',
    },
    { kind: 'wait', ms: 250 },
    decisionCard('review', questionnaireId),
  ]
}

export function reviseStartedTurn(): TurnSegment[] {
  return [
    { kind: 'wait', ms: PREP_MS },
    { kind: 'reasoning', ms: 500, text: '用户说清了要改什么。按他这句话的原文开始修改。' },
    { kind: 'wait', ms: CALL_MS },
    { kind: 'act', action: 'start-revision' },
    { kind: 'wait', ms: 250 },
    { kind: 'delta', ms: 600, text: '收到，正在按你的意见改，大概一分钟，改好我告诉你。' },
  ]
}

export function revisionsUsedUpTurn(questionnaireId: string): TurnSegment[] {
  return [
    { kind: 'wait', ms: PREP_MS },
    { kind: 'reasoning', ms: 400, text: '用户提了修改意见，开始修改。' },
    { kind: 'wait', ms: CALL_MS },
    { kind: 'reasoning', ms: 350, text: '\n\n修改次数已经用完，这次没有开始。' },
    {
      kind: 'delta',
      ms: 700,
      text: `修改次数已经用完了，最多 ${MAX_REVISIONS} 次，不能再改。你可以确认这一版，或者重新建一门课。`,
    },
    { kind: 'wait', ms: 250 },
    decisionCard('review', questionnaireId),
  ]
}

export function decideInQuestionnaireTurn(
  kind: DecisionKind,
  questionnaireId: string
): TurnSegment[] {
  return [
    { kind: 'wait', ms: PREP_MS },
    { kind: 'reasoning', ms: 400, text: '要不要再试由用户在问卷里点，我不能替他做。' },
    { kind: 'delta', ms: 600, text: '要不要再试，需要你在问卷里点一下。我把问卷再发一次。' },
    { kind: 'wait', ms: 250 },
    decisionCard(kind, questionnaireId),
  ]
}

export function decidedTurn(
  choice: DecisionChoice,
  {
    hasPlan,
    kind,
    leadingCard,
    lessons,
    questionnaireId,
  }: {
    hasPlan: boolean
    kind: DecisionKind
    leadingCard?: SimTool
    lessons: number
    questionnaireId: string
  }
): TurnSegment[] {
  const text =
    choice === 'confirm'
      ? hasPlan
        ? `已经确认，${lessons} 节课排进了日程。`
        : '已经确认，课程定下来了。这门课不排期。'
      : choice === 'retry'
        ? kind === 'revise_failed'
          ? '好，重新按你的意见改了，改好我告诉你。'
          : '好，重新开始生成了，好了我告诉你。'
        : choice === 'keep_previous'
          ? '好的，这次不改了，课程还是上一版。'
          : kind === 'review'
            ? '好的，你先看看。想好了随时跟我说。'
            : '好的，先不试。想再试的时候跟我说。'

  return [
    { kind: 'wait', ms: PREP_MS },
    ...(choice === 'keep_previous'
      ? [{ kind: 'act' as const, action: 'keep-previous' as const }]
      : []),
    ...(leadingCard ? [{ kind: 'tool' as const, tool: leadingCard }] : []),
    { kind: 'reasoning', ms: 350, text: '用户在问卷里做了选择。把结果告诉他。' },
    { kind: 'delta', ms: 550, text },
    ...(choice === 'keep_previous'
      ? [{ kind: 'wait' as const, ms: 250 }, decisionCard('review', questionnaireId)]
      : []),
  ]
}

export function outlineTurn(): TurnSegment[] {
  return [
    { kind: 'wait', ms: PREP_MS },
    { kind: 'reasoning', ms: 400, text: '用户问课程里的内容，先读出课表再回答。' },
    { kind: 'wait', ms: CALL_MS },
    { kind: 'reasoning', ms: 400, text: '\n\n课表读到了，第三课是「质点、参考系和位移」。' },
    {
      kind: 'delta',
      ms: 700,
      text:
        '第三课是「质点、参考系和位移」。学完要会判断一个物体能不能看成质点，分清位移和路程。' +
        '这节课有三个知识点：质点、参考系、位移。',
    },
  ]
}

export function plainTurn(): TurnSegment[] {
  return [
    { kind: 'wait', ms: PREP_MS },
    { kind: 'reasoning', ms: 350, text: '照常回答用户的问题。' },
    { kind: 'delta', ms: 500, text: '好的，还有什么想了解的，可以直接问我。' },
  ]
}

// ---------- 后台写进对话的两条消息 ----------

export function eventNotice(event: CourseEvent): string {
  const lines: Record<CourseEvent, string> = {
    ready: '课程生成好了，等用户过目。',
    revised: '按用户的修改意见改好了，等用户过目。',
    unchanged: '这次按修改意见没有做任何改动，课程还是上一版，等用户过目。',
    failed: '课程没有生成成功。',
    revise_failed: '按修改意见修改没有成功，课程还是上一版，没有丢。',
  }
  return `【系统通知】这是系统写给你的，不是用户说的，用户看不到这段文字。\n${lines[event]}`
}

export function closingText(
  event: CourseEvent,
  {
    failedStep,
    revised,
    unmet,
  }: { failedStep: 'draw_map' | 'arrange_syllabus'; revised: boolean; unmet: string[] }
): string {
  switch (event) {
    case 'ready':
      return (
        `课程生成好了：《${COURSE_NAME}》，3 章、7 节课。` +
        '先用两节课补上数学工具和初中的运动学，再讲运动的描述，最后是匀变速直线运动和自由落体。请你过目。'
      )
    case 'revised': {
      const base = revised
        ? '按你的意见改好了：去掉了「自由落体运动」这个单元，现在是 3 章、6 节课，知识点从 16 个变成 14 个。别的课没有动。'
        : '按你的意见改好了：加回了「自由落体运动」这个单元，现在是 3 章、7 节课，知识点从 14 个变成 16 个。别的课没有动。'
      return unmet.length > 0 ? `${base}另外，${unmet.join('；')}。` : base
    }
    case 'unchanged':
      return '这次没有改动，课程还是原来那一版：中度的课至少要 11 个知识点，砍不到 5 个。这一次不算在修改次数里。'
    case 'failed':
      return `抱歉，课程没有生成成功，停在「${failedStep === 'draw_map' ? '画知识地图' : '排课'}」这一步。`
    case 'revise_failed':
      return '这次修改没有成功，课程还是上一版，没有丢。'
  }
}

// ---------- 课程内容、提纲与日程 ----------

export const COURSE_NAME = '高一物理必修第一册（前两章）'

const ALL_OUTLINE_POINTS: OutlineKnowledgePoint[] = [
  { id: 'linear-graph', name: '一次函数图像', learnedIn: '高一数学必修第一册' },
  { id: 'slope', name: '斜率', learnedIn: '高一数学必修第一册' },
  { id: 'avg-speed', name: '平均速度' },
  { id: 'st-graph', name: 's–t 图像' },
  { id: 'particle', name: '质点' },
  { id: 'frame', name: '参考系' },
  { id: 'displacement', name: '位移' },
  { id: 'inst-velocity', name: '瞬时速度' },
  { id: 'acceleration', name: '加速度' },
  { id: 'velocity-eq', name: '速度公式' },
  { id: 'vt-graph', name: 'v–t 图像' },
  { id: 'vt-area', name: '面积表示位移' },
  { id: 'disp-eq', name: '位移公式' },
  { id: 'vel-disp-eq', name: '速度位移关系' },
  { id: 'free-fall-model', name: '自由落体模型' },
  { id: 'gravity-acc', name: '重力加速度' },
]

const FREE_FALL_POINT_IDS = new Set(['free-fall-model', 'gravity-acc'])

const OUTLINE_CHAPTERS_V1: OutlineChapter[] = [
  {
    id: 'ch-prep',
    title: '预备知识',
    units: [
      {
        id: 'u-math',
        title: '数学工具',
        lessons: [
          {
            id: 'l-1',
            number: 1,
            title: '一次函数与斜率',
            knowledgePointIds: ['linear-graph', 'slope'],
          },
        ],
      },
      {
        id: 'u-kinematics',
        title: '初中运动学',
        lessons: [
          {
            id: 'l-2',
            number: 2,
            title: '速度与图像',
            knowledgePointIds: ['avg-speed', 'st-graph'],
          },
        ],
      },
    ],
  },
  {
    id: 'ch-motion',
    title: '运动的描述',
    units: [
      {
        id: 'u-position',
        title: '质点、参考系和位移',
        lessons: [
          {
            id: 'l-3',
            number: 3,
            title: '质点、参考系和位移',
            knowledgePointIds: ['particle', 'frame', 'displacement'],
          },
        ],
      },
      {
        id: 'u-velocity',
        title: '速度与加速度',
        lessons: [
          {
            id: 'l-4',
            number: 4,
            title: '速度与加速度',
            knowledgePointIds: ['inst-velocity', 'acceleration'],
          },
        ],
      },
    ],
  },
  {
    id: 'ch-uniform',
    title: '匀变速直线运动的研究',
    units: [
      {
        id: 'u-laws',
        title: '匀变速直线运动的规律',
        lessons: [
          {
            id: 'l-5',
            number: 5,
            title: '速度与时间',
            knowledgePointIds: ['velocity-eq', 'vt-graph'],
          },
          {
            id: 'l-6',
            number: 6,
            title: '位移与时间',
            knowledgePointIds: ['vt-area', 'disp-eq', 'vel-disp-eq'],
          },
        ],
      },
      {
        id: 'u-free-fall',
        title: '自由落体运动',
        lessons: [
          {
            id: 'l-7',
            number: 7,
            title: '自由落体',
            knowledgePointIds: ['free-fall-model', 'gravity-acc'],
          },
        ],
      },
    ],
  },
]

export const OUTLINE_V1: CourseOutline = {
  knowledgePoints: ALL_OUTLINE_POINTS,
  prerequisites: [],
  chapters: OUTLINE_CHAPTERS_V1,
}

export const OUTLINE_V2: CourseOutline = {
  knowledgePoints: ALL_OUTLINE_POINTS.filter((point) => !FREE_FALL_POINT_IDS.has(point.id)),
  prerequisites: [],
  chapters: OUTLINE_CHAPTERS_V1.map((chapter) => ({
    ...chapter,
    units: chapter.units.filter((unit) => unit.id !== 'u-free-fall'),
  })),
}

export function outlineToBuildChapters(outline: CourseOutline): CourseBuildChapter[] {
  return outline.chapters.map((chapter) => ({
    name: chapter.title,
    units: chapter.units.map((unit) => ({
      name: unit.title,
      lessons: unit.lessons.map((lesson) => ({ number: lesson.number, title: lesson.title })),
    })),
  }))
}

export const KNOWLEDGE_POINTS = OUTLINE_V1.knowledgePoints.map((point) => point.name)
export const REVISED_KNOWLEDGE_POINTS = OUTLINE_V2.knowledgePoints.map((point) => point.name)
export const CHAPTERS = outlineToBuildChapters(OUTLINE_V1)
export const REVISED_CHAPTERS = outlineToBuildChapters(OUTLINE_V2)

export const UNCHANGED_UNMET = ['中度的课至少要 11 个知识点，砍不到 5 个']

export function revisionChanges(toRevised: boolean): string[] {
  if (toRevised) {
    return [
      '知识点：去掉了「自由落体模型」「重力加速度」；没有增加。现在 14 个。',
      '课数：7 节变成 6 节。',
      '章和单元：去掉了单元「自由落体运动」。',
      '课：原来的 7 节里有 1 节换了标题或去掉了。',
    ]
  }
  return [
    '知识点：没有去掉；增加了「自由落体模型」「重力加速度」。现在 16 个。',
    '课数：6 节变成 7 节。',
    '章和单元：增加了单元「自由落体运动」。',
  ]
}

export function unmetOfWords(words: string): string[] {
  return /5\s*个/.test(words) ? UNCHANGED_UNMET : []
}

// 12 月 3 日（周四）起排；每周一到周五学，一共 1 个月（30 天，到 1 月 1 日）。
export const SAMPLE_TODAY = new Date(2026, 11, 3)
const SAMPLE_PERIOD_END = new Date(2027, 0, 1)

export const SAMPLE_PLAN: CourseSchedule = {
  weekdays: [0, 1, 2, 3, 4],
  period: '1m',
  endDate: '',
}

// 模拟 GET /schedule/tasks 里已有的其他课程安排：
// - 12 月 3 日已有一节数学课，仍能排下第 1 课（展示「这天还有…」）；
// - 12 月 4 日已有两门课，负荷已满，排期器跳过这一天排到下周一 12 月 7 日（点 12 月 4 日展示「这天已经有…，这门课没排在这天」）。
export const SAMPLE_EXISTING_LOAD: ScheduleExistingLoad = new Map<
  string,
  readonly ScheduleExistingItem[]
>([
  [
    '2026-12-03',
    [{ courseTitle: '高一数学必修第一册', title: '函数的概念与定义域' }],
  ],
  [
    '2026-12-04',
    [
      { courseTitle: '高一数学必修第一册', title: '函数的单调性' },
      { courseTitle: '高中英语必修一', title: 'Unit 1 词汇与长难句' },
    ],
  ],
  [
    '2026-12-09',
    [{ courseTitle: '高一数学必修第一册', title: '奇偶性与图像对称' }],
  ],
])

const STUDY_SLOTS: Date[] = [
  new Date(2026, 11, 3),
  new Date(2026, 11, 7),
  new Date(2026, 11, 8),
  new Date(2026, 11, 9),
  new Date(2026, 11, 10),
  new Date(2026, 11, 11),
  new Date(2026, 11, 14),
]

export function computeScheduleForOutline(outline: CourseOutline): CourseScheduleResult {
  const lessons: ScheduledLesson[] = []
  let index = 0
  for (const chapter of outline.chapters) {
    for (const unit of chapter.units) {
      for (const lesson of unit.lessons) {
        lessons.push({
          chapter,
          unit,
          lesson,
          date: STUDY_SLOTS[index] ?? STUDY_SLOTS[STUDY_SLOTS.length - 1],
        })
        index += 1
      }
    }
  }
  return { lessons, endDate: SAMPLE_PERIOD_END }
}

export function lessonCountOf(revised: boolean): number {
  const outline = revised ? OUTLINE_V2 : OUTLINE_V1
  return outline.chapters.reduce(
    (total, chapter) =>
      total + chapter.units.reduce((unitSum, unit) => unitSum + unit.lessons.length, 0),
    0
  )
}

export const DRAW_PROBLEMS = [
  '连线绕圈了：速度公式 → v–t 图像 → 速度公式',
  '「质点」没有任何连线',
]
