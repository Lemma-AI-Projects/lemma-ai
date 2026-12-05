import type {
  CourseBuildChapter,
  CourseBuildScheduledLesson,
  CourseBuildState,
} from '@/features/conversation/process/courseBuildTypes'
import type { CourseEvent, DecisionKind, SimQuestion, TurnSegment } from './courseFlowSimV7'

// [sandbox] 建课流程演示（V7）里的示例内容：用户说的话、AI 每一轮的思考和回答、问卷、
// 后台写进对话的介绍、知识点、课表、日程。只服务样式预览。
//
// 人物和课程取自后端文档里小林的样例（backend/tests/course_builder/fixtures）；
// AI 的思考和回答是照着课程对话的做法编的。课程自己发的三份问卷，题干和选项是后端固定的原文
// （backend/services/course_builder/review.py）。
//
// 和 V6 的示例相比：后台有东西在跑时开始的一轮，结束前多一段「重新读建课状态」；
// 程序替 AI 准备的保底话多了一句、改了一句。
//
// 时长都压短了，一轮回答两到四秒。真实的量级：发出后约 2.5 秒才开始有动静；
// 第一个字在问需求时是 7 到 9 秒，过目时约 4 秒。

// 一轮开始前查库。
const PREP_MS = 500
// 一次没有事件的工具调用（写槽位表、读课表、开始修改）。
const CALL_MS = 400

// 后台有东西在跑时开始的一轮，结束之前重新读一次建课状态：这时正文已经出完，只是结束来得晚
// （真实约 2.5 秒）。后台正好在这一轮中途停下来的话，程序在这里把问卷补发出去。
const RECHECK: TurnSegment[] = [
  { kind: 'wait', ms: 500 },
  { kind: 'act', action: 'recheck' },
]

export const FIRST_WORDS = '开学前想预习高一物理必修一，基础还行'
// 不交问卷、直接打字时说的话：正好说清了「讲解风格」这一项。
export const TYPED_WORDS = '我喜欢老师多举生活里的例子'
export const PROGRESS_WORDS = '现在到哪一步了？'
export const QUESTION_WORDS = '第三课讲什么？'
// 打字说确认：不算数。
export const CONFIRM_WORDS = '可以，确认吧'
export const REVISION_WORDS = '自由落体那一节先不要，开学不讲'
// 和课程体量冲突的意见：改不了，这一次没有改动。
export const UNCHANGED_WORDS = '知识点太多了，砍到 5 个就行'

// 一门课确认之前最多按意见改几次；没有改动的那一次不算。
export const MAX_REVISIONS = 5

// ---------- 问需求时的问卷 ----------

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

// ---------- 课程自己发的问卷 ----------

export const CONFIRM = '确认，就按这一版'
export const HOLD_REVIEW = '先不确认，我再看看'
export const RETRY = '再试一次'
export const HOLD_RETRY = '先不试了'
export const KEEP_PREVIOUS = '不改了，用上一版'

// 用户在课程自己发的问卷里选了什么。confirm、retry、keep_previous 由程序在这一轮开始之前
// 照做；hold 什么都不做；own_words 是他在「其他」里自己写的话，交给 AI 判断。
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

// 只有一道单选题，题干和选项都是固定的。
export function decisionQuestions(kind: DecisionKind): SimQuestion[] {
  const { title, options } = DECISIONS[kind]
  return [{ id: 'q1', title, options: options.map(([option]) => option), multiple: false }]
}

// 后端按原文比对：和这份问卷的某个选项一字不差才算选了它，别的都是他自己写的话。
export function readDecision(kind: DecisionKind, picked: string): DecisionChoice {
  const match = DECISIONS[kind].options.find(([option]) => option === picked)
  return match ? match[1] : 'own_words'
}

// 程序照用户的选择做了之后，AI 一句话没说时用的那一句（后端的原文）。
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

// 修改已经开始之后，AI 一句话没说时用的那一句（后端的原文）。
export const REVISION_STARTED_TEXT = '已经开始按你的意见修改了，大概一分钟，改好我告诉你。'

