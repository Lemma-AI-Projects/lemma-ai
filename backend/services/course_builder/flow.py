"""The actions on a build: the hand-over from the course chat, read (and
the poll that claims an owed closing turn), what the user picked in a
decision questionnaire (confirm with placing into the schedule, try again,
keep the previous version), a revision request, and the course's schedule.

Starting a run never calls AI here: the action records the run (running,
new run_id, lease) in its transaction and, after the commit, hands
(course_id, run_id) to `launch` — the caller passes the Celery enqueue in,
since this package may not import tasks. If enqueueing fails the run is
recorded as failed (enqueue_failed); it then owes its closing turn, which
the next poll claims.

Every run started here is added to the build's runs with its kind (build,
retry, revise), and the run before it gets its end written down in the same
scope (runs.py); the closing turn alone is not a new run.

Lock order everywhere: course_builds row -> course row -> schedule lock.
"""

import asyncio
import logging
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from core.transaction import transaction
from services import course_library, course_scheduling
from services.course_builder import runs, slot_table, store
from services.course_builder.errors import (
    DEADLINE_NOT_AFTER_TODAY,
    ENQUEUE_FAILED,
    REQUIREMENTS_DOUBLED,
    REQUIREMENTS_INCOMPLETE,
    REVISIONS_USED_UP,
    STALLED,
    STEP_MISMATCH,
    CourseBuilderError,
)
from services.course_builder.review import Choice, DecisionKind
from services.course_builder.runner import CLOSING_LEASE_S, LEASE_S, give_up
from services.course_builder.settings import (
    choice_from_plan,
    deadline_not_after_today,
    plan_from_choice,
    plan_line,
    settings_lines,
)
from services.course_builder.steps import (
    closing_owed,
    current_step,
    facts_of,
    is_ai_step,
    owed_closing_code,
    page_status,
)
from services.course_builder.types import (
    BuildError,
    BuildStatus,
    BuildStep,
    BuildView,
    CourseSettings,
    HandOver,
    HandOverResult,
    RevisionRecord,
    RevisionSource,
    RunRecord,
    ScheduleView,
    pending_revision,
    revisions_done,
)
from services.course_library import COURSE_NOT_FOUND, CourseInfo, CourseLibraryError
from services.product_params import COURSE_BUILDER

logger = logging.getLogger("lemma.course_builder.flow")

Launch = Callable[[uuid.UUID, uuid.UUID], None]
"""Enqueue the task for (course_id, run_id). Synchronous; run off the event loop."""
LaunchClose = Callable[[uuid.UUID, uuid.UUID, str | None], None]
"""Enqueue the closing-only task for (course_id, run_id, failure code)."""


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
    except Exception:  # noqa: BLE001 — broker down / misconfigured: the next poll claims its closing
        logger.exception("enqueue failed for course %s run %s", course_id, run_id)
        await give_up(course_id, run_id, code=ENQUEUE_FAILED)


def _standing(row: store.BuildRow, course: CourseInfo) -> tuple[BuildStep, BuildStatus, BuildError | None]:
    """Where the build stands: the step, the status the page sees, and the
    error when failed (the stored findings only for the stored failure)."""
    step = current_step(facts_of(course, row.revisions))
    status, code = page_status(step, row.run, now=row.now)
    error = None
    if code is not None:
        stored = row.run.status == "failed" and code == row.run.error_code
        error = BuildError(code=code, problems=row.run.error_problems if stored else [])
    return step, status, error


def _settled_runs(row: store.BuildRow, course: CourseInfo) -> list[RunRecord]:
    """The build's runs with the latest one's end written down, right before
    something moves the build on from it."""
    step, status, error = _standing(row, course)
    return runs.settled(row.runs, step=step, status=status, error=error, revisions=row.revisions)


def _owed(row: store.BuildRow, step: BuildStep) -> bool:
    return closing_owed(
        step,
        row.run,
        closed_run_id=row.closed_run_id,
        has_conversation=row.conversation_id is not None,
        now=row.now,
    )


