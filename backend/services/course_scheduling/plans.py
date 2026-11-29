"""Storage of schedule plans (排期计划). The only module touching
course_schedule_plans. Reads select columns, so they are always fresh."""

import uuid
from datetime import date

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Row
from sqlalchemy.ext.asyncio import AsyncSession

from core.transaction import transaction
from models.course_schedule_plan import CourseSchedulePlan
from services import course_library, schedule
from services.course_scheduling.errors import PLAN_LOCKED, CourseSchedulingError
from services.course_scheduling.types import PlanInput, SchedulePlan

_PLAN = CourseSchedulePlan
_COLUMNS = (
    _PLAN.course_id,
    _PLAN.user_id,
    _PLAN.study_weekdays,
    _PLAN.period,
    _PLAN.deadline,
    _PLAN.start_date,
    _PLAN.end_date,
)


def _to_plan(row: Row) -> SchedulePlan:
    """Row -> boundary type; rows never leave this module."""
    return SchedulePlan(
        course_id=row.course_id,
        user_id=row.user_id,
        study_weekdays=list(row.study_weekdays),
        period=row.period,
        deadline=row.deadline,
        start_date=row.start_date,
        end_date=row.end_date,
    )


async def read_plan_fresh(
    db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID
) -> SchedulePlan | None:
    """The plan selected by column, for reads after taking the schedule lock
    (never reuses objects the session already holds)."""
    row = (
        await db.execute(select(*_COLUMNS).where(_PLAN.course_id == course_id, _PLAN.user_id == user_id))
    ).one_or_none()
    return None if row is None else _to_plan(row)


async def get_plan(
    db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID
) -> SchedulePlan | None:
    """The course's plan, or None (no plan, or not the caller's course)."""
    return await read_plan_fresh(db, user_id=user_id, course_id=course_id)


async def save_plan(
    db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID, plan: PlanInput
) -> None:
    """存排期计划: the course must be the caller's and not deleted (the course
    library's course_not_found / course_deleted). Replaces an existing plan
    until the course has been placed into the schedule; afterwards
    plan_locked. Start and end dates stay empty.

    Takes the user's schedule lock so it is ordered against
    place_into_schedule (which fills the start date).
    """
    async with transaction(db):
        course = await course_library.get_course(db, user_id=user_id, course_id=course_id)
        if course is None:
            raise course_library.CourseLibraryError(course_library.COURSE_NOT_FOUND)
        if course.deleted_at is not None:
            raise course_library.CourseLibraryError(course_library.COURSE_DELETED)
        await schedule.lock_user_schedule(db, user_id=user_id)
        existing = await read_plan_fresh(db, user_id=user_id, course_id=course_id)
        if existing is not None and existing.start_date is not None:
            raise CourseSchedulingError(PLAN_LOCKED)
        values = {
            "study_weekdays": list(plan.study_weekdays),
            "period": plan.period,
            "deadline": plan.deadline,
        }
        statement = insert(_PLAN).values(course_id=course_id, user_id=user_id, **values)
        await db.execute(
            statement.on_conflict_do_update(
                index_elements=[_PLAN.course_id], set_={**values, "updated_at": func.now()}
            )
        )


async def set_dates(
    db: AsyncSession, *, course_id: uuid.UUID, start_date: date, end_date: date | None
) -> None:
    """Record 开始日 / 结束日 when the course is placed. Caller's scope."""
    await db.execute(
        update(_PLAN.__table__)
        .where(_PLAN.__table__.c.course_id == course_id)
        .values(start_date=start_date, end_date=end_date)
    )
