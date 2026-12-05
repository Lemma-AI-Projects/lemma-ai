"""The task bodies: run AI steps from the current one until the build reaches
a user step, is done, or fails, then the run's closing turn; and the
closing turn alone, for a run that ended without it.

Every AI step, in this order:
1. a short session: check the run is still ours, compute the current step,
   renew the lease, read what the step needs; commit and close;
2. the AI call(s), holding no database connection;
3. a new transaction scope: lock the build row, check the run again and that
   the step is still the current one, write; commit.

A run of a build with a conversation ends with its closing turn: the course
chat is told how the run went and answers in the conversation (`Close`,
passed in by the task: this package doesn't know the conversation). The
model runs holding no connection and hands back the writing of its
messages, which happens in the scope that ends the run — finished at review,
failed at the step — and records the run as closed. So whoever sees a run
ended finds its closing in the conversation, and a second delivery of the
run finds it over and writes nothing.

A run is fenced by run_id: when the row's run_id is no longer ours (a new
run started) or the run is over, the task writes nothing and exits. A failed
call or a refused write records the run as failed at this step and writes
nothing else. Database errors propagate: the Celery task retries a bounded
number of times, then give_up records internal_error without a closing —
which the next poll of the build claims (flow.poll_build).
"""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from core.database import AsyncSessionLocal
from core.errors import BusinessError
from core.transaction import transaction
from services import course_library
from services.course_builder import ai_steps, review, settings, store, texts
from services.course_builder.errors import INTERNAL_ERROR, STALLED, AIStepFailed
from services.course_builder.steps import current_step, facts_of, is_ai_step
from services.course_builder.types import (
    BuildStep,
    Closing,
    ClosingEvent,
    RevisionRecord,
    pending_revision,
    revisions_done,
)
from services.course_library import (
    ChapterInput,
    CourseInfo,
    EdgeInput,
    KnowledgeMapInput,
    LessonInput,
    QAPair,
    SyllabusInput,
    UnitInput,
)
from services.product_params import COURSE_BUILDER

logger = logging.getLogger("lemma.course_builder.runner")

# Infrastructure constants. One AI call (redos included) may take at most
# AI_CALL_LIMIT_S: a drawing call is allowed 180 s and two redos may follow a
# failed check, so 600 s. Each step makes one call; the lease is renewed
# before it and outlasts the call plus its write, so a dead task shows as
# stalled after at most LEASE_S. The closing turn gets CLOSING_LEASE_S.
AI_CALL_LIMIT_S = 600.0
LEASE_S = 660.0
CLOSING_LEASE_S = 120.0

RANGES = COURSE_BUILDER.volume_point_ranges

Write = Callable[[AsyncSession, store.BuildRow], Awaitable[None]]
WriteClosing = Callable[[AsyncSession], Awaitable[None]]
Close = Callable[[Closing], Awaitable[WriteClosing]]
"""The closing turn: the course chat answers, holding no connection, and
hands back the writing of its messages (in the scope that ends the run).
Never raises for a failed model: it writes a fallback answer instead."""


@dataclass(frozen=True)
class _Context:
    course_id: uuid.UUID
    run_id: uuid.UUID
    call: ai_steps.Call
    course: CourseInfo
    knowledge_map: KnowledgeMapInput | None
    syllabus: SyllabusInput | None
    revision: RevisionRecord | None  # the request the revise step deals with
    revisions_done: int


@dataclass(frozen=True)
class _Refused:
    """The step gave nothing to write, or its write was refused."""

    code: str
    problems: list[str]


def _ours(row: store.BuildRow | None, run_id: uuid.UUID) -> bool:
    return row is not None and row.run.status == "running" and row.run.run_id == run_id


async def _ai[T](call: Awaitable[T]) -> T:
    try:
        async with asyncio.timeout(AI_CALL_LIMIT_S):
            return await call
    except TimeoutError as error:
        raise AIStepFailed("ai_timeout") from error


def _need(ctx: _Context) -> str:
    return texts.need_text(ctx.course.original_request, ctx.course.qa_pairs or [])


# ---------- the AI steps: call(s), then what to write ----------


async def _draw_map(ctx: _Context) -> Write:
    """The map that passed the structure check goes straight into the course
    library (which checks it once more as it writes). Whether the order of
    its edges makes sense is not checked by anything."""
    knowledge_map = await _ai(
        ai_steps.draw_map(
            ctx.call,
            need=_need(ctx),
            volume_line=settings.volume_line(ctx.course.volume, RANGES),
            point_range=RANGES[ctx.course.volume],
        )
    )

    async def write(db: AsyncSession, row: store.BuildRow) -> None:
        await course_library.write_knowledge_map(
            db, user_id=row.user_id, course_id=row.course_id, knowledge_map=knowledge_map
        )

    return write


