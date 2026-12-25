"""Chat business logic: conversation state + persistence around AIClient.

Split into two steps because the conversation id must be known BEFORE the
SSE response starts (it travels in the X-Conversation-Id header):

    prepare_turn()  -> create-or-load the conversation, rebuild history
    run_turn()      -> dispatch on the request's tool: plain text or a tool turn

A plain turn (stream_turn) just streams the model. A tool turn (currently only
stream_course_planning_turn) streams a short AI intro, runs the tool's own
service, then attaches a tool card via one `tool` chunk — same conversation
resolution, SSE protocol and persistence as a plain turn, only the body differs.

Persistence rule (拍板 2026-06-11): the user+assistant pair is written once
the first token has been emitted — partial answers from a stop/error are kept
(the user saw them, the tokens are paid for). If the turn fails before any
output, nothing is written and a retry starts clean.
"""

import asyncio
import contextlib
import logging
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from ai import AIChunk, AIUseCase, ChatMessage, ai_client
from ai.coordinator.types import GoalFact
from core import aio
from core.config import settings
from core.database import AsyncSessionLocal
from core.security import CurrentUser
from schemas.ai import ChatRequest
from services import (
    agent_context_service,
    board_context_service,
    conversation_service,
    conversation_tool_service,
    course_planning_service,
    free_course_service,
    method_service,
    project_service,
    space_goal_service,
)

logger = logging.getLogger(__name__)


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
    # The learn space this turn runs in, filled on BOTH paths (a new
    # conversation's payload, or the stored conversation's project_id). This is
    # what every space-scoped tool reads — do not "simplify" it back to the
    # payload field: filling only the new-conversation path makes the space's
    # material reachable in fresh chats and unreachable in existing ones, which
    # the user experiences as "it works sometimes".
    project_id: uuid.UUID | None = None
    # The teaching method this turn runs under, already resolved to a runnable
    # name (Method V0). Always set — a turn always ran under *some* method, and
    # the record of which one must not depend on the client having sent it.
    # Persisted with the turn, which is what makes "the conversation's method is
    # whatever the last turn ran with" true.
    method: str = method_service.runnable_name(None)
    # Mala：这一轮用户从画板上投送的材料包（`POST /board/contexts` 的 id），按他选择
    # 的次序。None/[] = 这一轮没投送。取不到时是**硬错误**（见 `_agent_context` 里
    # 那条单独的 except）—— 他明确带了东西，就不能被 best-effort 悄悄吞掉。
    context_bundle_ids: list[uuid.UUID] | None = None
    # 这个空间的方向（Goal V0，只读）。**不给模型看** —— 它由 Method 读，Method 把它
    # 需要的那部分放进 discipline。读不到（没有目标 / 读失败）就是 None，方法照常跑。
    goal: GoalFact | None = None


# The previous turn's write is async (done doesn't wait for it); a fast
# follow-up message may race it. Total grace ≈ 7 × 250ms — generously above
# the worst observed write latency (~1.2s); forged ids pay ~1.75s before 404.
_LOOKUP_GRACE_ATTEMPTS = 8
_LOOKUP_GRACE_INTERVAL_S = 0.25


async def prepare_turn(
    db: AsyncSession, payload: ChatRequest, user: CurrentUser
) -> TurnContext | None:
    """Resolve the conversation for this turn before streaming starts.

    A new conversation is NOT written here — only its id is generated, so a
    turn that dies before the first token leaves no empty conversation behind.
    Returns None when the requested conversation doesn't belong to the caller
    (the API layer answers 404 — indistinguishable from "doesn't exist").
    """
    content = payload.user_content
    if payload.conversation_id is None:
        if payload.project_id is not None:
            # Same IDOR rule as conversations: foreign/unknown project -> 404.
            project = await project_service.get_owned_project(
                db, user_id=user.id, project_id=payload.project_id
            )
            if project is None:
                return None
        context = TurnContext(
            conversation_id=uuid.uuid4(),
            user_id=user.id,
            user_content=content,
            user_sent_at=datetime.now(UTC),
            history=[],
            new_conversation_title=conversation_service.title_from_first_message(
                content
            ),
            new_conversation_project_id=payload.project_id,
            project_id=payload.project_id,
            # A brand-new conversation has no stored method: the request's
            # choice (already validated by the schema) or the default.
            method=method_service.resolve_name(payload.method),
            context_bundle_ids=payload.context_bundle_ids,
            goal=await _active_goal(db, payload.project_id),
        )
        # 新会话这条分支到此为止：材料校验 + 返回（否则会掉进下面「找已有会话」
        # 的逻辑里，而那时 conversationId 本来就是 None）。
        await _assert_context_bundles(db, context)
        return context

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
    context = TurnContext(
        conversation_id=conversation.id,
        user_id=user.id,
        user_content=content,
        user_sent_at=datetime.now(UTC),
        history=[ChatMessage(role=row.role, content=row.content_text) for row in rows],
        project_id=conversation.project_id,
        context_bundle_ids=payload.context_bundle_ids,
        # The request wins when it carries a choice (the learner switched in the
        # composer and this is the next turn); otherwise the thread keeps the
        # method it was last taught with. `runnable_name` for the stored value —
        # a name that was valid when written must not 500 an old conversation.
        method=(
            method_service.resolve_name(payload.method)
            if payload.method
            else method_service.runnable_name(conversation.method)
        ),
        goal=await _active_goal(db, conversation.project_id),
    )
    # Mala 的材料必须在**响应开始之前**校验：流一旦开了，再发现的错误就只能以 200
    # 的形态发出去，而客户端会以为材料带上了 —— 那正是这条链最不能有的一种失败。
    # （`_load_agent_context` 里还会再取一次，那是真正的注入；这里只负责尽早拒绝。）
    await _assert_context_bundles(db, context)
    return context


