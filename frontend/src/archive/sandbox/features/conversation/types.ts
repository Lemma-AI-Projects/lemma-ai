// [档案] 精简过的副本：只留 Sandbox 页用得到的部分。
// 原件是 features/conversation/types.ts，那里还有思考过程、工具引用、附件等，这里都去掉了。

export type ConversationTurnRole = 'user' | 'assistant'

export interface ConversationTextBlock {
  id: string
  type: 'text'
  content: string
}

export interface ConversationMarkdownBlock {
  id: string
  type: 'markdown'
  content: string
}

// 编排卡片只展示 章 -> 单元 两层；单元行用「N 个学习点」交代规模，不逐条列学习点
// （36rem 宽的卡片里三层缩进读不清，准备阶段逐个转圈信息量也不大）。
export interface ConversationToolLesson {
  id: string
  title: string
  pointCount: number
  status?: 'not-started' | 'in-progress' | 'completed' | 'failed'
}

export type ConversationToolStage =
  | 'questionnaire'
  | 'searching'
  | 'materializing'
  | 'ready'

export interface ConversationToolQuestion {
  id: string
  title: string
  options: string[]
}

export interface ConversationToolAnswer {
  questionId: string
  answer: string
}

export interface ConversationToolModule {
  id: string
  title: string
  lessons: ConversationToolLesson[]
  status?: 'not-started' | 'in-progress' | 'completed' | 'failed'
}

export type ConversationTurnBlock = ConversationTextBlock | ConversationMarkdownBlock

export interface ConversationTurn {
  id: string
  role: ConversationTurnRole
  createdAt: string
  blocks: ConversationTurnBlock[]
}