async def _arrange_syllabus(ctx: _Context) -> Write:
    if ctx.knowledge_map is None:
        raise AIStepFailed(INTERNAL_ERROR, ["知识地图不见了"])
    syllabus = await _ai(
        ai_steps.arrange_syllabus(
            ctx.call,
            need=_need(ctx),
            volume_line=settings.volume_line(ctx.course.volume, RANGES),
            knowledge_map=ctx.knowledge_map,
            max_lessons=COURSE_BUILDER.max_lessons_per_unit,
        )
    )

    async def write(db: AsyncSession, row: store.BuildRow) -> None:
        await course_library.write_syllabus(
            db, user_id=row.user_id, course_id=row.course_id, syllabus=syllabus
        )

    return write


async def _revise(ctx: _Context) -> Write:
    """按意见修改: the current version and the request verbatim go in. A
    revision that changed something replaces the map (when it changed) and
    the syllabus in the write's one scope and adds the request to the
    course's requirements (修改意见（第 n 次）); one that changed nothing
    writes nothing to the course. Either way the request is dealt with."""
    if ctx.knowledge_map is None or ctx.syllabus is None or ctx.revision is None:
        raise AIStepFailed(INTERNAL_ERROR, ["现有版本或修改意见不见了"])
    current_map, current, request = ctx.knowledge_map, ctx.syllabus, ctx.revision
    revision = await _ai(
        ai_steps.revise(
            ctx.call,
            need=_need(ctx),
            volume_line=settings.volume_line(ctx.course.volume, RANGES),
            point_range=RANGES[ctx.course.volume],
            max_lessons=COURSE_BUILDER.max_lessons_per_unit,
            knowledge_map=current_map,
            syllabus=current,
            request=request.words,
        )
    )

    async def write(db: AsyncSession, row: store.BuildRow) -> None:
        update: dict[str, object] = {"run_id": ctx.run_id, "unmet": revision.unmet}
        if revision.changed:
            number = revisions_done(row.revisions) + 1
            diff = review.version_diff(current_map, current, revision.knowledge_map, revision.syllabus)
            if revision.map_changed:
                await course_library.write_knowledge_map(
                    db, user_id=row.user_id, course_id=row.course_id, knowledge_map=revision.knowledge_map
                )
            await course_library.write_syllabus(
                db, user_id=row.user_id, course_id=row.course_id, syllabus=revision.syllabus
            )
            course = await course_library.get_course(db, user_id=row.user_id, course_id=row.course_id)
            pairs = [*(course.qa_pairs if course is not None and course.qa_pairs else [])]
            pairs.append(QAPair(question=f"修改意见（第 {number} 次）", answer=request.words))
            await course_library.write_qa_pairs(db, user_id=row.user_id, course_id=row.course_id, qa_pairs=pairs)
            update |= {"outcome": "revised", "number": number, "diff": review.diff_text(diff)}
        else:
            update |= {"outcome": "unchanged"}
        revisions = [*row.revisions[:-1], row.revisions[-1].model_copy(update=update)]
        await store.set_revisions(db, course_id=row.course_id, revisions=revisions)

    return write


_STEPS: dict[str, Callable[[_Context], Awaitable[Write]]] = {
    "draw_map": _draw_map,
    "arrange_syllabus": _arrange_syllabus,
    "revise": _revise,
}


# ---------- reading and writing around the calls ----------


async def _map_by_name(
    db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID
) -> KnowledgeMapInput | None:
    stored = await course_library.get_knowledge_map(db, user_id=user_id, course_id=course_id)
    if stored is None:
        return None
    name_of = {point.id: point.name for point in stored.points}
    return KnowledgeMapInput(
        points=[point.name for point in stored.points],
        edges=[EdgeInput(before=name_of[e.before], after=name_of[e.after]) for e in stored.edges],
    )


async def _syllabus_by_name(
    db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID
) -> SyllabusInput | None:
    stored = await course_library.get_syllabus(db, user_id=user_id, course_id=course_id)
    if stored is None or not stored.chapters:
        return None
    return SyllabusInput(
        name=stored.name or "",
        chapters=[
            ChapterInput(
                name=chapter.name,
                units=[
                    UnitInput(
                        name=unit.name,
                        lessons=[
                            LessonInput(title=lesson.title, goal=lesson.goal, points=[p.name for p in lesson.points])
                            for lesson in unit.lessons
                        ],
                    )
                    for unit in chapter.units
                ],
            )
            for chapter in stored.chapters
        ],
    )


