// 对话 feature 的公共入口。其他 feature 只能从这里引用（rules 第三章）。
// 开放对话页的外壳、消息气泡和问卷：建课页长得像一段对话，但不是对话。
export { ConversationLayout } from './ConversationLayout'
export { ConversationMessageList } from './ConversationMessageList'
export { createConversationTurns } from './createConversationTurns'
export { useStickToBottom } from './useStickToBottom'
export { ConversationQuestionnaireCollapsed } from './questionnaire/ConversationQuestionnaireCollapsed'
export { ConversationQuestionnaireDock } from './questionnaire/ConversationQuestionnaireDock'
export { ConversationQuestionnaireReceipt } from './questionnaire/ConversationQuestionnaireReceipt'
export { useQuestionnaire } from './questionnaire/useQuestionnaire'
export type {
  QuestionnaireDraft,
  QuestionnaireQuestion,
} from './questionnaire/questionnaire'