// 过目时用户自己写的一句话是什么意思。真实情况里由 AI 判断，这里只认几个字。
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

// 第一轮：填上用户说清的三项，把还空着的三项放进一份问卷。
export function firstTurn(questionnaireId: string): TurnSegment[] {
  return [
    { kind: 'wait', ms: PREP_MS },
    {
      kind: 'reasoning',
      ms: 800,
      text:
        '用户想在开学前预习高一物理必修一。主题、范围、目的都说清了：高中物理、必修第一册、预习新课。' +
        '「开学前」是期限，记进补充。「基础还行」说得含糊，起点先不填。',
    },
    // 写槽位表。
    { kind: 'wait', ms: CALL_MS },
    {
      kind: 'reasoning',
      ms: 500,
      text: '\n\n还空着深度、起点、讲解风格三项，放进同一份问卷一次问完。',
    },
    {
      kind: 'delta',
      ms: 700,
      text: '开学前预习必修一，目标很清楚。还有三件事要问清，课程才排得准。',
    },
    // 写问卷的题目。
    { kind: 'wait', ms: 800 },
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
    { kind: 'wait', ms: PREP_MS },
    {
      kind: 'reasoning',
      ms: 700,
      text: '用户没有交问卷，直接说了喜欢的讲法。那份问卷已经关闭。先把讲解风格填进槽位表。',
    },
    { kind: 'wait', ms: CALL_MS },
    {
      kind: 'reasoning',
      ms: 400,
      text: '\n\n还空着深度和起点，重新发一份问卷，只问这两项。',
    },
    { kind: 'delta', ms: 500, text: '记下了。还有两件事，再问一下。' },
    { kind: 'wait', ms: 700 },
    {
      kind: 'tool',
      tool: { type: 'questionnaire', questionnaireId, questions: asQuestions([DEPTH, START]) },
    },
  ]
}

// 交卷之后交接的一轮：课程卡片先出来，然后 AI 才说话。
export function handoverTurn(courseId: string): TurnSegment[] {
  return [
    { kind: 'wait', ms: PREP_MS },
    {
      kind: 'reasoning',
      ms: 700,
      text: '问卷交了。按题号把回答填进槽位表，六项就齐了，可以交接。',
    },
    // 写槽位表，然后交接。
    { kind: 'wait', ms: 800 },
    { kind: 'tool', tool: { type: 'course_build', courseId } },
    { kind: 'wait', ms: CALL_MS },
    {
      kind: 'reasoning',
      ms: 500,
      text: '\n\n交接成功，课程开始生成了。告诉用户好了以后我来介绍。',
    },
    { kind: 'delta', ms: 800, text: '需求齐了，课程开始生成了。生成好以后我来向你介绍。' },
  ]
}

// 后台有东西在跑时用户说话的一轮：照现在的进度回答，AI 自己不发问卷。
export function progressTurn(build: CourseBuildState): TurnSegment[] {
  const text =
    build.step === 'review'
      ? '课程内容已经生成好了，马上向你介绍。'
      : build.step === 'revise'
        ? '正在按你的意见修改课程，改好我告诉你。'
        : `课程正在生成，现在在「${build.step === 'draw_map' ? '画知识地图' : '排课'}」这一步，好了我告诉你。`

  return [
    { kind: 'wait', ms: PREP_MS },
    { kind: 'reasoning', ms: 500, text: '用户问进度，照现在的进度如实回答。' },
    { kind: 'delta', ms: 700, text },
    ...RECHECK,
  ]
}

// 过目时用户问课程内容的一轮：先读出课表（没有事件）再回答，最后重新发过目问卷。
export function questionTurn(questionnaireId: string): TurnSegment[] {
  return [
    { kind: 'wait', ms: PREP_MS },
    { kind: 'reasoning', ms: 500, text: '用户问课程里的内容，不是修改意见。先读出课表再回答。' },
    // 读课表。
    { kind: 'wait', ms: CALL_MS },
    {
      kind: 'delta',
      ms: 900,
      text: '第三课是「质点、参考系和位移」。学完要会判断一个物体能不能看成质点，分清位移和路程。',
    },
    { kind: 'wait', ms: 300 },
    decisionCard('review', questionnaireId),
  ]
}