def _review_closing(row: store.BuildRow, run_id: uuid.UUID) -> Closing:
    """The closing at review: the revision this run dealt with, or the
    course built."""
    assert row.conversation_id is not None
    event: ClosingEvent = "ready"
    revision = None
    last = row.revisions[-1] if row.revisions else None
    if last is not None and last.run_id == run_id:
        if last.outcome == "revised":
            event, revision = "revised", last
        elif last.outcome == "unchanged":
            event, revision = "unchanged", last
    return Closing(
        course_id=row.course_id,
        user_id=row.user_id,
        conversation_id=row.conversation_id,
        run_id=run_id,
        event=event,
        revisions_done=revisions_done(row.revisions),
        revision=revision,
    )


def _failed_closing(
    row: store.BuildRow, run_id: uuid.UUID, step: BuildStep, code: str, *, has_map: bool
) -> Closing:
    assert row.conversation_id is not None
    revising = step == "revise"
    return Closing(
        course_id=row.course_id,
        user_id=row.user_id,
        conversation_id=row.conversation_id,
        run_id=run_id,
        event="revise_failed" if revising else "failed",
        revisions_done=revisions_done(row.revisions),
        step=step,
        code=code,
        revision=pending_revision(row.revisions) if revising else None,
        has_map=has_map,
    )


def _owes(row: store.BuildRow, run_id: uuid.UUID) -> bool:
    return row.conversation_id is not None and row.closed_run_id != run_id


async def _prepare(course_id: uuid.UUID, run_id: uuid.UUID) -> tuple[BuildStep, _Context] | Closing | str:
    """Phase 1. Returns the AI step to run with its inputs; the closing to
    run when the build reached review; or how the run ended (marked idle
    when it reached a user step, or the end, with no closing to run)."""
    async with AsyncSessionLocal() as db, transaction(db):
        row = await store.read(db, course_id=course_id, lock=True)
        if row is None or not _ours(row, run_id):
            return "fenced"
        course = await course_library.get_course(db, user_id=row.user_id, course_id=course_id)
        if course is None or course.deleted_at is not None:
            await store.finish_run(db, course_id=course_id)
            return "deleted"
        step = current_step(facts_of(course, row.revisions))
        if not is_ai_step(step):
            if step == "review" and _owes(row, run_id):
                await store.renew_lease(db, course_id=course_id, lease_s=CLOSING_LEASE_S)
                return _review_closing(row, run_id)
            await store.finish_run(db, course_id=course_id)
            return step
        await store.renew_lease(db, course_id=course_id, lease_s=LEASE_S)
        needs_map = step in ("arrange_syllabus", "revise")
        knowledge_map = await _map_by_name(db, user_id=row.user_id, course_id=course_id) if needs_map else None
        syllabus = await _syllabus_by_name(db, user_id=row.user_id, course_id=course_id) if step == "revise" else None
    call = ai_steps.Call(course_id=course_id, user_id=row.user_id, retries=COURSE_BUILDER.check_retries)
    return step, _Context(
        course_id,
        run_id,
        call,
        course,
        knowledge_map,
        syllabus,
        pending_revision(row.revisions),
        revisions_done(row.revisions),
    )


async def _write(course_id: uuid.UUID, run_id: uuid.UUID, step: BuildStep, write: Write) -> str | _Refused | None:
    """Phase 3. None when written; a refusal; otherwise how the run ended."""
    try:
        async with AsyncSessionLocal() as db, transaction(db):
            row = await store.read(db, course_id=course_id, lock=True)
            if row is None or not _ours(row, run_id):
                return "fenced"
            course = await course_library.get_course(db, user_id=row.user_id, course_id=course_id)
            if course is None or current_step(facts_of(course, row.revisions)) != step:
                # Another delivery of this run got there first.
                return "stale"
            await write(db, row)
    except BusinessError as error:
        return _Refused(error.code, list(getattr(error, "problems", [])))
    return None


