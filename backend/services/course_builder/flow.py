"""The user's actions on a build: start, read, save / submit answers, retry,
confirm (with placing into the schedule), and the course's schedule.

Starting a run never calls AI here: the action records the run (running,
new run_id, lease) in its transaction and, after the commit, hands
(course_id, run_id) to `launch` — the api layer passes the Celery enqueue in,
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
from services.course_builder import questionnaire, store
from services.course_builder.errors import (
    DEADLINE_NOT_AFTER_TODAY,
    ENQUEUE_FAILED,
    QUESTIONNAIRE_INCOMPLETE,
    ROUND_ALREADY_SUBMITTED,
    STEP_MISMATCH,
    UNKNOWN_QUESTION,
    CourseBuilderError,
)
from services.course_builder.runner import LEASE_S, give_up
from services.course_builder.settings import (
    choice_from_plan,
    deadline_not_after_today,
    plan_from_choice,
)
from services.course_builder.steps import current_step, facts_of, page_status
from services.course_builder.types import (
    AnswerInput,
    BuildError,
    BuildView,
    ScheduleView,
    StartCourse,
)
from services.course_library import COURSE_NOT_FOUND, CourseInfo, CourseLibraryError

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


async def start_course(
    db: AsyncSession, *, user_id: uuid.UUID, request: StartCourse, today: date, launch: Launch
) -> BuildView:
    """新建课程并开始建课, one transaction scope: course library 新建课程 ->
    course scheduler 存排期计划 (only when scheduled) -> build record
    (running). Any failure rolls all three back. The same request_id gives
    back the same course."""
    if deadline_not_after_today(request.schedule, today=today):
        raise CourseBuilderError(DEADLINE_NOT_AFTER_TODAY)
    plan = plan_from_choice(request.schedule)
    if request.request_id:
        existing = await store.find_by_request(db, user_id=user_id, request_id=request.request_id)
        if existing is not None:
            return await get_build(db, user_id=user_id, course_id=existing)

    run_id = uuid.uuid4()
    try:
        async with transaction(db):
            course_id = await course_library.create_course(
                db, user_id=user_id, volume=request.volume, original_request=request.text
            )
            if plan is not None:
                await course_scheduling.save_plan(db, user_id=user_id, course_id=course_id, plan=plan)
            await store.insert_running(
                db,
                course_id=course_id,
                user_id=user_id,
                request_id=request.request_id,
                run_id=run_id,
                lease_s=LEASE_S,
            )
    except IntegrityError:
        # Two sends with the same request_id at once: the other one won.
        if request.request_id:
            existing = await store.find_by_request(db, user_id=user_id, request_id=request.request_id)
            if existing is not None:
                return await get_build(db, user_id=user_id, course_id=existing)
        raise
    await _launch(course_id, run_id, launch)
    return await get_build(db, user_id=user_id, course_id=course_id)


async def get_build(db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID) -> BuildView:
    """建课状态: two statements (build row, course)."""
    row = await store.read(db, course_id=course_id, user_id=user_id)
    if row is None:
        raise CourseLibraryError(COURSE_NOT_FOUND)
    course = await _course(db, user_id=user_id, course_id=course_id)

    facts = facts_of(course, row.work)
    step = current_step(facts)
    status, code = page_status(step, row.run, now=row.now)
    error = None
    if code is not None:
        stored = row.run.status == "failed" and code == row.run.error_code
        error = BuildError(code=code, problems=row.run.error_problems if stored else [])
    q = row.work.questionnaire
    view = None
    if q is not None and step in ("answer_round1", "answer_round2"):
        view = questionnaire.round_view(q, 1 if step == "answer_round1" else 2)
    return BuildView(
        course_id=course_id,
        step=step,
        status=status,
        error=error,
        original_request=course.original_request,
        name=course.name,
        questionnaire=view,
        submitted_rounds=(
            questionnaire.submitted_rounds(q, pairs_handed=facts.has_qa_pairs) if q is not None else []
        ),
        updated_at=row.updated_at,
    )


async def save_answers(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    course_id: uuid.UUID,
    round_number: int,
    answers: list[AnswerInput],
    submit: bool,
    launch: Launch,
) -> BuildView:
    """Save answers of one round (a later save of a question replaces the
    earlier one); with submit, every question must be answered and the next
    AI step starts. Submitting round 2 hands every pair to the course
    library (写入问答对) in the same transaction; the questionnaire stays, so
    the page can show the submitted rounds. The first submit wins; any later
    save or submit of that round is round_already_submitted."""
    expected = "answer_round1" if round_number == 1 else "answer_round2"
    run_id: uuid.UUID | None = None
    async with transaction(db):
        row, course = await _locked(db, user_id=user_id, course_id=course_id)
        facts = facts_of(course, row.work)
        if current_step(facts) != expected:
            submitted = facts.has_qa_pairs or (round_number == 1 and facts.round1_submitted)
            raise CourseBuilderError(ROUND_ALREADY_SUBMITTED if submitted else STEP_MISMATCH)
        q = row.work.questionnaire
        if q is None:
            raise CourseBuilderError(STEP_MISMATCH)
        unknown = questionnaire.unknown_questions(q, round_number, answers)
        if unknown:
            raise CourseBuilderError(UNKNOWN_QUESTION, problems=unknown)
        q = questionnaire.with_answers(q, round_number, answers)
        work = row.work.model_copy(update={"questionnaire": q})
        if submit:
            missing = questionnaire.unanswered(q, round_number)
            if missing:
                raise CourseBuilderError(QUESTIONNAIRE_INCOMPLETE, problems=missing)
            if round_number == 1:
                work = work.model_copy(update={"questionnaire": q.model_copy(update={"round1_submitted": True})})
            else:
                await course_library.write_qa_pairs(
                    db, user_id=user_id, course_id=course_id, qa_pairs=questionnaire.qa_pairs(q)
                )
            run_id = uuid.uuid4()
            await store.start_run(db, course_id=course_id, run_id=run_id, lease_s=LEASE_S)
        await store.save_work(db, course_id=course_id, work=work)
    if run_id is not None:
        await _launch(course_id, run_id, launch)
    return await get_build(db, user_id=user_id, course_id=course_id)


async def retry(
    db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID, launch: Launch
) -> BuildView:
    """Only when the build shows failed: a new run from the current step.
    Otherwise (already running, waiting for the user, done) nothing changes."""
    run_id: uuid.UUID | None = None
    async with transaction(db):
        row, course = await _locked(db, user_id=user_id, course_id=course_id)
        status, _ = page_status(current_step(facts_of(course, row.work)), row.run, now=row.now)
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
        if current_step(facts_of(course, row.work)) not in ("review", "done"):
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
