"""Chat business logic: conversation state + persistence around AIClient.

Split into two steps because the conversation id must be known BEFORE the
SSE response starts (it travels in the X-Conversation-Id header):

    prepare_turn()  -> create-or-load the conversation, rebuild history
    stream_turn()   -> stream the model and persist the finished turn

Persistence rule (拍板 2026-06-11): the user+assistant pair is written once
the first token has been emitted — partial answers from a stop/error are kept
(the user saw them, the tokens are paid for). If the turn fails before any
output, nothing is written and a retry starts clean. A card that stands on
its own (a questionnaire) counts as output: the turn is written with the
card's fallback sentence when the model said nothing.

A turn is either a typed message or the answer to an open questionnaire
(services/questionnaire_service.py): the answer becomes the user message's
text, with the questions and answers in its tool_json.

A conversation started with course settings is in 课程生成模式
(services/course_conversation_service.py): its turns get the course chat's
prompt, model and tools until the course is confirmed or deleted. Answering
the course's decision questionnaire with a fixed option (confirm, try
again, keep the previous version) is carried out before the stream starts.
That turn, and a turn in which revise_course started a revision, is always
written — with a fallback sentence when the model says nothing or fails,
ending with `done`. A turn that ends with the course at review or failed
(read again when the turn ends) without the questionnaire gets it from the
program. Every run of the course's build has its course card in the
conversation: the hand-over's and a revision's come from their tools, the
one for 再试一次 is sent by the program before the model speaks.

Every turn keeps a record of the tools it called (services/tool_records.py,
written with the assistant message), and the model's history is rebuilt from
those records: earlier turns' calls and returns are replayed in place, in
ordinary and course conversations alike. A window without records is handed
over exactly as before, text only.
"""

import asyncio
import contextlib
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ai import AIChunk, AIUseCase, ChatMessage, ai_client
from core import aio
from core.security import CurrentUser
from models.ai_conversation import AiConversation
from schemas.ai import ChatRequest
from services import (
    conversation_service,
    conversation_tool_service,
    course_builder,
    course_conversation_service,
    project_service,
    questionnaire_service,
    tool_records,
)
from services.course_conversation_service import CourseTurn
from services.questionnaire_service import QUESTIONNAIRE_CLOSED, QUESTIONNAIRE_NOT_FOUND, QuestionnaireError
from services.user_service import local_today


@dataclass
class TurnContext:
    conversation_id: uuid.UUID
    user_id: uuid.UUID
    user_content: str
    user_sent_at: datetime
    history: list[ChatMessage]
    # Set for a NEW conversation: the row doesn't exist yet (its id is
    # pre-generated); persist_turn creates it together with the first turn.
    new_conversation_title: str | None = None
    # New conversation born inside a project (ownership already verified).
    new_conversation_project_id: uuid.UUID | None = None
    # New 课程生成模式 conversation: its course settings, written with the row.
    new_conversation_course_settings: dict[str, Any] | None = None
    # The user message's tool_json: the questionnaire this turn answers.
    user_tool: dict[str, Any] | None = None
    # Added to the system prompt for this turn (a questionnaire left open).
    extra_instructions: str | None = None
    # Where a course conversation stands; None for an ordinary chat.
    course: CourseTurn | None = None
    # The Celery enqueue a course hand-over starts its build with.
    launch: course_builder.Launch | None = None
    # Set when the program carried out what the user picked before the turn:
    # what the turn says when the model says nothing or fails.
    executed_text: str | None = None
    # A card the program sends before the model speaks (the course card of
    # the run 再试一次 started). It is the turn's one card.
    leading_card: dict[str, Any] | None = None


# The previous turn's write is async (done doesn't wait for it); a fast
# follow-up message may race it. Total grace ≈ 7 × 250ms — generously above
# the worst observed write latency (~1.2s); forged ids pay ~1.75s before 404.
_LOOKUP_GRACE_ATTEMPTS = 8
_LOOKUP_GRACE_INTERVAL_S = 0.25


async def _course_of(
    db: AsyncSession,
    user: CurrentUser,
    conversation: AiConversation,
    user_tool: dict[str, Any] | None = None,
    *,
    typed: str | None = None,
    decision: course_builder.Decision | None = None,
) -> CourseTurn | None:
    if conversation.course_settings_json is None:
        return None
    return await course_conversation_service.resolve(
        db,
        user_id=user.id,
        conversation_id=conversation.id,
        settings_json=conversation.course_settings_json,
        requirements_json=conversation.course_requirements_json,
        user_tool=user_tool,
        typed=typed,
        decision=decision,
    )


