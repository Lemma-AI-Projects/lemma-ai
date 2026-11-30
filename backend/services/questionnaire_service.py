"""Questionnaires in a conversation: the card a set of questions becomes, the
answer the user submits, the text the conversation keeps, and each
questionnaire's status.

Nothing has a table of its own; everything rides on ai_messages.tool_json:
- the assistant message that asked carries the card
  {"type": "questionnaire", "questionnaireId", "questions": [...]};
- the user message that answered carries
  {"type": "questionnaire_answer", "questionnaireId", "questions", "answers"},
  the questions copied in so the receipt (and the course builder) can read
  the answer without the card;
- its content_text is the answer written out, which is what the model reads
  on later turns (history only ever hands the model text).

Status is derived from that chain, never stored: answered once an answer to
it exists; superseded when a later questionnaire was sent before it was
answered (one open questionnaire per conversation); otherwise open.
"""

import uuid
from collections.abc import Sequence
from typing import Any, Literal

from pydantic import ValidationError
from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from ai import render_template
from core.errors import BusinessError
from models.ai_conversation import AiMessage
from schemas.questionnaire import EXTRA_OWN_ANSWERS, QuestionIn, QuestionnairePayload

CARD_TYPE = "questionnaire"
ANSWER_TYPE = "questionnaire_answer"
# The assistant's text when it sent a questionnaire without saying anything.
FALLBACK_TEXT = "请先回答下面几个问题。"

QUESTIONNAIRE_NOT_FOUND = "questionnaire_not_found"
QUESTIONNAIRE_CLOSED = "questionnaire_closed"
INVALID_QUESTIONNAIRE_ANSWER = "invalid_questionnaire_answer"

_STATUS = {
    QUESTIONNAIRE_NOT_FOUND: 404,
    QUESTIONNAIRE_CLOSED: 409,
    INVALID_QUESTIONNAIRE_ANSWER: 422,
}

Status = Literal["open", "answered", "superseded"]


