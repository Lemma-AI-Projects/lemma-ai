"""The actions on a build: the hand-over from the course chat, read, retry,
confirm (with placing into the schedule), and the course's schedule.

Starting a run never calls AI here: the action records the run (running,
new run_id, lease) in its transaction and, after the commit, hands
(course_id, run_id) to `launch` — the caller passes the Celery enqueue in,
since this package may not import tasks. If enqueueing fails the run is
recorded as failed (enqueue_failed) and the page offers retry.

Lock order everywhere: course_builds row -> course row -> schedule lock.
"""

import asyncio
import logging
import uuid
from collections.abc import Callable
from datetime import date

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from core.transaction import transaction
from services import course_library, course_scheduling
from services.course_builder import slot_table, store
from services.course_builder.errors import (
    DEADLINE_NOT_AFTER_TODAY,
    ENQUEUE_FAILED,
    REQUIREMENTS_DOUBLED,
    REQUIREMENTS_INCOMPLETE,
    STEP_MISMATCH,
    CourseBuilderError,
)
from services.course_builder.runner import LEASE_S, give_up
from services.course_builder.settings import (
    choice_from_plan,
    deadline_not_after_today,
    plan_from_choice,
    settings_lines,
)
from services.course_builder.steps import current_step, facts_of, page_status
from services.course_builder.types import (
    BuildError,
    BuildView,
    CourseSettings,
    HandOver,
    HandOverResult,
    ScheduleView,
)
from services.course_library import COURSE_NOT_FOUND, CourseInfo, CourseLibraryError
from services.product_params import COURSE_BUILDER

logger = logging.getLogger("lemma.course_builder.flow")

Launch = Callable[[uuid.UUID, uuid.UUID], None]
"""Enqueue the task for (course_id, run_id). Synchronous; run off the event loop."""


async def _course(db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID) -> CourseInfo:
    course = await course_library.get_course(db, user_id=user_id, course_id=course_id)
    if course is None or course.deleted_at is not None:
        raise CourseLibraryError(COURSE_NOT_FOUND)
    return course


async def _locked(
    db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID
) -> tuple[store.BuildRow, CourseInfo]:
    row = await store.read(db, course_id=course_id, user_id=user_id, lock=True)
    if row is None:
        raise CourseLibraryError(COURSE_NOT_FOUND)
    return row, await _course(db, user_id=user_id, course_id=course_id)


async def _launch(course_id: uuid.UUID, run_id: uuid.UUID, launch: Launch) -> None:
    try:
        await asyncio.to_thread(launch, course_id, run_id)
    except Exception:  # noqa: BLE001 — broker down / misconfigured: the page offers retry
        logger.exception("enqueue failed for course %s run %s", course_id, run_id)
        await give_up(course_id, run_id, code=ENQUEUE_FAILED)


def settings_text(settings: CourseSettings) -> str:
    """课程设置 as the course chat reads them: the volume line (with its
    point range) and the schedule line."""
    return settings_lines(
        settings.volume, plan_from_choice(settings.schedule), COURSE_BUILDER.volume_point_ranges
    )


async def find_conversation_course(
    db: AsyncSession, *, user_id: uuid.UUID, conversation_id: uuid.UUID
) -> uuid.UUID | None:
    """The course handed over from this conversation (deleted or not), or
    None before the hand-over."""
    return await store.find_by_conversation(db, user_id=user_id, conversation_id=conversation_id)