async def prepare_turn(
    db: AsyncSession,
    payload: ChatRequest,
    user: CurrentUser,
    launch: course_builder.Launch | None = None,
) -> TurnContext | None:
    """Resolve the conversation for this turn before streaming starts.

    A new conversation is NOT written here — only its id is generated, so a
    turn that dies before the first token leaves no empty conversation behind.
    Returns None when the requested conversation doesn't belong to the caller
    (the API layer answers 404 — indistinguishable from "doesn't exist").
    A questionnaire answer that can't be taken raises QuestionnaireError; a
    course whose deadline is not after today, CourseBuilderError.
    """
    if payload.questionnaire_answer is not None:
        return await _prepare_answer_turn(db, payload, user, launch)
    content = payload.user_content
    if payload.conversation_id is None:
        if payload.project_id is not None:
            # Same IDOR rule as conversations: foreign/unknown project -> 404.
            project = await project_service.get_owned_project(
                db, user_id=user.id, project_id=payload.project_id
            )
            if project is None:
                return None
        course = None
        course_settings = None
        if payload.course_build is not None:
            settings = course_builder.CourseSettings.model_validate(payload.course_build.model_dump())
            today = await local_today(db, user_id=user.id)
            if course_builder.deadline_not_after_today(settings.schedule, today=today):
                raise course_builder.CourseBuilderError(course_builder.DEADLINE_NOT_AFTER_TODAY)
            course = course_conversation_service.new_course_turn(settings)
            course_settings = settings.model_dump(mode="json")
        return TurnContext(
            conversation_id=uuid.uuid4(),
            user_id=user.id,
            user_content=content,
            user_sent_at=datetime.now(UTC),
            history=[],
            new_conversation_title=conversation_service.title_from_first_message(
                content
            ),
            new_conversation_project_id=payload.project_id,
            new_conversation_course_settings=course_settings,
            course=course,
            launch=launch,
        )

    conversation = None
    for attempt in range(_LOOKUP_GRACE_ATTEMPTS):
        conversation = await conversation_service.get_owned_conversation(
            db, user_id=user.id, conversation_id=payload.conversation_id
        )
        if conversation is not None:
            break
        if attempt < _LOOKUP_GRACE_ATTEMPTS - 1:
            await asyncio.sleep(_LOOKUP_GRACE_INTERVAL_S)
    if conversation is None:
        return None
    rows = await conversation_service.load_recent_history(
        db, conversation_id=conversation.id
    )
    return TurnContext(
        conversation_id=conversation.id,
        user_id=user.id,
        user_content=content,
        user_sent_at=datetime.now(UTC),
        history=tool_records.history(rows),
        # The user typed past a questionnaire still open: it closes now.
        extra_instructions=questionnaire_service.typed_turn_note([row.tool_json for row in rows]),
        course=await _course_of(db, user, conversation, typed=content),
        launch=launch,
    )


