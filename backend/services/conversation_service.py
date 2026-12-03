"""Conversation persistence and ownership rules.

Hard rule (IDOR red line): every query that touches a conversation by id MUST
filter by user_id as well. Callers never get to see whether a foreign
conversation exists — "not yours" and "not there" are both None -> 404.
"""

import json
import logging
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, insert, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import AsyncSessionLocal, engine
from core.transaction import transaction
from models.ai_conversation import AiConversation, AiMessage
from services import course_builder, course_deletion, course_library

logger = logging.getLogger(__name__)

# Context window for rebuilding history server-side: enough for coherent
# multi-turn chat without letting old conversations inflate token spend
# forever. Becomes a setting if a real need to tune it appears.
HISTORY_MESSAGE_LIMIT = 40

TITLE_MAX_CHARS = 50


def title_from_first_message(content: str) -> str:
    title = " ".join(content.strip().split())
    return title[:TITLE_MAX_CHARS] or "New chat"


async def get_owned_conversation(
    db: AsyncSession, *, user_id: uuid.UUID, conversation_id: uuid.UUID
) -> AiConversation | None:
    result = await db.execute(
        select(AiConversation).where(
            AiConversation.id == conversation_id,
            AiConversation.user_id == user_id,
        )
    )
    return result.scalar_one_or_none()


