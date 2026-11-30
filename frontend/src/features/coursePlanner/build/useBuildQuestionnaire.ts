import { useMemo, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'

import {
  useQuestionnaire,
  type QuestionnaireDraft,
  type QuestionnaireQuestion,
} from '@/features/conversation'
import { toAnswersPayload, toQuestionnaire } from './buildQuestionnaire'
import { QUESTIONNAIRE_SUBMIT_FAILED_TEXT, isStaleRoundError } from './buildTexts'
import {
  courseBuildQueryKey,
  useSaveAnswersMutation,
  type BuildRound,
} from './courseBuildApi'

const NO_QUESTIONS: QuestionnaireQuestion[] = []

/**
 * 建课问卷的作答：接着后端存下的回答答，每记下一道就存一道（换标签页、刷新都不丢），
 * 交卷时把这一轮全部交上去。round 为 null 时没有在答的问卷。
 *
 * 别的标签页先交了，这里存或交会拿到 409：不报错，重新读一次建课状态就跟上了。
 */
export function useBuildQuestionnaire(courseId: string, round: BuildRound | null) {
  const queryClient = useQueryClient()
  const prepared = useMemo(() => (round ? toQuestionnaire(round) : null), [round])
  const questions = prepared?.questions ?? NO_QUESTIONS
  // 换了一轮（或者交完了），作答过程从这一轮存下的回答重新开始。
  const resetKey = round ? `${courseId}:${round.round}` : 'none'
  const questionnaire = useQuestionnaire(questions, {
    initial: prepared ? { draft: prepared.draft, index: prepared.startIndex } : undefined,
    resetKey,
  })
  const [minimized, setMinimized] = useState(false)
  const [boundKey, setBoundKey] = useState(resetKey)
  if (boundKey !== resetKey) {
    setBoundKey(resetKey)
    setMinimized(false)
  }

  const save = useSaveAnswersMutation(courseId)
  const submission = useSaveAnswersMutation(courseId)

  const catchUpOnStale = (error: unknown) => {
    if (isStaleRoundError(error)) {
      void queryClient.invalidateQueries({ queryKey: courseBuildQueryKey(courseId) })
    }
  }

  const saveQuestion = (question: QuestionnaireQuestion | undefined, draft: QuestionnaireDraft | null) => {
    if (!round || !question || !draft) return
    save.mutate(
      { round: round.round, body: toAnswersPayload([question], draft, false) },
      { onError: catchUpOnStale }
    )
  }

  const current = questions[questionnaire.index]

  return {
    /** 有在答的问卷时是题；没有时是空的。 */
    questions,
    index: questionnaire.index,
    draft: questionnaire.draft,
    goTo: questionnaire.goTo,
    pendingText: questionnaire.pendingText,
    setPendingText: questionnaire.setPendingText,
    minimized,
    setMinimized,
    answer: (value: string) => saveQuestion(current, questionnaire.answer(value)),
    write: (value: string) => saveQuestion(current, questionnaire.write(value)),
    submit: () => {
      if (!round) return
      submission.mutate(
        {
          round: round.round,
          body: toAnswersPayload(questions, questionnaire.draftWithPending(), true),
        },
        { onError: catchUpOnStale }
      )
    },
    submitting: submission.isPending,
    submitError:
      submission.isError && !isStaleRoundError(submission.error)
        ? QUESTIONNAIRE_SUBMIT_FAILED_TEXT
        : null,
  }
}