def settings_text(settings: CourseSettings) -> str:
    """课程设置 as the course chat reads them: the volume line (with its
    point range) and the schedule line."""
    return settings_lines(
        settings.volume, plan_from_choice(settings.schedule), COURSE_BUILDER.volume_point_ranges
    )


def schedule_text(settings: CourseSettings) -> str:
    """The schedule line of the course settings (每…学；一共…, or 不排期)."""
    return plan_line(plan_from_choice(settings.schedule))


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
    started=False and its latest run."""
    existing = await store.find_by_conversation(db, user_id=user_id, conversation_id=request.conversation_id)
    if existing is not None:
        return await _handed_over_before(db, existing)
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
                runs=[RunRecord(run_id=run_id, kind="build")],
            )
    except IntegrityError:
        # Two hand-overs from the same conversation at once: the other won.
        existing = await store.find_by_conversation(db, user_id=user_id, conversation_id=request.conversation_id)
        if existing is not None:
            return await _handed_over_before(db, existing)
        raise
    await _launch(course_id, run_id, launch)
    return HandOverResult(course_id=course_id, started=True, run_id=run_id, kind="build")


async def _handed_over_before(db: AsyncSession, course_id: uuid.UUID) -> HandOverResult:
    """The conversation's course, with its latest run for the course card."""
    row = await store.read(db, course_id=course_id)
    last = row.runs[-1] if row is not None and row.runs else None
    return HandOverResult(
        course_id=course_id,
        started=False,
        run_id=last.run_id if last is not None else None,
        kind=last.kind if last is not None else None,
    )


def _view(row: store.BuildRow, course: CourseInfo) -> BuildView:
    step, status, error = _standing(row, course)
    pending = pending_revision(row.revisions)
    shown = runs.runs_view(row.runs, step=step, status=status, error=error, revisions=row.revisions)
    return BuildView(
        course_id=row.course_id,
        conversation_id=row.conversation_id,
        step=step,
        status=status,
        error=error,
        updated_at=row.updated_at,
        run_id=shown[-1].run_id if shown else None,
        kind=shown[-1].kind if shown else None,
        runs=shown,
        revisions_done=revisions_done(row.revisions),
        revision_request=pending.words if pending is not None else None,
        closing_owed=_owed(row, step),
    )


async def get_build(db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID) -> BuildView:
    """建课状态: two statements (build row, course). Reads only."""
    row = await store.read(db, course_id=course_id, user_id=user_id)
    if row is None:
        raise CourseLibraryError(COURSE_NOT_FOUND)
    return _view(row, await _course(db, user_id=user_id, course_id=course_id))


async def poll_build(
    db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID, launch_close: LaunchClose
) -> BuildView:
    """建课状态 as the page polls it. When the last run owes its closing turn
    (it failed, or its lease ran out, without one), this poll claims it:
    under the row lock the run is marked running again (same run_id, a
    closing lease) and, after the commit, the closing-only task is enqueued
    with why the run ended. Polls within that lease see running and enqueue
    nothing; a claimed closing that dies too is claimed again after its
    lease. Otherwise it is get_build."""
    view = await get_build(db, user_id=user_id, course_id=course_id)
    if not view.closing_owed:
        return view
    claimed: tuple[uuid.UUID, str | None] | None = None
    async with transaction(db):
        row, course = await _locked(db, user_id=user_id, course_id=course_id)
        step = current_step(facts_of(course, row.revisions))
        if _owed(row, step) and row.run.run_id is not None:
            claimed = (row.run.run_id, owed_closing_code(row.run, now=row.now))
            await store.claim_closing(db, course_id=course_id, lease_s=CLOSING_LEASE_S)
    if claimed is not None:
        run_id, code = claimed
        try:
            await asyncio.to_thread(launch_close, course_id, run_id, code)
        except Exception:  # noqa: BLE001 — broker down: still owed, the next poll claims it again
            logger.exception("enqueue of the closing failed for course %s run %s", course_id, run_id)
            await give_up(course_id, run_id, code=code or ENQUEUE_FAILED)
    return await get_build(db, user_id=user_id, course_id=course_id)


