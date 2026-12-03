"""Questionnaires in a conversation: the card a set of questions becomes, the
answer the user submits, the text the conversation keeps, and each
questionnaire's status.

Nothing has a table of its own; everything rides on ai_messages.tool_json:
- the assistant message that asked carries the card
  {"type": "questionnaire", "questionnaireId", "questions": [...]};
- the user message that answered carries
  {"type": "questionnaire_answer", "questionnaireId", "questions", "answers"},
  the questions copied in so the receipt (and whoever uses the answers) can
  read the answer without the card;
- its content_text is the answer written out, which is what the model reads
  as the user's message on that turn and the turns after.

A questionnaire is the same thing in every conversation: nothing here knows
what the answers are for.

Status is derived from that chain, never stored. A questionnaire is open
only while it is the conversation's last message. Once anything comes after
it: answered when an answer to it exists, otherwise closed — the user typed
instead of answering, and it can never be answered after that. So at most
one questionnaire is open, and only the last message can be it. "After"
means what was written, not what was sent: a turn that failed before its
first character wrote nothing and closes nothing.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import ValidationError
from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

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

Status = Literal["open", "answered", "closed"]


class QuestionnaireError(BusinessError):
    """A questionnaire answer refused before the turn started; nothing was
    written. CLOSED: already answered, or closed (the user typed instead)."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(code, _STATUS[code], message)


# ---------- the tool: questions -> card ----------


def parse_questions(args: dict[str, Any]) -> tuple[list[QuestionIn], list[dict[str, str]]]:
    """(questions, errors) for an ask_questionnaire call; errors are
    {loc, msg} for the model to correct."""
    try:
        payload = QuestionnairePayload.model_validate(args)
    except ValidationError as exc:
        return [], [
            {"loc": ".".join(str(part) for part in error["loc"]), "msg": error["msg"]}
            for error in exc.errors()
        ]
    return payload.questions, []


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
    """The tool_json of a conversation's messages — one entry per message, in
    order, None for a message without one — with each questionnaire card's
    status added; other tools come back unchanged."""
    answered = {tool["questionnaireId"] for tool in tools if _of_type(tool, ANSWER_TYPE)}
    out = list(tools)
    for index, tool in enumerate(tools):
        if not _of_type(tool, CARD_TYPE):
            continue
        assert tool is not None
        if tool["questionnaireId"] in answered:
            status: Status = "answered"
        elif index < len(tools) - 1:
            status = "closed"
        else:
            status = "open"
        out[index] = {**tool, "status": status}
    return out


def open_card(tools: Sequence[dict[str, Any] | None]) -> dict[str, Any] | None:
    """The questionnaire still open among these messages' tool_json (one
    entry per message, in order): only the last message can be one."""
    if not tools:
        return None
    last = annotate(tools)[-1]
    if last is not None and _of_type(last, CARD_TYPE) and last["status"] == "open":
        return last
    return None


def typed_turn_note(tools: Sequence[dict[str, Any] | None]) -> str | None:
    """What the model is told on a typed turn when the conversation's last
    message is a questionnaire still open: the user typed instead of
    answering, so it closes with this message. Given on that turn only; on
    later turns the questionnaire's state is in the return of the replayed
    call that sent it (services/tool_records.py)."""
    return render_template("questionnaire_closed") if open_card(tools) is not None else None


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


@dataclass(frozen=True)
class Found:
    """A questionnaire to answer: its card, its status, and the tool call
    that sent it (its entry in the message's tool record; None when the
    record doesn't have one)."""

    card: dict[str, Any]
    status: Status
    call: dict[str, Any] | None


def _sending_call(log: object, key: str) -> dict[str, Any] | None:
    calls = log.get("calls") if isinstance(log, dict) else None
    for call in calls or []:
        if isinstance(call, dict) and (call.get("result") or {}).get("questionnaireId") == key:
            return call
    return None


async def find_for_answer(
    db: AsyncSession, *, conversation_id: uuid.UUID, questionnaire_id: uuid.UUID
) -> Found | None:
    """The card of a questionnaire sent in this conversation, with its status
    across the whole conversation (the rule of annotate) and the call that
    sent it; None when it isn't there. One statement. Ownership of the
    conversation is checked by the caller."""
    key = str(questionnaire_id)
    card, answer, later = AiMessage, aliased(AiMessage), aliased(AiMessage)
    row = (
        await db.execute(
            select(
                card.tool_json,
                card.tool_log_json,
                exists()
                .where(
                    answer.conversation_id == card.conversation_id,
                    answer.role == "user",
                    answer.tool_json["type"].astext == ANSWER_TYPE,
                    answer.tool_json["questionnaireId"].astext == key,
                )
                .label("answered"),
                exists()
                .where(later.conversation_id == card.conversation_id, later.created_at > card.created_at)
                .label("followed"),
            ).where(
                card.conversation_id == conversation_id,
                card.role == "assistant",
                card.tool_json["type"].astext == CARD_TYPE,
                card.tool_json["questionnaireId"].astext == key,
            )
        )
    ).one_or_none()
    if row is None:
        return None
    status: Status = "answered" if row.answered else "closed" if row.followed else "open"
    return Found(card=row.tool_json, status=status, call=_sending_call(row.tool_log_json, key))
