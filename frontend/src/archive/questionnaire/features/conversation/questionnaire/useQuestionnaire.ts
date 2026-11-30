import { useState } from 'react'

import {
  applyAnswer,
  getQuestionAnswers,
  type QuestionnaireDraft,
  type QuestionnaireQuestion,
} from './questionnaire'

// 一份问卷的作答过程：现在停在第几题，以及每道题记下了什么。
// 状态放在页面这一层，而不是问卷面板里：收起问卷时面板会卸载，草稿和题号要留着；
// 聊天输入框里发来的文字，也要能记成当前这道题的回答。
export function useQuestionnaire(questions: QuestionnaireQuestion[]) {
  const [index, setIndex] = useState(0)
  const [draft, setDraft] = useState<QuestionnaireDraft>({})
  // 每道题正在写、还没填入的那句话，按题目 id 存：翻到别的题再翻回来，写了一半的还在。
  const [pendingTexts, setPendingTexts] = useState<Record<string, string>>({})

  const lastIndex = questions.length - 1
  const currentIndex = Math.min(index, lastIndex)
  const currentQuestion = questions[currentIndex]
  const pendingText = currentQuestion ? (pendingTexts[currentQuestion.id] ?? '') : ''

  const setPendingText = (text: string) => {
    if (!currentQuestion) {
      return
    }
    setPendingTexts((current) => ({ ...current, [currentQuestion.id]: text }))
  }

  // 当前这道题连同还没填入的那句话一起算的草稿：提交时用它，写了没按回车的也不会丢。
  // 那句话已经在回答里时不重复加（多选题再加一次会变成去掉）。
  const draftWithPending = (): QuestionnaireDraft => {
    const answer = pendingText.trim()
    if (
      !currentQuestion ||
      answer === '' ||
      getQuestionAnswers(draft, currentQuestion).includes(answer)
    ) {
      return draft
    }
    return applyAnswer(draft, currentQuestion, answer)
  }

  const goTo = (next: number) => {
    setIndex(Math.max(0, Math.min(next, lastIndex)))
  }

  // 给当前这道题记下一条回答：点一个选项，或发来一句自己写的话，规则相同。
  // 单选题答完自动翻到下一题；最后一题留在原地，等用户点「提交」。
  const answer = (value: string) => {
    const question = questions[currentIndex]
    const text = value.trim()
    if (!question || text === '') {
      return
    }
    setDraft((current) => applyAnswer(current, question, text))
    if (!question.multiple && currentIndex < lastIndex) {
      setIndex(currentIndex + 1)
    }
  }

  // 填入一句自己写的回答。和 answer 只差一点：多选题里已经有同样的一条时不动它
  // （answer 的规则是再来一次就去掉，那是给点选项用的）。
  const write = (value: string) => {
    const text = value.trim()
    if (
      currentQuestion?.multiple &&
      getQuestionAnswers(draft, currentQuestion).includes(text)
    ) {
      return
    }
    answer(text)
  }

  return {
    index: currentIndex,
    draft,
    goTo,
    answer,
    write,
    pendingText,
    setPendingText,
    draftWithPending,
  }
}