async def close_by_turn(db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID) -> None:
    """A turn of the conversation sent the decision questionnaire while the
    last run owed its closing turn: that turn is its closing. The run is
    marked closed, and one still marked running past its lease ends (at
    review finished, at an AI step failed as stalled). Nothing when no
    closing is owed."""
    async with transaction(db):
        row, course = await _locked(db, user_id=user_id, course_id=course_id)
        step = current_step(facts_of(course, row.revisions))
        if not _owed(row, step) or row.run.run_id is None:
            return
        await store.mark_closed(db, course_id=course_id, run_id=row.run.run_id)
        if row.run.status == "running":
            if is_ai_step(step):
                await store.fail_run(db, course_id=course_id, code=STALLED, problems=[])
            else:
                await store.finish_run(db, course_id=course_id)


async def _confirm(db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID, today: date) -> None:
    """确认 and 排进日程 as one transaction scope, in this order: lock the
    build row; the step must be review (or done: confirming again); 确认
    (locks the course row); 排进日程 (takes the schedule lock; nothing to do
    without a plan). Any failure rolls back both — the course stays at
    review — and reaches the caller (a lock wait past the limit is
    resource_busy). Confirming again keeps the confirmation and places
    again, which leaves placed tasks as they are."""
    async with transaction(db):
        row, course = await _locked(db, user_id=user_id, course_id=course_id)
        if current_step(facts_of(course, row.revisions)) not in ("review", "done"):
            raise CourseBuilderError(STEP_MISMATCH)
        await course_library.confirm_course(db, user_id=user_id, course_id=course_id)
        await course_scheduling.place_into_schedule(
            db, user_id=user_id, course_id=course_id, today=today
        )


async def _retry(
    db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID, kind: DecisionKind, launch: Launch
) -> None:
    """再试一次: a new run (kind retry) from the step that failed — the build
    (questionnaire retry) or the revision, with the same request
    (questionnaire revise_failed). The run that failed is written down as
    failed. Refused with step_mismatch unless the build shows failed at such
    a step."""
    async with transaction(db):
        row, course = await _locked(db, user_id=user_id, course_id=course_id)
        step, status, _ = _standing(row, course)
        expected = ("revise",) if kind == "revise_failed" else ("draw_map", "arrange_syllabus")
        if status != "failed" or step not in expected:
            raise CourseBuilderError(STEP_MISMATCH)
        run_id = uuid.uuid4()
        revision = len(row.revisions) - 1 if step == "revise" and row.revisions else None
        record = RunRecord(run_id=run_id, kind="retry", revision=revision)
        await store.set_runs(db, course_id=course_id, runs=[*_settled_runs(row, course), record])
        await store.start_run(db, course_id=course_id, run_id=run_id, lease_s=LEASE_S)
    await _launch(course_id, run_id, launch)


async def _keep_previous(db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID) -> None:
    """不改了，用上一版: the failed revision's request is dropped, the run
    that last failed at it is written down as abandoned, and the build is
    back at review. Refused with step_mismatch unless the build shows failed
    at the revision."""
    async with transaction(db):
        row, course = await _locked(db, user_id=user_id, course_id=course_id)
        step, status, _ = _standing(row, course)
        pending = pending_revision(row.revisions)
        if status != "failed" or step != "revise" or pending is None:
            raise CourseBuilderError(STEP_MISMATCH)
        dropped = pending.model_copy(update={"outcome": "dropped", "run_id": row.run.run_id})
        await store.set_runs(db, course_id=course_id, runs=runs.abandoned(_settled_runs(row, course)))
        await store.set_revisions(db, course_id=course_id, revisions=[*row.revisions[:-1], dropped])
        await store.finish_run(db, course_id=course_id)


