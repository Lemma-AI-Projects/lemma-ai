import type { QuestionnaireDraft, QuestionnaireQuestion } from '@/features/conversation'
import type { AnswersBody, BuildRound } from './courseBuildApi'

/** 一轮问卷换成问卷组件用的样子：题、已经存下的回答，和从哪道题开始。 */
export interface BuildQuestionnaire {
  questions: QuestionnaireQuestion[]
  /** 后端存着的回答：刷新、换标签页回来，答过的题还在。 */
  draft: QuestionnaireDraft
  /** 第一道没答的题；都答了就停在最后一题，等用户点「提交」。 */
  startIndex: number
}

/** 后端一道题只收一个回答，所以都是单选。 */
export function toQuestionnaire(round: BuildRound): BuildQuestionnaire {
  const questions = round.questions.map((question) => ({
    id: question.id,
    title: question.question,
    options: question.options,
  }))
  const draft: QuestionnaireDraft = {}
  for (const question of round.questions) {
    if (question.answer !== null) {
      draft[question.id] = [question.answer]
    }
  }
  const firstOpen = round.questions.findIndex((question) => question.answer === null)
  return {
    questions,
    draft,
    startIndex: firstOpen === -1 ? Math.max(0, questions.length - 1) : firstOpen,
  }
}

/** 存或交这几道题的回答。没答的题不带；交卷时由页面保证每道都答了。 */
export function toAnswersPayload(
  questions: readonly QuestionnaireQuestion[],
  draft: QuestionnaireDraft,
  submit: boolean
): AnswersBody {
  return {
    answers: questions.flatMap((question) => {
      const answer = draft[question.id]?.[0]?.trim()
      return answer ? [{ questionId: question.id, answer }] : []
    }),
    submit,
  }
}

/** 这一轮的每道题都有回答了。 */
export function isEveryQuestionAnswered(
  questions: readonly QuestionnaireQuestion[],
  draft: QuestionnaireDraft
): boolean {
  return questions.every((question) => (draft[question.id]?.length ?? 0) > 0)
}
