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
from services import course_library, course_scheduling
from services.course_builder import ai_steps, cross_check, questionnaire, settings, store, texts
from services.course_builder.errors import INTERNAL_ERROR, AIStepFailed
from services.course_builder.steps import current_step, facts_of, is_ai_step
from services.course_builder.types import BuildStep, Work
from services.course_library import CourseInfo, EdgeInput, KnowledgeMapInput
from services.course_scheduling import SchedulePlan
from services.product_params import COURSE_BUILDER

logger = logging.getLogger("lemma.course_builder.runner")

# Infrastructure constants. One AI call (redos and platform fallback
# included) may take at most AI_CALL_LIMIT_S; the lease is renewed before
# every call and outlasts one call plus its write, so a dead task shows as
# stalled after at most LEASE_S. The limit is four times the longest route
# timeout (240 s, core/config.py): two HTTP attempts on each of two
# platforms, or two full rounds on one. Change them together.
AI_CALL_LIMIT_S = 960.0
LEASE_S = 1020.0

RANGES = COURSE_BUILDER.volume_point_ranges

Write = Callable[[AsyncSession, store.BuildRow], Awaitable[None]]


class _Fenced(Exception):
    """The run is no longer ours: stop and write nothing."""


@dataclass(frozen=True)
class _Context:
    course_id: uuid.UUID
    run_id: uuid.UUID
    call: ai_steps.Call
    course: CourseInfo
    work: Work
    plan: SchedulePlan | None
    knowledge_map: KnowledgeMapInput | None

    async def renew(self) -> None:
        """Renew the lease between two AI calls of one step."""
        async with AsyncSessionLocal() as db, transaction(db):
            row = await store.read(db, course_id=self.course_id, lock=True)
            if not _ours(row, self.run_id):
                raise _Fenced
            await store.renew_lease(db, course_id=self.course_id, lease_s=LEASE_S)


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


async def _intake(ctx: _Context) -> Write:
    output = await _ai(
        ai_steps.intake(
            ctx.call,
            original=ctx.course.original_request,
            settings_text=settings.settings_lines(ctx.course.volume, _plan_input(ctx.plan), RANGES),
        )
    )

    async def write(db: AsyncSession, row: store.BuildRow) -> None:
        work = row.work.model_copy(update={"questionnaire": questionnaire.from_intake(output)})
        await store.save_work(db, course_id=row.course_id, work=work)

    return write


async def _followup(ctx: _Context) -> Write:
    current = ctx.work.questionnaire
    if current is None:
        raise AIStepFailed(INTERNAL_ERROR, ["问卷过程不见了"])
    output = await _ai(
        ai_steps.followup(
            ctx.call,
            original=ctx.course.original_request,
            pairs=questionnaire.answered_pairs(current),
            settings_text=settings.settings_lines(ctx.course.volume, _plan_input(ctx.plan), RANGES),
            count_range=COURSE_BUILDER.round2_question_range,
        )
    )

    async def write(db: AsyncSession, row: store.BuildRow) -> None:
        fresh = row.work.questionnaire or current
        work = row.work.model_copy(update={"questionnaire": questionnaire.with_round2(fresh, output)})
        await store.save_work(db, course_id=row.course_id, work=work)

    return write


async def _draw_map(ctx: _Context) -> Write:
    map_one = await _ai(
        ai_steps.draw_map(
            ctx.call,
            need=_need(ctx),
            volume_line=settings.volume_line(ctx.course.volume, RANGES),
            point_range=RANGES[ctx.course.volume],
        )
    )

    async def write(db: AsyncSession, row: store.BuildRow) -> None:
        work = row.work.model_copy(update={"map_draft": map_one})
        await store.save_work(db, course_id=row.course_id, work=work)

    return write


async def _cross_check_map(ctx: _Context) -> Write:
    map_one = ctx.work.map_draft
    if map_one is None:
        raise AIStepFailed(INTERNAL_ERROR, ["地图草稿不见了"])
    point_range = RANGES[ctx.course.volume]
    need = _need(ctx)
    map_two = await _ai(
        ai_steps.redraw_edges(ctx.call, need=need, points=list(map_one.points), point_range=point_range)
    )
    gaps = cross_check.diff(cross_check.edges_of(map_one), cross_check.edges_of(map_two))
    final = map_one
    if gaps:
        await ctx.renew()
        final = await _ai(
            ai_steps.rule_gaps(
                ctx.call,
                need=need,
                volume_line=settings.volume_line(ctx.course.volume, RANGES),
                point_range=point_range,
                map_one=map_one,
                gaps=gaps,
            )
        )
    logger.info("course %s: cross check found %d gap(s)", ctx.course_id, len(gaps))

    async def write(db: AsyncSession, row: store.BuildRow) -> None:
        await course_library.write_knowledge_map(
            db, user_id=row.user_id, course_id=row.course_id, knowledge_map=final
        )
        work = row.work.model_copy(update={"map_draft": None})
        await store.save_work(db, course_id=row.course_id, work=work)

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
    "intake": _intake,
    "followup": _followup,
    "draw_map": _draw_map,
    "cross_check_map": _cross_check_map,
    "arrange_syllabus": _arrange_syllabus,
}


# ---------- reading and writing around the calls ----------


def _plan_input(plan: SchedulePlan | None) -> course_scheduling.PlanInput | None:
    if plan is None:
        return None
    return course_scheduling.PlanInput(
        study_weekdays=plan.study_weekdays, period=plan.period, deadline=plan.deadline
    )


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
        step = current_step(facts_of(course, row.work))
        if not is_ai_step(step):
            await store.finish_run(db, course_id=course_id)
            return step
        await store.renew_lease(db, course_id=course_id, lease_s=LEASE_S)
        plan = (
            await course_scheduling.get_plan(db, user_id=row.user_id, course_id=course_id)
            if step in ("intake", "followup")
            else None
        )
        knowledge_map = (
            await _map_by_name(db, user_id=row.user_id, course_id=course_id)
            if step == "arrange_syllabus"
            else None
        )
    call = ai_steps.Call(course_id=course_id, user_id=row.user_id, retries=COURSE_BUILDER.check_retries)
    return step, _Context(course_id, run_id, call, course, row.work, plan, knowledge_map)


async def _write(course_id: uuid.UUID, run_id: uuid.UUID, step: BuildStep, write: Write) -> str | None:
    """Phase 3. None when written; otherwise how the run ended."""
    try:
        async with AsyncSessionLocal() as db, transaction(db):
            row = await store.read(db, course_id=course_id, lock=True)
            if row is None or not _ours(row, run_id):
                return "fenced"
            course = await course_library.get_course(db, user_id=row.user_id, course_id=course_id)
            if course is None or current_step(facts_of(course, row.work)) != step:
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
        except _Fenced:
            return "fenced"
        ended = await _write(course_id, run_id, step, write)
        if ended is not None:
            return ended