async def hand_over(
    db: AsyncSession, *, user_id: uuid.UUID, request: HandOver, today: date, launch: Launch
) -> HandOverResult:
    """交接: create the course and start building it, one transaction scope:
    course library 新建课程 -> course scheduler 存排期计划 (only when
    scheduled) -> 写入问答对 -> build record (running, linked to the
    conversation). Any failure rolls all of it back.

    The requirements are the slot table and nothing else. Refused (nothing
    written) with requirements_doubled (a question in two slots),
    requirements_incomplete (problems = the slots still empty) or
    deadline_not_after_today. The qa pairs written are the six slots in slot
    order, the extras, then every answered question never put into a slot.
    A conversation that already handed over gets its course back with
    started=False."""
    existing = await store.find_by_conversation(db, user_id=user_id, conversation_id=request.conversation_id)
    if existing is not None:
        return HandOverResult(course_id=existing, started=False)
    doubled = slot_table.doubled(request.table, request.questions)
    if doubled:
        raise CourseBuilderError(REQUIREMENTS_DOUBLED, problems=doubled)
    missing = slot_table.missing_slots(request.table, request.questions)
    if missing:
        raise CourseBuilderError(REQUIREMENTS_INCOMPLETE, problems=missing)
    schedule = request.settings.schedule
    if deadline_not_after_today(schedule, today=today):
        raise CourseBuilderError(DEADLINE_NOT_AFTER_TODAY)
    plan = plan_from_choice(schedule)

    run_id = uuid.uuid4()
    try:
        async with transaction(db):
            course_id = await course_library.create_course(
                db, user_id=user_id, volume=request.settings.volume, original_request=request.original_request
            )
            if plan is not None:
                await course_scheduling.save_plan(db, user_id=user_id, course_id=course_id, plan=plan)
            await course_library.write_qa_pairs(
                db,
                user_id=user_id,
                course_id=course_id,
                qa_pairs=slot_table.qa_pairs(request.table, request.questions),
            )
            await store.insert_running(
                db,
                course_id=course_id,
                user_id=user_id,
                conversation_id=request.conversation_id,
                run_id=run_id,
                lease_s=LEASE_S,
            )
    except IntegrityError:
        # Two hand-overs from the same conversation at once: the other won.
        existing = await store.find_by_conversation(db, user_id=user_id, conversation_id=request.conversation_id)
        if existing is not None:
            return HandOverResult(course_id=existing, started=False)
        raise
    await _launch(course_id, run_id, launch)
    return HandOverResult(course_id=course_id, started=True)


async def get_build(db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID) -> BuildView:
    """建课状态: two statements (build row, course)."""
    row = await store.read(db, course_id=course_id, user_id=user_id)
    if row is None:
        raise CourseLibraryError(COURSE_NOT_FOUND)
    course = await _course(db, user_id=user_id, course_id=course_id)

    step = current_step(facts_of(course))
    status, code = page_status(step, row.run, now=row.now)
    error = None
    if code is not None:
        stored = row.run.status == "failed" and code == row.run.error_code
        error = BuildError(code=code, problems=row.run.error_problems if stored else [])
    return BuildView(
        course_id=course_id,
        conversation_id=row.conversation_id,
        step=step,
        status=status,
        error=error,
        updated_at=row.updated_at,
    )


async def retry(
    db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID, launch: Launch
) -> BuildView:
    """Only when the build shows failed: a new run from the current step.
    Otherwise (already running, waiting for the user, done) nothing changes."""
    run_id: uuid.UUID | None = None
    async with transaction(db):
        row, course = await _locked(db, user_id=user_id, course_id=course_id)
        status, _ = page_status(current_step(facts_of(course)), row.run, now=row.now)
        if status == "failed":
            run_id = uuid.uuid4()
            await store.start_run(db, course_id=course_id, run_id=run_id, lease_s=LEASE_S)
    if run_id is not None:
        await _launch(course_id, run_id, launch)
    return await get_build(db, user_id=user_id, course_id=course_id)


async def confirm(
    db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID, today: date
) -> BuildView:
    """确认 and 排进日程 as one transaction scope, in this order: lock the
    build row; the step must be review (or done: confirming again); 确认
    (locks the course row); 排进日程 (takes the schedule lock; nothing to do
    without a plan). Any failure rolls back both — the course stays at
    review — and reaches the caller (a lock wait past the limit is
    resource_busy). Confirming again keeps the confirmation and places
    again, which leaves placed tasks as they are."""
    async with transaction(db):
        row, course = await _locked(db, user_id=user_id, course_id=course_id)
        if current_step(facts_of(course)) not in ("review", "done"):
            raise CourseBuilderError(STEP_MISMATCH)
        await course_library.confirm_course(db, user_id=user_id, course_id=course_id)
        await course_scheduling.place_into_schedule(
            db, user_id=user_id, course_id=course_id, today=today
        )
    return await get_build(db, user_id=user_id, course_id=course_id)


async def get_schedule(
    db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID, today: date
) -> ScheduleView:
    """这门课的日程: the plan in the page's shape, the period fixed when it
    was placed, and every lesson's day in the schedule (查已排的日子: overdue
    is processed first). Before placement the plan is there and the lessons
    are empty; without a plan everything is empty."""
    await _course(db, user_id=user_id, course_id=course_id)
    plan = await course_scheduling.get_plan(db, user_id=user_id, course_id=course_id)
    lessons = await course_scheduling.placed_lessons(
        db, user_id=user_id, course_id=course_id, today=today
    )
    return ScheduleView(
        plan=choice_from_plan(plan),
        period_start=plan.start_date if plan is not None else None,
        period_end=plan.end_date if plan is not None else None,
        lessons=lessons,
    )
