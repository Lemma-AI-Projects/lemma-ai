"""问卷: the six fixed slots, check one and check two, answers saved as they
come, and the pairs handed to the course library. Pure.

Question ids are r1-1, r1-2, ... and r2-1, ...: stable within a build, which
is all the page needs to save an answer to the right question.
"""

from services.course_builder.types import (
    AnswerInput,
    FollowupOutput,
    IntakeOutput,
    Question,
    Questionnaire,
    QuestionnaireView,
    QuestionView,
    WrittenPair,
)
from services.course_library import QAPair

SLOTS = ("主题", "范围", "目的", "深度", "起点", "讲解风格")


def missing_slots(output: IntakeOutput) -> list[str]:
    """Fixed slots with neither a written pair nor a round 1 question."""
    covered = {pair.slot for pair in output.pairs} | {q.slot for q in output.questions}
    return [slot for slot in SLOTS if slot not in covered]


def intake_problems(output: IntakeOutput) -> list[str]:
    """检查一: every fixed slot has somewhere to land."""
    return [
        f"固定槽位「{slot}」没有着落：既没有写成问答对，也没有出题"
        for slot in missing_slots(output)
    ]


def followup_problems(output: FollowupOutput, count_range: tuple[int, int]) -> list[str]:
    """检查二: the number of round 2 questions."""
    low, high = count_range
    count = len(output.questions)
    if low <= count <= high:
        return []
    return [f"第二轮的题有 {count} 道，不在 {low} 到 {high} 道之间"]


def from_intake(output: IntakeOutput) -> Questionnaire:
    """问卷过程 after ①. With no round 1 question, round 1 counts as
    submitted at once (doc: 0 道时直接进 ③)."""
    return Questionnaire(
        written=[
            WrittenPair(question=pair.question, answer=pair.answer, slot=pair.slot)
            for pair in output.pairs
        ],
        round1=[
            Question(id=f"r1-{i}", question=q.question, options=list(q.options), slot=q.slot)
            for i, q in enumerate(output.questions, start=1)
        ],
        round1_submitted=not output.questions,
    )


def with_round2(questionnaire: Questionnaire, output: FollowupOutput) -> Questionnaire:
    return questionnaire.model_copy(
        update={
            "round2": [
                Question(id=f"r2-{i}", question=q.question, options=list(q.options))
                for i, q in enumerate(output.questions, start=1)
            ]
        }
    )


def questions_of(questionnaire: Questionnaire, round_number: int) -> list[Question]:
    if round_number == 1:
        return questionnaire.round1
    return questionnaire.round2 or []


def unknown_questions(
    questionnaire: Questionnaire, round_number: int, answers: list[AnswerInput]
) -> list[str]:
    ids = {q.id for q in questions_of(questionnaire, round_number)}
    return [a.question_id for a in answers if a.question_id not in ids]


def with_answers(
    questionnaire: Questionnaire, round_number: int, answers: list[AnswerInput]
) -> Questionnaire:
    """Answers saved one question at a time: a later save of the same
    question replaces the earlier one; a blank answer clears it. Ids must be
    known (unknown_questions)."""
    given = {a.question_id: a.answer.strip() or None for a in answers}
    updated = [
        q.model_copy(update={"answer": given[q.id]}) if q.id in given else q
        for q in questions_of(questionnaire, round_number)
    ]
    key = "round1" if round_number == 1 else "round2"
    return questionnaire.model_copy(update={key: updated})


def unanswered(questionnaire: Questionnaire, round_number: int) -> list[str]:
    return [q.id for q in questions_of(questionnaire, round_number) if q.answer is None]


def qa_pairs(questionnaire: Questionnaire) -> list[QAPair]:
    """⑤ 交出: written pairs, then round 1, then round 2; slots dropped."""
    pairs = [QAPair(question=p.question, answer=p.answer) for p in questionnaire.written]
    for q in [*questionnaire.round1, *(questionnaire.round2 or [])]:
        pairs.append(QAPair(question=q.question, answer=q.answer or ""))
    return pairs


def answered_pairs(questionnaire: Questionnaire) -> list[QAPair]:
    """What the follow-up AI reads: written pairs and the answered round 1."""
    pairs = [QAPair(question=p.question, answer=p.answer) for p in questionnaire.written]
    pairs.extend(
        QAPair(question=q.question, answer=q.answer)
        for q in questionnaire.round1
        if q.answer is not None
    )
    return pairs


def round_view(questionnaire: Questionnaire, round_number: int) -> QuestionnaireView:
    return QuestionnaireView(
        round=round_number,
        questions=[
            QuestionView(id=q.id, question=q.question, options=list(q.options), answer=q.answer)
            for q in questions_of(questionnaire, round_number)
        ],
    )


def submitted_rounds(questionnaire: Questionnaire, *, pairs_handed: bool) -> list[QuestionnaireView]:
    """The rounds already submitted, in order, as the page shows them after
    submitting. Round 2 counts as submitted once the pairs are in the course
    library (pairs_handed). A round with no question is left out."""
    submitted = [
        (1, questionnaire.round1_submitted),
        (2, pairs_handed and questionnaire.round2 is not None),
    ]
    return [
        round_view(questionnaire, number)
        for number, done in submitted
        if done and questions_of(questionnaire, number)
    ]
