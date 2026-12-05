// 对话里「运行流程」的前端视图模型：助手在给出正文之前做了哪些事
// （思考、联网搜索、建课的各个步骤……）。
//
// 后端还没有下发这类数据。接入真实数据时以交接单为准重新映射，不要把这里的形态当成契约。
//
// 组件还在 sandbox 里迭代：每次改动新开一个版本（同目录的 ConversationProcessV*.tsx），
// 旧版本原样留着做对比。这份形态各个版本共用。

// 一步现在的状态。done 是做完了；pending 是事先知道要做、还没轮到。
export type ConversationProcessStepStatus = 'running' | 'done' | 'error' | 'pending'

export interface ConversationProcessLink {
  title: string
  url: string
}

// 一步展开之后显示的内容。
export type ConversationProcessDetail =
  // 一段文字：思考的内容、这一步的结果，或失败的原因。
  | { type: 'text'; text: string }
  // 一组链接：比如联网搜索找到的网页。
  | { type: 'links'; links: ConversationProcessLink[] }
  // 一组短标签：比如知识点、资料名。
  | { type: 'tags'; tags: string[] }

export interface ConversationProcessStep {
  id: string
  // 一句话说明这一步，说法跟着状态走：进行中「正在搜索…」，做完「搜索了…」，失败「搜索…失败」。
  title: string
  status: ConversationProcessStepStatus
  // 标题后面的补充，比如数量、用时。只有 V1 显示它，V2 起不再用。
  description?: string
  // 没有这一项的步骤只是一行字，不能展开。
  detail?: ConversationProcessDetail
  // 展开的内容是不是一开始就摊开。
  defaultOpen?: boolean
}

export interface ConversationProcess {
  // 汇总的一句话，说法同样跟着状态走：「正在查找资料」「查找了资料」。
  title: string
  status: 'running' | 'done' | 'error'
  steps: ConversationProcessStep[]
}
