export interface ScheduleTaskTag {
  label: string
  bg: string
  text: string
}

// 任务所属的课程。标签（Math / Video …）只是任务的分类，不是课程。
export interface ScheduleCourseMock {
  id: string
  title: string
}

export interface ScheduleTaskMock {
  id: string
  title: string
  description: string
  course: ScheduleCourseMock
  tags: readonly ScheduleTaskTag[]
  /** 相对今天的天数：0 = 今天，-1 = 昨天。样例数据跟随打开页面的日期平移。 */
  dayOffset: number
  /** 预计时长（分钟），决定日历格子里这一段条的长度 */
  minutes: number
  commentCount: number
  progress: { completed: number; total: number }
}

const MATH = { label: 'Math', bg: 'bg-blue-100', text: 'text-blue-700' }
const VIDEO = { label: 'Video', bg: 'bg-orange-100', text: 'text-orange-700' }
const CS = { label: 'CS', bg: 'bg-violet-100', text: 'text-violet-700' }
const PRACTICE = { label: 'Practice', bg: 'bg-emerald-100', text: 'text-emerald-700' }
const AI = { label: 'AI', bg: 'bg-sky-100', text: 'text-sky-700' }
const READING = { label: 'Reading', bg: 'bg-amber-100', text: 'text-amber-700' }
const QUIZ = { label: 'Quiz', bg: 'bg-rose-100', text: 'text-rose-700' }
const PAPER = { label: 'Paper', bg: 'bg-fuchsia-100', text: 'text-fuchsia-700' }

const LINEAR_ALGEBRA = { id: 'linear-algebra', title: 'Linear Algebra Essentials' }
const CALCULUS = { id: 'calculus', title: 'Calculus I' }
const PYTHON = { id: 'python', title: 'Python Programming Basics' }
const ALGORITHMS = { id: 'algorithms', title: 'Data Structures and Algorithms' }
const MACHINE_LEARNING = { id: 'machine-learning', title: 'Machine Learning Foundations' }

const PRECALCULUS = { id: 'precalculus', title: 'Precalculus Refresher' }

// 三周之前和一周之后的任务不逐条手写，按课程的提纲排出来（见文件末尾）：
// 一门课隔几天一次，标题依次从提纲里取。之前的都做完了，之后的都还没开始。
type LessonKind = 'video' | 'practice' | 'reading' | 'quiz'

const LESSON_KINDS: Record<
  LessonKind,
  { tag: ScheduleTaskTag; description: string; steps: number }
> = {
  video: { tag: VIDEO, description: 'Watch the lecture and finish the in-video checks', steps: 2 },
  practice: { tag: PRACTICE, description: 'Work through the exercise set', steps: 4 },
  reading: { tag: READING, description: 'Read the chapter and take notes', steps: 1 },
  quiz: { tag: QUIZ, description: 'Short quiz on this unit', steps: 1 },
}

function outlineTasks({
  course,
  done,
  everyDays,
  firstDayOffset,
  idPrefix,
  lessons,
  subject,
}: {
  course: ScheduleCourseMock
  done: boolean
  // 隔几天一次。
  everyDays: number
  firstDayOffset: number
  idPrefix: string
  lessons: readonly (readonly [title: string, kind: LessonKind])[]
  // 学科标签（Math / CS / AI）。
  subject: ScheduleTaskTag
}): ScheduleTaskMock[] {
  return lessons.map(([title, kind], index) => {
    const { tag, description, steps } = LESSON_KINDS[kind]
    return {
      id: `${idPrefix}${String(index + 1).padStart(2, '0')}`,
      title,
      description,
      course,
      tags: [subject, tag],
      dayOffset: firstDayOffset + index * everyDays,
      minutes: 45,
      commentCount: 0,
      progress: { completed: done ? steps : 0, total: steps },
    }
  })
}