async def list_conversations(
    db: AsyncSession, *, user_id: uuid.UUID, limit: int = 50, offset: int = 0
) -> list[AiConversation]:
    """Main sidebar list: unfiled conversations only (拍板 2026-06-13).

    Conversations moved into a project live in the project page instead and
    don't leak into the main sidebar (ChatGPT-style IA, no double listing).
    """
    result = await db.execute(
        select(AiConversation)
        .where(
            AiConversation.user_id == user_id,
            AiConversation.project_id.is_(None),
        )
        .order_by(AiConversation.updated_at.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(result.scalars())


async def list_project_conversations(
    db: AsyncSession, *, project_id: uuid.UUID, limit: int = 50, offset: int = 0
) -> list[tuple[AiConversation, str | None]]:
    """Project chat list with previews: (conversation, last user message).

    Ownership of the project is checked by the caller. The preview is the
    last USER message (the question reads better than a markdown answer);
    correlated subquery rides the (conversation_id, created_at) index.
    """
    last_user_message = (
        select(AiMessage.content_text)
        .where(
            AiMessage.conversation_id == AiConversation.id,
            AiMessage.role == "user",
        )
        .order_by(AiMessage.created_at.desc())
        .limit(1)
        .scalar_subquery()
    )
    result = await db.execute(
        select(AiConversation, last_user_message)
        .where(AiConversation.project_id == project_id)
        .order_by(AiConversation.updated_at.desc())
        .limit(limit)
        .offset(offset)
    )
    return [(row[0], row[1]) for row in result.all()]


async def set_conversation_project(
    db: AsyncSession, conversation: AiConversation, *, project_id: uuid.UUID | None
) -> AiConversation:
    """Move a conversation into a project (or out, with None).

    Target project ownership is validated by the caller (api layer) — this
    function only flips the link.
    """
    conversation.project_id = project_id
    await db.commit()
    await db.refresh(conversation)
    return conversation


async def list_messages(
    db: AsyncSession, *, conversation_id: uuid.UUID
) -> list[AiMessage]:
    """Full message history, chronological. Ownership is checked by the caller
    via get_owned_conversation before this runs."""
    result = await db.execute(
        select(AiMessage)
        .where(AiMessage.conversation_id == conversation_id)
        .order_by(AiMessage.created_at.asc())
    )
    return list(result.scalars())


async def load_recent_history(
    db: AsyncSession, *, conversation_id: uuid.UUID
) -> list[AiMessage]:
    """Last N messages in chronological order (the model's context window)."""
    result = await db.execute(
        select(AiMessage)
        .where(AiMessage.conversation_id == conversation_id)
        .order_by(AiMessage.created_at.desc())
        .limit(HISTORY_MESSAGE_LIMIT)
    )
    return list(reversed(result.scalars().all()))


async def first_user_message(
    db: AsyncSession, *, conversation_id: uuid.UUID
) -> str | None:
    """The conversation's first user message (a course conversation's 原话).
    Ownership is checked by the caller."""
    result = await db.execute(
        select(AiMessage.content_text)
        .where(AiMessage.conversation_id == conversation_id, AiMessage.role == "user")
        .order_by(AiMessage.created_at.asc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def course_requirements(
    db: AsyncSession, *, conversation_id: uuid.UUID
) -> dict[str, Any]:
    """A course conversation's slot table as the row holds it right now
    ({} before anything was filled in). Read fresh where a decision depends
    on it: an earlier turn's write may land after a later turn started.
    Ownership is checked by the caller."""
    result = await db.execute(
        select(AiConversation.course_requirements_json).where(
            AiConversation.id == conversation_id
        )
    )
    return result.scalar_one_or_none() or {}


async def rename_conversation(
    db: AsyncSession, conversation: AiConversation, *, title: str
) -> AiConversation:
    conversation.title = title
    await db.commit()
    await db.refresh(conversation)
    return conversation


async def delete_conversation(
    db: AsyncSession, conversation: AiConversation
) -> None:
    """Hard delete by design; ai_messages rows go with it (FK CASCADE). A
    course conversation's course not confirmed yet is deleted with it, in
    the same transaction: it can only be confirmed in its conversation. A
    confirmed course stays."""
    async with transaction(db):
        if conversation.course_settings_json is not None:
            course_id = await course_builder.find_conversation_course(
                db, user_id=conversation.user_id, conversation_id=conversation.id
            )
            course = (
                await course_library.get_course(db, user_id=conversation.user_id, course_id=course_id)
                if course_id is not None
                else None
            )
            if course is not None and course.confirmed_at is None and course.deleted_at is None:
                await course_deletion.delete_course(db, user_id=conversation.user_id, course_id=course.id)
        await db.delete(conversation)


async def add_closing(
    db: AsyncSession,
    *,
    conversation_id: uuid.UUID,
    system_text: str,
    system_tool: dict[str, Any],
    assistant_text: str,
    assistant_tool: dict[str, Any] | None,
    tool_log: dict[str, Any] | None,
    raw_parts: dict[str, Any] | None,
) -> None:
    """A course build's closing turn: the 系统通知 (role system, which the
    model is shown in the user's place) and the course chat's answer, in the
    caller's transaction scope (the build's task ends its run in the same
    one). Nothing when the conversation is gone. Ownership is the caller's."""
    found = (
        await db.execute(select(AiConversation.id).where(AiConversation.id == conversation_id))
    ).scalar_one_or_none()
    if found is None:
        return
    at = datetime.now(UTC)
    await db.execute(
        insert(AiMessage),
        [
            {
                "id": uuid.uuid4(),
                "conversation_id": conversation_id,
                "role": "system",
                "content_text": system_text,
                "raw_parts_json": None,
                "tool_json": system_tool,
                "tool_log_json": None,
                "created_at": at,
            },
            {
                "id": uuid.uuid4(),
                "conversation_id": conversation_id,
                "role": "assistant",
                "content_text": assistant_text,
                "raw_parts_json": raw_parts,
                "tool_json": assistant_tool,
                "tool_log_json": tool_log,
                "created_at": at + timedelta(milliseconds=1),
            },
        ],
    )
    await db.execute(update(AiConversation).where(AiConversation.id == conversation_id).values(updated_at=func.now()))


# One statement per case. `done` is not held back for this write: the turn
# schedules it and sends `done` at once (chat_service.stream_turn). But the
# conversation's next message waits for it to land (prepare_turn's lookup
# grace), and the dev topology talks to a far-away Postgres — so transaction
# ceremony (BEGIN/.../COMMIT roundtrips) is real latency there. A single
# data-modifying-CTE statement under autocommit is still fully atomic (one
# statement = one implicit transaction; FK checks run at end of statement)
# but costs ONE roundtrip.
_PERSIST_TURN_NEW_CONVERSATION = text(
    """
    WITH conv AS (
        INSERT INTO ai_conversations
            (id, user_id, title, project_id, course_settings_json,
             course_requirements_json, created_at, updated_at)
        VALUES (:conversation_id, :user_id, :title, :project_id,
                CAST(:course_settings AS jsonb),
                CAST(:requirements_put AS jsonb), now(), now())
    )
    INSERT INTO ai_messages
        (id, conversation_id, role, content_text, reasoning_text,
         raw_parts_json, tool_json, tool_log_json, created_at)
    VALUES
        (:user_msg_id, :conversation_id, 'user', :user_content,
         NULL, NULL, CAST(:user_tool_json AS jsonb), NULL, :user_sent_at),
        (:assistant_msg_id, :conversation_id, 'assistant', :assistant_content,
         :assistant_reasoning_text, CAST(:raw_parts AS jsonb),
         CAST(:tool_json AS jsonb), CAST(:tool_log AS jsonb), :assistant_at)
    """
)

# The slot-table edits of a course conversation's turn are merged onto
# whatever the row holds NOW (not onto what the turn read when it started):
# keys removed, then keys put, every other key untouched. Two turns whose
# writes land in either order both keep their edits.
_PERSIST_TURN_EXISTING_CONVERSATION = text(
    """
    WITH msgs AS (
        INSERT INTO ai_messages
            (id, conversation_id, role, content_text, reasoning_text,
             raw_parts_json, tool_json, tool_log_json, created_at)
        VALUES
            (:user_msg_id, :conversation_id, 'user', :user_content,
             NULL, NULL, CAST(:user_tool_json AS jsonb), NULL, :user_sent_at),
            (:assistant_msg_id, :conversation_id, 'assistant', :assistant_content,
             :assistant_reasoning_text, CAST(:raw_parts AS jsonb),
             CAST(:tool_json AS jsonb), CAST(:tool_log AS jsonb), :assistant_at)
    )
    UPDATE ai_conversations SET
        updated_at = now(),
        course_requirements_json = CASE
            WHEN CAST(:requirements_put AS jsonb) IS NULL THEN course_requirements_json
            ELSE (COALESCE(course_requirements_json, '{}'::jsonb)
                  - CAST(:requirements_remove AS text[]))
                 || CAST(:requirements_put AS jsonb)
        END
    WHERE id = :conversation_id
    """
)


async def persist_turn(
    *,
    conversation_id: uuid.UUID,
    user_id: uuid.UUID,
    new_conversation_title: str | None,
    new_conversation_project_id: uuid.UUID | None = None,
    new_conversation_course_settings: dict[str, Any] | None = None,
    user_content: str,
    user_sent_at: datetime,
    assistant_content: str,
    raw_parts: dict[str, Any] | None,
    assistant_reasoning_text: str | None = None,
    tool_ref: dict[str, Any] | None = None,
    user_tool_ref: dict[str, Any] | None = None,
    tool_log: dict[str, Any] | None = None,
    requirements_put: dict[str, Any] | None = None,
    requirements_remove: Sequence[str] = (),
) -> None:
    """Write one finished turn (user + assistant) atomically, in one roundtrip.

    tool_ref is the card attached to the assistant message; user_tool_ref the
    one on the user message (a questionnaire answer). tool_log is the
    assistant message's record of the tools the turn called
    (services/tool_records.py).

    requirements_put / requirements_remove are a course conversation's edits
    to its slot table this turn (keys to put, keys to remove; put None = the
    table is left alone). They are merged in the database onto the row's
    current table, in this same statement, never written over it: the turn
    before may still be on its way in when this one started.

    For a NEW conversation (new_conversation_title set) the conversation row
    itself lands in the same statement: a conversation only exists once it
    has messages. Its id was pre-generated and already announced in the
    X-Conversation-Id header — until this write that id resolves to 404, and
    if the turn dies before the first token the id simply never materializes
    (no empty conversations in the sidebar).

    Uses its OWN connection: this may run while the request that spawned it
    is already being torn down. Explicit timestamps keep ordering
    deterministic (user message = request arrival, assistant = completion).

    Never raises — losing one turn beats crashing teardown; failures go to
    the log with the conversation id for manual recovery.
    """
    params: dict[str, Any] = {
        "conversation_id": conversation_id,
        "user_msg_id": uuid.uuid4(),
        "assistant_msg_id": uuid.uuid4(),
        "user_content": user_content,
        "user_sent_at": user_sent_at,
        "assistant_content": assistant_content,
        "assistant_reasoning_text": assistant_reasoning_text,
        "assistant_at": datetime.now(UTC),
        "raw_parts": json.dumps(raw_parts) if raw_parts is not None else None,
        "tool_json": json.dumps(tool_ref) if tool_ref is not None else None,
        "user_tool_json": json.dumps(user_tool_ref) if user_tool_ref is not None else None,
        "tool_log": json.dumps(tool_log) if tool_log is not None else None,
        "requirements_put": json.dumps(requirements_put) if requirements_put is not None else None,
    }
    if new_conversation_title is not None:
        statement = _PERSIST_TURN_NEW_CONVERSATION
        params |= {
            "user_id": user_id,
            "title": new_conversation_title,
            "project_id": new_conversation_project_id,
            "course_settings": (
                json.dumps(new_conversation_course_settings)
                if new_conversation_course_settings is not None
                else None
            ),
        }
    else:
        statement = _PERSIST_TURN_EXISTING_CONVERSATION
        params["requirements_remove"] = list(requirements_remove)
    try:
        async with engine.connect() as connection:
            autocommit = await connection.execution_options(
                isolation_level="AUTOCOMMIT"
            )
            await autocommit.execute(statement, params)
    except Exception:  # noqa: BLE001 — teardown path must never crash the stream
        logger.exception(
            "failed to persist chat turn (conversation_id=%s)", conversation_id
        )
