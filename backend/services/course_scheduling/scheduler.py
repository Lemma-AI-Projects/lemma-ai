"""排进日程, 预览排期, 查已排的日子, 撤走任务.

Reads lessons through the course library's public queries and load through
the schedule rules layer; writes tasks only through the schedule book's
actions. Never locks or writes course library rows while holding the
schedule lock.
"""

import uuid
from dataclasses import dataclass
from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from core.transaction import transaction
from services import course_library, schedule
from services.course_scheduling.algorithm import plan_dates
from services.course_scheduling.errors import COURSE_NOT_CONFIRMED, CourseSchedulingError
from services.course_scheduling.periods import end_date_for
from services.course_scheduling.plans import get_plan, read_plan_fresh, set_dates
from services.course_scheduling.types import COURSE_SOURCE_KIND, LessonDate, SchedulePlan, SchedulePreview
from services.product_params import COURSE_SCHEDULING


def course_source(course_id: uuid.UUID) -> schedule.SourceRef:
    return schedule.SourceRef(kind=COURSE_SOURCE_KIND, id=str(course_id))


def end_date(plan: SchedulePlan, start: date) -> date | None:
    return end_date_for(
        plan.period,
        start=start,
        deadline=plan.deadline,
        two_weeks_days=COURSE_SCHEDULING.two_weeks_days,
        one_month_days=COURSE_SCHEDULING.one_month_days,
    )


async def existing_load(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    start: date,
    today: date,
    exclude: schedule.SourceRef | None,
) -> dict[date, float]:
    """已有的负荷 from `start` on (through the rules layer's 查负荷)."""
    days = await schedule.load_by_day(
        db, user_id=user_id, start=start, end=None, today=today, exclude_source=exclude
    )
    return {entry.day: entry.load for entry in days if entry.load}


@dataclass(frozen=True)
class _Lesson:
    id: uuid.UUID
    number: int
    title: str
    weight: int


async def _lessons(
    db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID
) -> tuple[str | None, list[_Lesson]]:
    syllabus = await course_library.get_syllabus(db, user_id=user_id, course_id=course_id)
    if syllabus is None:
        return None, []
    lessons = [
        _Lesson(id=lesson.id, number=lesson.number, title=lesson.title, weight=lesson.weight)
        for chapter in syllabus.chapters
        for unit in chapter.units
        for lesson in unit.lessons
    ]
    return syllabus.name, lessons


def lesson_dates(
    plan: SchedulePlan, weights: list[float], *, start: date, end: date | None, load: dict[date, float]
) -> list[date]:
    """plan_dates with the plan's study weekdays and the comfort load."""
    return plan_dates(
        weights,
        start=start,
        end=end,
        study_weekdays=plan.study_weekdays,
        load=load,
        comfort=schedule.comfort_load(),
    )


async def placed_lessons(
    db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID, today: date
) -> list[LessonDate]:
    """查已排的日子: every lesson of the course as the schedule has it now —
    its planned day and status, finished lessons included — in lesson order.
    Read through the rules layer's 按来源查任务, so overdue is processed first
    and the days are the ones the calendar shows. Empty when the course has
    no plan or the plan hasn't been placed yet; the schedule isn't read then."""
    plan = await get_plan(db, user_id=user_id, course_id=course_id)
    if plan is None or plan.start_date is None:
        return []
    tasks = await schedule.list_tasks_by_source(
        db, user_id=user_id, source=course_source(course_id), today=today
    )
    return [
        LessonDate(
            lesson_id=uuid.UUID(task.item_ref),
            # place_into_schedule sets the sequence to the lesson number.
            number=task.sequence,  # type: ignore[arg-type]
            planned_date=task.planned_date,
            status=task.status,
        )
        for task in tasks
    ]