const recentTasks: readonly ScheduleTaskMock[] = [
  { id: 't01', title: 'Matrix multiplication lecture', description: 'Lecture 3 of the linear algebra course, with in-video checks', course: LINEAR_ALGEBRA, tags: [MATH, VIDEO], dayOffset: -21, minutes: 60, commentCount: 0, progress: { completed: 3, total: 3 } },
  { id: 't02', title: 'Python basics quiz', description: 'Variables, control flow and functions', course: PYTHON, tags: [CS, QUIZ], dayOffset: -21, minutes: 30, commentCount: 1, progress: { completed: 1, total: 1 } },
  { id: 't03', title: 'Read "Attention" paper intro', description: 'Abstract, introduction and background sections', course: MACHINE_LEARNING, tags: [AI, PAPER], dayOffset: -20, minutes: 45, commentCount: 0, progress: { completed: 2, total: 2 } },
  { id: 't04', title: 'Determinants practice', description: 'Cofactor expansion and row reduction, exercises 1-5', course: LINEAR_ALGEBRA, tags: [MATH, PRACTICE], dayOffset: -19, minutes: 50, commentCount: 0, progress: { completed: 5, total: 5 } },
  { id: 't05', title: 'ML lecture 1 notes', description: 'Supervised learning overview', course: MACHINE_LEARNING, tags: [AI, READING], dayOffset: -19, minutes: 40, commentCount: 0, progress: { completed: 1, total: 1 } },
  { id: 't06', title: 'Recursion drills', description: 'Four classic recursion problems', course: ALGORITHMS, tags: [CS, PRACTICE], dayOffset: -19, minutes: 30, commentCount: 2, progress: { completed: 4, total: 4 } },
  { id: 't07', title: 'Rank of a matrix', description: 'Lecture 5 and the rank–nullity theorem', course: LINEAR_ALGEBRA, tags: [MATH, VIDEO], dayOffset: -17, minutes: 60, commentCount: 0, progress: { completed: 2, total: 2 } },
  { id: 't08', title: 'Vector spaces', description: 'Lecture 6: span, basis and dimension', course: LINEAR_ALGEBRA, tags: [MATH, VIDEO], dayOffset: -14, minutes: 60, commentCount: 0, progress: { completed: 2, total: 2 } },
  { id: 't09', title: 'Loops and functions', description: 'Six short exercises on iteration', course: PYTHON, tags: [CS, PRACTICE], dayOffset: -14, minutes: 45, commentCount: 0, progress: { completed: 6, total: 6 } },
  { id: 't10', title: 'Gradient descent reading', description: 'Chapter 4.1 of the ML textbook', course: MACHINE_LEARNING, tags: [AI, READING], dayOffset: -13, minutes: 40, commentCount: 1, progress: { completed: 1, total: 1 } },
  { id: 't11', title: 'Linear transformations', description: 'Lecture 7 with matrix representations', course: LINEAR_ALGEBRA, tags: [MATH, VIDEO], dayOffset: -12, minutes: 60, commentCount: 0, progress: { completed: 2, total: 2 } },
  { id: 't12', title: 'Sorting algorithms', description: 'Implement merge sort and quicksort, compare runtimes', course: ALGORITHMS, tags: [CS, PRACTICE], dayOffset: -12, minutes: 60, commentCount: 3, progress: { completed: 3, total: 5 } },
  { id: 't13', title: 'Calculus: limits', description: 'Epsilon-delta definition and limit laws', course: CALCULUS, tags: [MATH, PRACTICE], dayOffset: -12, minutes: 45, commentCount: 0, progress: { completed: 4, total: 4 } },
  { id: 't14', title: 'ML lecture 2 notes', description: 'Linear regression and least squares', course: MACHINE_LEARNING, tags: [AI, READING], dayOffset: -10, minutes: 40, commentCount: 0, progress: { completed: 1, total: 1 } },
  { id: 't15', title: 'Eigenvalues intro', description: 'Lecture 9: characteristic polynomial', course: LINEAR_ALGEBRA, tags: [MATH, VIDEO], dayOffset: -7, minutes: 60, commentCount: 0, progress: { completed: 2, total: 2 } },
  { id: 't16', title: 'Dictionaries practice', description: 'Counting, grouping and nested lookups', course: PYTHON, tags: [CS, PRACTICE], dayOffset: -7, minutes: 45, commentCount: 0, progress: { completed: 3, total: 3 } },
  { id: 't17', title: 'Derivatives review', description: 'Chain rule and implicit differentiation', course: CALCULUS, tags: [MATH, PRACTICE], dayOffset: -6, minutes: 50, commentCount: 0, progress: { completed: 5, total: 5 } },
  { id: 't18', title: 'Paper sections 4-5', description: 'Experiments and ablations of the "Attention" paper', course: MACHINE_LEARNING, tags: [AI, PAPER], dayOffset: -6, minutes: 45, commentCount: 1, progress: { completed: 1, total: 2 } },
  { id: 't19', title: 'Similar matrices', description: 'Lecture 10 and change of basis', course: LINEAR_ALGEBRA, tags: [MATH, VIDEO], dayOffset: -5, minutes: 60, commentCount: 0, progress: { completed: 2, total: 2 } },
  { id: 't20', title: 'Regularization notes', description: 'L1 vs L2 and when to use each', course: MACHINE_LEARNING, tags: [AI, READING], dayOffset: -5, minutes: 30, commentCount: 0, progress: { completed: 1, total: 1 } },
  { id: 't21', title: 'Stacks and queues', description: 'Implement both with a linked list', course: ALGORITHMS, tags: [CS, PRACTICE], dayOffset: -5, minutes: 45, commentCount: 0, progress: { completed: 2, total: 2 } },
  { id: 't22', title: 'Integration basics', description: 'Antiderivatives and substitution', course: CALCULUS, tags: [MATH, PRACTICE], dayOffset: -3, minutes: 60, commentCount: 0, progress: { completed: 4, total: 4 } },
  { id: 't23', title: 'Diagonalization', description: 'Lecture 11 and exercises on diagonalizable matrices', course: LINEAR_ALGEBRA, tags: [MATH, VIDEO], dayOffset: -2, minutes: 60, commentCount: 2, progress: { completed: 1, total: 3 } },
  { id: 't24', title: 'Linked lists', description: 'Reverse, merge and detect cycles', course: ALGORITHMS, tags: [CS, PRACTICE], dayOffset: -2, minutes: 45, commentCount: 0, progress: { completed: 2, total: 2 } },
  { id: 't25', title: 'Loss functions reading', description: 'Cross-entropy and hinge loss', course: MACHINE_LEARNING, tags: [AI, READING], dayOffset: -2, minutes: 30, commentCount: 0, progress: { completed: 1, total: 1 } },
  { id: 't26', title: 'Quadratic forms', description: 'Lecture 12 part one', course: LINEAR_ALGEBRA, tags: [MATH, VIDEO], dayOffset: -1, minutes: 60, commentCount: 0, progress: { completed: 2, total: 2 } },
  { id: 't27', title: 'Tree traversal', description: 'Pre-, in- and post-order, recursive and iterative', course: ALGORITHMS, tags: [CS, PRACTICE], dayOffset: -1, minutes: 50, commentCount: 0, progress: { completed: 3, total: 3 } },
  { id: 't28', title: 'Calculus drills', description: 'Mixed practice on derivatives and integrals', course: CALCULUS, tags: [MATH, PRACTICE], dayOffset: -1, minutes: 40, commentCount: 0, progress: { completed: 5, total: 5 } },
  { id: 't29', title: 'ML lecture 3 notes', description: 'Logistic regression', course: MACHINE_LEARNING, tags: [AI, READING], dayOffset: -1, minutes: 30, commentCount: 0, progress: { completed: 1, total: 1 } },
  { id: 't30', title: 'Positive definite matrices', description: 'Tests for definiteness, exercises 1-3', course: LINEAR_ALGEBRA, tags: [MATH, PRACTICE], dayOffset: -1, minutes: 40, commentCount: 1, progress: { completed: 2, total: 3 } },
  { id: 't31', title: 'Hash tables', description: 'Open addressing vs chaining', course: ALGORITHMS, tags: [CS, READING], dayOffset: -1, minutes: 45, commentCount: 0, progress: { completed: 2, total: 2 } },
  { id: 't32', title: 'Integration by parts', description: 'Three worked problems', course: CALCULUS, tags: [MATH, PRACTICE], dayOffset: -1, minutes: 30, commentCount: 0, progress: { completed: 1, total: 3 } },
  { id: 't33', title: 'Weekly quiz', description: 'Covers this week in linear algebra and calculus', course: LINEAR_ALGEBRA, tags: [MATH, QUIZ], dayOffset: -1, minutes: 25, commentCount: 0, progress: { completed: 0, total: 1 } },
  { id: 't34', title: 'Watch Linear Algebra Lecture 12', description: 'Continue from eigenvalues decomposition, complete exercises 5-8', course: LINEAR_ALGEBRA, tags: [MATH, VIDEO], dayOffset: 0, minutes: 60, commentCount: 2, progress: { completed: 1, total: 4 } },
  { id: 't35', title: 'Complete Python exercises Ch.5', description: 'Lists, dictionaries, and set comprehensions — all 6 exercises', course: PYTHON, tags: [CS, PRACTICE], dayOffset: 0, minutes: 45, commentCount: 0, progress: { completed: 0, total: 6 } },
  { id: 't36', title: 'Review ML lecture notes', description: 'Gradient descent, loss functions, and regularization summary', course: MACHINE_LEARNING, tags: [AI, READING], dayOffset: 0, minutes: 30, commentCount: 1, progress: { completed: 3, total: 3 } },
  { id: 't37', title: 'Calculus quiz preparation', description: 'Practice integration by parts and partial fractions problems', course: CALCULUS, tags: [MATH, QUIZ], dayOffset: 0, minutes: 50, commentCount: 3, progress: { completed: 2, total: 5 } },
  { id: 't38', title: 'Read ERTA paper sections 1-3', description: 'Focus on methodology and experiment design, take notes for discussion', course: MACHINE_LEARNING, tags: [AI, PAPER], dayOffset: 1, minutes: 45, commentCount: 0, progress: { completed: 1, total: 3 } },
  { id: 't39', title: 'Midterm review: matrices', description: 'Rework lectures 1-8 exercises', course: LINEAR_ALGEBRA, tags: [MATH, PRACTICE], dayOffset: 2, minutes: 120, commentCount: 0, progress: { completed: 0, total: 4 } },
  { id: 't40', title: 'Graph traversal', description: 'BFS and DFS on adjacency lists', course: ALGORITHMS, tags: [CS, PRACTICE], dayOffset: 2, minutes: 50, commentCount: 0, progress: { completed: 0, total: 3 } },
  { id: 't41', title: 'Midterm review: eigenvalues', description: 'Rework lectures 9-12 exercises', course: LINEAR_ALGEBRA, tags: [MATH, PRACTICE], dayOffset: 3, minutes: 120, commentCount: 0, progress: { completed: 0, total: 4 } },
  { id: 't42', title: 'ML lecture 4 notes', description: 'Neural network basics', course: MACHINE_LEARNING, tags: [AI, READING], dayOffset: 3, minutes: 30, commentCount: 0, progress: { completed: 0, total: 1 } },
  { id: 't43', title: 'Mock midterm', description: 'Timed, 90 minutes', course: LINEAR_ALGEBRA, tags: [MATH, QUIZ], dayOffset: 4, minutes: 90, commentCount: 0, progress: { completed: 0, total: 1 } },
  { id: 't44', title: 'Hash map exercises', description: 'Five problems on frequency counting', course: ALGORITHMS, tags: [CS, PRACTICE], dayOffset: 4, minutes: 45, commentCount: 0, progress: { completed: 0, total: 5 } },
  { id: 't45', title: 'Calculus quiz', description: 'Integration techniques', course: CALCULUS, tags: [MATH, QUIZ], dayOffset: 4, minutes: 60, commentCount: 0, progress: { completed: 0, total: 1 } },
  { id: 't46', title: 'Paper discussion prep', description: 'Prepare three questions for the reading group', course: MACHINE_LEARNING, tags: [AI, PAPER], dayOffset: 4, minutes: 40, commentCount: 0, progress: { completed: 0, total: 2 } },
  { id: 't47', title: 'Error log review', description: 'Go through every mistake from this month', course: CALCULUS, tags: [MATH, READING], dayOffset: 4, minutes: 60, commentCount: 0, progress: { completed: 0, total: 1 } },
  { id: 't48', title: 'Weekly review', description: 'Plan next week and update goals', course: MACHINE_LEARNING, tags: [AI, READING], dayOffset: 6, minutes: 60, commentCount: 0, progress: { completed: 0, total: 1 } },
]

