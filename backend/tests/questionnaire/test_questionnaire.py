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


def q(title: str = "掌握到什么程度？", options: list[str] | None = None, **extra: object) -> dict:
    return {"title": title, "options": options or ["刚入门", "会一些", "很熟"], **extra}


# ---------- payload ----------


def test_a_valid_payload_becomes_a_card_with_ids() -> None:
    questions, errors = qs.parse_questions(
        {"questions": [q(), q("想练哪几类？", ["边界", "旋转数组"], multiple=True)]}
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
    questions, errors = qs.parse_questions(payload)
    assert questions == [] and errors
    assert all(set(error) == {"loc", "msg"} for error in errors)


def test_text_is_stripped() -> None:
    questions, _ = qs.parse_questions({"questions": [q("  题干  ", [" a ", "b"])]})
    assert questions[0].title == "题干" and questions[0].options == ["a", "b"]


def test_a_question_is_a_title_options_and_multiple_and_nothing_else() -> None:
    """The questionnaire is generic: a field naming what the question is for
    (the course chat's old `slot`) is an unknown field like any other."""
    questions, errors = qs.parse_questions({"questions": [q(slot="深度")]})
    assert questions == [] and [e["loc"] for e in errors] == ["questions.0.slot"]
    card = qs.make_card(qs.parse_questions({"questions": [q()]})[0])
    assert set(card["questions"][0]) == {"id", "title", "options", "multiple"}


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


def statuses(tools: list) -> list:
    return [t and t.get("status") for t in qs.annotate(tools)]


def test_a_questionnaire_is_open_only_while_it_is_the_last_message() -> None:
    graph = {"type": "desmos_graph", "graphId": "g"}
    # One entry per message: user, card a, its answer, assistant with a graph,
    # user, card b, user typing, assistant, card c.
    tools = [None, card("a"), answer("a"), graph, None, card("b"), None, None, card("c")]
    assert statuses(tools) == [None, "answered", None, None, None, "closed", None, None, "open"]
    assert qs.annotate(tools)[3] is graph and "status" not in tools[1]
    assert qs.open_card(tools)["questionnaireId"] == "c"
    # The user typed: c closes.
    assert statuses([*tools, None])[-2] == "closed" and qs.open_card([*tools, None]) is None
    assert qs.open_card([card("a"), answer("a")]) is None
    assert qs.open_card([None, graph]) is None
    assert qs.open_card([]) is None


def test_answered_wins_over_anything_in_between() -> None:
    """Typed while the typed turn was not written yet, then answered: once
    both are written, a message sits between the card and its answer."""
    assert statuses([None, card("a"), None, None, answer("a")])[1] == "answered"


def test_any_message_after_it_closes_it_even_another_turns_reply() -> None:
    """Two tabs: the other turn's reply can land right after the card."""
    assert statuses([None, card("a"), None])[1] == "closed"
    assert statuses([None, card("a"), {"type": "desmos_graph", "graphId": "g"}])[1] == "closed"


def test_the_typed_turn_is_told_once_that_the_questionnaire_closed() -> None:
    open_last = [None, card("a")]
    note = qs.typed_turn_note(open_last)
    assert note is not None and "$" not in note
    assert "已经关闭，不能再交" in note and "随时可以交" not in note
    # The turn after: the questionnaire is not the last message any more.
    assert qs.typed_turn_note([*open_last, None, None]) is None
    assert qs.typed_turn_note([None, card("a"), answer("a"), None]) is None
    assert qs.typed_turn_note([]) is None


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