async def preview_placement(
    db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID, today: date
) -> SchedulePreview | None:
    """预览排期: the day every lesson would get if the course were placed
    into the schedule right now. A read: nothing is written, and the
    schedule lock is not taken here.

    The dates come from the same calls, in the same order, as
    place_into_schedule's step 5 — the syllabus, the period from today, the
    load from today on without this course (查负荷, which processes overdue
    first, as placing does), plan_dates — so placing on the same day, with
    the schedule unchanged in between, gives exactly these dates. Like every
    schedule query, 查负荷 takes the lock only to process today's overdue
    once (a try-lock, never a wait), and answers resource_busy when that is
    still running elsewhere.

    None when there is nothing to preview: no plan (不排期), already placed
    (the real days are placed_lessons'), or no syllabus yet."""
    plan = await get_plan(db, user_id=user_id, course_id=course_id)
    if plan is None or plan.start_date is not None:
        return None
    source = course_source(course_id)
    _, lessons = await _lessons(db, user_id=user_id, course_id=course_id)
    if not lessons:
        return None
    start, end = today, end_date(plan, today)
    load = await existing_load(db, user_id=user_id, start=start, today=today, exclude=source)
    dates = lesson_dates(plan, [lesson.weight for lesson in lessons], start=start, end=end, load=load)
    return SchedulePreview(
        start_date=start,
        end_date=end,
        lessons=[
            LessonDate(lesson_id=lesson.id, number=lesson.number, planned_date=day, status="todo")
            for lesson, day in zip(lessons, dates, strict=True)
        ],
    )


async def place_into_schedule(
    db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID, today: date
) -> None:
    """排进日程, one transaction scope, in this order:

    1. take the user's schedule lock;
    2. read the plan fresh; none -> return;
    3. read the course: missing -> course_not_found, deleted ->
       course_deleted, not confirmed -> course_not_confirmed;
    4. the course already has tasks -> return (calling twice is harmless);
    5. read the syllabus and the load from today on, compute the dates;
    6. place one task per lesson and record start / end dates.

    The course check comes after the lock so it cannot interleave with a
    concurrent deletion: if this runs first, the deletion (which takes the
    schedule lock after marking the course deleted) withdraws what was just
    placed; if the deletion runs first, step 3 sees deleted_at and refuses.
    Either way the deleted course ends up with no unfinished tasks.

    `today` is computed by the caller when it runs (in a Celery task: at
    execution, never at enqueue time).
    """
    source = course_source(course_id)
    async with transaction(db):
        await schedule.lock_user_schedule(db, user_id=user_id)
        plan = await read_plan_fresh(db, user_id=user_id, course_id=course_id)
        if plan is None:
            return
        course = await course_library.get_course(db, user_id=user_id, course_id=course_id)
        if course is None:
            raise course_library.CourseLibraryError(course_library.COURSE_NOT_FOUND)
        if course.deleted_at is not None:
            raise course_library.CourseLibraryError(course_library.COURSE_DELETED)
        if course.status != "confirmed":
            raise CourseSchedulingError(COURSE_NOT_CONFIRMED)
        if await schedule.list_source_tasks(db, user_id=user_id, source=source):
            return
        name, lessons = await _lessons(db, user_id=user_id, course_id=course_id)
        start, end = today, end_date(plan, today)
        load = await existing_load(db, user_id=user_id, start=start, today=today, exclude=source)
        dates = lesson_dates(plan, [lesson.weight for lesson in lessons], start=start, end=end, load=load)
        await schedule.place_tasks(
            db,
            user_id=user_id,
            source=source,
            tasks=[
                schedule.NewTask(
                    item_ref=str(lesson.id),
                    title=f"{name} · 第 {lesson.number} 课 {lesson.title}",
                    weight=lesson.weight,
                    sequence=lesson.number,
                    planned_date=day,
                )
                for lesson, day in zip(lessons, dates, strict=True)
            ],
        )
        await set_dates(db, course_id=course_id, start_date=start, end_date=end)


async def withdraw_course_tasks(
    db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID
) -> None:
    """撤走任务: withdraw all of the course's unfinished tasks; finished ones and
    the plan stay. Called by services/course_deletion.py inside the deletion's
    transaction scope."""
    await schedule.withdraw_tasks(db, user_id=user_id, source=course_source(course_id), item_refs=None)