// 过目时用户打字说确认的一轮：不算数，重新发过目问卷请他点。
export function confirmByWordsTurn(questionnaireId: string): TurnSegment[] {
  return [
    { kind: 'wait', ms: PREP_MS },
    { kind: 'reasoning', ms: 500, text: '用户打字说确认。确认要他在问卷里亲手点，我不能替他做。' },
    {
      kind: 'delta',
      ms: 800,
      text: '打字说确认不算数，要在问卷里点「确认，就按这一版」。我把问卷再发一次。',
    },
    { kind: 'wait', ms: 300 },
    decisionCard('review', questionnaireId),
  ]
}

// 过目时用户提了修改意见的一轮：AI 开始修改（没有事件），说一句已经开始，不发问卷。
export function reviseStartedTurn(): TurnSegment[] {
  return [
    { kind: 'wait', ms: PREP_MS },
    { kind: 'reasoning', ms: 600, text: '用户说清了要改什么。按他这句话的原文开始修改。' },
    { kind: 'wait', ms: CALL_MS },
    { kind: 'act', action: 'start-revision' },
    { kind: 'wait', ms: 300 },
    { kind: 'delta', ms: 700, text: '收到，正在按你的意见改，改好我告诉你。' },
  ]
}

// 修改次数用完之后再提意见的一轮：开始修改被拒绝，如实说明，重新发过目问卷。
export function revisionsUsedUpTurn(questionnaireId: string): TurnSegment[] {
  return [
    { kind: 'wait', ms: PREP_MS },
    { kind: 'reasoning', ms: 500, text: '用户提了修改意见，开始修改。' },
    { kind: 'wait', ms: CALL_MS },
    { kind: 'reasoning', ms: 400, text: '\n\n修改次数已经用完，这次没有开始。' },
    {
      kind: 'delta',
      ms: 900,
      text: `修改次数已经用完了，最多 ${MAX_REVISIONS} 次，不能再改。你可以确认这一版，或者重新建一门课。`,
    },
    { kind: 'wait', ms: 300 },
    decisionCard('review', questionnaireId),
  ]
}

// 生成或修改失败之后用户自己写了一句话的一轮：要不要再试只能在问卷里点，重新发问卷。
export function decideInQuestionnaireTurn(
  kind: DecisionKind,
  questionnaireId: string
): TurnSegment[] {
  return [
    { kind: 'wait', ms: PREP_MS },
    { kind: 'reasoning', ms: 500, text: '要不要再试由用户在问卷里点，我不能替他做。' },
    { kind: 'delta', ms: 700, text: '要不要再试，需要你在问卷里点一下。我把问卷再发一次。' },
    { kind: 'wait', ms: 300 },
    decisionCard(kind, questionnaireId),
  ]
}

// 用户在课程自己发的问卷里点了固定选项的一轮。确认、再试一次、不改了，程序已经照做，
// AI 只是把结果说出来；先不确认、先不试了什么都没做，这一轮不再发问卷。
export function decidedTurn(
  choice: DecisionChoice,
  {
    hasPlan,
    kind,
    lessons,
    questionnaireId,
  }: { hasPlan: boolean; kind: DecisionKind; lessons: number; questionnaireId: string }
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
    { kind: 'reasoning', ms: 400, text: '用户在问卷里做了选择。把结果告诉他。' },
    { kind: 'delta', ms: 700, text },
    // 放弃修改之后回到过目，这一轮带着过目问卷。
    ...(choice === 'keep_previous'
      ? [{ kind: 'wait' as const, ms: 300 }, decisionCard('review', questionnaireId)]
      : []),
    // 再试一次之后后台又跑起来了，这一轮结束前也要重新读一次建课状态。
    ...(choice === 'retry' ? RECHECK : []),
  ]
}

