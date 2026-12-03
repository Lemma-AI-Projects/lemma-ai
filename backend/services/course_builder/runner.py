"""The task body: run AI steps from the current one until the build reaches
a user step, is done, or fails.

Every step, in this order:
1. a short session: check the run is still ours, compute the current step,
   renew the lease, read what the step needs; commit and close;
2. the AI call(s), holding no database connection;
3. a new transaction scope: lock the build row, check the run again and that
   the step is still the current one, write; commit.

A run is fenced by run_id: when the row's run_id is no longer ours (the user
retried after a stall) or the run is over, the task writes nothing and
exits. A failed call or a refused write records the run as failed at this
step and writes nothing else. Database errors propagate: the Celery task
retries a bounded number of times, then give_up records internal_error.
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
from services.course_builder import ai_steps, settings, store, texts
from services.course_builder.errors import INTERNAL_ERROR, AIStepFailed
from services.course_builder.steps import current_step, facts_of, is_ai_step
from services.course_builder.types import BuildStep
from services.course_library import CourseInfo, EdgeInput, KnowledgeMapInput
from services.product_params import COURSE_BUILDER

logger = logging.getLogger("lemma.course_builder.runner")

# Infrastructure constants. One AI call (redos included) may take at most
# AI_CALL_LIMIT_S: a drawing call is allowed 180 s and two redos may follow a
# failed check, so 600 s. Each step makes one call; the lease is renewed
# before it and outlasts the call plus its write, so a dead task shows as
# stalled after at most LEASE_S.
AI_CALL_LIMIT_S = 600.0
LEASE_S = 660.0

RANGES = COURSE_BUILDER.volume_point_ranges

Write = Callable[[AsyncSession, store.BuildRow], Awaitable[None]]


@dataclass(frozen=True)
class _Context:
    course_id: uuid.UUID
    run_id: uuid.UUID
    call: ai_steps.Call
    course: CourseInfo
    knowledge_map: KnowledgeMapInput | None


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


_STEPS: dict[str, Callable[[_Context], Awaitable[Write]]] = {
    "draw_map": _draw_map,
    "arrange_syllabus": _arrange_syllabus,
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


async def _prepare(course_id: uuid.UUID, run_id: uuid.UUID) -> tuple[BuildStep, _Context] | str:
    """Phase 1. Returns the AI step to run with its inputs, or how the run
    ended (it is marked idle when it reached a user step or the end)."""
    async with AsyncSessionLocal() as db, transaction(db):
        row = await store.read(db, course_id=course_id, lock=True)
        if row is None or not _ours(row, run_id):
            return "fenced"
        course = await course_library.get_course(db, user_id=row.user_id, course_id=course_id)
        if course is None or course.deleted_at is not None:
            await store.finish_run(db, course_id=course_id)
            return "deleted"
        step = current_step(facts_of(course))
        if not is_ai_step(step):
            await store.finish_run(db, course_id=course_id)
            return step
        await store.renew_lease(db, course_id=course_id, lease_s=LEASE_S)
        knowledge_map = (
            await _map_by_name(db, user_id=row.user_id, course_id=course_id)
            if step == "arrange_syllabus"
            else None
        )
    call = ai_steps.Call(course_id=course_id, user_id=row.user_id, retries=COURSE_BUILDER.check_retries)
    return step, _Context(course_id, run_id, call, course, knowledge_map)


async def _write(course_id: uuid.UUID, run_id: uuid.UUID, step: BuildStep, write: Write) -> str | None:
    """Phase 3. None when written; otherwise how the run ended."""
    try:
        async with AsyncSessionLocal() as db, transaction(db):
            row = await store.read(db, course_id=course_id, lock=True)
            if row is None or not _ours(row, run_id):
                return "fenced"
            course = await course_library.get_course(db, user_id=row.user_id, course_id=course_id)
            if course is None or current_step(facts_of(course)) != step:
                # Another delivery of this run got there first.
                return "stale"
            await write(db, row)
    except BusinessError as error:
        await give_up(course_id, run_id, code=error.code, problems=getattr(error, "problems", []))
        return "failed"
    return None


async def give_up(
    course_id: uuid.UUID, run_id: uuid.UUID, *, code: str, problems: list[str] | None = None
) -> None:
    """Record the run as failed at its current step, if it is still ours."""
    async with AsyncSessionLocal() as db, transaction(db):
        row = await store.read(db, course_id=course_id, lock=True)
        if _ours(row, run_id):
            await store.fail_run(db, course_id=course_id, code=code, problems=list(problems or []))


async def run(course_id: uuid.UUID, run_id: uuid.UUID) -> str:
    """建课 task body. Returns how it ended: a user step name, 'done',
    'failed', 'fenced', 'stale' or 'deleted'."""
    while True:
        prepared = await _prepare(course_id, run_id)
        if isinstance(prepared, str):
            return prepared
        step, ctx = prepared
        try:
            write = await _STEPS[step](ctx)
        except AIStepFailed as failure:
            logger.info("course %s: %s failed (%s)", course_id, step, failure.code)
            await give_up(course_id, run_id, code=failure.code, problems=failure.problems)
            return "failed"
        ended = await _write(course_id, run_id, step, write)
        if ended is not None:
            return ended
