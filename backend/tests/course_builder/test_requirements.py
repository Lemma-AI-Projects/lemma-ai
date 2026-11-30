"""六项 and the qa pairs, on the sentence-to-schedule doc's two samples: what
the doc's AI wrote becomes the course chat's written pairs, its two rounds
become answered questionnaire questions."""

import pytest

from services.course_builder import SLOTS, AnsweredQuestion, StatedPair, missing_slots, qa_pairs, texts
from tests.course_builder import samples as s


def test_the_six_slots_are_the_docs() -> None:
    assert SLOTS == tuple(s.samples()["slots"])


@pytest.mark.parametrize("who", ["lin", "zhou"])
def test_the_samples_land_every_slot_and_hand_over_the_docs_pairs(who: str) -> None:
    doc = s.samples()["questionnaires"][who]
    assert missing_slots(s.written(who), s.answered(who)) == doc["slots_missing"] == []
    pairs = qa_pairs(s.written(who), s.answered(who))
    assert len(pairs) == doc["qa_count"]
    assert texts.need_text(doc["words"], pairs) == doc["need_text"]


def test_a_slot_lands_by_a_written_pair_or_an_answered_question_only() -> None:
    asked = s.answered("lin")
    without_start = [q for q in asked if q.slot != "起点"]
    assert missing_slots(s.written("lin"), without_start) == ["起点"]
    unanswered = [q.model_copy(update={"answers": []}) if q.slot == "起点" else q for q in asked]
    assert missing_slots(s.written("lin"), unanswered) == ["起点"]
    stated = [*s.written("lin"), StatedPair(question="现在会多少", answer="初中物理还记得", slot="起点")]
    assert missing_slots(stated, without_start) == []
    assert missing_slots([], []) == list(SLOTS)


def test_answers_are_joined_and_unanswered_questions_give_no_pair() -> None:
    pairs = qa_pairs(
        [],
        [
            AnsweredQuestion(title="想练哪几类？", answers=["边界", "旋转数组"]),
            AnsweredQuestion(title="还有别的吗？", answers=[]),
        ],
    )
    assert [(p.question, p.answer) for p in pairs] == [("想练哪几类？", "边界、旋转数组")]


def test_written_text_is_stripped_and_needed() -> None:
    assert StatedPair(question=" 学习主题 ", answer=" 高中物理 ").question == "学习主题"
    with pytest.raises(ValueError):
        StatedPair(question="学习主题", answer="  ")