async def _active_goal(db: AsyncSession, project_id: uuid.UUID | None) -> GoalFact | None:
    """这个空间正在推进的方向，只读 —— best-effort 的那一层包装。

    Best-effort，理由和别的侧通道一样：读不到目标不该让一次对话失败。代价说清楚 ——
    失败与"这个空间还没有目标"在这一轮里长得一样，方法会按没有目标那套话来教。
    这是有意的取舍（目标只是判据的一个输入，不是对话的前提），不是漏了。
    """
    try:
        return await space_goal_service.load_fact(db, project_id=project_id)
    except Exception:  # noqa: BLE001 — a missing side channel must not break chat
        logger.warning("active goal unavailable (project=%s)", project_id, exc_info=True)
        return None


async def _assert_context_bundles(db: AsyncSession, context: TurnContext) -> None:
    """用户点名的材料必须存在、属于他、且在这个空间里 —— 否则 `ContextRefused`。

    放在 `prepare_turn` 里而不是注入那一步，是为了让拒绝能变成一个真正的 4xx。
    """
    if not context.context_bundle_ids:
        return
    await board_context_service.load_for_turn(
        db,
        user_id=context.user_id,
        project_id=context.project_id,
        bundle_ids=list(context.context_bundle_ids),
    )


async def _load_agent_context(context: TurnContext):
    """What the Global Agent can see for this turn (None = nothing to say).

    Best-effort on purpose. Two legitimate ways it comes up empty: the turn
    isn't in a space, or the doc layer's tables don't exist yet (migration not
    applied — hence the flag check). A chat turn must not fail because a side
    channel is missing, and it must never invent material either: None means the
    prompt receives an empty `space_context`, which renders as nothing at all.

    Cost per turn: the space row, one indexed page list, one aggregate for the
    sizes, block reads only for the sources that fit the excerpt budget, and the
    space's conversation list. All read-only.
    """
    if context.project_id is None or not settings.doc_full_api_enabled:
        return None
    try:
        async with AsyncSessionLocal() as db:
            return await agent_context_service.build_agent_context(
                db,
                user_id=context.user_id,
                project_id=context.project_id,
                current_conversation_id=context.conversation_id,
                history_messages=len(context.history),
                context_bundle_ids=context.context_bundle_ids,
            )
    except board_context_service.ContextRefused:
        # Mala 的材料是**用户明确带上的**：读不到就必须报错（API 层变成 422），
        # 不能被下面那条 best-effort 吞掉 —— 他会照着不存在的前提问下去。
        # 其余侧通道仍然是 best-effort：缺了不该让一次对话失败。
        raise
    except Exception:  # noqa: BLE001 — a missing side channel must not break chat
        logger.warning(
            "agent context unavailable (project=%s)",
            context.project_id,
            exc_info=True,
        )
        return None