export const scheduleTasks: readonly ScheduleTaskMock[] = [
  ...recentTasks,
  // 上一门课：九月初到十一月初，已经学完。
  ...outlineTasks({
    course: PRECALCULUS,
    subject: MATH,
    idPrefix: 'pc',
    firstDayOffset: -84,
    everyDays: 3,
    done: true,
    lessons: [
      ['Number systems and intervals', 'video'],
      ['Linear equations review', 'practice'],
      ['Functions and their graphs', 'video'],
      ['Transformations of functions', 'practice'],
      ['Quadratic functions', 'video'],
      ['Polynomial division', 'practice'],
      ['Rational functions', 'video'],
      ['Exponential functions', 'video'],
      ['Logarithms', 'practice'],
      ['Exponential and log equations', 'practice'],
      ['Angles and the unit circle', 'video'],
      ['Sine and cosine graphs', 'practice'],
      ['Trigonometric identities', 'video'],
      ['Inverse trig functions', 'practice'],
      ['Solving triangles', 'practice'],
      ['Sequences and series', 'video'],
      ['Binomial theorem', 'practice'],
      ['Conic sections', 'video'],
      ['Precalculus review set', 'practice'],
      ['Precalculus final quiz', 'quiz'],
    ],
  }),
  // 正在学的五门课：下周起往后五周的安排。
  ...outlineTasks({
    course: CALCULUS,
    subject: MATH,
    idPrefix: 'ca',
    firstDayOffset: 7,
    everyDays: 4,
    done: false,
    lessons: [
      ['Trigonometric substitution', 'practice'],
      ['Partial fractions', 'practice'],
      ['Improper integrals', 'video'],
      ['Area between curves', 'practice'],
      ['Volumes of revolution', 'video'],
      ['Arc length', 'practice'],
      ['Sequences and limits', 'video'],
      ['Series convergence tests', 'practice'],
      ['Power series', 'video'],
    ],
  }),
  ...outlineTasks({
    course: LINEAR_ALGEBRA,
    subject: MATH,
    idPrefix: 'la',
    firstDayOffset: 8,
    everyDays: 4,
    done: false,
    lessons: [
      ['Orthogonal vectors and subspaces', 'video'],
      ['Projections onto subspaces', 'video'],
      ['Least squares practice', 'practice'],
      ['Gram–Schmidt process', 'video'],
      ['Determinant properties', 'practice'],
      ['Symmetric matrices', 'video'],
      ['Singular value decomposition', 'video'],
      ['Linear algebra final review', 'practice'],
    ],
  }),
  ...outlineTasks({
    course: PYTHON,
    subject: CS,
    idPrefix: 'py',
    firstDayOffset: 9,
    everyDays: 5,
    done: false,
    lessons: [
      ['Functions and scope', 'practice'],
      ['File input and output', 'practice'],
      ['Error handling', 'reading'],
      ['Classes and objects', 'practice'],
      ['Modules and packages', 'reading'],
      ['Mini project: text statistics', 'practice'],
      ['Python final quiz', 'quiz'],
    ],
  }),
  ...outlineTasks({
    course: ALGORITHMS,
    subject: CS,
    idPrefix: 'al',
    firstDayOffset: 10,
    everyDays: 5,
    done: false,
    lessons: [
      ['Heaps and priority queues', 'practice'],
      ['Binary search trees', 'practice'],
      ['Shortest paths', 'reading'],
      ['Dynamic programming intro', 'practice'],
      ['Greedy algorithms', 'practice'],
      ['Algorithms problem set', 'quiz'],
    ],
  }),
  ...outlineTasks({
    course: MACHINE_LEARNING,
    subject: AI,
    idPrefix: 'ml',
    firstDayOffset: 11,
    everyDays: 5,
    done: false,
    lessons: [
      ['ML lecture 5 notes', 'reading'],
      ['Backpropagation reading', 'reading'],
      ['Convolutional networks', 'reading'],
      ['Sequence models', 'reading'],
      ['Attention revisited', 'reading'],
      ['Course project proposal', 'practice'],
    ],
  }),
]
