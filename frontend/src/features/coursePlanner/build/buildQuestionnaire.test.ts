import { describe, expect, it } from 'vitest'

import {
  isEveryQuestionAnswered,
  toAnswersPayload,
  toQuestionnaire,
} from './buildQuestionnaire'
import type { BuildRound } from './courseBuildApi'

const ROUND: BuildRound = {
  round: 1,
  questions: [
    { id: 'r1-1', question: '学到什么程度？', options: ['会做常规题', '能做难题'], answer: '会做常规题' },
    { id: 'r1-2', question: '基础怎么样？', options: ['还记得', '忘光了'], answer: null },
    { id: 'r1-3', question: '喜欢怎么讲？', options: ['多举例子', '多推导'], answer: '想看动画演示' },
  ],
}

describe('toQuestionnaire', () => {
  it('shows the questions with the answers already saved, from the first open one', () => {
    expect(toQuestionnaire(ROUND)).toEqual({
      questions: [
        { id: 'r1-1', title: '学到什么程度？', options: ['会做常规题', '能做难题'] },
        { id: 'r1-2', title: '基础怎么样？', options: ['还记得', '忘光了'] },
        { id: 'r1-3', title: '喜欢怎么讲？', options: ['多举例子', '多推导'] },
      ],
      // 自己写的回答不在选项里，照样是这道题的回答。
      draft: { 'r1-1': ['会做常规题'], 'r1-3': ['想看动画演示'] },
      startIndex: 1,
    })
  })

  it('starts on the first question when nothing is answered, on the last when all are', () => {
    const blank = { ...ROUND, questions: ROUND.questions.map((q) => ({ ...q, answer: null })) }
    expect(toQuestionnaire(blank).startIndex).toBe(0)
    const full = { ...ROUND, questions: ROUND.questions.map((q) => ({ ...q, answer: 'x' })) }
    expect(toQuestionnaire(full).startIndex).toBe(2)
  })
})

describe('toAnswersPayload', () => {
  const { questions, draft } = toQuestionnaire(ROUND)

  it('saves one question at a time', () => {
    expect(toAnswersPayload([questions[0]], draft, false)).toEqual({
      answers: [{ questionId: 'r1-1', answer: '会做常规题' }],
      submit: false,
    })
  })

  it('submits every answered question, own words included, and leaves out blanks', () => {
    expect(toAnswersPayload(questions, { ...draft, 'r1-2': ['  '] }, true)).toEqual({
      answers: [
        { questionId: 'r1-1', answer: '会做常规题' },
        { questionId: 'r1-3', answer: '想看动画演示' },
      ],
      submit: true,
    })
  })

  it('knows when every question is answered', () => {
    expect(isEveryQuestionAnswered(questions, draft)).toBe(false)
    expect(isEveryQuestionAnswered(questions, { ...draft, 'r1-2': ['还记得'] })).toBe(true)
  })
})