async def _prepare_answer_turn(
    db: AsyncSession,
    payload: ChatRequest,
    user: CurrentUser,
    launch: course_builder.Launch | None,
) -> TurnContext | None:
    """A turn that answers an open questionnaire. The lookup shares the
    in-flight grace of prepare_turn: the turn that sent the questionnaire is
    written just after its `done`. The answer to a course's decision
    questionnaire is read here, and a fixed option is carried out before
    the turn starts (refused: nothing is written, the questionnaire stays
    open)."""
    answer = payload.questionnaire_answer
    assert answer is not None and payload.conversation_id is not None
    conversation = None
    found = None
    for attempt in range(_LOOKUP_GRACE_ATTEMPTS):
        conversation = await conversation_service.get_owned_conversation(
            db, user_id=user.id, conversation_id=payload.conversation_id
        )
        if conversation is not None:
            found = await questionnaire_service.find_for_answer(
                db, conversation_id=conversation.id, questionnaire_id=answer.questionnaire_id
            )
            if found is not None:
                break
        if attempt < _LOOKUP_GRACE_ATTEMPTS - 1:
            await asyncio.sleep(_LOOKUP_GRACE_INTERVAL_S)
    if conversation is None:
        return None
    if found is None:
        raise QuestionnaireError(QUESTIONNAIRE_NOT_FOUND)
    card = found.card
    if found.status != "open":
        raise QuestionnaireError(QUESTIONNAIRE_CLOSED, f"questionnaire is {found.status}")
    answers = questionnaire_service.check_answers(card["questions"], answer.answers)
    taken = None
    if conversation.course_settings_json is not None:
        taken = await course_conversation_service.take_decision(
            db,
            user_id=user.id,
            conversation_id=conversation.id,
            settings_json=conversation.course_settings_json,
            card=card,
            call=found.call,
            answers=answers,
            launch=launch,
        )
    rows = await conversation_service.load_recent_history(db, conversation_id=conversation.id)
    user_tool = questionnaire_service.answer_tool(card, answers)
    return TurnContext(
        conversation_id=conversation.id,
        user_id=user.id,
        user_content=questionnaire_service.render_answer_text(card["questions"], answers),
        user_sent_at=datetime.now(UTC),
        # The answer this turn submits counts: the replayed questionnaire
        # call says it was answered.
        history=tool_records.history(rows, user_tool=user_tool),
        user_tool=user_tool,
        extra_instructions=taken.note if taken is not None else None,
        course=await _course_of(
            db, user, conversation, user_tool, decision=taken.decision if taken is not None else None
        ),
        launch=launch,
        executed_text=taken.fallback_text if taken is not None else None,
        leading_card=taken.card if taken is not None else None,
    )