// 确认之后，用户问课程内容的一轮：先读出课表（没有事件），再回答。
export function outlineTurn(): TurnSegment[] {
  return [
    { kind: 'wait', ms: PREP_MS },
    { kind: 'reasoning', ms: 500, text: '用户问课程里的内容，先读出课表再回答。' },
    // 读课表。
    { kind: 'wait', ms: CALL_MS },
    { kind: 'reasoning', ms: 500, text: '\n\n课表读到了，第三课是「质点、参考系和位移」。' },
    {
      kind: 'delta',
      ms: 900,
      text:
        '第三课是「质点、参考系和位移」。学完要会判断一个物体能不能看成质点，分清位移和路程。' +
        '这节课有三个知识点：质点、参考系、位移。',
    },
  ]
}

// 课程被删除之后，这段对话就是普通聊天。
export function plainTurn(): TurnSegment[] {
  return [
    { kind: 'wait', ms: PREP_MS },
    { kind: 'reasoning', ms: 400, text: '照常回答用户的问题。' },
    { kind: 'delta', ms: 600, text: '好的，还有什么想了解的，可以直接问我。' },
  ]
}

// ---------- 后台写进对话的两条消息 ----------

// 写给模型看的系统通知，页面不显示。真实的通知里还有课表的提纲、和上一版比改了什么。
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

// AI 的那一条：介绍这一版，或者如实说没成功。它整条出现，后面带着问卷。
// revised 是内容现在是不是改过的那一版；failedStep 是生成停在哪一步。
export function closingText(
  event: CourseEvent,
  { failedStep, revised }: { failedStep: 'draw_map' | 'arrange_syllabus'; revised: boolean }
): string {
  switch (event) {
    case 'ready':
      return (
        `课程生成好了：《${COURSE_NAME}》，3 章、7 节课。` +
        '先用两节课补上数学工具和初中的运动学，再讲运动的描述，最后是匀变速直线运动和自由落体。请你过目。'
      )
    case 'revised':
      return revised
        ? '按你的意见改好了：去掉了「自由落体运动」这个单元，现在是 3 章、6 节课，知识点从 16 个变成 14 个。别的课没有动。'
        : '按你的意见改好了：加回了「自由落体运动」这个单元，现在是 3 章、7 节课，知识点从 14 个变成 16 个。别的课没有动。'
    case 'unchanged':
      return '这次没有改动，课程还是原来那一版：中度的课至少要 11 个知识点，砍不到 5 个。这一次不算在修改次数里。'
    case 'failed':
      return `抱歉，课程没有生成成功，停在「${failedStep === 'draw_map' ? '画知识地图' : '排课'}」这一步。`
    case 'revise_failed':
      return '这次修改没有成功，课程还是上一版，没有丢。'
  }
}

// ---------- 课程的内容 ----------

export const COURSE_NAME = '高一物理必修第一册（前两章）'

const FREE_FALL_POINTS = ['自由落体模型', '重力加速度']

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
  ...FREE_FALL_POINTS,
]

const FREE_FALL_UNIT = { name: '自由落体运动', lessons: [{ number: 7, title: '自由落体' }] }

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
      FREE_FALL_UNIT,
    ],
  },
]

// 按「自由落体那一节先不要」改过的那一版：少一个单元、一节课、两个知识点。
export const REVISED_KNOWLEDGE_POINTS = KNOWLEDGE_POINTS.filter(
  (point) => !FREE_FALL_POINTS.includes(point)
)

export const REVISED_CHAPTERS: CourseBuildChapter[] = CHAPTERS.map((chapter) => ({
  ...chapter,
  units: chapter.units.filter((unit) => unit !== FREE_FALL_UNIT),
}))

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

// 确认时排进日程的是当时的那一版。
export function scheduledLessons(revised: boolean): CourseBuildScheduledLesson[] {
  return (revised ? REVISED_CHAPTERS : CHAPTERS)
    .flatMap((chapter) => chapter.units.flatMap((unit) => unit.lessons))
    .map((lesson) => ({ ...lesson, date: LESSON_DAYS[lesson.number - 1] }))
}

// 画知识地图检查不过时的原因，原话。
export const DRAW_PROBLEMS = [
  '连线绕圈了：速度公式 → v–t 图像 → 速度公式',
  '「质点」没有任何连线',
]
