"""The questionnaire's pure parts: the payload verdict, the card, the
answer check, the text the conversation keeps, status, and the chat request
contract."""

import uuid

import pytest
from pydantic import ValidationError

from schemas.ai import ChatRequest
from schemas.questionnaire import QuestionnaireAnswerIn
from services import questionnaire_service as qs
from services.questionnaire_service import QuestionnaireError

SLOTS = ("主题", "范围", "目的", "深度", "起点", "讲解风格")


def q(title: str = "掌握到什么程度？", options: list[str] | None = None, **extra: object) -> dict:
    return {"title": title, "options": options or ["刚入门", "会一些", "很熟"], **extra}


# ---------- payload ----------


def test_a_valid_payload_becomes_a_card_with_ids() -> None:
    questions, errors = qs.parse_questions(
        {"questions": [q(), q("想练哪几类？", ["边界", "旋转数组"], multiple=True)]}, slots=None
    )
    assert errors == []
    card = qs.make_card(questions)
    assert card["type"] == "questionnaire"
    uuid.UUID(card["questionnaireId"])
    assert card["questions"] == [
        {"id": "q1", "title": "掌握到什么程度？", "options": ["刚入门", "会一些", "很熟"], "multiple": False},
        {"id": "q2", "title": "想练哪几类？", "options": ["边界", "旋转数组"], "multiple": True},
    ]


@pytest.mark.parametrize(
    "payload",
    [
        {"questions": []},
        {"questions": [q()] * 7},
        {"questions": [q(options=["只有一个"])]},
        {"questions": [q(options=["a", "b", "c", "d", "e", "f", "g"])]},
        {"questions": [q(options=["a", "a"])]},
        {"questions": [q(options=["a", "其他"])]},
        {"questions": [q(options=["a", "x" * 61])]},
        {"questions": [q(title="")]},
        {"questions": [q(title="x" * 121)]},
        {"questions": [q(options=["a", "  "])]},
        {"questions": [{**q(), "hint": "unknown field"}]},
        {},
    ],
)
def test_bad_payloads_come_back_as_errors(payload: dict) -> None:
    questions, errors = qs.parse_questions(payload, slots=None)
    assert questions == [] and errors
    assert all(set(error) == {"loc", "msg"} for error in errors)


def test_text_is_stripped() -> None:
    questions, _ = qs.parse_questions({"questions": [q("  题干  ", [" a ", "b"])]}, slots=None)
    assert questions[0].title == "题干" and questions[0].options == ["a", "b"]


def test_slots_are_dropped_outside_the_course_chat() -> None:
    questions, errors = qs.parse_questions({"questions": [q(slot="深度")]}, slots=None)
    assert errors == [] and questions[0].slot is None
    assert "slot" not in qs.make_card(questions)["questions"][0]


def test_course_chat_slots_must_be_known_and_not_repeat() -> None:
    questions, errors = qs.parse_questions({"questions": [q(slot="深度"), q("追问", ["a", "b"])]}, slots=SLOTS)
    assert errors == []
    card = qs.make_card(questions)
    assert card["questions"][0]["slot"] == "深度" and "slot" not in card["questions"][1]

    _, errors = qs.parse_questions({"questions": [q(slot="难度")]}, slots=SLOTS)
    assert [e["loc"] for e in errors] == ["questions.0.slot"]
    _, errors = qs.parse_questions({"questions": [q(slot="起点"), q("又问起点", slot="起点")]}, slots=SLOTS)
    assert [e["loc"] for e in errors] == ["questions.1.slot"]


# ---------- answer ----------

QUESTIONS = [
    {"id": "q1", "title": "掌握到什么程度？", "options": ["刚入门", "会一些"], "multiple": False},
    {"id": "q2", "title": "想练哪几类？", "options": ["边界", "旋转数组"], "multiple": True},
    {"id": "q3", "title": "希望我怎么配合？", "options": ["先讲后练", "直接出题"], "multiple": False},
]