def _action_of(tool_ref: dict[str, Any] | None) -> str:
    """What this turn did, as the Agent Context panel reports it.

    "answer" unless a tool attached a card. Tool CALLS that produce no card
    (read_page) are not visible here, and naming them would be a guess — the
    panel states what is known, not what is likely.
    """
    if isinstance(tool_ref, dict) and tool_ref.get("type"):
        return str(tool_ref["type"])
    return "answer"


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
    turn's tool_ref and lands in ai_messages.tool_json — the same thin-card
    mechanism course_planning uses, so history reload re-renders it in place.
    """
    parts: list[str] = []
    reasoning_parts: list[str] = []
    reasoning_text: str | None = None
    raw_parts: dict[str, Any] | None = None
    tool_ref: dict[str, Any] | None = None
    persist_task: asyncio.Task[Any] | None = None
    # Space Memory written DURING this turn. Collected via the tool binding's
    # callback because the digest is frozen before the model runs (see
    # `_load_agent_context`) — the two lists are disjoint by construction, and
    # reporting them together would claim the model saw something it did not.
    memories_written: list[dict] = []
    # Seria P2 events produced DURING this turn (L3 detours / L2 proposals),
    # collected via callback so start-of-turn `seria` and turn-produced
    # `seriaEvents` remain strictly disjoint.
    seria_events: list[dict] = []
    # Captured ONCE, before the model runs: the prompt and the recorded digest
    # must describe the same moment, otherwise the panel would explain this
    # answer with a space that has changed since.
    agent_context = await _load_agent_context(context)
    # The Method decides this turn's teaching move, from the same context the
    # model is about to receive. Computed once, before the model runs, so the
    # prompt and the recorded digest describe the same decision.
    directive = method_service.directive_for_turn(
        method_name=context.method,
        user_message=context.user_content,
        agent_context=agent_context,
        history_messages=len(context.history),
        goal=context.goal,
    )

    def digest_now() -> dict | None:
        if agent_context is None:
            return None
        return agent_context_service.summarise_digest(
            agent_context.digest(),
            action=_action_of(tool_ref),
            memories_written=memories_written,
            seria_events=seria_events,
            method=method_service.method_digest(directive),
        )

    def ensure_persist_scheduled() -> asyncio.Task[Any] | None:
        nonlocal persist_task
        assistant_text = "".join(parts)
        assistant_reasoning_text = reasoning_text or "".join(reasoning_parts) or None
        if persist_task is None and assistant_text:
            persist_task = aio.spawn_protected(
                conversation_service.persist_turn(
                    conversation_id=context.conversation_id,
                    user_id=context.user_id,
                    new_conversation_title=context.new_conversation_title,
                    new_conversation_project_id=context.new_conversation_project_id,
                    user_content=context.user_content,
                    user_sent_at=context.user_sent_at,
                    assistant_content=assistant_text,
                    assistant_reasoning_text=assistant_reasoning_text,
                    raw_parts=raw_parts,
                    tool_ref=tool_ref,
                    agent_context=digest_now(),
                    method=context.method,
                )
            )
        return persist_task

    # New conversation: the row doesn't exist until persist_turn, so plugin
    # tools must not FK-link a graph to it — the message tool_json is the link.
    tools = conversation_tool_service.build_global_tools(
        user_id=context.user_id,
        conversation_id=(
            None if context.new_conversation_title else context.conversation_id
        ),
        project_id=context.project_id,
        on_memory_written=memories_written.append,
        on_seria_event=seria_events.append,
    )
    chunk_stream = ai_client.stream_chat(
        AIUseCase.TEXT_CHAT,
        [*context.history, ChatMessage(role="user", content=context.user_content)],
        user_id=str(context.user_id),
        conversation_id=str(context.conversation_id),
        # Template and variables land together or not at all: the template is
        # now the only place $space_context is spelled, and safe_substitute
        # would leak the literal token if the variable went missing. Same for
        # $method_block — it carries this turn's method discipline, and a leaked
        # "$method_block" in the prompt would be worse than an empty string.
        prompt_vars={
            "space_context": agent_context.prompt_block if agent_context else "",
            "method_block": directive.prompt_block,
        },
        tools=tools,
    )
    try:
        async for chunk in chunk_stream:
            if chunk.kind == "delta" and chunk.text:
                parts.append(chunk.text)
            elif chunk.kind == "reasoning":
                if chunk.reasoning_text:
                    reasoning_parts.append(chunk.reasoning_text)
            elif chunk.kind == "tool":
                if chunk.tool:
                    tool_ref = chunk.tool
            elif chunk.kind == "done":
                raw_parts = chunk.raw_parts
                reasoning_text = chunk.reasoning_text
                # Scheduled, NOT awaited: a DB roundtrip before `done` would
                # hold the user's send button hostage (~1s on dev topology).
                # Durability is guaranteed by the protected task; the
                # "next message races the write" window is covered by
                # prepare_turn's in-flight grace retry.
                ensure_persist_scheduled()
                # Emitted BEFORE done so the live panel shows the same digest
                # that was persisted (the action depends on tool_ref, which is
                # only settled once the stream is over).
                if agent_context is not None:
                    yield AIChunk(kind="context", context=digest_now())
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


def run_turn(
    context: TurnContext, *, tool: str | None, user: CurrentUser
) -> AsyncIterator[AIChunk]:
    """Dispatch a turn to its runner. Plain text by default; a tool turn when
    the request asked for one. Returns the async iterator (not awaited) so the
    API layer wraps it straight into the SSE response."""
    if tool == "course_planning":
        return stream_course_planning_turn(context, user)
    if tool == "free_course":
        return stream_free_course_turn(context, user)
    return stream_turn(context)


async def stream_course_planning_turn(
    context: TurnContext, user: CurrentUser
) -> AsyncIterator[AIChunk]:
    """Course-planning tool turn: create the course up front, stream a short AI
    intro, then attach the card with one `tool` chunk.

    Ordering matters for two reasons:
    - The course shell is created BEFORE the intro streams, so the turn has a
      course id from the first token. Closing the tab mid-intro still persists
      the turn (same "first token persists" guarantee as a plain chat turn).
    - The questionnaire is generated on a protected background task, NOT inline,
      so `done` fires right after the intro: the card appears immediately (with
      a skeleton) instead of after the slow questionnaire LLM call.

    A NEW conversation isn't in the DB yet, so the course links via the message
    tool_json reference rather than course.conversation_id (which would violate
    the FK pre-persist).
    """
    intro_parts: list[str] = []
    reasoning_parts: list[str] = []
    reasoning_text: str | None = None
    raw_parts: dict[str, Any] | None = None
    persist_task: asyncio.Task[Any] | None = None

    plan_conversation_id = (
        None if context.new_conversation_title else context.conversation_id
    )
    async with AsyncSessionLocal() as db:
        course = await course_planning_service.create_course_shell(
            db,
            user,
            topic=context.user_content,
            conversation_id=plan_conversation_id,
        )
    course_id = course.id
    # Generate the questionnaire off the critical path: it fills the course
    # afterwards (the card polls for it) and survives a client disconnect.
    aio.spawn_protected(
        course_planning_service.generate_and_store_questionnaire(
            course_id, topic=context.user_content
        )
    )
    # 搜索前置: kick off the request-level broad search CONCURRENTLY with the
    # questionnaire (Celery). It caches course_search_candidates and flips
    # course.search_status; organize (after answers) gates on that. Lazy import:
    # tasks import services.
    from tasks.course_search import search_course

    search_course.delay(str(course_id), context.user_content)

    def ensure_persist_scheduled() -> None:
        nonlocal persist_task
        intro_text = "".join(intro_parts)
        assistant_reasoning_text = reasoning_text or "".join(reasoning_parts) or None
        # course_id always exists here (created above); persist once the intro
        # has produced output, mirroring the plain chat turn.
        if persist_task is None and intro_text:
            persist_task = aio.spawn_protected(
                conversation_service.persist_turn(
                    conversation_id=context.conversation_id,
                    user_id=context.user_id,
                    new_conversation_title=context.new_conversation_title,
                    new_conversation_project_id=context.new_conversation_project_id,
                    user_content=context.user_content,
                    user_sent_at=context.user_sent_at,
                    assistant_content=intro_text,
                    assistant_reasoning_text=assistant_reasoning_text,
                    raw_parts=raw_parts,
                    tool_ref={
                        "type": "course_planning",
                        "courseId": str(course_id),
                    },
                )
            )

    intro_stream = ai_client.stream_chat(
        AIUseCase.COURSE_PLAN_INTRO,
        [*context.history, ChatMessage(role="user", content=context.user_content)],
        user_id=str(context.user_id),
        conversation_id=str(context.conversation_id),
    )
    try:
        async for chunk in intro_stream:
            if chunk.kind == "delta":
                if chunk.text:
                    intro_parts.append(chunk.text)
                yield chunk
            elif chunk.kind == "reasoning":
                if chunk.reasoning_text:
                    reasoning_parts.append(chunk.reasoning_text)
                yield chunk
            elif chunk.kind == "usage":
                yield chunk
            elif chunk.kind == "done":
                # Capture for history rebuild; do NOT forward — the TURN isn't
                # done until the card is attached below.
                raw_parts = chunk.raw_parts
                reasoning_text = chunk.reasoning_text
            elif chunk.kind == "error":
                # Intro failed before producing output: surface and stop. The
                # orphan course shell is swept later; nothing is persisted.
                yield chunk
                return

        # Intro streamed OK -> attach the card and finish the turn.
        yield AIChunk(
            kind="tool",
            tool={"type": "course_planning", "courseId": str(course_id)},
        )
        ensure_persist_scheduled()
        yield AIChunk(kind="done")
    finally:
        ensure_persist_scheduled()
        with contextlib.suppress(Exception):
            await intro_stream.aclose()
        if persist_task is not None and not persist_task.done():
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.shield(persist_task)


async def stream_free_course_turn(
    context: TurnContext, user: CurrentUser
) -> AsyncIterator[AIChunk]:
    """Free-course tool turn: create the course shell, stream a short intro,
    then attach the card with one `tool` chunk.

    The same shape as `stream_course_planning_turn` above, minus the two halves
    that only make sense for a video course:

    - **no questionnaire generation here.** The free-course pipeline asks its
      questions by *stopping* at a questionnaire event on
      `GET /free-courses/{id}/build/stream`, and the card consumes that
      directly — running a second questionnaire generator on the backend would
      be a second source of the same questions.
    - **no broad search** (`tasks.course_search`). A free course is generated
      from the request itself; there is no candidate pool to search, which is
      why `create_free_course` already writes `search_status="searched"`.

    What is left is the whole job: create the shell, hand the card its id. Every
    later step — the five build phases, the questionnaire, the blueprint — is
    driven by the card, which reads the intent from `course.title` (set by
    `create_free_course` to the learner's own sentence).

    Ordering, unchanged from the video turn and for the same reasons: the shell
    exists BEFORE the intro streams (closing the tab mid-intro still leaves a
    course that can be resumed), and a NEW conversation is not in the DB yet, so
    the course links through the message's tool_json rather than
    `course.conversation_id` (which would violate the FK pre-persist).
    """
    intro_parts: list[str] = []
    reasoning_parts: list[str] = []
    reasoning_text: str | None = None
    raw_parts: dict[str, Any] | None = None
    persist_task: asyncio.Task[Any] | None = None

    plan_conversation_id = (
        None if context.new_conversation_title else context.conversation_id
    )
    async with AsyncSessionLocal() as db:
        course = await free_course_service.create_free_course(
            db,
            user_id=user.id,
            intent=context.user_content,
            conversation_id=plan_conversation_id,
        )
    course_id = course.id

    def ensure_persist_scheduled() -> None:
        nonlocal persist_task
        intro_text = "".join(intro_parts)
        assistant_reasoning_text = reasoning_text or "".join(reasoning_parts) or None
        if persist_task is None and intro_text:
            persist_task = aio.spawn_protected(
                conversation_service.persist_turn(
                    conversation_id=context.conversation_id,
                    user_id=context.user_id,
                    new_conversation_title=context.new_conversation_title,
                    new_conversation_project_id=context.new_conversation_project_id,
                    user_content=context.user_content,
                    user_sent_at=context.user_sent_at,
                    assistant_content=intro_text,
                    assistant_reasoning_text=assistant_reasoning_text,
                    raw_parts=raw_parts,
                    tool_ref={
                        "type": "free_course",
                        "courseId": str(course_id),
                    },
                )
            )

    intro_stream = ai_client.stream_chat(
        AIUseCase.COURSE_PLAN_INTRO,
        [*context.history, ChatMessage(role="user", content=context.user_content)],
        user_id=str(context.user_id),
        conversation_id=str(context.conversation_id),
    )
    try:
        async for chunk in intro_stream:
            if chunk.kind == "delta":
                if chunk.text:
                    intro_parts.append(chunk.text)
                yield chunk
            elif chunk.kind == "reasoning":
                if chunk.reasoning_text:
                    reasoning_parts.append(chunk.reasoning_text)
                yield chunk
            elif chunk.kind == "usage":
                yield chunk
            elif chunk.kind == "done":
                # Captured for the history rebuild; NOT forwarded — the turn
                # isn't done until the card is attached below.
                raw_parts = chunk.raw_parts
                reasoning_text = chunk.reasoning_text
            elif chunk.kind == "error":
                # Intro failed before producing output: surface it and stop. The
                # orphan shell is swept later; nothing is persisted.
                yield chunk
                return

        yield AIChunk(
            kind="tool",
            tool={"type": "free_course", "courseId": str(course_id)},
        )
        ensure_persist_scheduled()
        yield AIChunk(kind="done")
    finally:
        ensure_persist_scheduled()
        with contextlib.suppress(Exception):
            await intro_stream.aclose()
        if persist_task is not None and not persist_task.done():
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.shield(persist_task)