class QuestionnaireError(BusinessError):
    """A questionnaire answer refused before the turn started; nothing was
    written. CLOSED: already answered, or superseded by a later one."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(code, _STATUS[code], message)


# ---------- the tool: questions -> card ----------


def parse_questions(
    args: dict[str, Any], *, slots: Sequence[str] | None
) -> tuple[list[QuestionIn], list[dict[str, str]]]:
    """(questions, errors) for an ask_questionnaire call; errors are
    {loc, msg} for the model to correct. With `slots` (课程生成模式) a
    question's slot must be one of them and no slot may repeat; without,
    slots are dropped."""
    try:
        payload = QuestionnairePayload.model_validate(args)
    except ValidationError as exc:
        return [], [
            {"loc": ".".join(str(part) for part in error["loc"]), "msg": error["msg"]}
            for error in exc.errors()
        ]
    questions = payload.questions
    if slots is None:
        return [q.model_copy(update={"slot": None}) for q in questions], []
    errors: list[dict[str, str]] = []
    seen: set[str] = set()
    for index, question in enumerate(questions):
        if question.slot is None:
            continue
        loc = f"questions.{index}.slot"
        if question.slot not in slots:
            errors.append({"loc": loc, "msg": f"slot 只能是 {'、'.join(slots)} 之一，或者不填"})
        elif question.slot in seen:
            errors.append({"loc": loc, "msg": f"「{question.slot}」已经有一道题了，一项只问一道"})
        seen.add(question.slot)
    return (questions if not errors else []), errors


def make_card(questions: Sequence[QuestionIn]) -> dict[str, Any]:
    """The wire card (also the assistant message's tool_json). Ids are given
    here: q1, q2, ... and a new questionnaire id."""
    return {
        "type": CARD_TYPE,
        "questionnaireId": str(uuid.uuid4()),
        "questions": [
            {
                "id": f"q{index}",
                "title": question.title,
                "options": list(question.options),
                "multiple": question.multiple,
                **({"slot": question.slot} if question.slot else {}),
            }
            for index, question in enumerate(questions, start=1)
        ],
    }


# ---------- the answer ----------


def _invalid(message: str) -> QuestionnaireError:
    return QuestionnaireError(INVALID_QUESTIONNAIRE_ANSWER, message)


def check_answers(
    questions: Sequence[dict[str, Any]], answers: dict[str, list[str]]
) -> dict[str, list[str]]:
    """The answers cleaned (stripped, empty and repeated strings dropped),
    with every question present in questionnaire order; raises
    invalid_questionnaire_answer for an unknown question id, more than one
    answer to a single-choice question, too many answers to a multiple-choice
    one, or nothing answered at all."""
    known = {question["id"]: question for question in questions}
    unknown = [question_id for question_id in answers if question_id not in known]
    if unknown:
        raise _invalid(f"unknown question ids: {unknown}")
    cleaned: dict[str, list[str]] = {}
    for question in questions:
        values = list(dict.fromkeys(v.strip() for v in answers.get(question["id"], []) if v.strip()))
        limit = len(question["options"]) + EXTRA_OWN_ANSWERS if question.get("multiple") else 1
        if len(values) > limit:
            raise _invalid(f"question {question['id']} takes at most {limit} answers")
        cleaned[question["id"]] = values
    if not any(cleaned.values()):
        raise _invalid("no question answered")
    return cleaned


def render_answer_text(questions: Sequence[dict[str, Any]], answers: dict[str, list[str]]) -> str:
    """The answer as the user message's text: every question with what was
    recorded (own words marked), unanswered ones included."""
    lines = ["【问卷回答】"]
    for number, question in enumerate(questions, start=1):
        suffix = "（可多选）" if question.get("multiple") else ""
        values = answers.get(question["id"], [])
        shown = "；".join(
            value if value in question["options"] else f"{value}（自己写的）" for value in values
        )
        lines.append(f"{number}. {question['title']}{suffix}")
        lines.append(f"回答：{shown or '（未作答）'}")
    return "\n".join(lines)


def answer_tool(card: dict[str, Any], answers: dict[str, list[str]]) -> dict[str, Any]:
    """The answering user message's tool_json."""
    return {
        "type": ANSWER_TYPE,
        "questionnaireId": card["questionnaireId"],
        "questions": card["questions"],
        "answers": {question["id"]: answers.get(question["id"], []) for question in card["questions"]},
    }


# ---------- status ----------


def _of_type(tool: object, kind: str) -> bool:
    return isinstance(tool, dict) and tool.get("type") == kind


def annotate(tools: Sequence[dict[str, Any] | None]) -> list[dict[str, Any] | None]:
    """The tool_json of a conversation's messages, in order, with each
    questionnaire card's status added; other tools come back unchanged."""
    answered = {tool["questionnaireId"] for tool in tools if _of_type(tool, ANSWER_TYPE)}
    cards = [index for index, tool in enumerate(tools) if _of_type(tool, CARD_TYPE)]
    out = list(tools)
    for position, index in enumerate(cards):
        card = tools[index]
        assert card is not None
        if card["questionnaireId"] in answered:
            status: Status = "answered"
        elif position < len(cards) - 1:
            status = "superseded"
        else:
            status = "open"
        out[index] = {**card, "status": status}
    return out


def open_card(tools: Sequence[dict[str, Any] | None]) -> dict[str, Any] | None:
    """The open questionnaire among these messages' tool_json, if any."""
    for tool in reversed(annotate(tools)):
        if _of_type(tool, CARD_TYPE):
            assert tool is not None
            return tool if tool["status"] == "open" else None
    return None


def pending_note(card: dict[str, Any]) -> str:
    """What the model is told on a turn where an open questionnaire was not
    answered (the user typed instead)."""
    questions = "\n".join(
        f"{number}. {question['title']}（选项：{' / '.join(question['options'])}）"
        for number, question in enumerate(card["questions"], start=1)
    )
    return render_template("questionnaire_pending", {"questions": questions})


async def answers_in(db: AsyncSession, *, conversation_id: uuid.UUID) -> list[dict[str, Any]]:
    """Every questionnaire answer submitted in this conversation (the user
    messages' tool_json, with their questions), oldest first — the whole
    conversation, not just the history window. Ownership is checked by the
    caller."""
    rows = await db.execute(
        select(AiMessage.tool_json)
        .where(
            AiMessage.conversation_id == conversation_id,
            AiMessage.role == "user",
            AiMessage.tool_json["type"].astext == ANSWER_TYPE,
        )
        .order_by(AiMessage.created_at)
    )
    return [tool for tool in rows.scalars() if isinstance(tool, dict)]


async def find_for_answer(
    db: AsyncSession, *, conversation_id: uuid.UUID, questionnaire_id: uuid.UUID
) -> tuple[dict[str, Any], Status] | None:
    """The card of a questionnaire sent in this conversation, with its status
    across the whole conversation; None when it isn't there. Ownership of
    the conversation is checked by the caller."""
    key = str(questionnaire_id)
    card_row = (
        await db.execute(
            select(AiMessage.tool_json, AiMessage.created_at).where(
                AiMessage.conversation_id == conversation_id,
                AiMessage.role == "assistant",
                AiMessage.tool_json["type"].astext == CARD_TYPE,
                AiMessage.tool_json["questionnaireId"].astext == key,
            )
        )
    ).one_or_none()
    if card_row is None:
        return None
    answered = (
        await db.execute(
            select(
                exists().where(
                    AiMessage.conversation_id == conversation_id,
                    AiMessage.role == "user",
                    AiMessage.tool_json["type"].astext == ANSWER_TYPE,
                    AiMessage.tool_json["questionnaireId"].astext == key,
                )
            )
        )
    ).scalar_one()
    if answered:
        return card_row.tool_json, "answered"
    later = (
        await db.execute(
            select(
                exists().where(
                    AiMessage.conversation_id == conversation_id,
                    AiMessage.role == "assistant",
                    AiMessage.tool_json["type"].astext == CARD_TYPE,
                    AiMessage.created_at > card_row.created_at,
                )
            )
        )
    ).scalar_one()
    return card_row.tool_json, ("superseded" if later else "open")
