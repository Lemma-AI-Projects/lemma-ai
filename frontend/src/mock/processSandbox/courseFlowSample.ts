import type {
  CourseBuildChapter,
  CourseBuildScheduledLesson,
  CourseBuildState,
} from '@/features/conversation/process/courseBuildTypes'
import type { SimQuestion, TurnSegment } from './courseFlowSim'

// [sandbox] 建课流程演示（V3）里的示例内容：用户说的话、AI 每一轮的思考和回答、
// 问卷、知识点、课表、日程。只服务样式预览。
//
// 人物和课程取自后端文档里小林的样例（backend/tests/course_builder/fixtures）；
// AI 的思考和回答是照着课程对话的做法编的。每一轮里各段的时长是真实的量级：
// 约 2.5 秒后开始有思考，第一个字在 9 秒左右，发问卷的一轮约 19 秒，交接的一轮约 30 秒。

export const FIRST_WORDS = '开学前想预习高一物理必修一，基础还行'
// 不交问卷、直接打字时说的话：正好说清了「讲解风格」这一项。
export const TYPED_WORDS = '我喜欢老师多举生活里的例子'
export const PROGRESS_WORDS = '现在到哪一步了？'
export const OUTLINE_WORDS = '第三课讲什么？'

interface SampleQuestion {
  title: string
  options: string[]
  // 样例里小林的回答。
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

// 题目的编号是后端按先后给的：q1、q2……每份问卷都从 q1 开始。
function asQuestions(samples: SampleQuestion[]): SimQuestion[] {
  return samples.map((sample, index) => ({
    id: `q${index + 1}`,
    title: sample.title,
    options: sample.options,
    multiple: false,
  }))
}

// 样例里的回答，按题目编号。
export function sampleAnswers(questions: SimQuestion[]): Record<string, string[]> {
  const answerOf = new Map([DEPTH, START, STYLE].map((sample) => [sample.title, sample.answer]))
  return Object.fromEntries(
    questions.map((question) => [
      question.id,
      [answerOf.get(question.title) ?? question.options[0]],
    ])
  )
}

// ---------- 每一轮回答的脚本 ----------

// 第一轮：填上用户说清的三项，把还空着的三项放进一份问卷。
export function firstTurn(questionnaireId: string): TurnSegment[] {
  return [
    { kind: 'wait', ms: 2500 },
    {
      kind: 'reasoning',
      ms: 3000,
      text:
        '用户想在开学前预习高一物理必修一。主题、范围、目的都说清了：高中物理、必修第一册、预习新课。' +
        '「开学前」是期限，记进补充。「基础还行」说得含糊，起点先不填。',
    },
    // 写槽位表。
    { kind: 'wait', ms: 1500 },
    {
      kind: 'reasoning',
      ms: 2000,
      text: '\n\n还空着深度、起点、讲解风格三项，放进同一份问卷一次问完。',
    },
    {
      kind: 'delta',
      ms: 2000,
      text: '开学前预习必修一，目标很清楚。还有三件事要问清，课程才排得准。',
    },
    // 写问卷的题目。
    { kind: 'wait', ms: 7500 },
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

// 用户不交问卷、直接打字的一轮：先回应，把他说清的填上，还空着的重新发一份问卷。
export function typedTurn(questionnaireId: string): TurnSegment[] {
  return [
    { kind: 'wait', ms: 2500 },
    {
      kind: 'reasoning',
      ms: 3000,
      text: '用户没有交问卷，直接说了喜欢的讲法。那份问卷已经关闭。先把讲解风格填进槽位表。',
    },
    { kind: 'wait', ms: 1500 },
    {
      kind: 'reasoning',
      ms: 2000,
      text: '\n\n还空着深度和起点，重新发一份问卷，只问这两项。',
    },
    { kind: 'delta', ms: 1500, text: '记下了。还有两件事，再问一下。' },
    { kind: 'wait', ms: 6000 },
    {
      kind: 'tool',
      tool: { type: 'questionnaire', questionnaireId, questions: asQuestions([DEPTH, START]) },
    },
  ]
}

// 交卷之后交接的一轮：课程卡片先出来，然后 AI 才说话。
export function handoverTurn(courseId: string): TurnSegment[] {
  return [
    { kind: 'wait', ms: 2500 },
    {
      kind: 'reasoning',
      ms: 4000,
      text: '问卷交了。按题号把回答填进槽位表，六项就齐了，可以交接。',
    },
    // 写槽位表，然后交接。
    { kind: 'wait', ms: 11000 },
    { kind: 'tool', tool: { type: 'course_build', courseId } },
    { kind: 'wait', ms: 2500 },
    {
      kind: 'reasoning',
      ms: 3000,
      text: '\n\n交接成功，课程开始生成了。告诉用户进度在卡片上，生成好以后在卡片上确认。',
    },
    {
      kind: 'delta',
      ms: 5000,
      text: '需求齐了，课程开始生成了，要几分钟。生成好以后，请在下面的课程卡片上过目、确认。',
    },
  ]
}

// 交接之后、确认之前，用户问进度的一轮：照现在的进度回答。
export function progressTurn(build: CourseBuildState): TurnSegment[] {
  const stepName = build.step === 'draw_map' ? '画知识地图' : '排课'
  const text =
    build.status === 'waiting_user'
      ? '课程已经生成好了。请在课程卡片上过目，点「确认」之后才会排进日程。'
      : build.status === 'failed'
        ? `课程在「${stepName}」这一步生成失败了。请在课程卡片上点「重试」。`
        : `课程正在生成，现在在「${stepName}」这一步，还要几分钟。`

  return [
    { kind: 'wait', ms: 2500 },
    { kind: 'reasoning', ms: 2500, text: '用户问进度，照现在的进度如实回答。' },
    { kind: 'delta', ms: 3000, text },
  ]
}

// 确认之后，用户问课程内容的一轮：先读出课表（没有事件），再回答。
export function outlineTurn(): TurnSegment[] {
  return [
    { kind: 'wait', ms: 2500 },
    { kind: 'reasoning', ms: 2000, text: '用户问课程里的内容，先读出课表再回答。' },
    // 读课表。
    { kind: 'wait', ms: 2000 },
    { kind: 'reasoning', ms: 2000, text: '\n\n课表读到了，第三课是「质点、参考系和位移」。' },
    {
      kind: 'delta',
      ms: 5000,
      text:
        '第三课是「质点、参考系和位移」。学完要会判断一个物体能不能看成质点，分清位移和路程。' +
        '这节课有三个知识点：质点、参考系、位移。',
    },
  ]
}

// 课程被删除之后，这段对话就是普通聊天。
export function plainTurn(): TurnSegment[] {
  return [
    { kind: 'wait', ms: 2500 },
    { kind: 'reasoning', ms: 2000, text: '照常回答用户的问题。' },
    { kind: 'delta', ms: 2500, text: '好的，还有什么想了解的，可以直接问我。' },
  ]
}

// ---------- 课程的内容 ----------

export const COURSE_NAME = '高一物理必修第一册（前两章）'

export const KNOWLEDGE_POINTS = [
  '一次函数图像',
  '斜率',
  '平均速度',
  's–t 图像',
  '质点',
  '参考系',
  '位移',
  '瞬时速度',
  '加速度',
  '速度公式',
  'v–t 图像',
  '面积表示位移',
  '位移公式',
  '速度位移关系',
  '自由落体模型',
  '重力加速度',
]

export const CHAPTERS: CourseBuildChapter[] = [
  {
    name: '预备知识',
    units: [
      { name: '数学工具', lessons: [{ number: 1, title: '一次函数与斜率' }] },
      { name: '初中运动学', lessons: [{ number: 2, title: '速度与图像' }] },
    ],
  },
  {
    name: '运动的描述',
    units: [
      { name: '质点、参考系和位移', lessons: [{ number: 3, title: '质点、参考系和位移' }] },
      { name: '速度与加速度', lessons: [{ number: 4, title: '速度与加速度' }] },
    ],
  },
  {
    name: '匀变速直线运动的研究',
    units: [
      {
        name: '匀变速直线运动的规律',
        lessons: [
          { number: 5, title: '速度与时间' },
          { number: 6, title: '位移与时间' },
        ],
      },
      { name: '自由落体运动', lessons: [{ number: 7, title: '自由落体' }] },
    ],
  },
]

// 排期计划是每周一到周五学、一共 1 个月；12 月 3 日（周四）确认，从当天排起。
const LESSON_DAYS = [
  '2026-12-03',
  '2026-12-04',
  '2026-12-07',
  '2026-12-08',
  '2026-12-09',
  '2026-12-10',
  '2026-12-11',
]

export const SCHEDULED_LESSONS: CourseBuildScheduledLesson[] = CHAPTERS.flatMap((chapter) =>
  chapter.units.flatMap((unit) => unit.lessons)
).map((lesson) => ({ ...lesson, date: LESSON_DAYS[lesson.number - 1] }))

// 画知识地图检查不过时的原因，原话。
export const DRAW_PROBLEMS = [
  '连线绕圈了：速度公式 → v–t 图像 → 速度公式',
  '「质点」没有任何连线',
]