def test_answers_are_cleaned_and_every_question_is_present() -> None:
    cleaned = qs.check_answers(QUESTIONS, {"q1": [" 会一些 "], "q2": ["边界", "边界", "", "插值查找"]})
    assert cleaned == {"q1": ["会一些"], "q2": ["边界", "插值查找"], "q3": []}


@pytest.mark.parametrize(
    "answers",
    [
        {"q9": ["x"]},
        {"q1": ["刚入门", "会一些"]},
        {"q2": ["边界", "旋转数组", "a", "b", "c", "d", "e", "f"]},
        {},
        {"q1": ["  "]},
    ],
)
def test_bad_answers_are_refused(answers: dict) -> None:
    with pytest.raises(QuestionnaireError) as caught:
        qs.check_answers(QUESTIONS, answers)
    assert caught.value.code == "invalid_questionnaire_answer" and caught.value.status_code == 422


def test_answer_text_lists_every_question_and_marks_own_words() -> None:
    text = qs.render_answer_text(QUESTIONS, {"q1": ["会一些"], "q2": ["边界", "插值查找"], "q3": []})
    assert text == (
        "【问卷回答】\n"
        "1. 掌握到什么程度？\n回答：会一些\n"
        "2. 想练哪几类？（可多选）\n回答：边界；插值查找（自己写的）\n"
        "3. 希望我怎么配合？\n回答：（未作答）"
    )


def test_answer_tool_carries_questions_and_answers() -> None:
    card = {"type": "questionnaire", "questionnaireId": "x", "questions": QUESTIONS}
    tool = qs.answer_tool(card, {"q1": ["会一些"]})
    assert tool == {
        "type": "questionnaire_answer",
        "questionnaireId": "x",
        "questions": QUESTIONS,
        "answers": {"q1": ["会一些"], "q2": [], "q3": []},
    }


# ---------- status ----------


def card(qid: str) -> dict:
    return {"type": "questionnaire", "questionnaireId": qid, "questions": QUESTIONS}


def answer(qid: str) -> dict:
    return {"type": "questionnaire_answer", "questionnaireId": qid, "questions": QUESTIONS, "answers": {}}


def test_status_is_derived_from_the_chain() -> None:
    graph = {"type": "desmos_graph", "graphId": "g"}
    tools = [None, card("a"), answer("a"), graph, card("b"), None, card("c")]
    out = qs.annotate(tools)
    assert [t and t.get("status") for t in out] == [None, "answered", None, None, "superseded", None, "open"]
    assert out[3] is graph and "status" not in tools[1]
    assert qs.open_card(tools)["questionnaireId"] == "c"
    assert qs.open_card([card("a"), answer("a")]) is None
    assert qs.open_card([None, graph]) is None


def test_pending_note_lists_the_questions() -> None:
    note = qs.pending_note(card("a"))
    assert "1. 掌握到什么程度？（选项：刚入门 / 会一些）" in note
    assert "$" not in note


# ---------- the chat request ----------


def test_a_turn_is_either_a_message_or_an_answer() -> None:
    conversation = str(uuid.uuid4())
    answer_body = {"questionnaireId": str(uuid.uuid4()), "answers": {"q1": ["a"]}}
    ChatRequest.model_validate({"messages": [{"role": "user", "content": "hi"}]})
    request = ChatRequest.model_validate({"conversationId": conversation, "questionnaireAnswer": answer_body})
    assert request.questionnaire_answer is not None and request.messages is None
    for bad in (
        {},
        {"conversationId": conversation, "messages": [{"role": "user", "content": "hi"}], "questionnaireAnswer": answer_body},
        {"questionnaireAnswer": answer_body},
    ):
        with pytest.raises(ValidationError):
            ChatRequest.model_validate(bad)


def test_answer_body_limits() -> None:
    base = {"questionnaireId": str(uuid.uuid4())}
    QuestionnaireAnswerIn.model_validate({**base, "answers": {"q1": ["x" * 500]}})
    for answers in ({"q1": ["x" * 501]}, {f"q{i}": ["a"] for i in range(7)}, {"q1": ["a"] * 12}):
        with pytest.raises(ValidationError):
            QuestionnaireAnswerIn.model_validate({**base, "answers": answers})