async def _end(
    course_id: uuid.UUID, run_id: uuid.UUID, write: WriteClosing | None, *, failed: _Refused | None
) -> bool:
    """The run's end in one scope: its closing turn (unless already closed),
    then finished, or failed with `failed`. False when the run is no longer
    ours (nothing written)."""
    async with AsyncSessionLocal() as db, transaction(db):
        row = await store.read(db, course_id=course_id, lock=True)
        if row is None or not _ours(row, run_id):
            return False
        if write is not None and row.closed_run_id != run_id:
            await write(db)
            await store.mark_closed(db, course_id=course_id, run_id=run_id)
        if failed is None:
            await store.finish_run(db, course_id=course_id)
        else:
            await store.fail_run(db, course_id=course_id, code=failed.code, problems=failed.problems)
    return True


async def _fail(
    course_id: uuid.UUID, run_id: uuid.UUID, step: BuildStep, refused: _Refused, close: Close | None
) -> str:
    """Record the run as failed at `step`, with its closing turn."""
    closing = None
    async with AsyncSessionLocal() as db, transaction(db):
        row = await store.read(db, course_id=course_id, lock=True)
        if row is None or not _ours(row, run_id):
            return "fenced"
        if close is not None and _owes(row, run_id):
            course = await course_library.get_course(db, user_id=row.user_id, course_id=course_id)
            has_map = course is not None and course.counts.points > 0
            closing = _failed_closing(row, run_id, step, refused.code, has_map=has_map)
            await store.renew_lease(db, course_id=course_id, lease_s=CLOSING_LEASE_S)
    write = await close(closing) if close is not None and closing is not None else None
    return "failed" if await _end(course_id, run_id, write, failed=refused) else "fenced"


async def give_up(
    course_id: uuid.UUID, run_id: uuid.UUID, *, code: str, problems: list[str] | None = None
) -> None:
    """Record the run as failed at its current step, if it is still ours.
    No closing turn: the build owes it from then on."""
    async with AsyncSessionLocal() as db, transaction(db):
        row = await store.read(db, course_id=course_id, lock=True)
        if _ours(row, run_id):
            await store.fail_run(db, course_id=course_id, code=code, problems=list(problems or []))


async def run(course_id: uuid.UUID, run_id: uuid.UUID, *, close: Close | None) -> str:
    """建课 task body. Returns how it ended: a user step name, 'done',
    'failed', 'fenced', 'stale' or 'deleted'. `close` runs the closing turn
    (None: no closing turn, as for a build without a conversation)."""
    while True:
        prepared = await _prepare(course_id, run_id)
        if isinstance(prepared, Closing):
            write = await close(prepared) if close is not None else None
            return "review" if await _end(course_id, run_id, write, failed=None) else "fenced"
        if isinstance(prepared, str):
            return prepared
        step, ctx = prepared
        try:
            write_step = await _STEPS[step](ctx)
        except AIStepFailed as failure:
            logger.info("course %s: %s failed (%s)", course_id, step, failure.code)
            return await _fail(course_id, run_id, step, _Refused(failure.code, failure.problems), close)
        ended = await _write(course_id, run_id, step, write_step)
        if isinstance(ended, _Refused):
            return await _fail(course_id, run_id, step, ended, close)
        if ended is not None:
            return ended


async def close_run(course_id: uuid.UUID, run_id: uuid.UUID, *, code: str | None, close: Close) -> str:
    """The closing turn alone, for a run that ended without it and was
    claimed again (flow.poll_build). Nothing is generated again: content up
    to review gets the review closing and the run is finished; otherwise the
    failed closing with `code` (stalled when none) and the run fails again.
    Returns 'review', 'failed', 'fenced' or 'deleted'."""
    async with AsyncSessionLocal() as db, transaction(db):
        row = await store.read(db, course_id=course_id, lock=True)
        if row is None or not _ours(row, run_id):
            return "fenced"
        course = await course_library.get_course(db, user_id=row.user_id, course_id=course_id)
        if course is None or course.deleted_at is not None:
            await store.finish_run(db, course_id=course_id)
            return "deleted"
        step = current_step(facts_of(course, row.revisions))
        failed = _Refused(code or STALLED, row.run.error_problems) if is_ai_step(step) else None
        closing = None
        if _owes(row, run_id) and step != "done":
            if failed is None:
                closing = _review_closing(row, run_id)
            else:
                closing = _failed_closing(row, run_id, step, failed.code, has_map=course.counts.points > 0)
            await store.renew_lease(db, course_id=course_id, lease_s=CLOSING_LEASE_S)
    write = await close(closing) if closing is not None else None
    if not await _end(course_id, run_id, write, failed=failed):
        return "fenced"
    return "failed" if failed is not None else "review"