async def stream_turn(context: TurnContext) -> AsyncIterator[AIChunk]:
    """Run one AI turn (with the global plugin tools bound) and persist the pair.

    Persistence runs on a protected background task (spawn_protected:
    synchronous scheduling, own task, module-held strong reference), never
    awaited on the user's critical path:
    - `done` is yielded immediately; the write lands ~roundtrip later.
      The follow-up-message race is covered by prepare_turn's grace retry.
    - Disconnect mid-stream (browsers cancel with anyio-style repeating
      cancellation, bug 2026-06-12): the finally block schedules the write
      synchronously, so it survives even when every await here insta-raises
      and this generator's frame is torn down.

    A `tool` chunk (a plugin card, e.g. desmos_graph) is captured as the
    turn's tool_ref and lands in ai_messages.tool_json, so history reload
    re-renders the card in place. A card that stands on its own carries a
    fallback sentence: when the turn ends without text it is sent as a
    `delta` before `done`, and a stop or disconnect after the card writes the
    turn with it, so the card is never shown without being kept.

    Every tool call is noted the moment it returns (tool_records.recording)
    and written with the turn, an interrupted one included. A course
    conversation's edits to its slot table are written with the turn too,
    merged in the database onto the row's current table.
    """
    parts: list[str] = []
    reasoning_parts: list[str] = []
    reasoning_text: str | None = None
    raw_parts: dict[str, Any] | None = None
    tool_ref: dict[str, Any] | None = context.leading_card
    fallback_text: str | None = None
    calls: list[dict[str, Any]] = []  # the turn's tool record, filled as tools return
    persist_task: asyncio.Task[Any] | None = None

    def acted_text() -> str | None:
        """Set once the program did something on this turn that the
        conversation must show — it carried out what the user picked before
        the turn, or a revision was started during it. Such a turn is always
        written: with this sentence when the model says nothing or fails."""
        if context.executed_text is not None:
            return context.executed_text
        return course_state.acted_text if course_state is not None else None

    def ensure_persist_scheduled() -> asyncio.Task[Any] | None:
        nonlocal persist_task
        said = "".join(parts)  # what the model itself said
        assistant_text = said or acted_text() or fallback_text or ""
        assistant_reasoning_text = reasoning_text or "".join(reasoning_parts) or None
        if persist_task is None and assistant_text:
            requirements_put, requirements_remove = course_conversation_service.slot_changes(context.course)
            if is_new and context.course is not None and context.course.slots is not None:
                # A new conversation has no row to merge onto: its table is
                # this turn's edits.
                requirements_put = context.course.slots.view or None
            persist_task = aio.spawn_protected(
                conversation_service.persist_turn(
                    conversation_id=context.conversation_id,
                    user_id=context.user_id,
                    new_conversation_title=context.new_conversation_title,
                    new_conversation_project_id=context.new_conversation_project_id,
                    new_conversation_course_settings=context.new_conversation_course_settings,
                    user_content=context.user_content,
                    user_sent_at=context.user_sent_at,
                    assistant_content=assistant_text,
                    assistant_reasoning_text=assistant_reasoning_text,
                    raw_parts=raw_parts,
                    tool_ref=tool_ref,
                    user_tool_ref=context.user_tool,
                    tool_log=tool_records.log_of(calls, silent=not said),
                    requirements_put=requirements_put,
                    requirements_remove=requirements_remove,
                )
            )
        return persist_task

    # New conversation: the row doesn't exist until persist_turn, so plugin
    # tools must not FK-link a graph to it — the message tool_json is the link.
    is_new = context.new_conversation_title is not None
    use_case = AIUseCase.TEXT_CHAT
    prompt_vars = None
    course_state: course_conversation_service.TurnState | None = None
    if context.course is not None:
        use_case = course_conversation_service.use_case(context.course)
        prompt_vars = course_conversation_service.prompt_vars(context.course)
        tools, course_state = course_conversation_service.turn_tools(
            context.course,
            user_id=context.user_id,
            conversation_id=context.conversation_id,
            is_new=is_new,
            user_tool=context.user_tool,
            launch=context.launch,
            card_sent=context.leading_card is not None,
        )
    else:
        tools = conversation_tool_service.build_global_tools(
            user_id=context.user_id,
            conversation_id=None if is_new else context.conversation_id,
        )
    tools = tool_records.recording(tools, calls)
    chunk_stream = ai_client.stream_chat(
        use_case,
        [*context.history, ChatMessage(role="user", content=context.user_content)],
        user_id=str(context.user_id),
        conversation_id=str(context.conversation_id),
        prompt_vars=prompt_vars,
        tools=tools,
        extra_instructions=context.extra_instructions,
    )

    async def ending() -> AsyncIterator[AIChunk]:
        """Before `done`: the program's questionnaire when the course turn
        is owed one, then the fallback sentence when the model said nothing."""
        nonlocal tool_ref, fallback_text
        if course_state is not None:
            step = max((call.get("step", 1) for call in calls), default=0) + 1
            program = await course_conversation_service.program_card(course_state, step=step, at=len("".join(parts)))
            if program is not None:
                card, entry, card_fallback = program
                calls.append(entry)
                tool_ref, fallback_text = card, card_fallback
                yield AIChunk(kind="tool", tool=card)
        text_instead = acted_text() or fallback_text
        if not parts and text_instead:
            # Sent to the page, kept as the message's text; not the
            # model's own words (the tool record says so).
            yield AIChunk(kind="delta", text=text_instead)

    try:
        if context.leading_card is not None:
            # Before the model speaks: the page has the run's card to show
            # the process on from the turn's first event.
            yield AIChunk(kind="tool", tool=context.leading_card)
        async for chunk in chunk_stream:
            if chunk.kind == "delta" and chunk.text:
                parts.append(chunk.text)
            elif chunk.kind == "reasoning":
                if chunk.reasoning_text:
                    reasoning_parts.append(chunk.reasoning_text)
            elif chunk.kind == "tool":
                if chunk.tool:
                    tool_ref = chunk.tool
                    fallback_text = chunk.fallback_text
            elif chunk.kind == "done":
                raw_parts = chunk.raw_parts
                reasoning_text = chunk.reasoning_text
                async for extra in ending():
                    yield extra
                # Scheduled, NOT awaited: a DB roundtrip before `done` would
                # hold the user's send button hostage (~1s on dev topology).
                # Durability is guaranteed by the protected task; the
                # "next message races the write" window is covered by
                # prepare_turn's in-flight grace retry.
                ensure_persist_scheduled()
            elif chunk.kind == "error" and acted_text() is not None:
                # What the user picked was already carried out, or a revision
                # was started: the turn is written and ends as a turn, not as
                # an error.
                async for extra in ending():
                    yield extra
                ensure_persist_scheduled()
                yield AIChunk(kind="done")
                break
            yield chunk
    finally:
        # Schedule FIRST and synchronously: under re-cancellation every await
        # below may raise immediately, but the write is already on its own
        # protected task by then.
        ensure_persist_scheduled()
        # Close the inner generator deterministically (books the interrupted
        # ledger row now instead of whenever GC finalizes it). May insta-raise
        # under cancellation — the persist above no longer depends on it.
        with contextlib.suppress(Exception):
            await chunk_stream.aclose()
        if persist_task is not None and not persist_task.done():
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.shield(persist_task)