async def decide(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    course_id: uuid.UUID,
    kind: DecisionKind,
    choice: Choice,
    today: date,
    launch: Launch,
) -> BuildView:
    """What the user picked in a decision questionnaire, carried out: confirm
    (kind review), retry (retry / revise_failed), keep_previous
    (revise_failed). Anything else, or a pick that doesn't fit the build any
    more, is refused with step_mismatch and changes nothing; confirming while
    the schedule stays locked is resource_busy."""
    if choice == "confirm" and kind == "review":
        await _confirm(db, user_id=user_id, course_id=course_id, today=today)
    elif choice == "retry" and kind in ("retry", "revise_failed"):
        await _retry(db, user_id=user_id, course_id=course_id, kind=kind, launch=launch)
    elif choice == "keep_previous" and kind == "revise_failed":
        await _keep_previous(db, user_id=user_id, course_id=course_id)
    else:
        raise CourseBuilderError(STEP_MISMATCH)
    return await get_build(db, user_id=user_id, course_id=course_id)


async def request_revision(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    course_id: uuid.UUID,
    words: str,
    source: RevisionSource,
    launch: Launch,
) -> BuildView:
    """A revision request, the user's words verbatim: recorded and a new run
    (kind revise) started in one scope, enqueued after the commit; the view
    that comes back has the run's id. Only at review with nothing running
    (step_mismatch), and only while revisions are left (revisions_used_up)."""
    async with transaction(db):
        row, course = await _locked(db, user_id=user_id, course_id=course_id)
        step, status, _ = _standing(row, course)
        if step != "review" or status != "waiting_user":
            raise CourseBuilderError(STEP_MISMATCH)
        if revisions_done(row.revisions) >= COURSE_BUILDER.max_revisions:
            raise CourseBuilderError(REVISIONS_USED_UP)
        run_id = uuid.uuid4()
        # Settled against the revisions as they are: the new request is not
        # the previous run's.
        started = RunRecord(run_id=run_id, kind="revise", revision=len(row.revisions))
        await store.set_runs(db, course_id=course_id, runs=[*_settled_runs(row, course), started])
        record = RevisionRecord(words=words, source=source, at=datetime.now(UTC))
        await store.set_revisions(db, course_id=course_id, revisions=[*row.revisions, record])
        await store.start_run(db, course_id=course_id, run_id=run_id, lease_s=LEASE_S)
    await _launch(course_id, run_id, launch)
    return await get_build(db, user_id=user_id, course_id=course_id)


async def get_schedule(
    db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID, today: date
) -> ScheduleView:
    """这门课的日程: the plan in the page's shape, the period, and every
    lesson's day.
    - placed (the course is confirmed and in the schedule): the period fixed
      when it was placed and the days the schedule has (查已排的日子:
      overdue is processed first);
    - preview (a plan, a syllabus, not placed yet): the period and the days
      that placing it today would give (预览排期) — computed, nothing
      written, the same dates a confirmation today places while the
      schedule stays as it is;
    - none (不排期, or no syllabus yet): the plan if any, nothing else.
    A read: no build row or course row is locked."""
    await _course(db, user_id=user_id, course_id=course_id)
    plan = await course_scheduling.get_plan(db, user_id=user_id, course_id=course_id)
    if plan is not None and plan.start_date is not None:
        lessons = await course_scheduling.placed_lessons(db, user_id=user_id, course_id=course_id, today=today)
        return ScheduleView(
            plan=choice_from_plan(plan),
            placement="placed",
            period_start=plan.start_date,
            period_end=plan.end_date,
            lessons=lessons,
        )
    preview = await course_scheduling.preview_placement(db, user_id=user_id, course_id=course_id, today=today)
    if preview is None:
        return ScheduleView(plan=choice_from_plan(plan), placement="none", period_start=None, period_end=None, lessons=[])
    return ScheduleView(
        plan=choice_from_plan(plan),
        placement="preview",
        period_start=preview.start_date,
        period_end=preview.end_date,
        lessons=preview.lessons,
    )
